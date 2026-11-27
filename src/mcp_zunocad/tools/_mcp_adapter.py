"""Adapter that exposes the `cad_*` coroutines as spec-compliant MCP tools.

The `cad_*` functions keep an internal `driver` parameter so unit tests can inject a mock
`ZunoCadDriver`. That parameter must never reach the MCP client, so `register_tool` wraps
each function with a public signature that:

* drops `driver` (it cannot be expressed as JSON Schema),
* attaches a JSON Schema `description` to every known parameter,
* raises `ToolError` when the tool reports `status == "error"`, so the client receives
  `isError: true` as required by the MCP specification,
* declares `ToolAnnotations` (read-only / destructive / idempotent hints).
"""

from __future__ import annotations

import functools
import inspect
import json
from typing import Annotated, Any, Callable, Dict, List, Optional

from pydantic import Field

try:  # mcp v1 SDK
    from mcp.server.fastmcp.exceptions import ToolError
    from mcp.types import ToolAnnotations
except ImportError:  # pragma: no cover - fallback server used in unit tests only
    ToolAnnotations = None  # type: ignore[assignment,misc]

    class ToolError(Exception):  # type: ignore[no-redef]
        """Stand-in when the mcp SDK is unavailable."""


# --------------------------------------------------------------------------- #
# Parameter descriptions (shared names first, per-tool overrides below)
# --------------------------------------------------------------------------- #
_COMMON_PARAM_DOCS: Dict[str, str] = {
    "layer_no": "Target layer number. Omit to use the current layer.",
    "color": "Zuno CAD color index. Omit to use the layer color.",
    "sheet_index": "Zero-based sheet (DataBase) index. Omit to use the active sheet.",
    "entity_id": "Entity ID as returned by query/list tools (e.g. 'db0:12').",
    "entity_ids": "List of entity IDs as returned by query/list tools.",
    "x": "X coordinate in drawing units (mm).",
    "y": "Y coordinate in drawing units (mm).",
    "x1": "Start point X (mm).",
    "y1": "Start point Y (mm).",
    "x2": "End point X (mm).",
    "y2": "End point Y (mm).",
    "cx": "Center X (mm).",
    "cy": "Center Y (mm).",
    "center_x": "Center X (mm).",
    "center_y": "Center Y (mm).",
    "radius": "Radius in drawing units (mm), must be > 0.",
    "width": "Width in drawing units (mm).",
    "height": "Height in drawing units (mm).",
    "dx": "Offset along X (mm).",
    "dy": "Offset along Y (mm).",
    "points": "List of 2D points, each as {\"x\": .., \"y\": ..} or [x, y].",
    "boundary_points": "Closed boundary as a list of 2D points ({\"x\": .., \"y\": ..} or [x, y]).",
    "closed": "Close the polyline back to its first vertex.",
    "start_angle": "Start angle in degrees, counter-clockwise from +X.",
    "end_angle": "End angle in degrees, counter-clockwise from +X.",
    "angle": "Rotation angle in degrees.",
    "angle_deg": "Rotation angle in degrees, counter-clockwise.",
    "scale_factor": "Uniform scale factor (> 0).",
    "file_path": "Absolute path to a .zsdx / .zsd drawing file.",
    "target_path": "Absolute destination path for the saved drawing.",
    "output_pdf_path": "Absolute path of the PDF file to create.",
    "file_paths": "Drawing files to export. Omit to export the open document(s).",
    "timeout": "Maximum seconds to wait for the operation.",
    "text": "Text content.",
    "font_name": "Font face name. Omit to use the document default.",
    "anchor_mode": "Anchor kept fixed when text length changes (e.g. 'left_bottom').",
    "min_x": "Bounding box minimum X (mm).",
    "min_y": "Bounding box minimum Y (mm).",
    "max_x": "Bounding box maximum X (mm).",
    "max_y": "Bounding box maximum Y (mm).",
    "name": "Layer name.",
    "visible": "Visibility flag.",
}

_TOOL_PARAM_DOCS: Dict[str, Dict[str, str]] = {
    "cad_get_status": {"connect_if_needed": "Try to attach to / launch Zuno CAD before reporting status."},
    "cad_new_document": {
        "name": "Optional drawing name or template name. Leave empty for default blank drawing.",
        "visible": "Show the Zuno CAD window. Omit to keep the current setting.",
    },
    "cad_open_document": {
        "read_only": "Open the drawing read-only.",
        "visible": "Show the Zuno CAD window. Omit to keep the current setting.",
    },
    "cad_save_document": {
        "file_path": "Save to this path instead of the document's own path. Omit to save in place.",
        "create_backup": "Write a .bak copy of the existing file before saving.",
    },
    "cad_save_as_document": {
        "version": "Zuno CAD file-format version code (0 = current).",
        "overwrite_backup": "Back up an existing file at target_path before overwriting it.",
    },
    "cad_close_document": {"save_before_close": "Save the document before closing it."},
    "cad_list_sheets": {"max_sheets": "Maximum number of sheets to enumerate."},
    "cad_switch_sheet": {"sheet_index": "Zero-based index of the sheet to activate."},
    "cad_set_layer_state": {
        "layer_no": "Layer number to update.",
        "locked": "Lock flag.",
        "printable": "Printable flag.",
        "name": "New layer name.",
    },
    "cad_create_layer": {"layer_no": "Layer number to initialize. Omit to pick the next free one."},
    "cad_zoom_extents": {
        "mode": "One of 'extents', 'window', 'scale', 'center'.",
        "scale": "Zoom scale (mode 'scale' / 'center').",
    },
    "cad_draw_rectangle": {"x": "Lower-left corner X (mm).", "y": "Lower-left corner Y (mm)."},
    "cad_create_hatch": {
        "pattern": "Hatch pattern name (e.g. 'ANSI31').",
        "scale": "Hatch pattern scale.",
        "angle": "Hatch pattern angle in degrees.",
    },
    "cad_list_texts": {
        "include_groups": "Also list texts nested inside zwGroup containers.",
        "pattern": "Regular expression to filter text content.",
    },
    "cad_find_text_at_point": {
        "target_x": "Search point X (mm).",
        "target_y": "Search point Y (mm).",
        "tolerance": "Maximum search distance (mm).",
    },
    "cad_add_text": {"height": "Text height (mm)."},
    "cad_find_replace_text": {
        "replacements": "Mapping of search string -> replacement string.",
        "exact_match": "Only replace texts whose whole content equals the search string.",
        "width_conversion": "Optional 'to_halfwidth' or 'to_fullwidth' applied to replaced text.",
        "auto_save": "Save the document after replacing (with .bak backup).",
    },
    "cad_convert_text_width": {
        "text": "String to convert (when apply_to_document is false).",
        "mode": "'to_halfwidth' or 'to_fullwidth'.",
        "ascii_only": "Only convert ASCII-range characters.",
        "apply_to_document": "Convert every TextData entity in the document instead of 'text'.",
    },
    "cad_add_dimension_linear": {
        "text_x": "Dimension text position X (mm).",
        "text_y": "Dimension text position Y (mm).",
    },
    "cad_add_leader": {"points": "Leader vertices from arrow head to text, as 2D points.", "text": "Callout text."},
    "cad_query_entities": {
        "class_filter": "Entity classes to include, by name ('TextData', 'LineData', ...) or ZwClassType value.",
        "layer_no": "Only entities on this layer.",
        "include_group_children": "Recurse into zwGroup containers.",
        "summary_only": "Return only counts by class/layer and the overall bounding box, no entity list.",
        "limit": "Maximum entities to list (default 200; 0 or null = all). Prefer filters over raising it.",
    },
    "cad_draw_batch": {
        "json_path": "Path to a JSON file {lines, polylines, circles, texts} (preferred for large drawings).",
        "lines": "Inline [[x1, y1, x2, y2], ...] in mm.",
        "polylines": "Inline [{\"points\": [[x, y], ...], \"closed\": false}, ...]; drawn as line segments.",
        "circles": "Inline [[cx, cy, radius], ...] in mm.",
        "texts": "Inline [{\"text\", \"x\", \"y\", \"height\", \"width\"?, \"angle\"?}, ...]; (x, y) is the top-left BasePoint.",
        "layer_no": "Target layer for every entity (default 1).",
        "color": "Pen color for every entity (default 0 black).",
        "font_name": "Font face for texts.",
    },
    "cad_update_texts": {
        "updates": "List of {\"entity_id\", \"text\"?, \"x\"?, \"y\"?, \"height\"?, \"width\"?, \"angle\"?, \"layer_no\"?, \"font_name\"?}.",
        "sheet_index": "Zero-based sheet index to search (omit for active sheet).",
        "include_groups": "Also match TextData inside zwGroup containers (default true).",
    },
    "cad_measure_distance": {"points": "Polyline/polygon vertices; use instead of x1..y2 for path length and area."},
    "cad_extract_bom_and_xref": {"xref_regex": "Regular expression that identifies cross-reference / part labels."},
    "cad_introspect_com_object": {
        "target": "One of 'tlb_catalog', 'application', 'document', 'database', 'entity'.",
        "entity_id": "Entity to introspect when target='entity'.",
    },
    "cad_invoke_dispid": {
        "target": "One of 'application', 'document', 'database', 'entity'.",
        "dispid_or_name": "Numeric DISPID (e.g. 2050) or COM member name.",
        "args": "Positional arguments for the COM call.",
        "entity_id": "Entity to call on when target='entity'.",
        "invoke_kind": "Optional pythoncom invoke kind (1=method, 2=propget, 4=propput).",
    },
    "cad_execute_com_script": {
        "script_code": "Python source run in the STA thread; assign the return value to `result`.",
        "extra_locals": "Extra JSON values exposed as local variables to the script.",
    },
    "cad_draw_from_pdf_page": {
        "pdf_path": "Absolute path to the source vector PDF file (1 page = 1 drawing).",
        "page_number": "1-based PDF page number to extract and draw onto the active Zuno CAD sheet.",
        "layer_no": "Target CAD layer number for the inner circuit drawing (default: 1).",
        "color": "Target CAD color index for circuit entities (default: 0 black).",
        "font_name": "Font face name for circuit TextData (default: 'ＭＳ ゴシック').",
        "min_gap": "Minimum clearance in mm for automatic text overlap resolution (default: 1.35).",
        "include_yellow_frame": "If true, also draw the company's standard TAZMO A3 yellow border & title block (46 lines + 43 texts on Layers 18, 19, 20, color 65535). Leave false (default) when the active drawing already has the yellow frame.",
        "inspect_only": "If true, only extract and preview circuit entities without drawing onto Zuno CAD.",
        "region": "For drawings with another company's frame: [x0, y0, x1, y1] area to keep, in PDF points on the displayed page (72 dpi pixels, origin top-left), excluding that frame and title block. Content is scaled into the TAZMO A3 frame. Omit for TAZMO-framed PDFs.",
        "extra_texts": "Used with region: stroke-only texts to turn into TextData, each {\"text\", \"rect\": [x0,y0,x1,y1] in the same units, \"vertical\": bool}. An item matching an SHX annotation text overrides its rect.",
    },
    "cad_scan_and_replace_files": {
        "file_paths": "List of absolute paths to .zsdx / .zrd drawing files.",
        "replacements": "Mapping of search string -> replacement string.",
        "preview_only": "If true, only run single-pass UTF-16LE Scanner without modifying files.",
        "anchor_mode": "Anchor kept fixed when text length changes (default: 'left_bottom').",
        "canvas_only": "Only count visible canvas text occurrences when scanning.",
    },
    "cad_auto_cross_reference": {
        "file_paths": "List of absolute paths to .zsdx / .zrd drawing files in the project.",
        "action": "One of 'scan' (preview updates), 'update' (apply in-place), or 'publish' (export standard release copies).",
        "page_mode": "How to resolve page number: 'filename' (suffix -N) or 'coordinate' (title-block coordinate).",
        "publish_output_dir": "Destination directory for 'publish' action (defaults to '<first_file_dir>/release').",
    },
    "cad_split_pdf": {
        "pdf_path": "Absolute path to the combined multi-page PDF file.",
        "output_dir": "Target directory for split 1-page PDF files.",
        "from_page": "1-based start page number (inclusive).",
        "to_page": "1-based end page number (inclusive). Omit to split until the last page.",
        "prefix": "Filename prefix for generated single-page PDFs.",
        "num_format": "Number formatting: 'natural', '2_digits', or '3_digits'.",
        "stt_type": "Sequence numbering mode: 'reset_1' or 'continuous'.",
    },
}

# --------------------------------------------------------------------------- #
# Tool behaviour hints (MCP ToolAnnotations)
# --------------------------------------------------------------------------- #
_READ_ONLY = {
    "cad_get_status",
    "cad_list_sheets",
    "cad_list_layers",
    "cad_list_texts",
    "cad_find_text_at_point",
    "cad_inspect_groups",
    "cad_query_entities",
    "cad_get_entity_detail",
    "cad_measure_distance",
    "cad_extract_bom_and_xref",
    "cad_introspect_com_object",
}
# Tools that may overwrite or remove existing data.
_DESTRUCTIVE = {
    "cad_save_document",
    "cad_save_as_document",
    "cad_close_document",
    "cad_export_pdf",
    "cad_set_layer_state",
    "cad_find_replace_text",
    "cad_convert_text_width",
    "cad_move_entities",
    "cad_rotate_entities",
    "cad_scale_entities",
    "cad_delete_entities",
    "cad_invoke_dispid",
    "cad_execute_com_script",
}
_IDEMPOTENT = {
    "cad_open_document",
    "cad_save_document",
    "cad_save_as_document",
    "cad_export_pdf",
    "cad_switch_sheet",
    "cad_set_layer_state",
    "cad_zoom_extents",
}


def _title_from_name(name: str) -> str:
    return name.removeprefix("cad_").replace("_", " ").capitalize()


def build_annotations(name: str) -> Any:
    """Return the `ToolAnnotations` for a tool name (None when the SDK is unavailable)."""
    if ToolAnnotations is None:
        return None
    read_only = name in _READ_ONLY
    return ToolAnnotations(
        title=_title_from_name(name),
        readOnlyHint=read_only,
        destructiveHint=False if read_only else name in _DESTRUCTIVE,
        idempotentHint=True if read_only else name in _IDEMPOTENT,
        openWorldHint=False,
    )


def _public_signature(fn: Callable[..., Any]) -> inspect.Signature:
    sig = inspect.signature(fn, eval_str=True)
    tool_docs = _TOOL_PARAM_DOCS.get(fn.__name__, {})
    params: List[inspect.Parameter] = []
    for p in sig.parameters.values():
        if p.name == "driver":
            continue
        desc = tool_docs.get(p.name) or _COMMON_PARAM_DOCS.get(p.name)
        if desc and p.annotation is not inspect.Parameter.empty:
            p = p.replace(annotation=Annotated[p.annotation, Field(description=desc)])
        params.append(p)
    return sig.replace(parameters=params, return_annotation=Dict[str, Any])


def make_public_tool(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Wrap a `cad_*` coroutine into the callable registered with FastMCP."""

    @functools.wraps(fn)
    async def wrapper(**kwargs: Any) -> Dict[str, Any]:
        result = await fn(**kwargs)
        if isinstance(result, dict) and result.get("status") == "error":
            # MCP spec: tool execution failures are reported with isError=true.
            raise ToolError(json.dumps(result, ensure_ascii=False, default=str))
        return result

    wrapper.__signature__ = _public_signature(fn)  # type: ignore[attr-defined]
    del wrapper.__wrapped__  # make inspect use __signature__, never the private one
    return wrapper


def register_tool(mcp: Any, fn: Callable[..., Any]) -> str:
    """Register one `cad_*` coroutine as an MCP tool and return its name."""
    name = fn.__name__
    kwargs: Dict[str, Any] = {"name": name, "description": inspect.getdoc(fn) or name}
    annotations = build_annotations(name)
    if annotations is not None:
        kwargs["annotations"] = annotations
    mcp.tool(**kwargs)(make_public_tool(fn))
    return name


def register_tools(mcp: Any, tools: List[Callable[..., Any]]) -> List[str]:
    """Register several `cad_*` coroutines; returns their tool names."""
    return [register_tool(mcp, fn) for fn in tools]


__all__ = ["ToolError", "build_annotations", "make_public_tool", "register_tool", "register_tools"]
