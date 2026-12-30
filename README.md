# Voice AI Patient Registration

Call a phone number, talk to Clara, and be registered as a patient. She collects and checks the
standard U.S. demographic fields, reads them back, and saves them only once the caller says yes.
The records are available through a REST API and a small dashboard.

| | |
|---|---|
| **Phone number** | **+1 (843) 892-1530** (U.S. callers only; see the dashboard for a browser call) |
| **API base URL** | https://voice-agent-rosy-omega.vercel.app ([interactive docs](https://voice-agent-rosy-omega.vercel.app/docs)) |
| **Dashboard** | The base URL itself. It also has a call button for anyone who cannot dial a U.S. number |

Please use fictional details only.

## Architecture

```
Caller ── phone or browser ──> Vapi: speech-to-text, LLM, text-to-speech, turn-taking
                                 │  tool calls and end-of-call report (shared secret)
                                 ▼
                       app/voice/webhook.py     the only server module that knows Vapi's format
                       app/voice/tools.py       what the agent can do
                                 │
REST clients, dashboard ──> app/api ──> app/services ──> app/models ──> PostgreSQL or SQLite
                                 │
                       app/validation.py        one set of field rules for voice and REST
```

| Path | Responsibility |
|---|---|
| `app/voice/prompt.py` | System prompt, in sections, with the reasoning for each in comments |
| `app/voice/assistant.py` | Voice, transcription, turn-taking and tool definitions, as code |
| `app/voice/tools.py` | Conversation logic: drafts, saving, returning callers, booking |
| `app/services/` | Data access shared by the REST API and the agent |
| `app/api/` | HTTP routes, API key check, error envelope |
| `app/static/` | Dashboard in plain HTML and JavaScript, built with [Vivid](https://vivid.vonage.com), Vonage's design system. No build step |
| `scripts/` | Provision Vapi, chat with the agent by text, add seed data |

### The main design decision: the server owns the state

The LLM does not hold the form in its memory. It sends each answer to `save_answers` as it hears
it. The server validates the answer, stores it on that call's draft, and replies with everything
collected, any problems, and what is still needed. `save_patient` takes no patient data at all; it
commits the draft. As a result:

- **What was read back is what gets saved.** The model never retypes a phone number at the end.
- **Out-of-order answers and corrections need no special handling.** Each one updates the draft.
- **A bad value gets a specific re-prompt.** The other answers in the same sentence are kept.
- **A dropped call loses nothing.** The partial answers stay on the call record for staff.

### Tech choices

| Choice | Why |
|---|---|
| **Vapi** | Handles telephony, interruptions and streaming audio, so the time went into the conversation and the data. It also issues a U.S. number |
| **GPT-4.1** | A non-reasoning model with dependable tool calling, which suits a live call. Can be changed with an env variable |
| **Deepgram Flux, multilingual** | Hears English and Spanish in one call, with no language menu. Nova-3 `multi` could not be limited to those two, and heard accented English as Hindi in a test call |
| **FastAPI and Pydantic** | Typed validation, and API documentation for free |
| **SQLAlchemy** | The same code runs on SQLite locally and Postgres in production |

## Run it locally

Needs Python 3.12 or later. Commands are for PowerShell; on macOS or Linux, activate with
`source .venv/bin/activate`.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
copy .env.example .env      # then set VAPI_WEBHOOK_SECRET
python -m scripts.seed      # optional: two fictional patients
uvicorn app.main:app --reload
pytest
```

The tests use a temporary SQLite file. Set `TEST_DATABASE_URL` to an **empty, disposable** Postgres
database to run them there instead; they delete all rows.

## Deploy

1. Push this repository to GitHub and import it at [vercel.com/new](https://vercel.com/new).
2. In the project's Storage tab, add a Neon Postgres database. This sets `DATABASE_URL`.
3. Add `VAPI_WEBHOOK_SECRET` (and `API_KEY`, if you want one) to the project's environment
   variables, then redeploy. Tables are created on first start.
4. In your local `.env`, set `VAPI_API_KEY` (the private key), `PUBLIC_BASE_URL` and the **same**
   `VAPI_WEBHOOK_SECRET`. Then create the assistant and the phone number:
   ```powershell
   python -m scripts.provision_vapi
   ```
   It is safe to run again after changing the prompt.
5. Add the printed `VAPI_ASSISTANT_ID` and `CLINIC_PHONE_NUMBER`, plus your `VAPI_PUBLIC_KEY`, to
   Vercel and redeploy. The dashboard then shows the number and the browser call button.

To test the deployed agent by text, set `VAPI_ASSISTANT_ID` in `.env` and run
`python -m scripts.chat`.

### Environment variables

| Variable | Where | Purpose |
|---|---|---|
| `DATABASE_URL` | Server | Postgres or SQLite URL. Defaults to `sqlite:///./patients.db` |
| `VAPI_WEBHOOK_SECRET` | Server and local | Authenticates Vapi. Webhooks are refused if it is empty |
| `API_KEY` | Server | Optional. Requires `X-API-Key` on `/patients` and `/calls` |
| `CLINIC_NAME`, `CLINIC_TIMEZONE` | Server and local | Used in the greeting and for appointments |
| `CLINIC_PHONE_NUMBER`, `VAPI_PUBLIC_KEY`, `VAPI_ASSISTANT_ID` | Server | Shown on the dashboard; safe in a browser |
| `VAPI_API_KEY`, `PUBLIC_BASE_URL` | Local only | Used by the provisioning script |
| `VAPI_AREA_CODE`, `VAPI_PHONE_NUMBER_ID`, `VAPI_LLM_PROVIDER`, `VAPI_LLM_MODEL` | Local only | Optional overrides |

## REST API

| Method | Path | Notes |
|---|---|---|
| `GET` | `/patients` | Filters: `last_name`, `date_of_birth`, `phone_number`. Paging: `limit`, `offset` |
| `GET` | `/patients/{id}` | |
| `POST` | `/patients` | Returns 201 and the record |
| `PUT` | `/patients/{id}` | Partial. `null` clears an optional field |
| `DELETE` | `/patients/{id}` | Soft delete |
| `GET` | `/patients/{id}/calls` | Transcripts and summaries linked to the patient |
| `GET` | `/patients/{id}/appointments` | Booked appointments |
| `GET` | `/calls` | All calls, including those that dropped |
| `DELETE` | `/calls/{id}` | Permanently erases a call and its transcript. Always needs `X-Vapi-Secret` |
| `GET` | `/health` | Also checks the database |

Every response is `{ "data": ..., "error": null }` or:

```json
{
  "data": null,
  "error": {
    "code": "validation_error",
    "message": "Some fields are invalid",
    "fields": { "phone_number": "Phone number must have 10 digits, but 3 were given" }
  }
}
```

## When things go wrong

| Situation | What happens |
|---|---|
| Invalid date of birth or phone | The server names the problem, and the agent asks again for only that field |
| Call drops | Answers so far are kept, and the call shows as Incomplete on the dashboard |
| Database write fails | The transaction is rolled back. The agent tells the caller, tries once more, then offers a follow-up |
| Server unreachable | Vapi speaks a fallback apology itself, in English or Spanish |
| Caller starts over | The agent confirms, then clears the draft. Saved records are not touched |
| Save request is repeated | The second one is recognised, so there is no duplicate |
| Answers arrive in parallel | The call's row is locked, so none are lost |
| Caller goes quiet | The agent checks in twice, then ends the call |

## Bonus features

All six are included: returning callers, mock appointment booking, Spanish, transcripts linked to
patients, a dashboard, and automated tests.

A returning caller must give the date of birth on file before anything can be changed, and the
agent never reads stored details aloud beyond the name. Attempts are limited to three per call.

The dashboard is live: open it during a call and the registration form fills in as the caller
speaks. Calls that dropped are marked for follow-up, with whatever was collected.

## Trade-offs and known limitations

- **Free Vapi numbers only accept calls from within the U.S.** Callers elsewhere can use the
  dashboard's call button. An imported number (set `VAPI_PHONE_NUMBER_ID`) removes the limit.
- **Names may contain spaces.** The brief allows letters, hyphens and apostrophes, but that would
  turn away "De La Cruz".
- **Phone checks are lenient.** Ten digits and a plausible area code, so that demo numbers such as
  555-123-4567 work.
- **The REST API is open unless `API_KEY` is set.** That is convenient for review with fictional
  data, and wrong for anything else.
- **The dashboard polls** every 1.5 seconds during a call and every 5 otherwise. That is simpler
  than WebSockets and works on serverless hosting, but would not suit many simultaneous viewers.
  It loads the newest 500 patients and 200 calls.
- **Logs contain patient data**, because the brief asks for the payload to be logged. Audio is not
  recorded.
- **Tables are created at startup.** There are no migrations, so a schema change needs Alembic.
- **Address and insurance details are checked for format only**, not against real-world data.
- **A call links to one patient.** If a caller registers two people, the transcript is attached to
  the last one.

## Next steps

1. Automated conversation tests, with a second LLM playing difficult callers.
2. Resume an incomplete registration when the same person calls back.
3. Address verification, since street names are the hardest thing to hear correctly.
4. Alembic migrations, per-user access control, an audit log, and redacted logs.
