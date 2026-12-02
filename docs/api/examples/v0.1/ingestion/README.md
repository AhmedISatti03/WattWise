# Ingestion conformance examples for #17 / #30

These synthetic examples show seven calls to the future `POST /api/v1/collector/readings/batch` endpoint in order. Each file contains the HTTP JSON `request`, expected status, JSON `response` and expected effects. The surrounding fields describe the example. The [schema](../../../ingestion-batch.schema.json) covers request envelopes, individual events and outcome shapes. Ahmed confirmed the reviewed behavior on 1 December 2026 in the [shared ingestion/simulation record](../../../../backend/ingestion-simulation-decisions-v1.md). These examples check conformance; they do not demonstrate a running ingestion service or constitute Miray's human review.

Assume a simulated household collector and monitor are registered to `seed-42-ingestion`, the scenario clock has reached `2026-10-28T13:00:00Z` for calls 1–6, and that run records a reset at 12:00Z. Advance the authorized scenario clock to `2026-10-28T14:01:00Z` before call 7. Each request uses the collector’s bearer credential. The example server receipt dates are intentionally later than the scenario observation dates. The 120-second future tolerance uses the authorized scenario clock; the delayed-insert window uses the device/run's newest observation, not wall-clock receipt age. These old observations are therefore not rejected simply because their receipts are dated in November.

| Sequence | Expected result |
|---|---|
| [1. Success](01-success.json) | Two observations commit and support the 2 kWh total across 08:00–10:00Z. |
| [2. Mixed validity](02-mixed-validity.json) | A valid reading commits, and a negative import counter is rejected individually. |
| [3. Identical retry](03-identical-retry.json) | Retrying a committed event reuses its receipt time and leaves its row count at one. |
| [4. Changed duplicate](04-changed-duplicate.json) | A reused event ID with a different counter yields `event_conflict`. |
| [5. Verified reset](05-verified-reset.json) | Epoch 1 starts with a baseline. The cross-reset interval is unavailable and the next delta is 0.5 kWh. |
| [6. Delayed reading](06-delayed-reading.json) | An earlier same-epoch reading resolves two 1 kWh hourly buckets and preserves the 2 kWh total. |
| [7. Single-measurement readings](07-single-measurement.json) | Energy-only and power-only readings are accepted with `partial_measurement`; power-only data does not establish additional energy. |

Validate the envelope separately from each event. The mixed-validity file deliberately contains an invalid event; its envelope and response are valid, while that event fails `readingEvent` and has a rejected outcome. A schema that validates every envelope item as a valid event would incorrectly prevent this approved partial-batch behavior.

The conformance tests check input-order indexes, identity preservation and original receipts across retries, changed duplicate rejection, reset linkage, no cross-reset delta, delayed interval replacement, single-measurement acceptance, negative events and count limits. The real service must additionally enforce the 1 MiB encoded body limit, authorization/registered identity, finite parsed values, clock windows, uniqueness and concurrency, neighbour/schedule-based reset validation, durable commit and recalculation. JSON Schema alone cannot prove those behaviors.

The public mock API serves separate dashboard examples; these ingestion requests are not sent to it. Run structural/example checks from `backend` with `python -m pytest tests/test_contract_conformance.py -q` after the documented dependency setup.
