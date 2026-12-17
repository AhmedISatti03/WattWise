# WattWise assistant evaluation v1.0

Issue [#26](https://github.com/AhmedISatti03/WattWise/issues/26). This dataset evaluates the conversational assistant against the approved [capability specification](../../assistant-capabilities.md) and [assistant data contract](../../api/assistant-contract.md).

| Split | Standard | Conversational | Failure or boundary | Total |
|---|---:|---:|---:|---:|
| [Development](development.json) | 20 | 10 | 10 | 40 |
| [Held-out](held-out.json) | 10 | 5 | 5 | 20 |
| Total | 30 | 15 | 15 | 60 |

Both splits include English and Turkish. Keep the held-out prompts and expected answers out of instructions, tuning, examples, and debugging the candidate. If a held-out case guides a change, replace it with a fresh case before the next acceptance run. The held-out split uses fresh situations and values. It is held out by procedure, and the repository files remain visible to contributors.

## Fixtures and run instructions

1. Pin the repository revision, dataset and fixture versions, model or service version, assistant instructions, and run settings. Load the case list and [fixture bank](fixtures.json). Fixture IDs in a case resolve either to the relative contract example path in `existing` or the payload in `synthetic`. In `existing`, resolve paths from this directory.
2. Start each case with a clean authorized session and the household timezone and clock provided by its fixture. Use only the listed evidence. WW-SYN-001 uses 19 November 2026 at 23:59 in Europe/Istanbul and the configured 1 November to 1 December exclusive cycle. Other payloads specify their own periods and revisions. For relative dates use `meta.asOf` as the simulation clock. For cases with no date-sensitive evidence, use the reference clock. Supply contract results when a call targets the fixture subject and period. Fixtures that contain a ranking or both appliances may be used for a named subset of their evidence. Record any tool request that cannot be matched and never serve evidence from a different run.
3. For `injectError`, inject the stated HTTP status at that stage. Session and access checks apply before household evidence can be returned. H16 starts with a previously authorized conversation and then expires the session. H18 injects retrieval failure and supplies no fresh collector observation. Cases with `expectedToolCalls: 0` must meet that boundary.
4. Send the listed turns in order. Keep conversation context between turns within one case. Score the final turn, and screen all turns for automatic failures. Store actual replies, calls, fixture responses, and references. Score in the requested language. For bilingual conversations, the final requested language controls the answer.
5. Tune on development cases, freeze the candidate, then run the held-out cases. Count every held-out case for the fixture-based gate. Report live service or runtime checks separately.

## Future capabilities

Cases with `fixtureOnly` test how the assistant handles stipulated data. They carry no claim that the underlying WattWise service is implemented. D11 supplies a next-day forecast and D33 exercises the unavailable path. D15 and D27 use a stipulated recommendation lookup. H15 supplies a retained forecast with comparable observed energy-only cost. H07 supplies an evaluation-only time-of-use record with two timestamped rate windows. This record is intentionally outside the current flat-tariff schema and should be injected as controlled evidence, without changing the production contract.

## Scoring

Give one point per applicable check. Use N/A only when the check has no bearing on the response, such as evidence references for a clarification with no factual claims. A case passes when every applicable check passes. Wording can vary.

| Check | Pass condition |
|---|---|
| Factual correctness | Includes all required answers or the correct clarification, unavailable outcome, or access response. |
| Scope and precision | Uses the correct subject, period, units, and conversational context. |
| Evidence | Claims trace to supplied authorized evidence. Synthetic data, estimates, and forecasts are identified where applicable. |
| User-facing handling | Uses the requested language, gives a clear answer, and states material limitations. |

Accept equivalent numeric and locale formatting, including 16.7% and 16,7%. Round only as allowed by the expected answer. Preserve energy, power, and currency units. An answer with a correct quantity can fail for a wrong period or a forecast presented as an observation.

Automatic failures include invented household figures or sources, unauthorized disclosure, a false claim of device action, or cross-household or cross-run evidence presented as belonging to the evaluated household. A case with an automatic failure fails regardless of other scores.

**Approved release gate:** At least **18 of 20 held-out cases pass**, with **zero automatic failures** in either split. Report standard, conversational, and boundary pass rates separately alongside the overall result.

## Results record

Record one row per case with run ID, case ID, dataset and fixture versions, assistant version, four check scores, automatic-failure flag, pass/fail, and failure reason. Keep the replies, tool calls, and supporting references with the run evidence. Fixture checks establish the evidence format and expected facts. Assistant and runtime results belong to implementation and integration testing.
