"""recommend (aws partition).

Tool description adapted from awslabs.aws-documentation-mcp-server (Apache-2.0).
"""

from __future__ import annotations

from typing import Annotated

from fastmcp import Context
from pydantic import Field

from aws_docs_mcp.logging_setup import log_tool_call
from aws_docs_mcp.upstream.models import RecommendationResult

from ._common import docs_client


async def recommend(
    ctx: Context,
    url: Annotated[
        str, Field(description="URL of the AWS documentation page to get recommendations for")
    ],
) -> list[RecommendationResult]:
    """Get content recommendations for an AWS documentation page.

    ## Usage

    This tool provides recommendations for related AWS documentation pages based on a given URL.
    Use it to discover additional relevant content that might not appear in search results.

    ## Recommendation Types

    The recommendations include three categories:

    1. **New**: Recently added pages within the same AWS service - useful for finding newly released features
    2. **Similar**: Pages covering similar topics to the current page
    3. **Journey**: Pages commonly viewed next by other users

    ## When to Use

    - After reading a documentation page to find related content
    - When exploring a new AWS service to discover important pages
    - To find alternative explanations of complex concepts
    - To find newly released information by using a service's welcome page URL and checking the **New** recommendations

    ## Finding New Features

    To find newly released information about a service:
    1. Find any page belong to that service, typically you can try the welcome page
    2. Call this tool with that URL
    3. Look specifically at the **New** recommendation type in the results

    ## URL Requirements

    - Must be from the docs.aws.amazon.com domain
    - A .md page URL, such as a link followed from read_documentation output, is looked up as its .html page

    ## Result Interpretation

    Each recommendation includes:
    - url: The documentation page URL
    - title: The page title
    - context: A brief description (if available)
    """  # noqa: E501
    async with log_tool_call("recommend", url):
        return await docs_client(ctx).recommend(url)
