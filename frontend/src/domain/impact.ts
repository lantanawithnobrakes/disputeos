/**
 * The illustrative business case. Pure arithmetic on stated assumptions: nothing here is
 * measured, and nothing is derived from any run of the system.
 */
export interface Assumptions {
  disputes: number;
  assistedSharePct: number;
  manualMinutes: number;
  assistedMinutes: number;
  hourlyCost: number;
  aiCostPerDispute: number;
  fixedCost: number;
  implementationCost: number;
}

export type AssumptionKey = keyof Assumptions;

export const DEFAULTS: Assumptions = {
  disputes: 100_000,
  assistedSharePct: 60,
  manualMinutes: 15,
  assistedMinutes: 5,
  hourlyCost: 25,
  aiCostPerDispute: 0.3,
  fixedCost: 50_000,
  implementationCost: 100_000,
};

export const FIELDS: { key: AssumptionKey; label: string; unit: string; max: number; step: number; note: string }[] = [
  { key: 'disputes', label: 'Annual disputes', unit: 'disputes a year', max: 100_000_000, step: 1000, note: 'All disputes handled in a year.' },
  { key: 'assistedSharePct', label: 'AI-assisted share', unit: '%', max: 100, step: 5, note: 'Share of disputes handled with assistance.' },
  { key: 'manualMinutes', label: 'Manual handling time', unit: 'minutes', max: 10_000, step: 1, note: 'Analyst time per dispute today.' },
  { key: 'assistedMinutes', label: 'AI-assisted handling time', unit: 'minutes', max: 10_000, step: 1, note: 'Including the human review.' },
  { key: 'hourlyCost', label: 'Fully loaded analyst cost', unit: 'USD an hour', max: 10_000, step: 1, note: 'Salary, benefits and overhead.' },
  { key: 'aiCostPerDispute', label: 'AI processing cost', unit: 'USD a dispute', max: 10_000, step: 0.05, note: 'Applied to the whole annual volume, assisted or not.' },
  { key: 'fixedCost', label: 'Annual fixed operating cost', unit: 'USD a year', max: 1_000_000_000, step: 5000, note: 'Platform, monitoring and support.' },
  { key: 'implementationCost', label: 'One-time implementation cost', unit: 'USD', max: 1_000_000_000, step: 5000, note: 'Paid once, before the first year.' },
];

/** What is wrong with one typed value, or null. */
export function problemWith(key: AssumptionKey, text: string): string | null {
  const field = FIELDS.find((f) => f.key === key)!;
  if (text.trim() === '') return 'Enter a value';
  const value = Number(text);
  if (!Number.isFinite(value)) return 'Enter a number';
  if (value < 0) return 'Cannot be negative';
  if (value > field.max) return `At most ${field.max.toLocaleString('en-US')}`;
  return null;
}

export type Payback = { kind: 'months'; months: number } | { kind: 'immediate' } | { kind: 'never' };

export function impactOf(a: Assumptions) {
  const assisted = (a.disputes * a.assistedSharePct) / 100;
  const baseline = ((a.disputes * a.manualMinutes) / 60) * a.hourlyCost;
  const hoursReleased = (assisted * (a.manualMinutes - a.assistedMinutes)) / 60;
  const laborSavings = hoursReleased * a.hourlyCost;
  const processingCost = a.disputes * a.aiCostPerDispute;
  const operatingCost = processingCost + a.fixedCost;
  const netBenefit = laborSavings - operatingCost;
  const payback: Payback =
    netBenefit <= 0
      ? { kind: 'never' }
      : a.implementationCost === 0
        ? { kind: 'immediate' }
        : { kind: 'months', months: (a.implementationCost / netBenefit) * 12 };
  // How far one driver would have to be for the benefit to be exactly zero.
  const perMinute = (assisted / 60) * a.hourlyCost;
  const fullShare = ((a.disputes * (a.manualMinutes - a.assistedMinutes)) / 60) * a.hourlyCost;
  return {
    baseline,
    hoursReleased,
    laborSavings,
    processingCost,
    operatingCost,
    netBenefit,
    newAnnualCost: baseline - netBenefit,
    netReductionShare: baseline > 0 ? netBenefit / baseline : null,
    payback,
    firstYearRoi: a.implementationCost > 0 ? (netBenefit - a.implementationCost) / a.implementationCost : null,
    breakEvenMinutesSaved: perMinute > 0 ? operatingCost / perMinute : null,
    breakEvenSharePct: fullShare > 0 ? (operatingCost / fullShare) * 100 : null,
  };
}

/** Each driver moved down and up by the same fraction, the others held. Widest first. */
export function sensitivityOf(a: Assumptions, fraction = 0.25) {
  return FIELDS.filter((f) => f.key !== 'implementationCost')
    .map((f) => {
      const low = Math.min(a[f.key] * (1 - fraction), f.max);
      const high = Math.min(a[f.key] * (1 + fraction), f.max);
      const atLow = impactOf({ ...a, [f.key]: low }).netBenefit;
      const atHigh = impactOf({ ...a, [f.key]: high }).netBenefit;
      return { key: f.key, label: f.label, low, high, atLow, atHigh, swing: Math.abs(atHigh - atLow) };
    })
    .sort((x, y) => y.swing - x.swing);
}
