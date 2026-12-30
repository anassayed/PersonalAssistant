"""Verify Calendar writes with a simulated Google endpoint."""

from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx

from calendar_apply import apply_calendar_review
from plan_checkpoints import (
    ReviewError,
    SavedPlan,
    approved_calendar_application,
    decide_calendar_review,
    preview_calendar,
    save_plan,
)


class CalendarApplyTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "plans.sqlite"
        self.calendar_id = "fixture@example.com"
        self.start = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=1)
        self.end = self.start + timedelta(minutes=30)
        self.plan = SavedPlan(
            version=1, day=date.today() + timedelta(days=1), from_time=None, review_event_id=None,
            durations={"Prep": 30}, schedule={"Prep": (self.start, self.end)}, source_refs={},
        )
        save_plan("example", self.plan, path=self.path)
        self.review = preview_calendar("example", calendar_id=self.calendar_id, path=self.path)
        self.results = {}
        self.posts = []
        self.conflict = False
        self.client = self.enterContext(httpx.Client(transport=httpx.MockTransport(self.handle)))
        self.enterContext(patch(
            "calendar_apply.approved_calendar_application",
            side_effect=lambda plan_id, review_id: approved_calendar_application(
                plan_id, review_id, path=self.path,
            ),
        ))

    def handle(self, request):
        self.assertIn("/calendars/fixture@example.com/events", request.url.path)
        if request.method == "POST":
            data = json.loads(request.content)
            self.assertEqual(request.url.params["sendUpdates"], "none")
            self.assertNotIn("attendees", data)
            self.posts.append(data)
            self.results[data["id"]] = {**data, "status": "confirmed"}
            return httpx.Response(200, json=self.results[data["id"]])
        key = request.url.path.rsplit("/", 1)[-1]
        if key == "events":
            self.assertEqual(request.url.params["timeMin"], self.start.isoformat())
            self.assertEqual(request.url.params["timeMax"], self.end.isoformat())
            return httpx.Response(200, json={"items": [{"status": "confirmed"}] if self.conflict else []})
        if key in self.results:
            return httpx.Response(200, json=self.results[key])
        return httpx.Response(404)

    def approve(self):
        decide_calendar_review("example", self.review.id, "approved", path=self.path)

    def apply(self):
        return apply_calendar_review(self.client, "synthetic", "example", self.review.id)

    def test_apply_and_retry_uses_the_same_event(self):
        self.approve()
        self.assertEqual(self.apply(), 0)
        self.assertEqual(self.apply(), 0)
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(self.posts[0]["summary"], "Prep")
        self.assertEqual(
            preview_calendar("example", path=self.path).applied_event_ids, [self.posts[0]["id"]]
        )

    def test_pending_review_cannot_write(self):
        with self.assertRaisesRegex(ReviewError, "Only the exact approved review"):
            self.apply()
        self.assertEqual(self.posts, [])

    def test_new_conflict_prevents_insert(self):
        self.approve()
        self.conflict = True
        with self.assertRaisesRegex(ReviewError, "availability changed"):
            self.apply()
        self.assertEqual(self.posts, [])

    def test_missing_previously_applied_event_is_not_recreated(self):
        self.approve()
        self.apply()
        self.results.clear()
        with self.assertRaisesRegex(ReviewError, "previously applied event is missing"):
            self.apply()
        self.assertEqual(len(self.posts), 1)
