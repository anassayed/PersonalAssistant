# Personal Workday Assistant

The first milestone is a command-line smoke test for OpenAI's gpt-oss 20B model through the local Ollama runtime. See [PROGRESS.md](PROGRESS.md) for verification results.

## Run on macOS

1. Open the [official Ollama installer](https://ollama.com/download/mac), mount the disk image, and drag Ollama to Applications. Launch Ollama and follow any prompt to enable its CLI. If the CLI is unavailable on your shell path, use `/Applications/Ollama.app/Contents/Resources/ollama` in place of `ollama`. [Ollama installation guide](https://docs.ollama.com/macos)
2. Check the runtime, installed models, and storage. Pull the model if it is absent from the list. The download is approximately 14 GB, and Ollama stores it under `~/.ollama` by default. [Model listing](https://ollama.com/library/gpt-oss:20b)

   ```zsh
   ollama --version
   ollama list
   df -h "$HOME"
   ollama pull gpt-oss:20b
   ```

3. From the project folder, install the locked Python dependencies with `uv` and run the test.

   ```zsh
   cd "/Users/a212769100/Project Upload Cleaned/PersonalAssistant"
   uv sync --locked
   uv run --locked python smoke_test.py
   ```

The default endpoint is `http://localhost:11434`. Override it with `--host` or `OLLAMA_HOST` and select an installed model with `--model` or `WORKDAY_MODEL`. The default model and request settings target local `gpt-oss:20b`.

On the project Mac, the manually imported model is registered as `gpt-oss:20b-local`. To run against that import, use `uv run --locked python smoke_test.py --model gpt-oss:20b-local` from the project folder.

## What the smoke test checks

- **Ordinary inference.** Checks a short, predictable final answer.
- **Tool round trip.** The model requests a local function. Python checks the tool name and arguments, runs the function, and sends its fresh reference code back to the model. The final answer must match that code. [Ollama tool calling](https://docs.ollama.com/capabilities/tool-calling)
- **Structured output.** The same Pydantic model supplies a JSON schema to Ollama and validates the returned JSON. The script also checks that the values match the requested focus block. [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs)

The smoke test limits each request to a 4,096-token context and 512 generated tokens. It prints client wall time, server timings, and token counts when available. The first request can include model loading. A failed check produces a nonzero exit status. [Ollama usage metrics](https://docs.ollama.com/api/usage)

## Prepare personal Google access

1. Sign in to Google Cloud with the personal Google account whose Gmail and Calendar you want the app to read. Use Personal mode onboarding to create a project and a **Desktop app** OAuth client. Personal mode is tied to the account that creates it. [Personal mode onboarding](https://console.cloud.google.com/auth/overview/personal)
2. Enable the **Gmail API** and **Google Calendar API** in the same project. [Google API Library](https://console.cloud.google.com/apis/library)
3. Download the OAuth client JSON when Google displays it. Keep it in local credential storage outside the project and out of chat. The app will ask you to authorize through your browser when the read-only integration is ready. [Google's desktop OAuth guide](https://developers.google.com/identity/protocols/oauth2/native-app)

The initial read will use `https://www.googleapis.com/auth/gmail.readonly` for inbox search and retrieval, and `https://www.googleapis.com/auth/calendar.events.owned.readonly` for events on your primary calendar. Access to events on shared calendars can be considered once needed. [Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes) · [Calendar scopes](https://developers.google.com/workspace/calendar/api/auth)

Run the primary Calendar access check from the project folder with your downloaded Desktop OAuth JSON:

```zsh
uv run --locked python calendar_smoke_test.py --client "/path/to/client_secret.json"
```

Complete the consent screen in the browser using the intended test account. The check requests at most one event ID and prints only access and event availability. It keeps the token in memory for the duration of the check.

To check Gmail, run `uv run --locked python gmail_smoke_test.py --client "/path/to/client_secret.json"`. Gmail requests separate consent and checks the mailbox profile without retrieving messages or displaying profile fields. To also search for a dummy message, add `--subject "Workday smoke test"`. The search requests only a matching message ID and prints whether a match exists.

## Check personal Jira access

Create a scoped Jira API token for your personal Atlassian account with the read-only `read:jira-work` scope documented for the project and issue APIs. From the project folder, run the command below and enter the account email and token at the local terminal prompts. The token input is hidden. [Atlassian token setup](https://support.atlassian.com/atlassian-account/docs/manage-api-tokens-for-your-atlassian-account/) · [Jira issue API](https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issues/#api-rest-api-3-issue-issueidorkey-get)

```zsh
uv run --locked python jira_smoke_test.py
```

The check defaults to the personal Jira site and issue `KAN-2`. It makes read requests for the project and the single issue, then reports whether an original estimate exists. Use `--site` and `--issue` for another test site or issue.

## Run the read-only planning demo

Run from the project folder with local Jira credentials in `.env` and the Desktop OAuth client file:

```zsh
uv run --locked --env-file .env python workday_demo.py \
  --client "/path/to/client_secret.json" --date YYYY-MM-DD
```

The demo uses your primary calendar, a Gmail subject phrase of `Workday smoke test`, and Jira issue `KAN-2`. The Calendar event title defaults to `Design review`. Set `--meeting` or `--subject` if your test data uses a different value. If the review is a day task with no fixed time, add `--day-task`. In that mode, the review title is a user input and the Calendar API supplies availability. The date defaults to today in IST.

LangGraph reads the sources, computes conflict-free prep slots, asks local Ollama to choose one, and validates that selection. The demo uses a full-day IST window of 09:00–18:00, including elapsed hours, with 30 minutes of prep by default. Use `--prep-minutes` to change the duration. An issue without an estimate stays unscheduled. The workflow makes only read requests and does not persist or export traces. [LangGraph Graph API quickstart](https://docs.langchain.com/oss/python/langgraph/quickstart)

To replay follow-ups, add `--jira-minutes 45 --urgent-minutes 90`. The CLI shows the initial prep block, the changes after applying the Jira estimate, and the changes after adding the urgent task. The urgent task gets the first available slot. Prep and Jira keep their previous slots when those slots still fit. With follow-up options, today's proposals begin at the current time by default. Pass `--from-time 09:00` to replay the full workday. Estimates supplied through the CLI apply only to that run.

Add `--reuse-google-login` to the planner command to approve Gmail and Calendar together once, then reuse the grant on subsequent runs with the same Desktop client and scopes. The planner saves a refresh token as plaintext in a user-only file under `~/Library/Application Support/Personal Workday Assistant/`, outside the repo. It uses the saved token to get a fresh access token from Google without opening the browser. Expired or revoked grants require fresh consent. Omit the flag for a session-only login. [Google desktop OAuth and refresh tokens](https://developers.google.com/identity/protocols/oauth2/native-app)

### Use local preferences and notes

Run the same demo once without notes and once with `--notes notes.example.json`. The example contains synthetic notes, including a preference for design-review prep between 11:00 and 12:00 IST. Each run reads current availability for the selected test date. The retrieval step ranks notes by keyword overlap with the request and review title. It sends at most two matches to local Ollama and checks that each citation points to a retrieved note. Preferences can guide the initial choice among valid slots. Follow-up scheduling still uses the availability and priority rules.

For your own preferences, use a local JSON file with the same `id`, `title`, and `text` fields. Keep personal notes outside the repo or in the ignored `.workday/` folder and pass the path through `--notes`.

### Save and resume a plan

Add `--save-plan review-demo` to your initial planner command. Use a new ID for each plan. For a repeatable test, add `--from-time 09:00` to replay the day from 09:00 IST. Then exit the process and run:

```zsh
uv run --locked python workday_demo.py --client "/path/to/client_secret.json" \
  --reuse-google-login --resume-plan review-demo --jira-minutes 45
```

LangGraph uses the plan ID as its thread ID in the local SQLite checkpoint file at `.workday/plans.sqlite`. Resume uses the saved date and reads Calendar again before adding the estimate or urgent issue. It shows what changed and saves a new version. It does not need your Jira token for this step because the CLI supplies follow-up estimates. Use `--urgent-minutes` for an urgent follow-up. A plan from a past date requires an explicit replay time, which can come from the original saved plan.

The checkpoint contains proposed blocks, estimates, and source references. OAuth credentials, email text, raw service responses, and full graph state stay outside the database. The database is private to your user and excluded from Git. [LangGraph checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers)

### Preview and decide on Calendar additions

```zsh
uv run --locked python calendar_review.py preview review-demo
```

The preview shows the saved plan version and each proposed event's title, target calendar, start time, and end time. After checking those details, use the approval or rejection command printed with that review ID. The decision is recorded locally without requiring Google credentials. Revising the plan makes the old review ID stale and requires a new preview and decision.

### Apply an approved change to the test calendar

When creating the preview for a future-dated test plan, give it the exact Calendar ID from **Settings → Integrate calendar**:

```zsh
uv run --locked python calendar_review.py preview review-demo --calendar-id "test-account@example.com"
```

Review and approve the resulting version. Then pass the same review ID to:

```zsh
uv run --locked python calendar_review.py apply review-demo "REVIEW_ID" \
  --client "/path/to/client_secret.json"
```

Apply requests owned-calendar event access separately from the read-only OAuth flow. It verifies the approval, checks the target calendar for conflicts, and creates only the reviewed events. Each addition gets a stable Google Calendar event ID. A retry verifies an existing matching event before attempting a new insert. It stops if an event previously recorded by the app is now missing or has changed. If a multi-event attempt stops partway through, the confirmed additions stay in Calendar and are recognized on retry. Another calendar client can still make changes between the conflict check and insert. [Google Calendar event insert](https://developers.google.com/workspace/calendar/api/v3/reference/events/insert)

## Open the local planner UI

```zsh
uv run --locked --env-file .env python workday_ui.py \
  --client "/path/to/client_secret.json" \
  --calendar-id "test-account@example.com"
```

Open [the planner](http://127.0.0.1:8765). Use **New** to create a plan with the demo inbox subject, primary Calendar, and KAN-2. A saved plan can be revised with a Jira estimate or urgent task duration. The Calendar panel shows the exact additions. **Approve** records your decision, and **Apply to Google Calendar** is the separate write action.

The UI only serves loopback requests. The browser calls the local Python server, and Python reuses the Desktop OAuth flow and CLI code. Google credentials stay server-side. Write consent remains session-only unless you start the server with `--reuse-write-login`. For a hosted version, create a separate Web application OAuth client for that deployment.

## Seed a busy synthetic workday

Preview the batch for a future test day. This prints 12 synthetic Jira issues and 10 Calendar events, including two overlapping pairs. It contacts neither service.

```zsh
uv run --locked python seed_workday.py preview --date 2027-01-04
```

To create the Jira batch after reviewing it, set `JIRA_EMAIL`, a read token in `JIRA_API_TOKEN`, and a separate write-enabled token in `JIRA_SEED_API_TOKEN` in your environment or ignored `.env`. The seeder uses the read token for metadata and duplicate checks and the write token for issue creation. The test project defaults to `KAN`. The approval code is tied to the date, project, issue type, and batch contents. Jira fields depend on the create screen. The description and seed labels preserve the intended priority, due date, and effort when the corresponding fields are unavailable. [Jira create issue API](https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issues/#api-rest-api-3-issue-post)

```zsh
uv run --locked --env-file .env python seed_workday.py apply-jira \
  --date 2027-01-04 --approve-jira "CODE_FROM_PREVIEW"
```

The Calendar batch uses the existing approval process. Prepare a local review for an exact Calendar ID, then use the printed approve and apply commands. The review shows all event times and marks the batch as intentionally overlapping. Only overlaps within that seed batch are allowed. An unrelated busy event on the target calendar blocks apply.

```zsh
uv run --locked python seed_workday.py prepare-calendar \
  --date 2027-01-04 --calendar-id "test-account@example.com"
```

Jira issues and Calendar events carry a `[Seed]` title prefix. Jira also gets a date label such as `workday-seed-2027-01-04`. The Jira journal keeps a retry from duplicating a known issue or repeating a create whose outcome is unknown. Calendar retries match the existing approved event IDs. Use the bounded agent mode below to rank the seeded Jira backlog.

## Try the bounded agent loop

The fixed workflow remains the default. Choose **Let the agent choose tools** when creating a plan in the browser, or pass `--agent-loop` on the CLI:

```zsh
uv run --locked --env-file .env python workday_demo.py \
  --client "/path/to/client_secret.json" --reuse-google-login --agent-loop \
  --date 2027-01-04 --from-time 09:00 --meeting "[Seed] Design review" \
  --request "Prioritize the open seeded Jira backlog and make time to prepare for the design review." \
  --save-plan agent-demo
```

LangGraph gives Ollama at most three tool decision rounds and four read requests. The tools read the selected day's Calendar, one Jira issue, the labeled seed backlog, or the dummy review email. The backlog defaults to the workday's date. Use `--seed-date` to select a different existing batch. The tool trace shows the name, status, and elapsed time. Python checks the selected issue keys against what was read, computes conflict-free slots, and reports tasks that need estimates or do not fit. Existing approval and Apply commands handle Calendar writes. [LangGraph agent quickstart](https://docs.langchain.com/oss/python/langgraph/quickstart)

For an explicit design-review preparation request, the agent can delegate a brief to the meeting-prep worker. Add `--notes notes.example.json` to give it the example checklist. The worker uses one extra local model call and returns prep tasks, open questions, and note references. The planner still schedules from verified Calendar availability if the worker is unavailable.

### Try the Jira MCP lookup

The local MCP server exposes one read-only tool, `get_jira_issue`. The client starts it as a child process, discovers the tool over stdio, and uses the existing Jira read account. Compare the MCP and direct results for one test issue:

```zsh
uv run --locked --env-file .env python jira_mcp_client.py --issue KAN-8 --compare-direct
```

Add `--jira-read mcp` to a planner run with `--agent-loop` to use MCP for single-issue lookups. The direct route is still the default, and the Jira backlog reader remains direct. This server has no Jira write tools. [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)
