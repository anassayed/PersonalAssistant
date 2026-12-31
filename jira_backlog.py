"""Read and normalize the open issues in one synthetic Jira batch."""

import argparse
from datetime import date
from math import ceil
import os
import re
import sys
from typing import Literal

import httpx
from pydantic import BaseModel

from jira_smoke_test import jira_api_base
from seed_workday import PROJECT, SITE


ISSUE_FIELDS = "summary,priority,duedate,timeoriginalestimate,description"


class BacklogIssue(BaseModel):
    key: str
    title: str
    priority: str | None
    due_date: date | None
    minutes: int | None
    estimate_source: Literal["jira", "seed description"] | None
    url: str


def normalize_issue(issue: dict, site: str) -> BacklogIssue:
    fields = issue["fields"]
    seconds = fields.get("timeoriginalestimate")
    minutes = ceil(seconds / 60) if isinstance(seconds, int) and seconds > 0 else None
    source = "jira" if minutes is not None else None
    if minutes is None:
        # Only use the known estimate header from the synthetic seed generator.
        description = fields.get("description") or {}
        for paragraph in description.get("content", []):
            text = "".join(node.get("text", "") for node in paragraph.get("content", []))
            match = re.match(
                r"^Synthetic test case\. Priority: [^.]+\. Due: \d{4}-\d{2}-\d{2}\. Estimate: ([1-9]\d*) minutes\.",
                text,
            )
            if match:
                minutes, source = int(match.group(1)), "seed description"
                break
    return BacklogIssue(
        key=issue["key"], title=fields["summary"], priority=(fields.get("priority") or {}).get("name"),
        due_date=fields.get("duedate"), minutes=minutes, estimate_source=source,
        url=f"https://{site}/browse/{issue['key']}",
    )


def read_seed_backlog(
    client: httpx.Client, auth: tuple[str, str], seed_day: date,
) -> list[BacklogIssue]:
    base = jira_api_base(client, SITE)
    params = {
        "jql": f'project = "{PROJECT}" AND labels = "workday-seed-{seed_day}" AND statusCategory != Done ORDER BY priority DESC, duedate ASC, key ASC',
        "fields": ISSUE_FIELDS,
        "maxResults": 25,
    }
    issues = []
    for _ in range(4):
        page = client.get(f"{base}/search/jql", auth=auth, params=params).raise_for_status().json()
        issues.extend(normalize_issue(issue, SITE) for issue in page["issues"])
        if not (token := page.get("nextPageToken")):
            return issues
        params["nextPageToken"] = token
    raise ValueError("The seed backlog exceeded the supported page limit.")


def read_backlog_issue(client: httpx.Client, auth: tuple[str, str], issue_key: str) -> BacklogIssue:
    if not re.fullmatch(r"KAN-[1-9][0-9]{0,8}", issue_key):
        raise ValueError("Expected a KAN issue key.")
    base = jira_api_base(client, SITE)
    issue = client.get(
        f"{base}/issue/{issue_key}", auth=auth, params={"fields": ISSUE_FIELDS},
    ).raise_for_status().json()
    if issue["key"] != issue_key:
        raise ValueError("Jira returned a different issue key.")
    return normalize_issue(issue, SITE)

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed-date", required=True, type=date.fromisoformat)
    args = parser.parse_args()
    email, token = os.environ.get("JIRA_EMAIL"), os.environ.get("JIRA_API_TOKEN")
    if not email or not token:
        parser.error("Load JIRA_EMAIL and JIRA_API_TOKEN from your local .env.")
    try:
        with httpx.Client(timeout=15, trust_env=False) as client:
            issues = read_seed_backlog(client, (email, token), args.seed_date)
    except httpx.HTTPStatusError as error:
        print(f"Jira backlog read failed with HTTP {error.response.status_code}.", file=sys.stderr)
        return 1
    except (httpx.RequestError, TypeError, ValueError, AttributeError, KeyError) as error:
        print(f"Jira backlog read failed ({type(error).__name__}).", file=sys.stderr)
        return 1
    print(f"{len(issues)} open seed issues. {sum(issue.minutes is None for issue in issues)} need estimates.")
    for issue in issues:
        estimate = "missing estimate" if issue.minutes is None else f"{issue.minutes} min ({issue.estimate_source})"
        print(f"{issue.key} · {issue.title} · {issue.priority or 'no priority'} · {issue.due_date or 'no due date'} · {estimate}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
