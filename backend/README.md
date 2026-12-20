# WattWise backend

The backend serves persistent account and household settings, authenticated reading ingestion, synthetic household replay, stored-reading dashboard projections, energy-only costs, cycle forecasts, budget evidence, and opt-in public fixture responses. PostgreSQL targets the integrated demonstration. SQLite supports local development. [Design review](https://github.com/AhmedISatti03/WattWise/blob/6b3cae4/docs/backend/ahmed-review-response-v1.md) · [Foundation acceptance](https://github.com/AhmedISatti03/WattWise/issues/15#issuecomment-7231560010)

Read the [design proposal](../docs/backend/design-proposal.md), [decision log](../docs/backend/decision-log.md), [draft shared contract](../docs/api/frontend-contract.md), and [task mapping](../docs/backend/task-mapping.md). The uploaded backend handoff v1.0 is byte-identical to the committed Word document; its finalized text was preserved.

## Requirements

Python **3.12 or newer** (tested on 3.12.14). SQLite is included with Python and provides the portable smoke-test profile. The local PostgreSQL profile uses PostgreSQL 17. Use a complete repository checkout to serve the mock example files.

Runtime and test versions are pinned in `requirements.lock` with platform markers for Windows. `uv.lock` provides the corresponding resolver lock; uv is optional for running the project. Current lock includes test/build tooling for local review, not a minimal production deployment.

## Quick start — Windows PowerShell

Run from the repository's `backend` directory:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
.\.venv\Scripts\python.exe -m pip install --no-deps --no-build-isolation -e .
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn wattwise.main:create_app --factory --host 127.0.0.1 --port 8100
```

No PowerShell activation-policy change is needed because these commands invoke the virtual environment's Python directly. Install Python 3.12 first if `py` is unavailable. PostgreSQL and Docker are not needed for this SQLite profile. Do not commit `.env` or database files.

## Quick start — macOS/Linux

```sh
cd backend
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pip install --no-deps --no-build-isolation -e .
cp .env.example .env
.venv/bin/python -m alembic upgrade head
.venv/bin/python -m uvicorn wattwise.main:create_app --factory --host 127.0.0.1 --port 8100
```

Migrations are deliberately separate from server startup. SQLite relative paths resolve beneath `backend`, not the caller's current directory. The default database is `backend/var/wattwise.db`, ignored by Git. Existing environment variables override `.env` values; inspect your selected configuration if changing `.env` appears ineffective.

## Check the service

- [Liveness](http://127.0.0.1:8100/api/v1/health/live): process responding, even before migration.
- [Readiness](http://127.0.0.1:8100/api/v1/health/ready): database responds and has the expected migration and tables. Returns 503 for a missing schema or database failure.
- [Interactive API documentation](http://127.0.0.1:8100/docs): actual implemented routes only.

In another terminal, verify that a temporary service-metadata record survives reopening the database:

```sh
.venv/bin/python -m wattwise.verify_database
```

On Windows use `.\.venv\Scripts\python.exe -m wattwise.verify_database`. The command deletes only its uniquely named verification record after checking it; no user-data reset is exposed.

## Account and settings integration (#16 and #21)

Run `alembic upgrade head` after updating an existing database. In local HTTP development, use `http://localhost:5173` for Vite and `http://localhost:8100` for the API. The example `.env` enables `WATTWISE_ALLOW_INSECURE_LOOPBACK` for this setup. With that switch disabled, account and settings requests require HTTPS. Set `WATTWISE_CORS_ORIGINS` to the exact frontend origins. The browser uses `credentials: "include"` for `/api/v1` account and household calls.

1. `POST /accounts` registers an account. `POST /sessions` signs in and returns the CSRF token. Keep the token in memory. Use `GET /session` after reload to recover it and read the current `householdId`.
2. Use `POST /households` to save partial setup when the account has no household. Send `X-CSRF-Token` on authenticated writes. Use `GET /households/{id}` to restore the saved values and revision.
3. Save subsequent edits with `PATCH /households/{id}`. Send the last confirmed revision and changed fields. On a 409, reload confirmed values and keep the user's edit draft available to reconcile and retry.
4. Restart the API and reload the same household. Use `DELETE /session` to sign out and clear private frontend state. A second account receives 404 for the first account's household URL.

Sign-in allows ten attempts per client IP in a rolling 60-second window per API process. HTTP 429 returns `Retry-After` and `error.retryAfterSeconds`. See the [shared contract](../docs/api/frontend-contract.md#3-endpoints-and-ownership) and [example request bodies](../docs/api/examples/v0.1/settings/).

## Collector ingestion and reading verification (#17)

Run `alembic upgrade head` before testing against an existing accounts database. Use a household owner session to provision a collector, assign devices and register a clock and reset schedule for synthetic data. The collector submits batches using its separate bearer credential. Retrieve committed readings or check supported counter intervals using the owner session. See the [provisioning walkthrough and executable request sequence](../docs/api/examples/v0.1/ingestion/).

Run `python -m pytest tests/test_ingestion.py -q` from `backend` to verify the seven sample batches, restart persistence, access control, failure recovery and reading coverage. Physical reset acceptance requires the validated adapter from #4.

## Synthetic household replay (#18)

Run `alembic upgrade head`, start the backend, and create a household through the [account setup flow](#account-and-settings-integration-16-and-21). With the backend virtual environment active, run the following from `backend`. Set `WATTWISE_SIM_EMAIL` to the household owner's email or pass `--email` before the command. The CLI prompts for the password unless `WATTWISE_SIM_PASSWORD` is available in its environment. The default API and Origin are `http://localhost:8100` and `http://localhost:5173`.

```sh
python -m wattwise.simulator create recovery-481 --scenario recovery
python -m wattwise.simulator import recovery-481
python -m wattwise.simulator stream recovery-481 --speed 10
python -m wattwise.simulator status recovery-481
```

The default history is 30 complete days plus a partial day. It uses seed `481` and four streams. For a quick run, pass `--history-start 2026-10-18T00:00:00+03:00 --history-end 2026-10-18T00:03:00+03:00` to `create`. The default replay cutoff is four simulated minutes after the selected history end. Scenario choices are `normal`, `missing`, `disconnect`, `duplicate`, and `recovery`.

- `generate` previews the versioned recipe and measurements as JSON lines. It accepts the seed, scenario and range flags without an API connection.
- `replay <run-id> --speed 1` imports any remaining history and plays the live schedule. Use a fresh run ID with the same recipe to compare a second speed. Use the original run ID to resume a paused or failed run at its stored progress.
- `stop <run-id>` pauses an active run and revokes its writer credential. Run it from another terminal, or press Ctrl+C in the writer terminal. After an interrupted process that left a writer active, run `stop` before resuming.
- `reset-demo <run-id> --confirm-run <run-id>` fences the writer and removes that run's readings. The database reserves the reset ID. Create a different run ID for a new replay.

`status` or `GET /api/v1/households/{id}/simulations/{runId}` shows the persisted clock, run state, device observations, collector contact/heartbeat and stored counts. Read back data using the owner session and the `sampleRunId` filter on `/readings` and `/readings/coverage`. See [scenario timings and expected results](../docs/backend/scenario-definitions.md#implemented-simulator-scenarios) and run `python -m pytest tests/test_simulator.py -q` for automated verification.

## Mock API for frontend development (#12)

Set `WATTWISE_ENABLE_DEMO_API=true` in the local `.env` and restart the backend. Demo routes do not exist when this flag is false. They are public only because all responses are synthetic public examples. Do not deploy this opt-in mock alongside private real-household data.

```text
GET /api/v1/demo/overview?scenario=normal
GET /api/v1/demo/overview?scenario=normal&start=2026-10-27T00:00:00%2B03:00&endExclusive=2026-10-28T00:00:00%2B03:00&resolution=day
GET /api/v1/demo/devices?scenario=device-disconnected
```

Scenarios: `normal`, `empty`, `partial-data`, `device-disconnected`, `error`. The error scenario returns HTTP 503, not a successful dashboard with zero values. Optional `delay_ms=0..2000` lets the frontend exercise loading; invalid scenario/delay returns 422 with field errors. Missing/corrupt fixture files return an actionable 503. Request IDs in headers/metadata identify the actual call; snapshot times stay fixed.

The [fixture examples](../docs/api/examples/v0.1/) use a fixed snapshot of **28 October 2026, 14:30 Europe/Istanbul**. The overview supports the default seven complete days and the last complete day as prebuilt selections. The seven-day trend, selected-period total and contributions agree at 70 kWh (24 + 7 + 13 appliance kWh and 26 other kWh). The one-day selection agrees at 12 kWh (4 + 1 + 2 appliance kWh and 5 other kWh). Both selections show the same present power, today's energy, and fictional cycle cost and forecast. Unsupported periods return a validation error. See the [contract](../docs/api/frontend-contract.md#7-public-development-mock-implemented-boundary) for the supported boundaries and response fields.

These responses do not pass through ingestion, create stored readings, or prove backend calculations. They address the independent mock increment, not #17/#18. Real integrated demo routes must later use authorized stored records and agreed calculation services.

### Frontend connection check

To check the public mock directly from the Vite page's browser console:

```js
fetch('http://127.0.0.1:8100/api/v1/demo/overview?scenario=normal')
  .then(async response => ({ status: response.status, body: await response.json() }))
  .then(console.log)
```

Public fixture requests use credential-free CORS. The default allowed origins are `http://localhost:5173` and `http://127.0.0.1:5173`.

## Optional PostgreSQL profile

Use an existing local database or the included Compose service. For Compose, set a local password in the shell or `.env` as `WATTWISE_POSTGRES_PASSWORD`; choose it yourself and keep it out of Git. Then:

```sh
docker compose up -d --wait database
```

The database binds only `127.0.0.1:5433` and persists in a named volume. Configure `WATTWISE_DATABASE_URL=postgresql+psycopg://wattwise:YOUR_URL_ENCODED_PASSWORD@127.0.0.1:5433/wattwise`, run `alembic upgrade head`, start the backend and check readiness. URI-encode special password characters; never paste the real connection URI into reports. The SQLite URL remains the no-Docker option.

Run the same `wattwise.verify_database` command in this configuration. `docker compose stop database` retains data; `docker compose start database` resumes it. Removing a volume destroys records, so this guide does not suggest that as a routine restart/reset step.

## Tests

```sh
.venv/bin/python -m pytest -q
.venv/bin/python -m pip check
```

Windows: substitute `.\.venv\Scripts\python.exe`. Tests use isolated temporary SQLite files, not your configured household database. They verify migration idempotence/downgrade/re-upgrade, metadata persistence across engine/application recreation, readiness failures, explicit mock gating, scenario schema/content, coherent worked values, timestamp bounds, sanitized errors and CORS.

Ahmed's independent #15 verification covered Linux and SQLite. The [local work report](../docs/backend/work-report.md) records earlier PostgreSQL checks and their scope. [Independent verification](https://github.com/AhmedISatti03/WattWise/issues/15#issuecomment-7231560010)

## Layout and next steps

```text
backend/
  src/wattwise/       app factory, configuration, health/mock routes, database check
  migrations/        explicit versioned Alembic history
  tests/             request, mock-contract and migration tests
  requirements.lock  cross-platform pinned local-review dependencies
  uv.lock            resolver lock
  compose.yaml       optional local PostgreSQL service
docs/api/            proposed contract, schema and JSON examples
docs/backend/        proposal, decisions, scenarios and task mapping
```

The [decision log](../docs/backend/decision-log.md) records the rules for the next ingestion and replay work. The account/settings integration checkpoint is tracked under #16 and #21. Issue #4 requires physical plug access.

## Costs, forecasts and budget warnings (#45/#46)

See the [finance endpoint handoff and November reference command](../docs/backend/finance-review.md). The default computes the retained seven-day baseline over stored readings; explicit synthetic reference mode labels the stipulated WW-SYN-001 forecast. The same authorized result supplies overview and billing/warning evidence endpoints.
