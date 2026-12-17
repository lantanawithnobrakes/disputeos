import { runsIn, scopeFrom, type Dataset } from '../domain/data.ts';
import { coverageOf } from '../domain/coverage.ts';
import { money, plural, timeLeft } from '../domain/format.ts';
import { overviewOf } from '../domain/overview.ts';
import { byUrgency } from '../domain/queue.ts';
import { isWaiting, type LocalReview } from '../domain/review.ts';
import { actionName, categoryName, variantName } from '../domain/words.ts';
import { href, type Route } from '../router.ts';
import { ScopeSelect } from '../ui/scope.tsx';
import { Page } from '../ui/shell.tsx';
import { ACTION_ICON, Icon, Origin, Panel, Tag, Unavailable } from '../ui/ui.tsx';

export function Overview({ data, route, reviews }: { data: Dataset; route: Route; reviews: LocalReview[] }) {
  const scope = scopeFrom(data, route.query.get('data'));
  const views = runsIn(data, scope);
  const sum = overviewOf(views);
  const waiting = views.filter((v) => isWaiting(reviews, v.run.run_id, v.run.packet_sha256)).length;
  const queue = (params: Record<string, string> = {}) => href(['disputes'], { data: scope.key, ...params });
  const real = data.evaluations.find((e) => e.data.execution_origin === 'REAL_LLM');
  const coverage = real && coverageOf(real.data);
  const top = Math.max(...Object.values(sum.results), 1);
  const resultFilter = { ESCALATE: 'escalated', PREPARE_DEFENSE: 'ready', RECOMMEND_ACCEPT: 'ready', STOPPED: 'stopped' };
  const urgent = [...views].sort(byUrgency).slice(0, 4);

  return (
    <Page title="Overview" origin={scope.origin} focusKey="overview">
      <div className="head">
        <div>
          <h1>Dispute operations overview</h1>
          <p>
            {plural(sum.disputes, 'synthetic dispute')}, analyzed by variant {scope.variant} {variantName(scope.variant)}.{' '}
            {waiting === sum.disputes ? 'All are waiting for a person, and nothing has been sent.' : `${waiting} waiting for a person; nothing has been sent.`}
          </p>
        </div>
        <ScopeSelect data={data} current={scope.key} />
      </div>

      <section className="panel tiles num" aria-label="Totals">
        <div>
          <h2 className="sec">Waiting for a person</h2>
          <a className="v" href={href(['review'], { data: scope.key })}>{waiting} <small>of {plural(sum.disputes, 'dispute')}</small></a>
          <p className="small sec">Every result needs a review</p>
        </div>
        <div>
          <h2 className="sec">Disputed value</h2>
          <a className="v" href={queue()}>{sum.totals[0] ? money(sum.totals[0].minor, sum.totals[0].currency) : 'None'}</a>
          <p className="small sec">
            {sum.totals.slice(1).map((t) => `plus ${money(t.minor, t.currency)}`).join(', ')}
            {sum.totals.length > 1 ? '. Currencies are not added up.' : 'One currency in this set'}
          </p>
        </div>
        <div>
          <h2 className="sec">Shortest response time</h2>
          {sum.shortest ? (
            <a className="v" href={href(['disputes', sum.shortest.run.case_id], { run: sum.shortest.run.run_id })}>
              {timeLeft(sum.shortest.item.snapshot_at, sum.shortest.item.dispute.response_due_at)}
            </a>
          ) : (
            <div className="v">Unknown</div>
          )}
          <p className="small sec">
            {sum.shortest ? `${sum.shortest.run.case_id}, measured at its snapshot. ` : ''}
            {sum.unknownDeadlines ? `${plural(sum.unknownDeadlines, 'deadline')} unknown.` : ''}
          </p>
        </div>
        <div>
          <h2 className="sec">Stopped by fail-safe</h2>
          <a className="v" href={queue({ result: 'stopped' })}>{sum.results.STOPPED}</a>
          <p className="small sec">The AI answer failed a check or never arrived</p>
        </div>
      </section>

      <div className="grid two mt" style={{ gridTemplateColumns: 'minmax(0,1.6fr) minmax(0,1fr)', alignItems: 'start' }}>
        <div className="grid">
          <Panel
            title="Where a control decided the outcome"
            end={`${sum.interventions.length} of ${plural(sum.disputes, 'dispute')}`}
            foot={
              scope.origin === 'SIMULATED'
                ? 'These cases were scripted to exercise each control. They show that a control works, not how often it is needed.'
                : 'From recorded real runs on synthetic cases. Too few runs to say how often a control is needed.'
            }
            flush
          >
            {sum.interventions.length ? (
              <table className="stack-cards">
                <thead><tr><th>Dispute</th><th>What happened</th><th>What the control did</th><th className="r">Amount</th></tr></thead>
                <tbody>
                  {sum.interventions.map(({ view, happened, control }) => (
                    <tr key={view.run.run_id}>
                      <td className="mono nowrap"><a href={href(['disputes', view.run.case_id], { run: view.run.run_id })}>{view.run.case_id}</a></td>
                      <td>{happened}</td>
                      <td data-label="Control">{control}</td>
                      <td className="r num nowrap" data-label="Amount">{money(view.item.dispute.disputed_amount_minor, view.item.dispute.currency)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <div className="body"><p className="sec">No control changed an outcome in these runs.</p></div>
            )}
          </Panel>

          <Panel title="Results of the analysis" foot="A fail-safe stop is a system failure that was contained. It is counted apart from escalations. Select a row to see the disputes.">
            <div className="bars">
              {(['ESCALATE', 'PREPARE_DEFENSE', 'RECOMMEND_ACCEPT', 'STOPPED'] as const).map((key) => (
                <a className="b" key={key} href={queue({ result: resultFilter[key] })}>
                  <span><Icon name={ACTION_ICON[key]!} small /> {key === 'STOPPED' ? 'Stopped by fail-safe' : actionName(key)}</span>
                  <span className="track" aria-hidden="true">
                    {sum.results[key] ? <span className={key === 'STOPPED' ? 'fill stop' : 'fill'} style={{ display: 'block', width: `${(sum.results[key] / top) * 100}%` }} /> : null}
                  </span>
                  <span className="num strong">{sum.results[key]}</span>
                </a>
              ))}
            </div>
          </Panel>

          <Panel title="Disputes by type" flush>
            <table>
              <thead><tr><th>Type</th><th className="r">Disputes</th></tr></thead>
              <tbody>
                {sum.categories.map((c) => (
                  <tr key={c.category}>
                    <td><a href={queue({ type: c.category })}>{categoryName(c.category)}</a></td>
                    <td className="r num">{c.n}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Panel>
        </div>

        <div className="grid">
          <Panel title="Model performance" end={<a href={href(['lab'])}>Evaluation lab</a>}>
            {real && coverage ? (
              <>
                <div className="row wrap">
                  <Origin mode="REAL_LLM" />
                  <span className="strong">{coverage.executed} of {coverage.planned} planned runs, {coverage.validated} validated answers</span>
                </div>
                <p className="sec" style={{ marginTop: 8 }}>
                  {real.data.metadata.model_id}, an open-weight model on {real.data.metadata.sources[0]?.platform?.split(',')[0] ?? 'free hardware'}.{' '}
                  {coverage.failed} executed {coverage.failed === 1 ? 'run was' : 'runs were'} stopped by the fail-safe. Automated checks
                  scored them; there is no formal semantic evaluation. This is a first observation on a tiny sample, not an accuracy figure.
                </p>
              </>
            ) : (
              <Unavailable title="Real model results">No verified real evaluation is loaded.</Unavailable>
            )}
          </Panel>
          <Panel title="Next deadlines" end={<a href={queue()}>All disputes</a>} flush>
            <table>
              <thead><tr><th>Dispute</th><th>Type</th><th className="r">Left at snapshot</th></tr></thead>
              <tbody>
                {urgent.map((v) => (
                  <tr key={v.run.run_id}>
                    <td className="mono nowrap"><a href={href(['disputes', v.run.case_id], { run: v.run.run_id })}>{v.run.case_id}</a></td>
                    <td>{categoryName(v.item.dispute.category)}</td>
                    <td className="r num nowrap">
                      {v.item.dispute.response_due_at ? timeLeft(v.item.snapshot_at, v.item.dispute.response_due_at) : <Tag kind="warn" icon="clock">Unknown</Tag>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Panel>
          <Panel title="Business impact" end={<a href={href(['impact'])}>Illustrative model</a>}>
            <div className="row wrap"><Origin mode="NOT_AVAILABLE" /><b>Handling time and savings</b></div>
            <p className="sec" style={{ marginTop: 6 }}>
              Nobody has measured how long an analyst takes with or without DisputeOS, so no measured figure is shown. The business
              impact model works only from assumptions you can edit.
            </p>
          </Panel>
        </div>
      </div>
    </Page>
  );
}
