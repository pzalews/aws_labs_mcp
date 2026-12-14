"""Shared helpers for tools."""

from __future__ import annotations

from fastmcp import Context

from aws_docs_mcp.client import DocsClient


def docs_client(ctx: Context) -> DocsClient:
    client: DocsClient = ctx.lifespan_context["client"]
    return client
