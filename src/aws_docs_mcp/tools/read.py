"""Reading documentation pages: read_documentation, read_sections, search_table (aws partition).

Tool descriptions adapted from awslabs.aws-documentation-mcp-server (Apache-2.0).
"""

from __future__ import annotations

from typing import Annotated

from fastmcp import Context
from pydantic import Field

from aws_docs_mcp.client import DEFAULT_MAX_LENGTH
from aws_docs_mcp.logging_setup import log_tool_call
from aws_docs_mcp.upstream.models import SearchTableResponse

from ._common import docs_client

Url = Annotated[str, Field(description="URL of the AWS documentation page to read")]
MaxLength = Annotated[
    int, Field(description="Maximum number of characters to return.", gt=0, lt=1_000_000)
]
StartIndex = Annotated[
    int,
    Field(
        description=(
            "On return output starting at this character index, useful if a previous fetch was "
            "truncated and more content is required."
        ),
        ge=0,
    ),
]


async def read_documentation(
    ctx: Context,
    url: Url,
    max_length: MaxLength = DEFAULT_MAX_LENGTH,
    start_index: StartIndex = 0,
) -> str:
    """Fetch and convert an AWS documentation page to markdown format.

    ## Usage

    This tool retrieves the content of an AWS documentation page and converts it to markdown format.
    For long documents, you can make multiple calls with different start_index values to retrieve
    the entire content in chunks.

    ## URL Requirements

    - Must be from the docs.aws.amazon.com domain
    - Must end with .html or .md

    ## Example URLs

    - https://docs.aws.amazon.com/AmazonS3/latest/userguide/bucketnamingrules.html
    - https://docs.aws.amazon.com/lambda/latest/dg/lambda-invocation.html

    ## Output Format

    The output is formatted as markdown text with:
    - Preserved headings and structure
    - Code blocks for examples
    - Lists and tables converted to markdown format
    - Links to other pages kept as published, often relative (e.g. `invocation-sync.md`);
      resolve a relative link against the page URL before reading it

    ## Large Tables

    Tables with more than 20 rows are automatically truncated to show only the header and 5 sample
    rows, along with a hint to use the `search_table` tool. Use `search_table` to filter and
    retrieve specific rows from large tables (e.g., service quotas, IAM actions).

    ## Handling Long Documents

    If the response indicates the document was truncated, you have several options:

    1. **Continue Reading**: Make another call with start_index set to the end of the previous response
    2. **Stop Early**: For very long documents (>30,000 characters), if you've already found the specific information needed, you can stop reading
    """  # noqa: E501
    async with log_tool_call("read_documentation", url):
        return await docs_client(ctx).read_documentation(url, max_length, start_index)


async def read_sections(
    ctx: Context,
    url: Url,
    section_titles: Annotated[
        list[str], Field(description="List of section titles to extract from the documentation")
    ],
) -> str:
    """Extract specific sections from AWS documentation pages by title.

    Retrieves a page, converts to markdown, and returns only matching sections.
    Section matching is case-insensitive and handles whitespace differences.

    A title can be a heading at any level. Each section runs to the next heading at the same or
    a higher level, so it includes its subsections. A title that names only the page returns
    the whole page, paginated like read_documentation; if the page title is also a section
    heading, those sections are returned instead.

    ## URL Requirements
    - Must end with .html or .md

    ## Large Tables

    Tables with more than 20 rows are automatically truncated to show only the header and 5 sample
    rows, along with a hint to use the `search_table` tool. Use `search_table` to filter and
    retrieve specific rows from large tables (e.g., service quotas, IAM actions).

    ## Read Sections Tips

    - Use exact section titles from search results 'sections' field when available
    - Section matching is case-insensitive and handles whitespace differences
    - Include multiple related sections in one call for comprehensive coverage
    - Links to other pages are kept as published, often relative (e.g. `invocation-sync.md`);
      resolve a relative link against the page URL before reading it

    ## Example Usage

    ```
    # If query is about S3 bucket naming rules:
    # Available sections: ['General purpose buckets naming rules', 'Example general purpose bucket names', 'Best practices', 'Creating a bucket that uses a GUID in the bucket name']
    # Read these specific sections:
    read_sections(
        url='https://docs.aws.amazon.com/s3/latest/userguide/bucketnamingrules.html',
        section_titles=['General purpose buckets naming rules', 'Best practices'],
    )

    # If query is about Python Lambda function examples:
    # Read these specific sections:
    read_sections(
        url='https://docs.aws.amazon.com/lambda/latest/dg/python-handler.html',
        section_titles=[
            'Example Python Lambda function code',
            'Code best practices for Python Lambda functions',
        ],
    )
    ```
    """  # noqa: E501
    async with log_tool_call("read_sections", url):
        return await docs_client(ctx).read_sections(url, section_titles)


async def search_table(
    ctx: Context,
    url: Annotated[
        str, Field(description="URL of the AWS documentation page containing the table")
    ],
    query: Annotated[
        str,
        Field(
            description=(
                "Search term to filter rows (case-insensitive, all words must match across any "
                "column)"
            )
        ),
    ],
    section_title: Annotated[
        str | None,
        Field(
            description=(
                "The section heading that contains the table. If omitted, searches all tables on "
                "the page. Use exact titles from search_documentation results or "
                "read_documentation output."
            )
        ),
    ] = None,
    max_rows: Annotated[
        int, Field(description="Maximum number of matching rows to return per table", ge=1, le=100)
    ] = 20,
) -> SearchTableResponse:
    """Search for specific rows in a large documentation table.

    Use this tool when you need specific rows from a large documentation table
    (e.g., service quotas, pricing tables, supported models lists). Returns
    matching rows as JSON instead of dumping the entire table.

    This is more efficient than read_sections for pages with hundreds of table rows.
    If read_sections or read_documentation indicates a table was truncated, use this
    tool to find the specific rows you need.

    ## Section Title

    - If you know the exact section title, provide it for precision
    - If unsure, omit section_title — the tool will search all tables on the page
    - Use section titles from search_documentation results (TOC) or read_documentation output
    - If the section title is wrong, the hint field will list available sections

    ## URL Requirements

    - Must be from the docs.aws.amazon.com domain
    - Must end with .html or .md

    ## Example Usage

    ```
    search_table(
        url='https://docs.aws.amazon.com/general/latest/gr/bedrock.html',
        section_title='Amazon Bedrock service quotas',
        query='Titan Text Embeddings V2',
    )
    ```

    ## Response Format

    - tables_searched / tables_with_matches: counts
    - hint: guidance when no matches found, section not found, or no tables on page
    - results: one entry per table with matches: table_heading, columns, (parent_columns,
      child_columns for rowspan/nested tables), total_rows, matched_rows, showing, and rows.
      Flat tables: {column → value}. Nested tables: {parent_col → value, ..., "rows": [...]}.
    """
    async with log_tool_call("search_table", url):
        return await docs_client(ctx).search_table(url, section_title, query, max_rows)
