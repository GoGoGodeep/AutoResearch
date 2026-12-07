"""stdio MCP server for desktop research workers.

Configure in a desktop agent's MCP settings (example):
  command: D:\\Auto Research\\auto-research\\.venv\\Scripts\\python.exe
  args: ["-m", "auto_research.bridge.mcp_stdio"]
  env: AR_WORKER_TOKEN=<worker token>, AR_WORKER_PROVIDER=<provider>
"""
from __future__ import annotations

import asyncio
import json
import sys

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from .mcp_tools import TOOLS, call_tool, _worker_identity

server = Server("auto-research-bridge")


@server.list_tools()
async def list_tools() -> list[types.Tool]:
    return [types.Tool(name=t["name"], description=t["description"], inputSchema=t["inputSchema"]) for t in TOOLS]


@server.call_tool()
async def call_tool_handler(name: str, arguments: dict | None) -> list[types.TextContent]:
    ident = _worker_identity()
    try:
        result = call_tool(name, arguments or {}, ident)
        text = json.dumps(result, ensure_ascii=False)
        return [types.TextContent(type="text", text=text)]
    except Exception as exc:
        print(f"[auto-research-mcp] {type(exc).__name__}: {exc}", file=sys.stderr)
        return [types.TextContent(type="text", text=json.dumps({"error": str(exc)}, ensure_ascii=False))]


async def _main() -> None:
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main() -> None:
    asyncio.run(_main())


if __name__ == "__main__":
    main()
