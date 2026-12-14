from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from aws_docs_mcp.config import DEFAULT_BROWSER_USER_AGENT, Settings


def test_defaults() -> None:
    s = Settings()
    assert s.aws_documentation_partition == "aws"
    assert s.mcp_user_agent == DEFAULT_BROWSER_USER_AGENT
    assert s.mcp_transport == "stdio"
    assert s.aws_docs_http_timeout == 30


def test_upstream_variables_read_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWS_DOCUMENTATION_PARTITION", " AWS-CN ")
    monkeypatch.setenv("MCP_USER_AGENT", "Mozilla/5.0 Test")
    monkeypatch.setenv("FASTMCP_LOG_LEVEL", "error")
    s = Settings()
    assert s.aws_documentation_partition == "aws-cn"
    assert s.mcp_user_agent == "Mozilla/5.0 Test"
    assert s.fastmcp_log_level == "ERROR"


def test_unknown_partition_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(aws_documentation_partition="aws-us-gov")  # type: ignore[arg-type]


def test_blank_user_agent_falls_back_to_default() -> None:
    assert Settings(mcp_user_agent="  ").mcp_user_agent == DEFAULT_BROWSER_USER_AGENT


def test_invalid_log_level_rejected() -> None:
    with pytest.raises(ValidationError, match="FASTMCP_LOG_LEVEL"):
        Settings(fastmcp_log_level="LOUD")


def test_ca_bundle_must_exist(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="AWS_DOCS_CA_BUNDLE"):
        Settings(aws_docs_ca_bundle=str(tmp_path / "missing.pem"))


def test_invalid_port_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(mcp_http_port=99999)


def test_invalid_transport_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(mcp_transport="grpc")  # type: ignore[arg-type]


def test_redacted_shape() -> None:
    d = Settings().redacted()
    assert d["partition"] == "aws"
    assert {"user_agent", "transport", "http_host", "http_port"} <= d.keys()
