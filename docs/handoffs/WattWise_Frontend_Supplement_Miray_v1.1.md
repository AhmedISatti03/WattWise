# WattWise frontend handoff supplement for Miray

Version: 1.1 | 1 December 2026
Prepared by: Muhammad Ahmed Satti
Immediate work: #20 and #22 | Next coordinated account flow: #21
Status: confirmed account/settings direction; screen implementation and checks remain ahead.

## Read first

Use the original Frontend Handoff v1.0, the shared API contract and the new shared account/settings decision record. This supplement coordinates the next increment with Umut's backend work. It preserves the detailed dashboard integration instructions already supplied.

Shared record: https://github.com/AhmedISatti03/WattWise/blob/dev/docs/backend/account-settings-decisions-v1.md
Original handbook: https://github.com/AhmedISatti03/WattWise/blob/dev/docs/handoffs/WattWise_Frontend_Handoff_Miray_v1.0.md
Shared contract: https://github.com/AhmedISatti03/WattWise/blob/dev/docs/api/frontend-contract.md

## Starting point

Start from an up-to-date dev branch. PRs #29, #13 and #31 are merged. The shared adapter can obtain fixture or backend mock responses, but the dashboard still needs migration from sample.ts.

Continue #20/#22 now. Prepare #21 against the confirmed contract; integrated account completion depends on Umut delivering #16. Device-screen work belongs to #23.

## Immediate dashboard work

Make Dashboard.tsx and its chart use getOverview() from the shared adapter. Pass response data into display components. Remove direct old sample.ts usage from the connected dashboard path while preserving other screens until their own migration.

Use only the supported sample-week and last-complete-day selections. Update the trend, selected-period total and contributions/remainder as one response snapshot. Preserve separately labelled current-power, today and billing-cycle cards.

Provide loading, empty, partial, disconnected and error states with retry. Cancel or ignore superseded requests and errors. Keep zero distinct from unavailable values and retain valid household results when appliance data is missing. Show synthetic provenance and the active development data mode.

Check a real request to the running mock and both periods through the screen. The existing adapter tests do not substitute for this visual flow. Do not present a fixed old recommendation as evidence about a new response.

## Account and setup work under #21

Use one shared request layer, adding account/settings calls against the contract rather than constructing URLs separately in screens.

Registration, sign-in, session restore and logout must follow the backend responses. The session lasts 24 hours without activity extending it. On expired/absent sessions, route the user to access flow and clear private household state. Logout clears private caches/displayed records and the in-memory CSRF token; saved records remain server-side.

Authenticated requests use credentials: include and authenticated mutations send X-CSRF-Token from frontend memory. Never read the HttpOnly session cookie from JavaScript. Restore the session and token through the session endpoint after a reload.

Keep public synthetic mock requests distinct: they currently omit credentials. Do not blindly add authentication headers/credentials to every request or make mock access appear to prove user authorization. Coordinate origins, methods and headers with Umut.

## Household setup and saves

Require a nonblank name and valid timezone. Permit saved partial setup without cycle, budget or tariff. Display the backend's setupCompleteness and missingFields with useful next steps.

When those fields are supplied, validate them for immediate feedback and display authoritative server field errors. Budget is positive TRY, tariff rate is nonnegative TRY, and billing boundaries are ordered local midnights. Preserve offset/timezone meaning.

Use decimal strings on the settings wire: budgets have two fractional digits and rates have six. Follow the examples, and avoid changing API JSON forms to match display formatting. The supported tariff is a fictional flat energy-only TRY profile labelled synthetic.

For PATCH, send the last-seen revision. Omitted fields stay unchanged; explicit null clears optional groups. Send complete replacements for edited nested groups. On 409 settings_revision_conflict, preserve edits, fetch the latest record and let the user reconcile before resubmitting. Do not silently retry an overwrite.

Show success only after confirmation. Refresh dependent results for the accepted settings revision. Pending results must not appear as a current forecast/budget conclusion. Keep independently valid metrics usable.

## Interface questions still open

English versus Turkish labels still needs Ahmed's decision. The formatter already uses Turkish number/currency conventions. Do not treat the display formatter as approval of the entire interface language.

Hourly day charts, arbitrary date ranges, forecast freshness/maturity, supplier bill support and assistant details remain at later checkpoints. No extra product features are required merely to complete the present dashboard connection.

## Verification and completion

For #20/#22, record one successful visible backend request, period switching, scenario switching, rapid-request handling, clear mode/source labels, desktop/phone checks and type-check/build results.

For #21 with Umut, verify registration/sign-in/restore/logout, partial setup, complete settings, reload after backend restart, failed-save input preservation, revision conflict and expired sessions. With two accounts, verify that each sees only its own information and that sign-out clears the prior household.

Use a focused PR against dev. Record actual commands, source/contract references, screenshots where useful and unresolved defects. Assess #20, #22, #6 and #12 against their own criteria; merging one increment does not automatically complete every issue.

## Responsibilities

Miray owns responsive screens, forms, request/display states and frontend integration. Umut supplies authorized services, persistence, calculation rules and example payloads. Ahmed reviews product behaviour and shared decisions, and leads assistant/AI work with team input.

Backend counterpart: https://github.com/AhmedISatti03/WattWise/blob/dev/docs/handoffs/WattWise_Backend_Supplement_Umut_v1.1.md
