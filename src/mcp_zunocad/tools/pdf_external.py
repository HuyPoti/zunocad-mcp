"""Extract a drawing area from a vector PDF page that uses another company's frame.

The caller gives the area to keep (`region`), so the source border and title block are never
copied. Coordinates of `region` and of `extra_texts[*].rect` are PDF points on the page as
displayed (after rotation, origin top-left), i.e. pixels of a 72 dpi render.

SHX text (drawn as strokes with "AutoCAD SHX Text" annotations) is replaced by `TextData`:
the strokes inside each annotation rectangle are dropped. Stroke text without an annotation
(typically dimension values) stays as lines unless listed in `extra_texts`.
"""

from __future__ import annotations

import math
from pathlib import Path
import unicodedata
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from mcp_zunocad.core import ZunoCadValidationError, convert_japanese_width

Rect = Tuple[float, float, float, float]

# Usable area inside the TAZMO A3 yellow frame, above its title block (mm).
TARGET_BOX: Rect = (12.0, 33.0, 400.0, 274.0)
A3_WIDTH_MM = 420.0
MM_PER_PT = 25.4 / 72.0


def _inside(inner: Rect, outer: Rect, tol: float) -> bool:
    return (
        inner[0] >= outer[0] - tol
        and inner[1] >= outer[1] - tol
        and inner[2] <= outer[2] + tol
        and inner[3] <= outer[3] + tol
    )


def _width_units(text: str) -> float:
    """Text length in full-width character cells (half-width characters count 0.5)."""
    total = 0.0
    for ch in text:
        wide = unicodedata.east_asian_width(ch) in "WFA" and ch != "×"
        total += 1.0 if wide else 0.5
    return max(total, 0.5)


def _as_rect(value: Sequence[float], name: str) -> Rect:
    if len(value) != 4:
        raise ZunoCadValidationError(f"{name} must be [x0, y0, x1, y1].")
    x0, y0, x1, y1 = (float(v) for v in value)
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def extract_external_pdf_page(
    pdf_path: str | Path,
    page_number: int,
    region: Sequence[float],
    extra_texts: Optional[Sequence[Mapping[str, Any]]] = None,
) -> Dict[str, Any]:
    """Extract geometry and text inside `region`, scaled and centred into the TAZMO A3 frame.

    `extra_texts` items are `{"text": str, "rect": [x0, y0, x1, y1], "vertical": bool?}`.
    An item whose text equals an annotation's content replaces that annotation's rectangle.
    """
    import pymupdf

    path = Path(pdf_path).resolve()
    if not path.is_file():
        raise ZunoCadValidationError(f"PDF file not found: {path}")
    keep = _as_rect(region, "region")

    with pymupdf.open(str(path)) as doc:
        if page_number < 1 or page_number > len(doc):
            raise ZunoCadValidationError(f"page_number {page_number} out of range (1..{len(doc)}).")
        page = doc[page_number - 1]
        rot = page.rotation_matrix

        def point(p: Any) -> Tuple[float, float]:
            q = pymupdf.Point(p) * rot
            return (q.x, q.y)

        def shown(rect: Any) -> Rect:
            r = pymupdf.Rect(rect) * rot
            r.normalize()
            return (r.x0, r.y0, r.x1, r.y1)

        extras = [
            {
                "text": str(item["text"]),
                "rect": _as_rect(item["rect"], "extra_texts.rect"),
                "vertical": item.get("vertical"),
            }
            for item in (extra_texts or [])
        ]
        overridden = {e["text"] for e in extras}
        areas: List[Dict[str, Any]] = []
        for annot in page.annots():
            content = annot.info.get("content", "")
            if annot.info.get("title") != "AutoCAD SHX Text" or content in overridden:
                continue
            rect = shown(annot.rect)
            if content.strip() and _inside(rect, keep, 1.5):
                areas.append({"text": content, "rect": rect, "vertical": None})
        areas.extend(extras)

        lines: List[Tuple[Tuple[float, float], Tuple[float, float]]] = []
        circles: List[Tuple[float, float, float]] = []
        hits: List[List[Rect]] = [[] for _ in areas]
        skipped = 0

        for drawing in page.get_drawings():
            box = shown(drawing["rect"])
            if not _inside(box, keep, 0.0):
                skipped += 1
                continue
            owner = next((i for i, a in enumerate(areas) if _inside(box, a["rect"], 0.8)), None)
            if owner is not None:
                hits[owner].append(box)
                continue
            items = drawing["items"]
            width, height = box[2] - box[0], box[3] - box[1]
            if [i[0] for i in items] == ["c"] * 4 and abs(width - height) < 0.2:
                circles.append(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2, (width + height) / 4))
                continue
            for item in items:
                if item[0] == "l":
                    lines.append((point(item[1]), point(item[2])))
                elif item[0] == "c":
                    p0, p1, p2, p3 = item[1:5]
                    prev = point(p0)
                    for step in range(1, 7):
                        u = step / 6
                        w = 1 - u
                        cur = point(
                            (
                                w**3 * p0.x + 3 * w * w * u * p1.x + 3 * w * u * u * p2.x + u**3 * p3.x,
                                w**3 * p0.y + 3 * w * w * u * p1.y + 3 * w * u * u * p2.y + u**3 * p3.y,
                            )
                        )
                        lines.append((prev, cur))
                        prev = cur
                elif item[0] in ("qu", "re"):
                    quad = item[1] if item[0] == "qu" else item[1].quad
                    c = [point(quad.ul), point(quad.ur), point(quad.lr), point(quad.ll)]
                    lines.extend((c[i], c[(i + 1) % 4]) for i in range(4))

        # (text, rect, vertical)
        found: List[Tuple[str, Rect, bool]] = []
        for area, strokes in zip(areas, hits):
            rect = area["rect"]
            if strokes:
                rect = (
                    min(s[0] for s in strokes),
                    min(s[1] for s in strokes),
                    max(s[2] for s in strokes),
                    max(s[3] for s in strokes),
                )
            vertical = area["vertical"]
            if vertical is None:
                a = area["rect"]
                vertical = len(area["text"]) > 1 and (a[3] - a[1]) > (a[2] - a[0])
            found.append((area["text"], rect, bool(vertical)))
        for block in page.get_text("dict").get("blocks", []):
            for line in block.get("lines", []):
                # Direction of the baseline on the displayed page.
                origin = pymupdf.Point(0, 0) * rot
                direction = pymupdf.Point(line["dir"]) * rot - origin
                vertical = abs(direction.y) > abs(direction.x)
                for span in line.get("spans", []):
                    rect = shown(span["bbox"])
                    cx, cy = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
                    # A span replaced by an extra_texts item (e.g. a label that is partly strokes).
                    replaced = any(
                        e["rect"][0] <= cx <= e["rect"][2] and e["rect"][1] <= cy <= e["rect"][3] for e in extras
                    )
                    if span["text"].strip() and not replaced and _inside(rect, keep, 1.5):
                        # A span box includes ascender/descender space; trim it to glyph size.
                        x0, y0, x1, y1 = rect
                        pad = 0.11 * ((x1 - x0) if vertical else (y1 - y0))
                        rect = (x0 + pad, y0, x1 - pad, y1) if vertical else (x0, y0 + pad, x1, y1 - pad)
                        found.append((span["text"], rect, vertical))

        page_width_mm = float(page.rect.width) * MM_PER_PT
        page_total = len(doc)

    xs = [p[0] for l in lines for p in l] + [v for _, r, _ in found for v in (r[0], r[2])]
    ys = [p[1] for l in lines for p in l] + [v for _, r, _ in found for v in (r[1], r[3])]
    xs += [v for c in circles for v in (c[0] - c[2], c[0] + c[2])]
    ys += [v for c in circles for v in (c[1] - c[2], c[1] + c[2])]
    if not xs:
        raise ZunoCadValidationError("No drawing content found inside region.")

    box_w, box_h = TARGET_BOX[2] - TARGET_BOX[0], TARGET_BOX[3] - TARGET_BOX[1]
    span_w, span_h = max(xs) - min(xs), max(ys) - min(ys)
    # Enlarge by the sheet ratio (A4 -> A3 = 1.414), shrinking only if it would not fit.
    k = MM_PER_PT * A3_WIDTH_MM / page_width_mm
    k = min(k, box_w / max(span_w, 1e-6), box_h / max(span_h, 1e-6))
    left = (TARGET_BOX[0] + TARGET_BOX[2]) / 2 - span_w * k / 2
    top = (TARGET_BOX[1] + TARGET_BOX[3]) / 2 + span_h * k / 2

    def mx(x: float) -> float:
        return round(left + (x - min(xs)) * k, 3)

    def my(y: float) -> float:
        return round(top - (y - min(ys)) * k, 3)

    out_lines: List[Tuple[float, float, float, float]] = []
    seen = set()
    for a, b in lines:
        seg = (mx(a[0]), my(a[1]), mx(b[0]), my(b[1]))
        key = min(seg, seg[2:] + seg[:2])
        if math.hypot(seg[2] - seg[0], seg[3] - seg[1]) < 0.01 or key in seen:
            continue
        seen.add(key)
        out_lines.append(seg)

    texts: List[Dict[str, Any]] = []
    for raw, rect, vertical in found:
        text = convert_japanese_width(raw, mode="to_halfwidth").rstrip()
        w_mm, h_mm = (rect[2] - rect[0]) * k, (rect[3] - rect[1]) * k
        along, across = (h_mm, w_mm) if vertical else (w_mm, h_mm)
        height = round(max(across, 0.5), 2)
        texts.append(
            {
                "raw_text": raw,
                "text": text,
                "x": mx(rect[0]),
                # BasePoint: top-left for horizontal text, bottom of the run for vertical text.
                "y": my(rect[3]) if vertical else my(rect[1]),
                "height": height,
                "width": round(max(min(along / _width_units(text), height * 1.15), 0.4), 2),
                "angle": 90.0 if vertical else 0.0,
            }
        )

    return {
        "pdf_path": str(path),
        "page_number": page_number,
        "total_pages": page_total,
        "region_pt": list(keep),
        "scale_mm_per_pt": round(k, 5),
        "skipped_outside_region": skipped,
        "circuit_lines": out_lines,
        "circuit_circles": [(mx(c[0]), my(c[1]), round(c[2] * k, 3)) for c in circles],
        "circuit_texts": texts,
    }
