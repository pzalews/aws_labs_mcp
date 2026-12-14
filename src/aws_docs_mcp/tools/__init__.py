from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastmcp import FastMCP
from mcp.types import ToolAnnotations

from .china import get_available_services, read_documentation_cn
from .read import read_documentation, read_sections, search_table
from .recommend import recommend
from .search import search_documentation

# Every tool only reads public documentation over the internet.
READ_ONLY = ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True)

AWS_TOOLS: list[tuple[str, Callable[..., Any]]] = [
    ("read_documentation", read_documentation),
    ("read_sections", read_sections),
    ("search_table", search_table),
    ("search_documentation", search_documentation),
    ("recommend", recommend),
]
AWS_CN_TOOLS: list[tuple[str, Callable[..., Any]]] = [
    ("read_documentation", read_documentation_cn),
    ("get_available_services", get_available_services),
]


def register_all_tools(mcp: FastMCP, partition: str) -> None:
    """Register the tool set of the partition (same tool names as upstream)."""
    tools = AWS_CN_TOOLS if partition == "aws-cn" else AWS_TOOLS
    for name, fn in tools:
        mcp.tool(fn, name=name, annotations=READ_ONLY)
