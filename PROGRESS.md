# Progress

## Milestone 1 · Local model foundation

Workspace inspected on 30 December 2026. It began empty, with no Git repository or applicable `AGENTS.md` found. The system reported arm64 macOS 27.3 and 56 GiB available on the home volume. The shell's default Python was 3.14.2. The project virtual environment uses CPython 3.14.7, selected by `uv`.

| Check | Result |
| --- | --- |
| Python environment | Locked dependency install and subsequent offline sync passed. Ollama SDK 0.6.5 and Pydantic 2.14.4 installed. |
| CLI | Compilation and `--help` passed. Without a server, the CLI reported connection failure and exited with status 1. |
| Simulated Ollama success | The SDK accepted all four scripted chat responses, including the full tool-call and tool-result exchange. Metric formatting passed using sample values. |
| Simulated failures | The smoke test rejected an integer encoded as a JSON string and reported an unavailable model. Both exited with status 1. |
| Live runtime | The official disk image mounted on retry. Installed Ollama 0.40.26 in `/Applications` and confirmed the server version at `http://localhost:11434/api/version`. The CLI is on the shell path. |
| Live model and performance | The registry download failed over IPv6. Imported the user-downloaded ggml-org MXFP4 GGUF as `gpt-oss:20b-local`. Ollama reported the gpt-oss architecture and tool support. Ordinary inference, the full tool round trip, and structured output all passed live with Ollama 0.40.26. |

Live smoke run on 30 December 2026 with a 4,096-token context and a 512-token generation limit. Ollama reported 2.366 seconds of model loading on the first call.

| Request | Wall time | Prompt tokens | Generated tokens |
| --- | ---: | ---: | ---: |
| Ordinary chat | 3.29 s | 81 | 16 |
| Request tool | 1.17 s | 140 | 32 |
| Use tool result | 0.46 s | 179 | 11 |
| Structured output | 1.29 s | 206 | 34 |

### Learning coverage

- Verified on a simulated endpoint: Ollama Python SDK requests, a bounded tool round trip, strict Pydantic validation, and usage reporting.
- Verified live: ordinary chat, tool calling, strict structured output, and latency and token reporting with the smoke test's context budget. Other learning checklist topics are deferred to their implementation milestones.

### Next

Milestone 1 is complete. Milestone 2 is to verify read-only Google and Jira access with the test accounts and synthetic content.

## Jira access

- **Tasks.** Use the personal Jira account created for this project. Suggested synthetic issues for the test project include “Prepare design review” (45 min, high priority), “Practice interview questions” (120 min), “Draft weekly report” (60 min), and “Triage customer issue” (90 min, urgent). Leave one estimate blank on an additional issue to test how the planner handles missing effort. Jira access and issue creation are pending.
- **Jira access check.** The authenticated read-only CLI passed for project `KAN` and issue `KAN-2` using local credentials. Jira returned no original time estimate for `KAN-2`. The CLI reported access and estimate availability without logging credentials or issue content.
