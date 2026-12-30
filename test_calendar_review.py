"""Regression checks for the exact-plan approval boundary."""

from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from plan_checkpoints import (
    ReviewError,
    SavedPlan,
    decide_calendar_review,
    preview_calendar,
    save_plan,
)


class CalendarReviewTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory) / "plans.sqlite"
        self.start = datetime.fromisoformat("2026-12-30T10:30:00+05:30")
        self.end = datetime.fromisoformat("2026-12-30T11:00:00+05:30")
        self.plan = SavedPlan(
            version=1,
            day=date(2026, 12, 30),
            from_time=None,
            review_event_id=None,
            durations={"Design review prep": 30, "KAN-2": None},
            schedule={"Design review prep": (self.start, self.end), "KAN-2": None},
            source_refs={},
        )
        save_plan("example", self.plan, path=self.path)

    def preview(self):
        return preview_calendar("example", path=self.path)

    def decide(self, review_id, decision):
        return decide_calendar_review("example", review_id, decision, path=self.path)

    def test_preview_only_contains_scheduled_additions(self):
        review = self.preview()
        self.assertEqual(review.status, "pending")
        self.assertEqual(len(review.additions), 1)
        addition = review.additions[0]
        self.assertEqual((addition.calendar, addition.title), ("primary", "Design review prep"))
        self.assertEqual((addition.start, addition.end), (self.start, self.end))
        self.assertEqual(self.preview(), review)

    def test_approval_requires_the_review_id_and_survives_reopening(self):
        review = self.preview()
        with self.assertRaisesRegex(ReviewError, "stale or unknown"):
            self.decide(uuid4(), "approved")
        approved = self.decide(review.id, "approved")
        self.assertEqual(approved.status, "approved")
        self.assertEqual(approved.additions, review.additions)
        self.assertEqual(self.preview(), approved)
        self.assertEqual(self.decide(review.id, "approved"), approved)

    def test_rejection_cannot_be_turned_into_approval(self):
        review = self.preview()
        self.assertEqual(self.decide(review.id, "rejected").status, "rejected")
        with self.assertRaisesRegex(ReviewError, "already rejected"):
            self.decide(review.id, "approved")

    def test_revision_invalidates_previous_approval(self):
        old = self.preview()
        self.decide(old.id, "approved")
        save_plan("example", self.plan.model_copy(update={"version": 2}), path=self.path)
        with self.assertRaisesRegex(ReviewError, "stale or unknown"):
            self.decide(old.id, "approved")
        new = self.preview()
        self.assertEqual((new.plan_version, new.status), (2, "pending"))
        self.assertNotEqual(new.id, old.id)

    def test_no_preview_for_an_empty_schedule(self):
        save_plan(
            "example", self.plan.model_copy(update={"version": 2, "schedule": {"KAN-2": None}}),
            path=self.path,
        )
        with self.assertRaisesRegex(ReviewError, "no scheduled blocks"):
            self.preview()
