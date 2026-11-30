# WattWise backend handoff supplement for Umut

Version: 1.1 | 1 December 2026
Prepared by: Muhammad Ahmed Satti
Primary task: #16 | Decision follow-up: #30
Status: approved account/settings rules; implementation and verification remain ahead.

## Read first

Read the original Backend Handoff v1.0, the shared account/settings decision record and docs/api/frontend-contract.md. This supplement adds the next concrete increment without replacing the original handbook.

Shared record: https://github.com/AhmedISatti03/WattWise/blob/dev/docs/backend/account-settings-decisions-v1.md
Original handbook: https://github.com/AhmedISatti03/WattWise/blob/dev/docs/handoffs/WattWise_Backend_Handoff_Umut_v1.0.md
Approval comment: https://github.com/AhmedISatti03/WattWise/issues/30#issuecomment-7294761852

## Starting point and goal

Start from an up-to-date dev branch. PRs #29, #13 and #31 are merged there. The current backend provides a verified foundation and opt-in public synthetic mock routes. Accounts, household business records and ingestion are not established by those mocks.

Implement persistent account/session and household/settings services for #16. Coordinate one real setup/settings flow with Miray. Preserve the public mock's explicit boundaries while real services are added.

## Confirmed implementation requirements

1. Sessions expire 24 hours after issue with no sliding renewal. Store the opaque token hash server-side. Login and restoration return the identity, session expiry and CSRF token. Use no-store for session responses.

2. Logout revokes the session and expires the matching cookie. Expired, revoked or absent sessions return 401. Keep saved household records.

3. Apply the approved host-only, HttpOnly, SameSite=Lax cookie configuration. Secure is required on HTTPS; a loopback HTTP exception must be explicit. Configure exact UI origins and credentialed CORS for authenticated browser requests.

4. Enforce origin checks and per-session CSRF validation. Return the contract's actionable authorization/error responses. Do not use the public mock as an authentication example.

5. Use Argon2id and the approved 15-128-character password policy. Preserve the entered password, use generic credential errors and sign-in throttling. Document the chosen throttle configuration. Recovery remains deferred.

6. Persist one owned household per account initially. Require name/timezone, allow optional cycle/budget/tariff and return setup completeness. Validate values and periods using the shared record.

7. Enforce revision-safe PATCH semantics atomically. Preserve omitted values, clear explicitly null optional groups and reject stale saves with 409 settings_revision_conflict. Return the accepted revision and mark affected results pending when necessary.

8. Persist the supported fictional energy-only TRY tariff and decimal-string settings values. Keep effective dates, provenance and charge basis. This does not complete supplier tariffs, costs or baseline forecasting.

## Contract delivery to Miray

Use the account, session, household and settings routes in the shared contract. Before frontend connection, provide examples for registration/login, session restoration, expiry, partial setup, complete settings, failed validation, failed CSRF, ownership denial and stale revisions.

Clarify the exact response fields, cookie/CSRF behaviour and configuration in that same contract. Use confirmed rules and label any remaining proposals. Avoid introducing a second competing interface document.

Update the application CORS/request configuration to support the planned authenticated methods and X-CSRF-Token. The current public mock configuration permits GET without credentials; keep that boundary explicit during the transition.

## Suggested implementation sequence

1. Inspect current code, contract and migrations. Add focused migrations for the account/session/household models.
2. Implement account credentials, sessions, restore/logout and security checks.
3. Implement owned household creation/retrieval and revision-safe settings updates.
4. Add complete/partial settings examples and tests at real request/database boundaries.
5. Give Miray reproducible startup/configuration instructions and coordinate one #21 flow.
6. Record acceptance evidence and remaining limitations in a focused PR against dev.

Routine internal choices can proceed. Bring unresolved shared behaviour to Ahmed with a concrete recommendation before implementing it. #17/#18 rules remain subject to the next #30 review.

## Acceptance evidence

- Registration, sign-in, restoration and logout work. Expiry/revocation reject access.
- Password/field validation and CSRF/origin failures have the agreed responses.
- Account B cannot retrieve or mutate account A's household.
- Partial and complete settings survive process/database reopening and backend restart.
- A successful save returns the next revision. Two stale competing edits demonstrate the 409 path without losing the accepted save.
- Optional null/omitted/group-replacement semantics work.
- Session/logout behaviour coordinates with frontend cache clearing.
- Miray demonstrates at least one connected setup/settings flow.
- Tests, migration/startup commands, database profile and actual results are recorded. Do not claim PostgreSQL or Windows checks without executing them.

## Boundaries and coordination

#16 is ready to implement. It is not automatically complete when merged. #30 remains open for ingestion and simulation choices. Physical hardware, supplier bill processing, complete calculations and assistant implementation remain separate increments.

Ahmed takes the lead on assistant design, provider integration, prompts and evaluation to keep the backend workload manageable. Umut's services provide authorized data access, and interface suggestions are welcome. Umut retains the baseline forecast.

Frontend counterpart: https://github.com/AhmedISatti03/WattWise/blob/dev/docs/handoffs/WattWise_Frontend_Supplement_Miray_v1.1.md
