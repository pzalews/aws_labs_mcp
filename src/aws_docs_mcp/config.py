"""Configuration for the AWS Docs MCP server.

Reads AWS_DOCUMENTATION_PARTITION, MCP_USER_AGENT, FASTMCP_LOG_LEVEL (the variables the upstream
awslabs server uses), AWS_DOCS_* and MCP_* from the environment or a .env file.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Same default as upstream: the docs site serves some pages differently to non-browser agents.
DEFAULT_BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36"
)

Partition = Literal["aws", "aws-cn"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Upstream-compatible variables
    aws_documentation_partition: Partition = "aws"
    mcp_user_agent: str = DEFAULT_BROWSER_USER_AGENT
    fastmcp_log_level: str = "INFO"

    # Behaviour
    aws_docs_http_timeout: float = Field(default=30, gt=0)
    aws_docs_ca_bundle: str | None = None  # PEM bundle (e.g. corporate root) instead of certifi
    aws_docs_log_path: str | None = None

    # Transport
    mcp_transport: Literal["stdio", "http"] = "stdio"
    mcp_http_host: str = "127.0.0.1"
    mcp_http_port: int = Field(default=8000, gt=0, le=65535)

    @field_validator("aws_documentation_partition", mode="before")
    @classmethod
    def normalize_partition(cls, v: Any) -> Any:
        return v.strip().lower() if isinstance(v, str) else v

    @field_validator("mcp_user_agent")
    @classmethod
    def non_empty_user_agent(cls, v: str) -> str:
        v = v.strip()
        return v or DEFAULT_BROWSER_USER_AGENT

    @field_validator("fastmcp_log_level")
    @classmethod
    def valid_log_level(cls, v: str) -> str:
        v = v.strip().upper()
        if v not in logging.getLevelNamesMapping():
            raise ValueError(f"FASTMCP_LOG_LEVEL must be a logging level name, got: {v!r}")
        return v

    @field_validator("aws_docs_ca_bundle")
    @classmethod
    def ca_bundle_exists(cls, v: str | None) -> str | None:
        if v and not Path(v).is_file():
            raise ValueError(f"AWS_DOCS_CA_BUNDLE file not found: {v!r}")
        return v or None

    def redacted(self) -> dict[str, object]:
        """Effective configuration (there are no secrets; same shape as the other servers)."""
        return {
            "partition": self.aws_documentation_partition,
            "user_agent": self.mcp_user_agent,
            "log_level": self.fastmcp_log_level,
            "http_timeout": self.aws_docs_http_timeout,
            "ca_bundle": self.aws_docs_ca_bundle,
            "transport": self.mcp_transport,
            "http_host": self.mcp_http_host,
            "http_port": self.mcp_http_port,
        }
