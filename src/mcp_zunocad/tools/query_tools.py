"""Group 6: Query, Spatial Filtering, Measurement & BOM/Xref Extraction MCP Tools (`query_tools.py`)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from mcp_zunocad.tools._mcp_adapter import register_tools
from mcp_zunocad.core import (
    BoundingBox,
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


async def cad_query_entities(
    class_filter: Optional[Sequence[Union[str, int]]] = None,
    layer_no: Optional[int] = None,
    min_x: Optional[float] = None,
    min_y: Optional[float] = None,
    max_x: Optional[float] = None,
    max_y: Optional[float] = None,
    sheet_index: Optional[int] = None,
    include_group_children: bool = True,
    summary_only: bool = False,
    limit: Optional[int] = 200,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Query and filter CAD entities by `ZwClassType` (e.g. `'TextData'`, `'LineData'`, `0x20`), `layer_no`, and 2D bounding box. Always returns `summary` (counts by class and by layer, overall bounding box). Set `summary_only=true` to skip the entity list. The list is cut to `limit` items (default 200) to save tokens; narrow it with filters rather than raising the limit."""
    drv = driver or get_driver()
    bbox: Optional[BoundingBox] = None
    if None not in (min_x, min_y, max_x, max_y):
        bbox = BoundingBox(
            min_x=float(min_x),  # type: ignore[arg-type]
            min_y=float(min_y),  # type: ignore[arg-type]
            max_x=float(max_x),  # type: ignore[arg-type]
            max_y=float(max_y),  # type: ignore[arg-type]
        )
    try:
        items = await run_in_sta(
            drv.query_entities,
            class_filter=class_filter,
            layer_no=layer_no,
            bounding_box=bbox,
            sheet_index=sheet_index,
            include_group_children=include_group_children,
        )
        by_class: Dict[str, int] = {}
        by_layer: Dict[str, int] = {}
        boxes = []
        for e in items:
            by_class[e.class_name] = by_class.get(e.class_name, 0) + 1
            by_layer[str(e.layer_no)] = by_layer.get(str(e.layer_no), 0) + 1
            if e.bounding_box is not None:
                boxes.append(e.bounding_box)
        summary: Dict[str, Any] = {"by_class": by_class, "by_layer": by_layer, "bounding_box": None}
        if boxes:
            summary["bounding_box"] = {
                "min_x": round(min(b.min_x for b in boxes), 3),
                "min_y": round(min(b.min_y for b in boxes), 3),
                "max_x": round(max(b.max_x for b in boxes), 3),
                "max_y": round(max(b.max_y for b in boxes), 3),
            }
        data: Dict[str, Any] = {"count": len(items), "summary": summary}
        if not summary_only:
            cap = len(items) if limit is None or limit <= 0 else int(limit)
            data["entities"] = [e.model_dump() for e in items[:cap]]
            data["truncated"] = len(items) > cap
        return _format_success(
            "cad_query_entities",
            f"Queried {len(items)} matching CAD entity(ies).",
            data,
        )
    except Exception as exc:
        return _format_error("cad_query_entities", exc)


async def cad_get_entity_detail(
    entity_id: str,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Retrieve complete geometric/annotation attributes and COM reflection details for a single `entity_id`."""
    drv = driver or get_driver()
    try:
        detail = await run_in_sta(drv.get_entity_detail, entity_id)
        return _format_success(
            "cad_get_entity_detail",
            f"Retrieved details for entity '{entity_id}'.",
            detail,
        )
    except Exception as exc:
        return _format_error("cad_get_entity_detail", exc)


async def cad_measure_distance(
    points: Optional[Sequence[Union[Dict[str, float], Sequence[float]]]] = None,
    x1: Optional[float] = None,
    y1: Optional[float] = None,
    x2: Optional[float] = None,
    y2: Optional[float] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Measure Euclidean distance between 2 points `(x1, y1)` -> `(x2, y2)`, or path length, perimeter, and Shoelace polygon area for `points`."""
    drv = driver or get_driver()
    try:
        if points is not None:
            norm_pts = _normalize_points(points)
        elif None not in (x1, y1, x2, y2):
            norm_pts = [(float(x1), float(y1)), (float(x2), float(y2))]  # type: ignore[arg-type]
        else:
            norm_pts = []
        res = await run_in_sta(drv.measure_geometry, norm_pts)
        return _format_success(
            "cad_measure_distance",
            f"Measured geometry across {res.get('point_count', 0)} point(s): direct_distance={res.get('direct_distance')}.",
            res,
        )
    except Exception as exc:
        return _format_error("cad_measure_distance", exc)


async def cad_extract_bom_and_xref(
    xref_regex: str = r"^[A-Z0-9_\-\./]+$",
    sheet_index: Optional[int] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Extract Bill of Materials (BOM) frequency counts and Cross-Reference (Xref) coordinate maps from drawing `TextData`."""
    drv = driver or get_driver()
    try:
        res = await run_in_sta(
            drv.extract_bom_and_xref,
            xref_regex=xref_regex,
            sheet_index=sheet_index,
        )
        return _format_success(
            "cad_extract_bom_and_xref",
            f"Extracted {res.get('unique_strings', 0)} unique text strings and {res.get('matched_xref_keys', 0)} Xref tag(s).",
            res,
        )
    except Exception as exc:
        return _format_error("cad_extract_bom_and_xref", exc)


# Compatibility alias
cad_measure_geometry = cad_measure_distance


def register_query_tools(mcp: Any) -> List[str]:
    """Register Group 6 Query & Measurement tools onto a FastMCP server instance."""
    tools = [
        cad_query_entities,
        cad_get_entity_detail,
        cad_measure_distance,
        cad_extract_bom_and_xref,
    ]
    return register_tools(mcp, tools)
