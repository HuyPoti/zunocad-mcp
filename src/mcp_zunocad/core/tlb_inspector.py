"""Type Library (`DrawCAD.tlb`) and live COM object inspector for Photron Zuno RAPID CAD.

Provides:
1. Static catalog of known `ZwClassType` bitmasks, `DISPID`s, and interface specifications
   verified against `zwDrawCAD.Application` (`DrawCAD.tlb`).
2. Dynamic COM type library (`ITypeLib` / `ITypeInfo`) and runtime `IDispatch` introspection
   with graceful fallback when Zuno CAD is not installed or not running.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from .models import CLASS_TYPE_NAMES, KnownDispid, ZwClassType

logger = logging.getLogger("mcp_zunocad.tlb_inspector")

PROG_ID = "zwDrawCAD.Application"

KNOWN_INTERFACES_SPEC: Dict[str, Dict[str, Any]] = {
    "IApplication": {
        "prog_id": PROG_ID,
        "description": "Root Photron Zuno RAPID CAD OLE Automation Application object",
        "properties": {
            "Visible": {"type": "bool", "access": "read/write", "description": "Show or hide main CAD window"},
            "Documents": {"type": "IDocuments", "access": "read", "description": "Collection of open CAD documents"},
            "ActiveDocument": {"type": "IDocument", "access": "read", "description": "Currently active CAD drawing document"},
            "FullName": {"type": "str", "access": "read", "description": "Executable path of Zuno CAD"},
            "Version": {"type": "str", "access": "read", "description": "Zuno CAD version string"},
        },
        "methods": {
            "Quit": {"args": [], "returns": "void", "description": "Terminate the CAD application process"},
            "PrintAll": {"args": ["show_dialog: bool = True"], "returns": "bool", "description": "Print/export all open documents"},
            "GetLastError": {"args": [], "returns": "int", "description": "Return last CAD engine error code"},
        },
    },
    "IDocuments": {
        "description": "Collection managing open Zuno CAD drawings (.zsdx / .zsd)",
        "properties": {
            "Count": {"type": "int", "access": "read", "description": "Number of open documents"},
        },
        "methods": {
            "Open": {"args": ["file_path: str", "flags: int = 0", "read_only: bool = False"], "returns": "IDocument", "description": "Open an existing .zsdx/.zsd drawing"},
            "Add": {"args": [], "returns": "IDocument", "description": "Create a new blank CAD document"},
            "Item": {"args": ["index: int"], "returns": "IDocument", "description": "Get open document by index"},
        },
    },
    "IDocument": {
        "description": "Represents an open CAD drawing file containing one or more DataBase sheets",
        "properties": {
            "Name": {"type": "str", "access": "read", "description": "File name of the document"},
            "FullName": {"type": "str", "access": "read", "description": "Full path of the document on disk"},
            "DataBase": {"type": "IDataBase", "access": "read", "description": "Active drawing sheet database"},
            "View": {"type": "IView", "access": "read", "description": "Active viewport controller"},
        },
        "methods": {
            "Close": {"dispid": int(KnownDispid.DOC_CLOSE), "args": [], "returns": "bool", "description": "Close the document (DISPID 2049)"},
            "Save": {"dispid": int(KnownDispid.DOC_SAVE), "args": [], "returns": "bool", "description": "Save document in-place (DISPID 2050)"},
            "SaveAs": {"dispid": int(KnownDispid.DOC_SAVE_AS), "args": ["file_path: str", "version: int = 0", "overwrite: bool = False"], "returns": "bool", "description": "Save document to path (DISPID 2051)"},
            "ChangeDataBase": {"dispid": int(KnownDispid.DOC_CHANGE_DATABASE), "args": ["database_index: int"], "returns": "bool", "description": "Switch active sheet/DataBase (DISPID 2066)"},
        },
    },
    "IDataBase": {
        "description": "Drawing database container storing geometric, annotation, group, and layer objects",
        "properties": {
            "Name": {"type": "str", "access": "read/write", "description": "Sheet/DataBase name"},
            "Layers": {"type": "ILayers", "access": "read", "description": "Layer table of this database"},
            "CurrentLayerNo": {"type": "int", "access": "read/write", "description": "Active layer number"},
        },
        "methods": {
            "GetClassTypeHeadPosition": {"args": ["class_type: int"], "returns": "int (POSITION)", "description": "Get starting iterator position for given ZwClassType"},
            "GetClassTypeNext": {"args": ["pos_ref: VARIANT(VT_BYREF|VT_I4)", "class_type: int"], "returns": "IDrawData", "description": "Fetch entity at pos_ref and advance pos_ref to next position"},
            "AddLine": {"args": ["x1: float", "y1: float", "x2: float", "y2: float"], "returns": "ILineData", "description": "Add a 2D line segment"},
            "AddCircle": {"args": ["cx: float", "cy: float", "radius: float"], "returns": "ICircleData", "description": "Add a 2D circle"},
            "AddArc": {"args": ["cx: float", "cy: float", "radius: float", "start_angle: float", "end_angle: float"], "returns": "IArcData", "description": "Add a 2D circular arc"},
            "AddPoint": {"args": ["x: float", "y: float"], "returns": "IPointData", "description": "Add a 2D point entity"},
            "AddPolyline": {"args": ["points: list[tuple[float, float]]", "closed: bool = False"], "returns": "IPolylineData", "description": "Add a 2D polyline"},
            "AddText": {"args": ["text: str", "x: float", "y: float", "height: float", "angle: float = 0.0"], "returns": "ITextData", "description": "Add a TextData annotation"},
            "AddDimensionLinear": {"args": ["x1: float", "y1: float", "x2: float", "y2: float", "tx: float", "ty: float"], "returns": "IDimensionData", "description": "Add a linear dimension"},
            "AddLeader": {"args": ["points: list[tuple[float, float]]", "text: str"], "returns": "ILeaderData", "description": "Add a leader annotation"},
            "AddHatch": {"args": ["boundary_points: list[tuple[float, float]]", "pattern: str"], "returns": "IHatchData", "description": "Add a hatch fill area"},
            "DeleteEntity": {"args": ["entity: IDrawData"], "returns": "bool", "description": "Delete entity from database"},
        },
    },
    "IDrawData": {
        "description": "Base interface inherited by all CAD entities (TextData, LineData, CircleData, GroupData, etc.)",
        "properties": {
            "ClassType": {"type": "int", "access": "read", "description": "ZwClassType bitmask identifier"},
            "Edit": {"type": "bool", "access": "read/write", "description": "Must be set to True before modifying properties, then False after Validate(doc)"},
            "LayerNo": {"type": "int", "access": "read/write", "description": "Layer index"},
            "Color": {"type": "int", "access": "read/write", "description": "Entity color index"},
            "LineType": {"type": "int", "access": "read/write", "description": "Entity line style index"},
            "LineWidth": {"type": "float", "access": "read/write", "description": "Entity line weight"},
            "BasePoint": {"type": "IPoint2D", "access": "read/write", "description": "Primary reference coordinate (x, y)"},
        },
        "methods": {
            "Validate": {"args": ["document: IDocument"], "returns": "bool", "description": "Commit and validate entity changes against document"},
            "Move": {"args": ["dx: float", "dy: float"], "returns": "bool", "description": "Translate entity by (dx, dy)"},
            "Rotate": {"args": ["cx: float", "cy: float", "angle_deg: float"], "returns": "bool", "description": "Rotate entity around (cx, cy)"},
            "Scale": {"args": ["cx: float", "cy: float", "scale_factor: float"], "returns": "bool", "description": "Scale entity relative to (cx, cy)"},
            "Copy": {"args": ["dx: float", "dy: float"], "returns": "IDrawData", "description": "Duplicate entity with offset (dx, dy)"},
            "Delete": {"args": [], "returns": "bool", "description": "Mark entity as deleted"},
        },
    },
    "ITextData": {
        "inherits": "IDrawData",
        "class_type": int(ZwClassType.zwText),
        "description": "Editable text entity (`ZwClassType.zwText = 0x20`)",
        "properties": {
            "Text": {"type": "str", "access": "read/write", "description": "UTF-16 string content"},
            "Height": {"type": "float", "access": "read/write", "description": "Character height in mm"},
            "Width": {"type": "float", "access": "read/write", "description": "Character width in mm"},
            "Angle": {"type": "float", "access": "read/write", "description": "Text rotation angle"},
            "FontName": {"type": "str", "access": "read/write", "description": "Font family name"},
            "BasePoint": {"type": "IPoint2D", "access": "read/write", "description": "Reference point"},
        },
        "methods": {
            "BasePoints": {"args": ["index: int (0=left_bottom)"], "returns": "IPoint2D", "description": "Return anchor corner coordinates"},
        },
    },
    "IGroupData": {
        "inherits": "IDrawData",
        "class_type": int(ZwClassType.zwGroup),
        "description": "Composite group/block container (`ZwClassType.zwGroup = 0x400`)",
        "properties": {
            "Count": {"type": "int", "access": "read", "description": "Number of child entities in group"},
            "Name": {"type": "str", "access": "read/write", "description": "Group name"},
        },
        "methods": {
            "Item": {"args": ["index: int"], "returns": "IDrawData", "description": "Get child entity at index (0..Count-1)"},
        },
    },
}


def get_known_tlb_catalog() -> Dict[str, Any]:
    """Return the complete static + known specification of `DrawCAD.tlb`."""
    return {
        "prog_id": PROG_ID,
        "class_types": {
            name: {"hex": hex(val), "int": int(val), "data_class": CLASS_TYPE_NAMES.get(int(val), name)}
            for name, val in ZwClassType.__members__.items()
        },
        "known_dispids": {
            name: int(val) for name, val in KnownDispid.__members__.items()
        },
        "interfaces": KNOWN_INTERFACES_SPEC,
    }


def introspect_com_object(com_obj: Any, max_members: int = 200) -> Dict[str, Any]:
    """Inspect a live Python/COM object (`IDispatch` or mock) and return its attributes, methods, and TypeInfo."""
    if com_obj is None:
        return {"type": "NoneType", "attributes": [], "methods": [], "type_info": None}

    obj_type = type(com_obj).__name__
    attributes: List[str] = []
    methods: List[str] = []
    type_info_summary: Optional[Dict[str, Any]] = None

    # 1. Try IDispatch.GetTypeInfo if _oleobj_ is available
    oleobj = getattr(com_obj, "_oleobj_", None)
    if oleobj is not None:
        try:
            ti = oleobj.GetTypeInfo()
            doc_tuple = ti.GetDocumentation(-1)
            type_name = doc_tuple[0] if doc_tuple else "UnknownCOMType"
            attr = ti.GetTypeAttr()
            c_funcs = getattr(attr, "cFuncs", 0)
            c_vars = getattr(attr, "cVars", 0)
            funcs_list: List[Dict[str, Any]] = []
            for i in range(min(c_funcs, max_members)):
                try:
                    fd = ti.GetFuncDesc(i)
                    names = ti.GetNames(fd.memid)
                    fname = names[0] if names else f"memid_{fd.memid}"
                    funcs_list.append(
                        {
                            "name": fname,
                            "dispid": int(fd.memid),
                            "invkind": int(fd.invkind),
                            "params": list(names[1:]) if len(names) > 1 else [],
                        }
                    )
                except Exception:
                    continue
            type_info_summary = {
                "type_name": type_name,
                "func_count": c_funcs,
                "var_count": c_vars,
                "functions": funcs_list,
            }
        except Exception as exc:
            logger.debug("GetTypeInfo introspection skipped: %s", exc)

    # 2. Inspect Python wrapper attributes
    raw_names = [n for n in dir(com_obj) if not n.startswith("__")][:max_members]
    for name in raw_names:
        try:
            val = getattr(com_obj, name)
            if callable(val):
                methods.append(name)
            else:
                attributes.append(name)
        except Exception:
            attributes.append(name)

    return {
        "python_type": obj_type,
        "has_oleobj": oleobj is not None,
        "type_info": type_info_summary,
        "methods": sorted(set(methods)),
        "attributes": sorted(set(attributes)),
    }


def probe_system_tlb() -> Dict[str, Any]:
    """Probe the Windows Registry and COM subsystem for `zwDrawCAD.Application` (`DrawCAD.tlb`).

    Never raises an exception if Zuno CAD or `pywin32` is not installed; returns
    a diagnostic dictionary combining live Registry/COM findings with the known TLB catalog.
    """
    report: Dict[str, Any] = {
        "prog_id": PROG_ID,
        "pywin32_available": False,
        "clsid": None,
        "registered_in_registry": False,
        "live_com_accessible": False,
        "live_type_info": None,
        "catalog": get_known_tlb_catalog(),
    }

    try:
        import pythoncom  # type: ignore[import-untyped]
        import win32com.client  # type: ignore[import-untyped]

        report["pywin32_available"] = True
    except ImportError as exc:
        report["note"] = f"pywin32 not available ({exc}); using static DrawCAD.tlb catalog."
        return report

    try:
        clsid = pythoncom.MakePyIID(pythoncom.ProgIDFromCLSID(PROG_ID))  # type: ignore[arg-type]
        report["clsid"] = str(clsid)
        report["registered_in_registry"] = True
    except Exception:
        try:
            clsid_obj = pythoncom.CLSIDFromProgID(PROG_ID)
            report["clsid"] = str(clsid_obj)
            report["registered_in_registry"] = True
        except Exception as exc:
            report["note"] = f"ProgID '{PROG_ID}' not registered on this machine ({exc}); using static DrawCAD.tlb catalog."
            return report

    # Try checking if an active instance is already running without spawning a heavy GUI unnecessarily
    try:
        pythoncom.CoInitialize()
        try:
            active_app = win32com.client.GetActiveObject(PROG_ID)
            report["live_com_accessible"] = True
            report["live_type_info"] = introspect_com_object(active_app)
        except Exception:
            report["note"] = (
                f"ProgID '{PROG_ID}' is registered (CLSID {report['clsid']}), "
                "no active running instance attached during passive probe."
            )
        finally:
            pythoncom.CoUninitialize()
    except Exception as exc:
        report["note"] = f"COM probe note: {exc}"

    return report


if __name__ == "__main__":
    import json

    result = probe_system_tlb()
    print(json.dumps(result, indent=2, ensure_ascii=False))
