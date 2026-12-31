"""Expose the personal test project's single-issue read over MCP stdio."""

import os
import re

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations

from jira_backlog import BacklogIssue, read_backlog_issue


server = FastMCP("Workday Jira", log_level="WARNING")


@server.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=True))
def get_jira_issue(issue_key: str) -> BacklogIssue:
    """Read one KAN issue's title, priority, deadline, and estimate."""
    if not re.fullmatch(r"KAN-[1-9][0-9]{0,8}", issue_key):
        raise ToolError("Expected an issue key in the KAN project.")
    email = os.environ.get("JIRA_EMAIL")
    token = os.environ.get("JIRA_API_TOKEN")
    if not email or not token:
        raise ToolError("The Jira read credentials are unavailable.")
    try:
        with httpx.Client(timeout=8, trust_env=False) as client:
            return read_backlog_issue(client, (email, token), issue_key)
    except httpx.HTTPStatusError as error:
        raise ToolError(f"Jira read returned HTTP {error.response.status_code}.") from None
    except (httpx.RequestError, TypeError, ValueError, AttributeError, KeyError):
        raise ToolError("Jira could not provide a usable issue.") from None


if __name__ == "__main__":
    server.run(transport="stdio")
