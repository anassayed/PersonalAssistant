"""Test the busy-day seed without writing to Jira or Google Calendar."""

from argparse import Namespace
from base64 import b64encode
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx

from calendar_apply import apply_calendar_review
from plan_checkpoints import (
    ReviewError, approved_calendar_application, decide_calendar_review, preview_calendar, save_plan,
)
from seed_workday import EVENTS, ISSUES, SeedError, approval_code, seed_jira, seed_plan


class SeedWorkdayTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory()))
        self.day = date(2099, 1, 5)
        self.args = Namespace(date=self.day, site="fixture.atlassian.net", project="KAN", issue_type="Task")

    def test_fixture_has_pressure_and_two_overlaps(self):
        plan = seed_plan(self.day)
        self.assertTrue(plan.seed_fixture)
        self.assertEqual(len(plan.schedule), len(EVENTS))
        windows = list(plan.schedule.values())
        self.assertEqual(sum(left[1] > right[0] for left, right in zip(windows, windows[1:])), 2)
        self.assertEqual(sum(issue.minutes is None for issue in ISSUES), 2)

    def test_jira_retry_without_search_indexing(self):
        posted = []

        def handler(request):
            path = request.url.path
            if path.endswith("tenant_info"):
                return httpx.Response(200, json={"cloudId": "0ba45601-dfe7-46f2-b29b-2207db918d1c"})
            token = "writer" if request.method == "POST" else "reader"
            expected_header = b64encode(f"fixture:{token}".encode()).decode()
            self.assertEqual(request.headers["Authorization"], f"Basic {expected_header}")
            if path.endswith("issuetypes"):
                return httpx.Response(200, json={"issueTypes": [{"name": "Task", "id": "10001"}]})
            if path.endswith("issuetypes/10001"):
                return httpx.Response(200, json={"fields": [
                    {"fieldId": name} for name in ("labels", "description", "timetracking", "duedate")
                ]})
            if path.endswith("search/jql"):
                return httpx.Response(200, json={"issues": []})
            self.assertEqual(request.method, "POST")
            fields = json.loads(request.content)["fields"]
            self.assertEqual(fields["project"], {"key": "KAN"})
            posted.append(fields)
            return httpx.Response(201, json={"key": f"KAN-{len(posted)}"})

        code = approval_code(self.day, self.args.site, self.args.project, self.args.issue_type)
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            for _ in range(2):
                seed_jira(
                    client, self.args, ("fixture", "writer"), code,
                    read_auth=("fixture", "reader"), journal=self.path / "seed.sqlite",
                )
        self.assertEqual(len(posted), len(ISSUES))
        self.assertEqual(posted[0]["timetracking"], {"originalEstimate": "50m"})
        self.assertNotIn("timetracking", posted[7])

    def test_jira_does_not_repeat_an_unconfirmed_create(self):
        attempts = []

        def handler(request):
            if request.method == "GET":
                return httpx.Response(200, json={"issues": []})
            attempts.append(request)
            raise httpx.ReadTimeout("simulated missing response", request=request)

        with patch("seed_workday.jira_api_base", return_value="https://api.atlassian.com"), patch(
            "seed_workday.jira_payloads", return_value=[("synthetic-label", {"summary": "Synthetic"})]
        ), httpx.Client(transport=httpx.MockTransport(handler)) as client:
            journal = self.path / "seed.sqlite"
            with self.assertRaises(httpx.ReadTimeout):
                seed_jira(client, self.args, ("fixture", "fixture"), "fixture", journal=journal)
            with self.assertRaisesRegex(SeedError, "unconfirmed"):
                seed_jira(client, self.args, ("fixture", "fixture"), "fixture", journal=journal)
        self.assertEqual(len(attempts), 1)

    def test_calendar_allows_only_approved_fixture_overlaps(self):
        path = self.path / "plans.sqlite"
        plan = seed_plan(self.day)
        subset = {title: plan.schedule[title] for title in list(plan.schedule)[1:3]}
        save_plan("seed", plan.model_copy(update={"schedule": subset}), path=path)
        save_plan("normal", plan.model_copy(update={"schedule": subset, "seed_fixture": False}), path=path)
        remote = {}
        posts = 0
        blocked_by_unrelated = False

        def handler(request):
            nonlocal posts
            if request.method == "POST":
                posts += 1
                if posts == 2:
                    raise httpx.ReadTimeout("simulated interrupted batch", request=request)
                event = json.loads(request.content)
                remote[event["id"]] = event
                return httpx.Response(200, json=event)
            key = request.url.path.rsplit("/", 1)[-1]
            if key == "events":
                items = [{"id": item} for item in remote]
                if blocked_by_unrelated:
                    items.append({"id": "unrelated"})
                return httpx.Response(200, json={"items": items})
            return httpx.Response(200, json=remote[key]) if key in remote else httpx.Response(404)

        def approve(plan_id):
            review = preview_calendar(plan_id, calendar_id="test@example.com", path=path)
            return decide_calendar_review(plan_id, review.id, "approved", path=path)

        with patch("calendar_apply.approved_calendar_application", side_effect=lambda p, r:
                   approved_calendar_application(p, r, path=path)), httpx.Client(
            transport=httpx.MockTransport(handler)
        ) as client:
            with self.assertRaisesRegex(ReviewError, "overlapping additions"):
                apply_calendar_review(client, "test", "normal", approve("normal").id)
            seeded = approve("seed")
            with self.assertRaises(httpx.ReadTimeout):
                apply_calendar_review(client, "test", "seed", seeded.id)
            blocked_by_unrelated = True
            with self.assertRaisesRegex(ReviewError, "availability changed"):
                apply_calendar_review(client, "test", "seed", seeded.id)
            blocked_by_unrelated = False
            self.assertEqual(apply_calendar_review(client, "test", "seed", seeded.id), 0)
            self.assertEqual(apply_calendar_review(client, "test", "seed", seeded.id), 0)
        self.assertEqual(posts, 3)
        self.assertEqual(len(remote), 2)
