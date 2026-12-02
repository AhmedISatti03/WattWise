import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ApiError, dataMode, getDevices, getOverview } from '../data/api';
import type { Selection } from '../data/api';
import type { DevicesResponse, Overview, Scenario } from '../data/types';
import { formatKwh, formatPower } from '../domain/format';
import { Button, Panel } from '../components/ui';

type Result = { overview: Overview; devices: DevicesResponse };
type RequestState =
  | { status: 'loading' }
  | { status: 'loaded'; result: Result }
  | { status: 'failed'; error: Error };

// Development verification only: uses Miray's shared adapter without replacing
// the dashboard/consumption/device screens owned by #22/#23.
export function MockApiCheck() {
  const [scenario, setScenario] = useState<Scenario>('normal');
  const [selection, setSelection] = useState<Selection>('week');
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<RequestState>({ status: 'loading' });

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    setState({ status: 'loading' });
    Promise.all([
      getOverview(scenario, selection, controller.signal),
      getDevices(scenario, controller.signal),
    ]).then(([overview, devices]) => {
      if (active) setState({ status: 'loaded', result: { overview, devices } });
    }).catch((error: unknown) => {
      if (active && !controller.signal.aborted) {
        setState({ status: 'failed', error: error instanceof Error ? error : new Error('Unknown request failure') });
      }
    });
    return () => { active = false; controller.abort(); };
  }, [scenario, selection, attempt]);

  return <>
    <div className="placeholder-note"><div><strong>Development integration check · #{12}</strong><p>This screen uses the shared getOverview/getDevices adapter. It does not complete Miray’s dashboard migration or constitute her review.</p><p data-testid="data-mode">Data mode: <strong>{dataMode}</strong>. {dataMode === 'api' ? 'Requests go to the configured running mock API.' : 'Local fixtures only — restart Vite with VITE_DATA_MODE=api for the HTTP check.'}</p></div></div>
    <Panel title="Mock API scenario switching" subtitle="Fixed synthetic snapshot · not ingestion or live household measurements">
      <div className="mock-controls">
        <label htmlFor="mock-scenario">Scenario<select id="mock-scenario" value={scenario} onChange={e => setScenario(e.target.value as Scenario)}>
          <option value="normal">Normal</option><option value="empty">Empty</option><option value="partial-data">Partial data</option><option value="device-disconnected">Disconnected device</option><option value="error">Error (503)</option>
        </select></label>
        <label htmlFor="mock-period">Selected period<select id="mock-period" value={selection} onChange={e => setSelection(e.target.value as Selection)}><option value="week">Sample week · 21–27 October</option><option value="day">Last complete day · 27 October</option></select></label>
        <Button variant="secondary" onClick={() => setAttempt(a => a + 1)}>Retry selected scenario</Button>
      </div>
      {state.status === 'loading' && <p role="status" className="mock-result">Loading selected overview and device responses…</p>}
      {state.status === 'failed' && <div className="inline-notice mock-result" role="alert"><div><strong>Could not load selected scenario</strong><p>{state.error.message}</p>{state.error instanceof ApiError && <><p>HTTP {state.error.status} · {state.error.code} · retryable: {String(state.error.retryable)}</p><p>Request ID: {state.error.requestId ?? 'unavailable'}</p></>}<p>A failed web request does not mean devices are disconnected. Retry repeats the same selected scenario.</p></div></div>}
      {state.status === 'loaded' && <Snapshot {...state.result} />}
      <Link className="text-link" to="/dashboard">Return to foundation dashboard</Link>
    </Panel>
  </>;
}

function Snapshot({ overview: o, devices: d }: Result) {
  const matches = o.meta.asOf === d.meta.asOf && o.meta.scenario === d.meta.scenario && JSON.stringify(o.devices) === JSON.stringify(d.devices) && JSON.stringify(o.collector) === JSON.stringify(d.collector);
  return <div className="mock-result" data-testid="mock-result">
    <p><strong>{o.meta.sampleLabel}</strong></p>
    <p className="small muted">Scenario: {o.meta.scenario} · Snapshot as of: {o.meta.asOf}</p>
    <p className="small muted">Overview request: {o.meta.requestId} · Devices request: {d.meta.requestId}</p>
    <dl className="mock-values">
      <div><dt>Selected household energy</dt><dd data-testid="selected-energy">{formatKwh(o.selectedPeriodEnergy.value)}</dd></div>
      <div><dt>Current household power</dt><dd>{formatPower(o.currentPower.value)}</dd></div>
      <div><dt>Today’s energy (partial day)</dt><dd data-testid="today-energy">{formatKwh(o.todayEnergy.value)}</dd></div>
      <div><dt>Today’s coverage</dt><dd data-testid="today-coverage">{o.todayEnergy.coverage?.status ?? 'unavailable'}</dd></div>
      <div><dt>Selected-period coverage</dt><dd data-testid="coverage">{o.selectedPeriodEnergy.coverage?.status ?? 'unavailable'}</dd></div>
      <div><dt>Calculated other consumption</dt><dd data-testid="other-energy">{formatKwh(o.contributions.other.value)}</dd></div>
    </dl>
    <p data-testid="selected-period" className="small">Selected: {o.trend.period.start} → {o.trend.period.endExclusive} (end exclusive)</p>
    <p data-testid="matching-devices">Overview/device snapshot agreement: {matches ? 'match' : 'MISMATCH — investigate'}</p>
    {[o.todayEnergy, o.selectedPeriodEnergy, o.contributions.other].map((m, i) => (m.unavailableReason || m.explanation) && <p className="small" key={i}>{m.unavailableReason ? `${m.unavailableReason}: ` : ''}{m.explanation ?? 'Value unavailable; not zero.'}</p>)}
    <h3>Contributions within the selected household total</h3>
    <div className="contribution-list">{o.contributions.appliances.map(a => <div className="contribution-row" key={a.deviceId}><span>{a.name}<small>{a.status}{a.unavailableReason && ` · ${a.unavailableReason}`}</small></span><strong data-testid={`appliance-${a.deviceId}`}>{formatKwh(a.value)}</strong></div>)}</div>
    <h3>Trend buckets — same selected period</h3>
    <ul className="small" data-testid="trend-buckets">{o.trend.buckets.map(b => <li key={b.start}>{b.start} → {b.endExclusive}: {formatKwh(b.value)} · {b.coverage.status}</li>)}</ul>
    <h3>Device response</h3><ul className="small">{d.devices.map(device => <li key={device.deviceId}>{device.name}: {device.status} · last measurement {device.lastReadingAt ?? 'none'}</li>)}</ul>
    <p className="footnote">Household totals already include appliance contributions. Current power, today and billing-cycle results have their own labelled periods. Missing energy is never converted into zero.</p>
  </div>;
}
