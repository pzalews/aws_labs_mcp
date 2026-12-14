"""AWS China partition tools: read_documentation (docs.amazonaws.cn), get_available_services.

Tool descriptions adapted from awslabs.aws-documentation-mcp-server (Apache-2.0).
"""

from __future__ import annotations

from typing import Annotated

from fastmcp import Context
from pydantic import Field

from aws_docs_mcp.client import DEFAULT_MAX_LENGTH
from aws_docs_mcp.logging_setup import log_tool_call

from ._common import docs_client
from .read import MaxLength, StartIndex


async def read_documentation_cn(
    ctx: Context,
    url: Annotated[str, Field(description="URL of the AWS China documentation page to read")],
    max_length: MaxLength = DEFAULT_MAX_LENGTH,
    start_index: StartIndex = 0,
) -> str:
    """Fetch and convert an AWS China documentation page to markdown format.

    ## Usage

    This tool retrieves the content of an AWS China documentation page and converts it to markdown format.
    For long documents, you can make multiple calls with different start_index values to retrieve
    the entire content in chunks.

    ## URL Requirements

    - Must be from the docs.amazonaws.cn domain
    - Must end with .html or .md

    ## Example URLs

    - https://docs.amazonaws.cn/en_us/AmazonS3/latest/userguide/bucketnamingrules.html
    - https://docs.amazonaws.cn/en_us/lambda/latest/dg/lambda-invocation.html

    ## Output Format

    The output is formatted as markdown text with:
    - Preserved headings and structure
    - Code blocks for examples
    - Lists and tables converted to markdown format
    - Links to other pages kept as published, often relative (e.g. `invocation-sync.md`);
      resolve a relative link against the page URL before reading it

    ## Handling Long Documents

    If the response indicates the document was truncated, you have several options:

    1. **Continue Reading**: Make another call with start_index set to the end of the previous response
    2. **Stop Early**: For very long documents (>30,000 characters), if you've already found the specific information needed, you can stop reading
    """  # noqa: E501
    async with log_tool_call("read_documentation", url):
        return await docs_client(ctx).read_documentation(url, max_length, start_index)


async def get_available_services(ctx: Context) -> str:
    """Fetch available services from AWS China documentation.

    ## Usage

    Available services in AWS China are different from global AWS services.
    This tool retrieves a list of available services and their documentation URLs.

    ## Output Format

    The output is formatted as markdown text with:
    - Preserved headings and structure
    - Code blocks for examples
    - Lists and tables converted to markdown format
    """
    async with log_tool_call("get_available_services"):
        return await docs_client(ctx).get_available_services()
