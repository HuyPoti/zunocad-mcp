"""Group 2: Structure Management MCP Tools for Zuno CAD (`structure_tools.py`).

Covers Sheet/`DataBase` enumeration and switching (DISPID 2066), Layer management, and Viewport/Zoom controls.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from mcp_zunocad.tools._mcp_adapter import register_tools
from mcp_zunocad.core import (
    ToolResponse,
    ZunoCadDriver,
    ZunoCadError,
    get_driver,
    run_in_sta,
)


def _format_success(tool_name: str, message: str, data: Dict[str, Any]) -> Dict[str, Any]:
    return ToolResponse(
        status="success",
        tool=tool_name,
        message=message,
        data=data,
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


async def cad_list_sheets(
    max_sheets: int = 64,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """List all drawing sheets (`DataBase` instances) in the active Zuno CAD document."""
    drv = driver or get_driver()
    try:
        sheets = await run_in_sta(drv.list_sheets, None, max_sheets)
        payload = [s.model_dump() for s in sheets]
        return _format_success(
            "cad_list_sheets",
            f"Discovered {len(payload)} sheet(s) in active document.",
            {"sheet_count": len(payload), "sheets": payload},
        )
    except Exception as exc:
        return _format_error("cad_list_sheets", exc)


async def cad_switch_sheet(
    sheet_index: int,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Switch the active drawing sheet (`DataBase`) using DISPID 2066 (`ChangeDataBase`)."""
    drv = driver or get_driver()
    try:
        changed = await run_in_sta(drv.switch_sheet, sheet_index)
        return _format_success(
            "cad_switch_sheet",
            f"Switched to sheet index {sheet_index} (success={changed}).",
            {"sheet_index": sheet_index, "changed": bool(changed)},
        )
    except Exception as exc:
        return _format_error("cad_switch_sheet", exc)


async def cad_list_layers(
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """List all drawing layers in the active Zuno CAD `DataBase`."""
    drv = driver or get_driver()
    try:
        layers = await run_in_sta(drv.list_layers)
        payload = [l.model_dump() for l in layers]
        return _format_success(
            "cad_list_layers",
            f"Retrieved {len(payload)} layer(s).",
            {"layer_count": len(payload), "layers": payload},
        )
    except Exception as exc:
        return _format_error("cad_list_layers", exc)


async def cad_set_layer_state(
    layer_no: int,
    visible: Optional[bool] = None,
    locked: Optional[bool] = None,
    printable: Optional[bool] = None,
    name: Optional[str] = None,
    color: Optional[int] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Update visibility, lock state, printable flag, name, or color of a Zuno CAD layer."""
    drv = driver or get_driver()
    try:
        layer_info = await run_in_sta(
            drv.set_layer_state,
            layer_no,
            visible=visible,
            locked=locked,
            printable=printable,
            name=name,
            color=color,
        )
        return _format_success(
            "cad_set_layer_state",
            f"Updated layer {layer_no}.",
            {"layer": layer_info.model_dump()},
        )
    except Exception as exc:
        return _format_error("cad_set_layer_state", exc)


async def cad_create_layer(
    name: str,
    layer_no: Optional[int] = None,
    color: int = 1,
    visible: bool = True,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Create or initialize a new layer in the active Zuno CAD `DataBase`."""
    drv = driver or get_driver()
    try:
        layer_info = await run_in_sta(
            drv.create_layer,
            name,
            layer_no,
            color=color,
            visible=visible,
        )
        return _format_success(
            "cad_create_layer",
            f"Created layer '{layer_info.name}' (#{layer_info.layer_no}).",
            {"layer": layer_info.model_dump()},
        )
    except Exception as exc:
        return _format_error("cad_create_layer", exc)


async def cad_zoom_extents(
    mode: str = "extents",
    center_x: Optional[float] = None,
    center_y: Optional[float] = None,
    scale: Optional[float] = None,
    min_x: Optional[float] = None,
    min_y: Optional[float] = None,
    max_x: Optional[float] = None,
    max_y: Optional[float] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Zoom/control the active Zuno CAD viewport (`extents`, `window`, `scale`, `center`)."""
    drv = driver or get_driver()
    try:
        res = await run_in_sta(
            drv.zoom_view,
            mode,
            center_x=center_x,
            center_y=center_y,
            scale=scale,
            min_x=min_x,
            min_y=min_y,
            max_x=max_x,
            max_y=max_y,
        )
        return _format_success(
            "cad_zoom_extents",
            f"Executed viewport zoom ({mode}).",
            res,
        )
    except Exception as exc:
        return _format_error("cad_zoom_extents", exc)


# Compatibility alias (`cad_zoom_view` / `cad_zoom_extents`)
cad_zoom_view = cad_zoom_extents


def register_structure_tools(mcp: Any) -> List[str]:
    """Register Group 2 Structure Management tools onto a FastMCP server instance."""
    tools = [
        cad_list_sheets,
        cad_switch_sheet,
        cad_list_layers,
        cad_set_layer_state,
        cad_create_layer,
        cad_zoom_extents,
    ]
    return register_tools(mcp, tools)
