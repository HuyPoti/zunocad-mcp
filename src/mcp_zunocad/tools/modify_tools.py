"""Group 5: Entity Modification & Group Inspection MCP Tools for Zuno CAD (`modify_tools.py`).

Covers Move, Copy, Rotate, Scale, Delete (in-drawing entity removal), and `zwGroup` (`0x400`) inspection.
"""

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


async def cad_move_entities(
    entity_ids: Sequence[str],
    dx: float,
    dy: float,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Translate one or more CAD entities by `(dx, dy)` within the safe `Edit`/`Validate` transaction."""
    drv = driver or get_driver()
    try:
        items = await run_in_sta(drv.move_entities, entity_ids, dx, dy)
        payload = [e.model_dump() for e in items]
        return _format_success(
            "cad_move_entities",
            f"Moved {len(payload)} entity(ies) by ({dx}, {dy}).",
            {"moved_count": len(payload), "entities": payload},
        )
    except Exception as exc:
        return _format_error("cad_move_entities", exc)


async def cad_copy_entities(
    entity_ids: Sequence[str],
    dx: float,
    dy: float,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Duplicate one or more CAD entities with translation offset `(dx, dy)`."""
    drv = driver or get_driver()
    try:
        items = await run_in_sta(drv.copy_entities, entity_ids, dx, dy)
        payload = [e.model_dump() for e in items]
        return _format_success(
            "cad_copy_entities",
            f"Copied {len(payload)} entity(ies) with offset ({dx}, {dy}).",
            {"copied_count": len(payload), "entities": payload},
        )
    except Exception as exc:
        return _format_error("cad_copy_entities", exc)


async def cad_rotate_entities(
    entity_ids: Sequence[str],
    center_x: float,
    center_y: float,
    angle_deg: float,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Rotate one or more CAD entities around `(center_x, center_y)` by `angle_deg` degrees."""
    drv = driver or get_driver()
    try:
        items = await run_in_sta(
            drv.rotate_entities,
            entity_ids,
            center_x,
            center_y,
            angle_deg,
        )
        payload = [e.model_dump() for e in items]
        return _format_success(
            "cad_rotate_entities",
            f"Rotated {len(payload)} entity(ies) by {angle_deg} deg around ({center_x}, {center_y}).",
            {"rotated_count": len(payload), "entities": payload},
        )
    except Exception as exc:
        return _format_error("cad_rotate_entities", exc)


async def cad_scale_entities(
    entity_ids: Sequence[str],
    center_x: float,
    center_y: float,
    scale_factor: float,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Scale one or more CAD entities relative to `(center_x, center_y)` by `scale_factor`."""
    drv = driver or get_driver()
    try:
        items = await run_in_sta(
            drv.scale_entities,
            entity_ids,
            center_x,
            center_y,
            scale_factor,
        )
        payload = [e.model_dump() for e in items]
        return _format_success(
            "cad_scale_entities",
            f"Scaled {len(payload)} entity(ies) by factor {scale_factor}.",
            {"scaled_count": len(payload), "entities": payload},
        )
    except Exception as exc:
        return _format_error("cad_scale_entities", exc)


async def cad_delete_entities(
    entity_ids: Sequence[str],
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Delete specified geometric/annotation entities inside the active Zuno CAD `DataBase`."""
    drv = driver or get_driver()
    try:
        res = await run_in_sta(drv.delete_entities, entity_ids)
        return _format_success(
            "cad_delete_entities",
            f"Deleted {res.get('deleted_count', 0)} entity(ies) from drawing DataBase.",
            res,
        )
    except Exception as exc:
        return _format_error("cad_delete_entities", exc)


async def cad_inspect_groups(
    sheet_index: Optional[int] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Inspect all `zwGroup` (`0x400`) group/block containers and their nested child entities/texts."""
    drv = driver or get_driver()
    try:
        groups = await run_in_sta(drv.inspect_groups, None, sheet_index=sheet_index)
        payload = [g.model_dump() for g in groups]
        return _format_success(
            "cad_inspect_groups",
            f"Inspected {len(payload)} Group (`zwGroup`) container(s).",
            {"group_count": len(payload), "groups": payload},
        )
    except Exception as exc:
        return _format_error("cad_inspect_groups", exc)


def register_modify_tools(mcp: Any) -> List[str]:
    """Register Group 5 Entity Modification tools onto a FastMCP server instance."""
    tools = [
        cad_move_entities,
        cad_copy_entities,
        cad_rotate_entities,
        cad_scale_entities,
        cad_delete_entities,
        cad_inspect_groups,
    ]
    return register_tools(mcp, tools)
