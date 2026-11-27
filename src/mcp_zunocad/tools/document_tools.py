"""Group 1: Document Management & PDF Export MCP Tools for Zuno CAD (`document_tools.py`)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from mcp_zunocad.tools._mcp_adapter import register_tools
from mcp_zunocad.core import (
    ToolResponse,
    ZunoCadDriver,
    ZunoCadError,
    get_driver,
    run_in_sta,
)


def _format_success(
    tool_name: str,
    message: str,
    data: Dict[str, Any],
    backup_path: Optional[str] = None,
) -> Dict[str, Any]:
    return ToolResponse(
        status="success",
        tool=tool_name,
        message=message,
        data=data,
        backup_path=backup_path,
    ).model_dump()


def _format_error(tool_name: str, exc: BaseException) -> Dict[str, Any]:
    if isinstance(exc, ZunoCadError):
        return ToolResponse(
            status="error",
            tool=tool_name,
            message=exc.message,
            data=exc.details,
            error_code=exc.error_code,
        ).model_dump()
    return ToolResponse(
        status="error",
        tool=tool_name,
        message=str(exc),
        data={},
        error_code="UNEXPECTED_ERROR",
    ).model_dump()


async def cad_get_status(
    connect_if_needed: bool = False,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Check connection status and active document information of Zuno CAD (`zwDrawCAD.Application`)."""
    drv = driver or get_driver()

    def _work() -> Dict[str, Any]:
        if connect_if_needed:
            try:
                drv.connect()
            except Exception:
                pass
        return drv.get_status()

    try:
        res = await run_in_sta(_work)
        return _format_success(
            "cad_get_status",
            "Retrieved Zuno CAD status successfully.",
            res,
        )
    except Exception as exc:
        return _format_error("cad_get_status", exc)


async def cad_new_document(
    name: str = "",
    visible: Optional[bool] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Create a new blank Zuno CAD drawing document via `Documents.Add`."""
    drv = driver or get_driver()
    try:
        res = await run_in_sta(
            drv.new_document,
            name,
            visible=visible,
        )
        return _format_success(
            "cad_new_document",
            f"Created new CAD document '{res.get('name', 'Drawing1')}'.",
            res,
        )
    except Exception as exc:
        return _format_error("cad_new_document", exc)


async def cad_open_document(
    file_path: str,
    read_only: bool = False,
    visible: Optional[bool] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Open a Zuno CAD drawing file (`.zsdx` or `.zsd`) via OLE/COM Automation."""
    drv = driver or get_driver()
    try:
        res = await run_in_sta(
            drv.open_document,
            file_path,
            read_only=read_only,
            visible=visible,
        )
        return _format_success(
            "cad_open_document",
            f"Opened CAD document '{res.get('name', file_path)}'.",
            res,
        )
    except Exception as exc:
        return _format_error("cad_open_document", exc)


async def cad_save_document(
    file_path: Optional[str] = None,
    create_backup: bool = True,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Save the active Zuno CAD document (DISPID 2050 `Save` with automatic `.bak` safety backup)."""
    drv = driver or get_driver()
    try:
        res = await run_in_sta(
            drv.save_document,
            None,
            file_path,
            create_backup=create_backup,
        )
        bpath = None
        if isinstance(res.get("backup"), dict):
            bpath = res["backup"].get("backup_path")
        return _format_success(
            "cad_save_document",
            "Saved active CAD document.",
            res,
            backup_path=bpath,
        )
    except Exception as exc:
        return _format_error("cad_save_document", exc)


async def cad_save_as_document(
    target_path: str,
    version: int = 0,
    overwrite_backup: bool = True,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Save the active Zuno CAD document to a new path via DISPID 2051 (`SaveAs`)."""
    drv = driver or get_driver()
    try:
        res = await run_in_sta(
            drv.save_as_document,
            target_path,
            None,
            version=version,
            overwrite_backup=overwrite_backup,
        )
        bpath = None
        if isinstance(res.get("backup"), dict):
            bpath = res["backup"].get("backup_path")
        return _format_success(
            "cad_save_as_document",
            f"Saved CAD document as '{target_path}'.",
            res,
            backup_path=bpath,
        )
    except Exception as exc:
        return _format_error("cad_save_as_document", exc)


async def cad_close_document(
    save_before_close: bool = False,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Close the active Zuno CAD document safely via DISPID 2049 (`Close`)."""
    drv = driver or get_driver()
    try:
        res = await run_in_sta(
            drv.close_document,
            None,
            save_before_close=save_before_close,
        )
        return _format_success(
            "cad_close_document",
            "Closed CAD document.",
            res,
        )
    except Exception as exc:
        return _format_error("cad_close_document", exc)


async def cad_export_pdf(
    output_pdf_path: str,
    file_paths: Optional[Sequence[str]] = None,
    timeout: float = 60.0,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Export open or specified `.zsdx`/`.zsd` drawings to a PDF file using `PrintAll(True)` and dialog automation."""
    drv = driver or get_driver()
    try:
        res = await run_in_sta(
            drv.export_pdf,
            output_pdf_path,
            file_paths,
            timeout=timeout,
        )
        return _format_success(
            "cad_export_pdf",
            f"Exported CAD drawing(s) to PDF '{output_pdf_path}'.",
            res,
        )
    except Exception as exc:
        return _format_error("cad_export_pdf", exc)


def register_document_tools(mcp: Any) -> List[str]:
    """Register Group 1 Document Management tools onto a FastMCP server instance."""
    tools = [
        cad_get_status,
        cad_new_document,
        cad_open_document,
        cad_save_document,
        cad_save_as_document,
        cad_close_document,
        cad_export_pdf,
    ]
    return register_tools(mcp, tools)
