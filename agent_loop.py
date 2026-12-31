"""Bounded, read-only tool routing using the LangGraph Graph API."""

from collections.abc import Callable
from dataclasses import dataclass
import json
from time import perf_counter
from typing import TypedDict

import httpx
from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from ollama import ChatResponse
from pydantic import BaseModel, ConfigDict, ValidationError


MAX_ROUNDS = 3
MAX_CALLS = 4


class NoArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


@dataclass(frozen=True)
class ReadTool:
    description: str
    arguments: type[BaseModel]
    call: Callable[..., object]


class LoopState(TypedDict, total=False):
    messages: list
    reply: ChatResponse
    rounds: int
    calls: int
    attempted: set[str]


def gather_with_tools(
    messages: list, tools: dict[str, ReadTool], infer: Callable[[list, list[dict]], ChatResponse],
) -> LoopState:
    schemas = [
        {"type": "function", "function": {
            "name": name, "description": tool.description,
            "parameters": tool.arguments.model_json_schema(),
        }}
        for name, tool in tools.items()
    ]

    def decide(state: LoopState) -> dict:
        return {"reply": infer(state["messages"], schemas), "rounds": state["rounds"] + 1}

    def route(state: LoopState) -> str:
        return "read" if state["reply"].message.tool_calls else END

    def read(state: LoopState) -> dict:
        conversation = [*state["messages"], state["reply"].message]
        attempted = state["attempted"].copy()
        calls = state["calls"]
        for call in state["reply"].message.tool_calls or []:
            if calls >= MAX_CALLS:
                break
            calls += 1
            name = call.function.name
            tool = tools.get(name)
            started = perf_counter()
            status = "rejected"
            if tool is None:
                payload = {"error": "Unknown read tool."}
                name_for_trace = "unknown tool"
            else:
                name_for_trace = name
                try:
                    args = tool.arguments.model_validate(call.function.arguments)
                except ValidationError:
                    payload = {"error": "Invalid arguments for this read tool."}
                else:
                    signature = f"{name}:{args.model_dump_json()}"
                    if signature in attempted:
                        payload = {"error": "This read was already attempted. Use its previous result."}
                    else:
                        attempted.add(signature)
                        try:
                            payload = {"result": tool.call(**args.model_dump())}
                            status = "ok"
                        except httpx.HTTPStatusError as error:
                            payload = {"error": f"Service returned HTTP {error.response.status_code}."}
                            status = "unavailable"
                        except (httpx.RequestError, ValueError, KeyError, RuntimeError, AttributeError, TypeError):
                            payload = {"error": "This source could not provide a usable result."}
                            status = "unavailable"
            print(f"Tool {name_for_trace} · {status} · {perf_counter() - started:.2f}s", flush=True)
            conversation.append({"role": "tool", "tool_name": name, "content": json.dumps(payload)})
        return {"messages": conversation, "attempted": attempted, "calls": calls}

    def after_read(state: LoopState) -> str:
        return END if state["rounds"] >= MAX_ROUNDS or state["calls"] >= MAX_CALLS else "decide"

    graph = StateGraph(LoopState)
    graph.add_node("decide", decide)
    graph.add_node("read", read)
    graph.add_edge(START, "decide")
    graph.add_conditional_edges("decide", route)
    graph.add_conditional_edges("read", after_read)
    with tracing_context(enabled=False):
        result = graph.compile().invoke(
            {"messages": messages, "rounds": 0, "calls": 0, "attempted": set()},
            config={"recursion_limit": 12},
        )
    if result["rounds"] >= MAX_ROUNDS or result["calls"] >= MAX_CALLS:
        print(f"Tool budget reached · {result['rounds']} decision rounds · {result['calls']} calls")
    return result
