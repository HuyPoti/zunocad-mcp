"""Pydantic schemas and data models for Zuno CAD MCP Server."""

from __future__ import annotations

from enum import IntEnum
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field


class ZwClassType(IntEnum):
    """Known ZwClassType constants from Photron Zuno RAPID CAD (DrawCAD.tlb)."""

    zwUnknown = 0x00
    zwLine = 0x1
    zwCircle = 0x2
    zwArc = 0x4
    zwEllipse = 0x8
    zwEllipseArc = 0x10
    zwText = 0x20
    zwPolyline = 0x40
    zwPolyLine = 0x40
    zwDimension = 0x80
    zwBalloon = 0x100
    zwLeader = 0x100
    zwMark = 0x200
    zwSpline = 0x200
    zwGroup = 0x400
    zwPickup = 0x800
    zwPart = 0x800
    zwOleItem = 0x2000
    zwRegion = 0x8000
    zwSolid = 0x8000
    zwPoint = 0x10000
    zwBlock = 0x20000
    zwDimension2 = 0x40000
    zwHatch = 0x80000
    zwAll = 0xFFFFF


CLASS_TYPE_NAMES: Dict[int, str] = {
    int(ZwClassType.zwUnknown): "Unknown",
    int(ZwClassType.zwLine): "LineData",
    int(ZwClassType.zwCircle): "CircleData",
    int(ZwClassType.zwArc): "ArcData",
    int(ZwClassType.zwEllipse): "EllipseData",
    int(ZwClassType.zwEllipseArc): "EllipseArcData",
    int(ZwClassType.zwText): "TextData",
    int(ZwClassType.zwPolyline): "PolyLineData",
    int(ZwClassType.zwDimension): "DimensionData",
    int(ZwClassType.zwBalloon): "BalloonData",
    int(ZwClassType.zwMark): "MarkData",
    int(ZwClassType.zwGroup): "GroupData",
    int(ZwClassType.zwPickup): "PickupData",
    int(ZwClassType.zwOleItem): "OleItemData",
    int(ZwClassType.zwRegion): "RegionData",
    int(ZwClassType.zwPoint): "PointData",
    int(ZwClassType.zwBlock): "BlockData",
    int(ZwClassType.zwDimension2): "DimensionData2",
    int(ZwClassType.zwHatch): "HatchData",
}

NAME_TO_CLASS_TYPE: Dict[str, int] = {
    "point": int(ZwClassType.zwPoint),
    "pointdata": int(ZwClassType.zwPoint),
    "zwpoint": int(ZwClassType.zwPoint),
    "line": int(ZwClassType.zwLine),
    "linedata": int(ZwClassType.zwLine),
    "zwline": int(ZwClassType.zwLine),
    "circle": int(ZwClassType.zwCircle),
    "circledata": int(ZwClassType.zwCircle),
    "zwcircle": int(ZwClassType.zwCircle),
    "arc": int(ZwClassType.zwArc),
    "arcdata": int(ZwClassType.zwArc),
    "zwarc": int(ZwClassType.zwArc),
    "ellipse": int(ZwClassType.zwEllipse),
    "ellipsedata": int(ZwClassType.zwEllipse),
    "zwellipse": int(ZwClassType.zwEllipse),
    "ellipsearc": int(ZwClassType.zwEllipseArc),
    "ellipsearcdata": int(ZwClassType.zwEllipseArc),
    "zwellipsearc": int(ZwClassType.zwEllipseArc),
    "polyline": int(ZwClassType.zwPolyline),
    "polylinedata": int(ZwClassType.zwPolyline),
    "zwpolyline": int(ZwClassType.zwPolyline),
    "text": int(ZwClassType.zwText),
    "textdata": int(ZwClassType.zwText),
    "zwtext": int(ZwClassType.zwText),
    "dimension": int(ZwClassType.zwDimension),
    "dimensiondata": int(ZwClassType.zwDimension),
    "zwdimension": int(ZwClassType.zwDimension),
    "dimension2": int(ZwClassType.zwDimension2),
    "zwdimension2": int(ZwClassType.zwDimension2),
    "balloon": int(ZwClassType.zwBalloon),
    "balloondata": int(ZwClassType.zwBalloon),
    "zwballoon": int(ZwClassType.zwBalloon),
    "leader": int(ZwClassType.zwLeader),
    "leaderdata": int(ZwClassType.zwLeader),
    "zwleader": int(ZwClassType.zwLeader),
    "mark": int(ZwClassType.zwMark),
    "markdata": int(ZwClassType.zwMark),
    "zwmark": int(ZwClassType.zwMark),
    "spline": int(ZwClassType.zwSpline),
    "splinedata": int(ZwClassType.zwSpline),
    "zwspline": int(ZwClassType.zwSpline),
    "group": int(ZwClassType.zwGroup),
    "groupdata": int(ZwClassType.zwGroup),
    "zwgroup": int(ZwClassType.zwGroup),
    "pickup": int(ZwClassType.zwPickup),
    "pickupdata": int(ZwClassType.zwPickup),
    "zwpickup": int(ZwClassType.zwPickup),
    "part": int(ZwClassType.zwPart),
    "partdata": int(ZwClassType.zwPart),
    "zwpart": int(ZwClassType.zwPart),
    "oleitem": int(ZwClassType.zwOleItem),
    "oleitemdata": int(ZwClassType.zwOleItem),
    "zwoleitem": int(ZwClassType.zwOleItem),
    "region": int(ZwClassType.zwRegion),
    "regiondata": int(ZwClassType.zwRegion),
    "zwregion": int(ZwClassType.zwRegion),
    "solid": int(ZwClassType.zwSolid),
    "soliddata": int(ZwClassType.zwSolid),
    "zwsolid": int(ZwClassType.zwSolid),
    "block": int(ZwClassType.zwBlock),
    "blockdata": int(ZwClassType.zwBlock),
    "zwblock": int(ZwClassType.zwBlock),
    "hatch": int(ZwClassType.zwHatch),
    "hatchdata": int(ZwClassType.zwHatch),
    "zwhatch": int(ZwClassType.zwHatch),
    "all": int(ZwClassType.zwAll),
    "zwall": int(ZwClassType.zwAll),
}


class KnownDispid(IntEnum):
    """Verified DISPID constants from Photron Zuno RAPID CAD Document & Application."""

    DOC_CLOSE = 2049
    DOC_SAVE = 2050
    DOC_SAVE_AS = 2051
    DOC_CHANGE_DATABASE = 2066


class Point2D(BaseModel):
    """2D Cartesian coordinate in Zuno CAD space (mm)."""

    model_config = ConfigDict(extra="ignore")

    x: float = Field(default=0.0, description="X coordinate in drawing units (mm)")
    y: float = Field(default=0.0, description="Y coordinate in drawing units (mm)")

    def distance_to(self, other: "Point2D") -> float:
        """Compute Euclidean distance to another 2D point."""
        return ((self.x - other.x) ** 2 + (self.y - other.y) ** 2) ** 0.5


class BoundingBox(BaseModel):
    """Axis-aligned 2D bounding box."""

    model_config = ConfigDict(extra="ignore")

    min_x: float = Field(..., description="Minimum X coordinate")
    min_y: float = Field(..., description="Minimum Y coordinate")
    max_x: float = Field(..., description="Maximum X coordinate")
    max_y: float = Field(..., description="Maximum Y coordinate")

    @property
    def width(self) -> float:
        return max(0.0, self.max_x - self.min_x)

    @property
    def height(self) -> float:
        return max(0.0, self.max_y - self.min_y)

    @property
    def area(self) -> float:
        return self.width * self.height

    @property
    def perimeter(self) -> float:
        return 2.0 * (self.width + self.height)

    def contains(self, pt: Point2D, tolerance: float = 1e-6) -> bool:
        """Return True if point lies within or on the bounding box."""
        return (
            (self.min_x - tolerance) <= pt.x <= (self.max_x + tolerance)
            and (self.min_y - tolerance) <= pt.y <= (self.max_y + tolerance)
        )


class DocumentInfo(BaseModel):
    """Metadata of an open Zuno CAD document."""

    model_config = ConfigDict(extra="ignore")

    name: str = Field(default="", description="Document file name")
    full_path: Optional[str] = Field(default=None, description="Full path on disk if saved")
    sheet_count: int = Field(default=1, description="Number of DataBase sheets discovered")
    active_sheet_index: int = Field(default=0, description="Currently selected DataBase index")
    is_modified: bool = Field(default=False, description="Whether document has unsaved edits")


class SheetInfo(BaseModel):
    """Information about a Zuno CAD sheet (DataBase)."""

    model_config = ConfigDict(extra="ignore")

    index: int = Field(..., description="Zero-based DataBase index")
    name: str = Field(default="", description="Sheet/DataBase name")
    text_count: int = Field(default=0, description="Number of TextData entities on this sheet")
    group_count: int = Field(default=0, description="Number of Group entities on this sheet")
    entity_count: int = Field(default=0, description="Total number of inspected entities on this sheet")


class LayerInfo(BaseModel):
    """Information about a Zuno CAD drawing layer."""

    model_config = ConfigDict(extra="ignore")

    layer_no: int = Field(..., description="Layer index/number")
    name: str = Field(default="", description="Layer display name")
    visible: bool = Field(default=True, description="Whether the layer is visible")
    locked: bool = Field(default=False, description="Whether the layer is locked against editing")
    printable: bool = Field(default=True, description="Whether the layer is enabled for printing")
    color: Optional[int] = Field(default=None, description="Layer default color code")


class EntitySummary(BaseModel):
    """Generic summary of any CAD entity in Zuno CAD DataBase."""

    model_config = ConfigDict(extra="ignore")

    entity_id: str = Field(..., description="Unique handle/identifier within current traversal")
    class_type: int = Field(..., description="Numeric ZwClassType bitmask value")
    class_name: str = Field(..., description="Human-readable class type name (e.g. TextData, LineData)")
    sheet_index: int = Field(default=0, description="Zero-based DataBase sheet index")
    layer_no: Optional[int] = Field(default=None, description="Layer number of entity")
    color: Optional[int] = Field(default=None, description="Color code of entity")
    line_type: Optional[int] = Field(default=None, description="Line style/type code")
    line_width: Optional[float] = Field(default=None, description="Line width")
    base_point: Optional[Point2D] = Field(default=None, description="Primary reference/anchor point")
    bounding_box: Optional[BoundingBox] = Field(default=None, description="Approximate bounding box")
    properties: Dict[str, Any] = Field(default_factory=dict, description="Type-specific geometry/annotation attributes")


class TextEntityData(BaseModel):
    """Detailed representation of a TextData entity (`ZwClassType.zwText = 0x20`)."""

    model_config = ConfigDict(extra="ignore")

    entity_id: str = Field(..., description="Entity handle/identifier")
    text: str = Field(..., description="Text string content")
    x: float = Field(default=0.0, description="BasePoint X coordinate")
    y: float = Field(default=0.0, description="BasePoint Y coordinate")
    anchor_x: Optional[float] = Field(default=None, description="Left-bottom BasePoints(0) X coordinate")
    anchor_y: Optional[float] = Field(default=None, description="Left-bottom BasePoints(0) Y coordinate")
    height: Optional[float] = Field(default=None, description="Character height (mm)")
    width: Optional[float] = Field(default=None, description="Character width (mm)")
    angle: Optional[float] = Field(default=None, description="Rotation angle in degrees/radians")
    font_name: Optional[str] = Field(default=None, description="Font family name")
    layer_no: Optional[int] = Field(default=None, description="Layer number")
    sheet_index: int = Field(default=0, description="Sheet/DataBase index")
    in_group: bool = Field(default=False, description="True if nested inside a Group (zwGroup = 0x400)")


class GroupEntityData(BaseModel):
    """Detailed representation of a Group entity (`ZwClassType.zwGroup = 0x400`)."""

    model_config = ConfigDict(extra="ignore")

    entity_id: str = Field(..., description="Group entity handle/identifier")
    name: str = Field(default="", description="Group/Block name if available")
    sheet_index: int = Field(default=0, description="Sheet/DataBase index")
    child_count: int = Field(default=0, description="Number of direct child entities")
    nested_texts: List[TextEntityData] = Field(default_factory=list, description="Extracted TextData children")
    child_class_counts: Dict[str, int] = Field(default_factory=dict, description="Breakdown of child entity types")


class BackupRecord(BaseModel):
    """Metadata of a non-destructive `.bak` safety backup file."""

    model_config = ConfigDict(extra="ignore")

    source_path: str = Field(..., description="Original CAD drawing path")
    backup_path: str = Field(..., description="Path to the generated .bak file")
    created_at: str = Field(..., description="ISO-8601 timestamp when backup was created")
    size_bytes: int = Field(..., description="File size in bytes")


class ToolResponse(BaseModel):
    """Standardized response envelope returned by all MCP tools."""

    model_config = ConfigDict(extra="ignore")

    status: Literal["success", "error"] = Field(default="success", description="Execution outcome")
    tool: str = Field(default="", description="Name of the executed MCP tool")
    message: str = Field(default="", description="Human/AI readable summary message")
    data: Dict[str, Any] = Field(default_factory=dict, description="Structured payload")
    error_code: Optional[str] = Field(default=None, description="Error code if status == 'error'")
    backup_path: Optional[str] = Field(default=None, description="Path to safety backup file if created")
