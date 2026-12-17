import { describe, expect, it } from 'vitest';
import { DEFAULTS, impactOf, problemWith, sensitivityOf } from '../src/domain/impact.ts';

describe('the illustrative business case', () => {
  const base = impactOf(DEFAULTS);

  it('computes the default assumptions', () => {
    expect(base.baseline).toBe(625_000);
    expect(base.laborSavings).toBe(250_000);
    expect(base.processingCost).toBeCloseTo(30_000); // the whole volume, not only the assisted share
    expect(base.operatingCost).toBeCloseTo(80_000);
    expect(base.netBenefit).toBeCloseTo(170_000);
    expect(base.newAnnualCost).toBeCloseTo(455_000);
    expect(base.netReductionShare).toBeCloseTo(0.272);
    expect(base.payback).toEqual({ kind: 'months', months: expect.closeTo(7.06, 2) });
    expect(base.firstYearRoi).toBeCloseTo(0.7);
    expect(base.hoursReleased).toBeCloseTo(10_000);
    expect(base.breakEvenMinutesSaved).toBeCloseTo(3.2);
    expect(base.breakEvenSharePct).toBeCloseTo(19.2);
  });

  it('never pays back a benefit of zero or less', () => {
    const none = impactOf({ ...DEFAULTS, assistedMinutes: 15 });
    expect(none.laborSavings).toBe(0);
    expect(none.netBenefit).toBeCloseTo(-80_000);
    expect(none.payback).toEqual({ kind: 'never' });
    expect(none.firstYearRoi).toBeCloseTo(-1.8);
    expect(none.breakEvenSharePct).toBeNull();
    const even = impactOf({ ...DEFAULTS, aiCostPerDispute: 2, fixedCost: 50_000 });
    expect(even.netBenefit).toBeCloseTo(0);
    expect(even.payback).toEqual({ kind: 'never' });
  });

  it('shows slower assisted handling as a loss', () => {
    expect(impactOf({ ...DEFAULTS, assistedMinutes: 20 }).laborSavings).toBe(-125_000);
  });

  it('does not divide by zero', () => {
    const empty = impactOf({ ...DEFAULTS, disputes: 0 });
    expect(empty.netReductionShare).toBeNull();
    expect(empty.breakEvenMinutesSaved).toBeNull();
    const free = impactOf({ ...DEFAULTS, implementationCost: 0 });
    expect(free.payback).toEqual({ kind: 'immediate' });
    expect(free.firstYearRoi).toBeNull();
  });

  it('ranks drivers by how far they move the benefit', () => {
    const rows = sensitivityOf(DEFAULTS);
    expect(rows).toHaveLength(7);
    expect(rows.map((r) => r.swing)).toEqual([...rows.map((r) => r.swing)].sort((a, b) => b - a));
    const share = rows.find((r) => r.key === 'assistedSharePct')!;
    expect([share.low, share.high]).toEqual([45, 75]);
    expect(sensitivityOf({ ...DEFAULTS, assistedSharePct: 90 }).find((r) => r.key === 'assistedSharePct')!.high).toBe(100);
  });

  it('refuses values that make no sense', () => {
    expect(problemWith('disputes', '')).toBe('Enter a value');
    expect(problemWith('hourlyCost', '-1')).toBe('Cannot be negative');
    expect(problemWith('assistedSharePct', '120')).toBe('At most 100');
    expect(problemWith('aiCostPerDispute', '0.3')).toBeNull();
  });
});
