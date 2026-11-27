"""FastMCP Server Entrypoint (`server.py`) for Photron Zuno RAPID CAD (`zwDrawCAD.Application`).

Registers all 8 tool groups (46 MCP tools) and dispatches every COM operation through the
dedicated Single-Threaded Apartment (`STAWorker`) queue.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List

from mcp_zunocad.core import get_sta_worker
from mcp_zunocad.tools import register_all_tools

logger = logging.getLogger("mcp_zunocad.server")


class _FallbackMCPServer:
    """Lightweight fallback server wrapper if the `mcp` package is not installed in the test environment."""

    def __init__(self, name: str) -> None:
        self.name = name
        self._tools: Dict[str, Callable[..., Any]] = {}

    def tool(self, name: str | None = None, description: str | None = None, **_: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            tname = name or fn.__name__
            self._tools[tname] = fn
            return fn

        return decorator

    def list_registered_tools(self) -> List[str]:
        return list(self._tools.keys())

    def run(self, *args: Any, **kwargs: Any) -> None:
        raise RuntimeError(
            "The 'mcp' v1 SDK (mcp.server.fastmcp.FastMCP) is required to run the server. "
            "Install it with: pip install \"mcp>=1.10,<2\" (mcp 2.x renamed FastMCP and is not supported yet)."
        )


def create_mcp_server(name: str = "ZunoCAD-MCP-Server") -> Any:
    """Create the `FastMCP` server instance and register all 8 Zuno CAD tool groups."""
    try:
        from mcp.server.fastmcp import FastMCP  # type: ignore[import-untyped]

        server: Any = FastMCP(name)
    except ImportError as exc:
        logger.warning(
            "mcp.server.fastmcp unavailable (%s); using _FallbackMCPServer (unit tests only, cannot serve).",
            exc,
        )
        server = _FallbackMCPServer(name)

    grouped_tools = register_all_tools(server)
    all_tool_names: List[str] = [t for group in grouped_tools.values() for t in group]
    setattr(server, "registered_tool_groups", grouped_tools)
    setattr(server, "registered_tool_names", all_tool_names)
    return server


mcp = create_mcp_server("ZunoCAD-MCP-Server")


def get_registered_tools() -> List[str]:
    """Return the list of all registered MCP tool names."""
    return list(getattr(mcp, "registered_tool_names", []))


def main() -> None:
    """CLI entrypoint (`mcp-zunocad` or `python -m mcp_zunocad.server`)."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    worker = get_sta_worker()
    worker.start()
    try:
        mcp.run()
    finally:
        worker.stop()


if __name__ == "__main__":
    main()
