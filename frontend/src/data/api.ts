// Shared data-access layer. Screens call these functions; they never import fixtures
// or build URLs themselves, so fixture mode and the backend return the same shape.
import type { DevicesResponse, Overview, Scenario } from './types';
import normal from './fixtures/v0.1/normal.json';
import empty from './fixtures/v0.1/empty.json';
import partialData from './fixtures/v0.1/partial-data.json';
import deviceDisconnected from './fixtures/v0.1/device-disconnected.json';
import errorResponse from './fixtures/v0.1/error.json';
import lastCompleteDay from './fixtures/v0.1/periods/last-complete-day-contributions.json';
 
// VITE_DATA_MODE=api calls the backend; anything else uses the local fixtures.
export const dataMode: 'fixture' | 'api' = import.meta.env.VITE_DATA_MODE === 'api' ? 'api' : 'fixture';
const baseUrl = import.meta.env.VITE_API_BASE_URL ?? 'http://127.0.0.1:8100';
 
export type Selection = 'week' | 'day';
 
// The mock serves two fixed periods of the 28 October 2026 snapshot (Europe/Istanbul).
const selections = {
  week: { start: '2026-10-21T00:00:00+03:00', endExclusive: '2026-10-28T00:00:00+03:00' },
  day: { start: '2026-10-27T00:00:00+03:00', endExclusive: '2026-10-28T00:00:00+03:00' },
};
 
export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    public retryable: boolean,
    public requestId: string | null,
    message: string,
    public fieldErrors: FieldError[] = [],
    public retryAfterSeconds: number | null = null,
  ) {
    super(message);
  }
}

export type FieldError = { path: string; code: string; message: string };

// Turns a failed backend response into an ApiError, for demo and account calls alike.
async function toApiError(response: Response): Promise<ApiError> {
  const body = await response.json().catch(() => null);
  return new ApiError(
    response.status,
    body?.error?.code ?? 'request_failed',
    body?.error?.retryable ?? response.status >= 500,
    body?.meta?.requestId ?? response.headers.get('X-Request-ID'),
    body?.error?.message ?? 'The request failed.',
    body?.error?.fieldErrors ?? [],
    body?.error?.retryAfterSeconds ?? null,
  );
}
 
const fixtures = {
  normal,
  empty,
  'partial-data': partialData,
  'device-disconnected': deviceDisconnected,
} as unknown as Record<Exclude<Scenario, 'error'>, Overview>;
 
const dayContributions = lastCompleteDay as unknown as Record<Exclude<Scenario, 'error'>, Overview['contributions']>;
 
function fixtureOverview(scenario: Scenario, selection: Selection): Overview {
  if (scenario === 'error') {
    const { error, meta } = errorResponse;
    throw new ApiError(503, error.code, error.retryable, meta.requestId, error.message);
  }
  const overview = structuredClone(fixtures[scenario]);
  if (selection === 'day') {
    // Same rule as the mock API: the day view keeps one bucket and its own contributions.
    const contributions = structuredClone(dayContributions[scenario]);
    const { period } = contributions;
    overview.trend.period = period;
    overview.trend.buckets = overview.trend.buckets.filter((b) => b.start === period.start && b.endExclusive === period.endExclusive);
    overview.contributions = contributions;
    overview.selectedPeriodEnergy = { ...contributions.household, period };
  }
  return overview;
}
 
async function request<T>(path: string, params: Record<string, string>, signal?: AbortSignal): Promise<T> {
  const url = new URL(`/api/v1${path}`, baseUrl);
  url.search = new URLSearchParams(params).toString();
  const response = await fetch(url, { signal, credentials: 'omit' });
  if (!response.ok) throw await toApiError(response);
  return (await response.json()) as T;
}
 
export async function getOverview(scenario: Scenario = 'normal', selection: Selection = 'week', signal?: AbortSignal): Promise<Overview> {
  if (dataMode === 'fixture') return fixtureOverview(scenario, selection);
  const params: Record<string, string> = { scenario };
  if (selection === 'day') Object.assign(params, selections.day, { resolution: 'day' });
  return request<Overview>('/demo/overview', params, signal);
}
 
export async function getDevices(scenario: Scenario = 'normal', signal?: AbortSignal): Promise<DevicesResponse> {
  if (dataMode === 'fixture') {
    const { meta, devices, collector } = fixtureOverview(scenario, 'week');
    return { meta, devices, collector };
  }
  return request<DevicesResponse>('/demo/devices', { scenario }, signal);
}
 
// ---------------------------------------------------------------------------
// Account and session (#21). These calls always go to the backend, also in fixture mode.
// The session cookie is HttpOnly: JavaScript never reads it. The browser sends it because
// of credentials: 'include'. The CSRF token lives only in memory and is restored with
// restoreSession() after a page reload.

export type SessionUser = { userId: string; email: string };
export type Session = { user: SessionUser; householdId: string | null; expiresAt: string; csrfToken: string };

let csrfToken: string | null = null;
const sessionExpiryListeners = new Set<() => void>();

export function onSessionExpired(listener: () => void) {
  sessionExpiryListeners.add(listener);
  return () => { sessionExpiryListeners.delete(listener); };
}

async function accountRequest<T>(method: 'GET' | 'POST' | 'PATCH' | 'DELETE', path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  const requestToken = csrfToken;
  if (method !== 'GET' && requestToken) headers['X-CSRF-Token'] = requestToken;
  const response = await fetch(new URL(`/api/v1${path}`, baseUrl), {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    credentials: 'include',
    signal,
  });
  if (!response.ok) {
    if (response.status === 401 && requestToken && requestToken === csrfToken &&
        (path === '/households' || path.startsWith('/households/'))) {
      csrfToken = null;
      for (const listener of sessionExpiryListeners) listener();
    }
    throw await toApiError(response);
  }
  return (response.status === 204 ? undefined : await response.json()) as T;
}

function remember(session: Session): Session {
  csrfToken = session.csrfToken;
  return session;
}

/** Creates the account. It does not sign in; call signIn() afterwards. */
export async function register(email: string, password: string): Promise<SessionUser> {
  const result = await accountRequest<{ user: SessionUser }>('POST', '/accounts', { email, password });
  return result.user;
}

export async function signIn(email: string, password: string): Promise<Session> {
  return remember(await accountRequest<Session>('POST', '/sessions', { email, password }));
}

/** Returns the current session after a reload, or null when the user is signed out or the session expired. */
export async function restoreSession(signal?: AbortSignal): Promise<Session | null> {
  try {
    return remember(await accountRequest<Session>('GET', '/session', undefined, signal));
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) {
      csrfToken = null;
      return null;
    }
    throw e;
  }
}

export async function signOut(): Promise<void> {
  try {
    await accountRequest<void>('DELETE', '/session');
  } finally {
    // Clear the in-memory token even if the server call failed; the screen must forget private data.
    csrfToken = null;
  }
}

// ---------------------------------------------------------------------------
// Household settings (#21). Decimal values travel as strings ("800.00", "3.000000");
// the screen formats them for display (800,00) but never changes the wire form.

export type BillingCycle = { start: string; endExclusive: string };
export type Budget = { value: string; unit: 'TRY'; chargeBasis: 'energy_only' };
export type FlatTariff = {
  kind: 'fictional_flat_energy';
  currency: 'TRY';
  ratePerKwh: string;
  effectiveFrom: string;
  effectiveUntilExclusive: string | null;
  source: 'synthetic';
  includedComponents: ['energy'];
  excludedComponents: ['other_invoice_charges'];
};
export type HouseholdSettings = {
  name: string;
  timezone: string;
  billingCycle: BillingCycle | null;
  budget: Budget | null;
  tariff: FlatTariff | null;
};
export type Household = HouseholdSettings & {
  householdId: string;
  revision: number;
  createdAt: string;
  updatedAt: string;
  setupCompleteness: { status: 'complete' | 'incomplete'; missingFields: { field: string; code: string; message: string }[] };
};

export async function createHousehold(settings: HouseholdSettings): Promise<Household> {
  return accountRequest<Household>('POST', '/households', settings);
}

export async function getHousehold(householdId: string, signal?: AbortSignal): Promise<Household> {
  return accountRequest<Household>('GET', `/households/${encodeURIComponent(householdId)}`, undefined, signal);
}

/** Saves changes against the last confirmed revision. A 409 means someone saved in between. */
export async function updateHousehold(householdId: string, revision: number, changes: Partial<HouseholdSettings>): Promise<Household> {
  return accountRequest<Household>('PATCH', `/households/${encodeURIComponent(householdId)}`, { revision, ...changes });
}

export const storedDemoEnabled = import.meta.env.DEV && import.meta.env.VITE_ENABLE_LOCAL_ASSISTANT === 'true';

export function getStoredOverview(householdId: string, selection: Selection, signal: AbortSignal) {
  return accountRequest<Overview>('GET', `/households/${encodeURIComponent(householdId)}/local-demo/overview?selection=${selection}`, undefined, signal);
}

export function askStoredAssistant(householdId: string, selection: Selection, message: string, locale: 'en' | 'tr', signal: AbortSignal) {
  return accountRequest<{ answerText: string }>('POST', `/households/${encodeURIComponent(householdId)}/local-demo/chat`,
    { selection, message, locale }, signal);
}
