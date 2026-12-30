"""Persist the plan fields that are safe to resume across CLI runs."""

from contextlib import contextmanager
from datetime import date, datetime, time, timezone
from fcntl import LOCK_EX, flock
import os
from pathlib import Path
from typing import Literal, NotRequired, TypedDict
from uuid import UUID, uuid4

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


DEFAULT_DB = Path(".workday/plans.sqlite")


class PlanConflict(RuntimeError):
    """A different plan version was saved before this request completed."""


class ReviewError(RuntimeError):
    """The requested Calendar review cannot be created or decided."""


class SavedPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int
    day: date
    from_time: time | None
    review_event_id: str | None
    durations: dict[str, int | None]
    schedule: dict[str, tuple[datetime, datetime] | None]
    source_refs: dict[str, str]
    task_titles: dict[str, str] = Field(default_factory=dict)
    seed_fixture: bool = False


class CalendarAddition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    calendar: str = "primary"
    title: str
    start: AwareDatetime
    end: AwareDatetime


class CalendarReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    plan_version: int
    additions: list[CalendarAddition]
    status: Literal["pending", "approved", "rejected"] = "pending"
    decided_at: datetime | None = None
    applied_event_ids: list[str] = Field(default_factory=list)
    seed_fixture: bool = False


class CheckpointState(TypedDict):
    plan: dict
    calendar_review: NotRequired[dict | None]


def _private_file(path: Path):
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    file = os.fdopen(descriptor, "r+b")
    if os.fstat(file.fileno()).st_mode & 0o077:
        file.close()
        raise PermissionError("Plan checkpoint files must be private.")
    return file


@contextmanager
def _locked_saver(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Serialize each read/compare/write across CLI processes.
    with _private_file(path.with_suffix(".lock")) as lock:
        flock(lock, LOCK_EX)
        with _private_file(path):
            pass
        with SqliteSaver.from_conn_string(str(path)) as saver, tracing_context(enabled=False):
            yield saver


@contextmanager
def _checkpoint_thread(path: Path, plan_id: str):
    with _locked_saver(path) as saver:
        builder = StateGraph(CheckpointState)
        builder.add_node("record_plan", lambda _: {})
        builder.add_edge(START, "record_plan")
        builder.add_edge("record_plan", END)
        yield builder.compile(checkpointer=saver), {"configurable": {"thread_id": plan_id}}


def _read(graph, config) -> SavedPlan | None:
    return _decode_plan(graph.get_state(config).values)


def _decode_plan(values: dict) -> SavedPlan | None:
    return SavedPlan.model_validate(values["plan"]) if "plan" in values else None


def load_plan(plan_id: str, *, path: Path = DEFAULT_DB) -> SavedPlan | None:
    if not path.exists():
        return None
    with _checkpoint_thread(path, plan_id) as (graph, config):
        return _read(graph, config)


def list_plan_ids(*, path: Path = DEFAULT_DB) -> list[str]:
    if not path.exists():
        return []
    with _locked_saver(path) as saver:
        return list(dict.fromkeys(
            item.config["configurable"]["thread_id"]
            for item in saver.list(None)
            if "plan" in item.checkpoint["channel_values"]
        ))


def load_plan_review(
    plan_id: str, *, path: Path = DEFAULT_DB
) -> tuple[SavedPlan, CalendarReview | None]:
    if not path.exists():
        raise ReviewError(f"No saved plan with ID {plan_id!r}.")
    with _checkpoint_thread(path, plan_id) as (graph, config):
        return _review_state(graph, config, plan_id)


def save_plan(plan_id: str, plan: SavedPlan, *, path: Path = DEFAULT_DB) -> None:
    with _checkpoint_thread(path, plan_id) as (graph, config):
        previous = _read(graph, config)
        expected = previous.version + 1 if previous is not None else 1
        if plan.version != expected:
            raise PlanConflict(f"Plan {plan_id!r} already has a newer or conflicting version.")
        graph.update_state(
            config, {"plan": plan.model_dump(mode="json"), "calendar_review": None}, as_node="record_plan",
        )


def _review_state(graph, config, plan_id: str) -> tuple[SavedPlan, CalendarReview | None]:
    values = graph.get_state(config).values
    plan = _decode_plan(values)
    if plan is None:
        raise ReviewError(f"No saved plan with ID {plan_id!r}.")
    stored = values.get("calendar_review")
    review = CalendarReview.model_validate(stored) if stored is not None else None
    return plan, review


def _save_review(graph, config, review: CalendarReview) -> None:
    graph.update_state(
        config, {"calendar_review": review.model_dump(mode="json")}, as_node="record_plan",
    )


def preview_calendar(
    plan_id: str, *, calendar_id: str | None = None, path: Path = DEFAULT_DB
) -> CalendarReview:
    if not path.exists():
        raise ReviewError(f"No saved plan with ID {plan_id!r}.")
    with _checkpoint_thread(path, plan_id) as (graph, config):
        plan, review = _review_state(graph, config, plan_id)
        if review is not None and review.plan_version == plan.version:
            if calendar_id is not None and any(item.calendar != calendar_id for item in review.additions):
                raise ReviewError("This version already has a different target. Use a new plan version.")
            return review
        additions = [
            CalendarAddition(
                calendar=calendar_id or "primary",
                title=f"{task} · {plan.task_titles[task]}" if task in plan.task_titles else task,
                start=slot[0], end=slot[1],
            )
            for task, slot in plan.schedule.items() if slot is not None
        ]
        if not additions:
            raise ReviewError("This plan has no scheduled blocks to preview.")
        additions.sort(key=lambda event: event.start)
        review = CalendarReview(
            id=uuid4(), plan_version=plan.version, additions=additions, seed_fixture=plan.seed_fixture,
        )
        _save_review(graph, config, review)
        return review


def decide_calendar_review(
    plan_id: str,
    review_id: UUID,
    decision: Literal["approved", "rejected"],
    *,
    path: Path = DEFAULT_DB,
) -> CalendarReview:
    if not path.exists():
        raise ReviewError(f"No saved plan with ID {plan_id!r}.")
    with _checkpoint_thread(path, plan_id) as (graph, config):
        plan, review = _review_state(graph, config, plan_id)
        if review is None or review.id != review_id or review.plan_version != plan.version:
            raise ReviewError("This review is stale or unknown. Preview the current plan first.")
        if review.status == decision:
            return review
        if review.status != "pending":
            raise ReviewError(f"This review was already {review.status}. Revise the plan for a new review.")
        decided = review.model_copy(update={"status": decision, "decided_at": datetime.now(timezone.utc)})
        _save_review(graph, config, decided)
        return decided


@contextmanager
def approved_calendar_application(plan_id: str, review_id: UUID, *, path: Path = DEFAULT_DB):
    """Keep the reviewed version current while the caller runs Calendar requests."""
    if not path.exists():
        raise ReviewError(f"No saved plan with ID {plan_id!r}.")
    with _checkpoint_thread(path, plan_id) as (graph, config):
        plan, review = _review_state(graph, config, plan_id)
        if (
            review is None or review.id != review_id or review.plan_version != plan.version
            or review.status != "approved"
        ):
            raise ReviewError("Only the exact approved review of the current plan can be applied.")
        if {item.calendar for item in review.additions} == {"primary"}:
            raise ReviewError("Apply requires a review with an explicit test Calendar ID.")

        def record(event_id: str) -> None:
            if event_id not in review.applied_event_ids:
                review.applied_event_ids.append(event_id)
                _save_review(graph, config, review)

        yield review, record
