"""search_documentation (aws partition).

Tool description adapted from awslabs.aws-documentation-mcp-server (Apache-2.0).
"""

from __future__ import annotations

from typing import Annotated

from fastmcp import Context
from pydantic import Field

from aws_docs_mcp.logging_setup import log_tool_call
from aws_docs_mcp.upstream.models import SearchResponse

from ._common import docs_client


async def search_documentation(
    ctx: Context,
    search_phrase: Annotated[str, Field(description="Search phrase to use")],
    search_intent: Annotated[
        str,
        Field(
            description=(
                "For the search_phrase parameter, describe the search intent of the user. "
                "CRITICAL: Do not include any PII or customer data, describe only the "
                "AWS-related intent for search."
            )
        ),
    ] = "",
    limit: Annotated[
        int, Field(description="Maximum number of results to return", ge=1, le=50)
    ] = 10,
    product_types: Annotated[
        list[str] | None,
        Field(
            description=(
                'Filter results by AWS product/service (e.g., ["Amazon Simple Storage Service"])'
            )
        ),
    ] = None,
    guide_types: Annotated[
        list[str] | None,
        Field(
            description=(
                'Filter results by guide type (e.g., ["User Guide", "API Reference", '
                '"Developer Guide"])'
            )
        ),
    ] = None,
) -> SearchResponse:
    """Search AWS documentation using the official AWS Documentation Search API.

    ## Usage

    This tool searches across all AWS documentation for pages matching your search phrase.
    Use it to find relevant documentation when you don't have a specific URL.

    ## Search Tips

    - Use specific technical terms rather than general phrases
    - Include service names to narrow results (e.g., "S3 bucket versioning" instead of just "versioning")
    - Use quotes for exact phrase matching (e.g., "AWS Lambda function URLs")
    - Include abbreviations and alternative terms to improve results
    - Use guide_type and product_type filters found from a SearchResponse's "facets" property:
        - Filter only for broad search queries with patterns:
            - "What is [service]?" -> product_types: ["Amazon Simple Storage Service"]
            - "How to use <service 1> with <service 2>?" -> product_types: [<service 1>, <service 2>]
            - "[service] getting started" -> product_types: [<service>] + guide_types: ["User Guide", "Developer Guide"]
            - "API reference for [service]" -> product_types: [<service>] + guide_types: ["API Reference"]

    ## Result Interpretation

    Each SearchResponse includes:
    - search_results: List of documentation pages, each with:
        - rank_order: The relevance ranking (lower is more relevant)
        - url: The documentation page URL
        - title: The page title
        - context: A brief excerpt or summary (if available)
        - recommended_sections: A subset of section titles ranked as most relevant to the query, in rank order (when available) - Pass these directly to read_sections for targeted content extraction
        - sections: All available section titles for this page (when available) - individual titles can be used with the read_sections tool for targeted content extraction
        - metadata: Optional per-result context (when available). May include:
            - additional_urls: Other doc URLs related to the same result `{url, section_title, section_anchor}` - pass `section_title` to read_sections to fetch content; use `url#section_anchor` when citing
    - facets: Available filters (product_types, guide_types) for refining searches
    - query_id: Unique identifier for this search session
    - metadata: Optional response-level context (when available). May include:
        - discovered_services: AWS services inferred from the query that may be relevant beyond the top results
        - related_tasks: Related operations or workflows the user may want to follow up on, each with its own doc URLs
        - relationships: Named connections between information in the search results
    """  # noqa: E501
    async with log_tool_call("search_documentation"):
        return await docs_client(ctx).search(
            search_phrase, search_intent, limit, product_types, guide_types
        )
