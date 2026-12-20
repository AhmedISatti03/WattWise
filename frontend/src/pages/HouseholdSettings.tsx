// Household setup and settings (#21), saved to the backend for the signed-in account.
// Name and timezone are required; billing cycle, budget and tariff may be saved later.
import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { AlertCircle, ArrowRight, CheckCircle2, LoaderCircle, Settings2 } from 'lucide-react';
import { Button, Field, Panel } from '../components/ui';
import { ApiError, createHousehold, getHousehold, updateHousehold } from '../data/api';
import type { Household, HouseholdSettings } from '../data/api';
import { useSession } from '../data/session';
import { addDays, inputToWire, isValidTimeZone, localMidnight, timestampDate, wireToInput } from '../domain/format';

type Draft = { name: string; timezone: string; cycleStart: string; cycleLastDay: string; budget: string; rate: string };
type Errors = Partial<Record<keyof Draft | 'form', string>>;

const emptyDraft: Draft = { name: '', timezone: 'Europe/Istanbul', cycleStart: '', cycleLastDay: '', budget: '', rate: '' };

function toDraft(h: Household): Draft {
  return {
    name: h.name,
    timezone: h.timezone,
    cycleStart: h.billingCycle ? timestampDate(h.billingCycle.start) : '',
    // The form shows the last day of the cycle; the API stores the next midnight (end-exclusive).
    cycleLastDay: h.billingCycle ? addDays(timestampDate(h.billingCycle.endExclusive), -1) : '',
    budget: wireToInput(h.budget?.value),
    rate: wireToInput(h.tariff?.ratePerKwh),
  };
}

// Checks the draft and builds the request body. Errors are shown next to each field.
function toSettings(d: Draft): { settings?: HouseholdSettings; errors: Errors } {
  const errors: Errors = {};
  if (!d.name.trim()) errors.name = 'Enter a household name.';
  if (!d.timezone.trim() || !isValidTimeZone(d.timezone.trim())) errors.timezone = 'Choose a valid timezone such as Europe/Istanbul.';
  if (!!d.cycleStart !== !!d.cycleLastDay) errors[d.cycleStart ? 'cycleLastDay' : 'cycleStart'] = 'Enter both dates, or leave both empty.';
  else if (d.cycleStart && d.cycleLastDay < d.cycleStart) errors.cycleLastDay = 'Choose a last day on or after the first day.';
  const budget = inputToWire(d.budget, 2);
  if (budget === null) errors.budget = 'Enter an amount such as 800,00 (at most 2 decimals).';
  else if (budget && Number(budget) <= 0) errors.budget = 'Enter a budget greater than zero.';
  const rate = inputToWire(d.rate, 6);
  if (rate === null) errors.rate = 'Enter a rate such as 3,00 (at most 6 decimals).';
  if (Object.keys(errors).length) return { errors };

  const timezone = d.timezone.trim();
  const billingCycle = d.cycleStart ? { start: localMidnight(d.cycleStart, timezone), endExclusive: localMidnight(addDays(d.cycleLastDay, 1), timezone) } : null;
  const today = new Intl.DateTimeFormat('en-CA', { timeZone: timezone }).format(new Date());
  return {
    errors,
    settings: {
      name: d.name.trim(),
      timezone,
      billingCycle,
      budget: budget ? { value: budget, unit: 'TRY', chargeBasis: 'energy_only' } : null,
      tariff: rate ? {
        kind: 'fictional_flat_energy', currency: 'TRY', ratePerKwh: rate,
        effectiveFrom: billingCycle?.start ?? localMidnight(today, timezone), effectiveUntilExclusive: null,
        source: 'synthetic', includedComponents: ['energy'], excludedComponents: ['other_invoice_charges'],
      } : null,
    },
  };
}

// Server field errors use API paths such as "budget.value"; map them to the form fields.
const serverFields: Record<string, keyof Draft> = {
  name: 'name', timezone: 'timezone', 'billingCycle.start': 'cycleStart', 'billingCycle.endExclusive': 'cycleLastDay',
  'budget.value': 'budget', 'tariff.ratePerKwh': 'rate',
};

function fromApiError(e: unknown): Errors {
  if (!(e instanceof ApiError)) return { form: 'Could not reach the WattWise service. Your changes are still here; try again.' };
  if (e.status === 422 && e.fieldErrors.length) {
    const errors: Errors = {};
    for (const f of e.fieldErrors) {
      const key = serverFields[f.path] ?? Object.entries(serverFields).find(([path]) => f.path.startsWith(path.split('.')[0]))?.[1];
      if (key) errors[key] = f.message; else errors.form = f.message;
    }
    return errors;
  }
  if (e.status === 401) return { form: 'Your session has ended. Sign in again to save.' };
  return { form: `${e.message}${e.requestId ? ` (request ${e.requestId})` : ''}` };
}

export function HouseholdSettingsPage({ setup = false }: { setup?: boolean }) {
  const { state } = useSession();
  return <HouseholdSettingsForm key={state.status === 'signed-in' ? state.session.csrfToken : state.status} setup={setup} />;
}

function HouseholdSettingsForm({ setup }: { setup: boolean }) {
  const { state, setHouseholdId } = useSession();
  const householdId = state.status === 'signed-in' ? state.session.householdId : null;
  const [saved, setSaved] = useState<Household | null>(null);
  const [draft, setDraft] = useState<Draft>(emptyDraft);
  const [errors, setErrors] = useState<Errors>({});
  const [load, setLoad] = useState<'idle' | 'loading' | 'failed'>('idle');
  const [busy, setBusy] = useState(false);
  const [conflict, setConflict] = useState(false);
  const [justSaved, setJustSaved] = useState(false);
  const [attempt, setAttempt] = useState(0);

  // Load the saved household once we know it exists. A new account has none yet.
  useEffect(() => {
    if (!householdId || saved?.householdId === householdId) return;
    const controller = new AbortController();
    setLoad('loading');
    getHousehold(householdId, controller.signal)
      .then((h) => { setSaved(h); setDraft(toDraft(h)); setLoad('idle'); })
      .catch(() => { if (!controller.signal.aborted) setLoad('failed'); });
    return () => controller.abort();
  }, [householdId, attempt]);

  if (state.status === 'loading') return <Panel title="Household"><p className="muted" role="status">Checking your session…</p></Panel>;
  if (state.status !== 'signed-in') {
    return <Panel title={setup ? 'Set up your household' : 'Household & budget'} subtitle="Your household settings are saved to your account.">
      <p className="muted">Sign in to see and change your household settings.</p>
      <Link to="/sign-in" className="text-link">Sign in <ArrowRight size={16} /></Link>
    </Panel>;
  }
  if (load === 'loading') return <Panel title="Household"><p className="muted" role="status"><LoaderCircle className="spin" size={16} /> Loading your saved settings…</p></Panel>;
  if (load === 'failed') return <Panel title="Household"><div className="inline-notice" role="alert"><AlertCircle size={18} /><div><strong>Could not load your settings</strong><p>The saved values could not be loaded. Nothing was changed.</p></div></div><Button variant="secondary" onClick={() => setAttempt((n) => n + 1)}>Try again</Button></Panel>;

  function edit(field: keyof Draft, value: string) {
    setDraft((d) => ({ ...d, [field]: value }));
    setJustSaved(false);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const { settings, errors: found } = toSettings(draft);
    setErrors(found);
    setJustSaved(false);
    if (!settings) return;
    setBusy(true);
    try {
      // Send every field: edited groups are full replacements and empty groups are cleared with null.
      const result = saved ? await updateHousehold(saved.householdId, saved.revision, settings) : await createHousehold(settings);
      if (!saved) setHouseholdId(result.householdId);
      setSaved(result);
      setDraft(toDraft(result));
      setConflict(false);
      setJustSaved(true);
    } catch (e) {
      if (e instanceof ApiError && e.code === 'settings_revision_conflict' && saved) {
        // Someone saved in between. Keep the user's draft, load the latest values and let them decide.
        setConflict(true);
        try { setSaved(await getHousehold(saved.householdId)); } catch { /* the conflict notice still applies */ }
      } else {
        setErrors(fromApiError(e));
      }
    } finally {
      setBusy(false);
    }
  }

  const missing = saved?.setupCompleteness.missingFields ?? [];
  return <>
    <Panel title={setup ? 'Set up your household' : 'Household & budget'} subtitle={saved ? `Saved to your account · revision ${saved.revision}` : 'Name and timezone are required. You can add the rest later.'} aside={<Settings2 size={22} />}>
      <form onSubmit={submit} noValidate>
        {conflict && saved && <div className="inline-notice" role="alert"><AlertCircle size={18} /><div><strong>These settings were changed somewhere else</strong><p>Your edits are still in the form. The latest saved values are: {saved.name}, budget {saved.budget ? `${wireToInput(saved.budget.value)} TRY` : 'not set'}, tariff {saved.tariff ? `${wireToInput(saved.tariff.ratePerKwh)} TRY/kWh` : 'not set'}. Save again to replace them with your edits, or <button type="button" className="link-button" onClick={() => { setDraft(toDraft(saved)); setConflict(false); }}>use the latest saved values</button>.</p></div></div>}
        {errors.form && <div className="inline-notice" role="alert"><AlertCircle size={18} /><div><strong>Could not save</strong><p>{errors.form}</p></div></div>}
        <div className="form-grid">
          <Field label="Household name" value={draft.name} onChange={(e) => edit('name', e.target.value)} error={errors.name} autoComplete="off" disabled={busy} />
          <Field label="Timezone" value={draft.timezone} onChange={(e) => edit('timezone', e.target.value)} error={errors.timezone} hint="For example Europe/Istanbul." disabled={busy} />
          <Field label="Billing cycle: first day" type="date" value={draft.cycleStart} onChange={(e) => edit('cycleStart', e.target.value)} error={errors.cycleStart} hint="Optional." disabled={busy} />
          <Field label="Billing cycle: last day" type="date" value={draft.cycleLastDay} onChange={(e) => edit('cycleLastDay', e.target.value)} error={errors.cycleLastDay} hint="Optional. The last day included in the bill." disabled={busy} />
          <Field label="Cycle budget (TRY)" inputMode="decimal" placeholder="800,00" value={draft.budget} onChange={(e) => edit('budget', e.target.value)} onBlur={() => { const w = inputToWire(draft.budget, 2); if (w) edit('budget', wireToInput(w)); }} error={errors.budget} hint="Optional. Energy-only target for one billing cycle." disabled={busy} />
          <Field label="Energy rate (TRY per kWh)" inputMode="decimal" placeholder="3,00" value={draft.rate} onChange={(e) => edit('rate', e.target.value)} onBlur={() => { const w = inputToWire(draft.rate, 6); if (w) edit('rate', wireToInput(w)); }} error={errors.rate} hint="Optional. Fictional flat rate, energy only." disabled={busy} />
        </div>
        <Button type="submit" disabled={busy}>{busy && <LoaderCircle className="spin" size={16} />}{saved ? 'Save changes' : 'Save household'}</Button>
        {justSaved && <p className="success" role="status"><CheckCircle2 size={18} />Saved to your account.</p>}
      </form>
    </Panel>
    {saved && missing.length > 0 && <Panel title="Still to set up" subtitle="Some results stay unavailable until these are saved."><ul className="missing-list">{missing.map((m) => <li key={m.code}>{m.message}</li>)}</ul></Panel>}
    {saved && missing.length === 0 && <p className="success"><CheckCircle2 size={18} />Setup complete.</p>}
    {setup && saved && <Link to="/dashboard" className="text-link">Go to your overview <ArrowRight size={16} /></Link>}
  </>;
}
