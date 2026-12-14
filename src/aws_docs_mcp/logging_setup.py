"""Structured logging setup using structlog."""

from __future__ import annotations

import logging
import sys
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import structlog


def configure_logging(
    log_path: str | None = None, json_logs: bool = False, level: str = "INFO"
) -> None:
    shared: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
    ]

    renderer: Any
    if json_logs or log_path:
        renderer = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer(colors=sys.stderr.isatty())

    structlog.configure(
        processors=shared + [structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            renderer,
        ],
    )

    handler: logging.Handler
    if log_path:
        handler = logging.FileHandler(log_path)
    else:
        handler = logging.StreamHandler(sys.stderr)

    handler.setFormatter(formatter)
    root = logging.getLogger()
    for old in [h for h in root.handlers if getattr(h, "_aws_docs_mcp", False)]:
        root.removeHandler(old)  # lifespan may run more than once per process (tests)
    setattr(handler, "_aws_docs_mcp", True)  # noqa: B010
    root.addHandler(handler)
    root.setLevel(level)
    # httpx logs every request (with the session id) at INFO; tool logs already carry the URL.
    logging.getLogger("httpx").setLevel(max(logging.WARNING, root.level))


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)  # type: ignore[no-any-return]


@asynccontextmanager
async def log_tool_call(
    tool_name: str,
    url: str | None = None,
) -> AsyncIterator[None]:
    """Async context manager that binds tool/url to structlog context and logs duration."""
    structlog.contextvars.clear_contextvars()
    ctx_vars: dict[str, str] = {"tool": tool_name}
    if url:
        ctx_vars["url"] = url
    structlog.contextvars.bind_contextvars(**ctx_vars)
    log = get_logger(tool_name)
    start = time.monotonic()
    log.debug("tool.start")
    try:
        yield
        log.info("tool.success", duration_ms=round((time.monotonic() - start) * 1000))
    except Exception as exc:
        log.warning(
            "tool.error",
            duration_ms=round((time.monotonic() - start) * 1000),
            error=str(exc),
            error_type=type(exc).__name__,
        )
        raise
