"""Unit tests for Pydantic data models, exception classes, non-destructive `.bak` backups, and `safe_entity_edit` rollback."""

from __future__ import annotations

from pathlib import Path
import pytest

from mcp_zunocad.core.exceptions import (
    ZunoCadCOMError,
    ZunoCadConnectionError,
    ZunoCadSafetyError,
    ZunoCadValidationError,
)
from mcp_zunocad.core.models import (
    BoundingBox,
    KnownDispid,
    Point2D,
    ToolResponse,
    ZwClassType,
)
from mcp_zunocad.core.safety import (
    create_safety_backup,
    restore_from_backup,
    safe_entity_edit,
)


class DummyEntity:
    """Mock Zuno CAD entity supporting `Edit` and `Validate(doc)`."""

    def __init__(self, text: str = "ORIG", layer_no: int = 1, validate_result: bool = True, raise_on_validate: bool = False) -> None:
        self.Text = text
        self.LayerNo = layer_no
        self.Color = 1
        self.Edit = False
        self.validate_result = validate_result
        self.raise_on_validate = raise_on_validate
        self.validate_calls = 0

    def Validate(self, doc: object) -> bool:
        self.validate_calls += 1
        if self.raise_on_validate:
            raise RuntimeError("COM Validate failed")
        return self.validate_result


def test_models_geometry_and_enums() -> None:
    """Verify Point2D distance, BoundingBox dimensions/containment, ZwClassType and KnownDispid constants."""
    p1 = Point2D(x=0.0, y=0.0)
    p2 = Point2D(x=3.0, y=4.0)
    assert p1.distance_to(p2) == pytest.approx(5.0)

    bbox = BoundingBox(min_x=10.0, min_y=20.0, max_x=30.0, max_y=50.0)
    assert bbox.width == pytest.approx(20.0)
    assert bbox.height == pytest.approx(30.0)
    assert bbox.area == pytest.approx(600.0)
    assert bbox.perimeter == pytest.approx(100.0)
    assert bbox.contains(Point2D(x=15.0, y=25.0))
    assert not bbox.contains(Point2D(x=5.0, y=25.0))

    assert int(ZwClassType.zwText) == 0x20
    assert int(ZwClassType.zwGroup) == 0x400
    assert int(KnownDispid.DOC_CLOSE) == 2049
    assert int(KnownDispid.DOC_SAVE) == 2050
    assert int(KnownDispid.DOC_SAVE_AS) == 2051
    assert int(KnownDispid.DOC_CHANGE_DATABASE) == 2066

    resp = ToolResponse(status="success", tool="cad_get_status", message="OK", data={"connected": True})
    assert resp.model_dump()["status"] == "success"


def test_exceptions_serialization() -> None:
    """Verify structured error dictionaries from custom ZunoCadError subclasses."""
    err = ZunoCadCOMError("Invoke failed", details={"dispid": 2050})
    payload = err.to_dict()
    assert payload["error_code"] == "ZUNOCAD_COM_ERROR"
    assert payload["message"] == "Invoke failed"
    assert payload["details"]["dispid"] == 2050

    conn_err = ZunoCadConnectionError("No server")
    assert conn_err.error_code == "ZUNOCAD_CONNECTION_ERROR"


def test_safety_backup_and_restore_non_destructive(tmp_path: Path) -> None:
    """Verify `create_safety_backup` creates `.bak` files without ever deleting existing files, and `restore_from_backup` restores content."""
    sample_file = tmp_path / "drawing_test.zsdx"
    sample_file.write_bytes(b"ZUNOCAD_V1_ORIGINAL_CONTENT")

    rec1 = create_safety_backup(sample_file)
    bak1 = Path(rec1.backup_path)
    assert bak1.is_file()
    assert bak1.name == "drawing_test.zsdx.bak"
    assert bak1.read_bytes() == b"ZUNOCAD_V1_ORIGINAL_CONTENT"

    # Modify the original file and create a second backup -> must NOT overwrite or delete the first .bak
    sample_file.write_bytes(b"ZUNOCAD_V2_MODIFIED_CONTENT")
    rec2 = create_safety_backup(sample_file)
    bak2 = Path(rec2.backup_path)
    assert bak2.is_file()
    assert bak2 != bak1
    assert bak1.read_bytes() == b"ZUNOCAD_V1_ORIGINAL_CONTENT"
    assert bak2.read_bytes() == b"ZUNOCAD_V2_MODIFIED_CONTENT"

    # Restore from the first backup
    restored = restore_from_backup(rec1)
    assert restored == sample_file.resolve()
    assert sample_file.read_bytes() == b"ZUNOCAD_V1_ORIGINAL_CONTENT"
    assert bak1.is_file()
    assert bak2.is_file()


def test_safety_backup_missing_source_raises(tmp_path: Path) -> None:
    """Verify `create_safety_backup` raises `ZunoCadSafetyError` when source file does not exist."""
    missing = tmp_path / "non_existent.zsdx"
    with pytest.raises(ZunoCadSafetyError):
        create_safety_backup(missing)


def test_safe_entity_edit_success_and_rollback() -> None:
    """Verify `safe_entity_edit` sets `Edit=True`, calls `Validate`, resets `Edit=False`, and rolls back on failure."""
    doc = object()
    ent = DummyEntity(text="PUMP-01", layer_no=2, validate_result=True)

    with safe_entity_edit(ent, doc):
        assert ent.Edit is True
        ent.Text = "PUMP-02"
        ent.LayerNo = 5

    assert ent.Edit is False
    assert ent.Text == "PUMP-02"
    assert ent.LayerNo == 5
    assert ent.validate_calls == 1

    # Case 2: Validate returns False -> rollback attributes and reset Edit = False
    ent_fail = DummyEntity(text="VALVE-A", layer_no=3, validate_result=False)
    with pytest.raises(ZunoCadValidationError):
        with safe_entity_edit(ent_fail, doc):
            ent_fail.Text = "BROKEN-VALVE"
            ent_fail.LayerNo = 99

    assert ent_fail.Edit is False
    assert ent_fail.Text == "VALVE-A"
    assert ent_fail.LayerNo == 3
