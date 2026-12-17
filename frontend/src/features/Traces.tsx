import { useRef, type KeyboardEvent, type ReactNode } from 'react';
import type { LedgerChange, Span, Status } from '../contract/types.ts';
import { runById, type Dataset, type RunView } from '../domain/data.ts';
import { count, duration, stamp } from '../domain/format.ts';
import { resultOf } from '../domain/result.ts';
import { durationOf, tokensOf } from '../domain/sourced.ts';
import { actionName, decidedBy, readable, reasonName, terminationName, toolErrorText, variantName } from '../domain/words.ts';
import { href, setQuery, type Route } from '../router.ts';
import { Page } from '../ui/shell.tsx';
import { Hash, Icon, KV, Missing, Origin, Panel, Result, StatusTag, Tag, statusName, type IconName } from '../ui/ui.tsx';

const KIND: Record<Span['kind'], [IconName, string]> = {
  RUN: ['flag', 'Run'],
  ASSESSMENT: ['code', 'Ledger update'],
  MODEL_CALL: ['model', 'Model call'],
  TOOL_CALL: ['tool', 'Tool call'],
  VALIDATION: ['check', 'Output checks'],
  DECISION: ['shield', 'Policy decision'],
};

function summary(span: Span): string {
  switch (span.kind) {
    case 'RUN': return terminationName(span.termination);
    case 'ASSESSMENT': return `${span.changes.length} requirements, by ${span.origin === 'LLM' ? 'the model' : 'records'}`;
    case 'MODEL_CALL': return `Turn ${span.turn}, attempt ${span.attempt}: ${span.outcome.toLowerCase()}`;
    case 'TOOL_CALL': return span.error ? readable(span.error) : span.returned_ids.join(', ') || 'Nothing returned';
    case 'VALIDATION': return span.issues[0] ?? 'Passed';
    case 'DECISION': return `Rules: ${actionName(span.action).toLowerCase()}. Model: ${span.model_action ? actionName(span.model_action).toLowerCase() : 'none'}`;
  }
}

const refused = (span: Span) => span.kind === 'TOOL_CALL' && !span.executed;

function pretty(text: string): string {
  try {
    return JSON.stringify(JSON.parse(text), null, 2);
  } catch {
    return text;
  }
}

function Changes({ changes }: { changes: LedgerChange[] }) {
  return (
    <table className="mt wrap-cells">
      <thead><tr><th>Requirement</th><th>Change</th><th>Sources</th></tr></thead>
      <tbody>
        {changes.map((c) => (
          <tr key={c.requirement_id}>
            <td className="mono">{c.requirement_id}</td>
            <td>
              {c.before ? <span className="small sec">{statusName(c.before as Status)} → </span> : null}
              <StatusTag value={c.after} />
            </td>
            <td className="mono">{c.source_ids.join(', ') || 'none'}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Detail({ view, span }: { view: RunView; span: Span }) {
  const real = view.origin === 'REAL_LLM';
  const [icon, name] = KIND[span.kind];
  const rows: [string, ReactNode][] = [
    ['Span', <span className="mono">{span.span_id}</span>],
    ['Step', span.sequence],
    ['Duration', real ? duration(span.duration_ms) : <Missing reason="Simulated timing measures a test adapter" />],
  ];
  let extra: ReactNode = null;
  if (span.kind === 'TOOL_CALL') {
    rows.push(
      ['Turn', span.turn],
      ['Executed', span.executed ? 'Yes' : 'No, refused before reading data'],
      ['Outcome', span.error ? <span className="mono">{span.error}</span> : 'Succeeded'],
      ['Returned', span.returned_ids.join(', ') || 'Nothing'],
      ['Result', <>{count(span.result_chars)} characters, <Hash value={span.result_sha256} /></>],
    );
    extra = (
      <>
        {span.error ? <div className={span.executed ? 'note mt' : 'note stop mt'}><Icon name={span.executed ? 'info' : 'halt'} /><span>{toolErrorText(span.error)}</span></div> : null}
        <h3 className="mt">Arguments</h3>
        <div className="pre" style={{ marginTop: 6 }}>{pretty(span.arguments)}</div>
        {real && span.tool === 'record_assessment' ? <p className="small sec" style={{ marginTop: 6 }}>Only the identifiers the model sent are published, not its own words.</p> : null}
      </>
    );
  } else if (span.kind === 'MODEL_CALL') {
    rows.push(
      ['Turn and attempt', `${span.turn}, ${span.attempt}`],
      ['Outcome', readable(span.outcome)],
      ['Tokens in / out', span.usage ? `${count(span.usage.input_tokens)} / ${count(span.usage.output_tokens)}` : <Missing reason="Not reported" />],
      ['Read from cache', span.usage ? count(span.usage.cache_read_tokens) : <Missing reason="Not reported" />],
      ['Model', <span className="mono">{span.reported_model ?? view.run.model_id}</span>],
    );
    if (span.error) extra = <div className="pre mt">{span.error}</div>;
  } else if (span.kind === 'VALIDATION') {
    extra = span.issues.length ? (
      <>
        <h3 className="mt">{span.issues.length} failed checks</h3>
        {span.issues.map((issue) => <div key={issue} className="pre" style={{ marginTop: 6 }}>{issue}</div>)}
      </>
    ) : <p className="mt">Every check passed.</p>;
  } else if (span.kind === 'ASSESSMENT') {
    rows.push(['Set by', span.origin === 'LLM' ? 'The model' : 'Records']);
    if (span.triggers.length) rows.push(['Triggers', span.triggers.map((t) => reasonName(t.code)).join(', ')]);
    extra = <Changes changes={span.changes} />;
  } else if (span.kind === 'DECISION') {
    rows.push(
      ['Rules gave', actionName(span.action)],
      ['Model said', span.model_action ? actionName(span.model_action) : 'No answer'],
      ['Decided by', decidedBy(span.origin)],
      ['Triggers', span.triggers.map((t) => reasonName(t.code)).join(', ') || 'None'],
      ['Unresolved', span.unresolved.join(', ') || 'Nothing'],
    );
    extra = <Changes changes={span.ledger} />;
  } else {
    rows.push(
      ['Trace', <span className="mono">{span.trace_id}</span>],
      ['Model', <span className="mono">{span.model_id}</span>],
      ['Ended by', terminationName(span.termination)],
      ['Decided by', decidedBy(span.decision_origin)],
      ['Started', `${stamp(span.started_at, true)} UTC`],
    );
  }
  return (
    <div>
      <div className="row between" style={{ marginBottom: 10 }}>
        <h3 className="row"><Icon name={icon} /><span className={span.kind === 'TOOL_CALL' ? 'mono' : ''}>{span.kind === 'TOOL_CALL' ? span.tool : name}</span></h3>
        {refused(span) ? <Tag kind="stop" icon="halt">Refused</Tag> : span.status === 'ERROR' ? <Tag kind="stop" icon="halt">Error</Tag> : <Tag kind="ok" icon="check">OK</Tag>}
      </div>
      <KV rows={rows} />
      {extra}
    </div>
  );
}

export function Traces({ data, route }: { data: Dataset; route: Route }) {
  const linked = runById(data, route.path[1]);
  const view =
    linked ??
    data.runs.find((v) => v.replayId === data.index.defaultReplay && resultOf(v.run).key === 'STOPPED') ??
    data.runs[0]!;
  const { run, trace } = view;
  const real = view.origin === 'REAL_LLM';
  const asked = Number(route.query.get('step') ?? NaN);
  const selected = trace.find((s) => s.sequence === asked) ?? trace.find((s) => s.sequence > 0 && s.status === 'ERROR') ?? trace[0]!;
  const depth = new Map<string, number>();
  for (const span of trace) depth.set(span.span_id, span.parent_span_id ? (depth.get(span.parent_span_id) ?? 0) + 1 : 0);
  const root = trace.find((s) => s.kind === 'RUN');
  const total = Math.max(1, ...trace.map((s) => s.start_offset_ms + s.duration_ms));
  const tokens = tokensOf(run);
  const time = durationOf(run);
  const list = useRef<HTMLDivElement>(null);
  const select = (sequence: number) => setQuery({ step: String(sequence) });

  const onKey = (event: KeyboardEvent) => {
    const step = event.key === 'ArrowDown' ? 1 : event.key === 'ArrowUp' ? -1 : 0;
    if (!step) return;
    event.preventDefault();
    const next = trace[trace.indexOf(selected) + step];
    if (!next) return;
    select(next.sequence);
    list.current?.querySelector<HTMLElement>(`[data-span="${next.sequence}"]`)?.focus();
  };

  return (
    <Page title={`Trace ${run.case_id}`} origin={view.origin} focusKey={`traces/${run.run_id}`}>
      <div className="head">
        <div>
          <h1>Execution traces</h1>
          <p>Every model call, tool call, check and decision of one run. Traces keep hashes and record IDs, never prompts or document text.</p>
          {route.path[1] && !linked ? <p role="status" style={{ color: 'var(--warn)' }}>There is no run {route.path[1]}. Showing {run.run_id}.</p> : null}
        </div>
        <label className="field-inline">
          <span>Run</span>
          <select className="select" value={run.run_id} onChange={(e) => { window.location.hash = href(['traces', e.target.value]); }}>
            {data.runs.map((v) => (
              <option key={v.run.run_id} value={v.run.run_id}>
                {v.run.case_id} · {v.run.variant_id} · {v.origin === 'SIMULATED' ? 'Simulated' : 'Real LLM'}
              </option>
            ))}
          </select>
        </label>
      </div>
      <dl className="panel facts" style={{ marginBottom: 16 }}>
        {(
          [
            ['Run', <span className="mono">{run.run_id}</span>],
            ['Dispute', <a className="mono" href={href(['disputes', run.case_id], { run: run.run_id })}>{run.case_id}</a>],
            ['Variant', `${run.variant_id} ${variantName(run.variant_id)}`],
            ['Ended by', root?.kind === 'RUN' ? terminationName(root.termination) : 'Unknown'],
            ['Result', <Result run={run} />],
            ['Tokens in / out', tokens.mode === 'NOT_AVAILABLE' ? <Missing reason={tokens.reason} /> : `${count(tokens.value.input)} / ${count(tokens.value.output)}`],
            ['Duration', time.mode === 'NOT_AVAILABLE' ? <Missing reason={time.reason} /> : duration(time.value)],
          ] as [string, ReactNode][]
        ).map(([label, value]) => (
          <div key={label}><dt>{label}</dt><dd>{value}</dd></div>
        ))}
      </dl>
      <div className="trace">
        <Panel title="Runs" end={String(data.runs.length)} flush className="runs">
          <div style={{ maxHeight: 520, overflowY: 'auto' }}>
            {(['REAL_LLM', 'SIMULATED'] as const).map((origin) => (
              <div key={origin}>
                <h3>{origin === 'REAL_LLM' ? 'Real LLM' : 'Simulated'}</h3>
                <ul>
                  {data.runs.filter((v) => v.origin === origin).map((v) => (
                    <li key={v.run.run_id}>
                      <a href={href(['traces', v.run.run_id])} aria-current={v.run.run_id === run.run_id ? 'true' : undefined}>
                        <span className="row between"><span className="mono strong">{v.run.case_id} {v.run.variant_id}</span><span className="small sec num">{v.trace.length} steps</span></span>
                        <span className="small sec"><Result run={v.run} /></span>
                      </a>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </Panel>
        <Panel
          title="Steps in order"
          end={`${trace.length} steps, ${trace.filter((s) => s.kind === 'MODEL_CALL').length} model calls, ${trace.filter((s) => s.kind === 'TOOL_CALL').length} tool calls`}
          flush
          foot={real ? 'Bars show measured start and duration within the run.' : 'Simulated runs are shown in order, without a time axis: their durations would measure a test adapter.'}
        >
          <div ref={list} role="group" aria-label="Steps. Arrow keys move between them." onKeyDown={onKey}>
            {trace.map((span) => {
              const error = span.status === 'ERROR';
              const on = span === selected;
              const [icon, name] = KIND[span.kind];
              return (
                <button
                  type="button"
                  key={span.span_id}
                  data-span={span.sequence}
                  className={`span${error ? ' err' : ''}${on ? ' on' : ''}${real ? ' timed' : ''}`}
                  aria-pressed={on}
                  onClick={() => select(span.sequence)}
                >
                  <span className="num sub">{span.sequence}</span>
                  <span className="what" style={{ paddingLeft: (depth.get(span.span_id) ?? 0) * 18 }}>
                    <Icon name={error ? 'halt' : icon} />
                    <span className="nowrap" style={{ fontWeight: 500 }}>{span.kind === 'TOOL_CALL' ? <span className="mono">{span.tool}</span> : name}</span>
                    <span className="d small" title={summary(span)}>{summary(span)}</span>
                  </span>
                  {real ? (
                    <span className="tl" aria-hidden="true">
                      <i style={{ left: `${(span.start_offset_ms / total) * 100}%`, width: `${(span.duration_ms / total) * 100}%` }} />
                    </span>
                  ) : null}
                  <span className="s">{real ? duration(span.duration_ms) : refused(span) ? 'Refused' : error ? 'Error' : 'OK'}</span>
                </button>
              );
            })}
          </div>
        </Panel>
        <Panel title="Step detail" end={<Origin mode={view.origin} />}>
          <div aria-live="polite"><Detail view={view} span={selected} /></div>
        </Panel>
      </div>
    </Page>
  );
}
