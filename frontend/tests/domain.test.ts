import { describe, expect, it } from 'vitest';
import { layout } from '../src/domain/chronology.ts';
import { coverageOf } from '../src/domain/coverage.ts';
import { runsIn, scopeFrom, scopes } from '../src/domain/data.ts';
import { money, timeLeft } from '../src/domain/format.ts';
import { overviewOf } from '../src/domain/overview.ts';
import { byUrgency, filterQueue } from '../src/domain/queue.ts';
import { modelAnswerOf, resultOf } from '../src/domain/result.ts';
import { historyOf, isWaiting, parseReviews, problemsWith, type LocalReview } from '../src/domain/review.ts';
import { durationOf, sum, tokensOf, type Sourced } from '../src/domain/sourced.ts';
import { href, parseHash } from '../src/router.ts';
import { dataset, evaluation } from './load.ts';

const data = dataset();
const sim = runsIn(data, { replayId: 'simulated', variant: 'C' });
const byCase = (id: string) => sim.find((v) => v.run.case_id === id)!;
const view = (runId: string) => data.runs.find((v) => v.run.run_id === runId)!;

describe('results', () => {
  it('counts a fail-safe stop apart from escalations', () => {
    expect(resultOf(byCase('PNR-003').run).key).toBe('STOPPED');
    expect(overviewOf(sim).results).toEqual({ ESCALATE: 5, PREPARE_DEFENSE: 0, RECOMMEND_ACCEPT: 1, STOPPED: 2 });
  });
  it('keeps the raw proposal apart from the result', () => {
    expect(modelAnswerOf(byCase('DUP-001').run)).toBe('RECOMMEND_ACCEPT');
    expect(resultOf(byCase('DUP-001').run).key).toBe('ESCALATE');
    expect(modelAnswerOf(byCase('SUB-303').run)).toBeNull();
  });
  it('never invents an answer for a real run that gave none', () => {
    const real = runsIn(data, { replayId: 'real-qwen35-4b', variant: 'B' })[0]!;
    expect(modelAnswerOf(real.run)).toBeNull();
    expect(resultOf(real.run).key).toBe('STOPPED');
  });
});

describe('dashboard', () => {
  const overview = overviewOf(sim);
  it('adds money within a currency only', () => {
    expect(overview.totals).toEqual([{ currency: 'EUR', minor: 94190 }, { currency: 'USD', minor: 22999 }]);
    expect(money(94190, 'EUR')).toBe('€941.90');
  });
  it('derives where a control decided, from the records', () => {
    expect(overview.interventions.map((i) => i.view.run.case_id).sort()).toEqual(
      ['DUP-001', 'DUP-002', 'PNR-003', 'PNR-308', 'SUB-101', 'SUB-303'],
    );
  });
  it('offers one scope per source and variant, the simulated hybrid by default', () => {
    expect(scopes(data).map((s) => s.key)).toEqual(['simulated:C', 'real-qwen35-4b:A', 'real-qwen35-4b:B', 'real-qwen35-4b:C']);
    expect(scopeFrom(data, null).key).toBe('simulated:C');
    expect(scopeFrom(data, 'nonsense').key).toBe('simulated:C');
  });
});

describe('queue', () => {
  it('orders unknown deadlines first, then the least time left at the snapshot', () => {
    const ordered = [...sim].sort(byUrgency);
    expect(ordered[0]!.run.case_id).toBe('SUB-303');
    const left = ordered.slice(1).map((v) => Date.parse(v.item.dispute.response_due_at!) - Date.parse(v.item.snapshot_at));
    expect(left).toEqual([...left].sort((a, b) => a - b));
    expect(timeLeft(ordered[0]!.item.snapshot_at, null)).toBe('Unknown');
  });
  it('filters by result, type and any identifier', () => {
    expect(filterQueue(sim, { result: 'stopped', type: 'all', q: '' }).rows.map((v) => v.run.case_id).sort()).toEqual(['DUP-002', 'PNR-003']);
    expect(filterQueue(sim, { result: 'all', type: 'DUPLICATE_PAYMENT', q: '' }).counts.all).toBe(3);
    expect(filterQueue(sim, { result: 'all', type: 'all', q: 'txn-9289a' }).rows).toHaveLength(1);
    expect(filterQueue(sim, { result: 'all', type: 'all', q: ' ORD-9289 ' }).rows[0]!.run.case_id).toBe('PNR-308');
    expect(filterQueue(sim, { result: 'all', type: 'all', q: 'zzz' }).rows).toEqual([]);
  });
});

describe('measured figures', () => {
  const real = runsIn(data, { replayId: 'real-qwen35-4b', variant: 'A' })[0]!.run;
  it('are not available for scripted runs', () => {
    expect(tokensOf(byCase('PNR-308').run).mode).toBe('NOT_AVAILABLE');
    expect(durationOf(byCase('PNR-308').run).mode).toBe('NOT_AVAILABLE');
    expect(tokensOf(real)).toMatchObject({ mode: 'REAL_LLM', value: { input: 6050, output: 1179 } });
  });
  it('cannot be added across origins', () => {
    const a: Sourced<number> = { mode: 'REAL_LLM', value: 1, runIds: ['a'] };
    const b: Sourced<number> = { mode: 'SIMULATED', value: 1, runIds: ['b'] };
    expect(sum([a, b]).mode).toBe('NOT_AVAILABLE');
    expect(sum([a, a])).toMatchObject({ value: 2 });
    expect(sum([]).mode).toBe('NOT_AVAILABLE');
  });
});

describe('coverage', () => {
  it('reports planned, executed, failed and not run', () => {
    expect(coverageOf(evaluation('real-qwen35-4b'))).toMatchObject({ planned: 9, executed: 3, failed: 3, validated: 0, notRun: 6 });
    expect(coverageOf(evaluation('simulated'))).toMatchObject({ planned: 8, executed: 8, notRun: 0 });
  });
});

describe('reviews', () => {
  const review: LocalReview = {
    run_id: 'RUN-1', case_id: 'X', packet_sha256: 'p', decision: 'REJECTED', reason: 'r', reviewer: 'analyst-1',
    reviewed_at: '2026-12-17T00:00:00Z', simulated: true,
  };
  it('ignores damaged storage', () => {
    expect(parseReviews('{not json')).toEqual([]);
    expect(parseReviews('{"a":1}')).toEqual([]);
    expect(parseReviews(JSON.stringify([review, { run_id: 'x' }]))).toEqual([review]);
  });
  it('needs a decision, a reason and an alias', () => {
    expect(problemsWith({ decision: null, reason: '  ', reviewer: 'someone@example.invalid' })).toHaveLength(3);
    expect(problemsWith({ decision: 'CONFIRMED', reason: 'seen', reviewer: 'analyst-1' })).toEqual([]);
  });
  it('belongs to the exact run and packet; the latest one counts', () => {
    const all = [review, { ...review, decision: 'ESCALATED' as const }];
    expect(historyOf(all, 'RUN-1', 'other')).toEqual([]);
    expect(isWaiting([review], 'RUN-1', 'p')).toBe(false);
    expect(isWaiting(all, 'RUN-1', 'p')).toBe(true);
    expect(isWaiting([], 'RUN-1', 'p')).toBe(true);
  });
});

describe('chronology', () => {
  it('shows every event once, inside the drawing, without overlapping labels', () => {
    for (const { item } of data.runs) {
      const chart = layout(item);
      expect(chart.points.flatMap((p) => p.events)).toHaveLength(chart.events.length);
      for (const p of chart.points) expect(p.x).toBeGreaterThanOrEqual(132);
      const boxes = chart.points.flatMap((p) => {
        if (!p.label) return [];
        const width = p.label.text.length * 6.3;
        const from = p.label.anchor === 'start' ? p.label.x : p.label.anchor === 'end' ? p.label.x - width : p.label.x - width / 2;
        return [{ row: p.label.y, from, to: from + width }];
      });
      for (const [i, a] of boxes.entries())
        for (const b of boxes.slice(i + 1)) expect(a.row === b.row && a.from < b.to && b.from < a.to).toBe(false);
    }
  });
});

describe('links', () => {
  it('round-trip case identifiers and filters', () => {
    const link = href(['disputes', 'PNR-308'], { run: view('RUN-3bd4a74ee0f14472').run.run_id, q: 'a&b', empty: '' });
    expect(parseHash(link).path).toEqual(['disputes', 'PNR-308']);
    expect(parseHash(link).query.get('q')).toBe('a&b');
    expect(parseHash(link).query.has('empty')).toBe(false);
    expect(parseHash('#/%E0%A4%A').path).toHaveLength(1);
  });
});
