"""Preview or provision one synthetic busy workday in personal test accounts."""

import argparse
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from zoneinfo import ZoneInfo

import httpx

from jira_smoke_test import jira_api_base
from plan_checkpoints import PlanConflict, ReviewError, SavedPlan, load_plan, preview_calendar, save_plan


SITE = "anassayed96actor.atlassian.net"
PROJECT = "KAN"
ZONE = ZoneInfo("Asia/Kolkata")
JOURNAL = Path(".workday/jira-seeds.sqlite")


@dataclass(frozen=True)
class Issue:
    slug: str
    title: str
    minutes: int | None
    priority: str
    due_in_days: int
    description: str


ISSUES = (
    Issue("checkout", "Triage checkout failures", 50, "Urgent", 0, "Collect reproduction details and decide whether to roll back the synthetic release."),
    Issue("review", "Prepare the architecture review", 45, "High", 0, "Summarize the timeout trade-offs and list two decisions the review needs."),
    Issue("incident", "Draft incident follow-up", 60, "High", 0, "Write the timeline and separate confirmed causes from open questions."),
    Issue("report", "Finish weekly delivery report", 45, "High", 0, "Update the three project milestones before the afternoon report check-in."),
    Issue("handoff", "Write the on-call handoff", 25, "High", 0, "Record the synthetic alerts and the next owner's action items."),
    Issue("metrics", "Check deployment metrics", 30, "Normal", 1, "Compare error rate and latency with the previous release."),
    Issue("docs", "Update rollback checklist", 40, "Normal", 1, "Add the validation checks agreed in the incident follow-up."),
    Issue("dependency", "Clarify partner API limits", None, "Normal", 1, "Effort is unknown until the partner replies. Confirm scope before scheduling."),
    Issue("customer", "Review customer workaround", 35, "Normal", 2, "Check whether the proposed workaround affects the checkout flow."),
    Issue("interview", "Practice a system design interview", 90, "Normal", 3, "Reserve an uninterrupted session for a timed practice problem."),
    Issue("backlog", "Clean up old dashboard cards", 30, "Low", 5, "Identify unused cards and write a cleanup proposal."),
    Issue("research", "Investigate a tracing library", None, "Low", 7, "Ask for an estimate after choosing a small comparison scope."),
)

EVENTS = (
    ("09:00", "09:20", "Morning planning"),
    ("09:40", "10:25", "Customer incident triage"),
    ("10:10", "10:40", "Engineering stand-up"),
    ("11:15", "11:45", "Partner dependency check-in"),
    ("12:15", "13:00", "Lunch"),
    ("13:30", "14:15", "Design review"),
    ("14:00", "14:30", "Delivery report check-in"),
    ("15:10", "16:00", "Incident follow-up"),
    ("16:25", "17:05", "On-call handoff"),
    ("17:20", "17:40", "End-of-day wrap-up"),
)

PRIORITY_NAMES = {
    "Urgent": ("highest", "critical", "blocker", "urgent"),
    "High": ("high", "major"),
    "Normal": ("medium", "normal"),
    "Low": ("low", "minor", "lowest"),
}


class SeedError(RuntimeError):
    """An incomplete or unsafe seed batch."""


def seed_plan(day: date) -> SavedPlan:
    schedule = {
        f"[Seed] {title}": (
            datetime.combine(day, time.fromisoformat(start), ZONE),
            datetime.combine(day, time.fromisoformat(end), ZONE),
        )
        for start, end, title in EVENTS
    }
    return SavedPlan(
        version=1, day=day, from_time=None, review_event_id=None,
        durations={title: int((end - start) / timedelta(minutes=1)) for title, (start, end) in schedule.items()},
        schedule=schedule, source_refs={}, seed_fixture=True,
    )


def approval_code(day: date, site: str, project: str, issue_type: str) -> str:
    batch = [day.isoformat(), site, project, issue_type, [asdict(issue) for issue in ISSUES]]
    return sha256(json.dumps(batch, sort_keys=True).encode()).hexdigest()[:16]


def display_batch(args, code: str) -> None:
    print(f"Jira · {args.site}/{args.project} · type {args.issue_type}")
    for issue in ISSUES:
        due = args.date + timedelta(days=issue.due_in_days)
        estimate = f"{issue.minutes} min" if issue.minutes is not None else "missing estimate"
        print(f"  [Seed] {issue.title} · {issue.priority} · {estimate} · due {due}")
        print(f"    {issue.description}")
    print(f"Jira approval code: {code}")
    print(f"\nCalendar · {args.date} IST · {args.calendar_id or 'target to be selected'}")
    previous_end = ""
    for start, end, title in EVENTS:
        overlap = " · intentional overlap" if start < previous_end else ""
        print(f"  {start}–{end} [Seed] {title}{overlap}")
        previous_end = max(previous_end, end)


def prepare_calendar(day: date, calendar_id: str) -> str:
    if day <= datetime.now(ZONE).date():
        raise SeedError("Choose a future date to prepare a full-day Calendar seed.")
    plan_id = f"seed-workday-{day.isoformat()}"
    plan = seed_plan(day)
    saved = load_plan(plan_id)
    if saved is None:
        save_plan(plan_id, plan)
    elif saved != plan:
        raise SeedError("An existing plan uses this seed ID with different contents.")
    review = preview_calendar(plan_id, calendar_id=calendar_id)
    print(f"Calendar seed preview · plan {plan_id} · {review.status}")
    print("This synthetic batch contains intentional overlaps.")
    for item in review.additions:
        print(f'  Add "{item.title}" to {item.calendar} from {item.start.isoformat()} to {item.end.isoformat()}')
    print(f"Review ID: {review.id}")
    print(f"Approve: uv run --locked python calendar_review.py approve {plan_id} {review.id}")
    print(f"Apply:   uv run --locked python calendar_review.py apply {plan_id} {review.id} --client /path/to/client.json")
    return plan_id


def read_create_metadata(client: httpx.Client, url: str, auth: tuple[str, str], key: str) -> list[dict]:
    items = []
    for _ in range(10):
        page = client.get(
            url, auth=auth, params={"startAt": len(items), "maxResults": 100},
        ).raise_for_status().json()
        entries = page[key]
        items.extend(entries)
        if len(items) >= page.get("total", len(items)):
            return items
        if not entries:
            break
    raise SeedError("Jira creation metadata exceeded the supported page limit.")


def jira_payloads(client: httpx.Client, base: str, auth: tuple[str, str], args, code: str):
    metadata = f"{base}/issue/createmeta/{args.project}/issuetypes"
    types = read_create_metadata(client, metadata, auth, "issueTypes")
    issue_type = next(
        (entry for entry in types
         if entry["name"].casefold() == args.issue_type.casefold() and not entry.get("subtask")),
        None,
    )
    if issue_type is None or not re.fullmatch(r"[0-9]+", issue_type["id"]):
        raise SeedError("The chosen issue type is unavailable for creation in this Jira project.")
    fields = {
        field["fieldId"]: field
        for field in read_create_metadata(client, f"{metadata}/{issue_type['id']}", auth, "fields")
    }
    if not {"labels", "description"} <= fields.keys():
        raise SeedError("Enable Labels and Description on the Jira create screen for this seed.")
    supported = {"project", "issuetype", "summary", "description", "labels", "priority", "duedate", "timetracking"}
    missing = [
        field["name"] for key, field in fields.items()
        if key not in supported and field.get("required") and not field.get("hasDefaultValue")
    ]
    if missing:
        raise SeedError(f"Unsupported required Jira fields: {', '.join(missing)}.")

    priorities = {
        choice["name"].casefold(): choice["id"]
        for choice in fields.get("priority", {}).get("allowedValues", [])
    }
    for issue in ISSUES:
        due = args.date + timedelta(days=issue.due_in_days)
        label = f"workday-seed-{code}-{issue.slug}"
        estimate = f"{issue.minutes} minutes" if issue.minutes is not None else "unknown"
        description = f"Synthetic test case. Priority: {issue.priority}. Due: {due}. Estimate: {estimate}. {issue.description}"
        data = {
            "project": {"key": args.project},
            "issuetype": {"id": issue_type["id"]},
            "summary": f"[Seed] {issue.title}",
            "labels": [f"workday-seed-{args.date.isoformat()}", label, f"seed-{issue.priority.lower()}"],
            "description": {"type": "doc", "version": 1, "content": [
                {"type": "paragraph", "content": [{"type": "text", "text": description}]}
            ]},
        }
        if "duedate" in fields:
            data["duedate"] = due.isoformat()
        if issue.minutes is not None and "timetracking" in fields:
            data["timetracking"] = {"originalEstimate": f"{issue.minutes}m"}
        priority_id = next((priorities[name] for name in PRIORITY_NAMES[issue.priority] if name in priorities), None)
        if priority_id is not None:
            data["priority"] = {"id": priority_id}
        yield label, data


def seed_jira(
    client: httpx.Client, args, auth: tuple[str, str], code: str, *,
    read_auth: tuple[str, str] | None = None, journal: Path = JOURNAL,
) -> None:
    base = jira_api_base(client, args.site)
    lookup_auth = read_auth or auth
    payloads = list(jira_payloads(client, base, lookup_auth, args, code))
    journal.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(journal)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS seed (label TEXT PRIMARY KEY, issue_key TEXT)")
        db.commit()
        for label, fields in payloads:
            found = client.get(
                f"{base}/search/jql", auth=lookup_auth, params={
                    "jql": f'project = "{args.project}" AND labels = "{label}"',
                    "maxResults": 2, "fields": "labels",
                },
            ).raise_for_status().json()["issues"]
            if len(found) > 1:
                raise SeedError(f"Multiple Jira issues already use seed label {label}.")
            if found:
                with db:
                    db.execute("INSERT OR REPLACE INTO seed VALUES (?, ?)", (label, found[0]["key"]))
                print(f"Already in Jira: {found[0]['key']} {fields['summary']}")
                continue

            with db:
                claimed = db.execute("INSERT OR IGNORE INTO seed VALUES (?, NULL)", (label,)).rowcount
                entry = db.execute("SELECT issue_key FROM seed WHERE label = ?", (label,)).fetchone()
            if not claimed:
                if entry[0] is None:
                    raise SeedError(f"An earlier create for {label} is unconfirmed. Check Jira before retrying.")
                print(f"Previously recorded: {entry[0]} {fields['summary']}")
                continue

            response = client.post(f"{base}/issue", auth=auth, json={"fields": fields})
            if response.status_code in {400, 401, 403, 404, 422}:
                with db:
                    db.execute("DELETE FROM seed WHERE label = ? AND issue_key IS NULL", (label,))
            response.raise_for_status()
            issue_key = response.json()["key"]
            with db:
                db.execute("UPDATE seed SET issue_key = ? WHERE label = ?", (issue_key, label))
            print(f"Created {issue_key} {fields['summary']}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["preview", "prepare-calendar", "apply-jira"])
    parser.add_argument("--date", required=True, type=date.fromisoformat, help="Fixture day in IST")
    parser.add_argument("--site", default=SITE)
    parser.add_argument("--project", default=PROJECT)
    parser.add_argument("--issue-type", default="Task")
    parser.add_argument("--calendar-id")
    parser.add_argument("--approve-jira", help="Exact Jira approval code printed by preview")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*\.atlassian\.net", args.site):
        parser.error("--site must be an Atlassian Cloud hostname.")
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", args.project):
        parser.error("--project must be a Jira project key.")
    if args.calendar_id is not None and not re.fullmatch(r"[^\s/@]+@[^\s/@]+", args.calendar_id):
        parser.error("--calendar-id must be the exact test Calendar ID.")
    code = approval_code(args.date, args.site, args.project, args.issue_type)
    try:
        if args.mode == "preview":
            display_batch(args, code)
        elif args.mode == "prepare-calendar":
            if not args.calendar_id:
                parser.error("Provide the exact test calendar via --calendar-id.")
            prepare_calendar(args.date, args.calendar_id)
        else:
            if args.approve_jira != code:
                parser.error("Run preview first and pass its exact code via --approve-jira.")
            email = os.environ.get("JIRA_EMAIL")
            token = os.environ.get("JIRA_SEED_API_TOKEN")
            if not email or not token:
                parser.error("Provide JIRA_EMAIL and a separate write-enabled JIRA_SEED_API_TOKEN locally.")
            read_token = os.environ.get("JIRA_API_TOKEN")
            with httpx.Client(timeout=15, trust_env=False) as client:
                seed_jira(
                    client, args, (email, token), code,
                    read_auth=(email, read_token) if read_token else None,
                )
    except (SeedError, PlanConflict, ReviewError) as error:
        print(f"Seed stopped: {error}", file=sys.stderr)
        return 1
    except httpx.HTTPStatusError as error:
        print(f"Seed stopped: Jira returned HTTP {error.response.status_code}.", file=sys.stderr)
        return 1
    except (httpx.RequestError, OSError, sqlite3.Error, ValueError, KeyError) as error:
        print(f"Seed stopped ({type(error).__name__}).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
