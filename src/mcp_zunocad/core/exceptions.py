"""Standardized exceptions for Zuno CAD MCP Server."""

from __future__ import annotations

from typing import Any, Dict, Optional


class ZunoCadError(RuntimeError):
    """Base exception for all Zuno CAD MCP Server errors."""

    error_code: str = "ZUNOCAD_ERROR"

    def __init__(
        self,
        message: str,
        *,
        error_code: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if error_code is not None:
            self.error_code = error_code
        self.details: Dict[str, Any] = details or {}

    def to_dict(self) -> Dict[str, Any]:
        """Serialize exception into structured dictionary for AI MCP clients."""
        return {
            "error_code": self.error_code,
            "message": self.message,
            "details": self.details,
        }


class ZunoCadConnectionError(ZunoCadError):
    """Raised when connecting to zwDrawCAD.Application fails or pywin32 is unavailable."""

    error_code = "ZUNOCAD_CONNECTION_ERROR"


class ZunoCadCOMError(ZunoCadError):
    """Raised when an OLE/COM method or property access on DrawCAD fails."""

    error_code = "ZUNOCAD_COM_ERROR"


class ZunoCadSafetyError(ZunoCadError):
    """Raised when backup creation, file protection, or rollback encounters an error."""

    error_code = "ZUNOCAD_SAFETY_ERROR"


class ZunoCadValidationError(ZunoCadError):
    """Raised when entity.Validate(document) rejects a modification or input parameters are invalid."""

    error_code = "ZUNOCAD_VALIDATION_ERROR"
