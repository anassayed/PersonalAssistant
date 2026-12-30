"""Serve the workday planner on the local loopback interface."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time
import os
from pathlib import Path
import subprocess
import sys
from threading import Lock
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware
import uvicorn

from plan_checkpoints import (
    ReviewError, approved_calendar_application, decide_calendar_review,
    list_plan_ids, load_plan_review, preview_calendar,
)
from workday_demo import ZONE


ROOT = Path(__file__).resolve().parent
PlanId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")]
Minutes = Annotated[int, Field(ge=1, le=540)]
CalendarId = Annotated[str, Field(max_length=254, pattern=r"^[^\s/@]+@[^\s/@]+$")]
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
app.mount("/assets", StaticFiles(directory=ROOT / "ui"), name="assets")
app.state.client_file = os.environ.get("WORKDAY_GOOGLE_CLIENT_FILE")
app.state.calendar_id = os.environ.get("WORKDAY_CALENDAR_ID", "")
app.state.reuse_write_login = False

executor = ThreadPoolExecutor(max_workers=1)
jobs_lock = Lock()
jobs: dict[str, dict[str, str]] = {}


class CreatePlan(BaseModel):
    id: PlanId
    day: date
    request: str = Field(min_length=1, max_length=500)
    prep_minutes: int = Field(ge=5, le=120)
    from_time: time | None = None
    use_example_notes: bool = False
    agent_loop: bool = False


class RevisePlan(BaseModel):
    jira_minutes: Minutes | None = None
    urgent_minutes: Minutes | None = None


class PreviewPlan(BaseModel):
    calendar_id: CalendarId


class Decision(BaseModel):
    review_id: UUID
    decision: Literal["approved", "rejected"]


class ApplyReview(BaseModel):
    review_id: UUID


@app.middleware("http")
async def protect_local_ui(request: Request, call_next):
    if request.method == "POST" and (
        request.headers.get("origin") != f"http://{request.headers.get('host')}"
        or request.headers.get("x-workday-request") != "1"
    ):
        return JSONResponse({"detail": "Requests must come from the local workday page."}, status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    )
    return response


@app.exception_handler(ReviewError)
async def review_error(_request: Request, error: ReviewError):
    return JSONResponse({"detail": str(error)}, status_code=409)


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(ROOT / "ui/index.html")


@app.get("/api/settings")
def settings():
    return {
        "today": datetime.now(ZONE).date().isoformat(),
        "calendar_id": app.state.calendar_id,
        "google_configured": bool(app.state.client_file),
    }


@app.get("/api/plans")
def plans():
    return list_plan_ids()


@app.get("/api/plans/{plan_id}")
def plan_detail(plan_id: PlanId):
    plan, review = load_plan_review(plan_id)
    return {"plan": plan, "review": review}


def _google_args() -> list[str]:
    path = Path(app.state.client_file).expanduser() if app.state.client_file else None
    if path is None or not path.is_file():
        raise HTTPException(503, "Start the local server with --client pointing to your Desktop OAuth JSON.")
    return ["--client", str(path)]


def _execute(job_id: str, args: list[str]) -> None:
    try:
        result = subprocess.run(
            [sys.executable, "-u", *args], cwd=ROOT, capture_output=True,
            text=True, errors="replace", timeout=480,
        )
        if result.returncode:
            safe_errors = tuple(
                line for line in result.stderr.splitlines()
                if line.startswith(("Demo could not", "Calendar review failed", "Calendar could not",
                                     "Calendar check", "Calendar and Gmail could not",
                                     "Calendar and Gmail check", "Could not complete", "Could not use"))
            )
            state = {"status": "failed", "message": " ".join(safe_errors) or "The command failed. Check local setup."}
        else:
            state = {"status": "complete", "message": "Completed."}
        state["output"] = result.stdout[-6000:]
    except subprocess.TimeoutExpired:
        state = {"status": "failed", "message": "The command timed out. Check the saved plan before retrying."}
    except OSError:
        state = {"status": "failed", "message": "Could not start the local command."}
    with jobs_lock:
        jobs[job_id] = state


def _start_job(args: list[str]) -> dict:
    with jobs_lock:
        if any(job["status"] == "running" for job in jobs.values()):
            raise HTTPException(409, "Another operation is running. Wait for it to finish.")
        if len(jobs) >= 16:
            del jobs[next(iter(jobs))]
        job_id = uuid4().hex
        jobs[job_id] = {"status": "running", "message": "Running. Check your browser if Google requests consent."}
        executor.submit(_execute, job_id, args)
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    with jobs_lock:
        if job_id not in jobs:
            raise HTTPException(404, "Operation not found.")
        return jobs[job_id].copy()


@app.post("/api/plans", status_code=202)
def create_plan(body: CreatePlan):
    args = [
        "workday_demo.py", *_google_args(), "--reuse-google-login", "--day-task", "--save-plan", body.id,
        "--date", body.day.isoformat(), "--request", body.request, "--prep-minutes", str(body.prep_minutes),
    ]
    if body.from_time is not None:
        args.extend(["--from-time", body.from_time.isoformat(timespec="minutes")])
    if body.use_example_notes:
        args.extend(["--notes", "notes.example.json"])
    if body.agent_loop:
        args.extend(["--agent-loop", "--meeting", "[Seed] Design review"])
    return _start_job(args)


@app.post("/api/plans/{plan_id}/revise", status_code=202)
def revise_plan(plan_id: PlanId, body: RevisePlan):
    if body.jira_minutes is None and body.urgent_minutes is None:
        raise HTTPException(422, "Enter a Jira estimate or an urgent task duration.")
    args = ["workday_demo.py", *_google_args(), "--reuse-google-login", "--resume-plan", plan_id]
    for flag, value in (("--jira-minutes", body.jira_minutes), ("--urgent-minutes", body.urgent_minutes)):
        if value is not None:
            args.extend([flag, str(value)])
    return _start_job(args)


@app.post("/api/plans/{plan_id}/preview")
def preview_plan(plan_id: PlanId, body: PreviewPlan):
    return preview_calendar(plan_id, calendar_id=body.calendar_id)


@app.post("/api/plans/{plan_id}/decision")
def record_decision(plan_id: PlanId, body: Decision):
    return decide_calendar_review(plan_id, body.review_id, body.decision)


@app.post("/api/plans/{plan_id}/apply", status_code=202)
def apply_review(plan_id: PlanId, body: ApplyReview):
    with approved_calendar_application(plan_id, body.review_id):
        pass
    args = ["calendar_review.py", "apply", plan_id, str(body.review_id), *_google_args()]
    if app.state.reuse_write_login:
        args.append("--reuse-google-login")
    return _start_job(args)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client", default=app.state.client_file)
    parser.add_argument("--calendar-id", default=app.state.calendar_id)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--reuse-write-login", action="store_true")
    args = parser.parse_args()
    app.state.client_file = args.client
    app.state.calendar_id = args.calendar_id
    app.state.reuse_write_login = args.reuse_write_login
    uvicorn.run(app, host="127.0.0.1", port=args.port, proxy_headers=False)


if __name__ == "__main__":
    main()
