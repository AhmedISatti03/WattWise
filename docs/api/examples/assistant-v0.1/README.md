# Synthetic assistant function and chat examples

These are independent contract examples for [#25/#35](../../assistant-contract.md), validated by the named definitions in [assistant-contract.schema.json](../../assistant-contract.schema.json). They are not implemented API routes, accepted tool execution, live sessions, provider outputs, stored readings or evidence of simulator/model accuracy. Every response is explicitly synthetic. The capability specification remains unchanged.

## Fixture context

Normal WW-SYN-001 uses simulation cutoff `2026-11-19T23:59:00+03:00`, timezone `Europe/Istanbul`, and run `ww-syn-001-contract-run`. `fixtureId` identifies the reference, not an implemented simulator seed. The configured cycle 1 November→1 December is a **proposed replay assumption**, needed to align the approved reference's monthly budget/forecast. Current and previous weeks use equivalent elapsed periods. The last Thursday bucket is partial in time, while coverage through the cutoff is complete.

Examples 08–15 are alternative edge cases with **distinct run IDs and data revisions**, not additional measurements in the normal run. Example 19 shares the unavailable-next-day case 11; example 21 and its references share disconnected case 09. Never combine their values with normal references. October dashboard fixtures are a separate source and are not modified.

## Payload index

| File(s) | What they demonstrate |
|---|---|
| [01 household summary](01-household-summary.json) | 84 versus 70 kWh, monitored ranking, shares, 38 kWh remainder and combined-device 32 kWh selection. |
| [02 trend](02-consumption-trend.json) | 18/20/22/24 kWh buckets with explicit elapsed cutoff. |
| [03 device status](03-device-status-missing.json) | Current W/contact state unavailable: #24 supplies no such evidence. No unrelated October power value is imported. |
| [04 billing](04-billing-context.json) | Selected-week costs, effective fictional flat tariff, separate cycle budget actuals and stipulated forecast budget position. |
| [05 cycle forecast](05-cycle-forecast.json) | Stipulated full-target 450 kWh versus remaining 190 kWh, dated method/provenance and limitations. |
| [06 next-day stipulated](06-next-day-stipulated.json) | Required future next-day shape with 21 kWh / 63 TRY; **not** an available runtime model/service. |
| [07 insight evidence](07-insight-evidence.json) | Proposed topic/period selector, monitored ranking evidence and general efficiency suggestion, no unsupported quantified savings. |
| [08 valid zero](08-valid-zero.json) | Known 0 kWh retained; shares and zero-baseline percentage remain null with reasons. |
| [09 disconnected device](09-disconnected-device.json) | Missing fridge energy, unreliable complete ranking/remainder withheld; household total preserved. |
| [10 missing tariff](10-missing-tariff.json) | Null costs and budget comparisons; configured budget retained. |
| [11 next-day unavailable](11-next-day-unavailable.json) | Honest service-gap result paired with the stipulated shape in 06. |
| [12 historical forecast unavailable](12-historical-unavailable.json) | No retained forecast service; no reconstruction using later data. |
| [13 topic lookup unavailable](13-topic-lookup-unavailable.json) | Proposed selector does not imply implemented search. |
| [14 empty household](14-empty-household.json), [15 insufficient history](15-insufficient-history.json) | Successful business-level unavailability, not fabricated zero or request failure. |
| [16 English chat](16-chat-answered-en.json), [17 Turkish chat](17-chat-answered-tr.json) | Same referenced values, equivalent elapsed comparison and source metadata across both languages. |
| [18 clarification](18-chat-clarification.json), [19 insufficient data](19-chat-unavailable.json), [20 unsupported](20-chat-unsupported.json), [21 partial answer](21-chat-partial.json) | Distinct UI outcomes and supporting references where applicable. |
| [22 provider failure](22-provider-error.json), [23 unauthorized](23-unauthorized.json), [24 unowned record](24-unowned-record.json) | Common error bodies, delivered with HTTP 503/401/404 respectively. No private household data included. |
| [25 yesterday](25-yesterday.json), [26 month to date](26-month-to-date.json) | Approved 22/260 kWh household totals; missing period-specific appliance data remains unavailable. Their energy-only costs are 66/780 TRY at the fixture rate. |

Function examples contain `{request,response}`; requests validate as `FunctionCall`, responses as `FunctionResult`. Chat examples 16–21 validate as `ChatRequest`/`ChatResponse`. Files 22–24 are `ErrorResponse` bodies with the stated HTTP statuses. Illustrative request IDs are not real HTTP request IDs; UUID-shaped client IDs are reused only across independent test conversations, never as a sequence of accepted chat submissions.

## Validation

After the existing [backend dependency setup](../../../../backend/README.md), from `backend`:

```sh
.venv/bin/python -m pytest tests/test_assistant_contract.py -q
```

On Windows use `.\.venv\Scripts\python.exe -m pytest tests/test_assistant_contract.py -q`. Tests check transport shapes and worked arithmetic/period/source invariants, and reject representative invalid payloads. They do not execute authentication, authorizing database queries, models, insight lookup, a real chat service or human review. Runtime authorization and numerical-service integration require the future acceptance checks in the contract.
