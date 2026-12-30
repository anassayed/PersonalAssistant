"""Preview and decide on proposed Calendar additions using local plan state."""

import argparse
import sys
from uuid import UUID

from plan_checkpoints import ReviewError, decide_calendar_review, preview_calendar


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    preview = commands.add_parser("preview", help="Show the exact additions for a saved plan")
    preview.add_argument("plan_id")
    for command in ("approve", "reject"):
        decision = commands.add_parser(command, help=f"Record an explicit {command} decision locally")
        decision.add_argument("plan_id")
        decision.add_argument("review_id", type=UUID)
    args = parser.parse_args()

    try:
        if args.command == "preview":
            review = preview_calendar(args.plan_id)
            print(f"Plan {args.plan_id} · version {review.plan_version} · {review.status}")
            print(f"Review ID: {review.id}")
            for addition in review.additions:
                print(
                    f'  Add "{addition.title}" to {addition.calendar} calendar '
                    f"from {addition.start.isoformat()} to {addition.end.isoformat()}"
                )
            if review.status == "pending":
                print(f"Decide with: uv run --locked python calendar_review.py approve {args.plan_id} {review.id}")
                print(f"         or: uv run --locked python calendar_review.py reject {args.plan_id} {review.id}")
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
