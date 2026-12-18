# Ingestion conformance examples for #17 / #30

These synthetic examples show seven calls to `POST /api/v1/collector/readings/batch` in order. Each file contains the JSON request, expected HTTP status, response and effects. The [schema](../../../ingestion-batch.schema.json) covers request envelopes, individual events and outcomes. The approved rules are recorded in the [shared ingestion/simulation record](../../../../backend/ingestion-simulation-decisions-v1.md).

## Provision and run the examples

1. Use the [account quick start](../../../../../backend/README.md#account-and-settings-integration-16-and-21) to migrate the database, start the backend, sign in and create a household. Use the session cookie, allowed Origin and `X-CSRF-Token` on the following household mutations. Supply a fresh `Idempotency-Key` for each distinct registration.
2. Create a collector at `POST /api/v1/households/{id}/collectors` with `{"name":"Example collector","sourceType":"synthetic"}`. Save the returned token for the collector. A repeat using the same key returns the same ID with `token: null`. Owner reads also omit the token. `DELETE /collectors/{collectorId}/token` under the same household immediately revokes it.
3. Create a device at `POST /api/v1/households/{id}/devices` with `{"name":"Example monitor","scope":"household","sourceType":"synthetic","collectorId":"<returned ID>"}`. Register the run at `POST /api/v1/households/{id}/ingestion-runs` with `runId` set to `seed-42-ingestion`, the returned `collectorId`, `clockAt` set to `2026-10-28T13:00:00Z` and `resetSchedule` set to `[{"deviceId":"<returned ID>","observedAt":"2026-10-28T12:00:00Z"}]`.
4. Replace the sample collector and device IDs inside each fixture's `request` with the registered IDs. Submit those request bodies with `Authorization: Bearer <token>` to `/api/v1/collector/readings/batch`. Before file 07, advance `clockAt` to `2026-10-28T14:01:00Z` with `PATCH /api/v1/households/{id}/ingestion-runs/seed-42-ingestion/clock`.
5. Read back the rows using the owner cookie and `GET /api/v1/households/{id}/readings`. Use the same device and run with `/readings/coverage?resolution=hour` and the requested range to verify whether a counter interval supports each bucket. Use a fresh run and fresh event UUIDs when repeating the example on the same collector.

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

The service captures the first receipt after acquiring the collector's write lock and returns acknowledgements after commit. The query API keeps scope, source, original measurement and collection times, the selected observation time and first receipt time distinct. A device's observation timestamp can stay the same when a late reading changes its reading revision. Simulated reset markers must match the owner-registered schedule and the preceding accepted energy event. Physical batches accept ordinary readings, with physical reset corroboration tracked under #4.

From `backend`, run `python -m pytest tests/test_contract_conformance.py tests/test_ingestion.py -q` to check the examples against both the schema and the running API in the test environment.
