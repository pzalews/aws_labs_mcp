"""End to end through FastMCP (lifespan, tool schemas, error mapping) with HTTP mocked."""

from __future__ import annotations

import json

import pytest
import respx
from fastmcp import Client

from aws_docs_mcp.client import SEARCH_API_URL
from aws_docs_mcp.server import create_server
from tests.conftest import PAGE_URL


async def test_read_documentation_tool(mock_http: respx.MockRouter, page_html: str) -> None:
    mock_http.get(url__startswith=PAGE_URL).respond(
        200, text=page_html, headers={"content-type": "text/html"}
    )
    async with Client(create_server("aws")) as c:
        result = await c.call_tool("read_documentation", {"url": PAGE_URL, "max_length": 2000})
    assert "between 3 and 63 characters" in result.content[0].text  # type: ignore[union-attr]


async def test_search_documentation_tool_structured(mock_http: respx.MockRouter) -> None:
    mock_http.post(url__startswith=SEARCH_API_URL).respond(
        200,
        json={
            "queryId": "q1",
            "suggestions": [{"textExcerptSuggestion": {"link": PAGE_URL, "title": "T"}}],
        },
    )
    async with Client(create_server("aws")) as c:
        result = await c.call_tool("search_documentation", {"search_phrase": "s3"})
    assert result.structured_content is not None
    assert result.structured_content["query_id"] == "q1"
    assert result.structured_content["search_results"][0]["url"] == PAGE_URL


async def test_search_table_tool(mock_http: respx.MockRouter, page_html: str) -> None:
    mock_http.get(url__startswith=PAGE_URL).respond(
        200, text=page_html, headers={"content-type": "text/html"}
    )
    async with Client(create_server("aws")) as c:
        result = await c.call_tool("search_table", {"url": PAGE_URL, "query": "TB"})
    assert result.structured_content is not None
    assert result.structured_content["results"][0]["rows"][0]["Default"] == "5 TB"


async def test_invalid_url_is_tool_error() -> None:
    async with Client(create_server("aws")) as c:
        result = await c.call_tool(
            "read_documentation", {"url": "https://example.com/a.html"}, raise_on_error=False
        )
    assert result.is_error
    assert "docs.aws.amazon.com" in result.content[0].text  # type: ignore[union-attr]


async def test_argument_validation() -> None:
    async with Client(create_server("aws")) as c:
        result = await c.call_tool(
            "search_documentation", {"search_phrase": "s3", "limit": 500}, raise_on_error=False
        )
    assert result.is_error


async def test_effective_config_resource(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_USER_AGENT", "Mozilla/5.0 Custom")
    async with Client(create_server("aws")) as c:
        contents = await c.read_resource("aws-docs://config/effective")
    config = json.loads(contents[0].text)  # type: ignore[union-attr]
    assert config["user_agent"] == "Mozilla/5.0 Custom"
    assert config["partition"] == "aws"


async def test_prompt_mentions_partition_tools() -> None:
    async with Client(create_server("aws-cn")) as c:
        prompt = await c.get_prompt("answer_from_aws_docs", {"question": "Is S3 available?"})
    text = prompt.messages[0].content.text  # type: ignore[union-attr]
    assert "get_available_services" in text and "Is S3 available?" in text
