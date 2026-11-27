"""End-to-end MCP protocol tests against the real FastMCP server (mcp v1 SDK).

Runs a real MCP client session in memory, so it validates exactly what clients such as
Claude Desktop / Cursor receive: tool list, JSON Schemas, annotations and `isError`.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Dict

import pytest

pytest.importorskip("mcp.server.fastmcp", reason="requires the mcp v1 SDK (pip install 'mcp>=1.10,<2')")

from mcp.server.fastmcp import FastMCP  # noqa: E402
from mcp.shared.memory import create_connected_server_and_client_session  # noqa: E402

from mcp_zunocad.server import create_mcp_server  # noqa: E402

EXPECTED_TOOL_COUNT = 45


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


async def _list_tools() -> Dict[str, Any]:
    srv = create_mcp_server("Protocol-Test")
    assert isinstance(srv, FastMCP), "server fell back to _FallbackMCPServer"
    async with create_connected_server_and_client_session(srv._mcp_server) as client:
        res = await client.list_tools()
        return {t.name: t for t in res.tools}


def test_real_fastmcp_lists_all_tools_with_clean_schemas() -> None:
    tools = _run(_list_tools())
    assert len(tools) == EXPECTED_TOOL_COUNT
    for name, tool in tools.items():
        props = tool.inputSchema.get("properties", {})
        assert "driver" not in props, f"{name} leaks internal 'driver' parameter"
        assert tool.description, f"{name} has no description"
        assert tool.annotations is not None, f"{name} has no annotations"
        for pname, pschema in props.items():
            assert pschema.get("description"), f"{name}.{pname} has no description"


def test_tool_annotations_reflect_behaviour() -> None:
    tools = _run(_list_tools())
    assert tools["cad_list_texts"].annotations.readOnlyHint is True
    assert tools["cad_delete_entities"].annotations.destructiveHint is True
    assert tools["cad_execute_com_script"].annotations.destructiveHint is True
    assert tools["cad_draw_line"].annotations.readOnlyHint is False
    assert tools["cad_draw_line"].annotations.destructiveHint is False


def test_call_tool_success_and_error_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ZUNOCAD_ENABLE_SCRIPT_EXEC", raising=False)

    async def _go() -> None:
        srv = create_mcp_server("Protocol-Test")
        async with create_connected_server_and_client_session(srv._mcp_server) as client:
            ok = await client.call_tool("cad_get_status", {})
            assert ok.isError is False
            assert ok.structuredContent["result"]["status"] == "success"

            err = await client.call_tool("cad_execute_com_script", {"script_code": "result = 1"})
            assert err.isError is True
            text = err.content[0].text
            payload = json.loads(text[text.index("{"):])
            assert payload["error_code"] == "ZUNOCAD_SAFETY_ERROR"

    _run(_go())
