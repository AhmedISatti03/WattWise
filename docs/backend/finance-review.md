# Energy costs, cycle forecasts and budget evidence — #45 / #46

This backend increment is stacked on [PR #52](https://github.com/AhmedISatti03/WattWise/pull/52), the stored-reading dashboard implementation. It implements calculations over the owned #17 streams, using #16's saved settings and the source clock. There are no schema migrations or new dependencies.

## What is available

All paths start `/api/v1/households/{householdId}` and require the normal signed-in account session. Select synthetic data explicitly with `sampleRunId`. Unknown/foreign households, runs and devices return 404; absent sessions return 401. Requests use the existing credentialed CORS configuration.

| GET path | Behavior |
|---|---|
| `/billing-context` | Current configured-cycle cost to date, forecast, budget position and warning/evidence. |
| `/costs` | Default: accrued configured-cycle cost. With both `start,endExclusive`: selected-period household cost. Optional owned `deviceId` selects appliance cost. |
| `/forecast` | Current configured-cycle forecast. Optional `cycleStart,cycleEndExclusive` must both match the saved cycle; mismatches return 422. Historical forecasts are not reconstructed. |
| `/budget-warning` | The same warning returned by the overview. |
| `/budget-warning/evidence` | Current authorized warning evidence: budget, spending period/cutoff, remaining, projection, excess, source/run and revisions. |
| `/overview` | Reuses these calculations in `cost`, `forecast`, `budget`, `budgetPosition`, and new `budgetWarning`; selected-period energy groups retain their own periods. |

Every calculation reads settings, counters and revisions within one database snapshot. It is recomputed on demand; a changed setting or corrected reading cannot leave a cached stale result in use. Returned evidence includes household/run, settings and reading revisions, periods, source cutoff and the forecast calculation time. The same `build_finance` service supplies overview and the assistant-facing authenticated billing/warning endpoints. Actual #27 provider orchestration still uses its separate local fixtures and needs a subsequent adapter; no live chat integration or Miray #47 display review is claimed here.

`forecastMode=baseline` is the default. The optional `forecastMode=reference` is an explicit, guarded synthetic fixture expectation, described below. Neither changes household settings or stored readings. The service accepts no client-supplied numerical forecast or owner identity.

## Cost rules

The saved fictional flat tariff must be effective over the entire requested cost interval. Use decimal arithmetic over supported counter deltas, with no extra currency rounding before comparison; JSON monetary values retain the existing numeric wire convention. The six-place rate and two-place budget settings strings are unchanged. Monetary rounding/presentation and supplier schedules remain product review items; no new claim of approval is made.

- `260 kWh × 3 TRY/kWh = 780 TRY` is an estimated **energy-only** cost, excluding other invoice charges.
- A missing tariff or uncovered tariff-effective range withholds money (`tariff_missing` / `tariff_period_mismatch`), while independent usage and a supported kWh forecast remain available.
- Incomplete counter coverage can expose the known recorded portion's cost with coverage/limitations. Remaining-budget and forecast-budget conclusions are suppressed until actual cost coverage is complete. No unsupported allocation through gaps is introduced.
- Missing cycle, readings or monitor return typed unavailable values. Selected periods keep the approved 366-day daily limit, ordering checks, ownership checks and source-clock future boundary.

## Computed baseline

[Ahmed's #28 result](https://github.com/AhmedISatti03/WattWise/issues/28#issuecomment-7850141014) recommends retaining the explainable baseline: synthetic held-out overall MAE 7.842 kWh versus 7.863 kWh for the candidate. This increment follows that recommendation. It does not reproduce the unpublished experiment workspace or establish real-household forecast accuracy.

At the current household-local midnight, use reliable elapsed-cycle energy and the **latest seven complete valid calendar days within that cycle**. Project their mean over the remaining local calendar days. `observedEnergyKwh` is the elapsed energy at that midnight; `projectedEnergyKwh` covers only the remaining period; `totalEnergyKwh` is their sum. Money uses the full-target total and requires tariff coverage through cycle end.

The response carries exact history days, method/version, calculation cutoff, source/run, settings/reading revisions and assumptions. Fewer than seven valid days or genuinely incomplete elapsed-cycle energy returns an unavailable forecast; broader totals are not invented into daily history. Intraday readings affect accrued cost but do not leak into the midnight prediction. Completed cycles return `cycle_completed` for forecasts while keeping supported actual cost available.

Daily projections are calculated from the current database snapshot, without cached expiry assumptions. Maturity stays explicitly `unreviewed`; confidence thresholds and wider expiry policy remain review items. Budget comparisons reject stale flags, mismatched target cycle, basis, run or revisions, and a dated forecast already below recorded accrued cost. Already incurred overspend takes precedence when actual cost is complete.

## Explicit November reference replay

The approved WW-SYN-001 values are **stipulated fixture outputs**, not a requirement to force the baseline to return 450 kWh. Reference mode requires all of:

- An owned synthetic run named `WW-SYN-001`.
- Saved cycle `[2026-11-01T00:00:00+03:00,2026-12-01T00:00:00+03:00)`.
- Source cutoff `2026-11-19T23:59:00+03:00`.
- Exactly 260 kWh of complete stored household energy over that elapsed cycle.

A mismatch returns422. Reference mode labels `fixtureExpectation: true`, method `stipulated-reference`, maturity `stipulated_not_validated`, and a visible explanation. It stipulates full-cycle 450 kWh, comprising 260 observed + 190 remaining; at the saved 3 TRY/kWh rate this yields 1350 TRY. The normal baseline may return a different result on the same readings. Missing tariff still preserves the stipulated kWh result; money remains unavailable.

The included setup command creates a **fresh** synthetic account, settings, collector, household monitor and four reference appliance streams using the real HTTP APIs. It ingests 32 counter observations and signs out; it never modifies an existing account or prints tokens/passwords. The chosen boundaries reproduce 84 kWh in the elapsed reference week, appliance totals 18/14/8/6 and remainder 38. This is a stipulated contract replay, distinct from #18's seeded load profile; it is not a physical monitoring or simulator-conformance claim. If a later step fails after registration, inspect that test account and use a fresh email; no destructive reset is automatic.

After the existing backend dependency/migration setup, start the API. For explicit HTTP loopback development, enable `WATTWISE_ALLOW_INSECURE_LOOPBACK=true` and use the same hostname for frontend Origin and API. Then, in another terminal from `backend`:

```sh
python -m wattwise.reference_finance --base-url http://127.0.0.1:8100 --origin http://127.0.0.1:5173 --email november-demo@example.com
```

Use the virtual environment's Python (`.venv/bin/python` on Linux/macOS or `.\.venv\Scripts\python.exe` on Windows). The password is prompted without echo and must have 15–128 characters. The command prints the created household ID, run ID and expected 780/1350/420/150 values. Sign in with that account and retrieve `/billing-context?sampleRunId=WW-SYN-001&forecastMode=reference` or the overview with that mode. Omitting the mode computes the real baseline. Fixture replay is covered by automated API tests; Windows execution and a live provider/UI journey have not been independently checked here.

## Warning rules and evidence

The backend returns separate `remainingBudget` and `projectedDifference` fields. For budget 1200, accrued cost 780 and forecast 1350: remaining 420, projected excess 150. An eligible prediction below budget is `on_track` with no active overspend warning; equality is `at_target`. Supported already-incurred overspend uses `actual_over`, with an explicit actual excess and negative remaining budget.

Missing budget/tariff/cycle, incompatible forecasts, stale flags or incomplete actual coverage produce reasons and suppress unsupported comparisons. Independent cost/usage stays available. Monetary comparisons require TRY and the same energy-only basis. No cheaper-hour suggestion, device-control action, fault diagnosis or guaranteed saving is generated.

An active warning has a deterministic current warning ID. Its evidence ID identifies the calculation context and source cutoff/revisions; unchanged synthetic refreshes return the same evidence. These are read-only computed results, not persisted alert episodes. Dismissal, acknowledgement, resolution/re-entry history and archived evidence retrieval remain unimplemented review items. The evidence endpoint retrieves the **current** owned result, not an arbitrary historical/model-provided ID.

## Validation and review boundary

Tests exercise real account registration, authenticated ingestion, settings updates and application restart on isolated SQLite databases. They verify the reference values, real baseline cutoff arithmetic, missing settings, tariff-effective coverage, on-track/equality/actual-over states, zero-valued calculations, selected household/appliance costs and cross-account/anonymous access. Negative forecast cycle, revision, source, currency/basis and stale cases directly exercise the shared comparison guard; the API does not accept arbitrary forecast payloads.

Run `python -m pytest tests/test_finance.py -q` or the full `python -m pytest -q` from `backend`. Validation passed: **20 finance tests and 243 total backend tests**, with one existing Starlette/httpx deprecation warning. The finance suite was repeated after the final evidence-identifier refinement. Evidence IDs distinguish baseline and reference contexts even if both yield the same warning state. No package install or migration change accompanies this increment. Unsupported very long saved cycles return an unavailable forecast without hiding independent consumption.

The backend work is ready for technical review when checks pass. Review the documented maturity/freshness/rounding choices with Ahmed, then connect Miray's #47 and the real assistant adapter under #27 to these endpoints. No human sign-off, completed integrated demonstration, task closure or merge is claimed. Personal issue comments are kept outside the repository.
