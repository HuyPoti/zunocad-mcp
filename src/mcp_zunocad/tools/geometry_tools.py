"""Group 3: Geometry & 2D Drafting MCP Tools for Zuno CAD (`geometry_tools.py`).

Covers drawing Line, Polyline, Rectangle, Circle, Arc, Point, and Hatch entities.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from mcp_zunocad.tools._mcp_adapter import register_tools
from mcp_zunocad.core import (
    Point2D,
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


def _normalize_points(
    points: Sequence[Union[Dict[str, float], Sequence[float], Tuple[float, float], Point2D]],
) -> List[Tuple[float, float]]:
    out: List[Tuple[float, float]] = []
    for pt in points:
        if isinstance(pt, Point2D):
            out.append((float(pt.x), float(pt.y)))
        elif isinstance(pt, dict):
            out.append((float(pt["x"]), float(pt["y"])))
        elif isinstance(pt, (list, tuple)) and len(pt) >= 2:
            out.append((float(pt[0]), float(pt[1])))
    return out


async def cad_draw_line(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    layer_no: Optional[int] = None,
    color: Optional[int] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Draw a 2D line segment (`LineData`, `ZwClassType.zwLine = 0x02`) from `(x1, y1)` to `(x2, y2)`."""
    drv = driver or get_driver()
    try:
        entity = await run_in_sta(
            drv.draw_line,
            x1,
            y1,
            x2,
            y2,
            layer_no=layer_no,
            color=color,
        )
        return _format_success(
            "cad_draw_line",
            f"Created Line entity '{entity.entity_id}' from ({x1}, {y1}) to ({x2}, {y2}).",
            {"entity": entity.model_dump()},
        )
    except Exception as exc:
        return _format_error("cad_draw_line", exc)


async def cad_draw_polyline(
    points: Sequence[Union[Dict[str, float], Sequence[float]]],
    closed: bool = False,
    layer_no: Optional[int] = None,
    color: Optional[int] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Draw a 2D polyline (`PolylineData`, `ZwClassType.zwPolyline = 0x10`) through a list of 2D vertices."""
    drv = driver or get_driver()
    try:
        norm_pts = _normalize_points(points)
        entity = await run_in_sta(
            drv.draw_polyline,
            norm_pts,
            closed=closed,
            layer_no=layer_no,
            color=color,
        )
        return _format_success(
            "cad_draw_polyline",
            f"Created Polyline entity '{entity.entity_id}' with {len(norm_pts)} vertices.",
            {"entity": entity.model_dump()},
        )
    except Exception as exc:
        return _format_error("cad_draw_polyline", exc)


async def cad_draw_rectangle(
    x: float,
    y: float,
    width: float,
    height: float,
    layer_no: Optional[int] = None,
    color: Optional[int] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Draw an axis-aligned 2D rectangle starting at corner `(x, y)` with dimensions `(width, height)`."""
    drv = driver or get_driver()
    try:
        entity = await run_in_sta(
            drv.draw_rectangle,
            x,
            y,
            width,
            height,
            layer_no=layer_no,
            color=color,
        )
        return _format_success(
            "cad_draw_rectangle",
            f"Created Rectangle '{entity.entity_id}' at ({x}, {y}) of size {width}x{height}.",
            {"entity": entity.model_dump()},
        )
    except Exception as exc:
        return _format_error("cad_draw_rectangle", exc)


async def cad_draw_circle(
    cx: float,
    cy: float,
    radius: float,
    layer_no: Optional[int] = None,
    color: Optional[int] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Draw a 2D circle (`CircleData`, `ZwClassType.zwCircle = 0x04`) centered at `(cx, cy)` with `radius`."""
    drv = driver or get_driver()
    try:
        entity = await run_in_sta(
            drv.draw_circle,
            cx,
            cy,
            radius,
            layer_no=layer_no,
            color=color,
        )
        return _format_success(
            "cad_draw_circle",
            f"Created Circle entity '{entity.entity_id}' at ({cx}, {cy}), R={radius}.",
            {"entity": entity.model_dump()},
        )
    except Exception as exc:
        return _format_error("cad_draw_circle", exc)


async def cad_draw_arc(
    cx: float,
    cy: float,
    radius: float,
    start_angle: float,
    end_angle: float,
    layer_no: Optional[int] = None,
    color: Optional[int] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Draw a 2D circular arc (`ArcData`, `ZwClassType.zwArc = 0x08`) centered at `(cx, cy)`."""
    drv = driver or get_driver()
    try:
        entity = await run_in_sta(
            drv.draw_arc,
            cx,
            cy,
            radius,
            start_angle,
            end_angle,
            layer_no=layer_no,
            color=color,
        )
        return _format_success(
            "cad_draw_arc",
            f"Created Arc entity '{entity.entity_id}' at ({cx}, {cy}), R={radius}, angles=[{start_angle}, {end_angle}].",
            {"entity": entity.model_dump()},
        )
    except Exception as exc:
        return _format_error("cad_draw_arc", exc)


async def cad_draw_point(
    x: float,
    y: float,
    layer_no: Optional[int] = None,
    color: Optional[int] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Draw a 2D point entity (`PointData`, `ZwClassType.zwPoint = 0x01`) at `(x, y)`."""
    drv = driver or get_driver()
    try:
        entity = await run_in_sta(
            drv.draw_point,
            x,
            y,
            layer_no=layer_no,
            color=color,
        )
        return _format_success(
            "cad_draw_point",
            f"Created Point entity '{entity.entity_id}' at ({x}, {y}).",
            {"entity": entity.model_dump()},
        )
    except Exception as exc:
        return _format_error("cad_draw_point", exc)


async def cad_create_hatch(
    boundary_points: Sequence[Union[Dict[str, float], Sequence[float]]],
    pattern: str = "ANSI31",
    scale: float = 1.0,
    angle: float = 0.0,
    layer_no: Optional[int] = None,
    color: Optional[int] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Create a 2D hatch fill (`HatchData`, `ZwClassType.zwHatch = 0x80`) inside `boundary_points`."""
    drv = driver or get_driver()
    try:
        norm_pts = _normalize_points(boundary_points)
        entity = await run_in_sta(
            drv.create_hatch,
            norm_pts,
            pattern,
            scale=scale,
            angle=angle,
            layer_no=layer_no,
            color=color,
        )
        return _format_success(
            "cad_create_hatch",
            f"Created Hatch entity '{entity.entity_id}' with pattern '{pattern}'.",
            {"entity": entity.model_dump()},
        )
    except Exception as exc:
        return _format_error("cad_create_hatch", exc)


def register_geometry_tools(mcp: Any) -> List[str]:
    """Register Group 3 Geometry & Drafting tools onto a FastMCP server instance."""
    tools = [
        cad_draw_line,
        cad_draw_polyline,
        cad_draw_rectangle,
        cad_draw_circle,
        cad_draw_arc,
        cad_draw_point,
        cad_create_hatch,
    ]
    return register_tools(mcp, tools)
