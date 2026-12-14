from __future__ import annotations

from typing import Any

import pytest

from aws_docs_mcp.server import AWS_CN_INSTRUCTIONS, AWS_INSTRUCTIONS, create_server

AWS_TOOLS = {
    "read_documentation",
    "read_sections",
    "search_table",
    "search_documentation",
    "recommend",
}
AWS_CN_TOOLS = {"read_documentation", "get_available_services"}


async def test_aws_partition_tools() -> None:
    tools = await create_server("aws").list_tools()
    assert {t.name for t in tools} == AWS_TOOLS


async def test_aws_cn_partition_tools() -> None:
    mcp = create_server("aws-cn")
    tools = await mcp.list_tools()
    assert {t.name for t in tools} == AWS_CN_TOOLS
    assert mcp.instructions == AWS_CN_INSTRUCTIONS
    read = next(t for t in tools if t.name == "read_documentation")
    assert "docs.amazonaws.cn" in (read.description or "")


async def test_partition_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWS_DOCUMENTATION_PARTITION", "aws-cn")
    tools = await create_server().list_tools()
    assert {t.name for t in tools} == AWS_CN_TOOLS


async def test_all_tools_read_only() -> None:
    for partition in ("aws", "aws-cn"):
        for tool in await create_server(partition).list_tools():
            assert tool.annotations is not None
            assert tool.annotations.read_only_hint is True
            assert tool.annotations.open_world_hint is True


def _props(tool: Any) -> dict[str, Any]:
    props: dict[str, Any] = tool.to_mcp_tool().input_schema["properties"]
    return props


async def test_upstream_parameter_schema() -> None:
    mcp = create_server("aws")
    assert mcp.instructions == AWS_INSTRUCTIONS
    tools = {t.name: t for t in await mcp.list_tools()}
    read = _props(tools["read_documentation"])
    assert read["max_length"]["default"] == 5000
    assert read["start_index"]["default"] == 0
    search = _props(tools["search_documentation"])
    assert search["limit"]["maximum"] == 50
    assert {"search_phrase", "search_intent", "product_types", "guide_types"} <= search.keys()
    table = _props(tools["search_table"])
    assert table["max_rows"]["maximum"] == 100
    required = tools["search_table"].to_mcp_tool().input_schema["required"]
    assert set(required) == {"url", "query"}


async def test_resource_and_prompt_registered() -> None:
    mcp = create_server("aws")
    resources = await mcp.list_resources()
    assert "aws-docs://config/effective" in {str(r.uri) for r in resources}
    prompts = await mcp.list_prompts()
    assert "answer_from_aws_docs" in {p.name for p in prompts}
