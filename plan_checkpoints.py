"""Persist the plan fields that are safe to resume across CLI runs."""

from contextlib import contextmanager
from datetime import date, datetime, time
from fcntl import LOCK_EX, flock
import os
from pathlib import Path
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from pydantic import BaseModel, ConfigDict


DEFAULT_DB = Path(".workday/plans.sqlite")


class PlanConflict(RuntimeError):
    """A different plan version was saved before this request completed."""


class SavedPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int
    day: date
    from_time: time | None
    review_event_id: str | None
    durations: dict[str, int | None]
    schedule: dict[str, tuple[datetime, datetime] | None]
    source_refs: dict[str, str]


class CheckpointState(TypedDict):
    plan: dict


def _private_file(path: Path):
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    file = os.fdopen(descriptor, "r+b")
    if os.fstat(file.fileno()).st_mode & 0o077:
        file.close()
        raise PermissionError("Plan checkpoint files must be private.")
    return file


@contextmanager
def _checkpoint_thread(path: Path, plan_id: str):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Serialize each read/compare/write across CLI processes.
    with _private_file(path.with_suffix(".lock")) as lock:
        flock(lock, LOCK_EX)
        with _private_file(path):
            pass
        with SqliteSaver.from_conn_string(str(path)) as saver, tracing_context(enabled=False):
            builder = StateGraph(CheckpointState)
            builder.add_node("record_plan", lambda _: {})
            builder.add_edge(START, "record_plan")
            builder.add_edge("record_plan", END)
            yield builder.compile(checkpointer=saver), {"configurable": {"thread_id": plan_id}}


def _read(graph, config) -> SavedPlan | None:
    data = graph.get_state(config).values.get("plan")
    return SavedPlan.model_validate(data) if data is not None else None


def load_plan(plan_id: str, *, path: Path = DEFAULT_DB) -> SavedPlan | None:
    if not path.exists():
        return None
    with _checkpoint_thread(path, plan_id) as (graph, config):
        return _read(graph, config)


def save_plan(plan_id: str, plan: SavedPlan, *, path: Path = DEFAULT_DB) -> None:
    with _checkpoint_thread(path, plan_id) as (graph, config):
        previous = _read(graph, config)
        expected = previous.version + 1 if previous is not None else 1
        if plan.version != expected:
            raise PlanConflict(f"Plan {plan_id!r} already has a newer or conflicting version.")
        graph.update_state(config, {"plan": plan.model_dump(mode="json")}, as_node="record_plan")
