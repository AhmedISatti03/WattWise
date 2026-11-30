# WattWise shared account and settings decisions

Version: 1.0 | Confirmed: 1 December 2026
Decision owner: Muhammad Ahmed Satti
Applies to: #16 and #21, coordinated through #30
Approval evidence: https://github.com/AhmedISatti03/WattWise/issues/30#issuecomment-7294761852

## Purpose and authority

This record consolidates the eight account/settings decisions Ahmed confirmed after reviewing Umut's Priority 1 recommendations. It supplements the original v1.0 handbooks. It is a decision record, not evidence that account features already work.

The existing docs/backend/decision-log.md remains the decision index. docs/api/frontend-contract.md remains the single shared API contract. Implementers must update that contract and its examples together when resolving omissions. The new backend and frontend supplements describe the work using these rules.

## Confirmed rules

### A01. Session lifetime and restoration

Create an opaque session on sign-in, store a hash of its token server-side, and expire it 24 hours after issue without sliding renewal. A valid reload restores identity and the CSRF token through GET /api/v1/session. Absent, expired or revoked sessions return 401. Session responses use Cache-Control: no-store. Stored household records survive session expiry.

### A02. Logout

DELETE /api/v1/session requires the session and CSRF checks. Revoke the server-side session and clear its cookie using the matching name/path. The frontend clears household caches and displayed private data on logout or expiry. Saved database records remain. Reuse of the old session must fail.

### A03. Cookie and local origins

Use host-only wattwise_session, Path=/api/v1, HttpOnly, SameSite=Lax and a 24-hour Max-Age. Use Secure over HTTPS. Allow HTTP only through an explicit loopback-development setting. Use matching loopback hostnames, such as localhost:5173 for the UI and localhost:8100 for the API. Configure exact trusted frontend origins with credentialed CORS. Authenticated browser requests use credentials: include. Phone/LAN access requires separately coordinated configuration.

### A04. Origin and CSRF checks

Issue a random per-session synchronizer token in the login/restore JSON. Keep it in frontend memory. Require X-CSRF-Token on authenticated browser mutations. Reject missing or untrusted Origin for browser mutations, and invalid tokens for authenticated mutations. Check Origin on registration/sign-in before issuing a session. Collector credentials remain separate. Clear the frontend token on logout or expiry.

### A05. Passwords and recovery

Accept 15-128 Unicode characters, including spaces, without trimming, silent changes or compulsory character mixtures. Store passwords with a maintained Argon2id implementation. Use generic invalid-credentials errors and throttle repeated sign-in attempts. Self-service password recovery is outside this increment. The exact throttle configuration remains a routine implementation parameter to document; no numeric threshold was approved here.

### A06. Partial household setup

Require a nonblank household name and valid IANA timezone. Allow billing cycle, budget and tariff to be absent or null. Supplied billing cycles use ordered household-local midnight boundaries with offsets. Budget must be positive TRY; tariff rate must be nonnegative TRY. Return setupCompleteness.status and missingFields entries with field, code and message.

Missing billing cycle prevents cycle-dependent results. Missing tariff prevents dependent monetary results. Missing budget prevents budget comparisons. Keep independently supported consumption and energy projections available. Use billing_cycle_missing, tariff_missing and budget_missing consistently.

### A07. Revision-safe settings

Require the last-seen revision on PATCH. Omitted keys preserve their values. Explicit null clears optional groups. Replace nested groups as units. Validate and compare/update atomically, increasing the revision after a successful save. A stale revision returns 409 settings_revision_conflict. The frontend preserves edits and retrieves/reconciles the latest settings before retrying. Do not silently overwrite a newer save.

Dependent results must reflect the accepted settings revision or show recalculation pending. Do not compare an old forecast with newly changed settings.

### A08. Initial tariff profile

For #16, support an effective-dated fictional flat TRY tariff covering energy charges only, clearly labelled synthetic. Transmit budget amounts as decimal strings with two fractional digits and ratePerKwh with six. Use decimal arithmetic and half-open effective ranges. Compare only matching periods, currency and charge bases.

Example: rate 3.000000 TRY/kWh, 12 kWh and 36.00 TRY energy charges. This is an illustrative profile, not a validated Turkish supplier tariff. Supplier schedules, taxes and complete invoice estimates remain later work.

## Shared integration checkpoint

A user registers and signs in, creates a partial household, returns to saved settings, completes or edits them and reloads after a backend restart. A stale save preserves edits and exposes the conflict. Logout removes private screen/cache data. A second account cannot read or change the first account's records.

This checkpoint is the target for #16/#21. It does not mean all consumption, forecasting or bill services are implemented.

## Responsibilities and immediate order

Umut implements #16, persistence, ownership checks and server validation, with account/settings examples and startup evidence. Miray continues #20/#22 dashboard work now, then connects #21 as the account/settings endpoints become available. Both coordinate the exact shared fields through the contract and verify one setup/settings flow together.

Ahmed reviews user-visible behaviour, decisions and acceptance evidence. Ahmed leads assistant design and AI evaluation with backend support from Umut. The explainable baseline forecast remains Umut's responsibility.

## Still open

#30 stays open for #17 ingestion limits, time/reset/coverage details and #18 simulation rules. Future tariff arithmetic/rounding, historical cost corrections, forecast maturity/freshness, bill supplier/OCR/retention, insight lifecycle and assistant details remain at their respective checkpoints.

Interface language is still a product question. The dashboard mock supports only its documented fixed periods. Do not silently promise hourly data or arbitrary ranges.

## References

- Backend supplement: https://github.com/AhmedISatti03/WattWise/blob/dev/docs/handoffs/WattWise_Backend_Supplement_Umut_v1.1.md
- Frontend supplement: https://github.com/AhmedISatti03/WattWise/blob/dev/docs/handoffs/WattWise_Frontend_Supplement_Miray_v1.1.md
- Shared contract: https://github.com/AhmedISatti03/WattWise/blob/dev/docs/api/frontend-contract.md
- Decision log: https://github.com/AhmedISatti03/WattWise/blob/dev/docs/backend/decision-log.md
