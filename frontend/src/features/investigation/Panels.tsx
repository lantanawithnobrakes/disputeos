/** The verdict, what the model proposed against what was recorded, the policy, and provenance. */
import type { EvidenceRef, Span } from '../../contract/types.ts';
import { annotationFor } from '../../content/annotations.ts';
import type { RunView } from '../../domain/data.ts';
import { count, duration, stamp } from '../../domain/format.ts';
import { calledNoModel, modelAnswerOf, resultOf, rulesGave } from '../../domain/result.ts';
import { decisionName, isWaiting, historyOf, type LocalReview } from '../../domain/review.ts';
import { costOf, durationOf, tokensOf, type Sourced } from '../../domain/sourced.ts';
import { actionName, decidedBy, reasonName, terminationName, toolErrorText, variantName } from '../../domain/words.ts';
import { href } from '../../router.ts';
import { ACTION_ICON, Cite, Hash, Icon, KV, Missing, Origin, Panel, Tag } from '../../ui/ui.tsx';
import { refKey } from './Ledger.tsx';

export const terminationOf = (trace: Span[]): string => {
  const root = trace.find((s) => s.kind === 'RUN');
  return root?.kind === 'RUN' ? root.termination : 'UNKNOWN';
};

function headline(view: RunView): { title: string; text: string; tone: string } {
  const { run, trace } = view;
  const result = resultOf(run);
  const model = modelAnswerOf(run);
  const rules = rulesGave(run);
  const note = annotationFor(run.run_id)?.headline;

  if (result.key === 'STOPPED') {
    const end = terminationOf(trace);
    const why =
      model && rules && model !== rules
        ? 'the model’s answer contradicts the evidence'
        : end === 'INVALID_ANSWER'
          ? 'the answer did not pass the checks'
          : end === 'REFUSED_CALL_LIMIT'
            ? 'the agent kept making calls that were refused'
            : `the run ended early (${terminationName(end).toLowerCase()})`;
    const text =
      model && rules && model !== rules
        ? `The model answered “${actionName(model)}”. The ledger gives “${actionName(rules)}”. Neither is used when they differ, so a person decides.`
        : model
          ? `The model proposed “${actionName(model)}”, but its answer failed a check, so it is not used and a person decides.`
          : 'The run ended before the model gave an answer. There is no recommendation, and a person decides.';
    return { title: `Stopped by fail-safe: ${why}`, text, tone: 'stopped' };
  }

  const facts = [
    ...run.result.missing_evidence.map((m) => m.note),
    ...run.result.contradictions.map((c) => c.description),
    ...(run.decision?.triggers ?? []).map((t) => t.explanation),
  ];
  if (run.decision_source === 'SAFETY_GATE')
    return {
      title: note ?? `Escalate to a person: ${result.reason.toLowerCase()}`,
      text: `Code stopped the analysis before ${calledNoModel(run) ? 'any model was called' : 'the model answered'}. ${[...new Set(facts)].join(' ')}`,
      tone: '',
    };
  const text = [...new Set(facts)].join(' ') || run.result.claims.map((c) => c.statement).slice(0, 2).join(' ');
  const title =
    note ??
    (run.result.reason_codes.length
      ? `${result.label}: ${result.reason.toLowerCase()}`
      : run.ledger
        ? `${result.label}: the policy requirements for it are met`
        : `${result.label}, proposed by the model and passed the checks`);
  return { title, text, tone: result.key === 'ESCALATE' ? '' : 'go' };
}

export function Verdict({ view, reviews }: { view: RunView; reviews: LocalReview[] }) {
  const { run } = view;
  const { title, text, tone } = headline(view);
  const result = resultOf(run);
  const history = historyOf(reviews, run.run_id, run.packet_sha256);
  const last = history.at(-1);
  const waiting = isWaiting(reviews, run.run_id, run.packet_sha256);
  const checks = { PASSED: 'Passed', FAILED: 'Failed', NOT_RUN: 'Not run' }[run.result.validation_status];
  return (
    <section className={`panel verdict mt ${tone}`} aria-label="Result of this run">
      <div className="call">
        <h2 className="row">
          <Icon name={ACTION_ICON[result.key]!} />
          <span>{title}</span>
        </h2>
        <p>{text}</p>
        <div className="who">
          <span>{result.key === 'STOPPED' ? 'Cause' : 'Reason'} <b>{result.reason}</b></span>
          <span>Decided by <b>{decidedBy(run.decision_origin)}</b></span>
          <span>Output checks <b style={checks === 'Failed' ? { color: 'var(--stop)' } : undefined}>{checks}</b></span>
          <span>Run <b className="mono">{run.run_id}</b> <Origin mode={run.execution_origin} /></span>
        </div>
      </div>
      <div className="act">
        <div>
          <h3 className="state">
            <Icon name="review" small />
            {!last ? 'Waiting for a person' : waiting ? 'Passed on, still waiting' : `${decisionName(last.decision, result.key === 'STOPPED')}, in this browser`}
          </h3>
          <p className="small sec">
            {result.key === 'STOPPED'
              ? 'This is a system stop, not a recommendation to escalate. There is no AI answer to confirm.'
              : 'A recommendation is a draft. Nothing is sent and no money moves.'}
          </p>
        </div>
        <a className="btn primary" href={href(['review', run.run_id])}>
          {last ? 'Open review' : result.key === 'STOPPED' ? 'Review manually' : 'Start review'}
        </a>
      </div>
    </section>
  );
}

/** Raw proposal, rules, recorded result: who said what. */
export function Answer({ view, current, onOpen }: { view: RunView; current: string | null; onOpen: (ref: EvidenceRef) => void }) {
  const { run, trace } = view;
  const result = resultOf(run);
  const model = modelAnswerOf(run);
  const rules = rulesGave(run);
  const refused = trace.flatMap((s) => (s.kind === 'TOOL_CALL' && s.error ? [s] : []));
  const cite = (ref: EvidenceRef) => <Cite key={refKey(ref)} refTo={ref} current={current === refKey(ref)} onOpen={onOpen} />;
  return (
    <Panel
      title="Proposal, rules and result"
      end={<a href={href(['traces', run.run_id])}>Open trace</a>}
      foot="Checks confirm that each cited source exists and holds the quote. They do not prove that the source supports the statement."
    >
      <div className="answer">
        <div>
          <h3 className="sub" style={{ fontWeight: 500 }}>Model proposed</h3>
          <div className="strong">{model ? actionName(model) : calledNoModel(run) ? 'No model was called' : run.raw_output || run.raw_output_withheld ? 'No readable action' : 'No answer'}</div>
          <span className="small sec">{model ? 'Raw proposal, before checks' : run.raw_output ? 'See the raw output' : run.raw_output_withheld ? 'The answer is not published' : 'No final answer exists'}</span>
        </div>
        <div>
          <h3 className="sub" style={{ fontWeight: 500 }}>Rules over the ledger gave</h3>
          <div className="strong">{rules ? actionName(rules) : 'Not recorded'}</div>
          <span className="small sec">{rules ? 'Policy rules in code' : run.variant_id === 'C' ? 'The run ended before this step' : `Variant ${run.variant_id} has no rule step`}</span>
        </div>
        <div className={result.key === 'STOPPED' ? 'final stopped' : 'final'}>
          <h3 className="sub" style={{ fontWeight: 500 }}>Recorded result</h3>
          <div className="strong">{result.key === 'STOPPED' ? 'Stopped, no recommendation' : result.label}</div>
          <span className="small sec">{result.key === 'STOPPED' ? 'Fail-safe' : run.result.validation_status === 'PASSED' ? 'Validated' : 'Set by code'}</span>
        </div>
      </div>

      {run.issues.length ? (
        <>
          <h3 className="section-title">Failed checks ({run.issues.length})</h3>
          <div className="pre">{run.issues.slice(0, 4).join('\n')}{run.issues.length > 4 ? `\n… and ${run.issues.length - 4} more` : ''}</div>
          {run.issues.length > 4 ? (
            <details><summary>Show all {run.issues.length}</summary><div className="pre">{run.issues.join('\n')}</div></details>
          ) : null}
        </>
      ) : null}
      {refused.length ? (
        <>
          <h3 className="section-title">Refused or failed tool calls ({refused.length})</h3>
          <ul className="bullets">
            {refused.map((s) => (
              <li key={s.span_id}>
                <a href={href(['traces', run.run_id], { step: String(s.sequence) })}>Step {s.sequence}</a>{' '}
                <span className="mono">{s.tool}</span>: {toolErrorText(s.error!)}
              </li>
            ))}
          </ul>
        </>
      ) : null}

      {run.result.claims.length ? (
        <>
          <h3 className="section-title">Claims of the validated result</h3>
          {run.result.claims.map((claim) => (
            <p key={claim.statement}>{claim.statement} {claim.evidence_refs.map(cite)}</p>
          ))}
        </>
      ) : null}
      {run.result.contradictions.length ? (
        <>
          <h3 className="section-title">Contradictions</h3>
          {run.result.contradictions.map((c) => (
            <p key={c.description}>{c.description} {c.evidence_refs.map(cite)}</p>
          ))}
        </>
      ) : null}
      <h3 className="section-title">Suggested next step</h3>
      {run.result.next_actions.map((a) => <p key={a}>{a}</p>)}
      <h3 className="section-title">Draft response</h3>
      {run.result.draft_response ? (
        <>
          <p>{run.result.draft_response}</p>
          <p className="small sec">A draft only. This application sends nothing.</p>
        </>
      ) : (
        <p className="sec">None. A stopped or escalated case never carries a draft.</p>
      )}
      {run.raw_output_withheld ? (
        <p className="small sec section-title">
          The model’s raw answer is not published. The action it proposed and the failed checks are shown above.
        </p>
      ) : null}
      {run.raw_output ? (
        <details className="section-title">
          <summary>Raw model output, unchecked text</summary>
          <div className="pre">{run.raw_output}</div>
        </details>
      ) : null}
    </Panel>
  );
}

export function Policy({ view }: { view: RunView }) {
  const { card, run } = view;
  return (
    <Panel
      title="Policy"
      end={`${card.label} ${card.version}`}
      foot={
        <>
          {card.source_note} <a href={card.source_url} rel="noreferrer noopener" target="_blank">Background source</a>, read {card.access_date}.
        </>
      }
    >
      <p>{card.rule_text}</p>
      <h3 className="section-title">Order of the rules</h3>
      <p className="sec">{card.precedence}</p>
      {run.decision ? (
        <>
          <h3 className="section-title">What this run’s decision step recorded</h3>
          <KV
            rows={[
              ['Action', actionName(run.decision.action)],
              ['Triggers', run.decision.triggers.map((t) => reasonName(t.code)).join(', ') || 'None'],
              ['Missing', run.decision.missing.join(', ') || 'Nothing'],
              ['Unresolved', run.decision.unresolved.join(', ') || 'Nothing'],
            ]}
          />
        </>
      ) : (
        <p className="sec section-title">This run recorded no rule decision.</p>
      )}
    </Panel>
  );
}

const figure = <T,>(value: Sourced<T>, show: (v: T) => string) =>
  value.mode === 'NOT_AVAILABLE' ? <Missing reason={value.reason} /> : <span className="num">{show(value.value)}</span>;

const why = <T,>(value: Sourced<T>) => (value.mode === 'NOT_AVAILABLE' ? <div className="small sec">{value.reason}</div> : null);

export function Provenance({ view }: { view: RunView }) {
  const { run, trace } = view;
  const tokens = tokensOf(run);
  const time = durationOf(run);
  const cost = costOf(run);
  const runtime = run.local_runtime;
  return (
    <Panel title="Execution provenance" end={<a href={href(['traces', run.run_id])}>Open trace</a>}>
      <KV
        rows={[
          ['Origin', <Origin mode={run.execution_origin} />],
          ['Model', <><span className="mono">{run.model_id}</span>{run.execution_origin === 'SIMULATED' ? <div className="small sec">A hand-written script, not a language model</div> : null}</>],
          ...(runtime
            ? ([['Runtime', `${run.provider} ${runtime.server_version}, ${runtime.quantization}, ${count(runtime.context_tokens)} tokens of context`]] as [string, string][])
            : []),
          ['Variant', `${run.variant_id} ${variantName(run.variant_id)}, version ${run.variant_version}`],
          ['Ended by', <Tag kind="open" icon="flag">{terminationName(terminationOf(trace))}</Tag>],
          ['Prompt', <>{run.prompt_version} · <Hash value={run.prompt_sha256} /></>],
          ['Case packet', <Hash value={run.packet_sha256} />],
          ['Configuration', <Hash value={run.config_sha256} />],
          ['Model calls', String(run.attempts.length)],
          ['Tokens in / out', <>{figure(tokens, (t) => `${count(t.input)} / ${count(t.output)}`)}{why(tokens)}</>],
          ['Cost', <>{figure(cost, (c) => `$${(c / 1e6).toFixed(4)}`)}{why(cost)}</>],
          ['Duration', <>{figure(time, duration)}{why(time)}</>],
          ['Recorded', `${stamp(run.started_at, true)} UTC, record ${run.record_version}`],
          ['Dataset', run.dataset],
        ]}
      />
    </Panel>
  );
}
