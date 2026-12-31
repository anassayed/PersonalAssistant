"""Discover and call a Jira MCP tool using a local child process."""

import argparse
import asyncio
from datetime import timedelta
import os
from pathlib import Path
import sys

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.exceptions import McpError

from jira_backlog import BacklogIssue, read_backlog_issue


TOOL_NAME = "get_jira_issue"
SERVER_SCRIPT = Path(__file__).resolve().with_name("jira_mcp_server.py")


async def lookup_issue(issue_key: str, auth: tuple[str, str]) -> BacklogIssue:
    parameters = StdioServerParameters(
        command=sys.executable,
        args=[str(SERVER_SCRIPT)],
        env={"JIRA_EMAIL": auth[0], "JIRA_API_TOKEN": auth[1]},
    )
    async with asyncio.timeout(30), stdio_client(parameters) as (read, write):
        async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=20)) as session:
            await session.initialize()
            tools = await session.list_tools()
            if not any(tool.name == TOOL_NAME for tool in tools.tools):
                raise RuntimeError("The Jira MCP server did not advertise the issue lookup.")
            result = await session.call_tool(TOOL_NAME, {"issue_key": issue_key})
            if result.isError or result.structuredContent is None:
                raise RuntimeError("The Jira MCP tool could not read the requested issue.")
            issue = BacklogIssue.model_validate(result.structuredContent)
            if issue.key != issue_key:
                raise RuntimeError("The Jira MCP tool returned a different issue key.")
            return issue


def read_issue_via_mcp(issue_key: str, auth: tuple[str, str]) -> BacklogIssue:
    try:
        return asyncio.run(lookup_issue(issue_key, auth))
    except (McpError, ExceptionGroup, OSError, RuntimeError, ValueError):
        raise RuntimeError("The read-only Jira MCP lookup did not complete.") from None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--issue", default="KAN-8")
    parser.add_argument("--compare-direct", action="store_true")
    args = parser.parse_args()
    email, token = os.environ.get("JIRA_EMAIL"), os.environ.get("JIRA_API_TOKEN")
    if not email or not token:
        parser.error("Load JIRA_EMAIL and JIRA_API_TOKEN from your local .env.")
    try:
        issue = read_issue_via_mcp(args.issue, (email, token))
        print(f"MCP read {issue.key} · {issue.minutes if issue.minutes is not None else 'missing estimate'}")
        print(f"Source: {issue.url}")
        if args.compare_direct:
            with httpx.Client(timeout=15, trust_env=False) as client:
                direct = read_backlog_issue(client, (email, token), args.issue)
            if direct != issue:
                raise RuntimeError("The direct and MCP Jira results differ.")
            print("Direct and MCP Jira results match.")
        return 0
    except (RuntimeError, httpx.HTTPError, ValueError) as error:
        print(str(error) if isinstance(error, RuntimeError) else "Could not complete the direct Jira comparison.",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
