from __future__ import annotations

import json

from fastmcp import Context, FastMCP


def register_resources(mcp: FastMCP) -> None:
    @mcp.resource("aws-docs://config/effective")
    async def get_effective_config(ctx: Context) -> str:
        """Effective server configuration (partition, user agent, timeouts, transport)."""
        settings = ctx.lifespan_context["settings"]
        return json.dumps(settings.redacted(), indent=2)
