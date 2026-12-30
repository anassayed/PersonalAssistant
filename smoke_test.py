"""Verify ordinary chat, one local tool, and structured output with Ollama."""

import argparse
import json
import os
import sys
from secrets import token_hex
from time import perf_counter
from typing import Literal

import httpx
from ollama import ChatResponse, Client, ResponseError
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class FocusBlock(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    title: str = Field(min_length=1, max_length=80)
    minutes: int = Field(ge=5, le=120)
    priority: Literal["low", "normal", "high"]


def chat(client: Client, model: str, label: str, messages: list, **options) -> ChatResponse:
    start = perf_counter()
    try:
        response = client.chat(
            model=model,
            messages=messages,
            stream=False,
            think="low",
            options={"num_ctx": 4096, "num_predict": 512, "temperature": 0},
            **options,
        )
    except (ConnectionError, httpx.RequestError, ResponseError):
        print(f"  {label}: request failed after {perf_counter() - start:.2f}s")
        raise

    metrics = [f"wall={perf_counter() - start:.2f}s"]
    for field in ("total_duration", "load_duration", "eval_duration"):
        value = getattr(response, field)
        if value is not None:
            metrics.append(f"{field}={value / 1_000_000_000:.3f}s")
    for field in ("prompt_eval_count", "eval_count"):
        value = getattr(response, field)
        if value is not None:
            metrics.append(f"{field}={value}")
    print(f"  {label}: {', '.join(metrics)}")

    if not response.done or response.done_reason == "length":
        raise ValueError(f"Ollama did not complete the response ({response.done_reason})")
    return response


def check_inference(client: Client, model: str) -> None:
    response = chat(client, model, "chat", [
        {"role": "user", "content": "What is 7 plus 5? Reply with only the number."}
    ])
    if (response.message.content or "").strip() != "12":
        raise ValueError("Expected the final answer to be 12")


def check_tool_round_trip(client: Client, model: str) -> None:
    def get_smoke_code() -> str:
        """Return a fresh local reference code for this smoke test."""
        return "WORKDAY-" + token_hex(4).upper()

    messages = [
        {"role": "user", "content": (
            "Call get_smoke_code exactly once to retrieve the local reference code. "
            "Then reply with only that code."
        )}
    ]
    first = chat(client, model, "request tool", messages, tools=[get_smoke_code])
    calls = first.message.tool_calls or []
    if len(calls) != 1:
        raise ValueError(f"Expected one tool call, received {len(calls)}")
    call = calls[0].function
    if call.name != get_smoke_code.__name__ or call.arguments:
        raise ValueError("Expected get_smoke_code with no arguments")
    code = get_smoke_code()
    messages.extend([
        first.message,
        {"role": "tool", "tool_name": call.name, "content": code},
    ])
    final = chat(client, model, "use tool result", messages, tools=[get_smoke_code])
    if final.message.tool_calls or (final.message.content or "").strip() != code:
        raise ValueError("Expected the final answer to match the actual tool result")


def check_structured_output(client: Client, model: str) -> None:
    schema = FocusBlock.model_json_schema()
    response = chat(client, model, "structured chat", [{
        "role": "user",
        "content": (
            "Return JSON for a high-priority 45-minute focus block titled "
            f"Design review prep. Follow this schema: {json.dumps(schema)}"
        ),
    }], format=schema)
    try:
        block = FocusBlock.model_validate_json(response.message.content or "")
    except ValidationError as error:
        raise ValueError(f"Output failed FocusBlock validation ({error.error_count()} errors)") from error
    if (block.title, block.minutes, block.priority) != ("Design review prep", 45, "high"):
        raise ValueError("The validated block did not match the requested title, duration, and priority")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=os.environ.get("OLLAMA_HOST") or "http://localhost:11434")
    parser.add_argument("--model", default=os.environ.get("WORKDAY_MODEL") or "gpt-oss:20b")
    args = parser.parse_args()

    with Client(host=args.host, timeout=120.0, trust_env=False) as client:
        try:
            client.show(args.model)
        except (ConnectionError, httpx.RequestError) as error:
            print(f"Cannot reach Ollama at {args.host}: {error}", file=sys.stderr)
            return 1
        except (ResponseError, ValueError) as error:
            print(f"Cannot inspect model {args.model}: {error}", file=sys.stderr)
            return 1

        print(f"Model {args.model} | context 4096 tokens | generation limit 512 tokens")
        failed = False
        for label, check in (
            ("Ordinary inference", check_inference),
            ("Tool round trip", check_tool_round_trip),
            ("Structured output", check_structured_output),
        ):
            try:
                check(client, args.model)
            except (ConnectionError, httpx.RequestError, ResponseError, ValueError) as error:
                print(f"FAIL {label}: {error}")
                failed = True
            else:
                print(f"PASS {label}")
        return int(failed)


if __name__ == "__main__":
    sys.exit(main())
