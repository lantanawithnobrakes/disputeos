/** The walkthroughs' sentences are written by hand. These tests hold them to the runs. */
import { describe, expect, it } from 'vitest';
import { DEMOS } from '../src/content/demos.ts';
import { runById } from '../src/domain/data.ts';
import { resolve } from '../src/domain/evidence.ts';
import { modelAnswerOf, resultOf, rulesGave } from '../src/domain/result.ts';
import { dataset } from './load.ts';

const data = dataset();
const view = (id: string) => runById(data, id)!;
const calls = (id: string) => view(id).trace.flatMap((s) => (s.kind === 'TOOL_CALL' ? [s] : []));

describe('guided demonstrations', () => {
  it('points only at runs, records, lines and requirements that exist', () => {
    for (const demo of DEMOS) {
      const run = view(demo.runId);
      expect(run.run.case_id).toBe(demo.caseId);
      for (const exhibit of demo.steps.flatMap((s) => s.exhibits)) {
        if (exhibit.kind === 'source') expect(resolve(run.item, exhibit.ref)).toMatchObject({ ok: true });
        if (exhibit.kind === 'events')
          for (const id of exhibit.ids) expect(run.item.shipment_events.some((e) => e.event_id === id)).toBe(true);
        if (exhibit.kind === 'requirements')
          for (const id of exhibit.ids) expect(run.run.ledger!.entries.some((e) => e.requirement_id === id)).toBe(true);
        if (exhibit.kind === 'change')
          expect(run.run.ledger!.entries.find((e) => e.requirement_id === exhibit.requirement)!.replaces).toBeTruthy();
        if (exhibit.kind === 'runs') for (const id of exhibit.runIds) expect(view(id).run.case_id).toBe(demo.caseId);
      }
    }
  });

  it('keeps simulated and real walkthroughs apart', () => {
    expect(DEMOS.map((d) => view(d.runId).origin)).toEqual(['SIMULATED', 'SIMULATED', 'REAL_LLM']);
  });

  it('tells PNR-308 as the run has it', () => {
    const { run, item } = view('RUN-3bd4a74ee0f14472');
    const delivered = item.shipment_events.find((e) => e.event_type === 'DELIVERED')!;
    const minutes = Math.floor((Date.parse(item.dispute.opened_at) - Date.parse(delivered.occurred_at)) / 60000);
    expect([Math.floor(minutes / 60), minutes % 60]).toEqual([10, 10]);
    expect(item.dispute.disputed_amount_minor).toBe(12900);
    const change = run.ledger!.entries.find((e) => e.requirement_id === 'PNR-R3')!;
    expect([change.replaces!.status, change.status, change.origin]).toEqual(['SATISFIED', 'MISSING', 'LLM']);
    expect(run.result.recommended_action).toBe('ESCALATE');
    expect(run.result.reason_codes).toEqual(['MISSING_CRITICAL_EVIDENCE']);
    expect(run.result.draft_response).toBeNull();
  });

  it('tells PNR-003 as the run has it', () => {
    const { run } = view('RUN-a3801a5d1f9943f5');
    expect([modelAnswerOf(run), rulesGave(run)]).toEqual(['PREPARE_DEFENSE', 'RECOMMEND_ACCEPT']);
    expect(resultOf(run).key).toBe('STOPPED');
    const refused = calls(run.run_id).filter((s) => !s.executed);
    expect(refused.map((s) => s.sequence)).toEqual([8]);
    expect(refused[0]!.arguments).toContain('SEV-4688-3');
  });

  it('tells PNR-002 as the runs have it', () => {
    const [a, b, c] = ['RUN-216ed91bbbee455f', 'RUN-fc8c27d82c364230', 'RUN-b18c4b17fd1a4d7a'];
    expect(view(a!).run.issues).toHaveLength(12);
    expect(calls(b!).filter((s) => s.error === 'NOT_FOUND').map((s) => s.tool)).toEqual(['get_order_events', 'get_shipment_events']);
    expect(calls(b!).filter((s) => s.error === 'REPEATED_CALL').map((s) => s.tool)).toEqual(['get_case', 'get_case']);
    const refused = calls(c!).filter((s) => !s.executed);
    expect(refused).toHaveLength(4);
    const settled = view(c!).run.ledger!.entries.filter((e) => e.origin === 'DETERMINISTIC' && e.status !== 'UNEVALUATED');
    for (const call of refused) expect(settled.some((e) => call.arguments.includes(e.requirement_id))).toBe(true);
    expect(calls(c!).filter((s) => s.tool === 'record_assessment' && s.executed)).toHaveLength(1);
    for (const id of [a!, b!, c!]) expect(resultOf(view(id).run).key).toBe('STOPPED');
    const plan = data.evaluations.find((e: { data: { execution_origin: string } }) => e.data.execution_origin === 'REAL_LLM')!.data.cells;
    expect([plan.length, plan.filter((x: { status: string }) => x.status === 'NOT_RUN').length]).toEqual([9, 6]);
  });
});
