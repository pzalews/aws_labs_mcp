from __future__ import annotations

from fastmcp import FastMCP
from fastmcp.prompts import Message


def register_prompts(mcp: FastMCP, partition: str) -> None:
    @mcp.prompt
    def answer_from_aws_docs(question: str) -> list[Message]:
        """Answer an AWS question from the official documentation, citing the pages used."""
        if partition == "aws-cn":
            steps = (
                "1. Call `get_available_services` to check the service exists in AWS China and "
                "find its documentation URL\n"
                "2. Call `read_documentation` on that URL (page with `start_index` if truncated) "
                "to read the China-specific differences and follow the relevant links\n"
            )
        else:
            steps = (
                "1. Call `search_documentation` with specific technical terms (service names, "
                "API names) and a short, PII-free `search_intent`\n"
                "2. For the best results, call `read_sections` with the result's "
                "`recommended_sections`, or `read_documentation` for the whole page\n"
                "3. For large tables (quotas, limits, supported models) use `search_table`\n"
                "4. If results are thin, call `recommend` on the best page found\n"
            )
        return [
            Message(
                f"Answer this question using the AWS documentation:\n\n{question}\n\n"
                f"**Steps:**\n{steps}\n"
                "Answer concisely, quote exact values (limits, defaults, ARNs formats) as "
                "documented, and cite every documentation URL you relied on."
            )
        ]
