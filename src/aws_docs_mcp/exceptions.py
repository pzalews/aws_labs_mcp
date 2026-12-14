"""Exception hierarchy for the AWS Docs MCP server.

`DocumentationToolError` (from the vendored upstream code) is a fastmcp `ToolError`, so its
message reaches the client as a tool error. Everything the tools raise on purpose derives from it.
"""

from __future__ import annotations

from aws_docs_mcp.upstream.util import DocumentationToolError, UnreadablePageError

__all__ = [
    "DocumentationToolError",
    "UnreadablePageError",
    "InvalidUrlError",
    "UpstreamError",
]


class InvalidUrlError(DocumentationToolError):
    """The URL is outside the partition's documentation domains or names no page."""


class UpstreamError(DocumentationToolError):
    """An AWS documentation endpoint failed (transport error, error status, bad JSON)."""
