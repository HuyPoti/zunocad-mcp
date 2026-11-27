"""Safety mecanismos for Zuno CAD MCP Server: non-destructive `.bak` backups and transactional Entity Edit/Validate lifecycle.

Strictly adheres to safe execution policies:
- NEVER invokes file deletion APIs (`os.remove`, `Path.unlink`, `shutil.rmtree`).
- Creates non-destructive `.bak` copies before modifying saved CAD files.
- Wraps every entity modification in `entity.Edit = True` -> modify -> `entity.Validate(document)` -> `finally: entity.Edit = False` with automatic property rollback if `Validate` fails.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import logging
from pathlib import Path
import shutil
from typing import Any, Callable, Dict, Iterator, Optional

from .exceptions import ZunoCadSafetyError, ZunoCadValidationError
from .models import BackupRecord

logger = logging.getLogger("mcp_zunocad.safety")


def create_safety_backup(
    file_path: str | Path,
    backup_dir: Optional[str | Path] = None,
) -> BackupRecord:
    """Create a non-destructive `.bak` copy of a CAD file before modification.

    Never deletes existing backup files; if `<filename>.bak` already exists,
    appends a UTC timestamp suffix `<filename>.<YYYYMMDD_HHMMSS>.bak`.
    """
    src = Path(file_path).resolve()
    if not src.is_file():
        raise ZunoCadSafetyError(
            f"Cannot create backup: source file does not exist: {src}",
            details={"source_path": str(src)},
        )

    target_dir = Path(backup_dir).resolve() if backup_dir is not None else src.parent
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        raise ZunoCadSafetyError(
            f"Failed to prepare backup directory {target_dir}: {exc}",
            details={"backup_dir": str(target_dir)},
        ) from exc

    now_utc = datetime.now(timezone.utc)
    candidate = target_dir / f"{src.name}.bak"
    if candidate.exists():
        stamp = now_utc.strftime("%Y%m%d_%H%M%S_%f")
        candidate = target_dir / f"{src.name}.{stamp}.bak"

    try:
        shutil.copy2(src, candidate)
        size_bytes = candidate.stat().st_size
    except Exception as exc:
        raise ZunoCadSafetyError(
            f"Failed to create safety backup for {src.name}: {exc}",
            details={"source_path": str(src), "backup_path": str(candidate)},
        ) from exc

    logger.info("Created safety backup: %s (%d bytes)", candidate, size_bytes)
    return BackupRecord(
        source_path=str(src),
        backup_path=str(candidate),
        created_at=now_utc.isoformat(),
        size_bytes=size_bytes,
    )


def restore_from_backup(backup_record: BackupRecord | str | Path, target_path: Optional[str | Path] = None) -> Path:
    """Restore a CAD file from a `.bak` backup copy without deleting the backup."""
    if isinstance(backup_record, BackupRecord):
        bak_path = Path(backup_record.backup_path).resolve()
        dest_path = Path(target_path or backup_record.source_path).resolve()
    else:
        bak_path = Path(backup_record).resolve()
        if target_path is None:
            raise ZunoCadSafetyError("target_path is required when restoring from a raw backup path.")
        dest_path = Path(target_path).resolve()

    if not bak_path.is_file():
        raise ZunoCadSafetyError(
            f"Backup file does not exist: {bak_path}",
            details={"backup_path": str(bak_path)},
        )

    try:
        shutil.copy2(bak_path, dest_path)
    except Exception as exc:
        raise ZunoCadSafetyError(
            f"Failed to restore {dest_path} from backup {bak_path}: {exc}",
            details={"backup_path": str(bak_path), "target_path": str(dest_path)},
        ) from exc

    logger.info("Restored %s from backup %s", dest_path, bak_path)
    return dest_path


@contextmanager
def safe_entity_edit(
    entity: Any,
    document: Any,
    *,
    snapshot_attrs: tuple[str, ...] = ("Text", "LayerNo", "Color", "LineType", "LineWidth"),
    rollback_callback: Optional[Callable[[Any], None]] = None,
) -> Iterator[Any]:
    """Context manager enforcing Zuno CAD's mandatory entity edit lifecycle:

    1. Snapshot key attributes before modification.
    2. Set `entity.Edit = True`.
    3. Yield `entity` for caller mutations.
    4. Call `entity.Validate(document)`. If `Validate` returns `False` or raises,
       attempt in-memory attribute rollback and raise `ZunoCadValidationError`.
    5. Always set `entity.Edit = False` in the `finally` block.
    """
    snapshot: Dict[str, Any] = {}
    for attr in snapshot_attrs:
        try:
            if hasattr(entity, attr):
                snapshot[attr] = getattr(entity, attr)
        except Exception:
            pass

    edit_enabled = False
    try:
        try:
            entity.Edit = True
            edit_enabled = True
        except Exception as exc:
            raise ZunoCadValidationError(
                f"Cannot enable Edit mode on CAD entity: {exc}",
                details={"entity": repr(entity)},
            ) from exc

        yield entity

        try:
            valid = entity.Validate(document)
        except Exception as exc:
            _rollback_entity_snapshot(entity, document, snapshot, rollback_callback)
            raise ZunoCadValidationError(
                f"CAD entity Validate(document) raised an exception: {exc}",
                details={"snapshot_restored": bool(snapshot)},
            ) from exc

        if not valid:
            _rollback_entity_snapshot(entity, document, snapshot, rollback_callback)
            raise ZunoCadValidationError(
                "Zuno CAD rejected entity modification (Validate returned False). Changes rolled back.",
                details={"snapshot_restored": bool(snapshot)},
            )
    except ZunoCadValidationError:
        raise
    except Exception as exc:
        if edit_enabled:
            _rollback_entity_snapshot(entity, document, snapshot, rollback_callback)
        raise ZunoCadValidationError(
            f"Error while modifying CAD entity: {exc}",
            details={"snapshot_restored": bool(snapshot)},
        ) from exc
    finally:
        if edit_enabled:
            try:
                entity.Edit = False
            except Exception as exc:
                logger.warning("Failed to reset entity.Edit = False: %s", exc)


def _rollback_entity_snapshot(
    entity: Any,
    document: Any,
    snapshot: Dict[str, Any],
    rollback_callback: Optional[Callable[[Any], None]] = None,
) -> None:
    """Restore snapshotted properties onto `entity` while still in `Edit = True` mode."""
    for attr, val in snapshot.items():
        try:
            setattr(entity, attr, val)
        except Exception:
            logger.debug("Could not restore attribute %s during entity rollback", attr, exc_info=True)
    if rollback_callback is not None:
        try:
            rollback_callback(entity)
        except Exception:
            logger.debug("Custom rollback_callback failed", exc_info=True)
    try:
        entity.Validate(document)
    except Exception:
        logger.debug("Validate after rollback ignored", exc_info=True)
