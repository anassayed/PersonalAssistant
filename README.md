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

## Check personal Jira access

Create a scoped Jira API token for your personal Atlassian account with the read-only `read:jira-work` scope documented for the project and issue APIs. From the project folder, run the command below and enter the account email and token at the local terminal prompts. The token input is hidden. [Atlassian token setup](https://support.atlassian.com/atlassian-account/docs/manage-api-tokens-for-your-atlassian-account/) · [Jira issue API](https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issues/#api-rest-api-3-issue-issueidorkey-get)

```zsh
uv run --locked python jira_smoke_test.py
```

The check defaults to the personal Jira site and issue `KAN-2`. It makes read requests for the project and the single issue, then reports whether an original estimate exists. Use `--site` and `--issue` for another test site or issue.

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
