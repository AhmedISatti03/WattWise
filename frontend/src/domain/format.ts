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
 