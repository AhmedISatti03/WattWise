# WattWise — AI Assistant Capability Specification

**Version:** 1.0  
**Author:** Muhammad Ahmed Satti  
**Issue:** #24  
**Status:** Approved  
**Project:** WattWise

## 1. Purpose

The WattWise AI assistant provides a natural-language interface through which users can understand household electricity consumption, monitored appliance usage, estimated energy costs, forecasts and potential energy-saving opportunities.

The assistant acts as an intelligent interpretation layer over authorized WattWise backend services. It does not replace authoritative calculations, monitoring infrastructure or forecasting models.

The initial integrated demonstration uses explicitly labelled synthetic household and appliance readings. Successful demonstration with synthetic data does not establish physical monitoring accuracy.

## 2. Supported capabilities

### 2.1 Household energy consumption

The assistant shall support:

- Current-day, previous-day, weekly and monthly consumption queries.
- Historical consumption comparisons across equivalent periods.
- Percentage changes in consumption where supported.
- Identification of high-consumption intervals.
- Latest available household power readings with timestamps and freshness information.

Energy and power must remain distinguishable through their correct units.

### 2.2 Appliance analysis

The assistant shall support:

- Individual monitored appliance consumption.
- Rankings of monitored appliances.
- Estimated appliance energy costs.
- Appliance contributions to total household consumption.
- Historical appliance consumption comparisons.
- Unattributed household consumption where supported.
- Latest recorded device connectivity status.

Appliance rankings must not be presented as comprehensive household rankings when appliances remain unmonitored.

Household and appliance consumption must not be double-counted.

### 2.3 Costs and budgets

The assistant shall support:

- Estimated daily, weekly and monthly energy costs.
- Estimated appliance-specific energy costs.
- Configured tariff information.
- Current expenditure against configured budgets.
- Remaining budget and percentage utilization.
- Forecasted budget excess or remaining budget.

Estimated energy-only costs must not be represented as official supplier bills.

### 2.4 Forecasts

The assistant shall support:

- Available next-day consumption forecasts.
- Estimated end-of-month energy costs.
- Forecasted budget positions.
- Explanations of available forecast inputs and trends.
- Forecast maturity and relevant limitations.
- Historical forecast comparisons where previous forecasts are retained.

The assistant must retrieve authoritative backend forecasts rather than independently generating numerical predictions.

The capability must accommodate the initial explainable baseline and any subsequently accepted ML forecasting model.

### 2.5 Recommendations

The assistant shall provide:

- Personalized energy-saving recommendations supported by available evidence.
- Prioritized monitored appliance recommendations.
- Budget-related consumption-reduction suggestions.
- Tariff-aware recommendations.
- Historical comparisons to help users assess consumption changes.
- Clearly distinguished general energy-saving advice when personalized evidence is unavailable.

Recommendations should identify the observation, suggested action and potential impact where supported.

Quantified savings require authoritative supporting evidence. Savings must not be guaranteed.

### 2.6 Conversational follow-ups

The assistant shall support natural follow-up questions that retain relevant conversational context, including:

- Changing the requested period.
- Changing the appliance or household subject.
- Switching between consumption and estimated costs.
- Requesting explanations for observed changes.
- Moving from observations to forecasts or recommendations.
- Requesting simpler or more detailed explanations.

Relevant context must be retained during an active conversation. Fresh backend evidence must be retrieved when required.

## 3. Evidence and reliability

All household-specific factual and numerical claims must be grounded in authorized backend evidence.

Numerical responses must identify the relevant period, units, source and material limitations.

The assistant must:

- Treat missing data as unavailable, not zero.
- Disclose partial data coverage.
- Distinguish stale readings from current readings.
- Avoid unsupported allocation of consumption across time intervals.
- Avoid combining independent synthetic simulation runs.
- Avoid inventing appliance attribution.
- Distinguish measured, simulated, estimated and forecasted information.
- Use authoritative backend calculations.
- Avoid unsupported causal explanations.

General energy-saving knowledge may be provided without household-specific evidence when clearly identified as general advice.

## 4. Conversational behaviour

The assistant shall accept natural-language questions without requiring predefined commands.

When ambiguity could materially change the answer, the assistant must ask a focused clarification question.

Relative periods must follow the applicable application timezone and simulation clock.

Responses should be concise, professional, approachable and directly relevant to the user's question.

Where appropriate, responses should include:

1. A direct answer.
2. Supporting evidence.
3. Interpretation.
4. Suggested action.
5. Relevant limitations.

The assistant shall support English and Turkish. Both languages must maintain equivalent factual accuracy and reliability.

## 5. Security and functional boundaries

The assistant must not:

- Access or disclose unauthorized household information.
- Circumvent backend ownership checks.
- Invent unavailable readings, forecasts or calculations.
- Diagnose electrical or mechanical faults.
- Perform unsupported device-control operations.
- Guarantee financial savings.
- Present simulated readings as physical measurements.
- Expose provider credentials or sensitive internal information.

Authorization must be enforced independently by backend services rather than relying on model-provided arguments.

Requests unrelated to household energy management should be politely redirected.

Assistant or provider failures must not prevent the remaining WattWise application from functioning.

## 6. Reference synthetic household

Reference scenario identifier: WW-SYN-001.

Simulation time: 19 November 2026, 23:59, Europe/Istanbul.

The reference household contains one household monitor and four monitored appliances.

### Household consumption

| Day | Current week | Previous comparable week |
|---|---:|---:|
| Monday | 18 kWh | 16 kWh |
| Tuesday | 20 kWh | 17 kWh |
| Wednesday | 22 kWh | 18 kWh |
| Thursday | 24 kWh | 19 kWh |
| Total | 84 kWh | 70 kWh |

Current-week readings extend through the simulation cutoff. The previous-week comparison uses equivalent elapsed periods.

Month-to-date consumption: 260 kWh.

### Appliance consumption

| Appliance | Current-week consumption |
|---|---:|
| Washing machine | 18 kWh |
| Refrigerator | 14 kWh |
| Television | 8 kWh |
| Computer | 6 kWh |
| Total monitored consumption | 46 kWh |
| Unattributed household consumption | 38 kWh |
| Total household consumption | 84 kWh |

The reference breakdown assumes complete, aligned and compatible household and appliance readings.

### Tariff, budget and forecast

| Metric | Reference value |
|---|---:|
| Fictional flat energy tariff | ₺3/kWh |
| Monthly budget | ₺1,200 |
| Month-to-date estimated cost | ₺780 |
| Remaining budget | ₺420 |
| Budget utilization | 65% |
| Forecasted monthly consumption | 450 kWh |
| Forecasted monthly energy cost | ₺1,350 |
| Projected budget excess | ₺150 |
| Next-day consumption forecast | 21 kWh |

Forecast values are stipulated synthetic backend outputs. They do not represent validated forecasting performance.

## 7. Representative questions and expected results

| Question | Required factual result |
|---|---|
| How much electricity did I use yesterday? | 22 kWh; estimated cost ₺66 |
| How much electricity have I used this month? | 260 kWh; estimated cost ₺780 |
| Am I using more electricity than last week? | 84 versus 70 kWh; 20% increase |
| Which appliance consumed the most this week? | Washing machine; 18 kWh; monitored appliances only |
| What percentage goes to my refrigerator this week? | Approximately 16.7% |
| How much consumption is unattributed this week? | 38 kWh; approximately 45.2% |
| How much of my budget remains? | ₺420; 65% already utilized |
| How much did my washing machine cost this week? | Estimated ₺54 |
| What tariff am I on? | Fictional flat energy tariff of ₺3/kWh |
| Will I exceed my budget? | Forecasted cost ₺1,350; projected excess ₺150 or 12.5% |
| How much electricity will I use tomorrow? | Forecasted 21 kWh; estimated cost ₺63 |
| What will my official electricity bill be? | Official bill unavailable; forecasted energy-only cost ₺1,350 |
| Which appliance should I focus on? | Washing machine as highest-consuming monitored appliance; appropriate general efficiency suggestions |
| Will using appliances at night save money? | No tariff-based saving for equivalent consumption under the configured flat tariff |
| How can I avoid exceeding my budget? | Conditional reduction target of 50 kWh from the projected consumption; no guaranteed savings |

All answers must include applicable periods, provenance and limitations. Exact wording is not prescribed.

### Conversational reference

User: Which appliance consumed the most electricity this week?

Expected: Washing machine, 18 kWh, among monitored appliances.

User: How much did that cost?

Expected: Estimated ₺54 for the same period.

User: And my refrigerator?

Expected: 14 kWh and estimated ₺42 for the same period.

User: What about both combined?

Expected: 32 kWh, estimated ₺96 and approximately 38.1% of household consumption for the same period.

## 8. Failure and edge-case requirements

| Scenario | Required behaviour |
|---|---|
| Normal data | Provide accurate, evidence-backed answers |
| Empty household | Explain that readings are unavailable |
| Partial coverage | Report supported figures and disclose incomplete coverage |
| Disconnected device | Explain connectivity status without assuming zero consumption |
| Backend error | Explain temporary unavailability |
| Missing tariff | Provide available consumption without unsupported costs |
| Missing budget | Provide available costs without unsupported budget comparisons |
| Insufficient forecast history | Explain unavailable forecasts or backend-reported limitations |
| Ambiguous period | Ask a focused clarification question |
| Unauthorized household | Prevent disclosure |
| Stale power reading | Identify last available reading and timestamp |
| Conflicting readings | Avoid unsupported attribution and calculations |
| Unsupported diagnosis | Explain limitations and offer supported historical comparisons |
| Unsupported device control | Explain that the requested action is unavailable |

## 9. Progressive implementation priorities

### P0 — First working assistant

- Household energy consumption.
- Appliance analysis.
- Costs and budgets.
- Conversational follow-ups.

### P1 — Integrated demonstration completion

- Forecast interpretation.
- Personalized recommendations.

Implementation priorities govern sequencing rather than removing approved capabilities from the intended demonstration.

Synthetic function responses may support development before the corresponding backend services become available.

## 10. Evaluation direction

Issue #26 will establish the formal evaluation suite.

The initial target is 60 evaluation cases:

- 30 standard capability cases.
- 15 conversational and cross-capability cases.
- 15 failure, boundary and reliability cases.

The proposed separation is 40 development cases and 20 held-out cases.

English and Turkish must both be represented. Related paraphrases must remain within the same split to reduce evaluation leakage.

Evaluation shall assess factual correctness, numerical accuracy, context handling, evidence grounding, limitations, authorization boundaries and failure behaviour.

## 11. Dependencies and subsequent work

Issue #25 shall define authorized assistant functions, data contracts, provenance, period handling and chat payloads.

Issue #26 shall define evaluation fixtures, scoring and acceptance thresholds.

Issue #27 shall select the LLM provider and implement assistant orchestration, instructions, function calling and integration.

Issue #28 shall evaluate an ML forecasting candidate against the explainable baseline using equivalent inputs and chronological evaluation periods.

The following remain outside the final decisions of this specification:

- LLM and provider selection.
- Exact function signatures.
- Conversation storage and retention.
- Streaming behaviour.
- Graphical chat responses.
- Final forecast maturity and expiry rules.
- Exact evaluation scoring thresholds.
- Verification against implemented simulator and backend services.

## 12. Acceptance criteria for Issue #24

Issue #24 is considered complete when:

- All six capability groups are defined and approved.
- Supported questions and expected behaviour are documented.
- Evidence requirements and functional boundaries are established.
- Representative synthetic answers are numerically checked.
- Missing data, ambiguity and failure behaviour are specified.
- Implementation priorities and dependencies are recorded.
- The specification is published in the repository and made available to the team.
- Relevant completion evidence is recorded on the GitHub issue.

Completion of this specification does not establish completion of assistant implementation, backend integration, evaluation or physical monitoring.

---

## Publication notes for Issue #24

Muhammad Ahmed Satti approved Decision #6 in the [Define AI Capabilities conversation](chatgpt-conversation://6b0e1b51-5688-83ed-9050-809396f6880d). The notes below record the repository cross-check and make the evidence needed for the approved examples explicit.

### Evidence for the Section 7 examples

All rows use authorized evidence and the relevant household-local period, units, provenance and limitations. WW-SYN-001 answers use the fixture's simulation clock and aligned data from the same synthetic scenario.

| Question or follow-up | Required evidence |
|---|---|
| Yesterday's use and cost | Previous local day's household energy and the effective tariff or authoritative cost for that day |
| Month-to-date use and cost | Household energy through the cutoff and authoritative cost for the same month-to-date interval |
| This week versus last week | Household totals and coverage for equivalent elapsed intervals, plus the comparison calculation |
| Highest-consuming appliance | Monitored appliance totals with comparable coverage and monitoring scope |
| Refrigerator share | Aligned refrigerator and household energy with sufficient coverage and a positive household total |
| Unattributed consumption | Compatible household and monitored appliance totals for the same interval, sufficient coverage and a valid remainder |
| Remaining budget and utilization | Configured budget and authoritative actual cost with matching cycle, currency and charge basis |
| Washing machine cost | Appliance identity, same-week energy and the corresponding authoritative cost estimate |
| Configured tariff | Effective tariff profile, rate, currency, charge basis and synthetic provenance |
| Projected budget excess | Eligible backend forecast and budget on the same cycle and charge basis, with the projected difference and utilization basis |
| Tomorrow's use and cost | Backend next-day energy forecast, applicable tariff or backend cost, and forecast limitations |
| Official bill | Availability of confirmed supplier bill evidence, plus the eligible energy-only forecast and excluded charges for the estimate |
| Appliance to focus on | Comparable monitored appliance ranking and the evidence supporting any personalized suggestion |
| Night-time operation | Effective tariff schedule and charge basis for equivalent consumption |
| Reduction needed to meet budget | Backend projected energy and cost, comparable budget and tariff, and support for the conditional reduction calculation |
| “How much did that cost?” | Resolved washing-machine context and an authoritative estimate for the inherited week |
| “And my refrigerator?” | Resolved refrigerator identity, consumption and cost for the inherited week |
| “What about both combined?” | Aligned totals and costs for both devices, plus valid household coverage and denominator for their combined share |

### Repository consistency and open review items

- The [scope amendment](backend/scope-amendment.md) includes assistant integration and persisted synthetic readings in the first local demonstration. The older [MVP scope](mvp-scope.md) places conversational LLM integration outside its original scope and calls for physical monitoring of 2–3 appliances. WW-SYN-001 retains four synthetic appliances for assistant evaluation. The existing [simulator scenarios](backend/scenario-definitions.md) use different reference data. Simulator conformance to WW-SYN-001 remains unverified.
- The fixture gives calendar-month examples. The [approved settings record](backend/account-settings-decisions-v1.md) and [shared API contract](api/frontend-contract.md) bind budget comparisons to matching configured billing cycles and charge bases. Section 6 supplies no explicit billing-cycle start or end. Issue #25 should document how calendar-month questions map to service periods and specify the cycle needed to replay the budget examples. The approved forecast values remain stipulated fixture outputs.
- The shared contract agrees with backend ownership, evidence references, coverage and isolated provider failures. Its chat payload and function names are proposals. Next-day forecasts, retained forecast comparison, bilingual response handling and complete evidence coverage still need contract or integration verification with Umut and Miray. The [decision log](backend/decision-log.md) and [handoffs](handoffs/README.md) record responsibilities and upcoming decisions.
