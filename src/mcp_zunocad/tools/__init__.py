"""MCP Tools package for Zuno CAD (`mcp_zunocad.tools`).

Exports all 7 tool groups (39 tools) and `register_all_tools(mcp)`.
"""

from __future__ import annotations

from typing import Any, Dict, List

from .annotation_tools import (
    cad_add_dimension,
    cad_add_dimension_linear,
    cad_add_leader,
    cad_add_text,
    cad_convert_text_width,
    cad_find_replace_text,
    cad_find_text_at_point,
    cad_get_all_texts,
    cad_list_texts,
    cad_replace_texts,
    register_annotation_tools,
)
from .document_tools import (
    cad_close_document,
    cad_export_pdf,
    cad_get_status,
    cad_new_document,
    cad_open_document,
    cad_save_as_document,
    cad_save_document,
    register_document_tools,
)
from .geometry_tools import (
    cad_create_hatch,
    cad_draw_arc,
    cad_draw_circle,
    cad_draw_line,
    cad_draw_point,
    cad_draw_polyline,
    cad_draw_rectangle,
    register_geometry_tools,
)
from .modify_tools import (
    cad_copy_entities,
    cad_delete_entities,
    cad_inspect_groups,
    cad_move_entities,
    cad_rotate_entities,
    cad_scale_entities,
    register_modify_tools,
)
from .query_tools import (
    cad_extract_bom_and_xref,
    cad_get_entity_detail,
    cad_measure_distance,
    cad_measure_geometry,
    cad_query_entities,
    register_query_tools,
)
from .scripting_tools import (
    cad_execute_com_script,
    cad_introspect_com_object,
    cad_invoke_dispid,
    cad_invoke_raw_dispid,
    register_scripting_tools,
)
from .zsdx_automation_tools import (
    cad_auto_cross_reference,
    cad_draw_batch,
    cad_draw_from_pdf_page,
    cad_scan_and_replace_files,
    cad_split_pdf,
    cad_update_texts,
    register_zsdx_automation_tools,
)


def register_all_tools(mcp: Any) -> Dict[str, List[str]]:
    """Register all 8 tool groups onto the given FastMCP server instance."""
    return {
        "document_tools": register_document_tools(mcp),
        "structure_tools": register_structure_tools(mcp),
        "geometry_tools": register_geometry_tools(mcp),
        "annotation_tools": register_annotation_tools(mcp),
        "modify_tools": register_modify_tools(mcp),
        "query_tools": register_query_tools(mcp),
        "scripting_tools": register_scripting_tools(mcp),
        "zsdx_automation_tools": register_zsdx_automation_tools(mcp),
    }


from .structure_tools import (  # noqa: E402
    cad_create_layer,
    cad_list_layers,
    cad_list_sheets,
    cad_set_layer_state,
    cad_switch_sheet,
    cad_zoom_extents,
    cad_zoom_view,
    register_structure_tools,
)

__all__ = [
    "cad_add_dimension",
    "cad_add_dimension_linear",
    "cad_add_leader",
    "cad_add_text",
    "cad_auto_cross_reference",
    "cad_close_document",
    "cad_convert_text_width",
    "cad_copy_entities",
    "cad_create_hatch",
    "cad_create_layer",
    "cad_delete_entities",
    "cad_draw_arc",
    "cad_draw_batch",
    "cad_draw_circle",
    "cad_draw_from_pdf_page",
    "cad_draw_line",
    "cad_draw_point",
    "cad_draw_polyline",
    "cad_draw_rectangle",
    "cad_execute_com_script",
    "cad_export_pdf",
    "cad_extract_bom_and_xref",
    "cad_find_replace_text",
    "cad_find_text_at_point",
    "cad_get_all_texts",
    "cad_get_entity_detail",
    "cad_get_status",
    "cad_inspect_groups",
    "cad_introspect_com_object",
    "cad_invoke_dispid",
    "cad_invoke_raw_dispid",
    "cad_list_layers",
    "cad_list_sheets",
    "cad_list_texts",
    "cad_measure_distance",
    "cad_measure_geometry",
    "cad_move_entities",
    "cad_new_document",
    "cad_open_document",
    "cad_query_entities",
    "cad_replace_texts",
    "cad_rotate_entities",
    "cad_save_as_document",
    "cad_save_document",
    "cad_scale_entities",
    "cad_scan_and_replace_files",
    "cad_set_layer_state",
    "cad_split_pdf",
    "cad_switch_sheet",
    "cad_update_texts",
    "cad_zoom_extents",
    "cad_zoom_view",
    "register_all_tools",
    "register_annotation_tools",
    "register_document_tools",
    "register_geometry_tools",
    "register_modify_tools",
    "register_query_tools",
    "register_scripting_tools",
    "register_structure_tools",
    "register_zsdx_automation_tools",
]
