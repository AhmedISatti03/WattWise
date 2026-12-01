# Confirmed ingestion and simulation decisions

**Decision owner:** Muhammad Ahmed Satti  
**Confirmed:** 1 December 2026  
**Applies to:** #30 specification follow-up, #17 ingestion and #18 simulation  
**Reviewed source:** Umut's Priority 2 and Priority 3 recommendations in the decision log at commit `82e99ed3e21b37d0b48513acc5281e5d166b5c85`  
**Approval evidence:** [Ahmed's #30 confirmation](https://github.com/AhmedISatti03/WattWise/issues/30#issuecomment-7296572355)  
**Status:** Behaviour confirmed; implementation, schema/example conformance and teammate acceptance checks remain separate.

Read this record alongside the [decision log](decision-log.md), [shared API contract](../api/frontend-contract.md), [ingestion schema](../api/ingestion-batch.schema.json) and [scenario definitions](scenario-definitions.md). This is an approval record, not a second API specification. Existing account/settings approvals remain in [their shared record](account-settings-decisions-v1.md).

## Reconciliation of earlier discussion

The review confirmed Umut's recommendations rather than adding a replacement design. Two preliminary suggestions from Ahmed's review discussion were superseded:

- Cumulative energy is **not mandatory on every event**. Accept energy-only or power-only readings, requiring at least one supported measurement. Power-only data can support current power; energy totals require compatible cumulative energy evidence.
- Event uniqueness is **registered collector ID + event ID**, not device ID + event ID. A separate device/run observation-time collision check also applies.

Household energy includes appliance energy. Use the household monitor as the total; appliance readings explain parts of it and must not be added again. Synthetic and physical sources and different synthetic runs must remain distinguishable.

## Confirmed #17 behaviour

### Source, measurements and timestamps

Use registered collector and device identity, household/appliance scope, simulated/physical source and a simulated run identity. Follow the existing versioned payload and naming in the shared contract. Keep device measurement time, collector observation time and backend receipt time distinct. Select the trusted observation using the stated timestamp basis; explicitly use collector observation where a trusted device timestamp is unavailable. Receipt time must not silently replace observation time.

Accept finite nonnegative active imported cumulative energy in kWh and active import power in W. Either measurement may be null when the other is present; identify partial measurements with quality flags. Reject both absent, invalid values, unsupported units/types and export measurements. Do not infer import from net readings or clamp negatives to zero. Physical plausibility and device-model reset corroboration remain hardware-adapter work under #4.

### Retry and conflict behaviour

Identify events by (registered collector ID, event ID). An identical immutable event returns `already_stored` and its original receipt time; a changed duplicate returns `event_conflict`, preserving the original record. A different event at the same device/run observation time returns `observation_conflict`. A new event ID does not bypass validation. Check known event identities before reapplying the late-arrival window. Preserve atomicity under concurrent deliveries and acknowledge accepted events only after commit.

### Counter epochs and resets

Start at epoch 0 and advance exactly one epoch for a verified reset. The reset event references the newest accepted counter in the preceding epoch of that device/run, occurs later and supplies a lower counter. Require an explicit reset marker and evidence. Validate simulated resets against the registered run schedule. Physical resets require approved device-specific corroboration under #4.

Reject unsupported decreases and skipped epochs; do not invent consumption across a reset boundary. The first compatible counter in the new epoch is a baseline; subsequent compatible counters can establish energy. A reset recovered above the old value remains unsupported pending suitable device-model evidence.

### Batches

Permit 1–1,000 events and at most 1 MiB UTF-8 body size. Start senders at 100 events per request and split larger imports. Process individual valid/invalid events within a valid envelope, returning in-order `accepted`, `already_stored` or `rejected` outcomes with reasons. A processed envelope returns HTTP 200, including mixed results.

Request-level failures produce no per-event acknowledgements. Malformed JSON, invalid envelopes, authorization and body-size failures reject the request as specified in the contract. A temporary commit failure returns 503 and permits retry of the original payload. Never claim storage before durable commit.

### Timing and delayed data

Allow at most 120 seconds future skew relative to server UTC for physical events or the authorized scenario clock for simulated observations. A new delayed event may be at most 30 days behind that device/run's newest accepted observation; initial ordered historical backfill can begin earlier.

Validate inserted readings against both neighbouring counters and reset boundaries. Reject readings that would invalidate established reset evidence. Recompute affected intervals in observation order and invalidate dependent buckets, costs, forecasts and comparisons. Preserve first durable receipt time. Freshness follows the newest observation, not recent delivery of old data.

### Coverage and queries

Compatible nondecreasing same-epoch counters establish energy over their exact half-open interval. Use a delta in a bucket only when its interval fits wholly. A supported broader total can remain available while finer buckets are unavailable. Never evenly distribute unsupported consumption or extrapolate beyond evidence. Preserve true zero, partial values and actionable coverage explanations.

Default reading pages to 100, cap at 1,000, order by (observedAt, readingId) and use a cursor bound to the same household and filter. Cap hourly consumption queries at 31 days and daily queries at 366 days. Invalid/reversed ranges return 422. These backend capabilities do not require new frontend controls now.

## Confirmed #18 behaviour

- Historical observations every 60 simulated seconds; live readings every 10; independent collector heartbeat every 60.
- Device stale at 30 simulated seconds without a successful observation; collector unreachable at 180 without contact. Keep these signals distinct from browser request failures. Historical delivery must not falsely make devices live. These are synthetic-demo thresholds; hardware cadence remains separate.
- Use one scenario clock for observations, freshness and replay. Support 1× and 10× replay consistently. After expected outcomes are acknowledged and accepted readings committed, freeze completed replay at its cutoff and expose `completed` clearly. A deliberately simulated disconnection before completion remains visible.
- Seed, scenario version, run identity and time range support repeatability. Same-run retries preserve event identities; a fresh run uses a new namespace. Select a consistent run for each calculation; never aggregate separate demonstrations together.
- Require explicit owner confirmation for resetting the named isolated synthetic run. Fence/stop its writers, restrict deletion and derived-result cleanup to that run, and preserve other runs and physical data.
- Generate through the real authenticated #17 ingestion API, persist readings with provenance, and serve computed results from storage. Fixed mock responses remain frontend-development tools.
- Demonstrate persistence after restart, reproducible totals/retries, missing data, disconnect, recovery and completed replay. Miray verifies the corresponding screen states.

## Remaining work and approval boundaries

The approved behaviours above replace the earlier pending product decisions for these increments. Existing transport spellings, UUID/version details, result indexing/null conventions and the full HTTP/rejection-code tables remain Umut's concrete implementation specification; not every spelling was separately presented as a new product decision. Check schema, worked examples and implementation against one shared contract. Record inconsistencies or genuine new shared behaviour for review rather than silently changing the approved rules.

Umut should finish that conformance check and provide the #30 review summary and acceptance evidence. Miray's relevant display review must be recorded. Confirmation does not establish passing tests or completion of #17/#18.

Implementation order remains #16, then owned #17 ingestion, then #18 simulation. Account/settings decisions are unblocked; ingestion and simulation may be prepared now but depend on their underlying services. Do not mark these implementation tasks Done from this approval.

Later supplier/tariff rounding, forecast maturity, bill extraction, insight lifecycle and assistant-function/provider decisions retain their existing owners and checkpoints. Real hardware #4 and supplier samples #3 remain separate. This record does not silently approve the rest of the scenario catalogue or later feature proposals.

## Acceptance evidence to retain

For #17, show restart persistence, ownership enforcement, mixed-batch results, identical retries, changed/observation conflicts, verified resets, late-arrival recalculation, safe coverage and pagination. For #18, retain seed/version/run/range, expected and actual outcomes, unique stored counts, replay speed/completion, restart checks and isolated reset results. Record actual commands, commit and limitations.

Keep #30 open until its documentation consistency and relevant interface-review deliverables are satisfied. No issue or board state changes are implied by this record.
