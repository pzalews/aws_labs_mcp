# AWS Docs MCP

FastMCP server for the public AWS documentation: search, read (whole page, selected sections,
rows of large tables) and recommendations. It is a port of
[`awslabs.aws-documentation-mcp-server`](https://github.com/awslabs/mcp/tree/main/src/aws-documentation-mcp-server)
1.2.8 onto the same stack as our other MCP servers (FastMCP, pydantic-settings, structlog,
Docker/Podman compose service on localhost), and a drop-in replacement for:

```json
"awslabs.aws-documentation-mcp-server": {
  "command": "uvx",
  "args": ["awslabs.aws-documentation-mcp-server@latest"],
  "env": { "FASTMCP_LOG_LEVEL": "ERROR", "AWS_DOCUMENTATION_PARTITION": "aws", "MCP_USER_AGENT": "..." }
}
```

It uses the same tool names, parameters and tool descriptions, and reads the same environment
variables. No AWS credentials are needed: every tool only reads public documentation.

## Tools

`AWS_DOCUMENTATION_PARTITION` selects the tool set, as upstream does.

**`aws`** (default, `docs.aws.amazon.com`):

| Tool | Description |
|---|---|
| `search_documentation` | AWS Documentation Search API: ranked pages with context, `sections` / `recommended_sections`, facets (`product_types`, `guide_types`) for filtering, optional metadata (related tasks, discovered services). |
| `read_documentation` | A page as Markdown, paginated with `max_length` (default 5000) / `start_index`. Accepts `.html` and `.md` URLs. |
| `read_sections` | Only the named sections of a page (case-insensitive; subsections included). |
| `search_table` | Rows of large tables (quotas, limits, supported models) matching all query words, as JSON. |
| `recommend` | Related pages: *Journey*, *New* (recently added: good for "what's new in X") and *Similar*. |

**`aws-cn`** (`docs.amazonaws.cn`):

| Tool | Description |
|---|---|
| `get_available_services` | Services available in the AWS China regions, with their documentation URLs. |
| `read_documentation` | A China documentation page as Markdown, paginated. |

All tools are annotated read-only. Also registered: resource `aws-docs://config/effective`
(effective configuration) and prompt `answer_from_aws_docs` (search → read → cite workflow).

### Differences from upstream

- When search or recommend fail (network, HTTP status, bad JSON), the tool returns an MCP tool
  error. Upstream returns a fake result whose title is the error message.
- The `aws-cn` `read_documentation` rejects URLs outside the China domain with a tool error,
  not a plain-text answer.
- A single pooled HTTP client per server instead of one per call; the per-process session id,
  the search → read `query_id` correlation and the redirect allowlist (every redirect hop is
  re-checked, so a page cannot redirect the server to e.g. instance metadata) are kept.
- Configurable timeout, CA bundle and HTTP(S) proxy (see Configuration).

The HTML-to-Markdown conversion, section selection and table parsing are upstream's code,
vendored unchanged apart from import paths in `src/aws_docs_mcp/upstream/` (see `NOTICE`).

## Quickstart

Prerequisites: Docker or Podman with compose.

```bash
# 1. Build and start the container (published on 127.0.0.1:8005)
docker compose up -d --build      # or: make up

# 2. Register it with Claude Code
claude mcp add --transport http aws-documentation http://127.0.0.1:8005/mcp
#    ...or with GitHub Copilot CLI (then check with `copilot mcp list`)
copilot mcp add --transport http --timeout 120000 aws-documentation http://127.0.0.1:8005/mcp
```

`mcp_config_http.json` is the equivalent client configuration for other MCP clients. To run it
per session over stdio instead (no long-running container), build the image (`make docker-build`)
and use `mcp_config_stdio.json` (`docker run -i --rm -e MCP_TRANSPORT=stdio aws-docs-mcp`).

If host port 8005 is taken, set `AWS_DOCS_MCP_PORT` in `.env` (read by compose for
interpolation) and use that port in the client URL. Ports 8000-8004 are used by the
Bitbucket, Jira, Confluence and Grafana servers of the shared compose stack.

With `AWS_DOCS_LOG_PATH` set (the compose default), structured logs go to
`/var/log/aws-docs-mcp/server.log` in the `aws_docs_logs` volume, at the
`FASTMCP_LOG_LEVEL` level (compose default `ERROR`, as in the upstream config; use `INFO` to log
every tool call with its duration):

```bash
docker compose exec aws-docs-mcp-1 tail -f /var/log/aws-docs-mcp/server.log
```

Other targets: `make down`, `make logs`, `make docker-build`, `make check` (ruff + mypy + pytest).

## Configuration

| Variable | Default | Description |
|---|---|---|
| `AWS_DOCUMENTATION_PARTITION` | `aws` | `aws` or `aws-cn` (selects the tool set and allowed domains) |
| `MCP_USER_AGENT` | Chrome UA | Browser User-Agent sent to the docs site (`ModelContextProtocol/<version> (AWS Documentation Server)` is appended) |
| `FASTMCP_LOG_LEVEL` | `INFO` (image: `ERROR`) | Log level |
| `AWS_DOCS_HTTP_TIMEOUT` | `30` | Per-request timeout in seconds |
| `AWS_DOCS_CA_BUNDLE` | — | PEM bundle used instead of the built-in (certifi) trust store, e.g. a host bundle that trusts a corporate TLS-intercepting proxy |
| `AWS_DOCS_LOG_PATH` | — | Structured JSON log file (set by compose to a volume) |
| `AWS_DOCS_MCP_PORT` | `8005` | Host port for compose (always bound to `127.0.0.1`) |
| `HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY` | — | Outbound proxy, honoured by httpx |
| `MCP_TRANSPORT` | `stdio` (image: `http`) | `stdio` or `http` |
| `MCP_HTTP_HOST` / `MCP_HTTP_PORT` | `127.0.0.1:8000` (image: `0.0.0.0:8000`) | HTTP bind address |

## Local development (without a container)

```bash
uv venv .venv && uv pip install -e ".[dev]"
source .venv/bin/activate
make check
make run-stdio            # or: make run-http  (127.0.0.1:8000)
```

## Security

- **Localhost only.** The MCP endpoint has no authentication. Compose publishes it on
  `127.0.0.1` only; do not publish the port beyond localhost.
- **Fixed destinations.** Pages are fetched only from `docs.aws.amazon.com` and
  `awsdocs-neuron.readthedocs-hosted.com` (or `docs.amazonaws.cn` for `aws-cn`); search and
  recommendations go to the AWS documentation APIs. Redirects leaving the allowlist are refused.
- **What leaves the machine:** search phrases and the `search_intent` text are sent to AWS (the
  tool description asks the model not to put PII in them), with a random per-process session id.
- No secrets: the image contains no configuration, runs as the non-root `mcp` user.

## Troubleshooting

**Works on the host, but tools fail in the container** (timeouts, DNS or TLS errors):

1. **VPN with an HTTP proxy:** set `HTTPS_PROXY` (and `NO_PROXY`) in `.env`.
2. **TLS-intercepting proxy:** uncomment the `AWS_DOCS_CA_BUNDLE` line and the CA volume in
   `docker-compose.yml` (mounts the host bundle `/etc/ssl/certs/ca-certificates.crt`).

**Container unhealthy / not starting:** `make logs`. Configuration errors (e.g. an unknown
partition or a missing CA bundle) are reported at startup.

## Podman

Rootless Podman works as `docker`: the Dockerfile uses fully qualified image names and the
healthcheck uses Python rather than curl, as one `CMD-SHELL` string because Podman splits
exec-form arguments on spaces.

## Image

Multi-stage build on `python:3.12-slim-trixie` (pinned by digest), dependencies installed
exactly from `uv.lock`, runs as the non-root `mcp` user. CI (`.github/workflows/docker-image.yml`)
runs `make check` and publishes `ghcr.io/<owner>/aws-docs-mcp` on `main` and `v*` tags.

## License

Apache-2.0, as the upstream project it is derived from. See `LICENSE` and `NOTICE`.
