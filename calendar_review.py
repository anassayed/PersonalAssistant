"""Preview, decide on, and apply approved Calendar additions."""

import argparse
import re
import sys
from uuid import UUID

from calendar_apply import WRITE_SCOPE, apply_calendar_review
from google_oauth import add_client_argument, require_client, run_check
from plan_checkpoints import (
    ReviewError, approved_calendar_application, decide_calendar_review, preview_calendar,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    preview = commands.add_parser("preview", help="Show the exact additions for a saved plan")
    preview.add_argument("plan_id")
    preview.add_argument("--calendar-id", help="Exact test Calendar ID required to apply the preview")
    for command in ("approve", "reject"):
        decision = commands.add_parser(command, help=f"Record an explicit {command} decision locally")
        decision.add_argument("plan_id")
        decision.add_argument("review_id", type=UUID)
    apply = commands.add_parser("apply", help="Apply the exact approved additions to Google Calendar")
    apply.add_argument("plan_id")
    apply.add_argument("review_id", type=UUID)
    add_client_argument(apply)
    apply.add_argument("--reuse-google-login", action="store_true", help="Save the write grant locally")
    args = parser.parse_args()

    try:
        if args.command == "preview":
            if args.calendar_id is not None and not re.fullmatch(r"[^\s/@]+@[^\s/@]+", args.calendar_id):
                parser.error("--calendar-id must be the exact Calendar ID from Google Calendar settings.")
            review = preview_calendar(args.plan_id, calendar_id=args.calendar_id)
            print(f"Plan {args.plan_id} · version {review.plan_version} · {review.status}")
            print(f"Review ID: {review.id}")
            if review.seed_fixture:
                print("Synthetic test batch. Some reviewed events intentionally overlap.")
            for addition in review.additions:
                print(
                    f'  Add "{addition.title}" to {addition.calendar} calendar '
                    f"from {addition.start.isoformat()} to {addition.end.isoformat()}"
                )
            if review.status == "pending":
                print(f"Decide with: uv run --locked python calendar_review.py approve {args.plan_id} {review.id}")
                print(f"         or: uv run --locked python calendar_review.py reject {args.plan_id} {review.id}")
        elif args.command == "apply":
            path = require_client(parser, args.client)
            # Refuse an unapproved review before asking the user for write consent.
            with approved_calendar_application(args.plan_id, args.review_id):
                pass
            return run_check(
                path, WRITE_SCOPE, "Calendar", lambda client, token: apply_calendar_review(
                    client, token, args.plan_id, args.review_id,
                ),
                reuse_login=args.reuse_google_login, access="write",
            )
        else:
            status = "approved" if args.command == "approve" else "rejected"
            review = decide_calendar_review(args.plan_id, args.review_id, status)
            print(f"Recorded {review.status} for {args.plan_id} version {review.plan_version}.")
    except (ReviewError, OSError) as error:
        print(f"Calendar review failed. {error}", file=sys.stderr)
        return 1
    print("This command only changes the local review record.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
