from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastmcp import FastMCP

from .client import DocsClient
from .config import Settings
from .logging_setup import configure_logging, get_logger
from .prompts import register_prompts
from .resources import register_resources
from .tools import register_all_tools

log = get_logger(__name__)

AWS_INSTRUCTIONS = """
# AWS Documentation MCP Server

This server provides tools to access public AWS documentation, search for content, and get recommendations.

## Best Practices

- For long documentation pages, make multiple calls to `read_documentation` with different `start_index` values for pagination
- By default, use read_sections when the answer could be within a specific section(s), given the table of contents. Otherwise, use read_documentation to scan the entire page.
- For very long documents (>30,000 characters), stop reading if you've found the needed information
- When searching, use specific technical terms rather than general phrases
- Use `recommend` tool to discover related content that might not appear in search results
- For recent updates to a service, get an URL for any page in that service, then check the **New** section of the `recommend` tool output on that URL
- If multiple searches with similar terms yield insufficient results, pivot to using `recommend` to find related pages.
- Always cite the documentation URL when providing information to users

## Tool Selection Guide

- Use `search_documentation` when: You need to find documentation about a specific AWS service or feature
- Use `read_documentation` when: You have a specific documentation URL and need its content
- Use `read_sections` when: You have a specific documentation URL and specific section title(s) and only need content from those specific section(s)
- Use `search_table` when: You need specific rows from a large table (e.g., service quotas, pricing, supported models). If read_sections or read_documentation shows a truncated table, use this tool with a query to find the rows you need.
- Use `recommend` when: You want to find related content to a documentation page you're already viewing or need to find newly released information
- Use `recommend` as a fallback when: Multiple searches have not yielded the specific information needed
"""  # noqa: E501

AWS_CN_INSTRUCTIONS = """
# AWS China Documentation MCP Server

This server provides tools to access public AWS China documentation, and get service differences between AWS China and global regions.

## Best Practices

- Always use `get_available_services` first to checkout available services and their documentation URLs
- If a service is available, checkout the documentation URL for that service to see the feature differences and other documentation URLs
- For long documentation pages, make multiple calls to `read_documentation` with different `start_index` values for pagination
- For very long documents (>30,000 characters), stop reading if you've found the needed information
- Always cite the documentation URL when providing information to users

## Tool Selection Guide

- Use `get_available_services` when: You need to know what services are available in AWS China
- Use `read_documentation` when: You have a specific documentation URL and need its content
"""  # noqa: E501


@asynccontextmanager
async def _lifespan(server: FastMCP) -> AsyncIterator[dict[str, Any]]:
    settings = Settings()
    configure_logging(
        log_path=settings.aws_docs_log_path,
        json_logs=bool(settings.aws_docs_log_path),
        level=settings.fastmcp_log_level,
    )
    client = DocsClient(settings)
    log.info("aws_docs_mcp.startup", **settings.redacted())
    try:
        yield {"client": client, "settings": settings}
    finally:
        await client.aclose()
        log.info("aws_docs_mcp.shutdown")


def create_server(partition: str | None = None) -> FastMCP:
    """Build the server; the tool set depends on AWS_DOCUMENTATION_PARTITION (aws | aws-cn)."""
    partition = partition or Settings().aws_documentation_partition
    mcp = FastMCP(
        name="AWS Documentation MCP",
        instructions=AWS_CN_INSTRUCTIONS if partition == "aws-cn" else AWS_INSTRUCTIONS,
        lifespan=_lifespan,
    )
    register_all_tools(mcp, partition)
    register_resources(mcp)
    register_prompts(mcp, partition)
    return mcp


mcp = create_server()
