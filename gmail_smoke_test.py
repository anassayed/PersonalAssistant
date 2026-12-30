"""Verify Gmail read-only access and optionally look up a test message."""

import argparse
from functools import partial
import sys

import httpx

from google_oauth import add_client_argument, require_client, run_check


GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
MAILBOX_URL = "https://gmail.googleapis.com/gmail/v1/users/me"


def check_gmail(client: httpx.Client, token: str, subject: str | None = None) -> int:
    headers = {"Authorization": f"Bearer {token}"}
    client.get(
        f"{MAILBOX_URL}/profile", headers=headers, params={"fields": "messagesTotal"}
    ).raise_for_status()
    print("PASS Gmail mailbox is accessible.")
    if subject is None:
        return 0

    response = client.get(
        f"{MAILBOX_URL}/messages",
        headers=headers,
        params={"q": f'subject:"{subject}"', "maxResults": 1, "fields": "messages(id)"},
    ).raise_for_status()
    if not response.json().get("messages"):
        print("No matching test message found.", file=sys.stderr)
        return 1
    print("PASS Gmail found a matching test message.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_client_argument(parser)
    parser.add_argument("--subject", help="Unique subject phrase for a dummy email")
    args = parser.parse_args()
    subject = args.subject.strip() if args.subject is not None else None
    if subject is not None and (not subject or any(c in subject for c in '"\\\r\n')):
        parser.error("--subject must be a nonempty phrase without quotes or backslashes")
    path = require_client(parser, args.client)
    return run_check(path, GMAIL_SCOPE, "Gmail", partial(check_gmail, subject=subject))


if __name__ == "__main__":
    sys.exit(main())
