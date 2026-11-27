"""Group 8: ZSDX Find/Replace, Auto Cross-Reference, PDF Split & PDF-to-CAD Redraw MCP Tools.

Integrates the core toolset of the external `zsdx_find_replace` project (`core.scanner`, `core.replacer`,
`core.text_converter`, `core.cross_reference`, `core.pdf_splitter`) and the 1:1 Vector PDF page
circuit redraw engine directly into the `zunocad` MCP server.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from mcp_zunocad.core import (
    ToolResponse,
    ZunoCadDriver,
    ZunoCadError,
    ZunoCadValidationError,
    convert_japanese_width,
    get_driver,
    run_in_sta,
    safe_entity_edit,
)
from mcp_zunocad.tools._mcp_adapter import register_tools
from mcp_zunocad.tools.pdf_external import extract_external_pdf_page


def _find_zsdx_repo() -> Optional[Path]:
    """Locate the external `zsdx_find_replace` project that provides the `core.*` modules.

    Order: `ZSDX_FIND_REPLACE_PATH`, a sibling folder of this repo, then a parent folder
    (layout where this repo is nested inside `zsdx_find_replace`).
    """
    base = Path(__file__).resolve().parents[3]
    candidates = [base.parent / "zsdx_find_replace", base.parent]
    env_path = os.environ.get("ZSDX_FIND_REPLACE_PATH")
    if env_path:
        candidates.insert(0, Path(env_path))
    return next((c for c in candidates if (c / "core" / "scanner.py").is_file()), None)


_ZSDX_REPO = _find_zsdx_repo()
if _ZSDX_REPO is not None and str(_ZSDX_REPO) not in sys.path:
    sys.path.insert(0, str(_ZSDX_REPO))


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


# --------------------------------------------------------------------------- #
# TAZMO A3 Yellow Frame Specification (extracted 1:1 from 88183860-1.zrd)
# --------------------------------------------------------------------------- #
YELLOW_COLOR = 65535  # BGR 0x00FFFF = RGB(255, 255, 0) Yellow

# Exact 46 LineData of the TAZMO A3 Yellow Frame: (layer_no, pen_width, x1, y1, x2, y2)
TAZMO_A3_YELLOW_LINES: Tuple[Tuple[int, int, float, float, float, float], ...] = (
    # Layer 20: Outer A3 drawing border (9..403 x 9..281), PenWidth=3
    (20, 3, 9.0, 281.0, 403.0, 281.0),
    (20, 3, 9.0, 9.0, 9.0, 281.0),
    (20, 3, 403.0, 9.0, 9.0, 9.0),
    (20, 3, 403.0, 281.0, 403.0, 9.0),
    # Layer 19: Grid ticks (16 lines) + Top-left drawing number box (2 lines), PenWidth=2
    (19, 2, 75.0, 9.0, 75.0, 4.0),
    (19, 2, 141.0, 4.0, 141.0, 9.0),
    (19, 2, 207.0, 4.0, 207.0, 9.0),
    (19, 2, 273.0, 4.0, 273.0, 9.0),
    (19, 2, 339.0, 4.0, 339.0, 9.0),
    (19, 2, 4.0, 211.0, 9.0, 211.0),
    (19, 2, 4.0, 143.0, 9.0, 143.0),
    (19, 2, 4.0, 75.0, 9.0, 75.0),
    (19, 2, 75.0, 286.0, 75.0, 281.0),
    (19, 2, 141.0, 286.0, 141.0, 281.0),
    (19, 2, 207.0, 286.0, 207.0, 281.0),
    (19, 2, 273.0, 286.0, 273.0, 281.0),
    (19, 2, 339.0, 286.0, 339.0, 281.0),
    (19, 2, 408.0, 211.0, 403.0, 211.0),
    (19, 2, 408.0, 143.0, 403.0, 143.0),
    (19, 2, 408.0, 75.0, 403.0, 75.0),
    (19, 2, 9.0, 275.0, 59.0, 275.0),
    (19, 2, 59.0, 275.0, 59.0, 281.0),
    # Layer 18: Bottom-right Title Block grid (24 lines), PenWidth=1
    (18, 1, 403.0, 21.0, 397.0, 21.0),
    (18, 1, 367.0, 24.0, 367.0, 30.0),
    (18, 1, 403.0, 27.0, 367.0, 27.0),
    (18, 1, 379.0, 24.0, 379.0, 30.0),
    (18, 1, 391.0, 24.0, 391.0, 30.0),
    (18, 1, 365.0, 24.5, 347.0, 24.5),
    (18, 1, 219.0, 12.0, 299.0, 12.0),
    (18, 1, 403.0, 15.0, 219.0, 15.0),
    (18, 1, 402.0, 14.0, 398.0, 10.0),
    (18, 1, 347.0, 18.0, 219.0, 18.0),
    (18, 1, 299.0, 21.0, 219.0, 21.0),
    (18, 1, 219.0, 24.0, 403.0, 24.0),
    (18, 1, 347.0, 9.0, 347.0, 24.0),
    (18, 1, 219.0, 30.0, 403.0, 30.0),
    (18, 1, 299.0, 27.0, 219.0, 27.0),
    (18, 1, 224.0, 9.0, 224.0, 30.0),
    (18, 1, 275.0, 9.0, 275.0, 30.0),
    (18, 1, 287.0, 9.0, 287.0, 30.0),
    (18, 1, 397.0, 9.0, 397.0, 24.0),
    (18, 1, 219.0, 9.0, 219.0, 30.0),
    (18, 1, 323.0, 9.0, 323.0, 24.0),
    (18, 1, 299.0, 9.0, 299.0, 30.0),
    (18, 1, 311.0, 9.0, 311.0, 24.0),
    (18, 1, 335.0, 9.0, 335.0, 24.0),
)

# Exact 43 static TextData of the TAZMO A3 Yellow Frame: (layer_no, pen_width, text, x_left, y_top, height, width, font_name)
TAZMO_A3_YELLOW_TEXTS: Tuple[Tuple[int, int, str, float, float, float, float, str], ...] = (
    # Layer 19: 20 Grid labels (1..6 top/bottom, A..D left/right), PenWidth=2
    (19, 2, "１", 40.5, 285.0, 3.0, 3.0, "ＭＳ ゴシック"),
    (19, 2, "２", 106.5, 285.0, 3.0, 3.0, "ＭＳ ゴシック"),
    (19, 2, "３", 172.5, 285.0, 3.0, 3.0, "ＭＳ ゴシック"),
    (19, 2, "４", 238.5, 285.0, 3.0, 3.0, "ＭＳ ゴシック"),
    (19, 2, "５", 304.5, 285.0, 3.0, 3.0, "ＭＳ ゴシック"),
    (19, 2, "６", 369.5, 285.0, 3.0, 3.0, "ＭＳ ゴシック"),
    (19, 2, "１", 40.5, 8.0, 3.0, 3.0, "ＭＳ ゴシック"),
    (19, 2, "２", 106.5, 8.0, 3.0, 3.0, "ＭＳ ゴシック"),
    (19, 2, "３", 172.5, 8.0, 3.0, 3.0, "ＭＳ ゴシック"),
    (19, 2, "４", 238.5, 8.0, 3.0, 3.0, "ＭＳ ゴシック"),
    (19, 2, "５", 304.5, 8.0, 3.0, 3.0, "ＭＳ ゴシック"),
    (19, 2, "６", 369.5, 8.0, 3.0, 3.0, "ＭＳ ゴシック"),
    (19, 2, "Ａ", 5.0, 247.5, 3.0, 3.0, "ＭＳ ゴシック"),
    (19, 2, "Ｂ", 5.0, 178.5, 3.0, 3.0, "ＭＳ ゴシック"),
    (19, 2, "Ｃ", 5.0, 110.5, 3.0, 3.0, "ＭＳ ゴシック"),
    (19, 2, "Ｄ", 5.0, 43.5, 3.0, 3.0, "ＭＳ ゴシック"),
    (19, 2, "Ａ", 404.0, 247.5, 3.0, 3.0, "ＭＳ ゴシック"),
    (19, 2, "Ｂ", 404.0, 178.5, 3.0, 3.0, "ＭＳ ゴシック"),
    (19, 2, "Ｃ", 404.0, 110.5, 3.0, 3.0, "ＭＳ ゴシック"),
    (19, 2, "Ｄ", 404.0, 43.5, 3.0, 3.0, "ＭＳ ゴシック"),
    # Layer 18: 23 static Title Block labels, PenWidth=1
    (18, 1, "Rapid", 397.5, 23.5, 2.0, 2.0, "ＭＳ ゴシック"),
    (18, 1, "UNIT", 371.0, 29.5, 2.0, 2.0, "ＭＳ ゴシック"),
    (18, 1, "ASM", 383.5, 29.5, 2.0, 2.0, "ＭＳ ゴシック"),
    (18, 1, "SERIAL NO.", 392.0, 29.5, 2.0, 2.0, "ＭＳ ゴシック"),
    (18, 1, "MODEL", 347.0, 28.0, 3.0, 3.0, "ＭＳ ゴシック"),
    (18, 1, "No.", 220.0, 11.5, 2.0, 2.0, "ＭＳ ゴシック"),
    (18, 1, "DRAWING No.", 348.0, 14.5, 2.0, 2.0, "ＭＳ ゴシック"),
    (18, 1, "図\u3000番", 348.0, 11.5, 2.0, 2.0, "ＭＳ ゴシック"),
    (18, 1, "製\u3000図", 302.0, 20.5, 2.0, 2.0, "ＭＳ ゴシック"),
    (18, 1, "DRAW", 303.0, 23.5, 2.0, 2.0, "ＭＳ ゴシック"),
    (18, 1, "DESIGN", 314.0, 23.5, 2.0, 2.0, "ＭＳ ゴシック"),
    (18, 1, "設\u3000計", 314.0, 20.5, 2.0, 2.0, "ＭＳ ゴシック"),
    (18, 1, "検\u3000図", 326.0, 20.5, 2.0, 2.0, "ＭＳ ゴシック"),
    (18, 1, "CHECK", 326.5, 23.5, 2.0, 2.0, "ＭＳ ゴシック"),
    (18, 1, "APPROVE", 337.5, 23.5, 2.0, 2.0, "ＭＳ ゴシック"),
    (18, 1, "承\u3000認", 338.0, 20.5, 2.0, 2.0, "ＭＳ ゴシック"),
    (18, 1, "図\u3000名", 348.0, 20.0, 2.0, 2.0, "ＭＳ ゴシック"),
    (18, 1, "TITLE", 348.0, 23.5, 2.0, 2.0, "ＭＳ ゴシック"),
    (18, 1, "DATE", 279.0, 11.5, 2.0, 2.0, "ＭＳ ゴシック"),
    (18, 1, "DRAW", 291.0, 11.5, 2.0, 2.0, "ＭＳ ゴシック"),
    (18, 1, "REVISION", 245.5, 11.5, 2.0, 2.0, "ＭＳ ゴシック"),
    (18, 1, "Ａ３", 398.0, 19.0, 2.0, 2.0, "ＭＳ ゴシック"),
    (18, 1, "ＴＡＺＭＯ", 299.0, 29.5, 5.0, 7.0, "ＭＳ 明朝"),
)


def _draw_tazmo_yellow_frame(drv: ZunoCadDriver) -> Tuple[int, int]:
    """Draw the exact 46 lines and 43 texts of the TAZMO A3 Yellow Frame onto Layers 18, 19, 20."""
    for lno in (18, 19, 20):
        try:
            drv.create_layer(f"Layer_{lno}", layer_no=lno, color=YELLOW_COLOR, visible=True)
        except Exception:
            pass

    doc = None
    cur_draw = None
    try:
        doc = drv.get_active_document()
        cur_draw = getattr(doc, "CurrentDraw", None)
    except Exception:
        doc = None

    yellow_lines_drawn = 0
    for lno, pw, x1, y1, x2, y2 in TAZMO_A3_YELLOW_LINES:
        if cur_draw is not None:
            try:
                cur_draw.PenWidth = int(pw)
            except Exception:
                pass
        summary = drv.draw_line(x1, y1, x2, y2, layer_no=lno, color=YELLOW_COLOR)
        if summary.entity_id in drv._entity_cache:
            try:
                drv._entity_cache[summary.entity_id].PenWidth = int(pw)
            except Exception:
                pass
        yellow_lines_drawn += 1

    yellow_texts_drawn = 0
    for lno, pw, txt, x, y, h, w, fname in TAZMO_A3_YELLOW_TEXTS:
        if cur_draw is not None:
            try:
                cur_draw.PenWidth = int(pw)
            except Exception:
                pass
        t_data = drv.add_text(
            txt,
            x,
            y,
            height=float(h),
            angle=0.0,
            font_name=fname,
            layer_no=lno,
            color=YELLOW_COLOR,
        )
        if t_data.entity_id in drv._entity_cache:
            raw_obj = drv._entity_cache[t_data.entity_id]
            try:
                raw_obj.PenWidth = int(pw)
            except Exception:
                pass
            if abs(float(w) - float(h)) > 1e-4:
                try:
                    raw_obj.Width = float(w)
                    if doc is not None and hasattr(raw_obj, "Validate"):
                        raw_obj.Validate(doc)
                except Exception:
                    pass
        yellow_texts_drawn += 1

    if cur_draw is not None:
        try:
            cur_draw.PenWidth = 1
        except Exception:
            pass

    return (yellow_lines_drawn, yellow_texts_drawn)


# --------------------------------------------------------------------------- #
# PDF Page Circuit Extraction & Clearance Deconfliction Helpers
# --------------------------------------------------------------------------- #
def _is_frame_or_titleblock_segment(x1: float, y1: float, x2: float, y2: float) -> bool:
    """Return True if a segment belongs to the A3 border, grid ticks, or title block."""
    min_x, max_x = min(x1, x2), max(x1, x2)
    min_y, max_y = min(y1, y2), max(y1, y2)
    if max_x <= 9.6 or min_x >= 402.4 or max_y <= 9.6 or min_y >= 280.4:
        return True
    if max_x <= 59.6 and min_y >= 274.4:
        return True
    if min_x >= 218.4 and max_y <= 30.6:
        return True
    return False


def _is_frame_or_titleblock_text(x_left: float, y_top: float, y_bot: float) -> bool:
    """Return True if a text span belongs to the A3 border, grid labels, or title block."""
    if x_left <= 10.0 or x_left >= 395.0 or y_bot >= 280.0 or y_top <= 9.5:
        return True
    if x_left <= 60.0 and y_bot >= 274.0:
        return True
    if x_left >= 218.0 and y_top <= 31.5:
        return True
    return False


def _is_halfwidth_char(ch: str) -> bool:
    code = ord(ch)
    return (0x20 <= code <= 0x7E) or (0xFF61 <= code <= 0xFF9F)


def _estimate_text_width(text: str, char_width: float) -> float:
    total = 0.0
    for ch in text:
        total += char_width * (0.60 if _is_halfwidth_char(ch) else 1.05)
    return max(total, char_width * 0.60)


def _compute_text_bbox(item: Dict[str, Any]) -> Tuple[float, float, float, float]:
    txt = str(item.get("text", ""))
    x = float(item.get("x", 0.0))
    y = float(item.get("y", 0.0))
    h = float(item.get("height") or 2.0)
    w = float(item.get("width") or h)
    est_w = _estimate_text_width(txt, w)
    return (x, y - h, x + est_w, y)


def _point_to_rect_dist(px: float, py: float, rx1: float, ry1: float, rx2: float, ry2: float) -> float:
    dx = max(rx1 - px, 0.0, px - rx2)
    dy = max(ry1 - py, 0.0, py - ry2)
    return math.hypot(dx, dy)


def _point_to_segment_dist(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    vx, vy = x2 - x1, y2 - y1
    seg_len_sq = vx * vx + vy * vy
    if seg_len_sq <= 1e-12:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * vx + (py - y1) * vy) / seg_len_sq))
    return math.hypot(px - (x1 + t * vx), py - (y1 + t * vy))


def _segment_intersects_rect(
    x1: float, y1: float, x2: float, y2: float, rx1: float, ry1: float, rx2: float, ry2: float
) -> bool:
    t0, t1 = 0.0, 1.0
    dx, dy = x2 - x1, y2 - y1
    for p, q in ((-dx, x1 - rx1), (dx, rx2 - x1), (-dy, y1 - ry1), (dy, ry2 - y1)):
        if abs(p) <= 1e-12:
            if q < 0.0:
                return False
        else:
            r = q / p
            if p < 0.0:
                if r > t1:
                    return False
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return False
                if r < t1:
                    t1 = r
    return t0 <= t1


def _segment_rect_distance(
    x1: float, y1: float, x2: float, y2: float, rx1: float, ry1: float, rx2: float, ry2: float
) -> float:
    if _segment_intersects_rect(x1, y1, x2, y2, rx1, ry1, rx2, ry2):
        return 0.0
    return min(
        _point_to_rect_dist(x1, y1, rx1, ry1, rx2, ry2),
        _point_to_rect_dist(x2, y2, rx1, ry1, rx2, ry2),
        *(_point_to_segment_dist(cx, cy, x1, y1, x2, y2) for cx in (rx1, rx2) for cy in (ry1, ry2)),
    )


def _rect_rect_distance(
    a: Tuple[float, float, float, float], b: Tuple[float, float, float, float]
) -> float:
    dx = max(0.0, a[0] - b[2], b[0] - a[2])
    dy = max(0.0, a[1] - b[3], b[1] - a[3])
    return math.hypot(dx, dy)


def _auto_resolve_clearances(
    texts: List[Dict[str, Any]],
    lines: Sequence[Tuple[float, float, float, float]],
    circles: Sequence[Tuple[float, float, float]],
    *,
    min_gap: float = 1.35,
) -> None:
    eps = 1e-4
    for _ in range(12):
        moved = False
        for t in texts:
            tb = _compute_text_bbox(t)
            tx1, ty1, tx2, ty2 = tb
            h = float(t["height"])
            for lx1, ly1, lx2, ly2 in lines:
                dist = _segment_rect_distance(lx1, ly1, lx2, ly2, tx1, ty1, tx2, ty2)
                if dist >= min_gap - eps:
                    continue
                is_horiz = abs(ly1 - ly2) < 0.1
                is_vert = abs(lx1 - lx2) < 0.1
                if is_horiz and (tx2 > min(lx1, lx2) and tx1 < max(lx1, lx2)):
                    ly = 0.5 * (ly1 + ly2)
                    if 0.5 * (ty1 + ty2) >= ly:
                        new_y = round(ly + h + min_gap, 2)
                        if new_y > t["y"] + eps:
                            t["y"] = new_y
                            moved = True
                            break
                    else:
                        new_y = round(ly - min_gap, 2)
                        if new_y < t["y"] - eps:
                            t["y"] = new_y
                            moved = True
                            break
                elif is_vert and (ty2 > min(ly1, ly2) and ty1 < max(ly1, ly2)):
                    lx = 0.5 * (lx1 + lx2)
                    w_est = tx2 - tx1
                    if 0.5 * (tx1 + tx2) < lx:
                        new_x = round(lx - w_est - min_gap, 2)
                        if new_x < t["x"] - eps:
                            t["x"] = new_x
                            moved = True
                            break
                    else:
                        new_x = round(lx + min_gap, 2)
                        if new_x > t["x"] + eps:
                            t["x"] = new_x
                            moved = True
                            break
            tb = _compute_text_bbox(t)
            for cx, cy, r in circles:
                dist = max(0.0, _point_to_rect_dist(cx, cy, *tb) - r)
                if dist < min_gap - eps:
                    if t["x"] >= cx:
                        t["x"] = round(cx + r + min_gap, 2)
                    else:
                        t["x"] = round(cx - r - (tb[2] - tb[0]) - min_gap, 2)
                    moved = True

        order = sorted(range(len(texts)), key=lambda i: float(texts[i]["y"]) - float(texts[i]["height"]))
        for idx_pos, i in enumerate(order):
            ta = texts[i]
            ba = _compute_text_bbox(ta)
            for j in order[idx_pos + 1 :]:
                tb_item = texts[j]
                bb = _compute_text_bbox(tb_item)
                if _rect_rect_distance(ba, bb) >= min_gap - eps:
                    continue
                if min(ba[2], bb[2]) - max(ba[0], bb[0]) > -min_gap:
                    hb = float(tb_item["height"])
                    target_y = round(ba[3] + hb + min_gap, 2)
                    if target_y > tb_item["y"] + eps:
                        tb_item["y"] = target_y
                        moved = True
        if not moved:
            break


def extract_pdf_circuit_only(
    pdf_path: str | Path,
    page_number: int = 1,
    *,
    min_gap: float = 1.35,
) -> Dict[str, Any]:
    """Extract only the inner circuit/drawing entities from a PDF page, skipping border & title block."""
    import pymupdf

    path = Path(pdf_path).resolve()
    if not path.is_file():
        raise ZunoCadValidationError(f"PDF file not found: {path}")

    doc = pymupdf.open(str(path))
    if page_number < 1 or page_number > len(doc):
        raise ZunoCadValidationError(f"page_number {page_number} out of range (1..{len(doc)}).")

    page = doc[page_number - 1]
    scale = 25.4 / 72.0
    H = float(page.rect.height)
    dx_off, dy_off = -0.10, -0.21
    for d in page.get_drawings():
        for it in d["items"]:
            if it[0] == "l":
                p1, p2 = it[1], it[2]
                x1, y1 = p1.x * scale, (H - p1.y) * scale
                x2, y2 = p2.x * scale, (H - p2.y) * scale
                if abs(y1 - y2) < 0.05 and abs(abs(x2 - x1) - 394.0) < 1.0 and y1 > 270.0:
                    dx_off = round(9.0 - min(x1, x2), 3)
                    dy_off = round(281.0 - y1, 3)
                    break

    circuit_lines: List[Tuple[float, float, float, float]] = []
    circuit_circles: List[Tuple[float, float, float]] = []
    skipped_frame_segments = 0

    for d in page.get_drawings():
        items = d["items"]
        ops = [it[0] for it in items]
        if ops == ["c", "c", "c", "c"]:
            r = d["rect"]
            cx = round(((r.x0 + r.x1) / 2.0) * scale + dx_off, 2)
            cy = round((H - (r.y0 + r.y1) / 2.0) * scale + dy_off, 2)
            rad = round(((r.width + r.height) / 4.0) * scale, 2)
            if _is_frame_or_titleblock_segment(cx - rad, cy - rad, cx + rad, cy + rad):
                skipped_frame_segments += 1
                continue
            circuit_circles.append((cx, cy, rad))
        else:
            for it in items:
                if it[0] == "l":
                    p1, p2 = it[1], it[2]
                    x1 = round(p1.x * scale + dx_off, 2)
                    y1 = round((H - p1.y) * scale + dy_off, 2)
                    x2 = round(p2.x * scale + dx_off, 2)
                    y2 = round((H - p2.y) * scale + dy_off, 2)
                    if math.hypot(x2 - x1, y2 - y1) < 1e-3:
                        continue
                    if _is_frame_or_titleblock_segment(x1, y1, x2, y2):
                        skipped_frame_segments += 1
                        continue
                    circuit_lines.append((x1, y1, x2, y2))

    circuit_texts: List[Dict[str, Any]] = []
    skipped_titleblock_texts: List[str] = []
    for b in page.get_text("dict").get("blocks", []):
        for l in b.get("lines", []):
            d = l.get("dir", (1.0, 0.0))
            is_vert = abs(d[0]) < 0.5 and abs(d[1]) > 0.5
            for s in l.get("spans", []):
                raw_txt = str(s.get("text", ""))
                if not raw_txt.strip():
                    continue
                x0, y0, x1, y1 = s["bbox"]
                x_left = round(x0 * scale + dx_off, 2)
                y_top = round((H - y0) * scale + dy_off, 2)
                y_bot = round((H - y1) * scale + dy_off, 2)
                height = max(1.0, round(float(s.get("size", 0.0)) * scale, 1))
                if _is_frame_or_titleblock_text(x_left, y_top, y_bot):
                    skipped_titleblock_texts.append(raw_txt)
                    continue
                hw_txt = convert_japanese_width(raw_txt, mode="to_halfwidth")
                if is_vert:
                    angle = 90.0 if d[1] < 0 else 270.0
                    tx = x_left
                    ty = y_bot if d[1] < 0 else y_top
                else:
                    angle = 0.0
                    tx = x_left
                    ty = y_top
                circuit_texts.append(
                    {
                        "raw_text": raw_txt,
                        "text": hw_txt,
                        "x": tx,
                        "y": ty,
                        "height": height,
                        "width": height,
                        "angle": angle,
                    }
                )

    if min_gap > 0:
        _auto_resolve_clearances(circuit_texts, circuit_lines, circuit_circles, min_gap=min_gap)
    return {
        "pdf_path": str(path),
        "page_number": page_number,
        "total_pages": len(doc),
        "frame_offset_mm": [dx_off, dy_off],
        "skipped_frame_segments": skipped_frame_segments,
        "skipped_titleblock_texts": skipped_titleblock_texts,
        "circuit_lines": circuit_lines,
        "circuit_circles": circuit_circles,
        "circuit_texts": circuit_texts,
    }


# --------------------------------------------------------------------------- #
# Group 8 MCP Tools
# --------------------------------------------------------------------------- #
def _draw_entities(
    drv: ZunoCadDriver,
    lines: Sequence[Sequence[float]],
    circles: Sequence[Sequence[float]],
    texts: Sequence[Mapping[str, Any]],
    *,
    layer_no: int,
    color: int,
    font_name: Optional[str],
) -> Tuple[int, int, int]:
    """Draw lists of entities in one STA session, using the fast bulk path when available."""
    lines = [tuple(float(v) for v in s) for s in lines]
    circles = [tuple(float(v) for v in c) for c in circles]
    if drv.supports_bulk_draw():
        return drv.draw_bulk(lines, circles, texts, layer_no=layer_no, color=color, font_name=font_name)
    with drv.suspend_redraw():
        for x1, y1, x2, y2 in lines:
            drv.draw_line(x1, y1, x2, y2, layer_no=layer_no, color=color)
        for cx, cy, r in circles:
            drv.draw_circle(cx, cy, r, layer_no=layer_no, color=color)
        for t in texts:
            added = drv.add_text(
                t["text"],
                t["x"],
                t["y"],
                height=float(t["height"]),
                angle=float(t.get("angle", 0.0)),
                font_name=font_name,
                layer_no=layer_no,
                color=color,
            )
            width = float(t.get("width") or t["height"])
            if abs(width - float(t["height"])) > 1e-4 and added.entity_id in drv._entity_cache:
                raw_obj = drv._entity_cache[added.entity_id]
                with safe_entity_edit(raw_obj, drv.get_active_document()):
                    raw_obj.Width = width
    return (len(lines), len(circles), len(texts))


def _load_batch(json_path: Optional[str], inline: Mapping[str, Any]) -> Dict[str, List[Any]]:
    """Merge a batch JSON file with inline lists and validate them; polylines become line segments."""
    import json

    data: Dict[str, Any] = {}
    if json_path:
        path = Path(json_path).resolve()
        if not path.is_file():
            raise ZunoCadValidationError(f"Batch JSON file not found: {path}")
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ZunoCadValidationError("Batch JSON must be an object with lines/polylines/circles/texts.")
    merged = {key: list(data.get(key) or []) + list(inline.get(key) or []) for key in ("lines", "polylines", "circles", "texts")}

    lines: List[Any] = []
    for n, seg in enumerate(merged["lines"]):
        if len(seg) != 4:
            raise ZunoCadValidationError(f"lines[{n}] must be [x1, y1, x2, y2].")
        lines.append(seg)
    for n, poly in enumerate(merged["polylines"]):
        pts = list(poly.get("points") or []) if isinstance(poly, Mapping) else list(poly)
        if len(pts) < 2:
            raise ZunoCadValidationError(f"polylines[{n}] needs at least 2 points.")
        if isinstance(poly, Mapping) and poly.get("closed"):
            pts.append(pts[0])
        lines.extend([a[0], a[1], b[0], b[1]] for a, b in zip(pts, pts[1:]))
    for n, circle in enumerate(merged["circles"]):
        if len(circle) != 3:
            raise ZunoCadValidationError(f"circles[{n}] must be [cx, cy, radius].")
    texts = []
    for n, t in enumerate(merged["texts"]):
        if not isinstance(t, Mapping) or not str(t.get("text", "")) or "x" not in t or "y" not in t:
            raise ZunoCadValidationError(f"texts[{n}] needs text, x, y.")
        height = float(t.get("height") or 2.5)
        texts.append(
            {
                "text": str(t["text"]),
                "x": float(t["x"]),
                "y": float(t["y"]),
                "height": height,
                "width": float(t.get("width") or height),
                "angle": float(t.get("angle") or 0.0),
            }
        )
    return {"lines": lines, "circles": merged["circles"], "texts": texts}


async def cad_draw_batch(
    json_path: Optional[str] = None,
    lines: Optional[Sequence[Sequence[float]]] = None,
    polylines: Optional[Sequence[Any]] = None,
    circles: Optional[Sequence[Sequence[float]]] = None,
    texts: Optional[Sequence[Mapping[str, Any]]] = None,
    layer_no: int = 1,
    color: int = 0,
    font_name: str = "ＭＳ ゴシック",
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Draw MANY entities in ONE call. Use this instead of calling cad_draw_line / cad_draw_circle / cad_add_text once per entity. Pass a JSON file path (preferred for large drawings) and/or inline lists: lines [[x1,y1,x2,y2]], polylines [{"points":[[x,y],...],"closed":false}] (drawn as line segments), circles [[cx,cy,r]], texts [{"text","x","y","height","width"?,"angle"?}] where (x,y) is the TOP-LEFT BasePoint. Everything goes on one layer and color with a thin solid pen; the view redraws once at the end. Expect roughly 60 ms per entity, so check that nobody else is using Zuno CAD first."""
    drv = driver or get_driver()
    inline = {"lines": lines, "polylines": polylines, "circles": circles, "texts": texts}

    def _work() -> Dict[str, Any]:
        batch = _load_batch(json_path, inline)
        if not any(batch.values()):
            raise ZunoCadValidationError("Nothing to draw: give json_path or at least one non-empty list.")
        n_lines, n_circles, n_texts = _draw_entities(
            drv,
            batch["lines"],
            batch["circles"],
            batch["texts"],
            layer_no=layer_no,
            color=color,
            font_name=font_name,
        )
        return {
            "layer_no": layer_no,
            "lines_drawn": n_lines,
            "circles_drawn": n_circles,
            "texts_drawn": n_texts,
            "total_drawn": n_lines + n_circles + n_texts,
        }

    try:
        import time

        started = time.perf_counter()
        res = await run_in_sta(_work)
        res["elapsed_seconds"] = round(time.perf_counter() - started, 1)
        return _format_success("cad_draw_batch", f"Drew {res['total_drawn']} entities in one batch.", res)
    except Exception as exc:
        return _format_error("cad_draw_batch", exc)


async def cad_draw_from_pdf_page(
    pdf_path: str,
    page_number: int = 1,
    layer_no: int = 1,
    color: int = 0,
    font_name: str = "ＭＳ ゴシック",
    min_gap: float = 1.35,
    include_yellow_frame: bool = False,
    inspect_only: bool = False,
    region: Optional[Sequence[float]] = None,
    extra_texts: Optional[Sequence[Mapping[str, Any]]] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Draw the inner circuit/drawing content of a PDF page onto the active Zuno CAD document (skipping the PDF's variable black title block, converting text to half-width Hankaku, and resolving text overlaps). Set `include_yellow_frame=True` when the user also requests drawing the company TAZMO A3 yellow frame (`Layer 18, 19, 20`, color `65535`).

    For a drawing with ANOTHER company's frame (or a rotated / stroke-text AutoCAD PDF), pass `region=[x0,y0,x1,y1]`: the area to keep, in PDF points on the page as displayed (pixels of a 72 dpi render, origin top-left), excluding that frame and title block. The content is scaled and centred into the TAZMO A3 frame. SHX annotation texts become TextData; stroke-only texts such as dimension values can be listed in `extra_texts=[{"text":..., "rect":[x0,y0,x1,y1], "vertical":false}]` (an item with the same text as an annotation overrides its rect). `min_gap` is not applied in this mode.
    """
    drv = driver or get_driver()

    def _work() -> Dict[str, Any]:
        if region is not None:
            extracted = extract_external_pdf_page(pdf_path, page_number, region, extra_texts)
            extracted["skipped_frame_segments"] = extracted["skipped_outside_region"]
            extracted["skipped_titleblock_texts"] = []
        elif extra_texts:
            raise ZunoCadValidationError("extra_texts requires region.")
        else:
            extracted = extract_pdf_circuit_only(pdf_path, page_number=page_number, min_gap=min_gap)
        if inspect_only:
            return {
                "inspect_only": True,
                "include_yellow_frame": include_yellow_frame,
                "pdf_path": extracted["pdf_path"],
                "page_number": extracted["page_number"],
                "total_pages": extracted["total_pages"],
                "yellow_frame_lines_spec_count": len(TAZMO_A3_YELLOW_LINES),
                "yellow_frame_texts_spec_count": len(TAZMO_A3_YELLOW_TEXTS),
                "circuit_lines_count": len(extracted["circuit_lines"]),
                "circuit_circles_count": len(extracted["circuit_circles"]),
                "circuit_texts_count": len(extracted["circuit_texts"]),
                "skipped_frame_segments": extracted["skipped_frame_segments"],
                "skipped_titleblock_texts": extracted["skipped_titleblock_texts"],
                "circuit_texts": extracted["circuit_texts"],
            }

        yellow_lines_drawn = yellow_texts_drawn = 0
        lines_drawn = circles_drawn = texts_drawn = 0
        with drv.suspend_redraw():
            if include_yellow_frame:
                yellow_lines_drawn, yellow_texts_drawn = _draw_tazmo_yellow_frame(drv)

            lines_drawn, circles_drawn, texts_drawn = _draw_entities(
                drv,
                extracted["circuit_lines"],
                extracted["circuit_circles"],
                extracted["circuit_texts"],
                layer_no=layer_no,
                color=color,
                font_name=font_name,
            )

        try:
            drv.zoom_view("extents")
        except Exception:
            pass

        return {
            "inspect_only": False,
            "include_yellow_frame": include_yellow_frame,
            "pdf_path": extracted["pdf_path"],
            "page_number": extracted["page_number"],
            "layer_no": layer_no,
            "yellow_lines_drawn": yellow_lines_drawn,
            "yellow_texts_drawn": yellow_texts_drawn,
            "lines_drawn": lines_drawn,
            "circles_drawn": circles_drawn,
            "texts_drawn": texts_drawn,
            "total_drawn": (
                yellow_lines_drawn + yellow_texts_drawn + lines_drawn + circles_drawn + texts_drawn
            ),
            "skipped_frame_segments": extracted["skipped_frame_segments"],
            "skipped_titleblock_texts_count": len(extracted["skipped_titleblock_texts"]),
        }

    try:
        res = await run_in_sta(_work)
        return _format_success(
            "cad_draw_from_pdf_page",
            f"Processed PDF page {page_number} from '{Path(pdf_path).name}' (inspect_only={inspect_only}, include_yellow_frame={include_yellow_frame}).",
            res,
        )
    except Exception as exc:
        return _format_error("cad_draw_from_pdf_page", exc)


async def cad_scan_and_replace_files(
    file_paths: Sequence[str],
    replacements: Mapping[str, str],
    preview_only: bool = False,
    anchor_mode: str = "left_bottom",
    canvas_only: bool = True,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Scan or batch-replace multiple text pairs across `.zsdx`/`.zrd` files using `zsdx_find_replace`'s single-pass UTF-16LE `Scanner` and `ZunoCadDriver` anchor-preserving COM engine."""
    drv = driver or get_driver()

    def _work() -> Dict[str, Any]:
        from core.scanner import Scanner

        resolved_paths = [Path(p).resolve() for p in file_paths]
        for p in resolved_paths:
            if not p.is_file():
                raise ZunoCadValidationError(f"Drawing file not found: {p}")

        valid_reps = {str(k): str(v) for k, v in replacements.items() if k and v is not None and k != v}
        search_keys = list(valid_reps.keys())

        scan_summaries: List[Dict[str, Any]] = []
        total_replaced = 0

        for path in resolved_paths:
            scan_res = Scanner.scan_file_multi(path, search_keys, canvas_only=canvas_only)
            entry: Dict[str, Any] = {
                "file_path": str(path),
                "scan_total_matches": scan_res.total_count,
                "matches_by_text": dict(scan_res.matches_by_text),
                "replaced_entities": 0,
            }
            if not preview_only and valid_reps and scan_res.total_count > 0:
                drv.open_document(path)
                try:
                    rep_res = drv.find_replace_texts(
                        valid_reps,
                        exact_match=False,
                        anchor_mode=anchor_mode,
                        auto_save=True,
                    )
                    entry["replaced_entities"] = int(rep_res.get("modified_entities", 0))
                    total_replaced += entry["replaced_entities"]
                finally:
                    try:
                        drv.close_document(save_before_close=False)
                    except Exception:
                        pass
            scan_summaries.append(entry)

        return {
            "preview_only": preview_only,
            "file_count": len(resolved_paths),
            "total_replaced_entities": total_replaced,
            "files": scan_summaries,
        }

    try:
        res = await run_in_sta(_work)
        return _format_success(
            "cad_scan_and_replace_files",
            f"Processed {len(file_paths)} file(s) (preview_only={preview_only}, total_replaced={res.get('total_replaced_entities', 0)}).",
            res,
        )
    except Exception as exc:
        return _format_error("cad_scan_and_replace_files", exc)


class _DriverTextEngineAdapter:
    """Adapter allowing `core.cross_reference.CrossReferenceService` to run inside `ZunoCadDriver`'s STA session."""

    def __init__(self, drv: ZunoCadDriver) -> None:
        self._drv = drv

    def _with_doc(self, file_path: Path, fn: Any) -> Any:
        from core.cad_engine import CadTextEntity

        active_doc = None
        try:
            active_doc = self._drv.get_active_document()
        except Exception:
            active_doc = None

        active_full = str(getattr(active_doc, "FullName", "") or "") if active_doc is not None else ""
        is_already_active = bool(active_full and Path(active_full).resolve() == file_path.resolve())

        if not is_already_active:
            self._drv.open_document(file_path)
        try:
            return fn(CadTextEntity)
        finally:
            if not is_already_active:
                try:
                    self._drv.close_document(save_before_close=False)
                except Exception:
                    pass

    def read_text_entities(self, file_path: Path) -> List[Any]:
        def _do(cad_text_cls: Any) -> List[Any]:
            return [
                cad_text_cls(text=t.text, x=float(t.x), y=float(t.y))
                for t in self._drv.list_texts(include_groups=True)
            ]

        return self._with_doc(file_path, _do)

    def read_texts(self, file_path: Path) -> List[str]:
        return [e.text for e in self.read_text_entities(file_path)]

    def read_text_at_coordinate(
        self,
        file_path: Path,
        target_x: float,
        target_y: float,
        tolerance: float = 1.0,
    ) -> Optional[str]:
        best_text: Optional[str] = None
        min_dist = float("inf")
        for ent in self.read_text_entities(file_path):
            dist = math.hypot(ent.x - target_x, ent.y - target_y)
            if dist <= tolerance and dist < min_dist:
                min_dist = dist
                best_text = ent.text
        return best_text

    def batch_read_text_entities(
        self,
        file_paths: Sequence[Path],
        progress_callback: Optional[Any] = None,
    ) -> Dict[Path, List[Any]]:
        out: Dict[Path, List[Any]] = {}
        for p in file_paths:
            out[p] = self.read_text_entities(p)
        return out

    def replace_texts(
        self,
        file_path: Path,
        replacements: Mapping[str, str],
        anchor_mode: str = "left_bottom",
    ) -> int:
        def _do(_cls: Any) -> int:
            res = self._drv.find_replace_texts(
                replacements,
                exact_match=True,
                anchor_mode=anchor_mode,
                auto_save=True,
            )
            return int(res.get("modified_entities", 0))

        return self._with_doc(file_path, _do)

    def batch_replace_texts(
        self,
        replacements_by_file: Mapping[Path, Mapping[str, str]],
        anchor_mode: str = "left_bottom",
        progress_callback: Optional[Any] = None,
    ) -> Dict[Path, int]:
        out: Dict[Path, int] = {}
        for p, reps in replacements_by_file.items():
            out[p] = self.replace_texts(p, reps, anchor_mode=anchor_mode) if reps else 0
        return out


async def cad_auto_cross_reference(
    file_paths: Sequence[str],
    action: str = "scan",
    page_mode: str = "filename",
    publish_output_dir: Optional[str] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Run `zsdx_find_replace`'s Auto Cross-Reference engine (`@O`, `ORIGIN`, `@OA/@OB` <-> `@RA/@RB`, `REF`) across drawings using A3 grid (`1..6`, `A..D`). Actions: `'scan'`, `'update'`, `'publish'`."""
    drv = driver or get_driver()

    def _work() -> Dict[str, Any]:
        from core.cross_reference import CrossReferencePublisher, CrossReferenceService

        paths = [Path(p).resolve() for p in file_paths]
        for p in paths:
            if not p.is_file():
                raise ZunoCadValidationError(f"Drawing file not found: {p}")

        norm_action = action.strip().lower()
        if norm_action not in ("scan", "update", "publish"):
            raise ZunoCadValidationError("action must be one of: 'scan', 'update', 'publish'.")

        adapter = _DriverTextEngineAdapter(drv)
        plan = CrossReferenceService.scan_files(paths, engine=adapter, page_mode=page_mode)

        applied_count = 0
        publish_summary: Optional[Dict[str, Any]] = None
        if norm_action == "update":
            apply_res = CrossReferenceService.apply_plan(plan, engine=adapter)
            applied_count = apply_res.updated_count
        elif norm_action == "publish":
            out_dir = Path(publish_output_dir).resolve() if publish_output_dir else None
            pub_plan = CrossReferencePublisher.scan_files(paths, engine=adapter)
            pub_res = CrossReferencePublisher.publish_plan(pub_plan, output_dir=out_dir, engine=adapter)
            publish_summary = {
                "success": pub_res.success,
                "output_dir": str(pub_res.output_dir),
                "copied_files": pub_res.copied_files,
                "converted_count": pub_res.converted_count,
                "message": pub_res.message,
            }

        return {
            "action": norm_action,
            "page_mode": page_mode,
            "file_count": len(paths),
            "source_count": plan.source_count,
            "update_count": len(plan.changes),
            "applied_count": applied_count,
            "issues": [str(iss) for iss in plan.issues],
            "warnings": [str(w) for w in plan.warnings],
            "publish_result": publish_summary,
            "updates": [
                {
                    "file": u.file_path.name,
                    "device_id": u.device_id,
                    "old_text": u.old_text,
                    "new_text": u.new_text,
                }
                for u in plan.changes
            ],
        }

    try:
        res = await run_in_sta(_work)
        return _format_success(
            "cad_auto_cross_reference",
            f"Completed Auto Cross-Reference ({action}): {res.get('update_count', 0)} update(s) planned.",
            res,
        )
    except Exception as exc:
        return _format_error("cad_auto_cross_reference", exc)


async def cad_split_pdf(
    pdf_path: str,
    output_dir: str,
    from_page: int = 1,
    to_page: Optional[int] = None,
    prefix: str = "Page",
    num_format: str = "2_digits",
    stt_type: str = "reset_1",
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Split a combined multi-page drawing PDF into individual 1-page PDF files using `zsdx_find_replace`'s `PdfSplitService`."""
    _ = driver

    def _work() -> Dict[str, Any]:
        from core.pdf_splitter import PdfSplitGroupTask, PdfSplitService

        src = Path(pdf_path).resolve()
        if not src.is_file():
            raise ZunoCadValidationError(f"PDF file not found: {src}")

        total_pages = PdfSplitService.get_total_pages(str(src))
        end_page = int(to_page) if to_page is not None else total_pages
        if from_page < 1 or end_page < from_page or end_page > total_pages:
            raise ZunoCadValidationError(
                f"Invalid page range {from_page}..{end_page} (total_pages={total_pages})."
            )

        out_path = Path(output_dir).resolve()
        task = PdfSplitGroupTask(
            group_idx=1,
            from_page=int(from_page),
            to_page=end_page,
            prefix=prefix,
            num_format=num_format,
            stt_type=stt_type,
        )
        generated_count = PdfSplitService.split_pdf(str(src), str(out_path), [task])
        return {
            "pdf_path": str(src),
            "output_dir": str(out_path),
            "total_pdf_pages": total_pages,
            "from_page": from_page,
            "to_page": end_page,
            "generated_files_count": generated_count,
        }

    try:
        res = await run_in_sta(_work)
        return _format_success(
            "cad_split_pdf",
            f"Split PDF '{Path(pdf_path).name}' pages {from_page}..{res.get('to_page')} into {res.get('generated_files_count')} file(s).",
            res,
        )
    except Exception as exc:
        return _format_error("cad_split_pdf", exc)


async def cad_update_texts(
    updates: Sequence[Mapping[str, Any]],
    sheet_index: Optional[int] = None,
    include_groups: bool = True,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Batch-update properties (text, x, y, height, width, angle, layer_no, font_name) of existing TextData entities."""
    if not updates:
        raise ZunoCadValidationError("updates must be a non-empty list of entity update mappings.")
    drv = driver or get_driver()

    by_id: Dict[str, Mapping[str, Any]] = {}
    for item in updates:
        eid = str(item.get("entity_id") or "").strip()
        if not eid:
            raise ZunoCadValidationError("Each update item must include a non-empty 'entity_id'.")
        by_id[eid] = item

    def _work() -> Dict[str, Any]:
        doc = drv.get_active_document()
        updated_ids: List[str] = []
        with drv.suspend_redraw(doc):
            for eid, _s_idx, text_obj, _in_grp in drv.iter_entities(
                document=doc,
                class_types=[drv.TEXT_CLASS_TYPE],
                sheet_index=sheet_index,
                include_group_children=include_groups,
            ):
                upd = by_id.get(eid)
                if upd is None:
                    continue
                with safe_entity_edit(text_obj, doc):
                    if "text" in upd and upd["text"] is not None:
                        text_obj.Text = str(upd["text"])
                    if "x" in upd or "y" in upd:
                        bp = getattr(text_obj, "BasePoint", None)
                        cur_x = float(getattr(bp, "x", 0.0)) if bp is not None else 0.0
                        cur_y = float(getattr(bp, "y", 0.0)) if bp is not None else 0.0
                        nx = float(upd["x"]) if upd.get("x") is not None else cur_x
                        ny = float(upd["y"]) if upd.get("y") is not None else cur_y
                        drv._set_dpoint_prop(text_obj, "BasePoint", nx, ny)
                    if "height" in upd and upd["height"] is not None:
                        text_obj.Height = float(upd["height"])
                    if "width" in upd and upd["width"] is not None:
                        text_obj.Width = float(upd["width"])
                    if "angle" in upd and upd["angle"] is not None:
                        text_obj.Angle = float(upd["angle"])
                    if "layer_no" in upd and upd["layer_no"] is not None:
                        text_obj.LayerNo = int(upd["layer_no"])
                    if "font_name" in upd and upd["font_name"] is not None:
                        text_obj.FaceName = str(upd["font_name"])
                updated_ids.append(eid)
        drv._redraw(doc)
        missing_ids = [eid for eid in by_id if eid not in updated_ids]
        return {
            "requested_count": len(by_id),
            "updated_count": len(updated_ids),
            "missing_ids": missing_ids,
        }

    try:
        res = await run_in_sta(_work)
        return _format_success(
            "cad_update_texts",
            f"Updated {res['updated_count']}/{res['requested_count']} TextData entity(ies).",
            res,
        )
    except Exception as exc:
        return _format_error("cad_update_texts", exc)


def register_zsdx_automation_tools(mcp: Any) -> List[str]:
    """Register Group 8 ZSDX Automation & PDF Redraw tools onto a FastMCP server instance."""
    tools = [
        cad_draw_batch,
        cad_draw_from_pdf_page,
        cad_update_texts,
        cad_scan_and_replace_files,
        cad_auto_cross_reference,
        cad_split_pdf,
    ]
    return register_tools(mcp, tools)
