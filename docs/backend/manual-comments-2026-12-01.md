# Manual GitHub comments — 1 December 2026

Prepared for Umut to copy manually. No issue comment has been posted. The detailed record is [verification-2026-12-01.md](verification-2026-12-01.md) in the same branch.

## #12

Tested all five scenarios against the running mock API through Miray's shared adapter: normal, empty, partial data, disconnected device and error. Desktop/phone checks passed, including matching week/day totals and contributions, unavailable values displayed without fabricated zero, retry/recovery and protection from superseded responses. All 8 browser tests passed. The main dashboard's adapter migration and Miray's joint review remain pending. Evidence prepared in `docs/backend/verification-2026-12-01.md`.

## #30

Checked the schemas and examples against the approved account/settings and ingestion/simulation rules. Added missing transport examples and conformance checks, fixed timestamp validation and reset/source consistency, and retained Miray's existing field names and fixtures. All 92 backend tests passed, including 49 conformance checks. This confirms schemas/worked examples; live account/ingestion behavior remains #16/#17. Miray's interface review remains pending. Evidence prepared in `docs/backend/verification-2026-12-01.md`.
