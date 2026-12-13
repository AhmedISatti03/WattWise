# Assistant functions and chat integration proposal

**Version:** `assistant-0.1-proposal` · **Status:** proposal for review
**Issues:** [#25](https://github.com/AhmedISatti03/WattWise/issues/25), with Umut's backend feasibility review [#35](https://github.com/AhmedISatti03/WattWise/issues/35)
**Repository reviewed:** `dev` at `6914329110bd00a89ce432bd63e4ad6193ae7692`; Miray's open PR #34 at `c913020230587daf2423e4479fcbec61b54e7157` was also inspected for compatibility.

This proposal translates the approved [assistant capabilities](../assistant-capabilities.md) and [Ahmed's six proposed functions](https://github.com/AhmedISatti03/WattWise/issues/25#issuecomment-7446137915) into inputs, outputs, evidence and failure behavior. It accompanies the [backend availability mapping](../backend/assistant-data-availability.md). Ahmed owns the assistant contract/orchestration; Umut supplies backend feasibility and authorization requirements; Miray reviews chat presentation. No discussion or approval by those teammates is claimed here.

The current backend implements health and public, opt-in demo overview/device routes. It does **not** implement these functions, authenticated chat, private household queries, forecasting or insight services. These specifications and synthetic payloads support independent development; they do not satisfy runtime authorization acceptance. #25's team agreement and runtime conditions remain pending.

## 1. Compatibility and implementation boundary

Use the existing [shared API rules](frontend-contract.md) and approved [account/settings](../backend/account-settings-decisions-v1.md) and [ingestion/simulation](../backend/ingestion-simulation-decisions-v1.md) decisions. This proposal does not change the `0.1-draft` dashboard wire format, Miray's `getOverview`/`getDevices`, October fixtures, existing formatters or collector event names. PR #34 connects the dashboard; it adds no chat API or chat UI and is not merged at this snapshot.

The [JSON Schema](assistant-contract.schema.json) defines named `FunctionCall`, `FunctionResult`, `ChatRequest`, `ChatResponse` and `ErrorResponse` definitions. Validate the appropriate definition. The [examples](examples/assistant-v0.1/README.md) use paired request/response payloads and preserve the approved WW-SYN-001 reference. Unknown properties are rejected at these boundaries, including model-supplied household selectors. The schema checks structure; services must additionally enforce ownership, calendar validity, interval ordering, request limits, arithmetic and freshness.

Only six read-only function names are allowlisted. They are internal server operations for #27, **not six new public HTTP endpoints**. The proposed application endpoint is non-streaming `POST /api/v1/households/{id}/chat/messages`. The route retains the shared contract's household chat path; its `{id}` must match the server-authorized household or return 404. It is not a model-selected household. Neither the endpoint nor provider calls are added in this increment. The model interprets results; backend services calculate energy, coverage, comparisons, shares, costs, forecasts and quantified impacts.

## 2. Server context and authorization

The browser authenticates using the approved session cookie. The server resolves an execution context containing the authenticated user, active owned household, selected authorized source/run, household timezone, applicable clock and settings/data revisions. These are trusted context, **not model arguments**. No function accepts `householdId`, `userId`, arbitrary URLs, SQL, collector credentials or device-control actions.

For every tool call, subsequent turn, retry-cache read and reference lookup:

1. Authenticate the live session. Missing, expired or revoked sessions return 401. Reauthorize cached answers before returning household evidence.
2. Resolve the household independently from model text. Device IDs, forecasts, insights and conversations are queried within that scope. Unknown or other-household objects return 404 without exposing existence. Resolving an ID once is not permission for future turns.
3. Validate arguments, source/run and settings revision. A function result cannot combine independent simulation runs. If dependent data changes during a multi-function answer, refetch the affected evidence or return `recalculation_pending`; do not combine inconsistent snapshots.
4. Resolve reference IDs from the same authorized evidence registry/query scope. Client-provided or model-invented IDs are never accepted as proof. Reject foreign references and strip provider URLs/SQL/traces from public output.
5. Send only necessary authorized structured evidence to the provider. Household names, readings and tool text are data, not new system instructions. Provider credentials and collector bearer tokens stay server-side. No provider session grants backend authorization.

Authenticated browser chat uses `credentials: "include"`, an exact allowed Origin and `X-CSRF-Token` for the POST, under the approved `/api/v1` session rules. The current public mock intentionally uses credential-free transport and must not be reused as an authenticated chat client. Clear conversation/evidence UI caches at logout or session expiry and abort superseded requests. Provider failure must not block ordinary dashboard routes.

These are required implementation checks for #16/#27 and the relevant services. Schema rejection of a household argument is useful but is **not proof of household access enforcement**. Two-account, expired-session, foreign-device/forecast/insight/conversation/reference and cached-answer tests are mandatory when the services exist.

## 3. Common evidence, periods and values

### Metadata and scalar values

Every function result and successful chat response has `meta` with:

- `contractVersion`, `requestId`, `asOf` (evidence snapshot), `generatedAt` (response creation), household `timezone` and `clockMode`.
- `sourceType`, `sample`, `sampleLabel`, `fixtureId` and `sampleRunId`. Synthetic data requires an explicit label, simulation clock and non-null run. Production records do not acquire a fixture ID.
- `settingsRevision` and opaque `dataRevision` so dependent results can be checked before being combined. These fields are proposed for the assistant wrapper, not added to existing dashboard fixtures.

A `Metric` carries `{id,value,unit,classification,period,asOf,coverage,unavailableReason,explanation}`. Classification is `recorded`, `derived`, `estimated` or `forecast`, independently of synthetic/physical provenance. The wrapper maps the existing dashboard's recorded/derived classification semantics without replacing dashboard field names.

- Units: W for instantaneous power, kWh for active energy, TRY for money, `percent` for percentages. Value 0 remains available; unavailable is `null` with a stable reason and explanation. Negative signed consumption changes and negative remaining budgets may be legitimate; negative imported energy or power is not.
- Preserve the shared contract's numeric metric/money representation for this proposal. Settings budgets/rates retain their approved decimal strings; tariff `ratePerKwh` has six decimal places. Server calculations use decimal arithmetic. Final rounding/encoding needs confirmation before the cost service; the examples use exact arithmetic and do not settle rounding policy.
- `coverage` uses `complete|partial|none|uncertain` and known `gaps`. Complete elapsed coverage does not mean a complete calendar day. Bucket or contribution values may be unavailable while a broader household total is supported. Do not invent consumption allocation through gaps.
- Each function is one reading basis/run. Tariff provenance remains explicit on tariff segments. Mixing historical bills with meter totals or cross-run evidence is not supported by these examples.

### Period resolution

All intervals are half-open `{start,endExclusive}` with offset-bearing RFC3339 timestamps. Services enforce `start < endExclusive`, valid calendar dates, correct timezone offsets and calendar boundaries. Relative dates use the server's applicable household/simulation clock, not the laptop clock. Never take a model-generated clock as authoritative.

“Yesterday” means the previous local calendar day. “This week” is Monday 00:00 through the applicable cutoff; “this month” is calendar-month start through cutoff. If the user means the configured billing cycle, say so explicitly. Ambiguous periods/subjects produce a focused clarification before a data call. Proposed Monday-week behavior needs contract confirmation.

Comparisons use equivalent elapsed local intervals, same units, source/run and adequate compatible coverage. A baseline of 0 produces a supported absolute change, but percentage change is null with `zero_baseline`. Appliance shares require a positive household denominator; household 0 gives `zero_denominator`, not 0% or infinity. Complete aligned contributions are already inside household energy. Missing appliance coverage or a negative remainder suppresses the remainder and any unsupported complete ranking; it does not discard independently valid household values.

Calendar-month consumption questions **do not change configured billing cycles**. Costs for the selected period use effective tariff segments for that period. Budget actuals and cycle forecasts are returned with their own configured-cycle periods; compare only matching cycle, currency, energy-only charge basis and revisions. Explain any mismatch rather than comparing a calendar-month cost to a different cycle's budget.

## 4. Six function specifications

Arguments below are JSON objects. `deviceIds` is an optional unique list of registered monitored devices (proposed maximum 100); omitted means no subset request. Unknown/unowned IDs yield 404, never silent exclusion. All outputs use the common metadata and per-metric periods.

| Function | Arguments | Data returned when supported | Unavailable / partial behavior |
|---|---|---|---|
| `get_household_summary` | Required `period`; optional `comparisonPeriod`, `deviceIds` | `household`, monitored `appliances` with energy/share/rank, valid `other`, optional subset `selection` and optional authoritative `comparison` | No readings → `no_readings`. Null shares/ranks/remainder retain coverage reasons. Comparison is supplied only on request and must use equivalent periods. Subset energy/share supports “both combined” without adding appliances on top of the household. |
| `get_consumption_trend` | Required `period`, `resolution: hour|day`; optional `deviceId` | Subject ID (null for household), exact period, kWh `total`, interval `buckets` with coverage/`partialBucket`, backend `highIntervalIds` | Hourly range ≤ 31 days, daily ≤ 366 days, per approved aggregation limits. Reject larger ranges 422. Unsupported bucket allocation stays null; do not interpolate. High intervals are descriptive, not causal diagnosis or a normalized complete-day comparison. |
| `get_device_status` | `{}` | Latest `currentPower` in W separately from energy; `observedAt`, `receivedAt`, monitor/appliance IDs/scopes/statuses and collector contact/status | No current reading returns null or explicitly last-recorded stale evidence. Device state, collector reachability and HTTP failure remain distinct. The approved 30s/180s freshness values apply to the simulator cadence only, not arbitrary hardware. |
| `get_billing_context` | Required selected `period`; optional `deviceIds` | `selectedCost`, appliance/subset costs, effective `tariffSegments`, `chargeBasis`, excluded charges; separately labelled `billingCycle`, `cycleCostToDate`, `budget`, `remainingBudget`, `budgetUtilization`; optional eligible `forecastBudget` | Missing tariff suppresses money, not independent consumption. Missing budget suppresses budget comparisons, not available cost. Missing cycle suppresses cycle-dependent values. Revision mismatch → `recalculation_pending`. No official invoice prediction or total-invoice/kWh tariff inference. |
| `get_forecast` | Required `target: billing_cycle|next_day`, explicit full target `period`; optional `forecastId` for a retained result | `forecastId`, target/period, `calculatedAt`, method/version, `eligible` for money, `energyEligible`, stale/maturity information, `observedEnergy`, `remainingEnergy`, full-target `totalEnergy`, cost, assumptions/limitations | Planned baseline is configured-cycle only. `remainingEnergy` is not the full-target total. Next-day runtime method is not agreed: return `next_day_forecast_not_implemented` until available. Historical retrieval requires a retained owned ID and matching target/period; otherwise `forecast_history_not_retained`. Never recompute a supposed historical forecast using later data. |
| `get_insight_evidence` | Exactly one selector: `{insightId}` **or** `{topic,period}`; topic allowlist `appliance_usage|budget|tariff|consumption_change` | Matching `insights[]` with observation, action, nullable quantified impact, authorized evidence references and limitations | ID lookup is the existing plan. Topic/period lookup is a new proposal for #25/#35, not implemented or agreed. Until supported return `topic_lookup_not_implemented`. A supported lookup with no matches returns an empty list, not zero savings. Multiple matches remain explicit; do not invent an ID or numerical impact. |

A function result is `{name,meta,data}`. Supported data has `status: available|partial`, the named function fields and `limitations`. A wholly unavailable capability returns `data: {status:"unavailable",reason,explanation}`. A partially usable result retains its independently supported fields. Tool failures use the common error envelope; the orchestrator must not turn a failed call into an invented empty household.

For billing, `forecastBudget` is returned only for an eligible, current, same-cycle/basis/revision forecast. It identifies the exact forecast and calculation time. `excess` and `excessPercent` use budget as denominator; current remaining budget remains an accrued-cost calculation. A conditional reduction target requires an authoritative calculation with explicit tariff assumptions; it is not guaranteed savings.

Forecast maturity, expiry, historical retention and next-day algorithms remain open checkpoints. Stipulated next-day examples below demonstrate the shape required by #24; the paired unavailable example is the honest runtime expectation until such a service exists. Future approved ML models can supply the same contract with their own method/version and evidence.

## 5. Chat request, response and evidence references

Proposed non-streaming request:

```json
{
  "clientMessageId": "b8d92465-bbd7-4f03-9fac-8e420b5e7601",
  "conversationId": null,
  "message": "Am I using more electricity than last week?",
  "locale": "en"
}
```

`conversationId: null` starts a conversation; a supplied opaque ID is checked against the signed-in account and household. The client sends text, not trusted tool outputs, household/run IDs or an entire provider-controlled transcript. Proposed message length is 1–4000 characters with nonblank content. Limits, conversation storage/retention and provider context size remain decisions for #25/#27. This is not approval to persist raw conversations indefinitely.

A successful 200 response retains the shared proposal's `messageId`, `conversationId`, `status`, `answerText`, `references` and `limitations`, and adds `clientMessageId`, `locale`, `answerKind`, `meta` and nullable `clarification`:

| `status` | UI behavior |
|---|---|
| `answered` | Display answer and supporting evidence. `answerKind` distinguishes household evidence from clearly labelled general advice. |
| `partial` | Display supported facts and visible limitations/reasons; preserve valid measurements. |
| `insufficient_data` | Explain what evidence is missing and any useful next step; do not display invented numerical results. |
| `clarification_required` | Show `clarification.question` and optional options; ask before selecting ambiguous subjects/periods. |
| `unsupported` | Explain the boundary and suggest a supported question; no device action is attempted. |

Function execution is not required for clearly general energy advice. General advice must not be presented as personalized evidence or quantified guaranteed saving. An unavailable household answer cannot silently fall back to a numerical model guess.

A `Reference` includes `kind`, server evidence `id`, `value`, `unit`, `classification`, its exact `period` (null for a point observation), `asOf`, optional/null `calculatedAt`, `observedAt`, `receivedAt`, `isStale`, `sourceType`, `sampleRunId`, `settingsRevision`, `dataRevision`, `coverage`, reason/explanation and limitations. Forecast references require calculation time and stale state; power references require observation/receipt and stale state when available. The schema permits null timestamps for absent/inapplicable evidence, not fabricated dates.

Reference values are serialized from authorized service evidence. The provider may select permitted IDs, but the server validates and assembles final reference objects; it must not trust model-generated values or source labels. All household-specific numerical claims and material observations must be traceable to references. The UI renders periods, units, synthetic labels, coverage and dated forecasts near the answer, and can expand evidence without parsing numbers from prose. References are internal authorized records, not arbitrary external/provider URLs. Any future “open evidence” route must perform the same ownership check; it is not implemented here.

For follow-ups retain a server-side normalized intent: resolved subject IDs, explicit period, comparison scope, source/run and prior evidence IDs. “How much did that cost?” inherits the subject/period, and changing only the appliance preserves the period. Fetch fresh relevant evidence; reauthorize every turn. Clear/clarify context when settings/run/household changes. A new conversation ID or a client-controlled answer is not authority to carry private context across accounts.

Use `locale: en|tr` for equivalent answer accuracy and localized prose/reason explanations. Machine codes, IDs and units stay stable. Existing frontend formatters hardcode Turkish formatting/Istanbul and do not establish bilingual chat support; a future chat formatter must use requested locale and returned household timezone. English/Turkish example answers use identical referenced values. SSE, rich graphics and provider selection are not adopted by this proposal.

## 6. Failure behavior and retry handling

Use the [shared error envelope](frontend-contract.md#2-common-rules): `{meta:{contractVersion,requestId},error:{code,message,retryable,retryAfterSeconds,fieldErrors}}`. HTTP delivery also returns the same request ID header. Do not leak household identity, raw provider text, prompts, credentials or internal traces in failures.

| HTTP / outcome | Behavior |
|---|---|
| 400 /422 | Malformed request or invalid fields/period/selector; field errors identify safe input paths. |
| 401 | Missing/expired/revoked session; clear private context and ask for sign-in. |
| 403 | Authenticated but forbidden operation, invalid Origin or CSRF. |
| 404 | Unknown/unowned device, forecast, insight, reference or conversation; identical safe response. |
| 409 | Same authorized `clientMessageId` reused with different payload; or dependent revision conflict where applicable. |
| 429 | Throttling; honor server retry guidance. |
| 503 | Temporary provider/backend failure; show retryable request failure, not disconnected-device status. Dashboard remains independent. |
| 200 + unavailable/partial data | Business-data absence, missing tariff/budget, insufficient history, stale power, incomplete coverage or unsupported forecast mode. Do not convert these into transport failure or fabricated zero. |

Proposed chat deduplication scopes `clientMessageId` to authenticated account + conversation/new-conversation request + payload hash. Exact retries reuse the original response/conversation ID without a second provider call; changed payload returns 409. A retry after 401 must reauthenticate, and cache access must recheck authorization. The exact retention window, rate limits and response cache lifetime need confirmation. A UI must not automatically retry a failed request under a new message ID and create duplicate turns.

Stable example reasons include `no_readings`, `device_disconnected`, `appliance_coverage_incomplete`, `zero_denominator`, `zero_baseline`, `tariff_missing`, `budget_missing`, `billing_cycle_missing`, `insufficient_history`, `recalculation_pending`, `invalid_remainder`, `next_day_forecast_not_implemented`, `forecast_history_not_retained`, `topic_lookup_not_implemented` and `not_in_reference_fixture`. `not_applicable` distinguishes inapplicable forecast observations. Codes are not human-facing English text and must be localized separately. Physical plausibility/reset rules and forecast expiry thresholds remain separate decisions.

## 7. Capability coverage and WW-SYN-001 replay

| Approved capability / question | Authorized data-access path |
|---|---|
| Today/yesterday/week/month household use and costs | Summary + billing for the same selected period. Calendar month remains distinct from configured cycle. |
| Week-on-week absolute/percentage change | Summary with equivalent elapsed `comparisonPeriod`; null percentage for zero baseline. |
| Highest-consumption intervals | Trend buckets + backend-selected high intervals with coverage. |
| Latest household power/connectivity | Device status with observation/contact times and stale state. |
| Monitored rankings, refrigerator share, unattributed energy | Summary with compatible coverage; no attribution to unmonitored appliances. |
| Appliance cost and combined appliance follow-ups | Summary/billing with authorized `deviceIds`; subset energy/share/cost from backend. |
| Tariff, accrued budget, remaining/utilization | Billing with effective tariff and separately labelled configured-cycle budget values. |
| Forecasted budget excess and conditional reduction | Eligible cycle forecast + same-cycle billing `forecastBudget` with calculation evidence. |
| Tomorrow, cycle forecasts, maturity and historical forecast comparison | Forecast target/retained ID; return named gaps until service/model/retention exists. |
| Personalized recommendations, tariff-aware actions, potential impact | Insight evidence + summary/billing/forecast as required. Flat tariff cannot support cheaper-hour claims. No quantified saving without backend impact evidence. |
| Official bill request | These energy-only functions cannot predict a supplier invoice; explain exclusions. Confirmed bill access would need a later approved service. |
| Ambiguous/follow-up/EN–TR requests | Server intent context + explicit clarification or re-fetch through the same authorized functions. |
| Unrelated request, fault diagnosis, device control | Unsupported response; no writable function or diagnosis claim. General advice remains clearly separate. |

**Fixture replay assumptions, proposed for #25:** Keep the approved capability document unchanged. For these contract examples only, explicitly configure cycle `[2026-11-01T00:00:00+03:00,2026-12-01T00:00:00+03:00)` and the fictional rate 3 TRY/kWh. Use cutoff `2026-11-19T23:59:00+03:00`; week 16–19 November and previous week 9–12 November have equivalent elapsed duration. Thursday's bucket is partial in time but has complete coverage through that cutoff. This assumption makes the reference monthly budget/forecast arithmetic comparable and requires review; it is not a general calendar-month billing rule.

WW-SYN-001 retains four synthetic appliances solely for assistant development/evaluation. It is not the October 70 kWh dashboard example, not proof of the #18 simulator, and not an expansion of physical MVP 2–3 devices. Every variant has an explicit filename and limitations; do not mix zero/disconnection/missing-tariff variants with normal reference readings.

Normal reference arithmetic remains: week 84 versus 70 (+20%); appliances 18+14+8+6=46; other 38; refrigerator 16.7% and other 45.2%; MTD 260×3=780; budget 1200−780=420 (65% used); full-cycle stipulated 450×3=1350; excess 150 (12.5%); conditional reduction 150/3=50 kWh; next-day stipulated 21×3=63. Combined washing machine/refrigerator 32 kWh costs 96 and accounts for 38.1%. Do not independently regenerate these forecasts with a guessed algorithm.

The approved reference provides no current power/device contact data or period-specific appliance breakdown for yesterday/MTD. Those fields are deliberately unavailable rather than imported from unrelated October samples. The paired next-day and historical unavailability examples record actual implementation gaps.

## 8. Review decisions and acceptance

The [availability review](../backend/assistant-data-availability.md) assigns each service gap and decision to an owner and implementation checkpoint. Ahmed's six names and approved capability scope are the source requirements; exact signatures, new selectors, chat statuses/limits/deduplication, reference encoding and fixture cycle above are **proposals**, not recorded team agreement.

Before accepting #25:

- Ahmed confirms capability coverage, period defaults, exact signatures and the relationship to #27 orchestration.
- Umut checks service feasibility, scoped authorization, calculation ownership and named gaps (#35); runtime ownership acceptance is verified when #16 and the services exist.
- Miray reviews answer/status/reference display, locale behavior and independent authenticated chat transport. Automated source inspection is not her review.
- Next-day/historical forecast and topic/period insight lookup are either assigned concrete services/checkpoints or remain explicitly unavailable.
- Examples pass schema/semantic checks and a future integrated test uses two accounts, owned conversations and authorized evidence against actual services. Do not mark runtime integration complete from JSON examples.

Publication is for review. No GitHub issue comment, assignment change, board update or merge is part of this increment.

## 9. Local verification

The contract/example suite passed **83 tests**; the full backend suite passed **175 tests**, with one existing Starlette/httpx deprecation warning. Checks cover all 26 JSON payloads, rejected model-supplied access arguments, schema shapes, offset-bearing dates, arithmetic, equivalent elapsed periods, zero/missing distinctions, forecast target totals, bilingual references and independent variant run/revision identities. These are structural/example checks, not live authentication, provider or service execution.

Run `python -m pytest tests/test_assistant_contract.py -q` from `backend` after the existing dependency setup; use `python -m pytest -q` for the full suite. No new dependency or frontend behavior is introduced.
