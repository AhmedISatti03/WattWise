import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowDownRight, ArrowRight, ArrowUpRight, CircleHelp, Lightbulb, Plug, TrendingUp, TriangleAlert, Zap } from 'lucide-react';
import { EmptyState, ErrorState, LoadingState, Panel } from '../components/ui';
import { Trend } from '../components/LazyTrend';
import { DemoAssistant } from '../components/DemoAssistant';
import { StoredAssistant } from '../components/StoredAssistant';
import { ApiError, dataMode, getOverview, getStoredOverview, storedDemoEnabled } from '../data/api';
import { useSession } from '../data/session';
import type { Selection } from '../data/api';
import type { Overview, Scenario } from '../data/types';
import { formatDecimal, formatKwh, formatPercent, formatPeriod, formatPower, formatShortDate, formatTime, formatTry } from '../domain/format';

type RequestState =
  | { status: 'loading' }
  | { status: 'loaded'; overview: Overview }
  | { status: 'failed'; error: Error };

const scenarios: { value: Scenario; label: string }[] = [
  { value: 'normal', label: 'Normal' },
  { value: 'partial-data', label: 'Partial data' },
  { value: 'device-disconnected', label: 'Disconnected plug' },
  { value: 'empty', label: 'No readings' },
  { value: 'error', label: 'Request error' },
];
const periods: { value: Selection; label: string }[] = [
  { value: 'week', label: 'Week' },
  { value: 'day', label: 'Day' },
];
const applianceColors = ['#2c7868', '#82afa1', '#c0d8cc', '#9fbfb3'];
const otherColor = '#e2c78e';

// The overview is loaded through the shared adapter (fixture or API mode).
// Every value on the screen comes from one response, so the trend, the selected
// total and the contributions always describe the same period.
export function Dashboard() {
  const { state } = useSession();
  if (storedDemoEnabled && state.status === 'loading') return <LoadingState />;
  if (storedDemoEnabled && state.status === 'signed-in') {
    if (!state.session.householdId) return <EmptyState title="Set up your household"><Link to="/household/setup">Open household setup</Link></EmptyState>;
    return <DashboardView key={state.session.csrfToken} householdId={state.session.householdId} />;
  }
  return <DashboardView key="public" />;
}

function DashboardView({ householdId }: { householdId?: string }) {
  const [scenario, setScenario] = useState<Scenario>('normal');
  const [selection, setSelection] = useState<Selection>('week');
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<RequestState>({ status: 'loading' });

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    setState({ status: 'loading' });
    (householdId ? getStoredOverview(householdId, selection, controller.signal) :
      getOverview(scenario, selection, controller.signal))
      .then(overview => { if (active) setState({ status: 'loaded', overview }); })
      .catch((error: unknown) => {
        // A superseded request is ignored, including its abort error.
        if (active && !controller.signal.aborted) setState({ status: 'failed', error: error instanceof Error ? error : new Error('Unknown request failure') });
      });
    return () => { active = false; controller.abort(); };
  }, [householdId, scenario, selection, attempt]);

  return <>
    <div className="preview-controls dashboard-controls">
      <div className="segmented" role="group" aria-label="Selected period">
        {periods.map(p => <button key={p.value} type="button" aria-pressed={selection === p.value} onClick={() => setSelection(p.value)}>{p.label}</button>)}
      </div>
      {!householdId && <><label htmlFor="sample-scenario">Sample scenario</label>
      <select id="sample-scenario" value={scenario} onChange={e => setScenario(e.target.value as Scenario)}>{scenarios.map(s => <option key={s.value} value={s.value}>{s.label}</option>)}</select></>}
      <span data-testid="data-mode">Data mode: <strong>{householdId ? 'stored synthetic household' : dataMode === 'api' ? 'backend API' : 'local fixtures'}</strong>{state.status === 'loaded' && <> · {state.overview.meta.sourceType} · request {state.overview.meta.requestId}</>}</span>
    </div>
    <DashboardBody state={state} retry={() => setAttempt(a => a + 1)} />
    {storedDemoEnabled && (householdId ? <StoredAssistant key={selection} householdId={householdId} selection={selection} /> : <DemoAssistant />)}
  </>;
}

function DashboardBody({ state, retry }: { state: RequestState; retry: () => void }) {
  if (state.status === 'loading') return <LoadingState />;
  if (state.status === 'failed') {
    const e = state.error;
    const detail = e instanceof ApiError ? <p className="small" data-testid="error-detail">HTTP {e.status} · {e.code}{e.requestId ? ` · request ${e.requestId}` : ''}</p> : <p className="small" data-testid="error-detail">{e.message}</p>;
    return <ErrorState onRetry={retry} detail={detail} />;
  }
  const o = state.overview;
  const noReadings = o.selectedPeriodEnergy.value === null && o.trend.buckets.every(b => b.value === null) && o.currentPower.value === null;
  if (noReadings) return <EmptyState title="No household readings yet"><p data-testid="empty-explanation">{o.selectedPeriodEnergy.explanation ?? 'Your overview will appear when readings are available.'} Missing readings are not zero consumption.</p><Link className="text-link" to="/devices">View device setup <ArrowRight size={16} /></Link></EmptyState>;
  return <Loaded o={o} />;
}

function Loaded({ o }: { o: Overview }) {
  const period = o.contributions.period;
  const periodLabel = formatPeriod(period);
  const dayCount = o.trend.buckets.length;
  const staleDevices = o.devices.filter(d => d.scope === 'appliance' && d.status !== 'reporting');
  const appliances = o.contributions.appliances;
  const household = o.contributions.household.value;
  const complete = household !== null && o.contributions.other.value !== null && appliances.every(a => a.value !== null);
  const today = o.todayEnergy;
  const forecastAvailable = o.forecast.value !== null;
  const position = o.budgetPosition;

  return <div data-testid="dashboard-loaded">
    {staleDevices.map(d => <div key={d.deviceId} className="inline-notice" role="status" data-testid="device-notice"><Plug size={18} /><div><strong>{d.name} plug hasn’t reported recently</strong><p>Last reading: {formatTime(d.lastReadingAt)}. {d.explanation ?? 'Household readings remain available.'} <Link to="/devices">View device status</Link></p></div></div>)}
    <div className="metrics">
      <section className="metric"><div className="metric-label">Current household power <Zap size={17} /></div><p className="metric-number" data-testid="current-power">{formatPower(o.currentPower.value)}</p><p className="muted small"><span className="status-dot" /> {o.currentPower.classification === 'measured' ? 'Measured' : o.currentPower.classification} · {formatTime(o.currentPower.observedAt)}</p></section>
      <section className="metric"><div className="metric-label">Today’s household energy <CircleHelp size={17} /></div><p className="metric-number" data-testid="today-energy">{formatDecimal(today.value)}<span>kWh</span></p><p className="muted small">{today.period ? `${formatShortDate(today.period.start)} · ${formatTime(today.period.start)}–${formatTime(today.period.endExclusive)}` : ''}{today.partialDay ? ' · partial day' : ''}{today.coverage?.status === 'partial' ? ' · readings missing' : ''}</p></section>
      <section className="metric"><div className="metric-label">Estimated energy cost so far <TrendingUp size={17} /></div><p className="metric-number money" data-testid="cost">{formatTry(o.cost.value)}</p><p className="muted small">Cycle to date{o.cost.coverage?.status === 'partial' ? ' · some readings missing' : ''}</p></section>
    </div>
    {today.coverage?.status === 'partial' && today.explanation && <div className="inline-notice" role="status" data-testid="partial-notice"><TriangleAlert size={18} /><div><strong>Some of today’s readings are missing</strong><p>{today.explanation}</p></div></div>}
    <div className="overview-grid">
      <Panel title="Your household, over time" subtitle={`Daily household energy · ${periodLabel} · kWh`} aside={<span className="pill" data-testid="selected-total">{formatKwh(o.selectedPeriodEnergy.value)} · {dayCount} {dayCount === 1 ? 'day' : 'days'}</span>}><Trend buckets={o.trend.buckets} /></Panel>
      <Panel title="Your billing outlook" subtitle={o.billingCycle ? `Cycle · ${formatPeriod(o.billingCycle)}` : 'Billing cycle not set'} className="outlook">
        <p className="eyebrow">{forecastAvailable ? 'ESTIMATED FULL-CYCLE ENERGY COST' : 'FORECAST NOT AVAILABLE'}</p>
        <p className="forecast-value" data-testid="forecast">{formatTry(o.forecast.value)}</p>
        {forecastAvailable
          ? <><span className="pill warm">{o.forecast.maturity === 'mature' ? 'Forecast' : 'Early estimate'}</span>{o.forecast.calculatedAt && <p className="small muted forecast-time">Calculated {formatShortDate(o.forecast.calculatedAt)}, {formatTime(o.forecast.calculatedAt)}</p>}</>
          : <div className="history-note"><p>{o.forecast.explanation ?? 'More complete history is needed before a forecast appears.'}</p></div>}
        <div className="budget-row"><span>Household budget <small>User-set target</small></span><strong>{formatTry(o.budget.value)}</strong></div>
        {o.budgetWarning && <div className="budget-row"><span>Remaining budget</span><strong data-testid="budget-remaining">{formatTry(o.budgetWarning.remainingBudget)}</strong></div>}
        {position.state === 'forecast_over' && <div className="budget-alert"><ArrowUpRight size={20} /><div><strong>Forecast to go over by {formatTry(position.projectedDifference)}</strong><p>{position.explanation}</p></div></div>}
        {position.state === 'forecast_under' && <div className="budget-alert"><ArrowDownRight size={20} /><div><strong>Forecast to stay under by {formatTry(position.projectedDifference)}</strong><p>{position.explanation}</p></div></div>}
        {position.state !== 'forecast_over' && position.state !== 'forecast_under' && position.explanation && <p className="small muted">{position.explanation}</p>}
        <Link to="/settings" className="text-link">View budget settings <ArrowRight size={16} /></Link>
        <p className="footnote">{o.cost.explanation ?? 'Energy charges only.'}</p>
      </Panel>
      <Panel title="Where the energy went" subtitle={`${periodLabel} · selected period`} aside={<Link className="text-link small" to="/consumption">Explore usage <ArrowRight size={15} /></Link>}>
        <div className="contribution-total"><span>Household total <small>{o.contributions.household.classification === 'measured' ? 'Measured' : o.contributions.household.classification}</small></span><strong data-testid="household-total">{formatDecimal(household)} <span>kWh</span></strong></div>
        {complete
          ? <div className="energy-stack" aria-label={`Household total ${formatKwh(household)}: ${appliances.map(a => `${a.name} ${formatKwh(a.value)}`).join(', ')}, calculated other ${formatKwh(o.contributions.other.value)}.`}>{appliances.map((a, i) => <span key={a.deviceId} style={{ width: `${a.value! / household! * 100}%`, background: applianceColors[i % applianceColors.length] }} />)}<span style={{ width: `${o.contributions.other.value! / household! * 100}%`, background: otherColor }} /></div>
          : <p className="inline-notice small" data-testid="contribution-notice">Some appliance energy is unavailable for this period, so other consumption can’t be calculated. Household energy remains {formatKwh(household)}.</p>}
        <div className="contribution-list">
          {appliances.map((a, i) => <div key={a.deviceId} className="contribution-row"><span className="legend-dot" style={{ background: applianceColors[i % applianceColors.length] }} /><span>{a.name}<small>Measured appliance{a.sharePercent !== null ? ` · ${formatPercent(a.sharePercent)}` : ''}</small></span><strong data-testid={`appliance-${a.deviceId}`}>{a.value === null ? 'Unavailable' : formatKwh(a.value)}</strong></div>)}
          <div className="contribution-row"><span className="legend-dot" style={{ background: otherColor }} /><span>Other consumption<small>Calculated remainder{o.contributions.other.sharePercent !== null ? ` · ${formatPercent(o.contributions.other.sharePercent)}` : ''}</small></span><strong data-testid="other-energy">{o.contributions.other.value === null ? 'Unavailable' : formatKwh(o.contributions.other.value)}</strong></div>
        </div>
        <p className="footnote">Appliances are already included in the household total. Other consumption is a calculated remainder, not an identified appliance.</p>
      </Panel>
      <Insight o={o} periodLabel={periodLabel} complete={complete} />
    </div>
  </div>;
}

// Derived from the current response only, never from a fixed old example.
function Insight({ o, periodLabel, complete }: { o: Overview; periodLabel: string; complete: boolean }) {
  const household = o.contributions.household.value;
  const top = complete ? [...o.contributions.appliances].sort((a, b) => b.value! - a.value!)[0] : undefined;
  const title = top ? `Take a closer look at your ${top.name}` : 'Keep an eye on device coverage';
  const text = top
    ? `${top.name} was the largest monitored contributor in ${periodLabel}: ${formatKwh(top.value)}, about ${formatPercent(top.sharePercent)} of the household’s ${formatKwh(household)}.`
    : 'Restore complete appliance readings before comparing contributions. Reconnection alone does not recover missing energy.';
  return <Panel title="A little insight" subtitle="Based on the readings shown above" className="insight-panel"><div className="insight-icon"><Lightbulb size={25} /></div><h3>{title}</h3><p className="muted" data-testid="insight">{text}</p><Link className="text-link" to={top ? '/insights/ac-usage' : '/devices'}>{top ? 'See sample insight' : 'View devices'} <ArrowRight size={16} /></Link><p className="footnote">Illustrative only. This is not a fault diagnosis or a savings guarantee.</p></Panel>;
}
