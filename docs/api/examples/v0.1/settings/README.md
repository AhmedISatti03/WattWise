# Synthetic settings transport examples

These fictional request and response bodies illustrate the shared contract. The transport objects contain only API fields.

Confirmed behavior is recorded in [the account/settings decisions](../../../../backend/account-settings-decisions-v1.md). The [single shared contract](../../../frontend-contract.md) defines the interface. The [settings schema](../../../account-settings.schema.json) validates named `$defs`:

| File | Definition | Meaning |
|---|---|---|
| `household-create-complete.json` | `HouseholdCreate` | All optional groups supplied, fictional budget `800.00` and rate `3.000000` as strings. |
| `household-create-partial.json` | `HouseholdCreate` | Only required name and timezone; optional groups omitted. |
| `household-patch-clear.json` | `HouseholdPatch` | Revision supplied, explicit null clears budget/tariff; omitted name/timezone/cycle remain unchanged. |
| `household-response-complete.json` | `HouseholdResponse` | All groups configured, complete setup and revision1. |
| `household-response-partial.json` | `HouseholdResponse` | Missing groups return null and actionable setup-completeness entries. |
| `incomplete-setup.json` | Dashboard schema | Existing consumption response after clearing budget/tariff; independently valid energy remains visible. It is not a household transport body. |

Settings mutations replace nested groups as units. The schema tests cover request shape, revision, currency precision and positive budgets. The backend also validates timezones and ordered periods and checks household ownership and the saved revision.

The same schema includes named `AccountRegistration`, `SignInRequest`, `AccountRegistrationResponse` and `SessionResponse` definitions. `account-register.json`, `account-register-response.json`, `session-sign-in.json` and `session-response.json` are fictional bodies. `session-http-example.json` adds a fictional issue time, HTTPS response cookie/header context, mutation headers and logout cookie for checking 24-hour fixed expiry, host-only cookie, approved path/flags, no-store and CSRF transport. All example tokens/passwords are fictional and must not be used as real credentials.

The [backend request tests](../../../../../backend/tests/test_account_settings.py) cover Argon2id, token storage, live cookie and session behavior, origin and CSRF checks, revocation, throttling, persistence, household isolation and revision conflicts. The #21 integration review covers the frontend's saved settings, edit drafts and session cache behavior.
