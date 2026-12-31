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

## Integration decisions

- **Google.** Gmail and Calendar use a personal Google account. Google's docs confirm support for a Personal mode Desktop OAuth client and read-only API scopes. The proposed Calendar scope covers owned calendars, with the first read targeting the primary calendar. Client creation, consent, and live reads are pending. [Personal mode](https://support.google.com/cloud/answer/15544987) · [Calendar events list](https://developers.google.com/workspace/calendar/api/v3/reference/events/list)
- **Calendar access check.** Live Google OAuth consent and the read-only request to the primary calendar passed. Google returned no events. The CLI retained the token in memory only and printed access status without event content. Earlier browser attempts returned `403 org_internal` and then a missing `response_type` error. The successful run launched the full OAuth URL directly through macOS `open`.
- **Gmail access check.** Live OAuth consent with `gmail.readonly` and a read of the signed-in mailbox profile passed. The separate `gmail_smoke_test.py` reuses the tested OAuth flow. Simulated checks passed for finding a matching dummy subject and reporting a missing match. Live message search is pending test content.
- **Tasks.** Use the personal Jira account created for this project. Suggested synthetic issues for the test project include “Prepare design review” (45 min, high priority), “Practice interview questions” (120 min), “Draft weekly report” (60 min), and “Triage customer issue” (90 min, urgent). Leave one estimate blank on an additional issue to test how the planner handles missing effort. Jira access and issue creation are pending.
- **Jira access check.** The authenticated read-only CLI passed for project `KAN` and issue `KAN-2` using local credentials. Jira returned no original time estimate for `KAN-2`. The CLI reported access and estimate availability without logging credentials or issue content.
- **Scheduling.** Use `Asia/Kolkata` for IST. Working hours, recurring breaks, and scheduling preferences remain open.
- **Session availability.** Eight hours total, with a four-hour break starting three hours after the update. If the total includes the break, that leaves about one attended hour afterward.

## First planning demo

- Added a read-only LangGraph workflow that reads the dummy Gmail message, primary calendar and Jira issue `KAN-2` in parallel. Python offers only available prep slots and validates the model's selection. External writes and hosted model inference are outside this workflow.
- Simulated provider and model tests accepted a conflict-free slot, rejected an invalid slot index, and kept the task with a missing estimate unscheduled.
- With synthetic source data and live local Ollama, the workflow selected a 13:00–13:30 IST prep slot before a 14:00 review and printed the estimate question.
- The first live run found the dummy email and Jira task, but the design review was a day task. After the user confirmed that it had no fixed time, the live run passed with `--day-task`. It checked actual primary Calendar availability, read the dummy Gmail message and Jira task, and showed the Gmail and Jira links. Live Ollama selected 09:00–09:30 IST within the full-day demo window and asked for the missing Jira estimate. Its planning request took 2.70 seconds, with 649 prompt tokens and 52 generated tokens. The day-task title came from the user, and no external records were changed.

## Read-only replanning

- The CLI accepts an estimate for `KAN-2` and the duration of a new urgent issue. It compares schedule versions within the same run and reports added, unchanged, moved, or dropped blocks. Python applies the priority and availability rules. The model still selects the initial prep slot.
- A simulated restricted-calendar run checked the current-time cutoff, moved prep around the urgent block, and deferred Jira when it no longer fit. A live full-day replay with the test accounts and Ollama passed. It added the 45-minute Jira task at 09:30, then placed the 90-minute urgent issue at 09:00, moved prep to 10:30, and moved Jira to 11:00. All times are IST.
- The live check used explicit CLI inputs and a 09:00 replay start. Follow-ups in natural language, plans that persist between runs, and local preference retrieval remain open.

## Reuse Google sign-in

- Added the opt-in `--reuse-google-login` planner flag. The shared Google OAuth flow stores only the refresh token in a private file outside the repo, keyed by Desktop client and scope set. The smoke tests remain session-only by default.
- Verified live that one approval granted both read-only scopes. A second check loaded the saved token, refreshed access without opening the browser, and passed both Calendar and Gmail reads. Simulated checks also verified private cache permissions, revoked-grant recovery, and reporting a refresh network error without opening consent.

## Local note retrieval

- Added an optional LangGraph retrieval step for local JSON notes. Keyword overlap ranks notes, and at most two matches reach Ollama. The planner validates cited note IDs and still limits prep to conflict-free slots.
- Simulated checks verified relevant and irrelevant note handling, empty results, and rejection of a citation to an unretrieved note.
- Live full-day replay with the test accounts and existing Google login selected 09:00–09:30 IST without notes and 11:00–11:30 IST with synthetic notes. The second result cited the example preference for a late-morning prep slot. RAG currently influences the initial prep selection. Urgent replanning remains deterministic.

## Save and resume a plan

- Added optional local SQLite checkpoints keyed by plan ID. Only the plan version, date, scheduling inputs, proposed blocks, and source references enter checkpoint state. OAuth tokens, source contents, and model prompts stay outside it.
- Simulated checks reopened a checkpoint, rejected a conflicting save, and moved prep after a new Calendar conflict before adding Jira. The test also verified private file permissions.
- A live replay saved version 1 in one Python process. A second process reopened it, used the cached Google login to recheck Calendar, and saved version 2. Prep stayed at 09:00–09:30 IST, and KAN-2 was added at 09:30–10:15 IST. Calendar, Gmail, and Jira records were left untouched.

## Calendar approval preview

- A local CLI previews scheduled blocks as proposed Calendar additions. Each review records exact titles, timestamps, the primary-calendar target, and a plan version. Approval or rejection requires the review ID, and a new plan version invalidates the previous decision.
- Five offline regression tests covered exact preview fields, approval persistence and retries, rejection, stale-review invalidation, and empty plans. The CLI also created a pending preview from the saved live demo plan. No external API was called, and no decision was recorded for the live demo.

## Apply one approved Calendar event

- Added an explicit Calendar apply command. It requires the current approved review and an exact Calendar ID, requests the owned-events write scope, checks availability, and records stable event IDs locally. It reconciles an identical existing event on retry and stops if a previously recorded event is missing or changed.
- Nine offline tests passed for local review and apply, including stale and pending review guards, conflict detection, idempotent retries, and a removed event.
- After explicit approval, the live test created one event, “Design review prep,” from 09:00 to 09:30 IST on December 31, 2026, on the personal test account's primary Calendar. The retry verified the same event ID without inserting again. The write OAuth grant was used for this session only.

## Local planner UI

- Added a loopback-only FastAPI page for opening saved plans, creating a plan, revising it, and reviewing proposed Calendar changes. The local server calls the existing planner and Calendar commands. Browser requests never receive the OAuth client file, tokens, or Jira credentials.
- Thirteen offline tests passed, including checks for cross-origin requests and separating approval from Apply. Chrome rendered the existing saved plan and its applied review. The running UI API generated a fresh plan, revised it using live Calendar availability, and produced a pending preview with two additions. No Calendar write was requested during UI verification.

## Busy-workday test data

- Added a single seed script for 12 synthetic Jira issues and 10 Google Calendar events. The sample includes two missing Jira estimates, mixed priority and due dates, and two intentional pairs of overlapping events.
- Verified locally that the same Jira batch does not repeat confirmed or ambiguous creates, an interrupted Calendar seed can resume with its own verified overlapping events, and unrelated calendar conflicts still block apply. The batch was previewed and tested with simulated providers. No external records were created.
- The initial January 4 Jira attempts returned HTTP 401. The dedicated write token lacked scope for the metadata read, so the seeder now uses the existing read token for lookups and the dedicated write token for creation. The approved retry created and independently verified all 12 issues, `KAN-4` through `KAN-15`. Jira's create screen accepted priority and due date, and the seed descriptions carry the intended effort because that screen lacks time tracking.
- The current planner checks live Calendar availability and reads one Jira issue. Reading and prioritizing the seeded Jira backlog is still part of the bounded planner milestone.

## Bounded tool loop

- Added an opt-in LangGraph decision/read loop using Ollama native tool calls. It allows up to three decision rounds and four read calls. The fixed workflow remains the default. Python validates issue keys, uses source estimates, and schedules around Calendar busy blocks. The UI activity shows names, status, and latency for tool calls.
- A live January 4 replay chose Calendar, the full seeded Jira backlog, and Gmail. It placed design-review prep and three Jira tasks, reported seven tasks that did not fit, and asked for two missing estimates. The verified proposal is saved as `react-verified-2027-01-04`. A separate afternoon request for KAN-8 used only Calendar and the individual Jira issue and placed KAN-8 at 13:00–13:25 IST.
- Twenty-three offline tests passed. They cover budget enforcement, duplicate and invalid calls, unavailable tools, explicit prep, and unverified issue keys. No Calendar changes were made by the tool loop. The planner still needs task-specific estimate updates, richer scheduling preferences, and evaluation against a broader request set.

## Meeting-prep worker

- The planner can delegate an explicit design-review preparation request to a worker with its own structured prompt. The worker sees the designated read-only email and relevant local notes, and the planner owns scheduling.
- In the live run, Jira and Gmail reads were unavailable. The worker produced a brief from local notes and the planner placed a conflict-free prep block at 10:45–11:15 IST. A successful live Gmail handoff is still unverified. Offline checks exercise the no-evidence fallback, Jira-only tool selection, and note citations.
- The live retry verified the Gmail handoff. The brief included an exact excerpt from the designated dummy message and a link to it. Python checks the excerpt against the retrieved snippet before printing it.

## Read-only Jira MCP integration

- Added a local stdio server exposing one tool, `get_jira_issue`. The client discovers it and validates the structured result. The server receives only the Jira read credentials. The planner can select this transport with `--jira-read mcp`; direct reads remain the default and still serve the full backlog.
- The standalone live comparison returned matching data for `KAN-8` through the direct Jira API and MCP, including the 25-minute estimate and source link. Offline checks cover discovery, rejecting out-of-project issue keys, and a simulated Jira outage.
- The live planner used Calendar and the MCP single-issue lookup to propose 13:00–13:25 IST for KAN-8. It left external records untouched. Twenty-eight offline tests passed across the existing suite and the new MCP and Gmail checks.
- Atlassian's hosted MCP endpoint advertised `getJiraIssue` and discovered the personal test site with the existing token. A live lookup of `KAN-8` was denied because the site does not permit API-token authentication for that tool. The hosted route still needs OAuth consent or an administrator-approved API token with the hosted Jira read scope. The verified local MCP route continues to work.
