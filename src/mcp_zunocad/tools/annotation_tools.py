"""Group 4: Annotation & Dimension MCP Tools for Zuno CAD (`annotation_tools.py`).

Covers reading/adding/replacing `TextData` (`ZwClassType.zwText = 0x20`) with left-bottom anchor
adjustment (`BasePoints(0)`), Japanese Full-width (Zenkaku) <-> Half-width (Hankaku) conversion,
Linear Dimensions (`zwDimension = 0x40`), and Leader callouts (`zwLeader = 0x100`).
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from mcp_zunocad.tools._mcp_adapter import register_tools
from mcp_zunocad.core import (
    Point2D,
    ToolResponse,
    ZunoCadDriver,
    ZunoCadError,
    convert_japanese_width,
    get_driver,
    run_in_sta,
    safe_entity_edit,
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


async def cad_list_texts(
    sheet_index: Optional[int] = None,
    include_groups: bool = True,
    pattern: Optional[str] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """List all editable `TextData` (`0x20`) entities across sheets and nested `zwGroup` (`0x400`) containers."""
    drv = driver or get_driver()
    try:
        items = await run_in_sta(
            drv.list_texts,
            None,
            sheet_index=sheet_index,
            include_groups=include_groups,
            pattern=pattern,
        )
        payload = [t.model_dump() for t in items]
        return _format_success(
            "cad_list_texts",
            f"Found {len(payload)} TextData entities.",
            {"count": len(payload), "texts": payload},
        )
    except Exception as exc:
        return _format_error("cad_list_texts", exc)


async def cad_find_text_at_point(
    target_x: float,
    target_y: float,
    tolerance: float = 1.0,
    sheet_index: Optional[int] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Find the `TextData` entity closest to `(target_x, target_y)` within `tolerance`."""
    drv = driver or get_driver()
    try:
        found = await run_in_sta(
            drv.find_text_at_point,
            target_x,
            target_y,
            tolerance=tolerance,
            sheet_index=sheet_index,
        )
        return _format_success(
            "cad_find_text_at_point",
            f"Text search at ({target_x}, {target_y}) completed (found={found is not None}).",
            {"found": found is not None, "text_entity": found.model_dump() if found else None},
        )
    except Exception as exc:
        return _format_error("cad_find_text_at_point", exc)


async def cad_add_text(
    text: str,
    x: float,
    y: float,
    height: float = 2.5,
    angle: float = 0.0,
    font_name: Optional[str] = None,
    layer_no: Optional[int] = None,
    color: Optional[int] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Add a new `TextData` annotation at `(x, y)`."""
    drv = driver or get_driver()
    try:
        entity = await run_in_sta(
            drv.add_text,
            text,
            x,
            y,
            height=height,
            angle=angle,
            font_name=font_name,
            layer_no=layer_no,
            color=color,
        )
        return _format_success(
            "cad_add_text",
            f"Added TextData '{entity.entity_id}' ('{text}') at ({x}, {y}).",
            {"text_entity": entity.model_dump()},
        )
    except Exception as exc:
        return _format_error("cad_add_text", exc)


async def cad_find_replace_text(
    replacements: Mapping[str, str],
    exact_match: bool = False,
    anchor_mode: str = "left_bottom",
    width_conversion: Optional[str] = None,
    sheet_index: Optional[int] = None,
    auto_save: bool = False,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Find and replace strings across all `TextData` entities (including inside `zwGroup`) with `BasePoints(0)` anchor preservation and optional Zenkaku/Hankaku conversion."""
    drv = driver or get_driver()

    def _work() -> Dict[str, Any]:
        res = drv.find_replace_texts(
            replacements,
            exact_match=exact_match,
            anchor_mode=anchor_mode,
            sheet_index=sheet_index,
            auto_save=False,
        )
        converted_count = 0
        if width_conversion:
            doc = drv.get_active_document()
            for _eid, _sidx, text_obj, _ingrp in drv.iter_entities(
                document=doc,
                class_types=[drv.TEXT_CLASS_TYPE],
                sheet_index=sheet_index,
                include_group_children=True,
            ):
                if getattr(text_obj, "LayerNo", None) in (18, 19, 20):
                    continue
                cur = getattr(text_obj, "Text", None)
                if not isinstance(cur, str):
                    continue
                conv = convert_japanese_width(cur, mode=width_conversion)
                if conv != cur:
                    old_anchor = drv._get_text_anchor_point(text_obj, anchor_mode)
                    with safe_entity_edit(text_obj, doc):
                        text_obj.Text = conv
                        drv._apply_text_anchor_adjustment(text_obj, anchor_mode, old_anchor)
                    converted_count += 1
        res["width_converted_entities"] = converted_count

        if auto_save and (res["modified_entities"] > 0 or converted_count > 0):
            res["save_result"] = drv.save_document()
        return res

    try:
        res = await run_in_sta(_work)
        bpath = None
        save_res = res.get("save_result")
        if isinstance(save_res, dict) and isinstance(save_res.get("backup"), dict):
            bpath = save_res["backup"].get("backup_path")
        return _format_success(
            "cad_find_replace_text",
            f"Modified {res.get('modified_entities', 0)} text entities ({res.get('total_occurrences', 0)} occurrences).",
            res,
            backup_path=bpath,
        )
    except Exception as exc:
        return _format_error("cad_find_replace_text", exc)


async def cad_convert_text_width(
    text: Optional[str] = None,
    mode: str = "to_halfwidth",
    ascii_only: bool = False,
    apply_to_document: bool = False,
    anchor_mode: str = "left_bottom",
    sheet_index: Optional[int] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Convert Full-width (Zenkaku) <-> Half-width (Hankaku) text string or apply across all `TextData` entities in the active document."""
    drv = driver or get_driver()

    def _work() -> Dict[str, Any]:
        out_str = convert_japanese_width(text, mode=mode, ascii_only=ascii_only) if text is not None else None
        updated_entities = 0
        if apply_to_document:
            doc = drv.get_active_document()
            for _eid, _sidx, text_obj, _ingrp in drv.iter_entities(
                document=doc,
                class_types=[drv.TEXT_CLASS_TYPE],
                sheet_index=sheet_index,
                include_group_children=True,
            ):
                if getattr(text_obj, "LayerNo", None) in (18, 19, 20):
                    continue
                cur = getattr(text_obj, "Text", None)
                if not isinstance(cur, str):
                    continue
                conv = convert_japanese_width(cur, mode=mode, ascii_only=ascii_only)
                if conv != cur:
                    old_anchor = drv._get_text_anchor_point(text_obj, anchor_mode)
                    with safe_entity_edit(text_obj, doc):
                        text_obj.Text = conv
                        drv._apply_text_anchor_adjustment(text_obj, anchor_mode, old_anchor)
                    updated_entities += 1
        return {
            "mode": mode,
            "input_text": text,
            "converted_text": out_str,
            "updated_document_entities": updated_entities,
        }

    try:
        res = await run_in_sta(_work)
        return _format_success(
            "cad_convert_text_width",
            f"Completed character width conversion ({mode}).",
            res,
        )
    except Exception as exc:
        return _format_error("cad_convert_text_width", exc)


async def cad_add_dimension_linear(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    text_x: float,
    text_y: float,
    layer_no: Optional[int] = None,
    color: Optional[int] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Add a linear dimension (`DimensionData`, `ZwClassType.zwDimension = 0x40`) between `(x1, y1)` and `(x2, y2)`."""
    drv = driver or get_driver()
    try:
        entity = await run_in_sta(
            drv.add_dimension_linear,
            x1,
            y1,
            x2,
            y2,
            text_x,
            text_y,
            layer_no=layer_no,
            color=color,
        )
        return _format_success(
            "cad_add_dimension_linear",
            f"Added Linear Dimension '{entity.entity_id}'.",
            {"entity": entity.model_dump()},
        )
    except Exception as exc:
        return _format_error("cad_add_dimension_linear", exc)


async def cad_add_leader(
    points: Sequence[Union[Dict[str, float], Sequence[float]]],
    text: str = "",
    layer_no: Optional[int] = None,
    color: Optional[int] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Add a leader callout arrow (`LeaderData`, `ZwClassType.zwLeader = 0x100`) with annotation text."""
    drv = driver or get_driver()
    try:
        norm_pts = _normalize_points(points)
        entity = await run_in_sta(
            drv.add_leader,
            norm_pts,
            text,
            layer_no=layer_no,
            color=color,
        )
        return _format_success(
            "cad_add_leader",
            f"Added Leader '{entity.entity_id}' with text '{text}'.",
            {"entity": entity.model_dump()},
        )
    except Exception as exc:
        return _format_error("cad_add_leader", exc)


# Aliases for naming consistency
cad_get_all_texts = cad_list_texts
cad_replace_texts = cad_find_replace_text
cad_add_dimension = cad_add_dimension_linear


def register_annotation_tools(mcp: Any) -> List[str]:
    """Register Group 4 Annotation & Dimension tools onto a FastMCP server instance."""
    tools = [
        cad_list_texts,
        cad_find_text_at_point,
        cad_add_text,
        cad_find_replace_text,
        cad_convert_text_width,
        cad_add_dimension_linear,
        cad_add_leader,
    ]
    return register_tools(mcp, tools)
