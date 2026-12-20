# Stored dashboard and device results — #41

This increment builds on merged accounts/settings (#16), ingestion (#17) and replay (#18), at `dev` commit `ea2f50b`. It adds authenticated projections over the readings actually stored by ingestion. It does not copy public demo JSON into a signed-in household.

## Endpoint handoff

Use the signed-in session with `credentials: include` and the existing exact-origin configuration. These are read-only GET operations; ownership is checked on every request. Paths are relative to `/api/v1/households/{householdId}`:

| Path | Query | Result |
|---|---|---|
| `/overview` | Required `start`, `endExclusive`; `resolution=day|hour` (default day); `sampleRunId` for synthetic data | Overview with matched selected energy, trend and contributions; separately labelled current power, elapsed-day energy, settings and device/collector states. |
| `/consumption` | Same query, optional owned `deviceId` | Household selected energy, trend and contributions; device detail returns selected energy and trend without misleading household contributions. |
| `/device-status` | `sampleRunId` for synthetic data | Operational `{meta,devices,collector}` projection identical to the overview's operational fields at the same source clock. |
| `/devices` | Existing registration query, with `sampleRunId` | Preserves registration fields and adds the same operational states for the selected run. Calls without a run retain the registration-list behavior. |

Example: `GET /api/v1/households/{id}/overview?sampleRunId=my-run&start=2026-10-18T00%3A00%3A00%2B03%3A00&endExclusive=2026-10-25T00%3A00%3A00%2B03%3A00&resolution=day`.

Select a single owned synthetic run explicitly. Omitting `sampleRunId` selects physical-device streams only; it never guesses a synthetic run or combines runs. Multiple household monitors in the selected source are rejected rather than silently chosen. Unknown, reset or foreign runs/devices/households return 404; absent sessions return 401. Future, reversed or oversized periods return 422. Existing hourly 31-day and daily 366-day caps apply.

Metadata includes settings revision and per-device reading revisions, `sampleRunId`, source, timezone, request ID and source `asOf`. Synthetic responses are labelled. Completed replays keep their frozen source clock; viewing old synthetic data on a later wall-clock date does not falsely mark it offline. Point readings exclude observations ahead of that clock. The response is assembled in one database snapshot, including settings and status. Physical freshness remains explicitly unknown until a model-specific profile is approved; physical collection still needs #4 hardware.

## Calculation and missing-data behavior

Reuse the approved persisted-counter coverage engine: adjacent compatible counters within the same epoch establish deltas; crossing a reset or a requested boundary without sufficient observations leaves a gap. No allocation into unsupported chart buckets is invented. Daily buckets follow the saved household timezone; selected energy, trend and contribution periods agree.

Household energy already includes appliance energy. The remainder is calculated only when all selected household/appliance coverage is complete; incomplete coverage or a negative remainder returns null with a reason. Shares require complete compatible coverage and a positive household denominator. Actual zero energy stays 0. A missing appliance does not erase independent household results. Historical interval energy remains usable even if its device is stale now.

Current power includes the latest observation/receipt and recorded status. Stale power is explicitly a last-recorded value, not evidence of current load. Device staleness and collector unreachability reuse #18's existing status logic (30s and 180s on the simulation clock). Unknown queue depth stays null. A request error is not reported as device disconnection.

Costs, forecasts and budget warnings remain typed unavailable results, with `cost_service_pending` / `forecast_service_pending`, until #45/#46 are implemented. Saved budget/settings remain available. This backend change does not migrate Miray's frontend to private endpoints or finish #23/#47; public mock behavior is preserved.

## Verification

The new integration suite runs real owner registration, ingestion and simulation replay using isolated SQLite databases. It verifies all five replay scenarios (normal, missing, disconnect, recovery, duplicate), source-clock status, matching coverage and contributions, period changes, genuine zero, missing appliance values, two-account/anonymous access, source/run isolation, invalid ranges and persistence across application restart.

A full seven-day seeded run is imported through #17 via #18 and replayed with its own fake pacing clock. Weekly/day totals, buckets, individual contributions and remainder are compared with independently generated profile counter differences. Speeding the test clock does not bypass ingestion or insert expected database readings directly.

Run from `backend` after the existing dependency setup:

```sh
.venv/bin/python -m pytest tests/test_stored_dashboard.py -q
.venv/bin/python -m pytest -q
```

Windows: use `.\.venv\Scripts\python.exe`. No new package or migration is required. Verification passed: **8 new integration tests and 223 total backend tests**, with one existing Starlette/httpx deprecation warning. The full seven-day run stores 40,324 history observations plus the live phase through the real ingestion interface.

## Queue assessment

- #41 is the independent backend increment enabled by merged #17/#18; this change is ready for technical review after its checks pass. Miray can use the endpoint handoff above for #22/#23.
- #16 implementation is already merged in PR #43. Its remaining integration review is tied to Miray's open PR #51 and #21; no human sign-off is fabricated here.
- #45 is the next backend increment, built on these reviewed stored aggregates. It must apply the approved baseline/model evidence and tariff-effective-period rules; a stipulated November fixture is not an executed forecast.
- #46 needs #45's cost/forecast results before budget warning integration can be completed.
- #4 still requires physical hardware/API access. #48's full acceptance journey needs the outstanding services and frontend integration. Neither is completed by stored dashboard results.

Personal issue comments are deliberately kept outside the repository. No task is closed, board state changed or pull request merged by this increment.
