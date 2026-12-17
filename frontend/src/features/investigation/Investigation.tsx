import { useState } from 'react';
import type { EvidenceRef, ExecutionOrigin, Variant } from '../../contract/types.ts';
import { runsOfCase, type Dataset, type RunView } from '../../domain/data.ts';
import { chooseRun } from '../../domain/choose.ts';
import { placeOf, records } from '../../domain/evidence.ts';
import { money, stamp, timeLeft } from '../../domain/format.ts';
import type { LocalReview } from '../../domain/review.ts';
import { categoryName, variantName } from '../../domain/words.ts';
import { go, href, setQuery, type Route } from '../../router.ts';
import { Page } from '../../ui/shell.tsx';
import { arrowKeys } from '../../ui/ui.tsx';
import { Chronology } from './Chronology.tsx';
import { Ledger, defaultRequirement } from './Ledger.tsx';
import { Answer, Policy, Provenance, Verdict } from './Panels.tsx';
import { Sources } from './Sources.tsx';

const ORIGIN_NAME: Record<ExecutionOrigin, string> = { SIMULATED: 'Simulated', REAL_LLM: 'Real LLM' };

/** Why there is no run of a case from a source, taken from that source's plan if it has one. */
function reasonForNoRun(data: Dataset, caseId: string, origin: ExecutionOrigin, variant?: Variant): string {
  const planned = data.evaluations
    .filter((e) => e.data.execution_origin === origin)
    .flatMap((e) => e.data.cells)
    .find((c) => c.case_id === caseId && (!variant || c.variant_id === variant));
  const kind = origin === 'REAL_LLM' ? 'real' : 'simulated';
  return planned?.reason ? `The ${kind} run did not happen: ${planned.reason}` : `No ${kind} run of this case was planned`;
}

export function Investigation({ data, route, reviews }: { data: Dataset; route: Route; reviews: LocalReview[] }) {
  const caseId = route.path[1]!;
  const requested = route.query.get('run');
  const view = chooseRun(data, caseId, requested, route.query.get('data'));
  const [focusNonce, setFocusNonce] = useState(0);

  if (!view)
    return (
      <Page title="Unknown dispute" origin="MIXED" focusKey={caseId}>
        <h1>No dispute called {caseId}</h1>
        <p className="sec">The loaded files have no run for it. <a href={href(['disputes'])}>Back to the disputes</a></p>
      </Page>
    );

  const { run, item } = view;
  const { dispute } = item;
  const order = item.orders[0];
  const all = runsOfCase(data, caseId);
  const staleRun = requested && run.run_id !== requested;

  const selected = route.query.get('req') ?? defaultRequirement(view);
  const entry = run.ledger?.entries.find((e) => e.requirement_id === selected);
  const fallbackRef = entry?.evidence_refs[0] ?? run.result.claims[0]?.evidence_refs[0];
  const known = new Set([...item.documents.map((d) => d.evidence_id), ...records(item).map((r) => r.id)]);
  const wanted = route.query.get('src');
  const source = wanted && known.has(wanted) ? wanted : (fallbackRef?.source_id ?? item.documents[0]?.evidence_id ?? dispute.case_id);
  const at = wanted ? route.query.get('at') : fallbackRef ? placeOf(fallbackRef) : null;
  const current = `${source}#${at ?? ''}`;

  const openRef = (ref: EvidenceRef, requirement?: string) => {
    setQuery({ src: ref.source_id, at: placeOf(ref), req: requirement || selected });
    setFocusNonce((n) => n + 1);
  };
  const openSource = (id: string) => {
    setQuery({ src: id, at: null, req: selected });
    setFocusNonce((n) => n + 1);
  };
  const select = (id: string) => {
    const ref = run.ledger?.entries.find((e) => e.requirement_id === id)?.evidence_refs[0];
    setQuery({ req: id, src: ref?.source_id ?? source, at: ref ? placeOf(ref) : null });
    // Follow to the line only where the inspector stands beside the ledger; on a narrow screen that would jump away.
    if (window.matchMedia('(min-width: 1101px)').matches) setFocusNonce((n) => n + 1);
  };
  const show = (next: RunView) => go(href(['disputes', caseId], { run: next.run.run_id }));

  const pick = (origin: ExecutionOrigin, variant: Variant) =>
    all.find((v) => v.origin === origin && v.run.variant_id === variant);

  return (
    <Page title={`${caseId} investigation`} origin={view.origin} focusKey={`${caseId}/${run.run_id}`}>
      <div className="crumb">
        <a href={href(['disputes'], { data: route.query.get('data') })}>Disputes</a> / <span className="mono">{caseId}</span>
      </div>
      <div className="head" style={{ marginBottom: 12 }}>
        <div>
          <h1>{categoryName(dispute.category)}, {money(dispute.disputed_amount_minor, dispute.currency)}</h1>
          <p>Customer: “{dispute.claim_text}”</p>
        </div>
        <label className="field-inline">
          <span>Dispute</span>
          <select className="select" value={caseId} onChange={(e) => go(href(['disputes', e.target.value]))}>
            {data.caseIds.map((id) => <option key={id} value={id}>{id}</option>)}
          </select>
        </label>
      </div>

      <div className="controls" style={{ marginBottom: 12 }}>
        <div className="seg" role="group" aria-label="Source of the run" onKeyDown={arrowKeys}>
          {(['SIMULATED', 'REAL_LLM'] as ExecutionOrigin[]).map((origin) => {
            const next = pick(origin, run.variant_id) ?? all.find((v) => v.origin === origin);
            return (
              <button
                key={origin}
                type="button"
                aria-pressed={view.origin === origin}
                disabled={!next}
                title={next ? undefined : reasonForNoRun(data, caseId, origin)}
                onClick={() => next && next !== view && view.origin !== origin && show(next)}
              >
                {ORIGIN_NAME[origin]}{next ? '' : <span className="n">no run</span>}
              </button>
            );
          })}
        </div>
        <div className="seg" role="group" aria-label="Architecture" onKeyDown={arrowKeys}>
          {(['A', 'B', 'C'] as Variant[]).map((variant) => {
            const next = pick(view.origin, variant);
            return (
              <button
                key={variant}
                type="button"
                aria-pressed={run.variant_id === variant}
                disabled={!next}
                title={next ? undefined : reasonForNoRun(data, caseId, view.origin, variant)}
                onClick={() => next && run.variant_id !== variant && show(next)}
              >
                {variant} {variantName(variant)}{next ? '' : <span className="n">no run</span>}
              </button>
            );
          })}
        </div>
        <label className="field-inline">
          <span>Run</span>
          <select className="select" value={run.run_id} onChange={(e) => show(all.find((v) => v.run.run_id === e.target.value)!)}>
            {all.map((v) => (
              <option key={v.run.run_id} value={v.run.run_id}>
                {v.run.variant_id} · {ORIGIN_NAME[v.origin]} · {v.run.run_id}
              </option>
            ))}
          </select>
        </label>
      </div>
      {all.every((v) => v.origin === 'SIMULATED') ? (
        <p className="small sec" style={{ margin: '-4px 0 12px' }}>{reasonForNoRun(data, caseId, 'REAL_LLM')}.</p>
      ) : null}
      {staleRun ? (
        <div className="note warn" role="status" style={{ marginBottom: 12 }}>
          <span>There is no run {requested} of this dispute. Showing {run.run_id} instead.</span>
        </div>
      ) : null}

      <dl className="panel facts">
        {[
          ['Item', order?.item_summary ?? 'Not recorded'],
          ['Transaction', <span className="mono">{dispute.transaction_id}</span>],
          ['Order', <span className="mono">{order?.order_id ?? 'Not recorded'}</span>],
          ['Opened', `${stamp(dispute.opened_at, true)} UTC`],
          ['Response due', dispute.response_due_at ? `${stamp(dispute.response_due_at, true)} UTC` : 'Not on record'],
          ['Left at snapshot', timeLeft(item.snapshot_at, dispute.response_due_at)],
        ].map(([label, value]) => (
          <div key={label as string}>
            <dt>{label}</dt>
            <dd className="num">{value}</dd>
          </div>
        ))}
      </dl>

      <Verdict view={view} reviews={reviews} />
      <div className="mt">
        <Chronology key={run.run_id} item={item} runId={run.run_id} onOpen={openSource} />
      </div>
      <div className="workbench mt">
        <Ledger view={view} selected={selected} current={current} onSelect={select} onOpen={openRef} />
        <div className="grid">
          <Sources view={view} source={source} at={at} focusNonce={focusNonce} onOpen={openSource} />
          <Answer view={view} current={current} onOpen={(ref) => openRef(ref)} />
        </div>
      </div>
      <div className="workbench mt">
        <Policy view={view} />
        <Provenance view={view} />
      </div>
    </Page>
  );
}
