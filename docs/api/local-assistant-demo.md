# Local WattWise assistant demo

The local dashboard chat for [#27](https://github.com/AhmedISatti03/WattWise/issues/27) runs the same answer engine as the fixture evaluator. It uses read-only evidence assigned to the signed-in sample account.

The overview uses the public October dashboard samples. Chat uses separately labeled November evidence. The demo endpoints require opt-in loopback access and configured browser origins. They use in-memory sample accounts and sessions. The main WattWise account screens and collected household readings are separate integration work.

## Start the demo on Windows

After installing the backend and frontend dependencies and downloading the model, double-click `Start WattWise Demo.cmd` in the checkout. It checks and starts Ollama, the local backend, and Vite before opening the dashboard. Keep the launcher and its PowerShell file together. The commands below also work for manual startup.

Download Qwen3.5 9B and leave Ollama running locally.

```powershell
ollama pull qwen3.5:9b
ollama list
```

From the repository's `backend` folder, use the Python environment described in the [backend README](../../backend/README.md).

```powershell
$env:WATTWISE_ENABLE_LOCAL_ASSISTANT = 'true'
python -m uvicorn wattwise.main:create_app --factory --host 127.0.0.1 --port 8100
```

From `frontend`, install dependencies using the [frontend README](../../frontend/README.md), then start Vite. The local proxy forwards chat requests to port 8100.

```powershell
$env:VITE_ENABLE_LOCAL_ASSISTANT = 'true'
$env:VITE_DATA_MODE = 'fixture'
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open [the local dashboard](http://127.0.0.1:5173/dashboard) and scroll to **Energy assistant**. Use one of the fixture accounts:

| Username | Demo password | Sample-week household usage |
|---|---|---|
| `demo-a` | `wattwise-sample-a` | 84 kWh |
| `demo-b` | `wattwise-sample-b` | 10 kWh |
| `demo-missing` | `wattwise-sample-missing` | 84 kWh, tariff unavailable |

Select English or Turkish and ask how much electrical energy the household used this week. Household A also has appliance, tariff, budget and forecast evidence. Ask about the official bill to see the energy-only forecast and its exclusions. Sign out before switching accounts.

For the missing-tariff check, sign in as `demo-missing`. Ask which appliance used the most this week, then ask what it cost. The washing machine should show 18 kWh and the follow-up should explain that the cost is unavailable because the tariff is missing.

## Browser verification

### Signed-in dashboard with stored readings

For a separate local run, use a fresh SQLite database and enable the local assistant plus loopback account access. From `backend`, using the installed backend environment and a running Ollama:

```powershell
$env:WATTWISE_DATABASE_URL = 'sqlite:///./var/household-demo.sqlite'
$env:WATTWISE_ALLOW_INSECURE_LOOPBACK = 'true'
$env:WATTWISE_ENABLE_LOCAL_ASSISTANT = 'true'
$env:WATTWISE_CORS_ORIGINS = '["http://127.0.0.1:5174"]'
alembic upgrade head
python -m uvicorn wattwise.main:create_app --factory --host 127.0.0.1 --port 8114
```

In another backend terminal, seed the fresh database using the standard account, device-registration and ingestion APIs:

```powershell
python -m wattwise.seed_household_demo --base-url http://127.0.0.1:8114 --origin http://127.0.0.1:5174
```

From `frontend`:

```powershell
$env:VITE_API_BASE_URL = 'http://127.0.0.1:8114'
$env:VITE_ENABLE_LOCAL_ASSISTANT = 'true'
npm run dev -- --host 127.0.0.1 --port 5174 --strictPort
```

Open [sign-in](http://127.0.0.1:5174/sign-in) and use `demo-a@example.com` or `demo-b@example.com` with the dedicated synthetic password `local-synthetic-wattwise`. Ask about weekly usage or cycle spending in the dashboard chat. Both routes read the most recent stored synthetic run owned by that signed-in household. The dashboard uses the computed baseline forecast. Ollama classifies the question, and the backend formats the answer from the authorized snapshot. The integrated browser check is `node tests/stored-household-demo.mjs` from `frontend` with `WATTWISE_BROWSER_CHANNEL=msedge` for Edge.

| Household | Selected week | Energy cost to date | Baseline cycle forecast | Remaining budget |
|---|---:|---:|---:|---:|
| A | 84 kWh | ₺780 | ₺1,330.29 | ₺420 |
| B | 19 kWh | ₺188 | ₺300.00 | ₺312 |

The Edge run verified matching dashboard and Ollama-routed chat figures, denied B's direct requests for A's dashboard and chat, and checked sign-out and dashboard operation during a simulated chat failure. A cold start can take longer while Ollama loads the model.

### Standalone fixture chat

With both servers and Ollama running, use Playwright Chromium or set `WATTWISE_BROWSER_CHANNEL=msedge` in PowerShell to use Microsoft Edge. From `frontend`, run `node tests/local-assistant.mjs`. It checks two account scopes, foreign-conversation rejection, English and Turkish replies, energy-only wording, and dashboard navigation after a simulated chat HTTP 503.

This flow uses the local Qwen model and incurs zero per-call API charges. It verifies isolation of signed-in synthetic households. Production account and household integration remains open.

## Fixture-backed development evaluation

From `backend`, use the same Python environment as the demo and leave Ollama running:

```powershell
python -m wattwise.assistant_evaluation --output fixture-development.jsonl
```

The runner opens only the development split and starts a fresh simulated conversation for each case. It binds a sole contract request directly and uses the model to select request descriptors when the case supplies alternatives. The answer model checks the selected evidence against the question. The runner resolves requests against that case's fixture list and records replies, calls, references and injected failures. Use `--case D35 --case D36` to repeat individual development cases. Choose a new output path for each run.

The evaluator runs independently of the dashboard session layer. Stipulated forecasts and other future capabilities use only sample evidence. Review the output against the [approved scoring rules](../evaluation/assistant-v1/README.md) before freezing a candidate for held-out evaluation.
