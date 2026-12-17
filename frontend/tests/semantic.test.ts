/** The exploratory findings and the holdout summary: what is shown, and what is refused. */
import { describe, expect, it } from 'vitest';
import type { EvaluationExport } from '../src/contract/evaluation.ts';
import { checkEvaluation } from '../src/contract/validate.ts';
import { HOLDOUT } from '../src/content/benchmark.ts';
import { evaluation, text } from './load.ts';

const real = () => evaluation('real-qwen35-4b');
const refused = (change: (data: EvaluationExport) => void) => {
  const data = real();
  change(data);
  return checkEvaluation(data).join('\n');
};

describe('exploratory semantic findings', () => {
  const found = real().exploratory_semantic!;

  it('are the published observations', () => {
    expect(found.label).toBe('EXPLORATORY');
    expect(found.calibration.eligibility).toBe('NOT_ELIGIBLE');
    expect(found.calibration.approval_agreement).toEqual({ hits: 68, total: 72 });
    expect(found.calibration.exact_agreement).toEqual({ hits: 66, total: 72 });
    expect(found.calibration.false_approvals).toEqual({ hits: 2, total: 42 });
    expect(found.calibration.critical_false_approvals).toBe(2);
    expect(found.claims_supported).toEqual({ hits: 1, total: 4 });
    expect(found.answers).toHaveLength(1);
    expect(Object.values(found.answers[0]!.rationale)).toEqual(['FAIL', 'FAIL', 'FAIL', 'FAIL', 'FAIL']);
  });

  it('leave the formal metrics unavailable', () => {
    for (const id of ['semantic_support', 'rationale_correctness']) {
      expect(real().unavailable_metrics.find((m) => m.metric_id === id)!.status).toBe('NOT_AVAILABLE');
      for (const variant of real().variants) expect(variant.metrics.map((m) => m.metric_id)).not.toContain(id);
    }
  });

  it('are absent from simulated runs', () => {
    expect(evaluation('simulated').exploratory_semantic).toBeNull();
    expect(evaluation('simulated').holdout).toBeNull();
  });

  it('carry no submission, calibration example or model text', () => {
    const file = text('public/data/evaluations/real-qwen35-4b.json');
    expect(file).not.toMatch(/"(submission_sha256|statements|expected_\w+|examples|reference_approved)"/);
  });
});

describe('the holdout summary', () => {
  it('holds totals only, and matches what the interface states elsewhere', () => {
    const holdout = real().holdout!;
    expect(holdout.evaluation_status).toBe('NOT_EVALUATED');
    expect([holdout.cases, holdout.core_cases, holdout.safety_cases]).toEqual([HOLDOUT.cases, HOLDOUT.core, HOLDOUT.safety]);
    expect(holdout.cases).toBe(48);
  });
});

describe('the import refuses', () => {
  it('a judge presented as eligible, or findings not marked exploratory', () => {
    expect(refused((d) => ((d.exploratory_semantic!.calibration as { eligibility: string }).eligibility = 'ELIGIBLE'))).toContain('not eligible');
    expect(refused((d) => (d.exploratory_semantic!.notice = 'Results of the judge.'))).toContain('not marked exploratory');
  });
  it('findings that became a metric, or counts that do not match', () => {
    expect(refused((d) => (d.unavailable_metrics = []))).toContain('must be listed as not available');
    expect(refused((d) => (d.exploratory_semantic!.claims_supported.hits = 4))).toContain('does not match');
    expect(refused((d) => (d.exploratory_semantic!.answers[0]!.run_id = 'RUN-unknown'))).toContain('unknown run');
  });
  it('simulated findings, and anything about held-out cases beyond totals', () => {
    const simulated = evaluation('simulated');
    simulated.exploratory_semantic = real().exploratory_semantic;
    expect(checkEvaluation(simulated).join()).toContain('must not carry semantic findings');
    expect(refused((d) => Object.assign(d.holdout!, { case_ids: ['x'] }))).toContain('beyond totals');
    expect(refused((d) => ((d.holdout as { evaluation_status: string }).evaluation_status = 'EVALUATED'))).toContain('no holdout result');
  });
});
