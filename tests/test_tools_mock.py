"""Comprehensive mock COM unit tests covering all 7 MCP tool groups and `server.py` registration.

Simulates `zwDrawCAD.Application` (`DrawCAD.tlb`) behavior including:
- `GetClassTypeHeadPosition` + `GetClassTypeNext(pos_ref, class_type)` with `VARIANT(VT_BYREF | VT_I4)`
- `DISPID` 2049 (`Close`), 2050 (`Save`), 2051 (`SaveAs`), 2066 (`ChangeDataBase`)
- `entity.Edit = True` -> modify -> `entity.Validate(doc)` -> `entity.Edit = False`
- Left-bottom anchor adjustment (`BasePoints(0)`) and Japanese Full-width <-> Half-width conversion
- Group (`zwGroup = 0x400`) nested entity traversal
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import pytest

from mcp_zunocad.core import KnownDispid, ZunoCadCOMError, ZunoCadDriver, ZwClassType
from mcp_zunocad.server import create_mcp_server, get_registered_tools
from mcp_zunocad.tools import (
    cad_add_dimension_linear,
    cad_add_leader,
    cad_add_text,
    cad_close_document,
    cad_convert_text_width,
    cad_copy_entities,
    cad_create_hatch,
    cad_create_layer,
    cad_delete_entities,
    cad_draw_arc,
    cad_draw_circle,
    cad_draw_line,
    cad_draw_point,
    cad_draw_polyline,
    cad_draw_rectangle,
    cad_execute_com_script,
    cad_export_pdf,
    cad_extract_bom_and_xref,
    cad_find_replace_text,
    cad_find_text_at_point,
    cad_get_entity_detail,
    cad_get_status,
    cad_inspect_groups,
    cad_introspect_com_object,
    cad_invoke_dispid,
    cad_list_layers,
    cad_list_sheets,
    cad_list_texts,
    cad_measure_distance,
    cad_move_entities,
    cad_new_document,
    cad_open_document,
    cad_query_entities,
    cad_rotate_entities,
    cad_save_as_document,
    cad_save_document,
    cad_scale_entities,
    cad_set_layer_state,
    cad_switch_sheet,
    cad_zoom_extents,
)


class MockPoint:
    def __init__(self, x: float, y: float) -> None:
        self.x = float(x)
        self.y = float(y)


class MockEntity:
    """Mock Zuno CAD entity supporting `Edit`, `Validate`, `BasePoints(0)`, `Move`, `Rotate`, `Scale`, `Copy`, `Delete`."""

    _counter = 0

    def __init__(
        self,
        class_type: int,
        *,
        handle: Optional[str] = None,
        x: float = 0.0,
        y: float = 0.0,
        text: str = "",
        layer_no: int = 1,
        color: int = 1,
        children: Optional[List["MockEntity"]] = None,
        database: Optional["MockDataBase"] = None,
        **extra: Any,
    ) -> None:
        MockEntity._counter += 1
        self.Handle = handle or f"h_{MockEntity._counter}"
        self.ClassType = int(class_type)
        self.BasePoint = MockPoint(x, y)
        self._text = text
        self.LayerNo = layer_no
        self.Color = color
        self.LineType = 1
        self.LineWidth = 0.25
        self.Height = float(extra.get("Height", 3.0))
        self.Width = float(extra.get("Width", max(3.0, len(text) * 1.8)))
        self.Angle = float(extra.get("Angle", 0.0))
        self.FontName = str(extra.get("FontName", "MS Gothic"))
        self.Edit = False
        self.validated_count = 0
        self.deleted = False
        self._children = list(children or [])
        self._db = database
        self.Name = str(extra.get("Name", ""))
        for k, v in extra.items():
            setattr(self, k, v)

    @property
    def Text(self) -> str:
        return self._text

    @Text.setter
    def Text(self, val: str) -> None:
        old_len = len(self._text)
        self._text = str(val)
        # Simulate Zuno CAD shifting BasePoints(0) slightly when text length changes
        delta = (len(self._text) - old_len) * 0.5
        self.BasePoint.x += delta

    def BasePoints(self, index: int) -> MockPoint:
        return MockPoint(self.BasePoint.x, self.BasePoint.y)

    def Validate(self, doc: Any) -> bool:
        if not self.Edit:
            raise RuntimeError("Validate called while Edit is False!")
        self.validated_count += 1
        return True

    def Move(self, dx: float, dy: float) -> None:
        self.BasePoint.x += float(dx)
        self.BasePoint.y += float(dy)
        if hasattr(self, "x1"):
            self.x1 += float(dx)
            self.y1 += float(dy)
            self.x2 += float(dx)
            self.y2 += float(dy)

    def Rotate(self, cx: float, cy: float, angle_deg: float) -> None:
        self.Angle = (self.Angle + float(angle_deg)) % 360.0

    def Scale(self, cx: float, cy: float, factor: float) -> None:
        self.Height *= float(factor)

    def Copy(self, dx: float, dy: float) -> "MockEntity":
        clone = MockEntity(
            self.ClassType,
            x=self.BasePoint.x + float(dx),
            y=self.BasePoint.y + float(dy),
            text=self._text,
            layer_no=self.LayerNo,
            color=self.Color,
            database=self._db,
        )
        if self._db is not None:
            self._db.add_entity(clone)
        return clone

    def Delete(self) -> None:
        self.deleted = True
        if self._db is not None:
            self._db.remove_entity(self)

    @property
    def Count(self) -> int:
        return len(self._children)

    def Item(self, idx: int) -> "MockEntity":
        return self._children[idx]


class MockLayer:
    def __init__(self, layer_no: int, name: str, visible: bool = True, locked: bool = False, color: int = 1) -> None:
        self.LayerNo = layer_no
        self.Name = name
        self.Visible = visible
        self.Locked = locked
        self.Printable = True
        self.Color = color


class MockLayersCollection:
    def __init__(self) -> None:
        self._items: List[MockLayer] = [
            MockLayer(1, "0_MAIN", visible=True, color=1),
            MockLayer(2, "1_TEXT", visible=True, color=2),
        ]

    @property
    def Count(self) -> int:
        return len(self._items)

    def Item(self, idx: int) -> MockLayer:
        return self._items[idx]

    def Add(self, name: str, layer_no: Optional[int] = None) -> MockLayer:
        lno = layer_no if layer_no is not None else (len(self._items) + 1)
        layer = MockLayer(lno, name)
        self._items.append(layer)
        return layer


class MockView:
    def __init__(self) -> None:
        self.Scale = 1.0
        self.center = (0.0, 0.0)
        self.zoomed_extents = False
        self.window: Optional[Tuple[float, float, float, float]] = None

    def ZoomExtents(self) -> None:
        self.zoomed_extents = True

    def ZoomWindow(self, min_x: float, min_y: float, max_x: float, max_y: float) -> None:
        self.window = (min_x, min_y, max_x, max_y)

    def SetCenter(self, x: float, y: float) -> None:
        self.center = (x, y)


class MockDataBase:
    """Mock Zuno CAD `DataBase` supporting linked-list traversal via `GetClassTypeHeadPosition` & `GetClassTypeNext`."""

    def __init__(self, name: str = "Sheet_0") -> None:
        self.Name = name
        self.CurrentLayerNo = 1
        self.Layers = MockLayersCollection()
        self._entities_by_class: Dict[int, List[MockEntity]] = {}

    def add_entity(self, ent: MockEntity) -> MockEntity:
        ent._db = self
        self._entities_by_class.setdefault(ent.ClassType, []).append(ent)
        return ent

    def remove_entity(self, ent: MockEntity) -> None:
        bucket = self._entities_by_class.get(ent.ClassType, [])
        if ent in bucket:
            bucket.remove(ent)

    def GetClassTypeHeadPosition(self, class_type: int) -> int:
        bucket = self._entities_by_class.get(int(class_type), [])
        return 1 if bucket else 0

    def GetClassTypeNext(self, pos_ref: Any, class_type: int) -> Optional[MockEntity]:
        bucket = self._entities_by_class.get(int(class_type), [])
        idx = int(pos_ref.value) - 1
        if idx < 0 or idx >= len(bucket):
            pos_ref.value = 0
            return None
        obj = bucket[idx]
        pos_ref.value = (idx + 2) if (idx + 1) < len(bucket) else 0
        return obj

    # Geometry & Annotation creation methods
    def AddLine(self, x1: float, y1: float, x2: float, y2: float) -> MockEntity:
        return self.add_entity(MockEntity(int(ZwClassType.zwLine), x=x1, y=y1, x1=x1, y1=y1, x2=x2, y2=y2))

    def AddPolyline(self, points: List[Tuple[float, float]], closed: bool) -> MockEntity:
        x0, y0 = points[0]
        return self.add_entity(MockEntity(int(ZwClassType.zwPolyline), x=x0, y=y0, Points=points, Closed=closed))

    def AddCircle(self, cx: float, cy: float, radius: float) -> MockEntity:
        return self.add_entity(MockEntity(int(ZwClassType.zwCircle), x=cx, y=cy, cx=cx, cy=cy, Radius=radius))

    def AddArc(self, cx: float, cy: float, radius: float, start_angle: float, end_angle: float) -> MockEntity:
        return self.add_entity(
            MockEntity(int(ZwClassType.zwArc), x=cx, y=cy, cx=cx, cy=cy, Radius=radius, StartAngle=start_angle, EndAngle=end_angle)
        )

    def AddPoint(self, x: float, y: float) -> MockEntity:
        return self.add_entity(MockEntity(int(ZwClassType.zwPoint), x=x, y=y))

    def AddHatch(self, boundary_points: List[Tuple[float, float]], pattern: str) -> MockEntity:
        x0, y0 = boundary_points[0]
        return self.add_entity(MockEntity(int(ZwClassType.zwHatch), x=x0, y=y0, Pattern=pattern, Boundary=boundary_points))

    def AddText(self, text: str, x: float, y: float, height: float, angle: float) -> MockEntity:
        return self.add_entity(MockEntity(int(ZwClassType.zwText), x=x, y=y, text=text, Height=height, Angle=angle))

    def AddDimensionLinear(self, x1: float, y1: float, x2: float, y2: float, tx: float, ty: float) -> MockEntity:
        return self.add_entity(MockEntity(int(ZwClassType.zwDimension), x=tx, y=ty, x1=x1, y1=y1, x2=x2, y2=y2))

    def AddLeader(self, points: List[Tuple[float, float]], text: str) -> MockEntity:
        x0, y0 = points[0]
        return self.add_entity(MockEntity(int(ZwClassType.zwLeader), x=x0, y=y0, text=text, Points=points))


class MockOLEObject:
    """Mock `_oleobj_` handling `Invoke` for DISPIDs 2049, 2050, 2051, 2066."""

    def __init__(self, doc: "MockDocument") -> None:
        self._doc = doc

    def GetIDsOfNames(self, lcid: int, name: str) -> int:
        mapping = {
            "Close": int(KnownDispid.DOC_CLOSE),
            "Save": int(KnownDispid.DOC_SAVE),
            "SaveAs": int(KnownDispid.DOC_SAVE_AS),
            "ChangeDataBase": int(KnownDispid.DOC_CHANGE_DATABASE),
        }
        if name in mapping:
            return mapping[name]
        raise RuntimeError(f"Unknown member name: {name}")

    def Invoke(self, dispid: int, lcid: int, flags: int, result_needed: int, *args: Any) -> Any:
        if dispid == int(KnownDispid.DOC_CLOSE):
            self._doc.closed = True
            return True
        if dispid == int(KnownDispid.DOC_SAVE):
            self._doc.saved_calls += 1
            self._doc.Saved = True
            return True
        if dispid == int(KnownDispid.DOC_SAVE_AS):
            target = str(args[0])
            Path(target).write_bytes(b"MOCK_ZSDX_SAVED_DATA")
            self._doc.FullName = target
            self._doc.Name = Path(target).name
            self._doc.saved_as_calls += 1
            self._doc.Saved = True
            return True
        if dispid == int(KnownDispid.DOC_CHANGE_DATABASE):
            idx = int(args[0])
            if 0 <= idx < len(self._doc.databases):
                self._doc.active_db_index = idx
                return True
            return False
        raise RuntimeError(f"Unsupported DISPID: {dispid}")


class MockDocument:
    def __init__(self, name: str = "sample.zsdx", full_name: str = "") -> None:
        self.Name = name
        self.FullName = full_name
        self.Saved = True
        self.closed = False
        self.saved_calls = 0
        self.saved_as_calls = 0
        self.View = MockView()

        db0 = MockDataBase("Sheet_Main")
        db0.add_entity(MockEntity(int(ZwClassType.zwText), handle="txt_1", x=10.0, y=20.0, text="PUMP-101"))
        db0.add_entity(MockEntity(int(ZwClassType.zwText), handle="txt_2", x=50.0, y=60.0, text="ＡＢＣー１２３"))
        nested_txt = MockEntity(int(ZwClassType.zwText), handle="txt_grp_1", x=100.0, y=120.0, text="PUMP-101")
        grp = MockEntity(int(ZwClassType.zwGroup), handle="grp_1", x=95.0, y=115.0, Name="BLK_PUMP", children=[nested_txt])
        db0.add_entity(grp)

        db1 = MockDataBase("Sheet_Wiring")
        db1.add_entity(MockEntity(int(ZwClassType.zwText), handle="txt_s1", x=15.0, y=25.0, text="VALVE-202"))

        self.databases = [db0, db1]
        self.active_db_index = 0
        self._oleobj_ = MockOLEObject(self)

    @property
    def DataBase(self) -> MockDataBase:
        return self.databases[self.active_db_index]


class MockDocumentsCollection:
    def __init__(self, app: "MockApplication") -> None:
        self._app = app
        self._docs: List[MockDocument] = []

    @property
    def Count(self) -> int:
        return len(self._docs)

    def Item(self, idx: int) -> MockDocument:
        return self._docs[idx]

    def Add(self, name: str = "") -> MockDocument:
        doc = MockDocument(name=name or "Drawing_New", full_name="")
        self._docs.append(doc)
        self._app.ActiveDocument = doc
        return doc

    def Open(self, file_path: str, flags: int = 0, read_only: bool = False) -> MockDocument:
        doc = MockDocument(name=Path(file_path).name, full_name=str(file_path))
        self._docs.append(doc)
        self._app.ActiveDocument = doc
        return doc


class MockApplication:
    def __init__(self) -> None:
        self.Version = "21.0.Mock"
        self.Visible = False
        self.Documents = MockDocumentsCollection(self)
        self.ActiveDocument: Optional[MockDocument] = MockDocument()
        self.Documents._docs.append(self.ActiveDocument)
        self.print_all_called = False

    def PrintAll(self, flag: bool = True) -> bool:
        self.print_all_called = bool(flag)
        return True

    def Quit(self) -> None:
        pass


@pytest.fixture()
def mock_driver(tmp_path: Path) -> Tuple[ZunoCadDriver, MockApplication, Path]:
    """Provide a `ZunoCadDriver` wired to a rich multi-sheet `MockApplication`."""
    cad_file = tmp_path / "test_drawing.zsdx"
    cad_file.write_bytes(b"INITIAL_ZSDX_BINARY")

    app = MockApplication()
    assert app.ActiveDocument is not None
    app.ActiveDocument.Name = cad_file.name
    app.ActiveDocument.FullName = str(cad_file)

    drv = ZunoCadDriver()
    drv.set_mock_application(app, active_doc=app.ActiveDocument)
    drv._active_file_path = cad_file
    return drv, app, cad_file


def test_server_registers_all_7_groups() -> None:
    """Verify `create_mcp_server` registers all tool groups (44 tools total)."""
    srv = create_mcp_server("Test-ZunoCAD-Server")
    groups = getattr(srv, "registered_tool_groups", {})
    assert set(groups.keys()) == {
        "document_tools",
        "structure_tools",
        "geometry_tools",
        "annotation_tools",
        "modify_tools",
        "query_tools",
        "scripting_tools",
        "zsdx_automation_tools",
    }
    tools = get_registered_tools()
    assert len(tools) >= 34
    assert "cad_get_status" in tools
    assert "cad_find_replace_text" in tools
    assert "cad_introspect_com_object" in tools
    assert "cad_draw_from_pdf_page" in tools
    assert "cad_scan_and_replace_files" in tools
    assert "cad_auto_cross_reference" in tools
    assert "cad_split_pdf" in tools


def test_group1_document_tools(mock_driver: Tuple[ZunoCadDriver, MockApplication, Path], tmp_path: Path) -> None:
    """Verify Group 1 tools: `cad_get_status`, `cad_open_document`, `cad_save_document`, `cad_save_as_document`, `cad_export_pdf`, `cad_close_document`."""
    drv, app, cad_file = mock_driver

    async def _run() -> None:
        st = await cad_get_status(driver=drv)
        assert st["status"] == "success"
        assert st["data"]["connected"] is True
        assert st["data"]["active_document"]["sheet_count"] == 2

        opened = await cad_open_document(str(cad_file), driver=drv)
        assert opened["status"] == "success"
        assert opened["data"]["name"] == cad_file.name

        saved = await cad_save_document(create_backup=True, driver=drv)
        assert saved["status"] == "success"
        assert saved["backup_path"] is not None
        assert Path(saved["backup_path"]).is_file()

        save_as_target = tmp_path / "exported_copy.zsdx"
        saved_as = await cad_save_as_document(str(save_as_target), driver=drv)
        assert saved_as["status"] == "success"
        assert save_as_target.is_file()

        pdf_out = tmp_path / "output_drawing.pdf"
        pdf_res = await cad_export_pdf(str(pdf_out), timeout=0.5, driver=drv)
        assert pdf_res["status"] == "success"
        assert app.print_all_called is True

        closed = await cad_close_document(save_before_close=True, driver=drv)
        assert closed["status"] == "success"
        assert closed["data"]["closed"] is True

    asyncio.run(_run())


def test_group2_structure_tools(mock_driver: Tuple[ZunoCadDriver, MockApplication, Path]) -> None:
    """Verify Group 2 tools: `cad_list_sheets`, `cad_switch_sheet`, `cad_list_layers`, `cad_set_layer_state`, `cad_create_layer`, `cad_zoom_extents`."""
    drv, _app, _cad_file = mock_driver

    async def _run() -> None:
        sheets = await cad_list_sheets(driver=drv)
        assert sheets["status"] == "success"
        assert sheets["data"]["sheet_count"] == 2

        sw = await cad_switch_sheet(1, driver=drv)
        assert sw["status"] == "success"
        assert sw["data"]["changed"] is True
        await cad_switch_sheet(0, driver=drv)

        layers = await cad_list_layers(driver=drv)
        assert layers["status"] == "success"
        assert layers["data"]["layer_count"] == 2

        upd = await cad_set_layer_state(1, visible=False, locked=True, color=5, driver=drv)
        assert upd["status"] == "success"
        assert upd["data"]["layer"]["visible"] is False
        assert upd["data"]["layer"]["locked"] is True

        created = await cad_create_layer("2_DIMENSIONS", color=3, driver=drv)
        assert created["status"] == "success"
        assert created["data"]["layer"]["name"] == "2_DIMENSIONS"

        zm = await cad_zoom_extents(mode="extents", driver=drv)
        assert zm["status"] == "success"

    asyncio.run(_run())


def test_group3_geometry_tools(mock_driver: Tuple[ZunoCadDriver, MockApplication, Path]) -> None:
    """Verify Group 3 tools: `cad_draw_line`, `cad_draw_polyline`, `cad_draw_rectangle`, `cad_draw_circle`, `cad_draw_arc`, `cad_draw_point`, `cad_create_hatch`."""
    drv, _app, _cad_file = mock_driver

    async def _run() -> None:
        r_line = await cad_draw_line(0, 0, 100, 50, layer_no=1, color=2, driver=drv)
        assert r_line["status"] == "success"
        assert r_line["data"]["entity"]["class_name"] == "LineData"

        r_poly = await cad_draw_polyline([[0, 0], [50, 0], [50, 50]], closed=True, driver=drv)
        assert r_poly["status"] == "success"

        r_rect = await cad_draw_rectangle(10, 10, 80, 40, driver=drv)
        assert r_rect["status"] == "success"

        r_circ = await cad_draw_circle(50, 50, 25, driver=drv)
        assert r_circ["status"] == "success"
        assert r_circ["data"]["entity"]["class_name"] == "CircleData"

        r_arc = await cad_draw_arc(50, 50, 20, 0, 180, driver=drv)
        assert r_arc["status"] == "success"

        r_pt = await cad_draw_point(12.5, 34.5, driver=drv)
        assert r_pt["status"] == "success"

        r_hatch = await cad_create_hatch([[0, 0], [20, 0], [20, 20], [0, 20]], pattern="ANSI31", driver=drv)
        assert r_hatch["status"] == "success"
        assert r_hatch["data"]["entity"]["class_name"] == "HatchData"

    asyncio.run(_run())


def test_group4_annotation_and_find_replace_tools(mock_driver: Tuple[ZunoCadDriver, MockApplication, Path]) -> None:
    """Verify Group 4 tools: `cad_list_texts`, `cad_find_text_at_point`, `cad_add_text`, `cad_find_replace_text` (including inside `zwGroup` and anchor preservation), `cad_convert_text_width`, `cad_add_dimension_linear`, `cad_add_leader`."""
    drv, _app, _cad_file = mock_driver

    async def _run() -> None:
        listed = await cad_list_texts(driver=drv)
        assert listed["status"] == "success"
        assert listed["data"]["count"] == 4  # 3 on sheet 0 (including 1 in group) + 1 on sheet 1

        at_pt = await cad_find_text_at_point(10.0, 20.0, tolerance=2.0, sheet_index=0, driver=drv)
        assert at_pt["status"] == "success"
        assert at_pt["data"]["found"] is True
        assert at_pt["data"]["text_entity"]["text"] == "PUMP-101"

        added = await cad_add_text("MOTOR-303", 200.0, 150.0, height=3.5, driver=drv)
        assert added["status"] == "success"

        # Find & replace PUMP-101 -> COMPRESSOR-999 across both top-level and nested Group texts
        replaced = await cad_find_replace_text(
            {"PUMP-101": "COMPRESSOR-999"},
            anchor_mode="left_bottom",
            sheet_index=0,
            driver=drv,
        )
        assert replaced["status"] == "success"
        assert replaced["data"]["modified_entities"] == 2
        assert replaced["data"]["total_occurrences"] == 2

        # Verify left-bottom anchor (10.0, 20.0) was preserved via Move(dx, dy)
        after_pt = await cad_find_text_at_point(10.0, 20.0, tolerance=0.1, sheet_index=0, driver=drv)
        assert after_pt["data"]["found"] is True
        assert after_pt["data"]["text_entity"]["text"] == "COMPRESSOR-999"

        # Convert full-width text in document to half-width
        conv = await cad_convert_text_width(
            text="ＺＵＮＯ　ＣＡＤ",
            mode="to_halfwidth",
            ascii_only=True,
            apply_to_document=True,
            sheet_index=0,
            driver=drv,
        )
        assert conv["status"] == "success"
        assert conv["data"]["converted_text"] == "ZUNO CAD"
        assert conv["data"]["updated_document_entities"] >= 1

        dim = await cad_add_dimension_linear(0, 0, 100, 0, 50, -10, driver=drv)
        assert dim["status"] == "success"

        ldr = await cad_add_leader([[10, 10], [30, 30]], text="NOTE-1", driver=drv)
        assert ldr["status"] == "success"

    asyncio.run(_run())


def test_group5_modify_and_group_tools(mock_driver: Tuple[ZunoCadDriver, MockApplication, Path]) -> None:
    """Verify Group 5 tools: `cad_move_entities`, `cad_copy_entities`, `cad_rotate_entities`, `cad_scale_entities`, `cad_inspect_groups`, `cad_delete_entities`."""
    drv, _app, _cad_file = mock_driver

    async def _run() -> None:
        line_res = await cad_draw_line(10, 10, 30, 10, driver=drv)
        eid = line_res["data"]["entity"]["entity_id"]

        mv = await cad_move_entities([eid], 5.0, -5.0, driver=drv)
        assert mv["status"] == "success"
        assert mv["data"]["moved_count"] == 1

        cp = await cad_copy_entities([eid], 20.0, 20.0, driver=drv)
        assert cp["status"] == "success"
        copy_id = cp["data"]["entities"][0]["entity_id"]

        rot = await cad_rotate_entities([eid], 0.0, 0.0, 45.0, driver=drv)
        assert rot["status"] == "success"

        sc = await cad_scale_entities([eid], 0.0, 0.0, 2.0, driver=drv)
        assert sc["status"] == "success"

        grps = await cad_inspect_groups(sheet_index=0, driver=drv)
        assert grps["status"] == "success"
        assert grps["data"]["group_count"] == 1
        assert grps["data"]["groups"][0]["name"] == "BLK_PUMP"

        deleted = await cad_delete_entities([copy_id], driver=drv)
        assert deleted["status"] == "success"
        assert deleted["data"]["deleted_count"] == 1

    asyncio.run(_run())


def test_group6_query_measure_and_bom_tools(mock_driver: Tuple[ZunoCadDriver, MockApplication, Path]) -> None:
    """Verify Group 6 tools: `cad_query_entities`, `cad_get_entity_detail`, `cad_measure_distance`, `cad_extract_bom_and_xref`."""
    drv, _app, _cad_file = mock_driver

    async def _run() -> None:
        q = await cad_query_entities(class_filter=["TextData"], sheet_index=0, driver=drv)
        assert q["status"] == "success"
        assert q["data"]["count"] >= 3
        first_id = q["data"]["entities"][0]["entity_id"]

        det = await cad_get_entity_detail(first_id, driver=drv)
        assert det["status"] == "success"
        assert det["data"]["summary"]["entity_id"] == first_id

        meas = await cad_measure_distance(points=[[0, 0], [10, 0], [10, 10], [0, 10]], driver=drv)
        assert meas["status"] == "success"
        assert meas["data"]["polygon_area"] == pytest.approx(100.0)
        assert meas["data"]["closed_perimeter"] == pytest.approx(40.0)

        bom = await cad_extract_bom_and_xref(driver=drv)
        assert bom["status"] == "success"
        assert bom["data"]["total_text_entities"] >= 4
        assert "PUMP-101" in bom["data"]["xref"]
        assert len(bom["data"]["xref"]["PUMP-101"]) == 2

    asyncio.run(_run())


def test_group7_scripting_and_introspection_tools(
    mock_driver: Tuple[ZunoCadDriver, MockApplication, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify Group 7 tools: `cad_introspect_com_object`, `cad_invoke_dispid`, `cad_execute_com_script` (including safety blocking of destructive tokens)."""
    drv, _app, _cad_file = mock_driver

    async def _run() -> None:
        tlb_res = await cad_introspect_com_object(target="tlb_catalog", driver=drv)
        assert tlb_res["status"] == "success"
        assert tlb_res["data"]["prog_id"] == "zwDrawCAD.Application"

        app_res = await cad_introspect_com_object(target="application", driver=drv)
        assert app_res["status"] == "success"

        inv_res = await cad_invoke_dispid("document", int(KnownDispid.DOC_SAVE), driver=drv)
        assert inv_res["status"] == "success"
        assert inv_res["data"]["return_value"] is True

        monkeypatch.delenv("ZUNOCAD_ENABLE_SCRIPT_EXEC", raising=False)
        disabled_res = await cad_execute_com_script("result = 1", driver=drv)
        assert disabled_res["status"] == "error"
        assert disabled_res["error_code"] == "ZUNOCAD_SAFETY_ERROR"

        monkeypatch.setenv("ZUNOCAD_ENABLE_SCRIPT_EXEC", "true")
        print_res = await cad_execute_com_script("print('hi', 2)\nresult = 3", driver=drv)
        assert print_res["status"] == "success"
        assert print_res["data"]["stdout"] == "hi 2\n"

        script_res = await cad_execute_com_script(
            "texts = driver.list_texts(sheet_index=0)\nresult = {'sheet0_texts': len(texts)}",
            driver=drv,
        )
        assert script_res["status"] == "success"
        assert script_res["data"]["result"]["sheet0_texts"] >= 3

        # Safety policy check: destructive tokens inside dynamic script must be rejected
        blocked_res = await cad_execute_com_script("import os\nos.remove('some_file')", driver=drv)
        assert blocked_res["status"] == "error"
        assert blocked_res["error_code"] == "ZUNOCAD_SAFETY_ERROR"

    asyncio.run(_run())


def test_new_document_tool(mock_driver: Tuple[ZunoCadDriver, MockApplication, Path]) -> None:
    """Verify `cad_new_document` creates a blank drawing via `Documents.Add`."""
    drv, app, _cad_file = mock_driver

    async def _run() -> None:
        res = await cad_new_document(name="BlankSheet", visible=False, driver=drv)
        assert res["status"] == "success"
        assert res["data"]["name"] == "BlankSheet"
        assert res["data"]["full_path"] is None
        assert app.Documents.Count >= 2

    asyncio.run(_run())


def test_icaddb_add_and_draw_layers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify `ICADDB.Add` + `zwDrawCAD.*` coclass path and `DrawLayers` (`ILayer`) compatibility."""

    class _DrawCadLayer:
        def __init__(self, number: int, comment: str, color: int = 7) -> None:
            self.Number = number
            self.Comment = comment
            self.Color = color
            self.Visible = True
            self.Lock = False

    class _DrawCadLayersCol:
        def __init__(self) -> None:
            self._items = [_DrawCadLayer(1, "Wiring", 2)]

        @property
        def Count(self) -> int:
            return len(self._items)

        def Item(self, idx: int) -> _DrawCadLayer:
            return self._items[idx]

        def Add(self, number: int, comment: str, color: int) -> _DrawCadLayer:
            lyr = _DrawCadLayer(number, comment, color)
            self._items.append(lyr)
            return lyr

    class _IcaddbOnlyDataBase:
        def __init__(self) -> None:
            self.entities: List[Any] = []

        def Add(self, prim: Any) -> bool:
            self.entities.append(prim)
            return True

    class _DrawCadPoint:
        def __init__(self) -> None:
            self.x = 0.0
            self.y = 0.0

    class _DrawCadPoints:
        def __init__(self) -> None:
            self.items: List[Tuple[float, float]] = []

        def Add(self, x: float, y: float) -> None:
            self.items.append((x, y))

    class _DrawCadLine:
        ClassType = int(ZwClassType.zwLine)
        LayerNo = 1
        PenColor = 7
        Start = None
        End = None

    class _DrawCadPoly:
        ClassType = int(ZwClassType.zwPolyline)
        LayerNo = 1
        PenColor = 7
        Count = 0

        def __init__(self) -> None:
            self._pts: List[Tuple[float, float]] = []

        def Create(self, ptype: int, pts: _DrawCadPoints) -> None:
            self._pts = list(pts.items)
            self.Count = len(self._pts)

        def Points(self, idx: int) -> _DrawCadPoint:
            pt = _DrawCadPoint()
            pt.x, pt.y = self._pts[idx]
            return pt

    class _DrawCadText:
        ClassType = int(ZwClassType.zwText)
        LayerNo = 1
        PenColor = 7
        Text = ""
        BasePoint = None
        Height = 2.5
        Width = 2.5
        Angle = 0.0
        FaceName = "MS Gothic"

        def SetDocFontParam(self, _doc: Any) -> None:
            pass

    class _DrawCadDoc:
        Name = "DrawCadDoc"
        FullName = ""
        DataBase = _IcaddbOnlyDataBase()
        DrawLayers = _DrawCadLayersCol()

    class _DrawCadApp:
        Version = "1606"
        ActiveDocument = _DrawCadDoc()

    coclass_map = {
        "zwDrawCAD.DPoint": _DrawCadPoint,
        "zwDrawCAD.DPoints": _DrawCadPoints,
        "zwDrawCAD.LineData": _DrawCadLine,
        "zwDrawCAD.PolyLineData": _DrawCadPoly,
        "zwDrawCAD.TextData": _DrawCadText,
    }
    monkeypatch.setattr(ZunoCadDriver, "_dispatch_coclass", staticmethod(lambda pid: coclass_map[pid]()))

    drv = ZunoCadDriver()
    app = _DrawCadApp()
    drv.set_mock_application(app, active_doc=app.ActiveDocument)

    layers = drv.list_layers()
    assert len(layers) == 1
    assert layers[0].layer_no == 1
    assert layers[0].name == "Wiring"

    line_sum = drv.draw_line(1.0, 2.0, 4.0, 6.0, layer_no=1, color=3)
    assert line_sum.properties["length"] == pytest.approx(5.0)
    assert line_sum.color == 3

    poly_sum = drv.draw_polyline([(0.0, 0.0), (10.0, 0.0), (10.0, 5.0)], closed=True, layer_no=1)
    assert poly_sum.properties["vertex_count"] == 4

    txt_sum = drv.add_text("NFB1EX", 5.0, 10.0, height=3.0, angle=90.0, layer_no=1)
    assert txt_sum.angle == pytest.approx(90.0)
    assert len(app.ActiveDocument.DataBase.entities) == 3


def test_icaddb_current_draw_defaults_and_add_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify `CurrentDraw` defaults are applied before `Add`, and `Add() -> None` or `Validate() -> False` raises."""

    class _DrawData:
        LayerNo = 1
        PenStyle = 0
        PenWidth = 2
        PenColor = 255

    class _Point:
        def __init__(self) -> None:
            self.x = 0.0
            self.y = 0.0

    class _LineData:
        def __init__(self) -> None:
            self.ClassType = int(ZwClassType.zwLine)
            self.LayerNo = 0
            self.PenStyle = 0
            self.PenWidth = 0
            self.PenColor = 0
            self.Start = _Point()
            self.End = _Point()
            self.valid = True

        def Validate(self, _doc: Any) -> bool:
            return self.valid

    class _TextData:
        def __init__(self) -> None:
            self.ClassType = int(ZwClassType.zwText)
            self.LayerNo = 0
            self.PenStyle = 0
            self.PenWidth = 0
            self.PenColor = 0
            self.Text = ""
            self.BasePoint = _Point()
            self.Height = 2.5
            self.Width = 2.5
            self.Angle = 0.0
            self.FaceName = "MS Gothic"

        def SetDocFontParam(self, _doc: Any) -> None:
            pass

        def Validate(self, _doc: Any) -> bool:
            return True

    class _DataBase:
        def __init__(self) -> None:
            self.entities: List[Any] = []
            self.return_none = False

        def Add(self, prim: Any) -> Any:
            if self.return_none:
                return None
            self.entities.append(prim)
            return prim

    class _Doc:
        Name = "DrawCadDoc"
        FullName = ""
        CurrentDraw = _DrawData()

        def __init__(self) -> None:
            self.DataBase = _DataBase()

    class _App:
        Version = "1606"

        def __init__(self) -> None:
            self.ActiveDocument = _Doc()

    created_lines: List[_LineData] = []
    created_texts: List[_TextData] = []

    def _factory(pid: str) -> Any:
        if pid == "zwDrawCAD.DPoint":
            return _Point()
        if pid == "zwDrawCAD.LineData":
            obj = _LineData()
            created_lines.append(obj)
            return obj
        if pid == "zwDrawCAD.TextData":
            obj = _TextData()
            created_texts.append(obj)
            return obj
        raise KeyError(pid)

    monkeypatch.setattr(ZunoCadDriver, "_dispatch_coclass", staticmethod(_factory))

    drv = ZunoCadDriver()
    app = _App()
    drv.set_mock_application(app, active_doc=app.ActiveDocument)

    # 1. Defaults copied from CurrentDraw when layer_no / color are omitted
    line_default = drv.draw_line(0.0, 0.0, 10.0, 0.0)
    assert line_default.layer_no == 1
    assert line_default.color == 255
    assert created_lines[-1].PenWidth == 2
    assert created_lines[-1].PenStyle == 0

    txt_default = drv.add_text("HI", 1.0, 2.0)
    assert txt_default.layer_no == 1
    assert created_texts[-1].PenWidth == 2
    assert created_texts[-1].PenColor == 255

    # Explicit layer_no and color override CurrentDraw while keeping PenWidth=2
    line_override = drv.draw_line(0.0, 0.0, 5.0, 0.0, layer_no=3, color=123)
    assert line_override.layer_no == 3
    assert line_override.color == 123
    assert created_lines[-1].PenWidth == 2

    # 2. DataBase.Add() returning None must raise ZunoCadCOMError
    app.ActiveDocument.DataBase.return_none = True
    with pytest.raises(ZunoCadCOMError, match="rejected entity"):
        drv.draw_line(0.0, 0.0, 1.0, 1.0)
    app.ActiveDocument.DataBase.return_none = False

    # 3. Validate() returning False must raise ZunoCadCOMError before Add()
    count_before = len(app.ActiveDocument.DataBase.entities)

    def _invalid_line_factory(pid: str) -> Any:
        obj = _factory(pid)
        if isinstance(obj, _LineData):
            obj.valid = False
        return obj

    monkeypatch.setattr(ZunoCadDriver, "_dispatch_coclass", staticmethod(_invalid_line_factory))
    with pytest.raises(ZunoCadCOMError, match="validation failed"):
        drv.draw_line(0.0, 0.0, 1.0, 1.0)
    assert len(app.ActiveDocument.DataBase.entities) == count_before


def test_group8_zsdx_automation_and_katakana_width_tools(
    mock_driver: Tuple[ZunoCadDriver, MockApplication, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify `so-zou.jp` Katakana half-width conversion and Group 8 `zsdx_find_replace` MCP tools (including `include_yellow_frame=True`)."""
    from mcp_zunocad.core import convert_japanese_width
    from mcp_zunocad.tools import (
        cad_auto_cross_reference,
        cad_draw_from_pdf_page,
        cad_scan_and_replace_files,
    )
    import mcp_zunocad.tools.zsdx_automation_tools as zsdx_mod

    drv, _app, cad_file = mock_driver

    # 1. Verify full-width Katakana + punctuation -> half-width (Hankaku) while keeping Kanji
    assert convert_japanese_width("ロボットハンド 在荷信号（ＯＵＴ＃２３）", mode="to_halfwidth") == "ﾛﾎﾞｯﾄﾊﾝﾄﾞ 在荷信号(OUT#23)"
    assert convert_japanese_width("ﾛﾎﾞｯﾄﾊﾝﾄﾞ", mode="to_fullwidth") == "ロボットハンド"

    monkeypatch.setattr(
        zsdx_mod,
        "extract_pdf_circuit_only",
        lambda pdf_path, page_number=1, min_gap=1.35: {
            "pdf_path": str(pdf_path),
            "page_number": page_number,
            "total_pages": 1,
            "frame_offset_mm": [-0.1, -0.21],
            "skipped_frame_segments": 45,
            "skipped_titleblock_texts": ["TAZMO", "88******"],
            "circuit_lines": [(100.0, 100.0, 150.0, 100.0)],
            "circuit_circles": [(160.0, 100.0, 0.75)],
            "circuit_texts": [
                {"raw_text": "ロボット", "text": "ﾛﾎﾞｯﾄ", "x": 100.0, "y": 110.0, "height": 2.5, "width": 2.5}
            ],
        },
    )

    async def _run() -> None:
        # 2. Verify cad_draw_from_pdf_page default (include_yellow_frame=False)
        res_no_frame = await cad_draw_from_pdf_page(
            "dummy.pdf",
            page_number=1,
            include_yellow_frame=False,
            driver=drv,
        )
        assert res_no_frame["status"] == "success"
        assert res_no_frame["data"]["include_yellow_frame"] is False
        assert res_no_frame["data"]["yellow_lines_drawn"] == 0
        assert res_no_frame["data"]["yellow_texts_drawn"] == 0
        assert res_no_frame["data"]["total_drawn"] == 3

        # 3. Verify cad_draw_from_pdf_page when user requests drawing the yellow frame too (include_yellow_frame=True)
        res_with_frame = await cad_draw_from_pdf_page(
            "dummy.pdf",
            page_number=1,
            include_yellow_frame=True,
            driver=drv,
        )
        assert res_with_frame["status"] == "success"
        assert res_with_frame["data"]["include_yellow_frame"] is True
        assert res_with_frame["data"]["yellow_lines_drawn"] == 46
        assert res_with_frame["data"]["yellow_texts_drawn"] == 43
        assert res_with_frame["data"]["total_drawn"] == 89 + 3

        # 4. Verify cad_scan_and_replace_files preview scan
        scan_res = await cad_scan_and_replace_files(
            [str(cad_file)],
            {"PUMP-101": "PUMP-202"},
            preview_only=True,
            driver=drv,
        )
        assert scan_res["status"] == "success"
        assert scan_res["data"]["file_count"] == 1

        # 5. Verify cad_auto_cross_reference scan
        xref_res = await cad_auto_cross_reference(
            [str(cad_file)],
            action="scan",
            page_mode="filename",
            driver=drv,
        )
        assert xref_res["status"] == "success"
        assert xref_res["data"]["file_count"] == 1

    asyncio.run(_run())



def test_draw_batch_and_compact_query(
    mock_driver: Tuple[ZunoCadDriver, MockApplication, Path], tmp_path: Path
) -> None:
    """`cad_draw_batch` draws file + inline entities in one call; `cad_query_entities` summarises and truncates."""
    import json

    from mcp_zunocad.tools import cad_draw_batch

    drv, _app, _cad_file = mock_driver
    batch_file = tmp_path / "batch.json"
    batch_file.write_text(
        json.dumps(
            {
                "lines": [[0, 0, 10, 0], [10, 0, 10, 10]],
                "polylines": [{"points": [[20, 20], [30, 20], [30, 30]], "closed": True}],
                "texts": [{"text": "ﾃｽﾄ", "x": 5, "y": 15, "height": 2.5, "width": 2.0}],
            }
        ),
        encoding="utf-8",
    )

    async def _run() -> None:
        res = await cad_draw_batch(
            json_path=str(batch_file),
            circles=[[50, 50, 1.5]],
            texts=[{"text": "A", "x": 1, "y": 2}],
            driver=drv,
        )
        assert res["status"] == "success", res
        # 2 lines + closed 3-point polyline (3 segments)
        assert res["data"]["lines_drawn"] == 5
        assert res["data"]["circles_drawn"] == 1
        assert res["data"]["texts_drawn"] == 2
        assert res["data"]["total_drawn"] == 8

        empty = await cad_draw_batch(driver=drv)
        assert empty["status"] == "error"
        bad = await cad_draw_batch(lines=[[1, 2, 3]], driver=drv)
        assert bad["status"] == "error"

        summary = await cad_query_entities(sheet_index=0, summary_only=True, driver=drv)
        assert summary["status"] == "success"
        assert "entities" not in summary["data"]
        assert sum(summary["data"]["summary"]["by_class"].values()) == summary["data"]["count"]

        capped = await cad_query_entities(sheet_index=0, limit=1, driver=drv)
        assert len(capped["data"]["entities"]) == 1
        assert capped["data"]["truncated"] is (capped["data"]["count"] > 1)

    asyncio.run(_run())
