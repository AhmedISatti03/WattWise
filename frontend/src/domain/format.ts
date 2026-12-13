// Display formatting only. Calculations (remainder, shares, costs) come from the backend.
const UNAVAILABLE = '—';
const TIME_ZONE = 'Europe/Istanbul';
 
const decimal = new Intl.NumberFormat('tr-TR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const currency = new Intl.NumberFormat('tr-TR', { style: 'currency', currency: 'TRY', minimumFractionDigits: 2, maximumFractionDigits: 2 });
 
export function formatKwh(value: number | null): string {
  return value === null ? UNAVAILABLE : `${decimal.format(value)} kWh`;
}
 
export function formatTry(value: number | null): string {
  return value === null ? UNAVAILABLE : currency.format(value);
}
 
export function formatPercent(value: number | null): string {
  return value === null ? UNAVAILABLE : `%${decimal.format(value)}`;
}
 
export function formatPower(watts: number | null): string {
  if (watts === null) return UNAVAILABLE;
  return watts >= 1000 ? `${decimal.format(watts / 1000)} kW` : `${Math.round(watts)} W`;
}
 
export function formatTime(iso: string | null): string {
  if (iso === null) return UNAVAILABLE;
  return new Intl.DateTimeFormat('tr-TR', { timeZone: TIME_ZONE, hour: '2-digit', minute: '2-digit' }).format(new Date(iso));
}
 
// Number only (no unit), for layouts that show the unit separately.
export function formatDecimal(value: number | null): string {
  return value === null ? UNAVAILABLE : decimal.format(value);
}

// Short local date such as "21 Oct", always in the household time zone.
export function formatShortDate(iso: string): string {
  return new Intl.DateTimeFormat('en-GB', { timeZone: TIME_ZONE, day: 'numeric', month: 'short' }).format(new Date(iso));
}

// Inclusive local date range for an end-exclusive period, e.g. "21–27 Oct 2026".
export function formatPeriod(period: { start: string; endExclusive: string }): string {
  const lastDay = new Date(new Date(period.endExclusive).getTime() - 1);
  const year = new Intl.DateTimeFormat('en-GB', { timeZone: TIME_ZONE, year: 'numeric' }).format(lastDay);
  const first = formatShortDate(period.start);
  const last = formatShortDate(lastDay.toISOString());
  return first === last ? `${first} ${year}` : `${first} – ${last} ${year}`;
}
