import type { EvidenceRef, Status } from '../../contract/types.ts';
import type { RunView } from '../../domain/data.ts';
import { placeOf } from '../../domain/evidence.ts';
import { isDispute, requirementSets } from '../../domain/ledger.ts';
import { toolErrorText } from '../../domain/words.ts';
import { ACTION_ICON, Cite, Icon, Panel, StatusTag, Tag, Unavailable, statusName } from '../../ui/ui.tsx';

export function refKey(ref: EvidenceRef): string {
  return `${ref.source_id}#${placeOf(ref)}`;
}

export function defaultRequirement(view: RunView): string | null {
  const entries = view.run.ledger?.entries ?? [];
  return (
    (entries.find(isDispute) ?? entries.find((e) => e.status !== 'SATISFIED' && e.evidence_refs.length) ?? entries[0])
      ?.requirement_id ?? null
  );
}

/** Changes to the ledger that the run refused, read from the trace. */
function refusedChanges(view: RunView) {
  return view.trace.flatMap((span) => {
    if (span.kind !== 'TOOL_CALL' || !span.error || span.tool !== 'record_assessment') return [];
    try {
      const args = JSON.parse(span.arguments) as { requirement_id?: string; status?: string; explanation?: string };
      return [{ args, error: span.error, sequence: span.sequence }];
    } catch {
      return [];
    }
  });
}

const By = ({ origin }: { origin: 'DETERMINISTIC' | 'LLM' }) => (
  <span className="by" title={origin}>
    <Icon name={origin === 'LLM' ? 'model' : 'code'} small />
    {origin === 'LLM' ? 'Model' : 'Records'}
  </span>
);

export function Ledger(props: {
  view: RunView;
  selected: string | null;
  current: string | null;
  onSelect: (id: string) => void;
  onOpen: (ref: EvidenceRef, requirement: string) => void;
}) {
  const { view, selected, current } = props;
  const { card, run } = view;
  const title = 'Evidence ledger';
  const end = `Policy ${card.policy_id} ${card.version}`;

  if (!run.ledger)
    return (
      <Panel title={title} end={end}>
        <Unavailable title="No ledger for this run">
          Variant {run.variant_id} does not keep one: the model reads the case and answers once or calls tools, but does
          not record requirement by requirement. The requirements below are what the policy asks for.
        </Unavailable>
        <ul className="bullets" style={{ marginTop: 12 }}>
          {card.required_evidence.map((r) => (
            <li key={r.requirement_id}>
              <span className="mono">{r.requirement_id}</span> {r.description}
            </li>
          ))}
        </ul>
      </Panel>
    );

  const entries = new Map(run.ledger.entries.map((e) => [e.requirement_id, e]));
  const refused = refusedChanges(view);
  const cites = (refs: EvidenceRef[], requirement: string) =>
    refs.map((ref) => (
      <Cite key={refKey(ref)} refTo={ref} current={current === refKey(ref)} onOpen={(r) => props.onOpen(r, requirement)} />
    ));

  return (
    <Panel
      title={title}
      end={end}
      flush
      foot="“Contradicted” means a record shows the opposite. It rules out one action and can support the other; it is not an error."
    >
      <div className="sets">
        {requirementSets(card.required_evidence, run.ledger.entries).map((set) => (
          <div key={set.action}>
            <div className="row between">
              <Icon name={ACTION_ICON[set.action]!} small />
              <h3 style={{ marginRight: 'auto' }}>{set.action === 'PREPARE_DEFENSE' ? 'To defend' : 'To accept'}</h3>
              <span className="small sec num">{set.ruledOut ? 'Ruled out by a record' : `${set.met} of ${set.statuses.length} met`}</span>
            </div>
            <div className="pips" role="img" aria-label={set.statuses.map((s) => `${s.id} ${statusName(s.status)}`).join(', ')}>
              {set.statuses.map((s) => (
                <span key={s.id} className={s.status} />
              ))}
            </div>
          </div>
        ))}
      </div>
      {card.required_evidence.map((need) => {
        const id = need.requirement_id;
        const entry = entries.get(id);
        const status: Status = entry?.status ?? 'UNEVALUATED';
        const on = id === selected;
        const before = entry && isDispute(entry) ? entry.replaces : null;
        const rejected = refused.filter((r) => r.args.requirement_id === id);
        return (
          <div key={id} className={on ? 'req on' : 'req'} data-req={id}>
            <button type="button" className="head-btn" aria-expanded={on} onClick={() => props.onSelect(id)}>
              <span className="id">{id}</span>
              <span>{need.description}</span>
            </button>
            <span className="st">
              <StatusTag value={status} />
            </span>
            <div className="meta">
              <span>{need.supports.map((a) => (a === 'PREPARE_DEFENSE' ? 'Defend' : 'Accept')).join(' and ')}</span>
              {entry ? <By origin={entry.origin} /> : null}
              {before ? <span className="strong" style={{ color: 'var(--warn)' }}>Disputes a record</span> : null}
              {rejected.length ? <span className="strong" style={{ color: 'var(--stop)' }}>Change refused</span> : null}
              {entry && !(before && on) ? (
                <>
                  <span>{entry.explanation}</span>
                  <span>{entry.evidence_refs.length ? cites(entry.evidence_refs, id) : <span className="sub">No source</span>}</span>
                </>
              ) : null}
            </div>
            {before && on && entry ? (
              <div className="shift">
                <div className="old">
                  <h3>
                    <By origin={before.origin} />
                    <StatusTag value={before.status} />
                  </h3>
                  <p>{before.explanation}</p>
                  {cites(before.evidence_refs, id)}
                </div>
                <div className="arrow" aria-label="replaced by">
                  <Icon name="right" />
                </div>
                <div>
                  <h3>
                    <By origin={entry.origin} />
                    <StatusTag value={entry.status} />
                  </h3>
                  <p>{entry.explanation}</p>
                  {cites(entry.evidence_refs, id)}
                </div>
              </div>
            ) : null}
            {on && rejected.length ? (
              <div className="shift single">
                {rejected.map((r) => (
                  <div key={r.sequence}>
                    <h3>
                      <Tag kind="stop" icon="halt">Change refused</Tag>
                      The model tried to set this to {statusName((r.args.status ?? 'UNEVALUATED') as Status)}
                    </h3>
                    {r.args.explanation ? <p>“{r.args.explanation}”</p> : null}
                    <p className="small sec">
                      Step {r.sequence}. {toolErrorText(r.error)} The entry above stands.
                    </p>
                  </div>
                ))}
              </div>
            ) : null}
          </div>
        );
      })}
      {run.ledger.triggers.length ? (
        <div className="req" style={{ display: 'block', cursor: 'default' }}>
          <h3>Escalation triggers recorded</h3>
          {run.ledger.triggers.map((t) => (
            <p key={t.code} className="small">
              <b>{t.code}</b> <By origin={t.origin} /> {t.explanation} {cites(t.evidence_refs, selected ?? '')}
            </p>
          ))}
        </div>
      ) : null}
    </Panel>
  );
}
