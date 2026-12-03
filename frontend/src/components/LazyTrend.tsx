import { lazy, Suspense } from 'react';
import type { TrendBucket } from '../data/types';

const Chart = lazy(() => import('./Trend').then(module => ({ default: module.Trend })));
export function Trend({ buckets }: { buckets: TrendBucket[] }) {
  return <Suspense fallback={<div className="chart state-box" role="status">Loading chart…</div>}><Chart buckets={buckets} /></Suspense>;
}
