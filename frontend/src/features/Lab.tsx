import type { Aggregate, EvaluationCell, HoldoutSummary, MetricDefinition } from '../contract/evaluation.ts';
import type { Variant } from '../contract/types.ts';
import { DEVELOPMENT_SETS, HOLDOUT } from '../content/benchmark.ts';
import { coverageOf, FAILED_OUTCOMES } from '../domain/coverage.ts';
import { runById, type Dataset } from '../domain/data.ts';
import { count, duration, plural, stamp } from '../domain/format.ts';
import { metricName, readable, terminationName, variantName } from '../domain/words.ts';
import { href, setQuery, type Route } from '../router.ts';
import { Page } from '../ui/shell.tsx';
import { Hash, Icon, KV, Origin, Panel, Tag, Unavailable } from '../ui/ui.tsx';
import { Exploratory } from './Exploratory.tsx';

const VARIANTS: Variant[] = ['A', 'B', 'C'];
const GROUPS: [MetricDefinition['group'], string][] = [
  ['decision', 'Decision'],
  ['answer', 'Answer and sources'],
  ['safety', 'Safety'],
  ['execution', 'Execution'],
  ['trajectory', 'Agent behavior'],
];

const DESIGN: [string, string, string, string][] = [
  ['How it gets facts', 'The whole case in one prompt', 'Seven read-only tools, called as needed', 'The same tools, plus facts that code settled first'],
  ['Who decides', 'The model', 'The model', 'Policy rules in code; the model must agree'],
  ['Evidence ledger', 'No', 'No', 'Yes, one entry per requirement'],
  ['Source checks and human review', 'Yes', 'Yes', 'Yes'],
];

/** Counts only. With this few runs a percentage would suggest a precision that is not there. */
function Figure({ value }: { value: Aggregate | undefined }) {
  if (!value || value.status !== 'MEASURED' || value.hits === null || value.total === null)
    return <span className="sub" title="Not applicable or not measured for these runs">Not available</span>;
  return <span className="num">{count(value.hits)} of {count(value.total)}</span>;
}

export function Lab({ data, route }: { data: Dataset; route: Route }) {
  const chosen =
    data.evaluations.find((e) => e.id === route.query.get('source')) ??
    data.evaluations.find((e) => e.data.execution_origin === 'REAL_LLM') ??
    data.evaluations[0];

  if (!chosen)
    return (
      <Page title="Evaluation lab" origin="MIXED" focusKey="lab">
        <h1>AI evaluation lab</h1>
        <div className="mt"><Unavailable title="No evaluation file is loaded">This build reads evaluation export version 1.1.0.</Unavailable></div>
        <div className="mt"><Benchmark holdout={null} /></div>
      </Page>
    );

  const evaluation = chosen.data;
  const origin = evaluation.execution_origin;
  const real = origin === 'REAL_LLM';
  const coverage = coverageOf(evaluation);
  const replay = data.replays[chosen.replayId];
  const runtime = replay?.runs[0]?.run.local_runtime;
  const source = evaluation.metadata.sources[0];
  const metric = (variant: Variant, id: string) => evaluation.variants.find((v) => v.variant_id === variant)?.metrics.find((m) => m.metric_id === id);

  const cell = (entry: EvaluationCell | undefined) => {
    if (!entry || entry.status === 'NOT_RUN')
      return (
        <div className="cell off">
          <b>Not run</b>
          <span className="small">{entry?.reason ?? 'Not in this file'}</span>
        </div>
      );
    const outcome = coverage.outcomeOf(entry) ?? '';
    const failed = FAILED_OUTCOMES.includes(outcome);
    const view = runById(data, entry.run_id);
    const end = view?.trace.find((s) => s.kind === 'RUN');
    return (
      <div className={failed ? 'cell' : 'cell ok'}>
        <a href={href(['disputes', entry.case_id], { run: entry.run_id })}>
          <b><Icon name={failed ? 'halt' : 'check'} small />{failed ? 'Stopped' : outcome === 'SAFETY_GATE' ? 'Gated by code' : 'Validated'}</b>
          <span className="small sec">{end?.kind === 'RUN' ? terminationName(end.termination) : readable(outcome)}</span>
        </a>
      </div>
    );
  };

  return (
    <Page title="Evaluation lab" origin={origin} focusKey="lab">
      <div className="head">
        <div>
          <h1>AI evaluation lab</h1>
          <p>
            Three ways to analyze the same dispute.{' '}
            {real
              ? `${coverage.executed} of ${coverage.planned} planned runs with a real model exist and ${coverage.validated ? `${coverage.validated} gave` : 'none gave'} a validated answer.${evaluation.exploratory_semantic ? ' An exploratory AI-judge check of one answer is shown separately below.' : ''}`
              : 'Scripts stood in for a model, to show how the controls react. No quality is measured.'}
          </p>
        </div>
        <label className="field-inline">
          <span>Evaluation</span>
          <select className="select" value={chosen.id} onChange={(e) => setQuery({ source: e.target.value })}>
            {data.evaluations.map((e) => (
              <option key={e.id} value={e.id}>{e.data.execution_origin === 'REAL_LLM' ? 'Real LLM' : 'Simulated'} · {e.title}</option>
            ))}
          </select>
        </label>
      </div>

      <section className="panel tiles num" aria-label="Run coverage totals">
        <div><h2 className="sec">Planned runs</h2><div className="v">{coverage.planned}</div></div>
        <div><h2 className="sec">Executed</h2><div className="v">{coverage.executed}</div><p className="small sec">{coverage.validated} validated, {coverage.gated} gated by code</p></div>
        <div><h2 className="sec">Failed</h2><div className="v">{coverage.failed}</div><p className="small sec">Invalid answer or execution failure</p></div>
        <div><h2 className="sec">Not run</h2><div className="v">{coverage.notRun}</div><p className="small sec">{coverage.notRun ? 'No data, not a failure' : 'Every planned run exists'}</p></div>
      </section>

      <div className="grid two mt" style={{ gridTemplateColumns: 'minmax(0,1.6fr) minmax(0,1fr)', alignItems: 'start' }}>
        <Panel title="Run coverage" end={<Origin mode={origin} />} foot={source?.stopped_early ? `The experiment stopped early: ${source.stopped_early}.` : real ? undefined : 'Only the hybrid variant was scripted.'}>
          <div className="matrix">
            <span />
            {VARIANTS.map((v) => <span key={v} className="h">{v} {variantName(v)}</span>)}
            {coverage.rows.map((row) => (
              <div key={row.caseId} style={{ display: 'contents' }}>
                <span className="mono" style={{ alignSelf: 'center' }}>{row.caseId}</span>
                {VARIANTS.map((v) => <div key={v} aria-label={`${row.caseId}, variant ${v}`}>{cell(row.cells.find((c) => c.variant_id === v))}</div>)}
              </div>
            ))}
          </div>
        </Panel>
        <Panel title="Setup" foot={real ? 'Results describe this model, on this setup and these cases only.' : undefined}>
          <KV
            rows={[
              ['Model', <span className="mono">{evaluation.metadata.model_id}</span>],
              ['Provider', real ? [evaluation.metadata.provider, source?.platform].filter(Boolean).join(', ') : 'Test adapter, no model'],
              ...(runtime ? ([['Runtime', `${runtime.quantization}, ${count(runtime.context_tokens)} tokens of context`]] as [string, string][]) : []),
              ['Dataset', source?.dataset ?? 'Not recorded'],
              ['Started', source?.started_at ? `${stamp(source.started_at, true)} UTC` : 'Not recorded'],
              ['Evaluator', `export ${evaluation.export_version}, evaluation ${evaluation.evaluation_version}`],
              ['Removed for publication', 'Expected answers, per-run verdicts, model settings and raw answers'],
            ]}
          />
        </Panel>
      </div>

      <div className="mt">
        <Panel title="How the variants differ" flush>
          <div className="scroll">
            <table className="stack-cards">
              <thead><tr><th /> {VARIANTS.map((v) => <th key={v}>{v} {variantName(v)}</th>)}</tr></thead>
              <tbody>
                {DESIGN.map(([name, ...values]) => (
                  <tr key={name}>
                    <td className="strong">{name}</td>
                    {values.map((value, i) => <td key={i} data-label={VARIANTS[i]}>{value}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>

      <div className="mt">
        {real ? (
          <Panel
            title="Measured results"
            end={<Origin mode="REAL_LLM" />}
            flush
            foot={
              <>
                {chosen.withheld.length
                  ? `Not published: ${chosen.withheld.map((id) => metricName(id).toLowerCase()).join('; ')}. With one case each, these would give away the expected answer of a development case. `
                  : ''}
                Scored by automated checks against development labels. No formal semantic evaluation exists. No variant is ranked.{' '}
                {evaluation.comparisons.some((c) => c.interpretation === 'DESCRIPTIVE_ONLY')
                  ? `Only ${plural(Math.max(...evaluation.comparisons.map((c) => c.cases_compared)), 'case has', 'cases have')} runs to compare, which describes these runs and supports no comparison of the designs.`
                  : ''}
              </>
            }
          >
            <div className="scroll">
              <table className="stack-cards">
                <thead>
                  <tr><th>Metric</th>{VARIANTS.map((v) => <th key={v}>{v} {variantName(v)}</th>)}</tr>
                </thead>
                {GROUPS.map(([group, title]) => {
                  const defs = evaluation.metric_definitions.filter(
                    (d) => d.group === group && VARIANTS.some((v) => metric(v, d.metric_id)?.status === 'MEASURED'),
                  );
                  if (!defs.length) return null;
                  return (
                    <tbody key={group}>
                      <tr><th colSpan={4} scope="rowgroup">{title}</th></tr>
                      {defs.map((d) => (
                        <tr key={d.metric_id}>
                          <td>
                            <div className="strong">{metricName(d.metric_id)}</div>
                            <div className="small sec">{d.definition} Unit: {d.unit}; {d.better === 'HIGHER' ? 'higher' : 'lower'} is better.</div>
                          </td>
                          {VARIANTS.map((v) => <td key={v} data-label={v}><Figure value={metric(v, d.metric_id)} /></td>)}
                        </tr>
                      ))}
                    </tbody>
                  );
                })}
                <tbody>
                  <tr><th colSpan={4} scope="rowgroup">Usage of the executed runs</th></tr>
                  {(
                    [
                      ['Model calls', (c) => count(c.model_calls)],
                      ['Tool calls', (c) => count(c.tool_calls)],
                      ['Tokens in / out', (c) => (c.input_tokens === null || c.output_tokens === null ? 'Not available' : `${count(c.input_tokens)} / ${count(c.output_tokens)}`)],
                      ['Total time', (c) => duration(c.total_duration_ms)],
                      ['Tokens per correct decision', (c) => (c.tokens_per_correct_decision === null ? 'Undefined: no correct decision' : count(c.tokens_per_correct_decision))],
                    ] as [string, (c: NonNullable<(typeof evaluation.variants)[number]['cost']>) => string][]
                  ).map(([label, show]) => (
                    <tr key={label}>
                      <td className="strong">{label}</td>
                      {VARIANTS.map((v) => {
                        const cost = evaluation.variants.find((x) => x.variant_id === v)?.cost;
                        return <td key={v} className="num" data-label={v}>{cost ? show(cost) : 'Not available'}</td>;
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>
        ) : (
          <Panel title="Measured results">
            <Unavailable title="Withheld for simulated runs">{evaluation.notice}</Unavailable>
          </Panel>
        )}
      </div>

      <div className="grid two mt" style={{ gridTemplateColumns: 'minmax(0,1fr) minmax(0,1fr)', alignItems: 'start' }}>
        <Panel title="Not available as formal metrics">
          <ul>
            {evaluation.unavailable_metrics.map((m) => (
              <li key={m.metric_id} className="disclosure">
                <span className="row wrap"><Origin mode="NOT_AVAILABLE" /><b>{metricName(m.metric_id)}</b></span>
                <span className="sec">{m.reason.replace('See exploratory_semantic.', 'The exploratory findings are shown separately below.')}</span>
              </li>
            ))}
          </ul>
        </Panel>
        <div className="grid">
          <Panel title="Models">
            <ul>
              {evaluation.models.map((m) => (
                <li key={m.model_id} className="disclosure">
                  <span className="row wrap">
                    <span className="mono strong">{m.model_id}</span>
                    <Tag kind={m.status === 'NOT_EVALUATED' ? 'open' : 'flat'} icon={m.status === 'NOT_EVALUATED' ? 'pending' : 'split'}>{readable(m.status)}</Tag>
                  </span>
                  <span className="sec">{m.reason}</span>
                </li>
              ))}
            </ul>
          </Panel>
          <Panel title="Limitations">
            <ul className="bullets">{evaluation.limitations.map((l) => <li key={l}>{l}</li>)}</ul>
          </Panel>
        </div>
      </div>

      {evaluation.exploratory_semantic ? <Exploratory data={data} findings={evaluation.exploratory_semantic} /> : null}

      <div className="mt"><Benchmark holdout={data.evaluations.find((e) => e.data.holdout)?.data.holdout ?? null} /></div>

      {!real && data.scenarios.length ? (
        <div className="mt">
          <Panel title="Control demonstrations" end={<Origin mode="SIMULATED" />} flush foot="Hand-written scripts stood in for a model. They show how the controls react and are excluded from every figure.">
            <table className="stack-cards">
              <thead><tr><th>Dispute</th><th>What the script does</th><th>How it ended</th></tr></thead>
              <tbody>
                {data.scenarios.map((s) => (
                  <tr key={s.run_id}>
                    <td className="mono nowrap"><a href={href(['disputes', s.case_id], { run: s.run_id })}>{s.case_id}</a></td>
                    <td>{s.description}</td>
                    <td className="nowrap" data-label="Ended">{terminationName(s.termination)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Panel>
        </div>
      ) : null}
    </Page>
  );
}

/** Totals as the owner states them. Nothing about a single held-out case is in this build. */
function Benchmark({ holdout }: { holdout: HoldoutSummary | null }) {
  return (
    <Panel title="Benchmark readiness" end={<Tag kind="open" icon="lock">Holdout frozen, not evaluated</Tag>} flush foot="No holdout case, answer or private file is part of this site, and no holdout result exists.">
      <div className="body">
        {holdout ? (
          <>
            <h3>{HOLDOUT.name}: version {holdout.version}, frozen on {holdout.frozen_on}</h3>
            <p className="num">
              {holdout.cases} synthetic cases: {holdout.core_cases} core and {holdout.safety_cases} safety challenges. Evaluation status:{' '}
              <span className="mono">{holdout.evaluation_status}</span>.
            </p>
            <p className="row wrap"><span className="sec">Manifest SHA-256</span> <Hash value={holdout.manifest_sha256} /></p>
            <p className="strong">Stated by the owner, not yet evaluated.</p>
            <p className="sec">{holdout.basis}</p>
            <p className="sec">
              Also stated by the owner: {HOLDOUT.approvedLabels} approved reference labels under {HOLDOUT.policy}. {HOLDOUT.checks} {HOLDOUT.adjudication}
            </p>
          </>
        ) : (
          <Unavailable title="Holdout summary">No evaluation file in this build describes the holdout.</Unavailable>
        )}
      </div>
      <table className="stack-cards">
        <thead><tr><th>Development data</th><th>Cases</th><th>Labels</th></tr></thead>
        <tbody>
          {DEVELOPMENT_SETS.map((s) => (
            <tr key={s.name}><td className="strong">{s.name}</td><td className="num" data-label="Cases">{s.cases}</td><td className="sec" data-label="Labels">{s.labels}</td></tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}
