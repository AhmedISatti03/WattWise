# Running mock API compatibility checks (#12)

The development-only `/dev/mock-api-check` route exercises Miray's existing `getOverview` / `getDevices` functions, types and formatters. It is separate from the foundation dashboard's **Preview state** control, which still uses local samples. The check route does not complete the screen integration in #22/#23 or constitute Miray's personal review.

## Start the backend

Follow [the backend setup](../../../backend/README.md) first, including dependencies and migrations. From `backend`, start the opt-in public sample API on port 8100:

```sh
WATTWISE_ENABLE_DEMO_API=true .venv/bin/python -m uvicorn wattwise.main:create_app --factory --host 127.0.0.1 --port 8100
```

Windows PowerShell equivalent:

```powershell
$env:WATTWISE_ENABLE_DEMO_API = 'true'
.\.venv\Scripts\python.exe -m uvicorn wattwise.main:create_app --factory --host 127.0.0.1 --port 8100
```

## Inspect the scenarios

In another terminal, from `frontend`:

```sh
npm ci
VITE_DATA_MODE=api VITE_API_BASE_URL=http://127.0.0.1:8100 npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Windows PowerShell equivalent:

```powershell
npm ci
$env:VITE_DATA_MODE = 'api'
$env:VITE_API_BASE_URL = 'http://127.0.0.1:8100'
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open `http://127.0.0.1:5173/dev/mock-api-check` on the computer running both services. Confirm **Data mode: api**, then select normal, empty, partial data, disconnected device and error. Switch between the sample week and last complete day. Retry repeats the selected scenario; the intentional error continues returning 503 until you select another scenario. Request IDs identify the actual HTTP responses. Fixture mode is labelled and is not evidence of a running connection.

## Repeat the browser checks

Keep the backend running and stop the manually started frontend so port 5173 is free. From `frontend`:

```sh
npx playwright install chromium
npm run test:mock-api
```

The test runner starts and stops its own Vite server with API mode enabled. It checks desktop 1440×1050 and phone 390×844 Chromium viewports. Four tests run in each viewport: all five scenarios with retry/recovery, matching week/day values, delayed earlier success, and delayed earlier error. Delays use the real mock API's `delay_ms`; response bodies are not fabricated by the browser tests. The suite also checks sample labels, unavailable values displayed without fabricated zero, matching overview/device snapshots, page errors and horizontal overflow.

For an already installed system Chromium, the optional `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` environment variable selects its executable. The Linux verification used `/usr/bin/chromium`; the PowerShell instructions have not been independently executed on Windows.

Results and failure traces are written beneath ignored `test-results/mock-api/`. [The verification record](../../../docs/backend/verification-2026-12-01.md) contains the recorded results and screenshots. The helper route and footer link are gated by `import.meta.env.DEV` and are unavailable in the production build.
