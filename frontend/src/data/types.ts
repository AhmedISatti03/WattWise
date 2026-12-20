// Response types for contract v0.1-draft (docs/api/frontend-contract.md).
// A null value is unavailable and carries unavailableReason; 0 is a real zero.
 
export type Scenario = 'normal' | 'empty' | 'partial-data' | 'device-disconnected' | 'error';
 
export interface Period {
  start: string;
  endExclusive: string;
  lastIncludedDate?: string;
}
 
export interface Coverage {
  status: 'complete' | 'partial' | 'none' | 'uncertain';
  gaps: Period[];
}
 
export interface Metric {
  value: number | null;
  unit: string;
  classification: string;
  unavailableReason: string | null;
  explanation: string | null;
  coverage?: Coverage;
  period?: Period;
}
 
export interface ApplianceContribution extends Metric {
  deviceId: string;
  name: string;
  status: string;
  sharePercent: number | null;
}
 
export interface Contributions {
  period: Period;
  household: Metric;
  appliances: ApplianceContribution[];
  other: Metric & { sharePercent: number | null };
  coverage: Coverage;
}
 
export interface TrendBucket {
  start: string;
  endExclusive: string;
  value: number | null;
  partialBucket: boolean;
  coverage: Coverage;
}
 
export interface Device {
  deviceId: string;
  name: string;
  scope: 'household' | 'appliance';
  status: string;
  lastReadingAt: string | null;
  lastReceivedAt: string | null;
  sourceType: string;
  unavailableReason: string | null;
  explanation: string | null;
}
 
export interface Collector {
  collectorId: string;
  status: string;
  lastContactAt: string | null;
  pendingCount: number | null;
  pendingCountReportedAt: string | null;
  explanation: string | null;
}
 
export interface ResponseMeta {
  sample: boolean;
  sampleLabel: string;
  householdId: string;
  timezone: string;
  generatedAt: string;
  contractVersion: string;
  sourceType: string;
  asOf: string;
  requestId: string;
  scenario?: string;
  settingsRevision?: number;
}
 
export interface Overview {
  meta: ResponseMeta;
  billingCycle: Period | null;
  setupCompleteness: { status: 'complete' | 'incomplete'; missingFields: { field: string; code: string; message: string }[] };
  currentPower: Metric & { observedAt: string | null; receivedAt: string | null; status: string };
  todayEnergy: Metric & { partialDay: boolean };
  selectedPeriodEnergy: Metric;
  contributions: Contributions;
  trend: { scope: string; unit: string; resolution: string; period: Period; buckets: TrendBucket[] };
  devices: Device[];
  collector: Collector | null;
  cost: Metric & { chargeBasis: string };
  forecast: Metric & { eligible: boolean; validDays: number | null; minimumValidDays: number; calculatedAt: string | null; maturity: string | null; isStale: boolean };
  budget: Metric;
  budgetWarning?: { remainingBudget: number | null };
  budgetPosition: { state: string; projectedDifference: number | null; unit: string; unavailableReason: string | null; explanation: string | null };
}
 
export interface DevicesResponse {
  meta: ResponseMeta;
  devices: Device[];
  collector: Collector | null;
}
 
