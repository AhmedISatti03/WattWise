# Synthetic settings transport examples

These files are fictional request/response bodies for schema and frontend coordination, not private household records or evidence that #16 is implemented. Transport objects contain only API fields; this README supplies the sample label rather than adding an uncontracted `sample` property to a request body.

Confirmed behavior is recorded in [the account/settings decisions](../../../../backend/account-settings-decisions-v1.md). The [single shared contract](../../../frontend-contract.md) defines the interface. The [settings schema](../../../account-settings.schema.json) validates named `$defs`:

| File | Definition | Meaning |
|---|---|---|
| `household-create-complete.json` | `HouseholdCreate` | All optional groups supplied, fictional budget `800.00` and rate `3.000000` as strings. |
| `household-create-partial.json` | `HouseholdCreate` | Only required name and timezone; optional groups omitted. |
| `household-patch-clear.json` | `HouseholdPatch` | Revision supplied, explicit null clears budget/tariff; omitted name/timezone/cycle remain unchanged. |
| `household-response-complete.json` | `HouseholdResponse` | All groups configured, complete setup and revision1. |
| `household-response-partial.json` | `HouseholdResponse` | Missing groups return null and actionable setup-completeness entries. |
| `incomplete-setup.json` | Dashboard schema | Existing consumption response after clearing budget/tariff; independently valid energy remains visible. It is not a household transport body. |

Settings mutations replace nested groups together, not a deep field merge. Schema tests reject incomplete nested groups, missing PATCH revisions, numeric rather than decimal-string budgets, wrong precision, zero budgets and blank names. Services must still validate actual IANA timezone identifiers, ordered boundaries at household-local midnight with correct offsets, effective tariff ordering, atomic revision comparison, authorization and dependent-result revisions.

The same schema includes named `AccountRegistration`, `SignInRequest`, `AccountRegistrationResponse` and `SessionResponse` definitions. `account-register.json`, `account-register-response.json`, `session-sign-in.json` and `session-response.json` are fictional bodies. `session-http-example.json` adds a fictional issue time, HTTPS response cookie/header context, mutation headers and logout cookie for checking 24-hour fixed expiry, host-only cookie, approved path/flags, no-store and CSRF transport. All example tokens/passwords are fictional and must not be used as real credentials.

Tests check registration password-length boundaries (15–128 Unicode characters), including spaces without trimming/composition rules, and the session example's fixed 24-hour expiry. These checks do not exercise actual Argon2id hashing, opaque token storage, live cookies/sessions, origin/CSRF enforcement, revocation, throttling, database records or frontend cache clearing. Those are #16/#21 request/database integration checks, not completed by these JSON files. Miray's human interface review must be recorded separately.
