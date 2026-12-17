import { useState, type ReactNode } from 'react';
import { runById, runsIn, scopeFrom, type Dataset, type RunView } from '../domain/data.ts';
import { documentLines, lineRange, placeOf, resolve } from '../domain/evidence.ts';
import { money, stamp } from '../domain/format.ts';
import { isDispute } from '../domain/ledger.ts';
import { byUrgency } from '../domain/queue.ts';
import { modelAnswerOf, resultOf } from '../domain/result.ts';
import { MAX_REASON, decisionName, historyOf, isWaiting, problemsWith, type Decision } from '../domain/review.ts';
import { actionName, categoryName, documentName, variantName } from '../domain/words.ts';
import { go, href, type Route } from '../router.ts';
import type { ReviewStore } from '../reviews.ts';
import { ScopeSelect } from '../ui/scope.tsx';
import { Page } from '../ui/shell.tsx';
import { Hash, Icon, KV, Origin, Panel, Result, StatusTag, Tag } from '../ui/ui.tsx';

export function ResetReviews({ store }: { store: ReviewStore }) {
  const [asking, setAsking] = useState(false);
  if (!store.reviews.length) return <p className="small sec">No demo review is stored in this browser.</p>;
  return asking ? (
    <div className="row wrap" role="group" aria-label="Confirm reset">
      <span>Delete all {store.reviews.length} demo reviews in this browser?</span>
      <button type="button" className="btn primary" onClick={() => { store.clear(); setAsking(false); }}>Delete them</button>
      <button type="button" className="btn" onClick={() => setAsking(false)}>Keep them</button>
    </div>
  ) : (
    <button type="button" className="btn" onClick={() => setAsking(true)}>Reset demo reviews</button>
  );
}

/** One piece of evidence: the cited line or field, with the rest of the source on demand. */
function Evidence({ view, sourceId, place, quote, label }: { view: RunView; sourceId: string; place: string; quote: string | null; label: ReactNode }) {
  const [opened, setOpened] = useState(false);
  const isLine = !!lineRange(place);
  const target = resolve(view.item, { source_id: sourceId, lines: isLine ? place : null, field: isLine ? null : place, quote });
  if (!target.ok) return null;
  let shown: ReactNode;
  let about: string;
  let full: string[] = [];
  if (target.kind === 'document') {
    const lines = documentLines(target.document);
    full = lines;
    shown = lines.slice(target.from - 1, target.to).map((text, i) => {
      const at = quote ? text.indexOf(quote) : -1;
      return (
        <div key={i} className="ln sel">
          <i>{target.from + i}</i>
          <span>{at < 0 ? text : <>{text.slice(0, at)}<mark>{quote}</mark>{text.slice(at + quote!.length)}</>}</span>
        </div>
      );
    });
    about = `${documentName(target.document.document_type)}, written ${stamp(target.document.created_at, true)} UTC`;
  } else {
    const row: Record<string, unknown> = target.kind === 'record' ? target.record.row : (target.document as unknown as Record<string, unknown>);
    shown = <div className="ln sel"><i /><span>{target.field} = {String(row[target.field] ?? 'not recorded')}</span></div>;
    about = target.kind === 'record' ? target.record.kind : documentName(target.document.document_type);
    full = Object.entries(row).filter(([k]) => k !== 'tenant_id').map(([k, v]) => `${k} = ${String(v ?? 'not recorded')}`);
  }
  return (
    <div>
      <div className="row between wrap">
        <h3 className="row wrap" style={{ minWidth: 0 }}>{label}</h3>
        {opened ? <Tag kind="ok" icon="check">Source opened</Tag> : <Tag kind="open" icon="pending">Source not opened</Tag>}
      </div>
      <div className="doc" style={{ padding: '6px 0' }}>{shown}</div>
      <details onToggle={(e) => e.currentTarget.open && setOpened(true)}>
        <summary className="small">{about}, <span className="mono">{sourceId} {place}</span>. Show the whole source</summary>
        <div className="pre" style={{ marginTop: 6 }}>{full.join('\n')}</div>
      </details>
    </div>
  );
}

function Brief({ view }: { view: RunView }) {
  const { run, card, item } = view;
  const result = resultOf(run);
  const stopped = result.key === 'STOPPED';
  const model = modelAnswerOf(run);
  const entries = run.ledger?.entries ?? [];
  const ranked = [...entries]
    .filter((e) => e.evidence_refs.length)
    .sort((a, b) => Number(isDispute(b)) - Number(isDispute(a)) || Number(a.status === 'SATISFIED') - Number(b.status === 'SATISFIED'))
    .slice(0, 4);
  const claimRefs = run.result.claims.flatMap((c) => c.evidence_refs.map((ref) => ({ ref, claim: c.statement }))).slice(0, 4);
  return (
    <Panel
      title="What you are deciding on"
      end={<a href={href(['disputes', run.case_id], { run: run.run_id })}>Open full investigation</a>}
      foot="The evidence is shown before the form, and no option is selected in advance, so that the AI result is not confirmed by habit."
    >
      <div className={stopped ? 'note stop' : 'note warn'}>
        <Icon name={stopped ? 'halt' : 'person'} />
        <div>
          {stopped ? (
            <>
              <b>No recommendation: stopped by fail-safe.</b> {result.reason}.{' '}
              {model ? `The model had proposed “${actionName(model)}”, which was rejected.` : 'The model gave no answer.'}
            </>
          ) : (
            <>
              <b>{result.label}.</b> {result.reason}.{' '}
              {[...run.result.missing_evidence.map((m) => m.note), ...run.result.contradictions.map((c) => c.description)].join(' ')}
            </>
          )}
        </div>
      </div>

      <div className="grid" style={{ marginTop: 16 }}>
        {ranked.map((e) => {
          const need = card.required_evidence.find((r) => r.requirement_id === e.requirement_id);
          const ref = e.evidence_refs[0]!;
          return (
            <Evidence
              key={e.requirement_id}
              view={view}
              sourceId={ref.source_id}
              place={placeOf(ref)}
              quote={ref.quote}
              label={<><span className="mono nowrap">{e.requirement_id}</span> <StatusTag value={e.status} /> <span className="sec" style={{ fontWeight: 400 }}>{need?.description}</span></>}
            />
          );
        })}
        {!ranked.length
          ? claimRefs.map(({ ref, claim }, i) => (
              <Evidence key={i} view={view} sourceId={ref.source_id} place={placeOf(ref)} quote={ref.quote} label={<span style={{ fontWeight: 400 }}>{claim}</span>} />
            ))
          : null}
      </div>

      <h3 className="section-title">All documents of the case</h3>
      {!ranked.length && !claimRefs.length ? <p className="sec small">This run left no ledger and no validated claim, so read the documents themselves.</p> : null}
      {item.documents.map((d) => (
        <details key={d.evidence_id} className="disclosure">
          <summary>{documentName(d.document_type)} <span className="mono">{d.evidence_id}</span></summary>
          <div className="pre" style={{ marginTop: 6 }}>{d.content}</div>
        </details>
      ))}
      <h3 className="section-title">Suggested next step</h3>
      <p>{run.result.next_actions.join(' ')}</p>
    </Panel>
  );
}

function DecisionForm({ view, store }: { view: RunView; store: ReviewStore }) {
  const { run } = view;
  const stopped = resultOf(run).key === 'STOPPED';
  const [decision, setDecision] = useState<Decision | null>(null);
  const [reason, setReason] = useState('');
  const [reviewer, setReviewer] = useState('analyst-1');
  const [saved, setSaved] = useState(false);
  const problems = problemsWith({ decision, reason, reviewer });

  const save = () => {
    if (problems.length || !decision) return;
    store.add({
      run_id: run.run_id, case_id: run.case_id, packet_sha256: run.packet_sha256,
      decision, reason: reason.trim(), reviewer, reviewed_at: new Date().toISOString(), simulated: true,
    });
    setDecision(null);
    setReason('');
    setSaved(true);
  };
  const option = (value: Decision, title: string, text: string) => (
    <label className="opt">
      <input type="radio" name="decision" value={value} checked={decision === value} onChange={() => { setDecision(value); setSaved(false); }} />
      <span><b>{title}</b><br /><span className="small sec">{text}</span></span>
    </label>
  );

  return (
    <section className="panel" aria-labelledby="your-decision">
      <header><h2 id="your-decision">Your decision</h2><span className="end"><Origin mode="SIMULATED" /></span></header>
      <form className="body" onSubmit={(e) => { e.preventDefault(); save(); }}>
        <fieldset style={{ border: 0, margin: 0, padding: 0 }}>
          <legend className="sr">Decision</legend>
          {stopped
            ? option('CONFIRMED', 'Agree that a person must handle this', 'The run was stopped, so there is no recommendation to confirm. You take the case over.')
            : option('CONFIRMED', 'Confirm', 'You agree with the recommendation.')}
          {option('REJECTED', 'Reject', stopped ? 'The case should not go on as it is. Say why.' : 'The recommendation is wrong. Say why.')}
          {option('ESCALATED', 'Pass on', 'Somebody else has to decide.')}
        </fieldset>
        <div className="field mt">
          <label htmlFor="why">Reason</label>
          <textarea className="input" id="why" required maxLength={MAX_REASON} value={reason} onChange={(e) => { setReason(e.target.value); setSaved(false); }} placeholder="What in the evidence led to your decision?" />
        </div>
        <div className="field" style={{ marginTop: 12 }}>
          <label htmlFor="who">Reviewer alias</label>
          <input className="input" id="who" value={reviewer} maxLength={64} autoComplete="off" onChange={(e) => setReviewer(e.target.value)} />
          <p className="small sec" style={{ marginTop: 4 }}>Use a made-up name. There is no login.</p>
        </div>
        <div className="row mt wrap">
          <button type="submit" className="btn primary" disabled={problems.length > 0}>Save review</button>
          {problems.length ? <span className="small sec">{problems.join('. ')}.</span> : null}
        </div>
        <div role="status">
          {saved ? <p className="status-line"><Icon name="check" />Review saved in this browser. Nothing was sent.</p> : null}
        </div>
      </form>
      <footer><Icon name="info" small /> A demo note, kept in this browser only. It submits nothing to a bank or network, and no payment or refund is made.</footer>
    </section>
  );
}

export function Review({ data, route, store }: { data: Dataset; route: Route; store: ReviewStore }) {
  const linked = runById(data, route.path[1]);
  const scope = scopeFrom(data, linked ? `${linked.replayId}:${linked.run.variant_id}` : route.query.get('data'));
  const views = runsIn(data, scope).sort(byUrgency);
  const view = linked ?? views.find((v) => isWaiting(store.reviews, v.run.run_id, v.run.packet_sha256)) ?? views[0]!;
  const { run, item } = view;
  const d = item.dispute;
  const reviewed = views.filter((v) => historyOf(store.reviews, v.run.run_id, v.run.packet_sha256).length).length;
  const history = historyOf(store.reviews, run.run_id, run.packet_sha256);

  return (
    <Page title={`Review ${run.case_id}`} origin={view.origin} focusKey={`review/${run.run_id}`}>
      <div className="head">
        <div>
          <h1>Human review</h1>
          <p>{run.case_id}: {categoryName(d.category).toLowerCase()}, {money(d.disputed_amount_minor, d.currency)}. Customer: “{d.claim_text}”</p>
          {route.path[1] && !linked ? <p role="status" style={{ color: 'var(--warn)' }}>There is no run {route.path[1]}. Showing {run.run_id}.</p> : null}
        </div>
        <div className="controls">
          <span className="sec num">{reviewed} of {views.length} reviewed</span>
          <ScopeSelect data={data} current={scope.key} onChange={(key) => go(href(['review'], { data: key }))} />
        </div>
      </div>
      {!store.persistent ? <div className="note warn" role="status" style={{ marginBottom: 16 }}><span>This browser does not allow storage. Reviews are kept until the tab is closed.</span></div> : null}
      <div className="grid reviewgrid" style={{ gridTemplateColumns: '230px minmax(0,1fr) 340px', alignItems: 'start' }}>
        <section className="panel runs" aria-label="Disputes to review">
          <header><h2>Disputes</h2><span className="end small sec">{views.length}</span></header>
          <ul>
            {views.map((v) => {
              const last = historyOf(store.reviews, v.run.run_id, v.run.packet_sha256).at(-1);
              return (
                <li key={v.run.run_id}>
                  <a href={href(['review', v.run.run_id])} aria-current={v.run.run_id === run.run_id ? 'true' : undefined}>
                    <span className="row between"><span className="mono strong">{v.run.case_id}</span><span className="num">{money(v.item.dispute.disputed_amount_minor, v.item.dispute.currency)}</span></span>
                    <span className="small sec"><Result run={v.run} /></span>
                    {last ? <span className="small sec" style={{ display: 'block' }}>{decisionName(last.decision, resultOf(v.run).key === 'STOPPED')} by {last.reviewer}</span> : null}
                  </a>
                </li>
              );
            })}
          </ul>
        </section>
        <div className="grid">
          <Brief key={run.run_id} view={view} />
          <Panel title="Review history">
            {history.length ? (
              <ol>
                {[...history].reverse().map((r, i) => (
                  <li key={r.reviewed_at + i} className="disclosure">
                    <b>{decisionName(r.decision, resultOf(run).key === 'STOPPED')}</b> by <span className="mono">{r.reviewer}</span>{' '}
                    <span className="sec small">{stamp(r.reviewed_at, true)} UTC{i === 0 ? ', current' : ''}</span>
                    <p>{r.reason}</p>
                  </li>
                ))}
              </ol>
            ) : (
              <p className="sec">No review yet. Reviews are added to this list and never replace one another. The latest one counts.</p>
            )}
            <div style={{ marginTop: 12 }}><ResetReviews store={store} /></div>
          </Panel>
        </div>
        <div className="grid">
          <DecisionForm key={run.run_id} view={view} store={store} />
          <Panel title="This review applies to" foot="A review belongs to the run exactly as you saw it. A new run needs a new review.">
            <KV
              rows={[
                ['Run', <span className="mono">{run.run_id}</span>],
                ['Origin', <Origin mode={run.execution_origin} />],
                ['Variant', `${run.variant_id} ${variantName(run.variant_id)}`],
                ['Case packet', <Hash value={run.packet_sha256} />],
                ['Policy', `${view.card.policy_id} ${view.card.version}`],
              ]}
            />
          </Panel>
        </div>
      </div>
    </Page>
  );
}
