"""Group 7: Universal Dynamic Scripting & COM Introspection MCP Tools (`scripting_tools.py`).

Enables AI Agents to introspect `DrawCAD.tlb` / live COM objects, invoke any raw `DISPID`
or method name, and run sandboxed Python COM automation snippets inside the dedicated STA thread.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Sequence, Union

from mcp_zunocad.tools._mcp_adapter import register_tools
from mcp_zunocad.core import (
    ToolResponse,
    ZunoCadDriver,
    ZunoCadError,
    ZunoCadSafetyError,
    get_driver,
    run_in_sta,
)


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


async def cad_introspect_com_object(
    target: str = "tlb_catalog",
    entity_id: Optional[str] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Introspect `tlb_catalog`, `application`, `document`, `database`, or a specific `entity_id`."""
    drv = driver or get_driver()
    try:
        res = await run_in_sta(
            drv.introspect_target,
            target,
            entity_id=entity_id,
        )
        return _format_success(
            "cad_introspect_com_object",
            f"Completed COM introspection for target '{target}'.",
            res,
        )
    except Exception as exc:
        return _format_error("cad_introspect_com_object", exc)


async def cad_invoke_dispid(
    target: str,
    dispid_or_name: Union[int, str],
    args: Optional[Sequence[Any]] = None,
    entity_id: Optional[str] = None,
    invoke_kind: Optional[int] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Invoke any raw `DISPID` (e.g. `2049`, `2050`, `2051`, `2066`) or method name on `application`, `document`, `database`, or `entity`."""
    drv = driver or get_driver()
    call_args = tuple(args) if args else ()

    def _work() -> Dict[str, Any]:
        norm = target.strip().lower()
        if norm in ("app", "application"):
            obj = drv.get_application(auto_connect=True)
        elif norm in ("doc", "document"):
            obj = drv.get_active_document()
        elif norm in ("db", "database"):
            doc = drv.get_active_document()
            obj = getattr(doc, "DataBase", None)
        elif norm in ("entity", "object") or entity_id:
            if not entity_id:
                raise ValueError("entity_id is required when target='entity'.")
            obj = drv.resolve_entity(entity_id)
        else:
            raise ValueError(
                f"Unknown target '{target}'. Choose from: application, document, database, entity."
            )

        out = drv.invoke_dispid(obj, dispid_or_name, *call_args, invoke_kind=invoke_kind)
        return {
            "target": target,
            "dispid_or_name": dispid_or_name,
            "args": list(call_args),
            "return_value": out if isinstance(out, (str, int, float, bool, list, dict, type(None))) else repr(out),
        }

    try:
        res = await run_in_sta(_work)
        return _format_success(
            "cad_invoke_dispid",
            f"Invoked '{dispid_or_name}' on '{target}'.",
            res,
        )
    except Exception as exc:
        return _format_error("cad_invoke_dispid", exc)


SCRIPT_EXEC_ENV = "ZUNOCAD_ENABLE_SCRIPT_EXEC"


def script_exec_enabled() -> bool:
    """Arbitrary script execution is opt-in via `ZUNOCAD_ENABLE_SCRIPT_EXEC=true`."""
    return os.environ.get(SCRIPT_EXEC_ENV, "").strip().lower() in ("1", "true", "yes", "on")


async def cad_execute_com_script(
    script_code: str,
    extra_locals: Optional[Dict[str, Any]] = None,
    driver: Optional[ZunoCadDriver] = None,
) -> Dict[str, Any]:
    """Run a Python COM automation snippet inside the STA thread (arbitrary code execution).

    Disabled unless the server is started with `ZUNOCAD_ENABLE_SCRIPT_EXEC=true`.
    Exposes `driver`, `app`, `doc`, `db`, `ZwClassType`, `KnownDispid`, and `safe_entity_edit`.
    Assign to `result` inside `script_code` to return data; `print()` output is returned as `stdout`.
    Prefer the dedicated cad_* tools; use this only when no other tool fits.
    """
    drv = driver or get_driver()
    try:
        if not script_exec_enabled():
            raise ZunoCadSafetyError(
                f"cad_execute_com_script is disabled. Set {SCRIPT_EXEC_ENV}=true in the server "
                "environment to allow arbitrary script execution."
            )
        res = await run_in_sta(
            drv.execute_com_script,
            script_code,
            extra_locals=extra_locals,
        )
        return _format_success(
            "cad_execute_com_script",
            "Executed COM script in STA worker thread.",
            res,
        )
    except Exception as exc:
        return _format_error("cad_execute_com_script", exc)


# Compatibility alias
cad_invoke_raw_dispid = cad_invoke_dispid


def register_scripting_tools(mcp: Any) -> List[str]:
    """Register Group 7 Universal Scripting & Introspection tools onto a FastMCP server instance."""
    tools = [
        cad_introspect_com_object,
        cad_invoke_dispid,
        cad_execute_com_script,
    ]
    return register_tools(mcp, tools)
