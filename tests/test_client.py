from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
import respx

from aws_docs_mcp.client import (
    RECOMMENDATIONS_API_URL,
    SEARCH_API_URL,
    DocsClient,
    Page,
    tls_verify,
)
from aws_docs_mcp.config import Settings
from aws_docs_mcp.exceptions import DocumentationToolError, InvalidUrlError, UpstreamError
from tests.conftest import PAGE_URL

SEARCH_PAYLOAD = {
    "queryId": "q-123",
    "facets": {
        "aws-docs-search-product": ["Amazon Simple Storage Service"],
        "aws-docs-search-guide": ["User Guide"],
        "ignored": ["x"],
    },
    "metadata": {
        "discovered_services": [{"name": "Amazon S3", "description": "Object storage"}],
        "related_tasks": "not-a-list",  # malformed: whole metadata block is dropped
    },
    "suggestions": [
        {
            "textExcerptSuggestion": {
                "link": PAGE_URL,
                "title": "Bucket naming rules",
                "summary": "Rules for naming buckets",
                "suggestionBody": "body text",
                "metadata": {
                    "sections": ["General purpose buckets naming rules", "", 3],
                    "recommended_sections": ["Best practices"],
                    "additional_urls": [{"url": PAGE_URL, "section_title": "Best practices"}],
                },
            }
        },
        {"somethingElse": {}},
        {
            "textExcerptSuggestion": {
                "link": "https://docs.aws.amazon.com/s3/b.html",
                "title": "B",
                "suggestionBody": "fallback body",
            }
        },
    ],
}


# --- URL validation ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/page.html",
        "https://docs.aws.amazon.com.evil.com/page.html",
        "ftp://docs.aws.amazon.com/page.html",
    ],
)
async def test_rejects_unsupported_domain(client: DocsClient, url: str) -> None:
    with pytest.raises(InvalidUrlError, match="docs.aws.amazon.com"):
        await client.read_documentation(url, 100, 0)


async def test_rejects_url_without_page(client: DocsClient) -> None:
    with pytest.raises(InvalidUrlError, match=r"\.html or \.md"):
        await client.read_documentation("https://docs.aws.amazon.com/AmazonS3/latest/", 100, 0)


async def test_cn_client_rejects_global_docs(cn_client: DocsClient) -> None:
    with pytest.raises(InvalidUrlError, match="docs.amazonaws.cn"):
        await cn_client.read_documentation(PAGE_URL, 100, 0)


def test_invalid_url_is_a_tool_error() -> None:
    from fastmcp.exceptions import ToolError

    assert issubclass(InvalidUrlError, ToolError)
    assert issubclass(UpstreamError, ToolError)


# --- read_documentation ------------------------------------------------------------------


async def test_read_documentation_converts_html(
    client: DocsClient, mock_http: respx.MockRouter, page_html: str
) -> None:
    route = mock_http.get(url__startswith=PAGE_URL).respond(
        200, text=page_html, headers={"content-type": "text/html"}
    )
    out = await client.read_documentation(PAGE_URL, 10_000, 0)
    assert out.startswith(f"AWS Documentation from {PAGE_URL}:")
    assert "# Bucket naming rules" in out
    assert "between 3 and 63 characters" in out
    assert "Site navigation" not in out and "var x" not in out
    request = route.calls.last.request
    assert request.url.params["session"] == client.session_id
    assert request.headers["X-MCP-Session-Id"] == client.session_id
    assert "text/markdown" in request.headers["Accept"]
    assert "ModelContextProtocol/" in request.headers["User-Agent"]
    assert request.headers["User-Agent"].startswith("Mozilla/5.0")


async def test_read_documentation_paginates(
    client: DocsClient, mock_http: respx.MockRouter
) -> None:
    text = "x" * 120
    mock_http.get(url__startswith=PAGE_URL).respond(
        200, text=text, headers={"content-type": "text/markdown"}
    )
    first = await client.read_documentation(PAGE_URL, 50, 0)
    assert "start_index=50" in first
    last = await client.read_documentation(PAGE_URL, 100, 100)
    assert "start_index" not in last and last.endswith("x" * 20)
    beyond = await client.read_documentation(PAGE_URL, 50, 500)
    assert "No more content available" in beyond


async def test_read_documentation_md_url_fetches_html_page(
    client: DocsClient, mock_http: respx.MockRouter
) -> None:
    route = mock_http.get(url__startswith=PAGE_URL).respond(
        200, text="# Title\n\nbody", headers={"content-type": "text/markdown"}
    )
    await client.read_documentation(PAGE_URL.replace(".html", ".md") + "#frag", 100, 0)
    assert route.called


async def test_read_documentation_http_error(
    client: DocsClient, mock_http: respx.MockRouter
) -> None:
    mock_http.get(url__startswith=PAGE_URL).respond(404)
    with pytest.raises(UpstreamError, match="status code 404"):
        await client.read_documentation(PAGE_URL, 100, 0)


async def test_read_documentation_transport_error(
    client: DocsClient, mock_http: respx.MockRouter
) -> None:
    mock_http.get(url__startswith=PAGE_URL).mock(side_effect=httpx.ConnectError("boom"))
    with pytest.raises(UpstreamError, match="Failed to fetch"):
        await client.read_documentation(PAGE_URL, 100, 0)


async def test_redirect_off_allowlist_is_refused(
    client: DocsClient, mock_http: respx.MockRouter
) -> None:
    mock_http.get(url__startswith=PAGE_URL).respond(
        302, headers={"location": "http://169.254.169.254/latest/meta-data/"}
    )
    metadata = mock_http.get(url__startswith="http://169.254.169.254").respond(200, text="secret")
    with pytest.raises(UpstreamError, match="non-allowlisted"):
        await client.read_documentation(PAGE_URL, 100, 0)
    assert not metadata.called


async def test_substituted_page_is_reported(
    client: DocsClient, mock_http: respx.MockRouter
) -> None:
    other = "https://docs.aws.amazon.com/AmazonS3/latest/userguide/"
    mock_http.get(url__startswith=PAGE_URL).respond(302, headers={"location": other})
    mock_http.get(other).respond(200, text="# Index\n", headers={"content-type": "text/markdown"})
    out = await client.read_documentation(PAGE_URL, 100, 0)
    assert out.startswith(f"<e>Requested {PAGE_URL}; served {other}.</e>")


def test_page_identity_ignores_cosmetic_differences() -> None:
    a = "https://docs.aws.amazon.com/x/index.html"
    assert not Page(a, "http://docs.aws.amazon.com/x/").substituted
    assert Page(a, "https://docs.aws.amazon.com/y/").substituted


# --- read_sections -----------------------------------------------------------------------


async def test_read_sections_selects_and_sends_titles(
    client: DocsClient, mock_http: respx.MockRouter, page_html: str
) -> None:
    route = mock_http.get(url__startswith=PAGE_URL).respond(
        200, text=page_html, headers={"content-type": "text/html"}
    )
    out = await client.read_sections(PAGE_URL, ["general purpose buckets naming rules", "Nope"])
    assert "between 3 and 63" in out
    assert "Allowed characters" in out  # subsections are included
    assert "Avoid dots" not in out
    assert '"Nope"' in out  # reported as not found
    assert route.calls.last.request.url.params["sections"] == (
        "general purpose buckets naming rules,Nope"
    )


async def test_read_sections_lists_available_when_none_match(
    client: DocsClient, mock_http: respx.MockRouter, page_html: str
) -> None:
    mock_http.get(url__startswith=PAGE_URL).respond(
        200, text=page_html, headers={"content-type": "text/html"}
    )
    with pytest.raises(DocumentationToolError, match='Available sections: .*"Best practices"'):
        await client.read_sections(PAGE_URL, ["Missing"])


async def test_read_sections_requires_titles(client: DocsClient) -> None:
    with pytest.raises(DocumentationToolError, match="cannot be empty"):
        await client.read_sections(PAGE_URL, [])


# --- search_table ------------------------------------------------------------------------


async def test_search_table_filters_rows(
    client: DocsClient, mock_http: respx.MockRouter, page_html: str
) -> None:
    route = mock_http.get(url__startswith=PAGE_URL).respond(
        200, text=page_html, headers={"content-type": "text/html"}
    )
    out = await client.search_table(PAGE_URL, "Quotas", "objects bucket", 20)
    assert out.tables_searched == 1 and out.tables_with_matches == 1
    table = out.results[0]
    assert table.columns == ["Name", "Default", "Adjustable"]
    assert table.total_rows == 3 and table.matched_rows == 1
    assert table.rows == [
        {"Name": "Objects per bucket", "Default": "Unlimited", "Adjustable": "No"}
    ]
    params = route.calls.last.request.url.params
    assert params["tool"] == "search_table" and params["section"] == "Quotas"
    assert route.calls.last.request.headers["Accept"] == "text/html"


async def test_search_table_no_match_hint(
    client: DocsClient, mock_http: respx.MockRouter, page_html: str
) -> None:
    mock_http.get(url__startswith=PAGE_URL).respond(
        200, text=page_html, headers={"content-type": "text/html"}
    )
    out = await client.search_table(PAGE_URL, None, "zzz", 20)
    assert out.results == [] and out.hint and "No rows matched" in out.hint


async def test_search_table_unknown_section_lists_sections(
    client: DocsClient, mock_http: respx.MockRouter, page_html: str
) -> None:
    mock_http.get(url__startswith=PAGE_URL).respond(
        200, text=page_html, headers={"content-type": "text/html"}
    )
    out = await client.search_table(PAGE_URL, "Wrong section", "bucket", 20)
    assert out.tables_searched == 0 and out.hint and "Available sections" in out.hint


async def test_search_table_rejects_non_html(
    client: DocsClient, mock_http: respx.MockRouter
) -> None:
    mock_http.get(url__startswith=PAGE_URL).respond(
        200, text="# md", headers={"content-type": "text/markdown"}
    )
    with pytest.raises(DocumentationToolError, match="not HTML"):
        await client.search_table(PAGE_URL, None, "x", 20)


async def test_search_table_requires_query(client: DocsClient) -> None:
    with pytest.raises(DocumentationToolError, match="query"):
        await client.search_table(PAGE_URL, None, "  ", 20)


# --- search ------------------------------------------------------------------------------


async def test_search_parses_results_and_sends_filters(
    client: DocsClient, mock_http: respx.MockRouter
) -> None:
    route = mock_http.post(url__startswith=SEARCH_API_URL).respond(200, json=SEARCH_PAYLOAD)
    out = await client.search(
        "neuron S3 naming",
        search_intent="  learn\tbucket   rules ",
        limit=2,
        product_types=["Amazon Simple Storage Service"],
        guide_types=["User Guide"],
    )
    request = route.calls.last.request
    body = json.loads(request.content)
    assert body["textQuery"] == {"input": "neuron S3 naming"}
    assert {"key": "domain", "value": "awsdocs-neuron.readthedocs-hosted.com"} in body[
        "contextAttributes"
    ]
    assert {"key": "aws-docs-search-product", "value": "Amazon Simple Storage Service"} in body[
        "contextAttributes"
    ]
    assert {"key": "aws-docs-search-guide", "value": "User Guide"} in body["contextAttributes"]
    assert request.url.params["search_intent"] == "learn bucket rules"
    assert request.url.params["session"] == client.session_id

    assert out.query_id == "q-123"
    assert out.facets == {
        "product_types": ["Amazon Simple Storage Service"],
        "guide_types": ["User Guide"],
    }
    assert out.metadata is None  # malformed block dropped, search still succeeds
    assert len(out.search_results) == 1  # limit=2 covers one text and one non-text suggestion
    first = out.search_results[0]
    assert first.rank_order == 1 and first.url == PAGE_URL
    assert first.context == "Rules for naming buckets"
    assert first.sections == ["General purpose buckets naming rules"]
    assert first.recommended_sections == ["Best practices"]
    assert first.metadata is not None and first.metadata.additional_urls is not None


async def test_search_query_id_used_by_later_reads(
    client: DocsClient, mock_http: respx.MockRouter
) -> None:
    mock_http.post(url__startswith=SEARCH_API_URL).respond(200, json=SEARCH_PAYLOAD)
    page = mock_http.get(url__startswith=PAGE_URL).respond(
        200, text="# T\n", headers={"content-type": "text/markdown"}
    )
    await client.search("s3")
    await client.read_documentation(PAGE_URL, 100, 0)
    assert page.calls.last.request.url.params["query_id"] == "q-123"


async def test_search_uses_body_when_no_summary(
    client: DocsClient, mock_http: respx.MockRouter
) -> None:
    mock_http.post(url__startswith=SEARCH_API_URL).respond(200, json=SEARCH_PAYLOAD)
    out = await client.search("s3")
    assert out.search_results[1].context == "fallback body"
    assert out.search_results[1].rank_order == 3  # rank follows the API's order


@pytest.mark.parametrize(
    ("response", "match"),
    [
        (httpx.Response(500), "status code 500"),
        (httpx.Response(200, text="not json"), "Error parsing"),
        (httpx.Response(200, json=[1, 2]), "unexpected response shape"),
    ],
)
async def test_search_errors_raise(
    client: DocsClient, mock_http: respx.MockRouter, response: httpx.Response, match: str
) -> None:
    mock_http.post(url__startswith=SEARCH_API_URL).mock(return_value=response)
    with pytest.raises(UpstreamError, match=match):
        await client.search("s3")


# --- recommend ---------------------------------------------------------------------------


async def test_recommend_parses_all_categories(
    client: DocsClient, mock_http: respx.MockRouter
) -> None:
    route = mock_http.get(url__startswith=RECOMMENDATIONS_API_URL).respond(
        200,
        json={
            "journey": {"items": [{"intent": "Learn", "urls": [{"url": "u1", "assetTitle": "J"}]}]},
            "new": {"items": [{"url": "u2", "assetTitle": "N", "dateCreated": "2026-12-01"}]},
            "similar": {"items": [{"url": "u3", "assetTitle": "S", "abstract": "about"}]},
        },
    )
    out = await client.recommend(PAGE_URL.replace(".html", ".md"))
    assert route.calls.last.request.url.params["path"] == PAGE_URL
    assert [(r.url, r.context) for r in out] == [
        ("u1", "Intent: Learn"),
        ("u2", "New content added on 2026-12-01"),
        ("u3", "about"),
    ]


async def test_recommend_rejects_other_domains(client: DocsClient) -> None:
    with pytest.raises(InvalidUrlError):
        await client.recommend("https://example.com/a.html")


async def test_recommend_http_error(client: DocsClient, mock_http: respx.MockRouter) -> None:
    mock_http.get(url__startswith=RECOMMENDATIONS_API_URL).respond(503)
    with pytest.raises(UpstreamError, match="503"):
        await client.recommend(PAGE_URL)


# --- AWS China ---------------------------------------------------------------------------

CN_PAGE = "https://docs.amazonaws.cn/en_us/aws/latest/userguide/services.html"
CN_TOC = "https://docs.amazonaws.cn/en_us/aws/latest/userguide/toc-contents.json"


async def test_get_available_services(cn_client: DocsClient, mock_http: respx.MockRouter) -> None:
    mock_http.get(url__startswith=CN_PAGE).respond(
        200,
        text="<html><body><main><h1>Services</h1><p>Intro</p></main></body></html>",
        headers={"content-type": "text/html"},
    )
    mock_http.get(url__startswith=CN_TOC).respond(
        200,
        json={
            "contents": [
                {"href": "other.html", "contents": []},
                {
                    "href": "services.html",
                    "contents": [
                        {"title": "Amazon S3", "href": "s3.html"},
                        {"title": "Services Unsupported in China", "href": "x.html"},
                    ],
                },
            ]
        },
    )
    out = await cn_client.get_available_services()
    assert "# Services" in out
    assert "- [Amazon S3](https://docs.amazonaws.cn/en_us/aws/latest/userguide/s3.html)" in out
    assert "Unsupported" not in out


async def test_get_available_services_without_list(
    cn_client: DocsClient, mock_http: respx.MockRouter
) -> None:
    mock_http.get(url__startswith=CN_PAGE).respond(200, text="<html><body>x</body></html>")
    mock_http.get(url__startswith=CN_TOC).respond(200, json={"contents": []})
    with pytest.raises(UpstreamError, match="please go to"):
        await cn_client.get_available_services()


# --- TLS ---------------------------------------------------------------------------------


def test_tls_verify_default_and_bundle(tmp_path: Path) -> None:
    import ssl

    import certifi

    assert tls_verify(Settings()) is True
    bundle = tmp_path / "ca.pem"
    bundle.write_text(Path(certifi.where()).read_text())
    assert isinstance(tls_verify(Settings(aws_docs_ca_bundle=str(bundle))), ssl.SSLContext)
