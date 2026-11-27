"""Core engine components for Zuno CAD MCP Server (`mcp_zunocad.core`)."""

from .com_driver import ZunoCadDriver, convert_japanese_width, get_driver
from .exceptions import (
    ZunoCadCOMError,
    ZunoCadConnectionError,
    ZunoCadError,
    ZunoCadSafetyError,
    ZunoCadValidationError,
)
from .models import (
    CLASS_TYPE_NAMES,
    NAME_TO_CLASS_TYPE,
    BackupRecord,
    BoundingBox,
    DocumentInfo,
    EntitySummary,
    GroupEntityData,
    KnownDispid,
    LayerInfo,
    Point2D,
    SheetInfo,
    TextEntityData,
    ToolResponse,
    ZwClassType,
)
from .safety import create_safety_backup, restore_from_backup, safe_entity_edit
from .sta_worker import STAWorker, get_sta_worker, run_in_sta, run_in_sta_sync, sta_task
from .tlb_inspector import (
    KNOWN_INTERFACES_SPEC,
    PROG_ID,
    get_known_tlb_catalog,
    introspect_com_object,
    probe_system_tlb,
)

__all__ = [
    "BackupRecord",
    "BoundingBox",
    "CLASS_TYPE_NAMES",
    "DocumentInfo",
    "EntitySummary",
    "GroupEntityData",
    "KNOWN_INTERFACES_SPEC",
    "KnownDispid",
    "LayerInfo",
    "NAME_TO_CLASS_TYPE",
    "PROG_ID",
    "Point2D",
    "STAWorker",
    "SheetInfo",
    "TextEntityData",
    "ToolResponse",
    "ZunoCadCOMError",
    "ZunoCadConnectionError",
    "ZunoCadDriver",
    "ZunoCadError",
    "ZunoCadSafetyError",
    "ZunoCadValidationError",
    "ZwClassType",
    "convert_japanese_width",
    "create_safety_backup",
    "get_driver",
    "get_known_tlb_catalog",
    "get_sta_worker",
    "introspect_com_object",
    "probe_system_tlb",
    "restore_from_backup",
    "run_in_sta",
    "run_in_sta_sync",
    "safe_entity_edit",
    "sta_task",
]
