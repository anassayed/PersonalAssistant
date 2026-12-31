"""Apply and reconcile the exact event additions in an approved review."""

from datetime import datetime, timezone
from urllib.parse import quote
from uuid import UUID

import httpx

from plan_checkpoints import CalendarAddition, ReviewError, approved_calendar_application


WRITE_SCOPE = "https://www.googleapis.com/auth/calendar.events.owned"
CALENDARS_URL = "https://www.googleapis.com/calendar/v3/calendars"


def _get_event(client: httpx.Client, url: str, headers: dict) -> dict | None:
    response = client.get(url, headers=headers)
    if response.status_code == 404:
        return None
    return response.raise_for_status().json()


def _verify_event(event: dict, event_id: str, review_id: UUID, addition: CalendarAddition) -> None:
    try:
        matches = (
            event["id"] == event_id
            and event.get("status") != "cancelled"
            and event["extendedProperties"]["private"]["workdayReview"] == str(review_id)
            and event["summary"] == addition.title
            and datetime.fromisoformat(event["start"]["dateTime"]) == addition.start
            and datetime.fromisoformat(event["end"]["dateTime"]) == addition.end
        )
    except (KeyError, TypeError, ValueError):
        matches = False
    if not matches:
        raise ReviewError("A Calendar event with the expected ID differs from the approved addition.")


def _check_window(
    client: httpx.Client, url: str, headers: dict, addition: CalendarAddition,
    verified_fixture_ids: set[str],
) -> None:
    if addition.start <= datetime.now(timezone.utc) or addition.end <= addition.start:
        raise ReviewError("An unapplied event has already started or has invalid times. Revise the plan.")
    params = {
        "timeMin": addition.start.isoformat(),
        "timeMax": addition.end.isoformat(),
        "singleEvents": "true",
        "fields": "nextPageToken,items(id,status,transparency)",
    }
    for _ in range(4):
        page = client.get(url, headers=headers, params=params).raise_for_status().json()
        if any(
            event.get("id") not in verified_fixture_ids
            and event.get("status") != "cancelled" and event.get("transparency") != "transparent"
            for event in page.get("items", [])
        ):
            raise ReviewError("Calendar availability changed. Revise the plan and review it again.")
        if not (token := page.get("nextPageToken")):
            return
        params["pageToken"] = token
    raise ReviewError("The Calendar conflict check exceeded its page limit.")


def apply_calendar_review(client: httpx.Client, token: str, plan_id: str, review_id: UUID) -> int:
    headers = {"Authorization": f"Bearer {token}"}
    with approved_calendar_application(plan_id, review_id) as (review, record):
        calendar_ids = {addition.calendar for addition in review.additions}
        if len(calendar_ids) != 1 or "primary" in calendar_ids:
            raise ReviewError("An approved review must identify one test calendar explicitly.")
        calendar_id = next(iter(calendar_ids))
        events_url = f"{CALENDARS_URL}/{quote(calendar_id, safe='')}/events"
        ordered = sorted(review.additions, key=lambda addition: addition.start)
        if not review.seed_fixture and any(
            current.end > following.start for current, following in zip(ordered, ordered[1:])
        ):
            raise ReviewError("The approved plan contains overlapping additions.")
        pending = []
        verified_fixture_ids = set()
        for index, addition in enumerate(review.additions):
            event_id = f"a{review.id.hex}{index:x}"
            event = _get_event(client, f"{events_url}/{event_id}", headers)
            if event is not None:
                _verify_event(event, event_id, review.id, addition)
                record(event_id)
                if review.seed_fixture:
                    verified_fixture_ids.add(event_id)
                print(f"Already recorded in Calendar: {addition.title} ({event_id}).")
                continue
            if event_id in review.applied_event_ids:
                raise ReviewError("A previously applied event is missing. Review the calendar before replanning.")
            pending.append((event_id, addition))

        for _, addition in pending:
            _check_window(client, events_url, headers, addition, verified_fixture_ids)

        for event_id, addition in pending:
            response = client.post(
                events_url, headers=headers, params={"sendUpdates": "none"},
                json={
                    "id": event_id, "summary": addition.title,
                    "start": {"dateTime": addition.start.isoformat()},
                    "end": {"dateTime": addition.end.isoformat()},
                    "extendedProperties": {"private": {"workdayReview": str(review.id)}},
                },
            )
            if response.status_code == 409:
                event = _get_event(client, f"{events_url}/{event_id}", headers)
                if event is None:
                    raise ReviewError("Calendar reported a duplicate ID that could not be verified.")
            else:
                event = response.raise_for_status().json()
            _verify_event(event, event_id, review.id, addition)
            record(event_id)
            print(f"Verified in Calendar: {addition.title} ({event_id}).")
    return 0
