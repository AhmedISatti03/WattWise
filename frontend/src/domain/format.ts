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

// ---------------------------------------------------------------------------
// Decimal inputs (#21). The user types Turkish style ("800,00" or "1.250,50");
// the API needs a dot and a fixed number of decimals ("800.00").

/** "800.00" -> "800,00" for showing a saved wire value in a form field. */
export function wireToInput(wire: string | null | undefined, minFraction = 2): string {
  if (!wire) return '';
  const [whole, fraction = ''] = wire.split('.');
  let trimmed = fraction.replace(/0+$/, '');
  if (trimmed.length < minFraction) trimmed = trimmed.padEnd(minFraction, '0');
  return trimmed ? `${whole},${trimmed}` : whole;
}

/**
 * "800,00" / "800" / "1.250,5" -> "800.00" / "800.00" / "1250.50" (with fractionDigits = 2).
 * Returns '' for an empty field and null when the text is not a valid number or has too many decimals.
 * With a comma, dots are thousands separators. Without a comma, a single dot is read as the decimal point.
 */
export function inputToWire(text: string, fractionDigits: number): string | null {
  let value = text.replace(/\s/g, '');
  if (!value) return '';
  if (value.includes(',')) value = value.replace(/\./g, '').replace(',', '.');
  const match = /^(\d+)(?:\.(\d*))?$/.exec(value);
  if (!match) return null;
  const fraction = match[2] ?? '';
  if (fraction.length > fractionDigits) return null;
  const whole = match[1].replace(/^0+(?=\d)/, '');
  return `${whole}.${fraction.padEnd(fractionDigits, '0')}`;
}

// ---------------------------------------------------------------------------
// Local dates for the billing cycle. The API wants midnight with the household
// timezone's offset on that date, e.g. "2026-10-18T00:00:00+03:00".

function offsetMinutes(utcMillis: number, timeZone: string): number {
  const name = new Intl.DateTimeFormat('en-US', { timeZone, timeZoneName: 'longOffset' })
    .formatToParts(new Date(utcMillis)).find((p) => p.type === 'timeZoneName')?.value ?? 'GMT';
  const m = /GMT([+-])(\d{2}):(\d{2})/.exec(name);
  return m ? (m[1] === '-' ? -1 : 1) * (Number(m[2]) * 60 + Number(m[3])) : 0;
}

/** "2026-10-18" + "Europe/Istanbul" -> "2026-10-18T00:00:00+03:00". */
export function localMidnight(date: string, timeZone: string): string {
  const [y, mo, d] = date.split('-').map(Number);
  const asUtc = Date.UTC(y, mo - 1, d);
  const offset = offsetMinutes(asUtc - offsetMinutes(asUtc, timeZone) * 60_000, timeZone);
  const sign = offset < 0 ? '-' : '+';
  const abs = Math.abs(offset);
  return `${date}T00:00:00${sign}${String(Math.floor(abs / 60)).padStart(2, '0')}:${String(abs % 60).padStart(2, '0')}`;
}

/** "2026-10-18T00:00:00+03:00" -> "2026-10-18" (the local date written in the timestamp). */
export function timestampDate(timestamp: string): string {
  return timestamp.slice(0, 10);
}

/** Adds whole days to a "YYYY-MM-DD" date. */
export function addDays(date: string, days: number): string {
  const [y, m, d] = date.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, d + days)).toISOString().slice(0, 10);
}

export function isValidTimeZone(timeZone: string): boolean {
  try {
    new Intl.DateTimeFormat('en-US', { timeZone });
    return true;
  } catch {
    return false;
  }
}
