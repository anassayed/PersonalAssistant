"""Offline checks for the model-driven tool boundary."""

from argparse import Namespace
from datetime import date, datetime, time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import httpx
from ollama import ChatResponse

from agent_loop import MAX_CALLS, MAX_ROUNDS, NoArguments, ReadTool, gather_with_tools
from jira_backlog import BacklogIssue
from local_notes import Note
from meeting_worker import build_brief, validate_brief
from workday_demo import PREP, ZONE, DemoUnavailable, run_agent_demo


def reply(*calls):
    return ChatResponse(
        model="fixture", done=True, message={
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"function": {"name": name, "arguments": arguments}} for name, arguments in calls
            ],
        },
    )


class AgentLoopTest(unittest.TestCase):
    def test_worker_only_cites_notes_it_received(self):
        note = Note(id="checklist", title="Review", text="Outline the decision.")
        result = build_brief("Design review", {"subject": "Fixture"}, [note], lambda *_:
            '{"prep_tasks":["Outline the decision."],"open_questions":[],"note_ids":["checklist"]}')
        self.assertEqual(result.note_ids, ["checklist"])
        with self.assertRaisesRegex(ValueError, "unavailable or repeated note"):
            build_brief("Design review", None, [note], lambda *_:
                '{"prep_tasks":["Outline the decision."],"open_questions":[],"note_ids":["invented"]}')

    def test_worker_email_excerpt_must_be_from_the_input(self):
        reply = (
            '{"prep_tasks":["Review the timeout."],"open_questions":[],"note_ids":[],'
            '"email_excerpt":"Review the timeout."}'
        )
        self.assertEqual(validate_brief(reply, set(), "Review the timeout. Thanks.").email_excerpt,
                         "Review the timeout.")
        with self.assertRaisesRegex(ValueError, "quote"):
            validate_brief(reply, set(), "A different message.")

    def test_model_can_skip_an_unneeded_source(self):
        calls = []
        answers = iter([reply(("calendar", {})), reply()])
        result = gather_with_tools([], {
            "calendar": ReadTool("Schedule", NoArguments, lambda: calls.append("calendar")),
            "mail": ReadTool("Inbox", NoArguments, lambda: calls.append("mail")),
        }, lambda _messages, _schemas: next(answers))
        self.assertEqual(calls, ["calendar"])
        self.assertEqual(result["rounds"], 2)

    def test_invalid_duplicate_and_over_budget_calls_cannot_execute(self):
        calls = []
        responses = iter([
            reply(("calendar", {"wrong": 1}), ("unknown", {}), ("calendar", {})),
            reply(("calendar", {}), ("mail", {})),
        ])
        result = gather_with_tools([], {
            "calendar": ReadTool("Schedule", NoArguments, lambda: calls.append("calendar")),
            "mail": ReadTool("Inbox", NoArguments, lambda: calls.append("mail")),
        }, lambda _messages, _schemas: next(responses))
        self.assertEqual(calls, ["calendar"])
        self.assertEqual(result["calls"], MAX_CALLS)

    def test_models_requesting_tools_forever_stop(self):
        result = gather_with_tools([], {}, lambda *_: reply(("unknown", {})))
        self.assertEqual(result["rounds"], MAX_ROUNDS)
        self.assertEqual(result["calls"], MAX_ROUNDS)

    def test_tool_failure_is_returned_as_data(self):
        def unavailable():
            raise ValueError("Raw source text should stay private.")

        def model(messages, _schemas):
            if not messages:
                return reply(("calendar", {}))
            self.assertIn("could not provide", messages[-1]["content"])
            self.assertNotIn("Raw source text", messages[-1]["content"])
            return reply()

        gather_with_tools([], {"calendar": ReadTool("Schedule", NoArguments, unavailable)}, model)

    def test_verified_slots_and_explicit_prep_request(self):
        day = date(2099, 1, 5)
        args = Namespace(
            date=day, seed_date=day, meeting="[Seed] Design review", subject="Fixture", model="fixture",
            request="Prepare for the design review and plan the backlog.", day_task=False,
            jira_minutes=None, urgent_minutes=None, prep_minutes=30, from_time=time(9), save_plan="fixture",
        )
        events = [{
            "id": "review", "title": args.meeting, "busy": True, "link": None,
            "start": datetime.combine(day, time(10), ZONE),
            "end": datetime.combine(day, time(11), ZONE),
        }]
        issues = [BacklogIssue(
            key="KAN-8", title="Handoff", priority="High", due_date=day, minutes=None,
            estimate_source=None, url="https://example.atlassian.net/browse/KAN-8",
        )]
        responses = [
            reply(("list_jira_backlog", {}), ("check_calendar", {}), ("delegate_meeting_prep", {})), reply(),
            SimpleNamespace(message=SimpleNamespace(content=(
                '{"issue_keys":["KAN-8"],"include_prep":false,"start_in_afternoon":false}'
            ))),
        ]
        with httpx.Client() as client, patch("workday_demo.read_events", return_value=events), patch(
            "workday_demo.read_seed_backlog", return_value=issues
        ), patch("workday_demo.read_mail", side_effect=DemoUnavailable("Missing test mail.")), patch(
            "workday_demo.chat", side_effect=responses
        ), patch("workday_demo.save_plan") as save:
            self.assertEqual(run_agent_demo(client, "fixture", args, ("fixture", "fixture"), notes=None), 0)
        plan = save.call_args.args[1]
        self.assertEqual(plan.schedule[PREP][0], datetime.combine(day, time(9), ZONE))
        self.assertIsNone(plan.schedule["KAN-8"])

    def test_proposal_cannot_schedule_an_unread_issue(self):
        args = Namespace(
            date=date(2099, 1, 5), seed_date=None, model="fixture",
            request="Plan KAN-8.", meeting="Review", subject="Fixture", save_plan=None,
        )
        responses = [reply(), SimpleNamespace(message=SimpleNamespace(content=(
            '{"issue_keys":["KAN-8"],"include_prep":false,"start_in_afternoon":false}'
        )))]
        with httpx.Client() as client, patch("workday_demo.chat", side_effect=responses) as chat:
            with self.assertRaisesRegex(DemoUnavailable, "unverified Jira issue keys"):
                run_agent_demo(client, "fixture", args, ("fixture", "fixture"), notes=None)
            tools = chat.call_args_list[0].kwargs["tools"]
            self.assertEqual(
                {tool["function"]["name"] for tool in tools}, {"check_calendar", "get_jira_issue"},
            )
