# Assistant data availability review

**Status:** Proposal for review · **Date:** 6 December 2026
**Inspected base:** `dev` at `6914329110bd00a89ce432bd63e4ad6193ae7692`
**Related:** [#25 — function and chat contract](https://github.com/AhmedISatti03/WattWise/issues/25), [#35 — Umut's backend feasibility review](https://github.com/AhmedISatti03/WattWise/issues/35)

This review maps Ahmed's [six proposed functions](https://github.com/AhmedISatti03/WattWise/issues/25#issuecomment-7446137915) to actual repository code and planned backend work. Read it alongside the [approved capability specification](../assistant-capabilities.md), [proposed assistant contract](../api/assistant-contract.md), [shared API contract](../api/frontend-contract.md) and [backend task mapping](task-mapping.md). It records technical findings, not Ahmed's or Miray's acceptance of the proposed interfaces. No issue comment or completion state is implied.

## What exists today

The [application implementation](../../backend/src/wattwise/main.py) exposes health checks and, when explicitly enabled, public synthetic overview/device fixtures. The [migration](../../backend/migrations/versions/0001_service_state.py) supplies foundation metadata, not household business records. There are no implemented accounts, household ownership queries, reading ingestion, aggregate services, cost calculations, forecasts, insight queries or assistant endpoint.

The mock API's fixed October week/day responses support frontend development. They cannot supply arbitrary dates, November WW-SYN-001 data, authenticated household evidence or evidence that readings were persisted. The new contract's synthetic responses are similarly independent development material. JSON/schema validation does not establish runtime authorization or correctness of an unimplemented service.

## Availability by function

All six callable functions remain proposed. Backend units BE06–BE10 are the planned work units in the existing task mapping, not evidence of existing modules or newly created issues.

| Function | Planned service and repository sources | Supported shape and calculation requirements | Current availability / dependency |
|---|---|---|---|
| `get_household_summary` | BE06 aggregates and contributions over #17 stored readings / #18 runs. [Consumption rules](../api/frontend-contract.md), [confirmed ingestion rules](ingestion-simulation-decisions-v1.md). | Explicit half-open period; household total, monitored appliance rankings/shares, valid unattributed remainder and optional equivalent-period comparison. Keep compatible source/run, interval and coverage. Appliance energy is included within the household total. Shares need a positive denominator; zero-baseline percentage change is unavailable. | Only fixed mock week/day values exist. Owned aggregation, comparison and ranking services require #16 ownership, #17/#18 data and BE06 implementation. |
| `get_consumption_trend` | BE06 bucket aggregation. [Confirmed coverage/query rules](ingestion-simulation-decisions-v1.md), [dashboard examples](../api/examples/v0.1/normal.json). | Explicit period, resolution and optional owned device. Return kWh buckets, coverage and gaps. Hourly queries cap at 31 days; daily at 366 days. A compatible counter interval may establish a broad total without supporting smaller buckets; do not distribute energy into unsupported intervals. | Mock supports two fixed daily selections only. Arbitrary ranges, hourly data and persisted trend calculation remain BE06 work. |
| `get_device_status` | BE06 status projection over #17 observations and #18 collector heartbeat/scenario clock. [Ingestion/simulation decisions](ingestion-simulation-decisions-v1.md), current [demo device projection](../../backend/src/wattwise/main.py). | Latest available household power in W; monitor/appliance/collector identity and reported state; observation, receipt and contact times, freshness and `asOf`. Power-only events can support power without establishing energy. Device loss, collector delay and browser request failure stay distinct. | Frozen mock JSON exists. Live persisted status and freshness calculations do not. Approved simulated thresholds 30 s stale / 180 s collector unreachable are not validated physical-device thresholds. |
| `get_billing_context` | #16 settings and BE07 costs over BE06 energy. [Account/settings approval](account-settings-decisions-v1.md), [cost/forecast proposal](../api/frontend-contract.md). | Selected-period household/appliance energy-only cost, effective tariff and exclusions; separately labelled configured-cycle budget used/remaining. Match currency, charge basis, period and settings revision. Missing tariff withholds money, not valid kWh; missing budget withholds budget comparisons. | Settings schemas and fictional arithmetic examples exist. Runtime cost calculation is absent. Supplier schedules, monetary rounding and historical corrections retain later decisions. |
| `get_forecast` | BE07 explainable baseline, later an accepted #28 model through the same result interface. [D09 decisions](decision-log.md), [existing forecast proposal](../api/frontend-contract.md). | Configured-cycle forecast carries its target, calculation time, inputs, method/version, eligibility, maturity and limitations. Approved baseline uses latest seven complete valid days within cycle, reliable elapsed energy and household-midnight recalculation. Never compare a stale result with a changed budget/tariff revision. | No forecast service exists. End-of-cycle is the planned baseline target. Next-day model/service and historical forecast retention/retrieval are named gaps; see below. Stipulated fixture outputs do not resolve them. |
| `get_insight_evidence` | BE09 rule/evidence service over BE06/BE07, wrapped by BE10. [Insight proposal](../api/frontend-contract.md), [insight scenarios](../insight-scenarios.md). | Owned insight-ID lookup returns observation, rule/version, applicable period, currentness, evidence, supported impact and limitations. Existing cycle listing can supply candidate insights. A proposed topic+period selector must remain allowlisted and return explicit no-match/ambiguous outcomes. | No insight service exists. ID lookup is already proposed in the shared API. Topic lookup without an ID is a new contract proposal, not an existing endpoint or approved capability implementation. |

## Forecast availability answers

- **End of configured cycle:** feasible planned BE07 baseline. The approved algorithm direction does not settle partial-day treatment, forecast expiry/maturity or fresh budget-warning rules. These require their implementation checkpoint before integrated acceptance.
- **Next day:** required where available by #24, but no agreed backend model, calculation or endpoint currently supplies it. Report a typed unavailable result. Ahmed and Umut must agree the target and model under BE07/#28 before enabling numerical answers. A cycle projection must never be relabelled as tomorrow's forecast.
- **Previous forecasts:** not currently available. Meaningful comparison requires retaining the forecast as issued, its original inputs/method/settings revisions and target, then comparing it with later observations under a defined coverage policy. Recomputing old periods with later readings is not historical forecast retrieval. Retention, lookup and evaluation rules need a decision before BE07/BE10 expose them.

## Insight lookup without an ID

The current shared API proposes owned insight-ID detail and cycle insight listing. It does not establish a topic search implementation. The assistant contract proposes a discriminated selector: either `insightId`, or an allowlisted `topic` and explicit period. The backend should apply the same household/run constraints to both paths and return zero or more relevant evidence records with explicit availability/currentness. No match does not imply no consumption or zero potential savings. Multiple plausible subjects require clarification rather than an invented ID. Quantified savings require an authoritative impact calculation; general advice must be identified as such.

This is feasible as a BE09/BE10 extension once stored evidence, indexed scope and topic semantics are agreed. It is not delivered by this review.

## Authorization design and future acceptance checks

The [approved session rules](account-settings-decisions-v1.md) and shared contract require the backend to authenticate the session and derive household scope independently of model arguments. Function calls must use that authorized context. A household ID, device ID, conversation ID or reference supplied by a model is never proof of access. Collector credentials and provider secrets are separate from browser sessions. Browser chat submissions must follow the approved exact-Origin and CSRF checks; authenticated browser requests use credentials. No raw SQL, arbitrary URL execution or device-control function is part of this interface.

**Enforcement is not implemented at this base.** Future request/database integration tests must establish all of the following:

1. Absent, expired and revoked sessions fail with 401; an authenticated account requesting another household's object receives 404 without disclosing its existence.
2. Both initial and follow-up calls validate device, insight, forecast, conversation and evidence-reference ownership. Changing arguments or reusing another account's identifiers cannot bypass the check.
3. The backend chooses the authorized household and synthetic run. Results never combine independent runs, and evidence lookup remains bound to the original authorized result/scope.
4. Untrusted/missing Origin and invalid CSRF fail for browser mutations. Provider and collector credentials never appear in browser responses, model-visible arguments or public references.
5. Logout/expiry clears private frontend context. A subsequent user cannot inherit private conversation/evidence caches. Any retained conversation must be reauthorized on every request.
6. Provider timeout/failure returns an isolated assistant error while ordinary application services continue working. A retry does not duplicate accepted chat submissions within the agreed idempotency scope.

## Period and synthetic fixture reconciliation

WW-SYN-001 uses 19 November 2026 at 23:59 Europe/Istanbul, four synthetic appliances and stipulated forecasts. Dashboard fixtures use a separate October snapshot and three appliance devices. Preserve both sources and keep them isolated; the four-appliance evaluation fixture does not expand the physical MVP's 2–3-appliance acceptance scope.

Calendar-month consumption questions should resolve to calendar-month periods in the household timezone and applicable scenario clock. Budget/forecast comparisons instead require a matching configured billing cycle. To replay WW-SYN-001's monthly budget examples, the assistant contract proposes a 1 November→1 December billing cycle **as an explicit fixture assumption for review**; the approved capability text did not specify those boundaries. It does not change real users' configured cycles. At the 19 November cutoff, compare the prior week over the equivalent elapsed local interval, not an entire prior week. Do not silently call the current partial cutoff four completed days.

The capability fixture's forecast values remain stipulated outputs, not simulator conformance or model-performance evidence. Simulator generation through real ingestion remains #18 after #17.

## Decisions, owners and checkpoints

| Item | Owner / reviewers | Checkpoint and dependent work |
|---|---|---|
| Six function signatures, common availability/error shape and supporting references | Ahmed owns #25; Umut reviews authorization/feasibility; Miray reviews presentation | Before BE10/#27 integration. This document supplies the #35 feasibility review; teammate agreement is pending. |
| WW-SYN-001 billing-cycle and exact cutoff interpretation | Ahmed with Umut; Miray checks displayed periods | Confirm the fixture replay assumptions before #26 evaluation or #18 conformance claims. |
| Real household ownership/session service | Umut, with Miray's #21 integration | #16 acceptance before functions can supply private household records. |
| Persisted source/run-aware energy, coverage and device state | Umut; Miray checks #22/#23 display | #17/#18 and BE06 before integrated summary/trend/device availability. |
| Cost rounding, tariff effective boundaries and historical corrections | Umut proposes BE07; Ahmed confirms product rules | Before computed monetary results or supplier claims; preserve fictional energy-only labelling meanwhile. |
| End-of-cycle baseline freshness/maturity and partial-day policy | Umut owns baseline; Ahmed reviews; Miray reviews limitations | BE07 and #28 comparison checkpoint before forecast-based budget conclusions. |
| Next-day forecast model and service | Ahmed and Umut through BE07/#28 | Keep unavailable until an accepted backend target/model and data requirements exist. |
| Historical forecast storage, retrieval and comparison policy | Umut proposes storage/service; Ahmed specifies #26/#28 evaluation needs | Before advertising historical forecast comparisons; agree retention before persisting them. |
| Topic/period insight selector, ambiguity/no-match and impact evidence | Umut proposes BE09/BE10; Ahmed confirms #25 semantics; Miray reviews states | Before topic lookup or quantified personalized suggestions are enabled. |
| Chat limits, conversation ownership/retention, provider timeout and streaming | Ahmed leads #27 with Umut/Miray | Agree before real provider integration or retained chat data. Nonstreaming examples do not settle long-term retention. |

The next acceptance step is Ahmed's contract review and Miray's interface review. No human sign-off, implemented authorization, completed runtime task or issue closure is claimed here.
