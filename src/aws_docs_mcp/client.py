"""HTTP access to the public AWS documentation endpoints.

Port of upstream `server_utils.py` plus the HTTP parts of `server_aws.py` / `server_aws_cn.py`
(awslabs.aws-documentation-mcp-server 1.2.8, Apache-2.0). Differences from upstream:

- one pair of pooled httpx clients per server process instead of a client per call;
- failures of search/recommend raise a tool error instead of returning a fake result whose
  title is the error message;
- TLS trust can be replaced with a PEM bundle (AWS_DOCS_CA_BUNDLE), proxies come from the
  standard HTTP(S)_PROXY / NO_PROXY variables.
"""

from __future__ import annotations

import json
import posixpath
import ssl
import uuid
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ValidationError

from aws_docs_mcp import __version__
from aws_docs_mcp.config import Settings
from aws_docs_mcp.exceptions import (
    DocumentationToolError,
    InvalidUrlError,
    UnreadablePageError,
    UpstreamError,
)
from aws_docs_mcp.logging_setup import get_logger
from aws_docs_mcp.upstream.models import (
    RecommendationResult,
    ResponseMetadata,
    SearchResponse,
    SearchResult,
    SearchResultMetadata,
    SearchTableResponse,
    TableResult,
)
from aws_docs_mcp.upstream.table_utils import filter_table_rows, parse_html_tables
from aws_docs_mcp.upstream.util import (
    add_search_intent_to_search_request,
    enforce_redirect_allowlist,
    extract_content_from_html,
    format_documentation_result,
    is_html_content,
    parse_recommendation_results,
    select_sections,
    to_html_page_url,
    truncate_large_tables,
    url_matches_allowlist,
)

log = get_logger(__name__)

SEARCH_API_URL = "https://proxy.search.docs.aws.com/search"
RECOMMENDATIONS_API_URL = "https://api.contentrecs.docs.aws.com/v1/recommendations"

COMMERCIAL_ALLOWED_DOMAIN_REGEXES: tuple[str, ...] = (
    r"^https?://docs\.aws\.amazon\.com/",
    r"^https?://awsdocs-neuron\.readthedocs-hosted\.com/",
)
CN_ALLOWED_DOMAIN_REGEXES: tuple[str, ...] = (r"^https?://docs\.amazonaws\.cn/",)

CN_SERVICES_URL = "https://docs.amazonaws.cn/en_us/aws/latest/userguide/services.html"
CN_SERVICES_TOC_URL = "https://docs.amazonaws.cn/en_us/aws/latest/userguide/toc-contents.json"
CN_SERVICES_BASE = "https://docs.amazonaws.cn/en_us/aws/latest/userguide/"

# Search terms that widen the search to an extra documentation domain.
SEARCH_TERM_DOMAIN_MODIFIERS: list[dict[str, Any]] = [
    {
        "terms": ["neuron", "neuron sdk"],
        "domains": [{"key": "domain", "value": "awsdocs-neuron.readthedocs-hosted.com"}],
    }
]
SUPPORTED_METADATA_KEYS = ("discovered_services", "related_tasks", "relationships")
SUPPORTED_RESULT_METADATA_KEYS = ("additional_urls",)

# read_documentation's default page size, also used to page a whole-page read_sections match.
DEFAULT_MAX_LENGTH = 5000

_USE_SEARCH = "Use search_documentation."
# Pages with a published Markdown variant serve it directly; the rest fall back to HTML.
_ACCEPT_MARKDOWN = "text/markdown, text/html;q=0.9"
# Table search needs the HTML table structure, which published Markdown flattens.
_ACCEPT_HTML = "text/html"
# '/a/index.html' 301s to '/a/' everywhere on the site; a missing page gets a 302 to '/a/'.
_DIRECTORY_INDEX_FILENAME = "index.html"


def allowed_domains(partition: str) -> tuple[str, ...]:
    return CN_ALLOWED_DOMAIN_REGEXES if partition == "aws-cn" else COMMERCIAL_ALLOWED_DOMAIN_REGEXES


def tls_verify(settings: Settings) -> ssl.SSLContext | bool:
    """AWS_DOCS_CA_BUNDLE if set, else httpx's default (certifi)."""
    if settings.aws_docs_ca_bundle:
        return ssl.create_default_context(cafile=settings.aws_docs_ca_bundle)
    return True


def _normalize_path(path: str) -> str:
    """Reduce a URL path to the page it addresses, so cosmetic rewrites compare equal."""
    # normpath collapses interior '//' but keeps a leading one, so strip it.
    resolved = posixpath.normpath(path or "/").replace("//", "/", 1)
    if posixpath.basename(resolved).lower() == _DIRECTORY_INDEX_FILENAME:
        resolved = posixpath.dirname(resolved)
    return resolved.rstrip("/") or "/"


def _page_identity(url: str) -> str:
    """Reduce a URL to host and path, so scheme, query, fragment and path spelling do not differ."""
    parsed = httpx.URL(url)
    return f"{parsed.host}{_normalize_path(parsed.path)}"


def _without_query(url: str) -> str:
    return url.split("?", 1)[0]


@dataclass(frozen=True)
class Page:
    """The page asked for and the page that answered."""

    requested: str
    served: str

    @classmethod
    def of(cls, url_str: str, response: httpx.Response) -> Page:
        return cls(_without_query(url_str), _without_query(str(response.url)))

    @property
    def substituted(self) -> bool:
        """Whether the page that answered is a different page from the one asked for."""
        return _page_identity(self.served) != _page_identity(self.requested)

    def message(self, *parts: str) -> str:
        """Join a substitution note and any reasons into one sentence run."""
        note = f"Requested {self.requested}; served {self.served}." if self.substituted else ""
        return " ".join(part for part in (note, *parts) if part)


def _safe_model_validate[M: BaseModel](model: type[M], data: dict[str, Any]) -> M | None:
    """Validate optional metadata, dropping it on any error (it is best-effort enrichment)."""
    if not data:
        return None
    try:
        return model.model_validate(data)
    except (ValidationError, TypeError, KeyError, AttributeError) as e:
        log.warning("search.metadata_dropped", model=model.__name__, error=str(e))
        return None


def _fail(
    msg: str, exc_type: type[DocumentationToolError] = UpstreamError
) -> DocumentationToolError:
    log.error("docs.error", error=msg)
    return exc_type(msg)


class DocsClient:
    """Fetches, searches and recommends AWS documentation for one partition."""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.partition = settings.aws_documentation_partition
        self.allowed = allowed_domains(self.partition)
        self.session_id = str(uuid.uuid4())
        self.user_agent = (
            f"{settings.mcp_user_agent} ModelContextProtocol/{__version__} "
            "(AWS Documentation Server)"
        )
        common: dict[str, Any] = {
            "timeout": settings.aws_docs_http_timeout,
            "verify": tls_verify(settings),
            "transport": transport,
        }
        # Documentation pages: every redirect hop is re-checked against the domain allowlist.
        self._docs = httpx.AsyncClient(
            event_hooks={"response": [enforce_redirect_allowlist(self.allowed)]}, **common
        )
        # Search / recommendation APIs: no redirects followed.
        self._api = httpx.AsyncClient(**common)
        # Recent searches, newest first: reads of a result URL send the search's query_id.
        self._search_cache: deque[SearchResponse] = deque(maxlen=3)

    async def aclose(self) -> None:
        await self._docs.aclose()
        await self._api.aclose()

    async def __aenter__(self) -> DocsClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    # URL validation -------------------------------------------------------------------------

    def require_supported_domain(self, url: str) -> None:
        if not url_matches_allowlist(url, self.allowed):
            domains = "docs.amazonaws.cn" if self.partition == "aws-cn" else "docs.aws.amazon.com"
            raise _fail(
                f"Invalid URL: {url}. URL must be from the {domains} domain "
                "(or another supported documentation domain)",
                InvalidUrlError,
            )

    def require_page_url(self, url: str) -> str:
        """Return the '.html' page URL to fetch, rejecting URLs that name no documentation page."""
        self.require_supported_domain(url)
        page_url = to_html_page_url(url)
        if page_url is None:
            raise _fail(f"Invalid URL: {url}. URL must end with .html or .md", InvalidUrlError)
        return page_url

    # Query-id cache -------------------------------------------------------------------------

    def remember_search(self, response: SearchResponse) -> None:
        self._search_cache.appendleft(response)

    def query_id_for(self, url: str) -> str | None:
        for search_response in self._search_cache:
            for result in search_response.search_results:
                if result.url == url:
                    return quote(search_response.query_id)
        return None

    # Page fetching ----------------------------------------------------------------------------

    async def _fetch(self, url_str: str, query: str, accept: str) -> tuple[Page, httpx.Response]:
        url_with_session = f"{url_str}?session={self.session_id}"
        if query:
            url_with_session += f"&{query}"
        query_id = self.query_id_for(url_str)
        if query_id:
            url_with_session += f"&query_id={query_id}"

        try:
            response = await self._docs.get(
                url_with_session,
                follow_redirects=True,
                headers={
                    "User-Agent": self.user_agent,
                    "X-MCP-Session-Id": self.session_id,
                    "Accept": accept,
                },
            )
        except httpx.HTTPError as e:
            raise _fail(f"Failed to fetch {url_str}: {e}") from e

        page = Page.of(url_str, response)
        if response.status_code >= 400:
            raise _fail(
                page.message(
                    f"Failed to fetch {page.served} - status code {response.status_code}.",
                    _USE_SEARCH,
                )
            )
        return page, response

    def _unreadable(self, page: Page, e: Exception) -> DocumentationToolError:
        return _fail(
            page.message(
                f"{page.served} could not be read: {e}", _USE_SEARCH if page.substituted else ""
            ),
            DocumentationToolError,
        )

    async def fetch_markdown(self, url_str: str, query: str = "") -> tuple[Page, str]:
        """Read a page as cleaned-up Markdown, converting it when the server only has HTML."""
        page, response = await self._fetch(url_str, query, _ACCEPT_MARKDOWN)
        content = response.text
        if is_html_content(content, response.headers.get("content-type", "")):
            try:
                content = extract_content_from_html(content)
            except UnreadablePageError as e:
                raise self._unreadable(page, e) from e
        return page, truncate_large_tables(content, url=page.served)

    async def fetch_html(self, url_str: str, query: str = "") -> tuple[Page, str]:
        """Fetch a page as HTML, failing when the server sends anything else."""
        page, response = await self._fetch(url_str, query, _ACCEPT_HTML)
        if not is_html_content(response.text, response.headers.get("content-type", "")):
            raise _fail(
                page.message("Page content is not HTML. Use read_documentation to view this page."),
                DocumentationToolError,
            )
        return page, response.text

    # Tool implementations ---------------------------------------------------------------------

    async def read_documentation(self, url: str, max_length: int, start_index: int) -> str:
        url_str = self.require_page_url(url)
        page, content = await self.fetch_markdown(url_str)
        result = format_documentation_result(page.served, content, start_index, max_length)
        if note := page.message():
            result = f"<e>{note}</e>\n\n{result}"
        return result

    async def read_sections(self, url: str, section_titles: Sequence[str]) -> str:
        url_str = self.require_page_url(url)
        titles = list(section_titles)
        if not titles:
            raise _fail("section_titles parameter cannot be empty", DocumentationToolError)
        sections_param = ",".join(quote(t.strip(), safe="") for t in titles)
        page, content = await self.fetch_markdown(url_str, f"sections={sections_param}")

        try:
            selection = select_sections(content, titles)
        except UnreadablePageError as e:
            raise self._unreadable(page, e) from e
        except ValueError as e:
            raise _fail(page.message(str(e)), DocumentationToolError) from e

        if selection.whole_page:
            # Same Markdown read_documentation serves, so its start_index hint holds.
            markdown = format_documentation_result(page.served, content, 0, DEFAULT_MAX_LENGTH)
            if selection.notes:
                markdown = f"{selection.notes.lstrip()}\n\n{markdown}"
        else:
            markdown = (
                f"AWS Documentation from {page.served}:\n\n{selection.markdown}{selection.notes}"
            )
        if note := page.message():
            markdown = f"<e>{note}</e>\n\n{markdown}"
        return markdown

    async def search_table(
        self, url: str, section_title: str | None, query: str, max_rows: int
    ) -> SearchTableResponse:
        url_str = self.require_page_url(url)
        if not query or not query.strip():
            raise _fail("query parameter cannot be empty", DocumentationToolError)

        query_param = f"tool=search_table&query={quote(query, safe='')}"
        if section_title:
            query_param += f"&section={quote(section_title, safe='')}"
        page, page_raw = await self.fetch_html(url_str, query_param)

        try:
            table_data = parse_html_tables(page_raw, section_title or None)
        except UnreadablePageError as e:
            raise self._unreadable(page, e) from e

        def empty(hint: str) -> SearchTableResponse:
            return SearchTableResponse(
                url=page.served,
                section_title=section_title or "",
                query=query,
                tables_searched=0,
                tables_with_matches=0,
                results=[],
                hint=page.message(hint),
            )

        if table_data is None:
            return empty("No tables found on this page.")
        if "error" in table_data:
            sections = ", ".join(f'"{s}"' for s in table_data.get("available_sections", []))
            return empty(f"{table_data['error']}. Available sections: {sections}")

        tables = table_data["tables"] if "tables" in table_data else [table_data]
        detected_section = table_data.get("detected_section")
        results: list[TableResult] = []
        for t in tables:
            matches = filter_table_rows(t["rows"], query)
            if matches:
                results.append(
                    TableResult(
                        table_heading=t.get("table_heading"),
                        columns=t["columns"],
                        parent_columns=t.get("parent_columns"),
                        child_columns=t.get("child_columns"),
                        total_rows=len(t["rows"]),
                        matched_rows=len(matches),
                        showing=min(len(matches), max_rows),
                        rows=matches[:max_rows],
                    )
                )

        if results:
            hint = page.message() or None
        else:
            hint = page.message(
                "No rows matched all query words. Try fewer or broader terms, "
                "or check spelling. Each word must appear somewhere in the row."
            )
        return SearchTableResponse(
            url=page.served,
            section_title=section_title or detected_section or "(all tables)",
            query=query,
            tables_searched=len(tables),
            tables_with_matches=len(results),
            results=results,
            hint=hint,
        )

    async def search(
        self,
        search_phrase: str,
        search_intent: str = "",
        limit: int = 10,
        product_types: Sequence[str] | None = None,
        guide_types: Sequence[str] | None = None,
    ) -> SearchResponse:
        context_attributes: list[dict[str, str]] = [
            {"key": "domain", "value": "docs.aws.amazon.com"}
        ]
        for modifier in SEARCH_TERM_DOMAIN_MODIFIERS:
            if any(term in search_phrase.lower() for term in modifier["terms"]):
                context_attributes.extend(modifier["domains"])
        context_attributes += [
            {"key": "aws-docs-search-product", "value": p} for p in product_types or []
        ]
        context_attributes += [
            {"key": "aws-docs-search-guide", "value": g} for g in guide_types or []
        ]
        request_body = {
            "textQuery": {"input": search_phrase},
            "contextAttributes": context_attributes,
            "acceptSuggestionBody": "RawText",
            "locales": ["en_us"],
        }
        url = add_search_intent_to_search_request(
            f"{SEARCH_API_URL}?session={self.session_id}", search_intent
        )

        try:
            response = await self._api.post(
                url,
                json=request_body,
                headers={
                    "Content-Type": "application/json",
                    "User-Agent": self.user_agent,
                    "X-MCP-Session-Id": self.session_id,
                },
            )
        except httpx.HTTPError as e:
            raise _fail(f"Error searching AWS docs: {e}") from e
        if response.status_code >= 400:
            raise _fail(f"Error searching AWS docs - status code {response.status_code}")
        try:
            data = response.json()
        except json.JSONDecodeError as e:
            raise _fail(f"Error parsing search results: {e}") from e
        if not isinstance(data, dict):
            raise _fail("Error parsing search results: unexpected response shape")

        query_id = str(data.get("queryId", "") or "")
        facets: dict[str, list[str]] = {}
        for key, value in (data.get("facets") or {}).items():
            if key == "aws-docs-search-product":
                facets["product_types"] = value
            elif key == "aws-docs-search-guide":
                facets["guide_types"] = value
        raw_metadata = data.get("metadata") or {}
        response_metadata = _safe_model_validate(
            ResponseMetadata,
            {k: raw_metadata[k] for k in SUPPORTED_METADATA_KEYS if raw_metadata.get(k)},
        )

        results = [
            result
            for i, suggestion in enumerate((data.get("suggestions") or [])[:limit])
            if (result := _parse_suggestion(i, suggestion)) is not None
        ]
        search_response = SearchResponse(
            search_results=results,
            facets=facets or None,
            query_id=query_id,
            metadata=response_metadata,
        )
        self.remember_search(search_response)
        return search_response

    async def recommend(self, url: str) -> list[RecommendationResult]:
        self.require_supported_domain(url)
        # Recommendations are indexed by '.html' page, so a followed '.md' link must map to one.
        url_str = to_html_page_url(url) or url
        try:
            response = await self._api.get(
                RECOMMENDATIONS_API_URL,
                params={"path": url_str, "session": self.session_id},
                headers={"User-Agent": self.user_agent},
            )
        except httpx.HTTPError as e:
            raise _fail(f"Error getting recommendations: {e}") from e
        if response.status_code >= 400:
            raise _fail(f"Error getting recommendations - status code {response.status_code}")
        try:
            data = response.json()
        except json.JSONDecodeError as e:
            raise _fail(f"Error parsing recommendations: {e}") from e
        return parse_recommendation_results(data if isinstance(data, dict) else {})

    async def get_available_services(self) -> str:
        """AWS China: the services page as Markdown plus the list of available services."""
        headers = {"User-Agent": self.user_agent}
        try:
            response = await self._docs.get(
                f"{CN_SERVICES_URL}?session={self.session_id}",
                follow_redirects=True,
                headers=headers,
            )
            toc_response = await self._docs.get(
                f"{CN_SERVICES_TOC_URL}?session={self.session_id}",
                follow_redirects=True,
                headers={**headers, "Accept": "application/json"},
            )
        except httpx.HTTPError as e:
            raise _fail(f"Failed to fetch AWS-CN services page: {e}") from e
        for r in (response, toc_response):
            if r.status_code >= 400:
                raise _fail(f"Failed to fetch AWS-CN services page - status code {r.status_code}")

        try:
            toc = toc_response.json()
        except json.JSONDecodeError as e:
            raise _fail(f"Failed to parse the AWS-CN services list: {e}") from e
        # toc = {"contents": [{"title", "href", "contents": [...]}]}; services.html lists them.
        services = next(
            (
                item.get("contents", [])
                for item in (toc.get("contents", []) if isinstance(toc, dict) else [])
                if isinstance(item, dict) and item.get("href") == "services.html"
            ),
            None,
        )
        if not services:
            raise _fail(
                "Failed fetching list of available AWS Services, "
                f"please go to {CN_SERVICES_URL} directly"
            )
        links = [
            f"- [{s.get('title')}]({CN_SERVICES_BASE}{s.get('href')})"
            for s in services
            if isinstance(s, dict) and "Services Unsupported" not in str(s.get("title", ""))
        ]
        services_md = "\n\n## Services in Amazon Web Services China\n\n" + "\n".join(links)

        content = response.text
        if is_html_content(content, response.headers.get("content-type", "")):
            try:
                content = extract_content_from_html(content)
            except UnreadablePageError as e:
                log.warning("docs.unreadable", url=CN_SERVICES_URL, error=str(e))
                content = f"Note: {e}"
        whole = format_documentation_result(CN_SERVICES_URL, content, 0, len(content) + 1)
        return whole + services_md


def _parse_suggestion(i: int, suggestion: Any) -> SearchResult | None:
    """One search API suggestion as a SearchResult (None for non-text suggestions)."""
    if not isinstance(suggestion, dict) or "textExcerptSuggestion" not in suggestion:
        return None
    text = suggestion["textExcerptSuggestion"]
    metadata: dict[str, Any] = dict(text.get("metadata") or {})
    # Prefer the authored summary, falling back to the content body.
    context = text.get("summary") if "summary" in text else text.get("suggestionBody")

    def strings(value: Any) -> list[str] | None:
        items = [s for s in value if isinstance(s, str) and s] if isinstance(value, list) else []
        return items or None

    result_metadata = _safe_model_validate(
        SearchResultMetadata,
        {k: metadata[k] for k in SUPPORTED_RESULT_METADATA_KEYS if metadata.get(k)},
    )
    return SearchResult(
        rank_order=i + 1,
        url=text.get("link", ""),
        title=text.get("title", ""),
        context=context,
        sections=strings(metadata.get("sections")),
        recommended_sections=strings(metadata.get("recommended_sections")),
        metadata=result_metadata,
    )
