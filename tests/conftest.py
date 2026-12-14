from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import respx

from aws_docs_mcp.client import DocsClient
from aws_docs_mcp.config import Settings

FIXTURES = Path(__file__).parent / "fixtures"
PAGE_URL = "https://docs.aws.amazon.com/AmazonS3/latest/userguide/bucketnamingrules.html"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "AWS_DOCUMENTATION_PARTITION",
        "MCP_USER_AGENT",
        "FASTMCP_LOG_LEVEL",
        "AWS_DOCS_HTTP_TIMEOUT",
        "AWS_DOCS_CA_BUNDLE",
        "AWS_DOCS_LOG_PATH",
        "MCP_TRANSPORT",
        "MCP_HTTP_HOST",
        "MCP_HTTP_PORT",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(Path(__file__).parent)  # no stray .env


@pytest.fixture
def page_html() -> str:
    return (FIXTURES / "page.html").read_text()


@pytest.fixture
def mock_http() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as router:
        yield router


@pytest.fixture
async def client(mock_http: respx.MockRouter) -> AsyncIterator[DocsClient]:
    async with DocsClient(Settings()) as c:
        yield c


@pytest.fixture
async def cn_client(mock_http: respx.MockRouter) -> AsyncIterator[DocsClient]:
    async with DocsClient(Settings(aws_documentation_partition="aws-cn")) as c:
        yield c


@pytest.fixture
def ctx(client: DocsClient) -> Any:
    return SimpleNamespace(lifespan_context={"client": client, "settings": Settings()})
