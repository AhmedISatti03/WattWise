import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { TrendBucket } from '../data/types';
import { formatKwh, formatShortDate } from '../domain/format';

// Household energy per bucket, taken from one overview response.
// A null bucket is missing data: it has no bar and is never drawn as zero.
export function Trend({ buckets }: { buckets: TrendBucket[] }) {
  const rows = buckets.map(b => ({ day: formatShortDate(b.start), kwh: b.value, coverage: b.coverage.status, partial: b.partialBucket }));
  const label = `Household energy per day: ${rows.map(r => `${r.day} ${formatKwh(r.kwh)}`).join(', ')}.`;
  return <>
    <div className="chart" role="img" aria-label={label} data-testid="trend-chart">
      <ResponsiveContainer width="100%" height="100%"><BarChart data={rows} margin={{ top: 16, right: 8, left: -22, bottom: 0 }} accessibilityLayer>
        <CartesianGrid vertical={false} stroke="#e7ece8" strokeDasharray="3 3" />
        <XAxis dataKey="day" axisLine={false} tickLine={false} tick={{ fontSize: 12, fill: '#68766e' }} minTickGap={15} />
        <YAxis axisLine={false} tickLine={false} tick={{ fontSize: 12, fill: '#68766e' }} unit="" />
        <Tooltip cursor={{ fill: '#f0f5f1' }} formatter={(value) => [formatKwh(value === null || value === undefined ? null : Number(value)), 'Household energy']} />
        <Bar dataKey="kwh" fill="#448674" radius={[5, 5, 0, 0]} maxBarSize={48} isAnimationActive={false} />
      </BarChart></ResponsiveContainer>
    </div>
    <details className="data-details"><summary>View data table</summary><table><caption>Household energy · Europe/Istanbul</caption><thead><tr><th>Date, 2026</th><th>Energy</th><th>Coverage</th></tr></thead><tbody data-testid="trend-table">{rows.map(r => <tr key={r.day}><td>{r.day}</td><td>{formatKwh(r.kwh)}</td><td>{r.coverage}{r.partial ? ' · partial bucket' : ''}</td></tr>)}</tbody></table></details>
  </>;
}
