# Backend/frontend conformance check — 1 December 2026

Verification record for [#12](https://github.com/AhmedISatti03/WattWise/issues/12) and [#30](https://github.com/AhmedISatti03/WattWise/issues/30), based on `dev` at `e5c1154fbb30ee85aa7ecddc81a378c7717b457a`. The checks below were performed locally; publication is for review and does not complete the pending human checks. No issue comment, board movement or merge was made. [Copyable comments](manual-comments-2026-12-01.md) are provided for Umut to post manually.

## Sources and approval boundary

Read the uploaded **WattWise Backend Supplement — Umut v1.1**, repository handoff/review, issue discussions, merged backend/frontend work and the confirmed [account/settings](account-settings-decisions-v1.md) and [ingestion/simulation](ingestion-simulation-decisions-v1.md) records. The later ingestion/simulation confirmation supersedes the supplement's earlier pending-confirmation wording. Approved decisions support the next increments; later forecast, supplier tariff, bill, insight and assistant decisions retain their own checkpoints.

## #12: running mock API and Miray's shared adapter

The backend was run with `WATTWISE_ENABLE_DEMO_API=true` on loopback port 8100. The new development-only `/dev/mock-api-check` route uses Miray's merged `getOverview`, `getDevices`, shared types and formatters without changing their interfaces or fixture files. It supplies scenario, selected period and cancellation signal, shows the data mode/request IDs, and prevents superseded results or errors from replacing the current selection. The mock retains its existing public, cookie-free transport; this does not implement future authenticated account requests.

The production Dashboard, Consumption and Devices screens still use their original local samples. Their migration remains #22/#23. The development helper is a repeatable integration check, and **Miray's personal/joint review is still pending**. No communication or review by her is claimed.

| Running scenario | Observed result |
|---|---|
| Normal | Overview/devices 200; selected sample week 70 kWh, seven buckets, appliance contributions 24/7/13 kWh and remainder 26 kWh. |
| Empty | 200 with unavailable energy and `no_readings`; UI shows an em dash rather than fabricated zero. |
| Partial data | 200; today's energy 6.4 kWh, partial coverage and missing-interval explanation. The earlier selected week/day remains complete and retains its valid values. |
| Disconnected device | 200; fridge contribution and calculated remainder unavailable; valid household total retained. Device and overview snapshots agree. |
| Error | Both routes 503 with structured `service_unavailable` errors/request IDs. Retry repeats the error; selecting normal recovers. Web failure is not labelled as device disconnection. |

Additional checks:

- Switching week→day→week changes selected total 70→12→70 kWh, AC 24→4→24 kWh, remainder 26→5→26 kWh and buckets 7→1→7 together. Today's separate partial-day value remains 8.4 kWh.
- A delayed previous week response cannot overwrite the newer day. Delayed error responses from **both** endpoints cannot replace a subsequent successful scenario. The browser intercept only adds `delay_ms`; it forwards actual backend responses.
- Every non-error scenario's overview/device identity, collector and snapshot agree. Sample labels remain visible. No browser page errors or horizontal overflow at the tested desktop and phone widths.
- Six fixture-parity tests confirm Miray's five scenario JSON files and complete-day contribution file exactly match the authoritative API examples. Existing wire names and synthetic metadata remain unchanged.
- [Raw HTTP evidence](verification-2026-12-01-http.json): 15 actual requests covering five scenarios × week overview, day overview and devices.

Screenshots from the passing browser run: [desktop](verification-artifacts/2026-12-01-normal-desktop.png), [phone](verification-artifacts/2026-12-01-normal-phone.png). These show the development helper, not a completed production dashboard.

## #30: approved rules versus schemas/examples

Updated the existing [shared contract](../api/frontend-contract.md) to reflect confirmed decisions and the merged shared adapter. Added the [account/settings schema](../api/account-settings.schema.json), fictional [account/session/settings transport examples](../api/examples/v0.1/settings/README.md), and a seventh [ingestion example](../api/examples/v0.1/ingestion/README.md) for energy-only/power-only readings. The first six ingestion examples retain their ordered success, mixed validity, identical retry, changed duplicate, verified reset and delayed-reading sequence; the seventh explicitly advances the authorized scenario clock.

Conformance checks cover:

- Registration 15–128 Unicode characters, preserving spaces; session response identity/expiry/CSRF fields; fictional fixed 24-hour HTTPS cookie, no-store, mutation token/origin and logout examples.
- Required household name/timezone; optional setup groups; decimal-string budget 2dp and synthetic flat TRY energy rate 6dp; omission versus null; required PATCH revision and complete nested replacement groups.
- Partial batch envelope versus per-event validation; count bounds 1–1000; retry identity/original receipts and changed duplicates in the example sequence; reset epoch linkage and delayed interval arithmetic.
- At least one finite nonnegative import measurement, partial flags for energy-only/power-only, explicit offset-bearing timestamps and source-appropriate reset evidence.

Found a validation gap: the pinned `jsonschema` installation does not include its optional RFC3339 date-time checker. Schemas now explicitly require offset-bearing timestamp text; conformance tests also use a standard-library date/time checker for calendar values. Valid lowercase RFC3339 `t`/`z` remain accepted. Existing frontend examples continue passing.

These 49 conformance checks validate transport and worked examples. They do **not** prove account security, live session expiry/revocation, authenticated ownership, durable/idempotent ingestion, 1 MiB body enforcement, concurrent writes, timing windows, reset corroboration, atomic PATCH or recalculation in a service. Those runtime behaviors require #16/#17 implementation and request/database tests. The schemas identify semantic validations that services must enforce.

Technical schema/example conformance is complete for this local increment. Relevant Miray interface review remains a separate #30 completion condition; this report does not close the issue or approve later features.

## Verification

| Check | Result |
|---|---|
| Backend `python -m pytest -q` | 92 passed, one existing Starlette/httpx deprecation warning. Includes 49 new conformance checks and 6 fixture-parity cases. |
| Browser `npm run test:mock-api` | 8 passed: four live-API tests each on desktop and phone Chromium. |
| `npm run typecheck` | Passed. |
| `npm run build` | Passed. Development helper route excluded by its DEV gate. |
| Direct HTTP matrix | 15/15 expected statuses and selected-period results. |

Backend setup is in [backend/README](../../backend/README.md). To reproduce scenario switching and the browser suite, follow [frontend/tests/mock-api/README](../../frontend/tests/mock-api/README.md). Linux was tested; Windows commands are provided but not independently verified. Automated installation/checks do not replace a teammate independently following setup instructions.

For Miray's joint check: use API mode, switch all five scenarios and week/day, compare the displayed periods/values/coverage against the table, then record her observations on the relevant issue. Reuse the same adapter and state expectations as she integrates #22/#23; the helper introduces no replacement API contract.

## Other work available now

| Task | What can proceed / dependency |
|---|---|
| **#16 — Accounts and persistent household settings (Umut)** | Next independent backend increment. Foundation and account/settings decisions are approved; registration/session/ownership/settings implementation can start now. Coordinate the integrated setup/settings journey with Miray as endpoints become available. |
| #17 — Device registration and reading ingestion (Umut) | Decisions/examples are ready. Integrated implementation needs household ownership/authentication from #16; do not substitute public demo routes for real ingestion. |
| #18 — Synthetic household generator and replay (Umut) | Seeded profiles/scenario preparation can proceed, but completed replay must submit to the real #17 ingestion path. Physical hardware is not needed for synthetic preparation. |
| #4 — Real plug collection (Umut) | Remains dependent on selected/available monitoring hardware and API access. No hardware completion claimed. |
| #20/#22 — Shared API integration and consumption screens (Miray) | Mock-backed screen work and joint review can proceed with the merged adapter. Human setup/UX review remains separate. |
| #21/#23 — Accounts/settings and integrated device views (Miray) | #21 needs #16 endpoints; integrated #23 also has account/dashboard and device-status dependencies. Fixtures allow preparation, not full completion. |

No additional feature task was implemented in this review increment. #16 is the recommended next task; the approval removes the account/settings design blocker.
