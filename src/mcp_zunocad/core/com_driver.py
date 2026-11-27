"""Central OLE/COM Automation Driver (`ZunoCadDriver`) for Photron Zuno RAPID CAD.

Wraps `zwDrawCAD.Application` (`DrawCAD.tlb`) with complete support for all 7 MCP tool groups:
1. Document Management (Open, Save, SaveAs, Close, PrintAll/PDF export, status check)
2. Structure Management (Sheets/`DataBase` switching via DISPID 2066, Layer management, Viewport/Zoom)
3. Geometry & Drafting (Line, Polyline, Rectangle, Circle, Arc, Point, Hatch)
4. Annotation & Dimension (TextData read/add/replace with anchor adjustment, fullwidth/halfwidth conversion, Dimension, Leader)
5. Entity Modification (Move, Copy, Rotate, Scale, Delete, Group/`zwGroup` inspection)
6. Query & Measurement (Filter entities by `ClassType`/bounding box, distance/area measurement, BOM & Cross-Reference extraction)
7. Universal Dynamic Scripting & Introspection (COM object introspection, raw `DISPID` invocation, dynamic COM script execution in STA thread)
"""

from __future__ import annotations

import contextlib
import logging
import math
from pathlib import Path
import re
import threading
import time
import unicodedata
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

from .exceptions import (
    ZunoCadCOMError,
    ZunoCadConnectionError,
    ZunoCadSafetyError,
    ZunoCadValidationError,
)
from .models import (
    CLASS_TYPE_NAMES,
    NAME_TO_CLASS_TYPE,
    BoundingBox,
    DocumentInfo,
    EntitySummary,
    GroupEntityData,
    KnownDispid,
    LayerInfo,
    Point2D,
    SheetInfo,
    TextEntityData,
    ZwClassType,
)
from .safety import create_safety_backup, safe_entity_edit
from .tlb_inspector import PROG_ID, get_known_tlb_catalog, introspect_com_object, probe_system_tlb

logger = logging.getLogger("mcp_zunocad.com_driver")


_KANA_FULL_LIST = (
    "ヴ ガ ギ グ ゲ ゴ ザ ジ ズ ゼ ゾ ダ ヂ ヅ デ ド バ ビ ブ ベ ボ パ ピ プ ペ ポ "
    "ア イ ウ エ オ カ キ ク ケ コ サ シ ス セ ソ タ チ ツ テ ト ナ ニ ヌ ネ ノ ハ ヒ フ ヘ ホ マ ミ ム メ モ ヤ ユ ヨ ラ リ ル レ ロ ワ ヲ ン "
    "ァ ィ ゥ ェ ォ ャ ュ ョ ッ ー ◌゙ \u3099 ◌゚ \u309A 、 。 ・ 「 」 ゛ ゜"
).split(" ")

_KANA_HALF_LIST = (
    "ｳﾞ ｶﾞ ｷﾞ ｸﾞ ｹﾞ ｺﾞ ｻﾞ ｼﾞ ｽﾞ ｾﾞ ｿﾞ ﾀﾞ ﾁﾞ ﾂﾞ ﾃﾞ ﾄﾞ ﾊﾞ ﾋﾞ ﾌﾞ ﾍﾞ ﾎﾞ ﾊﾟ ﾋﾟ ﾌﾟ ﾍﾟ ﾎﾟ "
    "ｱ ｲ ｳ ｴ ｵ ｶ ｷ ｸ ｹ ｺ ｻ ｼ ｽ ｾ ｿ ﾀ ﾁ ﾂ ﾃ ﾄ ﾅ ﾆ ﾇ ﾈ ﾉ ﾊ ﾋ ﾌ ﾍ ﾎ ﾏ ﾐ ﾑ ﾒ ﾓ ﾔ ﾕ ﾖ ﾗ ﾘ ﾙ ﾚ ﾛ ﾜ ｦ ﾝ "
    "ｧ ｨ ｩ ｪ ｫ ｬ ｭ ｮ ｯ ｰ ﾞ ﾞ ﾟ ﾟ ､ ｡ ･ ｢ ｣ ﾞ ﾟ"
).split(" ")

_SYMBOL_FULL_LIST = "｟ ｠ ￠ ￡ ￢ ￣ ￤ ￥ ￦ │ ← ↑ → ↓ ■ ○".split(" ")
_SYMBOL_HALF_LIST = "⦅ ⦆ ¢ £ ¬ ¯ ¦ ¥ ₩ ￨ ￩ ￪ ￫ ￬ ￭ ￮".split(" ")

_KANA_TO_HALF_PAIRS = list(zip(_KANA_FULL_LIST, _KANA_HALF_LIST))
_KANA_TO_FULL_PAIRS = list(zip(_KANA_HALF_LIST, _KANA_FULL_LIST))
_SYMBOL_TO_HALF_PAIRS = list(zip(_SYMBOL_FULL_LIST, _SYMBOL_HALF_LIST))
_SYMBOL_TO_FULL_PAIRS = list(zip(_SYMBOL_HALF_LIST, _SYMBOL_FULL_LIST))


def convert_japanese_width(
    text: str,
    mode: str = "NFKC",
    *,
    ascii_only: bool = False,
) -> str:
    """Convert between Full-width (Zenkaku) and Half-width (Hankaku) text (so-zou.jp specification).

    Modes:
    - 'to_halfwidth' or 'NFKC': Convert full-width ASCII, numbers, symbols, spaces, and Katakana
      to half-width (Hankaku) while keeping Kanji intact.
    - 'to_fullwidth': Convert half-width ASCII and Katakana characters to full-width (Zenkaku).
    """
    if not text:
        return text

    norm_mode = mode.strip().lower()
    if norm_mode in ("to_halfwidth", "halfwidth", "half", "nfkc"):
        out: List[str] = []
        for ch in text:
            code = ord(ch)
            if code == 0x3000:
                out.append(" ")
            elif 0xFF01 <= code <= 0xFF5E:
                out.append(chr(code - 0xFEE0))
            else:
                out.append(ch)
        res = "".join(out)
        if ascii_only:
            return res
        for k_full, k_half in _KANA_TO_HALF_PAIRS:
            if k_full in res:
                res = res.replace(k_full, k_half)
        for s_full, s_half in _SYMBOL_TO_HALF_PAIRS:
            if s_full in res:
                res = res.replace(s_full, s_half)
        return res

    if norm_mode in ("to_fullwidth", "fullwidth", "full"):
        out_full: List[str] = []
        for ch in text:
            code = ord(ch)
            if code == 0x20:
                out_full.append("\u3000")
            elif 0x21 <= code <= 0x7E:
                out_full.append(chr(code + 0xFEE0))
            else:
                out_full.append(ch)
        res = "".join(out_full)
        if ascii_only:
            return res
        for k_half, k_full in _KANA_TO_FULL_PAIRS:
            if k_half in res:
                res = res.replace(k_half, k_full)
        for s_half, s_full in _SYMBOL_TO_FULL_PAIRS:
            if s_half in res:
                res = res.replace(s_half, s_full)
        return res

    raise ZunoCadValidationError(
        f"Unsupported width conversion mode: '{mode}'. Use 'to_halfwidth' or 'to_fullwidth'."
    )


class ZunoCadDriver:
    """Core COM/OLE driver for interacting with `zwDrawCAD.Application`."""

    PROG_ID = PROG_ID
    TEXT_CLASS_TYPE = int(ZwClassType.zwText)
    GROUP_CLASS_TYPE = int(ZwClassType.zwGroup)

    def __init__(self, app: Optional[Any] = None, owns_app: bool = False) -> None:
        self._app: Optional[Any] = app
        self._owns_app: bool = owns_app
        self._active_doc: Optional[Any] = None
        self._active_file_path: Optional[Path] = None
        self._active_sheet_index: int = 0
        self._entity_cache: Dict[str, Any] = {}

    # ------------------------------------------------------------------
    # Connection & Session Management
    # ------------------------------------------------------------------
    def set_mock_application(self, mock_app: Any, active_doc: Optional[Any] = None) -> None:
        """Inject a mock `zwDrawCAD.Application` instance for unit testing."""
        self._app = mock_app
        self._owns_app = False
        if active_doc is not None:
            self._active_doc = active_doc
        elif hasattr(mock_app, "ActiveDocument"):
            try:
                self._active_doc = mock_app.ActiveDocument
            except Exception:
                self._active_doc = None

    def connect(
        self,
        *,
        prefer_active: bool = True,
        visible: Optional[bool] = None,
        create_if_missing: bool = True,
    ) -> Any:
        """Connect to a running `zwDrawCAD.Application` or spawn a new COM process."""
        if self._app is not None:
            try:
                _ = self._app.Version
                if visible is not None:
                    self._set_visible(self._app, visible)
                return self._app
            except Exception:
                logger.warning("Cached Zuno CAD COM proxy died; resetting state before reconnecting.")
                self._app = None
                self._active_doc = None
                self._active_file_path = None
                self._entity_cache.clear()
                self._owns_app = False

        try:
            import pythoncom  # type: ignore[import-untyped]
            import win32com.client  # type: ignore[import-untyped]
        except ImportError as exc:
            raise ZunoCadConnectionError(
                "pywin32 is not installed. Install pywin32 on Windows to connect to Zuno CAD."
            ) from exc

        try:
            pythoncom.CoInitialize()
        except Exception:
            pass

        app = None
        owns_app = False
        if prefer_active:
            try:
                app = win32com.client.GetActiveObject(self.PROG_ID)
                owns_app = False
                logger.info("Attached to running Zuno CAD instance (%s)", self.PROG_ID)
            except Exception:
                app = None

        if app is None:
            if not create_if_missing:
                raise ZunoCadConnectionError(
                    f"No running instance of '{self.PROG_ID}' found and create_if_missing=False."
                )
            try:
                app = win32com.client.DispatchEx(self.PROG_ID)
                owns_app = True
                logger.info("Spawned isolated Zuno CAD instance via DispatchEx(%s)", self.PROG_ID)
            except Exception as exc:
                raise ZunoCadConnectionError(
                    f"Cannot connect to or start '{self.PROG_ID}'. Ensure Photron Zuno RAPID CAD is installed and licensed: {exc}"
                ) from exc

        if visible is not None:
            self._set_visible(app, visible)

        self._app = app
        self._owns_app = owns_app
        return app

    @staticmethod
    def _set_visible(app: Any, visible: bool) -> None:
        try:
            app.Visible = bool(visible)
        except Exception:
            logger.debug("CAD server does not allow setting Visible=%s", visible, exc_info=True)

    def disconnect(self, quit_if_owned: bool = False) -> None:
        """Release references to the COM application (and optionally Quit if spawned by us)."""
        if self._app is not None and quit_if_owned and self._owns_app:
            try:
                self._app.Quit()
            except Exception:
                logger.debug("Could not Quit owned CAD process", exc_info=True)
        self._entity_cache.clear()
        self._active_doc = None
        self._app = None
        self._owns_app = False

    def get_application(self, auto_connect: bool = True) -> Any:
        """Return the connected COM application, connecting if `auto_connect` is True."""
        if self._app is None and auto_connect:
            return self.connect()
        if self._app is None:
            raise ZunoCadConnectionError("Not connected to Zuno CAD application.")
        return self._app

    def get_active_document(self) -> Any:
        """Return the currently tracked document or query `app.ActiveDocument`."""
        if self._active_doc is not None:
            return self._active_doc
        app = self.get_application(auto_connect=True)
        doc = getattr(app, "ActiveDocument", None)
        if doc is None:
            try:
                docs = getattr(app, "Documents", None)
                if docs is not None and getattr(docs, "Count", 0) > 0:
                    doc = docs.Item(0)
            except Exception:
                doc = None
        if doc is None:
            raise ZunoCadCOMError(
                "No active CAD document is open in Zuno CAD. Open a .zsdx/.zsd file first."
            )
        self._active_doc = doc
        return doc

    def get_status(self) -> Dict[str, Any]:
        """Return connection status, active document metadata, and TLB probe info."""
        connected = self._app is not None
        doc_info: Optional[Dict[str, Any]] = None
        app_version: Optional[str] = None
        open_doc_count = 0

        if connected and self._app is not None:
            ver_ok = False
            docs_ok = False
            try:
                app_version = str(getattr(self._app, "Version", "unknown"))
                ver_ok = True
            except Exception:
                app_version = None
            try:
                docs = getattr(self._app, "Documents", None)
                if docs is not None:
                    open_doc_count = int(getattr(docs, "Count", 0))
                docs_ok = True
            except Exception:
                open_doc_count = 0

            if not ver_ok and not docs_ok:
                self._app = None
                self._active_doc = None
                self._active_file_path = None
                self._entity_cache.clear()
                self._owns_app = False
                connected = False
            else:
                if app_version is None:
                    app_version = "unknown"
                try:
                    doc = self.get_active_document()
                    name = str(getattr(doc, "Name", "") or (self._active_file_path.name if self._active_file_path else "Untitled.zsdx"))
                    full_name = str(getattr(doc, "FullName", "") or (str(self._active_file_path) if self._active_file_path else ""))
                    sheets = self.list_sheets(doc)
                    doc_info = DocumentInfo(
                        name=name,
                        full_path=full_name or None,
                        sheet_count=len(sheets),
                        active_sheet_index=self._active_sheet_index,
                        is_modified=bool(getattr(doc, "Saved", True) is False or getattr(doc, "Modified", False)),
                    ).model_dump()
                except Exception:
                    doc_info = None

        return {
            "prog_id": self.PROG_ID,
            "connected": connected,
            "owns_app": self._owns_app,
            "app_version": app_version,
            "open_document_count": open_doc_count,
            "active_document": doc_info,
            "cached_entities": len(self._entity_cache),
        }

    # ------------------------------------------------------------------
    # Group 1: Document Management
    # ------------------------------------------------------------------
    def new_document(
        self,
        name: str = "",
        *,
        visible: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Create a new blank CAD drawing via `app.Documents.Add`."""
        app = self.connect(visible=visible)
        docs = getattr(app, "Documents", None)
        if docs is None:
            raise ZunoCadCOMError("Application has no Documents collection.")
        try:
            try:
                doc = docs.Add(str(name))
            except TypeError:
                doc = docs.Add()
        except Exception as exc:
            raise ZunoCadCOMError(f"Failed to create new CAD document via Documents.Add: {exc}") from exc

        if doc is None:
            raise ZunoCadCOMError("Zuno CAD returned None from Documents.Add.")

        self._active_doc = doc
        self._active_file_path = None
        self._active_sheet_index = 0
        self._entity_cache.clear()
        sheets = self.list_sheets(doc)
        doc_name = str(getattr(doc, "Name", "") or name or "Drawing1")
        return DocumentInfo(
            name=doc_name,
            full_path=None,
            sheet_count=len(sheets),
            active_sheet_index=self._active_sheet_index,
            is_modified=False,
        ).model_dump()

    def open_document(
        self,
        file_path: str | Path,
        *,
        read_only: bool = False,
        visible: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Open a `.zsdx` or `.zsd` file in Zuno CAD."""
        path = Path(file_path).resolve()
        if not path.is_file():
            raise ZunoCadCOMError(
                f"CAD drawing file not found: {path}",
                details={"file_path": str(path)},
            )

        app = self.connect(visible=visible)
        try:
            # DrawCAD.tlb IDocuments.Open(sFileName, Type=0, bDialog=False)
            doc = app.Documents.Open(str(path), 0, False)
        except Exception as exc:
            raise ZunoCadCOMError(
                f"Failed to open CAD file '{path.name}' via Documents.Open: {exc}",
                details={"file_path": str(path)},
            ) from exc

        if doc is None:
            raise ZunoCadCOMError(
                f"Zuno CAD returned None when opening '{path.name}'. File may be locked or corrupted.",
                details={"file_path": str(path)},
            )

        self._active_doc = doc
        self._active_file_path = path
        self._active_sheet_index = 0
        self._entity_cache.clear()
        sheets = self.list_sheets(doc)
        return DocumentInfo(
            name=path.name,
            full_path=str(path),
            sheet_count=len(sheets),
            active_sheet_index=self._active_sheet_index,
            is_modified=False,
        ).model_dump()

    def save_document(
        self,
        document: Optional[Any] = None,
        file_path: Optional[str | Path] = None,
        *,
        create_backup: bool = True,
    ) -> Dict[str, Any]:
        """Save the active document using DISPID 2050 (`Save`), falling back to DISPID 2051 (`SaveAs`)."""
        doc = document or self.get_active_document()
        resolved_path: Optional[Path] = None
        if file_path is not None:
            resolved_path = Path(file_path).resolve()
        elif self._active_file_path is not None:
            resolved_path = self._active_file_path
        else:
            full_name = getattr(doc, "FullName", None)
            if full_name:
                resolved_path = Path(str(full_name)).resolve()

        backup_record = None
        if create_backup and resolved_path is not None and resolved_path.is_file():
            backup_record = create_safety_backup(resolved_path)

        save_error = None
        try:
            res = self.invoke_dispid(doc, int(KnownDispid.DOC_SAVE))
            if res:
                return {
                    "saved": True,
                    "method": "Save (DISPID 2050)",
                    "file_path": str(resolved_path) if resolved_path else None,
                    "backup": backup_record.model_dump() if backup_record else None,
                }
            save_error = "Save returned False"
        except Exception as exc:
            save_error = str(exc)

        if resolved_path is None:
            raise ZunoCadCOMError(
                f"Cannot fallback to SaveAs because no target file_path is known (Save error: {save_error})."
            )

        try:
            res = self.invoke_dispid(
                doc,
                int(KnownDispid.DOC_SAVE_AS),
                str(resolved_path),
                0,
                False,
            )
            if res:
                self._active_file_path = resolved_path
                return {
                    "saved": True,
                    "method": "SaveAs (DISPID 2051)",
                    "file_path": str(resolved_path),
                    "backup": backup_record.model_dump() if backup_record else None,
                }
            raise ZunoCadCOMError(
                f"SaveAs returned False (initial Save error: {save_error})."
            )
        except ZunoCadCOMError:
            raise
        except Exception as exc:
            raise ZunoCadCOMError(
                f"Failed both Save ({save_error}) and SaveAs ({exc}) for {resolved_path}."
            ) from exc

    def save_as_document(
        self,
        target_path: str | Path,
        document: Optional[Any] = None,
        *,
        version: int = 0,
        overwrite_backup: bool = True,
    ) -> Dict[str, Any]:
        """Save the active document to a new path via DISPID 2051 (`SaveAs`)."""
        doc = document or self.get_active_document()
        dest = Path(target_path).resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)

        backup_record = None
        if overwrite_backup and dest.is_file():
            backup_record = create_safety_backup(dest)

        res = self.invoke_dispid(
            doc,
            int(KnownDispid.DOC_SAVE_AS),
            str(dest),
            int(version),
            False,
        )
        if not res:
            raise ZunoCadCOMError(
                f"Zuno CAD SaveAs (DISPID 2051) returned False for target: {dest}"
            )
        self._active_file_path = dest
        return {
            "saved": True,
            "method": "SaveAs (DISPID 2051)",
            "file_path": str(dest),
            "backup": backup_record.model_dump() if backup_record else None,
        }

    def close_document(
        self,
        document: Optional[Any] = None,
        *,
        save_before_close: bool = False,
    ) -> Dict[str, Any]:
        """Close the document via DISPID 2049 (`Close`)."""
        doc = document or self.get_active_document()
        save_info = None
        if save_before_close:
            save_info = self.save_document(doc)

        self.invoke_dispid(doc, int(KnownDispid.DOC_CLOSE))
        if doc is self._active_doc:
            self._active_doc = None
            self._active_file_path = None
            self._entity_cache.clear()
        return {"closed": True, "save_info": save_info}

    def export_pdf(
        self,
        output_pdf_path: str | Path,
        file_paths: Optional[Sequence[str | Path]] = None,
        *,
        timeout: float = 60.0,
    ) -> Dict[str, Any]:
        """Export either the currently open document(s) or specified `.zsdx` files to PDF using `PrintAll(True)`."""
        dest = Path(output_pdf_path).resolve()
        if dest.suffix.casefold() != ".pdf":
            raise ZunoCadValidationError("Output path must end with '.pdf'.")
        if dest.exists():
            raise ZunoCadSafetyError(
                f"Output PDF file already exists and will not be overwritten automatically: {dest}"
            )
        dest.parent.mkdir(parents=True, exist_ok=True)

        app = self.get_application(auto_connect=True)
        opened_temp_docs: List[Any] = []
        try:
            if file_paths:
                for fp in file_paths:
                    p = Path(fp).resolve()
                    if not p.is_file():
                        raise ZunoCadCOMError(f"Input CAD file not found: {p}")
                    d = app.Documents.Open(str(p), 0, False)
                    if d is None:
                        raise ZunoCadCOMError(f"Could not open CAD file for PDF export: {p}")
                    opened_temp_docs.append(d)
            else:
                # Ensure at least one document is open
                _ = self.get_active_document()

            # Check if mock environment handles PrintAll directly by creating file or returning True
            stop_event = threading.Event()
            dialog_thread = threading.Thread(
                target=self._automate_pdf_dialogs_worker,
                args=(dest, stop_event, timeout),
                name="mcp-zunocad-pdf-dialog",
                daemon=True,
            )
            dialog_thread.start()
            try:
                if hasattr(app, "PrintAll"):
                    result = app.PrintAll(True)
                else:
                    oleobj = getattr(app, "_oleobj_", None)
                    if oleobj is None:
                        raise ZunoCadCOMError("Application does not support PrintAll.")
                    import pythoncom  # type: ignore[import-untyped]

                    dispid = oleobj.GetIDsOfNames(0, "PrintAll")
                    result = oleobj.Invoke(dispid, 0, pythoncom.DISPATCH_METHOD, 1, True)
            finally:
                stop_event.set()
                dialog_thread.join(timeout=2.0)

            if result is False:
                raise ZunoCadCOMError("Zuno CAD PrintAll(True) returned False.")

            size_bytes = 0
            if dest.is_file():
                size_bytes = dest.stat().st_size

            return {
                "exported": True,
                "output_pdf_path": str(dest),
                "size_bytes": size_bytes,
                "source_count": len(file_paths) if file_paths else 1,
            }
        finally:
            for d in reversed(opened_temp_docs):
                try:
                    self.invoke_dispid(d, int(KnownDispid.DOC_CLOSE))
                except Exception:
                    logger.debug("Failed to close temporary PDF document", exc_info=True)

    @staticmethod
    def _automate_pdf_dialogs_worker(
        destination: Path,
        stop_event: threading.Event,
        timeout: float,
    ) -> None:
        """Background helper to auto-confirm Windows Print & Save Print Output As (#32770) dialogs."""
        try:
            import win32con  # type: ignore[import-untyped]
            import win32gui  # type: ignore[import-untyped]
        except ImportError:
            return

        deadline = time.monotonic() + timeout
        print_clicked = False
        save_clicked = False

        while not stop_event.is_set() and time.monotonic() < deadline:
            try:
                dialogs: List[int] = []
                win32gui.EnumWindows(
                    lambda hwnd, _: dialogs.append(hwnd)
                    if win32gui.GetClassName(hwnd) == "#32770"
                    else None,
                    None,
                )
                for hwnd in dialogs:
                    title = (win32gui.GetWindowText(hwnd) or "").casefold()
                    children: List[int] = []
                    win32gui.EnumChildWindows(hwnd, lambda c, _: children.append(c), None)

                    if not print_clicked and not any(
                        tok in title for tok in ("save", "lưu", "保存", "名前を付けて")
                    ):
                        for ch in children:
                            if win32gui.GetClassName(ch) == "Button":
                                btxt = (win32gui.GetWindowText(ch) or "").replace("&", "").strip().casefold()
                                if btxt in ("print", "in", "印刷", "プリント"):
                                    win32gui.SendMessage(ch, win32con.BM_CLICK, 0, 0)
                                    print_clicked = True
                                    break

                    elif print_clicked and not save_clicked and any(
                        tok in title for tok in ("save", "lưu", "保存", "名前を付けて", "印刷出力")
                    ):
                        edits = [c for c in children if win32gui.GetClassName(c) == "Edit"]
                        target_edit = edits[-1] if edits else None
                        for e in edits:
                            if win32gui.GetDlgCtrlID(e) == 1148:
                                target_edit = e
                                break
                        if target_edit is not None:
                            win32gui.SendMessage(target_edit, win32con.WM_SETTEXT, 0, str(destination))
                            save_btn = win32gui.GetDlgItem(hwnd, 1)
                            if save_btn:
                                win32gui.SendMessage(save_btn, win32con.BM_CLICK, 0, 0)
                                save_clicked = True
                                return
            except Exception:
                pass
            time.sleep(0.2)

    # ------------------------------------------------------------------
    # Group 2: Structure Management (Sheets / DataBase, Layers, Viewport)
    # ------------------------------------------------------------------
    def switch_sheet(self, sheet_index: int, document: Optional[Any] = None) -> bool:
        """Switch the active `DataBase` sheet using DISPID 2066 (`ChangeDataBase`)."""
        if sheet_index < 0:
            raise ZunoCadValidationError("sheet_index must be >= 0.")
        doc = document or self.get_active_document()
        try:
            changed = bool(
                self.invoke_dispid(doc, int(KnownDispid.DOC_CHANGE_DATABASE), int(sheet_index))
            )
        except Exception as exc:
            if sheet_index == 0:
                raise ZunoCadCOMError(f"Failed to switch to DataBase 0: {exc}") from exc
            return False
        if changed:
            self._active_sheet_index = int(sheet_index)
        return changed

    def list_sheets(self, document: Optional[Any] = None, max_sheets: int = 64) -> List[SheetInfo]:
        """Enumerate all `DataBase` sheets in the document by iterating `ChangeDataBase(index)`."""
        doc = document or self.get_active_document()
        original_sheet = self._active_sheet_index
        sheets: List[SheetInfo] = []

        idx = 0
        while idx < max_sheets:
            try:
                changed = self.invoke_dispid(doc, int(KnownDispid.DOC_CHANGE_DATABASE), idx)
            except Exception:
                if idx == 0:
                    # Fallback if document is a simple single-database mock without DISPID 2066
                    db = getattr(doc, "DataBase", None)
                    if db is not None:
                        sheets.append(self._summarize_sheet(db, 0))
                break

            if not changed:
                break

            db = getattr(doc, "DataBase", None)
            if db is not None:
                sheets.append(self._summarize_sheet(db, idx))
            idx += 1

        # Restore original active sheet
        if sheets:
            try:
                self.invoke_dispid(doc, int(KnownDispid.DOC_CHANGE_DATABASE), original_sheet)
                self._active_sheet_index = original_sheet
            except Exception:
                pass

        return sheets

    def _summarize_sheet(self, database: Any, sheet_index: int) -> SheetInfo:
        name = str(getattr(database, "Name", "") or f"Sheet_{sheet_index}")
        texts = sum(1 for _ in self._iter_database_class_entities(database, int(ZwClassType.zwText)))
        groups = sum(1 for _ in self._iter_database_class_entities(database, int(ZwClassType.zwGroup)))
        total = texts + groups
        for ctype in (
            int(ZwClassType.zwLine),
            int(ZwClassType.zwCircle),
            int(ZwClassType.zwArc),
            int(ZwClassType.zwPolyline),
            int(ZwClassType.zwDimension),
        ):
            total += sum(1 for _ in self._iter_database_class_entities(database, ctype))
        return SheetInfo(
            index=sheet_index,
            name=name,
            text_count=texts,
            group_count=groups,
            entity_count=total,
        )

    @staticmethod
    def _get_layers_collection(doc: Any, db: Any) -> Any:
        """Return `doc.DrawLayers` (DrawCAD.tlb) or `db.Layers` (fallback/mock)."""
        layers_col = getattr(doc, "DrawLayers", None)
        if layers_col is not None:
            return layers_col
        return getattr(db, "Layers", None) if db is not None else None

    @staticmethod
    def _layer_to_info(
        layer_obj: Any,
        default_no: int,
        *,
        default_name: Optional[str] = None,
        default_visible: bool = True,
        default_locked: bool = False,
        default_printable: bool = True,
        default_color: Optional[int] = None,
    ) -> LayerInfo:
        """Convert a COM `ILayer` or mock layer object into `LayerInfo`."""
        raw_no = getattr(layer_obj, "Number", None)
        if raw_no is None:
            raw_no = getattr(layer_obj, "LayerNo", default_no)
        lno = int(raw_no)

        raw_name = getattr(layer_obj, "Comment", None)
        if raw_name in (None, ""):
            raw_name = getattr(layer_obj, "Name", None)
        name_str = str(raw_name) if raw_name not in (None, "") else (default_name or f"Layer_{lno}")

        raw_lock = getattr(layer_obj, "Lock", None)
        if raw_lock is None:
            raw_lock = getattr(layer_obj, "Locked", default_locked)

        return LayerInfo(
            layer_no=lno,
            name=name_str,
            visible=bool(getattr(layer_obj, "Visible", default_visible)),
            locked=bool(raw_lock),
            printable=bool(getattr(layer_obj, "Printable", default_printable)),
            color=getattr(layer_obj, "Color", default_color),
        )

    def list_layers(self, document: Optional[Any] = None) -> List[LayerInfo]:
        """List all layers in the active document (`DrawLayers` / `DataBase.Layers`)."""
        doc = document or self.get_active_document()
        db = getattr(doc, "DataBase", None)
        if db is None:
            raise ZunoCadCOMError("Active document has no DataBase property.")

        layers_out: List[LayerInfo] = []
        layers_col = self._get_layers_collection(doc, db)
        if layers_col is not None:
            count = int(getattr(layers_col, "Count", 0))
            for i in range(count):
                try:
                    layer_obj = layers_col.Item(i)
                    layers_out.append(self._layer_to_info(layer_obj, i))
                except Exception:
                    continue

        if not layers_out:
            # Discover layers from existing entities if Layers collection is not directly exposed
            seen_layers: set[int] = {int(getattr(db, "CurrentLayerNo", 1) or 1)}
            for summary in self.query_entities(document=doc):
                if summary.layer_no is not None:
                    seen_layers.add(summary.layer_no)
            for lno in sorted(seen_layers):
                layers_out.append(LayerInfo(layer_no=lno, name=f"Layer_{lno}"))

        return layers_out

    def set_layer_state(
        self,
        layer_no: int,
        *,
        visible: Optional[bool] = None,
        locked: Optional[bool] = None,
        printable: Optional[bool] = None,
        name: Optional[str] = None,
        color: Optional[int] = None,
        document: Optional[Any] = None,
    ) -> LayerInfo:
        """Update visibility, lock state, name, or color of a layer."""
        doc = document or self.get_active_document()
        db = getattr(doc, "DataBase", None)
        if db is None:
            raise ZunoCadCOMError("Active document has no DataBase property.")

        layers_col = self._get_layers_collection(doc, db)
        target_layer = None
        if layers_col is not None:
            count = int(getattr(layers_col, "Count", 0))
            for i in range(count):
                try:
                    item = layers_col.Item(i)
                    raw_no = getattr(item, "Number", None)
                    if raw_no is None:
                        raw_no = getattr(item, "LayerNo", i)
                    if int(raw_no) == layer_no:
                        target_layer = item
                        break
                except Exception:
                    continue

        if target_layer is not None:
            if visible is not None:
                target_layer.Visible = bool(visible)
            if locked is not None:
                if hasattr(target_layer, "Lock"):
                    target_layer.Lock = bool(locked)
                if hasattr(target_layer, "Locked"):
                    target_layer.Locked = bool(locked)
            if printable is not None and hasattr(target_layer, "Printable"):
                target_layer.Printable = bool(printable)
            if name is not None:
                if hasattr(target_layer, "Comment"):
                    target_layer.Comment = str(name)
                if hasattr(target_layer, "Name"):
                    target_layer.Name = str(name)
            if color is not None:
                target_layer.Color = int(color)
            return self._layer_to_info(
                target_layer,
                layer_no,
                default_name=name or f"Layer_{layer_no}",
                default_visible=True if visible is None else visible,
                default_locked=False if locked is None else locked,
                default_printable=True if printable is None else printable,
                default_color=color,
            )

        # Fallback: set active layer number on DataBase if supported
        try:
            db.CurrentLayerNo = int(layer_no)
        except Exception:
            pass
        return LayerInfo(
            layer_no=int(layer_no),
            name=name or f"Layer_{layer_no}",
            visible=True if visible is None else bool(visible),
            locked=False if locked is None else bool(locked),
            printable=True if printable is None else bool(printable),
            color=color,
        )

    def create_layer(
        self,
        name: str,
        layer_no: Optional[int] = None,
        *,
        color: int = 1,
        visible: bool = True,
        document: Optional[Any] = None,
    ) -> LayerInfo:
        """Create or initialize a layer in the active document (`DrawLayers` / `DataBase.Layers`)."""
        doc = document or self.get_active_document()
        db = getattr(doc, "DataBase", None)
        if db is None:
            raise ZunoCadCOMError("Active document has no DataBase property.")

        layers_col = self._get_layers_collection(doc, db)
        if layers_col is not None and hasattr(layers_col, "Add"):
            existing = self.list_layers(doc)
            next_no = layer_no if layer_no is not None else (max((l.layer_no for l in existing), default=0) + 1)
            try:
                # DrawCAD.tlb ILayers.Add(lNumber, sComment, lColor)
                new_layer = layers_col.Add(int(next_no), str(name), int(color))
            except Exception:
                new_layer = layers_col.Add(name) if layer_no is None else layers_col.Add(name, int(layer_no))
                try:
                    new_layer.Color = int(color)
                except Exception:
                    pass
            try:
                new_layer.Visible = bool(visible)
            except Exception:
                pass
            return self._layer_to_info(
                new_layer,
                next_no,
                default_name=name,
                default_visible=visible,
                default_color=color,
            )

        existing = self.list_layers(doc)
        next_no = layer_no if layer_no is not None else (max((l.layer_no for l in existing), default=0) + 1)
        return self.set_layer_state(next_no, name=name, color=color, visible=visible, document=doc)

    def zoom_view(
        self,
        mode: str = "extents",
        *,
        center_x: Optional[float] = None,
        center_y: Optional[float] = None,
        scale: Optional[float] = None,
        min_x: Optional[float] = None,
        min_y: Optional[float] = None,
        max_x: Optional[float] = None,
        max_y: Optional[float] = None,
        document: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Control the active document's viewport (Zoom Extents, Zoom Window, Zoom Scale/Center)."""
        doc = document or self.get_active_document()
        view = getattr(doc, "View", None)
        views = getattr(doc, "Views", None)
        if view is None and views is not None:
            try:
                if int(getattr(views, "Count", 0) or 0) > 0:
                    view = views.Item(0)
            except Exception:
                view = None
        norm_mode = mode.strip().lower()

        if view is not None:
            if norm_mode in ("extents", "all", "fit"):
                if hasattr(view, "ZoomExtents"):
                    view.ZoomExtents()
                else:
                    if hasattr(view, "AllDraw"):
                        view.AllDraw()
                    if hasattr(view, "Redraw"):
                        view.Redraw()
            elif norm_mode == "window" and None not in (min_x, min_y, max_x, max_y):
                if hasattr(view, "ZoomWindow"):
                    view.ZoomWindow(float(min_x), float(min_y), float(max_x), float(max_y))  # type: ignore[arg-type]
                elif hasattr(view, "ZoomArea"):
                    view.ZoomArea(self._make_dpoint(float(min_x), float(min_y)), self._make_dpoint(float(max_x), float(max_y)))
            elif norm_mode in ("scale", "center"):
                if scale is not None and hasattr(view, "Scale"):
                    view.Scale = float(scale)
                if center_x is not None and center_y is not None and hasattr(view, "SetCenter"):
                    view.SetCenter(float(center_x), float(center_y))

        if norm_mode in ("extents", "all", "fit") and views is not None:
            for mname in ("AllDraw", "Redraw"):
                fn = getattr(views, mname, None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:
                        pass

        return {
            "mode": norm_mode,
            "center": {"x": center_x, "y": center_y} if center_x is not None and center_y is not None else None,
            "scale": scale,
            "window": {"min_x": min_x, "min_y": min_y, "max_x": max_x, "max_y": max_y}
            if None not in (min_x, min_y, max_x, max_y)
            else None,
        }

    # ------------------------------------------------------------------
    # Entity Iteration & Caching (Core DataBase Traversal)
    # ------------------------------------------------------------------
    def _make_PositionRef(self, pos: int) -> Any:
        """Create a `VARIANT(VT_BYREF | VT_I4, int(pos))` or lightweight fallback for tests."""
        try:
            import pythoncom  # type: ignore[import-untyped]
            from win32com.client import VARIANT  # type: ignore[import-untyped]

            return VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, int(pos))
        except ImportError:
            class _MockVariantRef:
                def __init__(self, value: int) -> None:
                    self.value = int(value)

            return _MockVariantRef(int(pos))

    def _iter_database_class_entities(
        self,
        database: Any,
        class_type: int,
    ) -> Iterator[Any]:
        """Iterate over entities of `class_type` in a single `DataBase` using `GetClassTypeHeadPosition`."""
        if not hasattr(database, "GetClassTypeHeadPosition"):
            return

        try:
            pos = int(database.GetClassTypeHeadPosition(int(class_type)))
        except Exception:
            return

        safety_counter = 0
        while pos != 0 and safety_counter < 100_000:
            safety_counter += 1
            pos_ref = self._make_PositionRef(pos)
            try:
                obj = database.GetClassTypeNext(pos_ref, int(class_type))
                next_pos = int(getattr(pos_ref, "value", 0))
            except Exception as exc:
                logger.debug("GetClassTypeNext stopped at pos=%d for class=0x%x: %s", pos, class_type, exc)
                break

            if obj is None:
                break
            yield obj
            if next_pos == pos:
                # Prevent infinite loops if a broken mock forgets to advance pos_ref.value
                break
            pos = next_pos

    def iter_entities(
        self,
        document: Optional[Any] = None,
        class_types: Optional[Sequence[int]] = None,
        *,
        sheet_index: Optional[int] = None,
        include_group_children: bool = True,
    ) -> Iterator[Tuple[str, int, Any, bool]]:
        """Yield `(entity_id, sheet_idx, com_entity, in_group)` across target sheets and class types."""
        doc = document or self.get_active_document()
        target_classes = list(class_types) if class_types else [
            int(ZwClassType.zwPoint),
            int(ZwClassType.zwLine),
            int(ZwClassType.zwCircle),
            int(ZwClassType.zwArc),
            int(ZwClassType.zwPolyline),
            int(ZwClassType.zwText),
            int(ZwClassType.zwDimension),
            int(ZwClassType.zwHatch),
            int(ZwClassType.zwLeader),
            int(ZwClassType.zwGroup),
        ]

        sheet_indices: List[int]
        if sheet_index is not None:
            sheet_indices = [int(sheet_index)]
        else:
            sheets = self.list_sheets(doc)
            sheet_indices = [s.index for s in sheets] if sheets else [0]

        seq = 0
        for s_idx in sheet_indices:
            try:
                self.invoke_dispid(doc, int(KnownDispid.DOC_CHANGE_DATABASE), s_idx)
            except Exception:
                if s_idx != 0:
                    continue

            db = getattr(doc, "DataBase", None)
            if db is None:
                continue

            for ctype in target_classes:
                for obj in self._iter_database_class_entities(db, ctype):
                    seq += 1
                    eid = str(getattr(obj, "Handle", None) or getattr(obj, "Id", None) or f"s{s_idx}_c{ctype:x}_{seq}")
                    self._entity_cache[eid] = obj
                    yield eid, s_idx, obj, False

                    if include_group_children and ctype == self.GROUP_CLASS_TYPE:
                        for child_idx, child in enumerate(self._iter_group_children_recursive(obj)):
                            child_ctype = int(getattr(child, "ClassType", 0) or 0)
                            if class_types and child_ctype not in target_classes:
                                continue
                            seq += 1
                            ceid = str(getattr(child, "Handle", None) or f"{eid}_g{child_idx}_{seq}")
                            self._entity_cache[ceid] = child
                            yield ceid, s_idx, child, True

            # Also check if we asked for specific non-group class types (like zwText) that live inside groups
            if include_group_children and self.GROUP_CLASS_TYPE not in target_classes:
                for grp_obj in self._iter_database_class_entities(db, self.GROUP_CLASS_TYPE):
                    for child_idx, child in enumerate(self._iter_group_children_recursive(grp_obj)):
                        child_ctype = int(getattr(child, "ClassType", 0) or 0)
                        if child_ctype in target_classes:
                            seq += 1
                            ceid = str(getattr(child, "Handle", None) or f"s{s_idx}_grp_c{child_ctype:x}_{child_idx}_{seq}")
                            self._entity_cache[ceid] = child
                            yield ceid, s_idx, child, True

    @classmethod
    def _iter_group_children_recursive(cls, group_obj: Any) -> Iterator[Any]:
        """Recursively iterate child entities inside a `zwGroup` (`0x400`) container."""
        try:
            count = int(getattr(group_obj, "Count", 0))
        except Exception:
            return

        for k in range(count):
            try:
                child = group_obj.Item(k)
                if child is None:
                    continue
                yield child
                if int(getattr(child, "ClassType", 0) or 0) == cls.GROUP_CLASS_TYPE:
                    yield from cls._iter_group_children_recursive(child)
            except Exception:
                continue

    def resolve_entity(self, entity_id: str, document: Optional[Any] = None) -> Any:
        """Look up a COM entity by its `entity_id` from cache or refresh cache if missing."""
        if entity_id in self._entity_cache:
            return self._entity_cache[entity_id]
        for eid, _sidx, obj, _ingrp in self.iter_entities(document=document):
            if eid == entity_id:
                return obj
        raise ZunoCadCOMError(
            f"Entity with ID '{entity_id}' not found in the current document.",
            details={"entity_id": entity_id},
        )

    @staticmethod
    def _safe_attr(obj: Any, *names: str, default: Any = None) -> Any:
        """Read the first available attribute from `obj`, swallowing COM dispatch errors."""
        for name in names:
            try:
                val = getattr(obj, name)
                if val is not None:
                    return val
            except Exception:
                continue
        return default

    def _entity_to_summary(
        self,
        entity_id: str,
        sheet_index: int,
        obj: Any,
        in_group: bool = False,
    ) -> EntitySummary:
        ctype = int(self._safe_attr(obj, "ClassType", default=0) or 0)
        cname = CLASS_TYPE_NAMES.get(ctype, f"ClassType_0x{ctype:x}")
        layer_no = self._safe_attr(obj, "LayerNo")
        color = self._safe_attr(obj, "PenColor", "Color")
        line_type = self._safe_attr(obj, "PenStyle", "LineType")
        line_width = self._safe_attr(obj, "PenWidth", "LineWidth")

        bp_model: Optional[Point2D] = None
        bp = self._safe_attr(obj, "BasePoint")
        if bp is not None and hasattr(bp, "x") and hasattr(bp, "y"):
            bp_model = Point2D(x=float(bp.x), y=float(bp.y))

        props: Dict[str, Any] = {"in_group": in_group}
        bbox: Optional[BoundingBox] = None

        if ctype == int(ZwClassType.zwText):
            txt = str(self._safe_attr(obj, "Text", default=""))
            props["text"] = txt
            props["height"] = self._safe_attr(obj, "Height")
            props["angle"] = self._safe_attr(obj, "Angle")
            if bp_model is not None:
                h = float(props["height"] or 2.5)
                w = max(h, len(txt) * h * 0.6)
                bbox = BoundingBox(
                    min_x=bp_model.x,
                    min_y=bp_model.y,
                    max_x=bp_model.x + w,
                    max_y=bp_model.y + h,
                )
        elif ctype == int(ZwClassType.zwLine):
            sp = self._safe_attr(obj, "Start", "StartPoint")
            ep = self._safe_attr(obj, "End", "EndPoint")
            x1 = float(self._safe_attr(sp, "x") if sp is not None else self._safe_attr(obj, "x1", default=0.0))
            y1 = float(self._safe_attr(sp, "y") if sp is not None else self._safe_attr(obj, "y1", default=0.0))
            x2 = float(self._safe_attr(ep, "x") if ep is not None else self._safe_attr(obj, "x2", default=0.0))
            y2 = float(self._safe_attr(ep, "y") if ep is not None else self._safe_attr(obj, "y2", default=0.0))
            props.update({"x1": x1, "y1": y1, "x2": x2, "y2": y2, "length": math.hypot(x2 - x1, y2 - y1)})
            bp_model = bp_model or Point2D(x=x1, y=y1)
            bbox = BoundingBox(min_x=min(x1, x2), min_y=min(y1, y2), max_x=max(x1, x2), max_y=max(y1, y2))
        elif ctype == int(ZwClassType.zwCircle):
            cp = self._safe_attr(obj, "Center", "CenterPoint") or bp
            cx = float(self._safe_attr(cp, "x") if cp is not None else self._safe_attr(obj, "cx", default=0.0))
            cy = float(self._safe_attr(cp, "y") if cp is not None else self._safe_attr(obj, "cy", default=0.0))
            r = float(self._safe_attr(obj, "Radius", default=0.0))
            props.update({"cx": cx, "cy": cy, "radius": r})
            bp_model = bp_model or Point2D(x=cx, y=cy)
            bbox = BoundingBox(min_x=cx - r, min_y=cy - r, max_x=cx + r, max_y=cy + r)
        elif ctype == int(ZwClassType.zwArc):
            cp = self._safe_attr(obj, "Center", "CenterPoint") or bp
            cx = float(self._safe_attr(cp, "x") if cp is not None else self._safe_attr(obj, "cx", default=0.0))
            cy = float(self._safe_attr(cp, "y") if cp is not None else self._safe_attr(obj, "cy", default=0.0))
            r = float(self._safe_attr(obj, "Radius", default=0.0))
            sa = self._safe_attr(obj, "StartAngle")
            ea = self._safe_attr(obj, "EndAngle")
            if sa is None or ea is None:
                sp = self._safe_attr(obj, "Start")
                ep = self._safe_attr(obj, "End")
                if sa is None and sp is not None and hasattr(sp, "x") and hasattr(sp, "y"):
                    sa = math.degrees(math.atan2(float(sp.y) - cy, float(sp.x) - cx))
                if ea is None and ep is not None and hasattr(ep, "x") and hasattr(ep, "y"):
                    ea = math.degrees(math.atan2(float(ep.y) - cy, float(ep.x) - cx))
            props.update({"cx": cx, "cy": cy, "radius": r, "start_angle": float(sa or 0.0), "end_angle": float(ea or 0.0)})
            bp_model = bp_model or Point2D(x=cx, y=cy)
            bbox = BoundingBox(min_x=cx - r, min_y=cy - r, max_x=cx + r, max_y=cy + r)
        elif ctype == int(ZwClassType.zwPoint):
            cp = self._safe_attr(obj, "Center") or bp
            px = float(self._safe_attr(cp, "x") if cp is not None else self._safe_attr(obj, "x", default=0.0))
            py = float(self._safe_attr(cp, "y") if cp is not None else self._safe_attr(obj, "y", default=0.0))
            props.update({"x": px, "y": py})
            bp_model = bp_model or Point2D(x=px, y=py)
            bbox = BoundingBox(min_x=px, min_y=py, max_x=px, max_y=py)
        elif ctype == int(ZwClassType.zwPolyline):
            pts_coords: List[Tuple[float, float]] = []
            cnt = self._safe_attr(obj, "Count")
            if cnt is not None and hasattr(obj, "Points"):
                for idx in range(int(cnt)):
                    try:
                        pt_item = obj.Points(idx)
                        if pt_item is not None and hasattr(pt_item, "x") and hasattr(pt_item, "y"):
                            pts_coords.append((float(pt_item.x), float(pt_item.y)))
                    except Exception:
                        break
            if not pts_coords:
                raw_pts = self._safe_attr(obj, "Points")
                if isinstance(raw_pts, (list, tuple)):
                    for pt_item in raw_pts:
                        if isinstance(pt_item, (list, tuple)) and len(pt_item) >= 2:
                            pts_coords.append((float(pt_item[0]), float(pt_item[1])))
                        elif hasattr(pt_item, "x") and hasattr(pt_item, "y"):
                            pts_coords.append((float(pt_item.x), float(pt_item.y)))
            props["vertex_count"] = int(cnt) if cnt is not None else len(pts_coords)
            if pts_coords:
                xs = [p[0] for p in pts_coords]
                ys = [p[1] for p in pts_coords]
                bp_model = bp_model or Point2D(x=xs[0], y=ys[0])
                bbox = BoundingBox(min_x=min(xs), min_y=min(ys), max_x=max(xs), max_y=max(ys))
        elif ctype == int(ZwClassType.zwGroup):
            props["count"] = int(self._safe_attr(obj, "Count", default=0) or 0)
            props["name"] = str(self._safe_attr(obj, "Name", default="") or "")

        return EntitySummary(
            entity_id=entity_id,
            class_type=ctype,
            class_name=cname,
            sheet_index=sheet_index,
            layer_no=int(layer_no) if layer_no is not None else None,
            color=int(color) if color is not None else None,
            line_type=int(line_type) if line_type is not None else None,
            line_width=float(line_width) if line_width is not None else None,
            base_point=bp_model,
            bounding_box=bbox,
            properties=props,
        )

    # ------------------------------------------------------------------
    # Group 3: Geometry & Drafting
    # ------------------------------------------------------------------
    def _apply_current_draw_defaults(
        self,
        doc: Any,
        obj: Any,
        *,
        layer_no: Optional[int],
        color: Optional[int],
    ) -> None:
        """Populate `LayerNo`, `PenStyle`, `PenWidth`, `PenColor` from `doc.CurrentDraw` (Photron ICADDB requirement)."""
        cur = self._safe_attr(doc, "CurrentDraw")

        target_layer: Optional[int] = None
        if layer_no is not None:
            target_layer = int(layer_no)
        else:
            cur_layer = self._safe_attr(cur, "LayerNo") if cur is not None else None
            if cur_layer is not None and int(cur_layer) > 0:
                target_layer = int(cur_layer)
            elif int(self._safe_attr(obj, "LayerNo", default=0) or 0) <= 0:
                target_layer = 1

        target_style: Optional[int] = None
        cur_style = self._safe_attr(cur, "PenStyle") if cur is not None else None
        if cur_style is not None:
            target_style = int(cur_style)
        elif self._safe_attr(obj, "PenStyle") is None:
            target_style = 0

        target_width: Optional[int] = None
        cur_width = self._safe_attr(cur, "PenWidth") if cur is not None else None
        if cur_width is not None and int(cur_width) > 0:
            target_width = int(cur_width)
        elif int(self._safe_attr(obj, "PenWidth", default=0) or 0) <= 0:
            target_width = 1  # ZwPenWidth.zwWidthThin

        target_color: Optional[int] = None
        if color is not None:
            target_color = int(color)
        elif cur is not None:
            cur_color = self._safe_attr(cur, "PenColor", "Color")
            if cur_color is not None:
                target_color = int(cur_color)

        for attr_name, val in (
            ("LayerNo", target_layer),
            ("PenStyle", target_style),
            ("PenWidth", target_width),
        ):
            if val is not None:
                try:
                    setattr(obj, attr_name, val)
                except Exception:
                    pass

        if target_color is not None:
            for attr_name in ("PenColor", "Color"):
                try:
                    setattr(obj, attr_name, target_color)
                    break
                except Exception:
                    pass

    def _create_geometry_entity(
        self,
        factory_method_names: Sequence[str],
        class_type: int,
        args: tuple[Any, ...],
        fallback_attrs: Dict[str, Any],
        *,
        layer_no: Optional[int] = None,
        color: Optional[int] = None,
        document: Optional[Any] = None,
        drawcad_builder: Optional[Callable[[Any, Any], Any]] = None,
    ) -> EntitySummary:
        """Create a geometric/annotation entity on `document.DataBase` and validate it."""
        doc = document or self.get_active_document()
        db = getattr(doc, "DataBase", None)
        if db is None:
            raise ZunoCadCOMError("Active document has no DataBase property.")

        created_obj = None
        used_icaddb_add = False
        for mname in factory_method_names:
            fn = getattr(db, mname, None)
            if callable(fn):
                created_obj = fn(*args)
                break

        if created_obj is None and drawcad_builder is not None and callable(getattr(db, "Add", None)):
            created_obj = drawcad_builder(doc, db)
            self._apply_current_draw_defaults(doc, created_obj, layer_no=layer_no, color=color)

            validate_fn = getattr(created_obj, "Validate", None)
            if callable(validate_fn):
                if validate_fn(doc) is False:
                    raise ZunoCadCOMError(
                        f"Entity validation failed before DataBase.Add() for class 0x{class_type:x}.",
                        details={
                            "class_type": class_type,
                            "layer_no": self._safe_attr(created_obj, "LayerNo"),
                            "pen_width": self._safe_attr(created_obj, "PenWidth"),
                            "pen_style": self._safe_attr(created_obj, "PenStyle"),
                            "pen_color": self._safe_attr(created_obj, "PenColor", "Color"),
                        },
                    )

            add_res = db.Add(created_obj)
            if (add_res is None or add_res is False) and class_type == int(ZwClassType.zwPoint):
                add_guide_fn = getattr(db, "AddGuide", None)
                if callable(add_guide_fn):
                    add_res = add_guide_fn(created_obj)

            if add_res is None or add_res is False:
                raise ZunoCadCOMError(
                    f"DataBase.Add() rejected entity of class 0x{class_type:x} (returned {add_res!r}).",
                    details={
                        "class_type": class_type,
                        "layer_no": self._safe_attr(created_obj, "LayerNo"),
                        "pen_width": self._safe_attr(created_obj, "PenWidth"),
                        "pen_style": self._safe_attr(created_obj, "PenStyle"),
                        "pen_color": self._safe_attr(created_obj, "PenColor", "Color"),
                    },
                )

            if not isinstance(add_res, (bool, int)):
                created_obj = add_res
            used_icaddb_add = True

            if not getattr(self, "_redraw_suspended", False):
                self._redraw(doc)

        if created_obj is None:
            raise ZunoCadCOMError(
                f"DataBase does not expose any of the creation methods {factory_method_names}."
            )

        if not used_icaddb_add:
            with safe_entity_edit(created_obj, doc):
                for k, v in fallback_attrs.items():
                    if v is not None and hasattr(created_obj, k):
                        try:
                            setattr(created_obj, k, v)
                        except Exception:
                            pass
                if layer_no is not None:
                    try:
                        created_obj.LayerNo = int(layer_no)
                    except Exception:
                        pass
                if color is not None:
                    try:
                        created_obj.Color = int(color)
                    except Exception:
                        pass

        eid = str(
            getattr(created_obj, "Handle", None)
            or getattr(created_obj, "Id", None)
            or f"s{self._active_sheet_index}_c{class_type:x}_new_{len(self._entity_cache) + 1}"
        )
        self._entity_cache[eid] = created_obj
        return self._entity_to_summary(eid, self._active_sheet_index, created_obj)

    @staticmethod
    def _redraw(doc: Any) -> None:
        views = getattr(doc, "Views", None)
        if views is not None and callable(getattr(views, "Redraw", None)):
            try:
                views.Redraw()
            except Exception:
                pass

    @contextlib.contextmanager
    def suspend_redraw(self) -> Iterator[None]:
        """Skip the per-entity view redraw during bulk creation and redraw once at the end."""
        previous = getattr(self, "_redraw_suspended", False)
        self._redraw_suspended = True
        try:
            yield
        finally:
            self._redraw_suspended = previous
            if not previous:
                self._redraw(self.get_active_document())

    def supports_bulk_draw(self) -> bool:
        """True when the active `DataBase` accepts coclass objects through `Add`."""
        db = getattr(self.get_active_document(), "DataBase", None)
        return callable(getattr(db, "Add", None)) and not callable(getattr(db, "AddLine", None))

    def draw_bulk(
        self,
        lines: Sequence[Tuple[float, float, float, float]],
        circles: Sequence[Tuple[float, float, float]],
        texts: Sequence[Mapping[str, Any]],
        *,
        layer_no: int = 1,
        color: int = 0,
        font_name: Optional[str] = None,
    ) -> Tuple[int, int, int]:
        """Add many lines, circles and texts with a thin solid pen, redrawing once at the end.

        Much faster than `draw_line` & co: no per-entity summary, cache entry or redraw.
        Each text is a mapping with `text`, `x`, `y`, `height` and optional `width`, `angle`.
        """
        doc = self.get_active_document()
        db = doc.DataBase

        def _add(obj: Any) -> None:
            obj.LayerNo = int(layer_no)
            obj.PenStyle = 0
            obj.PenWidth = 1
            obj.PenColor = int(color)
            if obj.Validate(doc) is False:
                raise ZunoCadCOMError("Entity validation failed during bulk draw.")
            result = db.Add(obj)
            if result is None or result is False:
                raise ZunoCadCOMError("DataBase.Add() rejected an entity during bulk draw.")

        try:
            for x1, y1, x2, y2 in lines:
                obj = self._dispatch_coclass("zwDrawCAD.LineData")
                self._set_dpoint_prop(obj, "Start", x1, y1)
                self._set_dpoint_prop(obj, "End", x2, y2)
                _add(obj)
            for cx, cy, radius in circles:
                obj = self._dispatch_coclass("zwDrawCAD.CircleData")
                self._set_dpoint_prop(obj, "Center", cx, cy)
                obj.Radius = float(radius)
                _add(obj)
            for item in texts:
                obj = self._dispatch_coclass("zwDrawCAD.TextData")
                obj.SetDocFontParam(doc)
                obj.Text = str(item["text"])
                self._set_dpoint_prop(obj, "BasePoint", item["x"], item["y"])
                obj.Height = float(item["height"])
                obj.Width = float(item.get("width") or item["height"])
                obj.Angle = float(item.get("angle", 0.0))
                if font_name:
                    obj.FaceName = str(font_name)
                _add(obj)
        finally:
            self._redraw(doc)
        return (len(lines), len(circles), len(texts))

    @staticmethod
    def _dispatch_coclass(prog_id: str) -> Any:
        """Instantiate a `zwDrawCAD.*` coclass via COM Dispatch."""
        import win32com.client  # type: ignore[import-untyped]

        return win32com.client.Dispatch(prog_id)

    def _make_dpoint(self, x: float, y: float) -> Any:
        """Create a `zwDrawCAD.DPoint` COM object at `(x, y)`."""
        pt = self._dispatch_coclass("zwDrawCAD.DPoint")
        pt.x = float(x)
        pt.y = float(y)
        return pt

    def _set_dpoint_prop(self, obj: Any, attr: str, x: float, y: float) -> None:
        """Set a `DPoint` property (`Start`, `End`, `Center`, `BasePoint`) across COM bindings."""
        fx, fy = float(x), float(y)
        pt = self._make_dpoint(fx, fy)
        try:
            setattr(obj, attr, pt)
            return
        except Exception:
            pass

        # Early-bound TypeLib dispatch handles IDPoint* propput cleanly when dynamic fails.
        try:
            import win32com.client  # type: ignore[import-untyped]

            early_obj = win32com.client.gencache.EnsureDispatch(obj)
            early_pt = win32com.client.gencache.EnsureDispatch(pt)
            setattr(early_obj, attr, early_pt)
            return
        except Exception:
            pass

        # Some COM servers require DISPATCH_PROPERTYPUTREF for object-typed properties.
        if hasattr(obj, "_oleobj_"):
            try:
                import pythoncom  # type: ignore[import-untyped]

                dispid = obj._oleobj_.GetIDsOfNames(attr)
                obj._oleobj_.Invoke(dispid, 0, pythoncom.DISPATCH_PROPERTYPUTREF, 0, pt)
                return
            except Exception:
                pass

        # Fallback: mutate existing DPoint in-place and verify the object retained the change.
        existing = getattr(obj, attr, None)
        if existing is not None and hasattr(existing, "x") and hasattr(existing, "y"):
            existing.x = fx
            existing.y = fy
            verify = getattr(obj, attr, None)
            if (
                verify is not None
                and abs(float(verify.x) - fx) < 1e-6
                and abs(float(verify.y) - fy) < 1e-6
            ):
                return

        raise ZunoCadCOMError(f"Failed to set DPoint property '{attr}' on {type(obj).__name__}.")

    def _make_dpoints(self, points: Sequence[Tuple[float, float]]) -> Any:
        """Create a `zwDrawCAD.DPoints` collection from `(x, y)` tuples."""
        pts = self._dispatch_coclass("zwDrawCAD.DPoints")
        for px, py in points:
            pts.Add(float(px), float(py))
        return pts

    def draw_line(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        *,
        layer_no: Optional[int] = None,
        color: Optional[int] = None,
        document: Optional[Any] = None,
    ) -> EntitySummary:
        """Draw a 2D line segment from `(x1, y1)` to `(x2, y2)`."""
        def _build(_doc: Any, _db: Any) -> Any:
            obj = self._dispatch_coclass("zwDrawCAD.LineData")
            self._set_dpoint_prop(obj, "Start", x1, y1)
            self._set_dpoint_prop(obj, "End", x2, y2)
            return obj

        return self._create_geometry_entity(
            ("AddLine", "CreateLine"),
            int(ZwClassType.zwLine),
            (float(x1), float(y1), float(x2), float(y2)),
            {"x1": float(x1), "y1": float(y1), "x2": float(x2), "y2": float(y2)},
            layer_no=layer_no,
            color=color,
            document=document,
            drawcad_builder=_build,
        )

    def draw_polyline(
        self,
        points: Sequence[Tuple[float, float] | Sequence[float] | Point2D],
        *,
        closed: bool = False,
        layer_no: Optional[int] = None,
        color: Optional[int] = None,
        document: Optional[Any] = None,
    ) -> EntitySummary:
        """Draw a 2D polyline through a sequence of `(x, y)` vertices."""
        norm_pts: List[Tuple[float, float]] = []
        for p in points:
            if isinstance(p, Point2D):
                norm_pts.append((float(p.x), float(p.y)))
            elif len(p) >= 2:
                norm_pts.append((float(p[0]), float(p[1])))
        if len(norm_pts) < 2:
            raise ZunoCadValidationError("Polyline requires at least 2 points.")

        def _build(_doc: Any, _db: Any) -> Any:
            pts_list = list(norm_pts)
            if closed and pts_list[-1] != pts_list[0]:
                pts_list.append(pts_list[0])
            obj = self._dispatch_coclass("zwDrawCAD.PolyLineData")
            obj.Create(0, self._make_dpoints(pts_list))
            return obj

        return self._create_geometry_entity(
            ("AddPolyline", "CreatePolyline"),
            int(ZwClassType.zwPolyline),
            (norm_pts, bool(closed)),
            {"Points": norm_pts, "Closed": bool(closed)},
            layer_no=layer_no,
            color=color,
            document=document,
            drawcad_builder=_build,
        )

    def draw_rectangle(
        self,
        x: float,
        y: float,
        width: float,
        height: float,
        *,
        layer_no: Optional[int] = None,
        color: Optional[int] = None,
        document: Optional[Any] = None,
    ) -> EntitySummary:
        """Draw an axis-aligned rectangle with corner `(x, y)` and dimensions `(width, height)`."""
        if width <= 0 or height <= 0:
            raise ZunoCadValidationError("Rectangle width and height must be positive.")
        pts = [
            (float(x), float(y)),
            (float(x + width), float(y)),
            (float(x + width), float(y + height)),
            (float(x), float(y + height)),
        ]
        return self.draw_polyline(pts, closed=True, layer_no=layer_no, color=color, document=document)

    def draw_circle(
        self,
        cx: float,
        cy: float,
        radius: float,
        *,
        layer_no: Optional[int] = None,
        color: Optional[int] = None,
        document: Optional[Any] = None,
    ) -> EntitySummary:
        """Draw a 2D circle with center `(cx, cy)` and `radius`."""
        if radius <= 0:
            raise ZunoCadValidationError("Circle radius must be > 0.")

        def _build(_doc: Any, _db: Any) -> Any:
            obj = self._dispatch_coclass("zwDrawCAD.CircleData")
            self._set_dpoint_prop(obj, "Center", cx, cy)
            obj.Radius = float(radius)
            return obj

        return self._create_geometry_entity(
            ("AddCircle", "CreateCircle"),
            int(ZwClassType.zwCircle),
            (float(cx), float(cy), float(radius)),
            {"cx": float(cx), "cy": float(cy), "Radius": float(radius)},
            layer_no=layer_no,
            color=color,
            document=document,
            drawcad_builder=_build,
        )

    def draw_arc(
        self,
        cx: float,
        cy: float,
        radius: float,
        start_angle: float,
        end_angle: float,
        *,
        layer_no: Optional[int] = None,
        color: Optional[int] = None,
        document: Optional[Any] = None,
    ) -> EntitySummary:
        """Draw a 2D circular arc centered at `(cx, cy)`."""
        if radius <= 0:
            raise ZunoCadValidationError("Arc radius must be > 0.")

        def _build(_doc: Any, _db: Any) -> Any:
            obj = self._dispatch_coclass("zwDrawCAD.ArcData")
            self._set_dpoint_prop(obj, "Center", cx, cy)
            obj.Radius = float(radius)
            sr = math.radians(float(start_angle))
            er = math.radians(float(end_angle))
            self._set_dpoint_prop(obj, "Start", cx + radius * math.cos(sr), cy + radius * math.sin(sr))
            self._set_dpoint_prop(obj, "End", cx + radius * math.cos(er), cy + radius * math.sin(er))
            return obj

        return self._create_geometry_entity(
            ("AddArc", "CreateArc"),
            int(ZwClassType.zwArc),
            (float(cx), float(cy), float(radius), float(start_angle), float(end_angle)),
            {
                "cx": float(cx),
                "cy": float(cy),
                "Radius": float(radius),
                "StartAngle": float(start_angle),
                "EndAngle": float(end_angle),
            },
            layer_no=layer_no,
            color=color,
            document=document,
            drawcad_builder=_build,
        )

    def draw_point(
        self,
        x: float,
        y: float,
        *,
        layer_no: Optional[int] = None,
        color: Optional[int] = None,
        document: Optional[Any] = None,
    ) -> EntitySummary:
        """Draw a 2D point entity at `(x, y)`."""
        def _build(_doc: Any, _db: Any) -> Any:
            obj = self._dispatch_coclass("zwDrawCAD.PointData")
            self._set_dpoint_prop(obj, "Center", x, y)
            return obj

        return self._create_geometry_entity(
            ("AddPoint", "CreatePoint"),
            int(ZwClassType.zwPoint),
            (float(x), float(y)),
            {"x": float(x), "y": float(y)},
            layer_no=layer_no,
            color=color,
            document=document,
            drawcad_builder=_build,
        )

    def create_hatch(
        self,
        boundary_points: Sequence[Tuple[float, float] | Sequence[float] | Point2D],
        pattern: str = "ANSI31",
        *,
        scale: float = 1.0,
        angle: float = 0.0,
        layer_no: Optional[int] = None,
        color: Optional[int] = None,
        document: Optional[Any] = None,
    ) -> EntitySummary:
        """Create a hatched region bounded by `boundary_points`."""
        norm_pts: List[Tuple[float, float]] = []
        for p in boundary_points:
            if isinstance(p, Point2D):
                norm_pts.append((float(p.x), float(p.y)))
            elif len(p) >= 2:
                norm_pts.append((float(p[0]), float(p[1])))
        if len(norm_pts) < 3:
            raise ZunoCadValidationError("Hatch boundary requires at least 3 vertices.")

        def _build(doc: Any, _db: Any) -> Any:
            hparam = self._dispatch_coclass("zwDrawCAD.HatchParam")
            obj = self._dispatch_coclass("zwDrawCAD.HatchData")
            obj.CreateFromPoints(doc, hparam, 1, self._make_dpoints(norm_pts))
            return obj

        return self._create_geometry_entity(
            ("AddHatch", "CreateHatch"),
            int(ZwClassType.zwHatch),
            (norm_pts, str(pattern)),
            {"Pattern": str(pattern), "Scale": float(scale), "Angle": float(angle)},
            layer_no=layer_no,
            color=color,
            document=document,
            drawcad_builder=_build,
        )

    # ------------------------------------------------------------------
    # Group 4: Annotation & Dimension (TextData, Dimension, Leader)
    # ------------------------------------------------------------------
    def list_texts(
        self,
        document: Optional[Any] = None,
        *,
        sheet_index: Optional[int] = None,
        include_groups: bool = True,
        pattern: Optional[str] = None,
    ) -> List[TextEntityData]:
        """Read all `TextData` (`0x20`) entities from the document, including inside `zwGroup`."""
        regex = re.compile(pattern) if pattern else None
        results: List[TextEntityData] = []
        for eid, s_idx, obj, in_grp in self.iter_entities(
            document=document,
            class_types=[self.TEXT_CLASS_TYPE],
            sheet_index=sheet_index,
            include_group_children=include_groups,
        ):
            txt = str(getattr(obj, "Text", ""))
            if regex and not regex.search(txt):
                continue

            bp = getattr(obj, "BasePoint", None)
            x = float(getattr(bp, "x", 0.0)) if bp is not None else 0.0
            y = float(getattr(bp, "y", 0.0)) if bp is not None else 0.0

            ax, ay = None, None
            if hasattr(obj, "BasePoints"):
                try:
                    apt = obj.BasePoints(0)
                    ax = float(apt.x)
                    ay = float(apt.y)
                except Exception:
                    pass

            results.append(
                TextEntityData(
                    entity_id=eid,
                    text=txt,
                    x=x,
                    y=y,
                    anchor_x=ax,
                    anchor_y=ay,
                    height=float(getattr(obj, "Height", 0.0)) if hasattr(obj, "Height") else None,
                    width=float(getattr(obj, "Width", 0.0)) if hasattr(obj, "Width") else None,
                    angle=float(getattr(obj, "Angle", 0.0)) if hasattr(obj, "Angle") else None,
                    font_name=(
                        str(getattr(obj, "FaceName", "") or getattr(obj, "FontName", ""))
                        if (hasattr(obj, "FaceName") or hasattr(obj, "FontName"))
                        else None
                    ),
                    layer_no=int(getattr(obj, "LayerNo", 0)) if hasattr(obj, "LayerNo") else None,
                    sheet_index=s_idx,
                    in_group=in_grp,
                )
            )
        return results

    def find_text_at_point(
        self,
        target_x: float,
        target_y: float,
        *,
        tolerance: float = 1.0,
        sheet_index: Optional[int] = None,
        document: Optional[Any] = None,
    ) -> Optional[TextEntityData]:
        """Find the `TextData` entity whose `BasePoint` is closest to `(target_x, target_y)` within `tolerance`."""
        best: Optional[TextEntityData] = None
        min_dist = float("inf")
        for item in self.list_texts(document=document, sheet_index=sheet_index):
            dist = math.hypot(item.x - target_x, item.y - target_y)
            if dist <= tolerance and dist < min_dist:
                min_dist = dist
                best = item
        return best

    def add_text(
        self,
        text: str,
        x: float,
        y: float,
        *,
        height: float = 2.5,
        angle: float = 0.0,
        font_name: Optional[str] = None,
        layer_no: Optional[int] = None,
        color: Optional[int] = None,
        document: Optional[Any] = None,
    ) -> TextEntityData:
        """Add a new `TextData` entity at `(x, y)`."""
        if not text:
            raise ZunoCadValidationError("Text content must not be empty.")

        def _build(doc: Any, _db: Any) -> Any:
            obj = self._dispatch_coclass("zwDrawCAD.TextData")
            try:
                obj.SetDocFontParam(doc)
            except Exception:
                pass
            obj.Text = str(text)
            self._set_dpoint_prop(obj, "BasePoint", x, y)
            obj.Height = float(height)
            try:
                obj.Width = float(height)
            except Exception:
                pass
            obj.Angle = float(angle)
            if font_name:
                try:
                    obj.FaceName = str(font_name)
                except Exception:
                    pass
            return obj

        summary = self._create_geometry_entity(
            ("AddText", "CreateText"),
            self.TEXT_CLASS_TYPE,
            (str(text), float(x), float(y), float(height), float(angle)),
            {
                "Text": str(text),
                "Height": float(height),
                "Angle": float(angle),
                "FontName": font_name,
            },
            layer_no=layer_no,
            color=color,
            document=document,
            drawcad_builder=_build,
        )
        return TextEntityData(
            entity_id=summary.entity_id,
            text=str(text),
            x=float(x),
            y=float(y),
            height=float(height),
            angle=float(angle),
            font_name=font_name,
            layer_no=summary.layer_no,
            sheet_index=summary.sheet_index,
            in_group=False,
        )

    def find_replace_texts(
        self,
        replacements: Mapping[str, str],
        *,
        exact_match: bool = False,
        anchor_mode: str = "left_bottom",
        sheet_index: Optional[int] = None,
        auto_save: bool = False,
        document: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Find and replace text across `TextData` entities (including inside `zwGroup`) with anchor adjustment."""
        valid_reps = {str(k): str(v) for k, v in replacements.items() if k and v is not None and k != v}
        if not valid_reps:
            return {"modified_entities": 0, "total_occurrences": 0, "details": []}

        doc = document or self.get_active_document()
        modified_entities = 0
        total_occurrences = 0
        details: List[Dict[str, Any]] = []

        for eid, s_idx, text_obj, in_grp in self.iter_entities(
            document=doc,
            class_types=[self.TEXT_CLASS_TYPE],
            sheet_index=sheet_index,
            include_group_children=True,
        ):
            current = getattr(text_obj, "Text", None)
            if not isinstance(current, str):
                continue

            new_val = current
            occ_here = 0
            if exact_match:
                if current in valid_reps:
                    new_val = valid_reps[current]
                    occ_here = 1
            else:
                for old_str, rep_str in valid_reps.items():
                    if old_str in new_val:
                        cnt = new_val.count(old_str)
                        new_val = new_val.replace(old_str, rep_str)
                        occ_here += cnt

            if occ_here == 0 or new_val == current:
                continue

            old_anchor = self._get_text_anchor_point(text_obj, anchor_mode)
            with safe_entity_edit(text_obj, doc):
                text_obj.Text = new_val
                self._apply_text_anchor_adjustment(text_obj, anchor_mode, old_anchor)

            modified_entities += 1
            total_occurrences += occ_here
            details.append(
                {
                    "entity_id": eid,
                    "sheet_index": s_idx,
                    "in_group": in_grp,
                    "old_text": current,
                    "new_text": new_val,
                    "occurrences": occ_here,
                }
            )

        save_result = None
        if auto_save and modified_entities > 0:
            save_result = self.save_document(doc)

        return {
            "modified_entities": modified_entities,
            "total_occurrences": total_occurrences,
            "anchor_mode": anchor_mode,
            "details": details,
            "save_result": save_result,
        }

    @staticmethod
    def _get_text_anchor_point(
        text_object: Any,
        anchor_mode: str,
    ) -> Optional[Tuple[float, float]]:
        """Capture initial `BasePoints(0)` (left-bottom anchor) or center before modifying text."""
        if anchor_mode not in ("left_bottom", "center"):
            return None
        try:
            if hasattr(text_object, "BasePoints"):
                pt = text_object.BasePoints(0)
                return (float(pt.x), float(pt.y))
        except Exception:
            pass
        return None

    @staticmethod
    def _apply_text_anchor_adjustment(
        text_object: Any,
        anchor_mode: str,
        old_point: Optional[Tuple[float, float]],
    ) -> None:
        """Translate `text_object` via `Move(dx, dy)` to preserve `left_bottom` anchor after text edit."""
        if not old_point or anchor_mode != "left_bottom":
            return
        try:
            new_pt = text_object.BasePoints(0)
            dx = old_point[0] - float(new_pt.x)
            dy = old_point[1] - float(new_pt.y)
            if abs(dx) > 1e-4 or abs(dy) > 1e-4:
                text_object.Move(dx, dy)
        except Exception as exc:
            logger.debug("Text anchor adjustment skipped: %s", exc)

    def add_dimension_linear(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        text_x: float,
        text_y: float,
        *,
        layer_no: Optional[int] = None,
        color: Optional[int] = None,
        document: Optional[Any] = None,
    ) -> EntitySummary:
        """Add a linear dimension between `(x1, y1)` and `(x2, y2)` with dimension line passing through `(text_x, text_y)`."""
        return self._create_geometry_entity(
            ("AddDimensionLinear", "CreateDimensionLinear", "AddDimension"),
            int(ZwClassType.zwDimension),
            (float(x1), float(y1), float(x2), float(y2), float(text_x), float(text_y)),
            {
                "x1": float(x1),
                "y1": float(y1),
                "x2": float(x2),
                "y2": float(y2),
                " measurement": math.hypot(x2 - x1, y2 - y1),
            },
            layer_no=layer_no,
            color=color,
            document=document,
        )

    def add_leader(
        self,
        points: Sequence[Tuple[float, float] | Sequence[float] | Point2D],
        text: str = "",
        *,
        layer_no: Optional[int] = None,
        color: Optional[int] = None,
        document: Optional[Any] = None,
    ) -> EntitySummary:
        """Add a leader callout arrow with optional annotation text."""
        norm_pts: List[Tuple[float, float]] = []
        for p in points:
            if isinstance(p, Point2D):
                norm_pts.append((float(p.x), float(p.y)))
            elif len(p) >= 2:
                norm_pts.append((float(p[0]), float(p[1])))
        if len(norm_pts) < 2:
            raise ZunoCadValidationError("Leader requires at least 2 points.")

        return self._create_geometry_entity(
            ("AddLeader", "CreateLeader"),
            int(ZwClassType.zwLeader),
            (norm_pts, str(text)),
            {"Points": norm_pts, "Text": str(text)},
            layer_no=layer_no,
            color=color,
            document=document,
        )

    # ------------------------------------------------------------------
    # Group 5: Entity Modification (Move, Copy, Rotate, Scale, Delete, Groups)
    # ------------------------------------------------------------------
    def move_entities(
        self,
        entity_ids: Sequence[str],
        dx: float,
        dy: float,
        *,
        document: Optional[Any] = None,
    ) -> List[EntitySummary]:
        """Translate one or more entities by `(dx, dy)` inside `safe_entity_edit`."""
        doc = document or self.get_active_document()
        updated: List[EntitySummary] = []
        for eid in entity_ids:
            obj = self.resolve_entity(eid, doc)
            with safe_entity_edit(obj, doc):
                obj.Move(float(dx), float(dy))
            updated.append(self._entity_to_summary(eid, self._active_sheet_index, obj))
        return updated

    def rotate_entities(
        self,
        entity_ids: Sequence[str],
        center_x: float,
        center_y: float,
        angle_deg: float,
        *,
        document: Optional[Any] = None,
    ) -> List[EntitySummary]:
        """Rotate one or more entities around `(center_x, center_y)` by `angle_deg` degrees."""
        doc = document or self.get_active_document()
        updated: List[EntitySummary] = []
        for eid in entity_ids:
            obj = self.resolve_entity(eid, doc)
            with safe_entity_edit(obj, doc):
                if hasattr(obj, "_oleobj_"):
                    obj.Rotate(self._make_dpoint(center_x, center_y), float(angle_deg))
                else:
                    try:
                        obj.Rotate(float(center_x), float(center_y), float(angle_deg))
                    except TypeError:
                        obj.Rotate(self._make_dpoint(center_x, center_y), float(angle_deg))
            updated.append(self._entity_to_summary(eid, self._active_sheet_index, obj))
        return updated

    def scale_entities(
        self,
        entity_ids: Sequence[str],
        center_x: float,
        center_y: float,
        scale_factor: float,
        *,
        document: Optional[Any] = None,
    ) -> List[EntitySummary]:
        """Scale one or more entities around `(center_x, center_y)` by `scale_factor`."""
        if scale_factor <= 0:
            raise ZunoCadValidationError("scale_factor must be > 0.")
        doc = document or self.get_active_document()
        updated: List[EntitySummary] = []
        for eid in entity_ids:
            obj = self.resolve_entity(eid, doc)
            with safe_entity_edit(obj, doc):
                obj.Scale(float(center_x), float(center_y), float(scale_factor))
            updated.append(self._entity_to_summary(eid, self._active_sheet_index, obj))
        return updated

    def copy_entities(
        self,
        entity_ids: Sequence[str],
        dx: float,
        dy: float,
        *,
        document: Optional[Any] = None,
    ) -> List[EntitySummary]:
        """Duplicate one or more entities with translation offset `(dx, dy)`."""
        doc = document or self.get_active_document()
        db = getattr(doc, "DataBase", None)
        created: List[EntitySummary] = []
        for eid in entity_ids:
            obj = self.resolve_entity(eid, doc)
            if not hasattr(obj, "Copy"):
                raise ZunoCadCOMError(f"Entity '{eid}' does not support Copy().")
            try:
                clone = obj.Copy(float(dx), float(dy))
                with safe_entity_edit(clone, doc):
                    pass
            except Exception:
                # DrawCAD.tlb IPrimitive.Copy() takes 0 args, then Move(dx, dy) + db.Add(clone)
                clone = obj.Copy()
                if clone is None:
                    raise ZunoCadCOMError(f"Copy() returned None for entity '{eid}'.")
                if hasattr(clone, "Move"):
                    clone.Move(float(dx), float(dy))
                if db is not None and callable(getattr(db, "Add", None)):
                    db.Add(clone)
            if clone is None:
                raise ZunoCadCOMError(f"Copy() returned None for entity '{eid}'.")
            new_id = f"{eid}_copy_{len(self._entity_cache) + 1}"
            self._entity_cache[new_id] = clone
            created.append(self._entity_to_summary(new_id, self._active_sheet_index, clone))
        return created

    def delete_entities(
        self,
        entity_ids: Sequence[str],
        *,
        document: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Remove specified CAD entities inside the drawing database (does NOT delete any disk files)."""
        doc = document or self.get_active_document()
        db = getattr(doc, "DataBase", None)
        deleted_ids: List[str] = []
        for eid in entity_ids:
            obj = self.resolve_entity(eid, doc)
            if hasattr(obj, "Delete"):
                obj.Edit = True
                try:
                    obj.Delete()
                finally:
                    try:
                        obj.Edit = False
                    except Exception:
                        pass
            elif db is not None and hasattr(db, "DeleteEntity"):
                db.DeleteEntity(obj)
            elif db is not None and hasattr(db, "RemoveSelect") and hasattr(db, "SelectAll"):
                db.SelectAll(False)
                obj.Selected = True
                db.RemoveSelect()
            else:
                raise ZunoCadCOMError(f"Entity '{eid}' does not support Delete().")
            self._entity_cache.pop(eid, None)
            deleted_ids.append(eid)
        return {"deleted_count": len(deleted_ids), "deleted_entity_ids": deleted_ids}

    def inspect_groups(
        self,
        document: Optional[Any] = None,
        *,
        sheet_index: Optional[int] = None,
    ) -> List[GroupEntityData]:
        """Inspect all `zwGroup` (`0x400`) containers and their nested child entities/texts."""
        doc = document or self.get_active_document()
        groups_out: List[GroupEntityData] = []
        for eid, s_idx, grp_obj, _ in self.iter_entities(
            document=doc,
            class_types=[self.GROUP_CLASS_TYPE],
            sheet_index=sheet_index,
            include_group_children=False,
        ):
            name = str(getattr(grp_obj, "Name", "") or f"Group_{eid}")
            child_count = int(getattr(grp_obj, "Count", 0) or 0)
            nested_texts: List[TextEntityData] = []
            class_counts: Dict[str, int] = {}

            for idx, child in enumerate(self._iter_group_children_recursive(grp_obj)):
                ctype = int(getattr(child, "ClassType", 0) or 0)
                cname = CLASS_TYPE_NAMES.get(ctype, f"0x{ctype:x}")
                class_counts[cname] = class_counts.get(cname, 0) + 1
                if ctype == self.TEXT_CLASS_TYPE:
                    bp = getattr(child, "BasePoint", None)
                    nested_texts.append(
                        TextEntityData(
                            entity_id=f"{eid}_child_{idx}",
                            text=str(getattr(child, "Text", "")),
                            x=float(getattr(bp, "x", 0.0)) if bp is not None else 0.0,
                            y=float(getattr(bp, "y", 0.0)) if bp is not None else 0.0,
                            sheet_index=s_idx,
                            in_group=True,
                        )
                    )

            groups_out.append(
                GroupEntityData(
                    entity_id=eid,
                    name=name,
                    sheet_index=s_idx,
                    child_count=child_count,
                    nested_texts=nested_texts,
                    child_class_counts=class_counts,
                )
            )
        return groups_out

    # ------------------------------------------------------------------
    # Group 6: Query, Filtering, Measurement & BOM/Xref Extraction
    # ------------------------------------------------------------------
    def query_entities(
        self,
        *,
        class_filter: Optional[Sequence[str | int]] = None,
        layer_no: Optional[int] = None,
        bounding_box: Optional[BoundingBox] = None,
        sheet_index: Optional[int] = None,
        include_group_children: bool = True,
        document: Optional[Any] = None,
    ) -> List[EntitySummary]:
        """Filter entities by `ZwClassType` (name or int), `layer_no`, and 2D `bounding_box`."""
        resolved_classes: Optional[List[int]] = None
        if class_filter:
            resolved_classes = []
            for item in class_filter:
                if isinstance(item, int):
                    resolved_classes.append(item)
                else:
                    key = str(item).strip().lower()
                    if key in NAME_TO_CLASS_TYPE:
                        resolved_classes.append(NAME_TO_CLASS_TYPE[key])
                    elif key.startswith("0x"):
                        resolved_classes.append(int(key, 16))
                    else:
                        raise ZunoCadValidationError(f"Unknown CAD class type filter: '{item}'")

        summaries: List[EntitySummary] = []
        for eid, s_idx, obj, in_grp in self.iter_entities(
            document=document,
            class_types=resolved_classes,
            sheet_index=sheet_index,
            include_group_children=include_group_children,
        ):
            summary = self._entity_to_summary(eid, s_idx, obj, in_group=in_grp)
            if layer_no is not None and summary.layer_no != layer_no:
                continue
            if bounding_box is not None:
                if summary.base_point is not None and not bounding_box.contains(summary.base_point):
                    continue
            summaries.append(summary)
        return summaries

    def get_entity_detail(self, entity_id: str, document: Optional[Any] = None) -> Dict[str, Any]:
        """Return both the high-level `EntitySummary` and COM introspection details for `entity_id`."""
        doc = document or self.get_active_document()
        obj = self.resolve_entity(entity_id, doc)
        summary = self._entity_to_summary(entity_id, self._active_sheet_index, obj)
        return {
            "summary": summary.model_dump(),
            "com_introspection": introspect_com_object(obj, max_members=100),
        }

    @staticmethod
    def measure_geometry(
        points: Sequence[Tuple[float, float] | Sequence[float] | Point2D],
    ) -> Dict[str, Any]:
        """Compute Euclidean distance, total path length, polygon perimeter, area (Shoelace formula), and bounding box."""
        pts: List[Point2D] = []
        for p in points:
            if isinstance(p, Point2D):
                pts.append(p)
            elif len(p) >= 2:
                pts.append(Point2D(x=float(p[0]), y=float(p[1])))

        if len(pts) < 2:
            raise ZunoCadValidationError("At least 2 points are required for geometry measurement.")

        direct_distance = pts[0].distance_to(pts[-1])
        segment_lengths = [pts[i].distance_to(pts[i + 1]) for i in range(len(pts) - 1)]
        path_length = sum(segment_lengths)
        closed_perimeter = path_length + (pts[-1].distance_to(pts[0]) if len(pts) > 2 else 0.0)

        # Shoelace polygon area if >= 3 points
        area = 0.0
        if len(pts) >= 3:
            acc = 0.0
            for i in range(len(pts)):
                j = (i + 1) % len(pts)
                acc += pts[i].x * pts[j].y - pts[j].x * pts[i].y
            area = abs(acc) * 0.5

        xs = [p.x for p in pts]
        ys = [p.y for p in pts]
        bbox = BoundingBox(min_x=min(xs), min_y=min(ys), max_x=max(xs), max_y=max(ys))

        return {
            "point_count": len(pts),
            "direct_distance": direct_distance,
            "path_length": path_length,
            "closed_perimeter": closed_perimeter,
            "polygon_area": area,
            "bounding_box": bbox.model_dump(),
        }

    def extract_bom_and_xref(
        self,
        *,
        xref_regex: str = r"^[A-Z0-9_\-\./]+$",
        sheet_index: Optional[int] = None,
        document: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Extract Bill of Materials (BOM) frequency counts and coordinate Cross-References (Xref) from `TextData`."""
        texts = self.list_texts(document=document, sheet_index=sheet_index, include_groups=True)
        pattern = re.compile(xref_regex)

        frequency: Dict[str, int] = {}
        xref_map: Dict[str, List[Dict[str, Any]]] = {}

        for t in texts:
            val = t.text.strip()
            if not val:
                continue
            frequency[val] = frequency.get(val, 0) + 1
            if pattern.match(val):
                xref_map.setdefault(val, []).append(
                    {
                        "entity_id": t.entity_id,
                        "sheet_index": t.sheet_index,
                        "x": t.x,
                        "y": t.y,
                        "in_group": t.in_group,
                    }
                )

        bom_items = [
            {"text": k, "count": v, "locations": xref_map.get(k, [])}
            for k, v in sorted(frequency.items(), key=lambda item: (-item[1], item[0]))
        ]
        return {
            "total_text_entities": len(texts),
            "unique_strings": len(frequency),
            "matched_xref_keys": len(xref_map),
            "bom": bom_items,
            "xref": xref_map,
        }

    # ------------------------------------------------------------------
    # Group 7: Universal Dynamic Scripting & Introspection
    # ------------------------------------------------------------------
    def invoke_dispid(
        self,
        target_obj: Any,
        dispid_or_name: int | str,
        *args: Any,
        invoke_kind: Optional[int] = None,
    ) -> Any:
        """Invoke a method or property on a COM object by numeric `DISPID` or member name."""
        oleobj = getattr(target_obj, "_oleobj_", None)
        if oleobj is not None:
            try:
                import pythoncom  # type: ignore[import-untyped]

                flag = invoke_kind if invoke_kind is not None else pythoncom.DISPATCH_METHOD
            except ImportError:
                flag = invoke_kind if invoke_kind is not None else 1

            if isinstance(dispid_or_name, str):
                if dispid_or_name.isdigit():
                    dispid = int(dispid_or_name)
                else:
                    dispid = int(oleobj.GetIDsOfNames(0, dispid_or_name))
            else:
                dispid = int(dispid_or_name)

            try:
                return oleobj.Invoke(dispid, 0, flag, 1, *args)
            except Exception as exc:
                raise ZunoCadCOMError(
                    f"COM Invoke failed for DISPID {dispid} ({dispid_or_name}): {exc}",
                    details={"dispid": dispid, "args": [repr(a) for a in args]},
                ) from exc

        # Fallback for mock objects or high-level Python attributes
        if isinstance(dispid_or_name, int):
            dispid_to_method = {
                int(KnownDispid.DOC_CLOSE): "Close",
                int(KnownDispid.DOC_SAVE): "Save",
                int(KnownDispid.DOC_SAVE_AS): "SaveAs",
                int(KnownDispid.DOC_CHANGE_DATABASE): "ChangeDataBase",
            }
            attr_name = dispid_to_method.get(dispid_or_name, f"dispid_{dispid_or_name}")
        else:
            attr_name = dispid_or_name

        if not hasattr(target_obj, attr_name):
            raise ZunoCadCOMError(
                f"Target object has no _oleobj_ and no attribute '{attr_name}' (from {dispid_or_name})."
            )
        member = getattr(target_obj, attr_name)
        return member(*args) if callable(member) else member

    def introspect_target(
        self,
        target: str = "application",
        *,
        entity_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Introspect `application`, `document`, `database`, `tlb_catalog`, or a specific `entity_id`."""
        norm = target.strip().lower()
        if norm in ("tlb", "catalog", "tlb_catalog"):
            return probe_system_tlb()
        if norm in ("entity", "object") or entity_id:
            if not entity_id:
                raise ZunoCadValidationError("entity_id is required when target='entity'.")
            obj = self.resolve_entity(entity_id)
            return introspect_com_object(obj)
        if norm in ("app", "application"):
            return introspect_com_object(self.get_application(auto_connect=True))
        if norm in ("doc", "document"):
            return introspect_com_object(self.get_active_document())
        if norm in ("db", "database"):
            doc = self.get_active_document()
            return introspect_com_object(getattr(doc, "DataBase", None))

        raise ZunoCadValidationError(
            f"Unknown introspection target '{target}'. Choose from: application, document, database, entity, tlb_catalog."
        )

    def execute_com_script(
        self,
        script_code: str,
        *,
        extra_locals: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Execute a dynamic Python snippet inside the STA worker with restricted, non-destructive globals.

        Exposes `driver`, `app`, `doc`, `db`, `ZwClassType`, `KnownDispid`, and `safe_entity_edit`.
        Assign to `result` inside the script to return structured data.
        `print(...)` output is captured and returned as `stdout` (never written to the real
        stdout, which carries the MCP stdio protocol).

        SECURITY: the token blocklist and reduced builtins are a best-effort guard against
        accidental damage, NOT a security sandbox. Treat this as arbitrary code execution;
        the MCP tool layer only enables it when `ZUNOCAD_ENABLE_SCRIPT_EXEC=true`.
        """
        forbidden_tokens = (
            "os.remove",
            "os.unlink",
            "shutil.rmtree",
            "pathlib.Path.unlink",
            ".unlink(",
            ".rmdir(",
            "subprocess",
            "Remove-Item",
        )
        for tok in forbidden_tokens:
            if tok in script_code:
                raise ZunoCadSafetyError(
                    f"Script contains forbidden destructive operation token: '{tok}'."
                )

        app = self._app
        doc = self._active_doc
        db = getattr(doc, "DataBase", None) if doc is not None else None

        captured_stdout: List[str] = []

        def _captured_print(*args: Any, sep: str = " ", end: str = "\n", **_: Any) -> None:
            captured_stdout.append(sep.join(str(a) for a in args) + end)

        safe_globals: Dict[str, Any] = {
            "__builtins__": {
                "abs": abs,
                "all": all,
                "any": any,
                "bool": bool,
                "dict": dict,
                "enumerate": enumerate,
                "Exception": Exception,
                "float": float,
                "getattr": getattr,
                "hasattr": hasattr,
                "hex": hex,
                "int": int,
                "isinstance": isinstance,
                "len": len,
                "list": list,
                "max": max,
                "min": min,
                "print": _captured_print,
                "range": range,
                "repr": repr,
                "round": round,
                "set": set,
                "setattr": setattr,
                "sorted": sorted,
                "str": str,
                "sum": sum,
                "tuple": tuple,
                "zip": zip,
            },
            "math": math,
            "ZwClassType": ZwClassType,
            "KnownDispid": KnownDispid,
            "Point2D": Point2D,
            "BoundingBox": BoundingBox,
            "safe_entity_edit": safe_entity_edit,
            "convert_japanese_width": convert_japanese_width,
        }
        local_ns: Dict[str, Any] = {
            "driver": self,
            "app": app,
            "doc": doc,
            "db": db,
            "result": None,
        }
        if extra_locals:
            local_ns.update(extra_locals)

        try:
            exec(script_code, safe_globals, local_ns)  # noqa: S102
        except ZunoCadSafetyError:
            raise
        except Exception as exc:
            raise ZunoCadCOMError(f"Error executing COM script: {exc}") from exc

        return {
            "executed": True,
            "result": local_ns.get("result"),
            "stdout": "".join(captured_stdout),
        }


_global_driver: Optional[ZunoCadDriver] = None


def get_driver() -> ZunoCadDriver:
    """Return the singleton `ZunoCadDriver` instance."""
    global _global_driver
    if _global_driver is None:
        _global_driver = ZunoCadDriver()
    return _global_driver
