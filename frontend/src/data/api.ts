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
  ) {
    super(message);
  }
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
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    throw new ApiError(
      response.status,
      body?.error?.code ?? 'request_failed',
      body?.error?.retryable ?? response.status >= 500,
      body?.meta?.requestId ?? response.headers.get('X-Request-ID'),
      body?.error?.message ?? 'The request failed.',
    );
  }
  return body as T;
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
 