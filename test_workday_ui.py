"""Exercise UI API boundaries without contacting external services."""

from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import plan_checkpoints as checkpoints
from workday_ui import app


class WorkdayUITest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        db = root / "plans.sqlite"
        credentials = root / "client.json"
        credentials.write_text("{}")
        self.enterContext(patch.object(app.state, "client_file", str(credentials)))
        for name in (
            "list_plan_ids", "load_plan_review", "preview_calendar",
            "decide_calendar_review", "approved_calendar_application",
        ):
            original = getattr(checkpoints, name)
            self.enterContext(patch(
                f"workday_ui.{name}", side_effect=lambda *a, fn=original, **kw: fn(*a, **kw, path=db),
            ))
        self.start_job = self.enterContext(patch("workday_ui._start_job", return_value={"job_id": "fixture"}))
        when = datetime(2099, 1, 1, 9, tzinfo=timezone.utc)
        plan = checkpoints.SavedPlan(
            version=1, day=date(2099, 1, 1), from_time=None, review_event_id=None,
            durations={"Prep": 30}, schedule={"Prep": (when, when.replace(minute=30))}, source_refs={},
        )
        checkpoints.save_plan("fixture", plan, path=db)
        self.client = self.enterContext(TestClient(app, base_url="http://127.0.0.1:8765"))
        self.headers = {"Origin": "http://127.0.0.1:8765", "X-Workday-Request": "1"}

    def post(self, path, payload):
        return self.client.post(path, json=payload, headers=self.headers)

    def test_page_and_plan_detail(self):
        page = self.client.get("/")
        self.assertIn("Workday Planner", page.text)
        self.assertIn("frame-ancestors 'none'", page.headers["Content-Security-Policy"])
        self.assertEqual(self.client.get("/api/plans").json(), ["fixture"])
        self.assertEqual(self.client.get("/api/plans/fixture").json()["plan"]["version"], 1)
        self.assertNotIn("client.json", self.client.get("/api/settings").text)

    def test_cross_origin_posts_are_rejected(self):
        response = self.client.post(
            "/api/plans/fixture/preview", json={"calendar_id": "fixture@example.com"},
            headers={**self.headers, "Origin": "https://example.com"},
        )
        self.assertEqual(response.status_code, 403)

    def test_workflow_dispatches_save_and_revise(self):
        response = self.post("/api/plans", {
            "id": "new-plan", "day": "2099-01-01", "request": "Prepare for the review.",
            "prep_minutes": 30, "use_example_notes": True, "agent_loop": True,
        })
        self.assertEqual(response.status_code, 202)
        command = self.start_job.call_args.args[0]
        self.assertIn("--save-plan", command)
        self.assertIn("notes.example.json", command)
        self.assertIn("--agent-loop", command)
        response = self.post("/api/plans/fixture/revise", {"jira_minutes": 45})
        self.assertEqual(response.status_code, 202)
        self.assertIn("--resume-plan", self.start_job.call_args.args[0])

    def test_approval_and_apply_are_separate_commands(self):
        review = self.post("/api/plans/fixture/preview", {"calendar_id": "fixture@example.com"}).json()
        review_id = {"review_id": review["id"]}
        self.assertEqual(self.post("/api/plans/fixture/apply", review_id).status_code, 409)
        self.start_job.assert_not_called()
        approved = self.post("/api/plans/fixture/decision", {**review_id, "decision": "approved"})
        self.assertEqual(approved.json()["status"], "approved")
        self.start_job.assert_not_called()
        self.assertEqual(self.post("/api/plans/fixture/apply", review_id).status_code, 202)
        self.assertEqual(
            self.start_job.call_args.args[0][:4], ["calendar_review.py", "apply", "fixture", review["id"]]
        )
