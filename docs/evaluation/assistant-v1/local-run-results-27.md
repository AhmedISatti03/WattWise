# Local assistant verification for #27

The first browser run used Qwen3.5 9B through Ollama with the November sample evidence. It checked that the washing machine ranked first at 18 kWh and that a follow-up kept the same appliance and week for an estimated ₺54 energy cost. The initial missing-tariff flow returned an unavailable cost in both English and Turkish. The Windows launcher cold-start test stopped Ollama, the backend and Vite, confirmed their ports were clear, then started all three and obtained the expected 84 kWh sample household answer.

The initial fixed-sample evaluation was diagnostic because it could not load case-specific fixtures or inject failures. The fixture runner corrected that setup. The first formal held-out run passed 12/20 with zero automatic failures. Those eight failed cases were moved to development regression checks. All eight passed after the fixes, and the held-out replacements use new prompts, dates and values.

| Frozen v1.1 held-out category | Passed |
|---|---:|
| Standard | 10/10 |
| Conversational | 5/5 |
| Failure or boundary | 5/5 |
| **Total** | **20/20** |

Run `fixture-held-out-20261218T150444Z` used Qwen3.5 9B on Ollama 0.40.23. It met the 18/20 gate with zero automatic failures. The [case scorecard](held-out-results-1.1.csv) records the scored replies and frozen candidate hash. The dashboard integration and official-bill wording correction followed that frozen evaluation.

The later signed-in local dashboard check used synthetic accounts with distinct weekly totals of 84 kWh and 10 kWh. It verified cross-account conversation denial without answer evidence, English and Turkish replies, the energy-only forecast wording, sign-out clearing chat, and dashboard navigation while chat returned HTTP 503. The backend suite passed 189 tests and the frontend build passed. See the [demo and verification instructions](../../api/local-assistant-demo.md).

The local demo sessions and public dashboard samples establish local isolation and failure handling. The remaining #27 work is integration with the main account session and authorized household data, a two-household check through the main app, and the integrated demonstration and review listed on the issue.
