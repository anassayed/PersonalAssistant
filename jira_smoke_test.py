"""Verify read access to the personal Jira test project and a single issue."""

import argparse
from getpass import getpass
import os
import re
import sys
from uuid import UUID

import httpx


def jira_api_base(client: httpx.Client, site: str) -> str:
    tenant = client.get(f"https://{site}/_edge/tenant_info").raise_for_status()
    cloud_id = UUID(tenant.json()["cloudId"])
    return f"https://api.atlassian.com/ex/jira/{cloud_id}/rest/api/3"


def read_issue(client: httpx.Client, base: str, issue_key: str, auth: tuple[str, str]) -> dict:
    issue = client.get(
        f"{base}/issue/{issue_key}",
        auth=auth,
        params={"fields": "summary,status,timeoriginalestimate"},
    ).raise_for_status().json()
    if issue.get("key") != issue_key:
        raise ValueError("Unexpected Jira issue key")
    fields = issue["fields"]
    if not isinstance(fields.get("summary"), str) or not isinstance(fields.get("status"), dict):
        raise ValueError("Jira did not return the expected summary and status fields")
    return fields


def check_jira(
    client: httpx.Client, site: str, issue_key: str, email: str, token: str
) -> None:
    project_key = issue_key.rsplit("-", 1)[0]
    base = jira_api_base(client, site)
    auth = (email, token)
    project = client.get(f"{base}/project/{project_key}", auth=auth).raise_for_status()
    if project.json().get("key") != project_key:
        raise ValueError("Unexpected Jira project key")
    print(f"PASS project {project_key} is visible")
    fields = read_issue(client, base, issue_key, auth)
    estimate = "available" if fields.get("timeoriginalestimate") is not None else "missing"
    print(f"PASS issue {issue_key} is readable. Original time estimate {estimate}.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", default="anassayed96actor.atlassian.net")
    parser.add_argument("--issue", default="KAN-2")
    args = parser.parse_args()
    site = args.site.strip().lower()
    issue_key = args.issue.strip().upper()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*\.atlassian\.net", site):
        parser.error("--site must be a Jira Cloud hostname")
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*-[0-9]+", issue_key):
        parser.error("--issue must be a Jira issue key")

    email = os.environ.get("JIRA_EMAIL")
    token = os.environ.get("JIRA_API_TOKEN")
    if sys.stdin.isatty():
        email = email or input("Atlassian account email: ").strip()
        token = token or getpass("Scoped Atlassian API token: ").strip()
    if not email or not token:
        print("Jira credentials are missing. Run in a local terminal to enter them.", file=sys.stderr)
        return 1

    try:
        with httpx.Client(timeout=15.0, trust_env=False) as client:
            check_jira(client, site, issue_key, email, token)
    except httpx.HTTPStatusError as error:
        print(
            f"Jira returned HTTP {error.response.status_code} for {error.request.url.path}.",
            file=sys.stderr,
        )
        return 1
    except httpx.RequestError as error:
        print(f"Jira request failed ({type(error).__name__}).", file=sys.stderr)
        return 1
    except (ValueError, KeyError, TypeError, AttributeError):
        print("Jira returned an unexpected response.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
