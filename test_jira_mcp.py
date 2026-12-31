"""Verify local MCP discovery and the Jira read-only boundary."""

import asyncio
import sys
import unittest
from unittest.mock import patch

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp.exceptions import ToolError

from jira_backlog import BacklogIssue
from jira_mcp_client import SERVER_SCRIPT, TOOL_NAME
from jira_mcp_server import get_jira_issue


class JiraMCPTest(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_discovery_and_invalid_issue(self):
        parameters = StdioServerParameters(command=sys.executable, args=[str(SERVER_SCRIPT)])
        async with asyncio.timeout(15), stdio_client(parameters) as (reader, writer):
            async with ClientSession(reader, writer) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
                self.assertEqual([tool.name for tool in tools], [TOOL_NAME])
                self.assertTrue(tools[0].annotations.readOnlyHint)
                result = await session.call_tool(TOOL_NAME, {"issue_key": "OTHER-1"})
                self.assertTrue(result.isError)

    def test_server_uses_only_the_read_credential(self):
        issue = BacklogIssue(
            key="KAN-8", title="Handoff", priority="High", due_date=None, minutes=25,
            estimate_source="seed description", url="https://example.atlassian.net/browse/KAN-8",
        )
        with patch.dict("os.environ", {
            "JIRA_EMAIL": "fixture@example.com", "JIRA_API_TOKEN": "reader", "JIRA_SEED_API_TOKEN": "writer",
        }), patch("jira_mcp_server.read_backlog_issue", return_value=issue) as read:
            self.assertEqual(get_jira_issue("KAN-8"), issue)
            self.assertEqual(read.call_args.args[1:], (("fixture@example.com", "reader"), "KAN-8"))
            with self.assertRaises(ToolError):
                get_jira_issue("OTHER-8")
            read.assert_called_once()

    def test_jira_outage_is_a_read_error(self):
        request = httpx.Request("GET", "https://api.atlassian.com/fixture")
        error = httpx.HTTPStatusError("private response detail", request=request,
                                      response=httpx.Response(503, request=request))
        with patch.dict("os.environ", {"JIRA_EMAIL": "fixture@example.com", "JIRA_API_TOKEN": "reader"}), patch(
            "jira_mcp_server.read_backlog_issue", side_effect=error
        ):
            with self.assertRaisesRegex(ToolError, "^Jira read returned HTTP 503\\.$"):
                get_jira_issue("KAN-8")
