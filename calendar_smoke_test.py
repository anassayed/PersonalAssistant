"""Verify read-only access to primary Google Calendar events."""

import argparse
import sys

import httpx

from gmail_smoke_test import GMAIL_SCOPE, check_gmail
from google_oauth import add_client_argument, require_client, run_check


CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.events.owned.readonly"
EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"


def check_events(client: httpx.Client, token: str) -> None:
    response = client.get(
        EVENTS_URL,
        headers={"Authorization": f"Bearer {token}"},
        params={"maxResults": 1, "fields": "items(id)"},
    ).raise_for_status()
    items = response.json().get("items", [])
    print("PASS primary calendar is readable.")
    print("At least one event is visible." if items else "No events returned.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_client_argument(parser)
    parser.add_argument("--service", choices=["calendar", "gmail"], default="calendar")
    args = parser.parse_args()
    path = require_client(parser, args.client)
    if args.service == "gmail":
        return run_check(path, GMAIL_SCOPE, "Gmail", check_gmail)
    return run_check(path, CALENDAR_SCOPE, "Calendar", check_events)


if __name__ == "__main__":
    sys.exit(main())
