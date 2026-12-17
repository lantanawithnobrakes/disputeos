import { runsIn, scopeFrom, type Dataset } from '../domain/data.ts';
import { money, stamp, timeLeft } from '../domain/format.ts';
import { RESULT_FILTERS, filterQueue, type ResultFilter } from '../domain/queue.ts';
import { resultOf } from '../domain/result.ts';
import { decisionName, historyOf, type LocalReview } from '../domain/review.ts';
import { categoryName, decidedBy } from '../domain/words.ts';
import { go, href, setQuery, type Route } from '../router.ts';
import { ScopeSelect } from '../ui/scope.tsx';
import { Page } from '../ui/shell.tsx';
import { Result, Tag, arrowKeys } from '../ui/ui.tsx';

const FILTER_NAME: Record<ResultFilter, string> = {
  all: 'All',
  escalated: 'Escalated',
  ready: 'Recommendation ready',
  stopped: 'Stopped by fail-safe',
};

export function Disputes({ data, route, reviews }: { data: Dataset; route: Route; reviews: LocalReview[] }) {
  const scope = scopeFrom(data, route.query.get('data'));
  const requested = route.query.get('result') as ResultFilter;
  const filters = {
    result: RESULT_FILTERS.includes(requested) ? requested : ('all' as ResultFilter),
    type: route.query.get('type') ?? 'all',
    q: route.query.get('q') ?? '',
  };
  const views = runsIn(data, scope);
  const { rows, counts } = filterQueue(views, filters);
  const types = [...new Set(views.map((v) => v.item.dispute.category))];
  const filtered = filters.result !== 'all' || filters.type !== 'all' || filters.q !== '';
  const reset = () => setQuery({ result: null, type: null, q: null });

  return (
    <Page title="Disputes" origin={scope.origin} focusKey="disputes">
      <div className="head">
        <div>
          <h1>Disputes</h1>
          <p>Unknown deadlines come first, then the least time left. Time is measured at each case’s snapshot, not today, so a replay always looks the same.</p>
        </div>
        <ScopeSelect data={data} current={scope.key} />
      </div>
      <div className="row wrap between" style={{ marginBottom: 12, gap: 12 }}>
        <div className="seg wraps" role="group" aria-label="Result" onKeyDown={arrowKeys}>
          {RESULT_FILTERS.map((key) => (
            <button key={key} type="button" aria-pressed={filters.result === key} onClick={() => setQuery({ result: key === 'all' ? null : key })}>
              {FILTER_NAME[key]}<span className="n">{counts[key]}</span>
            </button>
          ))}
        </div>
        <div className="row wrap">
          <input
            className="input"
            type="search"
            style={{ width: 230, maxWidth: '100%' }}
            placeholder="Case, transaction or order ID"
            aria-label="Search by case, transaction or order ID"
            value={filters.q}
            onChange={(e) => setQuery({ q: e.target.value })}
          />
          <select className="select" aria-label="Dispute type" value={filters.type} onChange={(e) => setQuery({ type: e.target.value === 'all' ? null : e.target.value })}>
            <option value="all">All types</option>
            {types.map((t) => <option key={t} value={t}>{categoryName(t)}</option>)}
          </select>
          {filtered ? <button type="button" className="btn quiet" onClick={reset}>Reset filters</button> : null}
        </div>
      </div>
      <p className="sr" role="status">{rows.length} disputes shown</p>
      <section className="panel" aria-label="Disputes">
        {rows.length ? (
          <div className="scroll">
            <table className="cards">
              <thead>
                <tr><th>Dispute</th><th>Customer’s claim</th><th className="r">Amount</th><th>Time left</th><th>Result</th><th className="hide">Decided by</th><th className="hide">Review</th></tr>
              </thead>
              <tbody>
                {rows.map((view) => {
                  const { run, item } = view;
                  const d = item.dispute;
                  const to = href(['disputes', run.case_id], { run: run.run_id });
                  const last = historyOf(reviews, run.run_id, run.packet_sha256).at(-1);
                  return (
                    <tr
                      key={run.run_id}
                      className="link"
                      onClick={(e) => {
                        if (!(e.target as HTMLElement).closest('a') && !window.getSelection()?.toString()) go(to);
                      }}
                    >
                      <td className="full"><a className="mono strong" href={to}>{run.case_id}</a><div className="small sec">{categoryName(d.category)}</div></td>
                      <td className="full" style={{ maxWidth: 270 }}>{d.claim_text}</td>
                      <td className="r num nowrap strong">{money(d.disputed_amount_minor, d.currency)}</td>
                      <td className="num nowrap">
                        {d.response_due_at ? timeLeft(item.snapshot_at, d.response_due_at) : <Tag kind="warn" icon="clock" title="DEADLINE_UNKNOWN">Unknown</Tag>}
                        <div className="small sec">{d.response_due_at ? `due ${stamp(d.response_due_at)}` : 'Not on record'}</div>
                      </td>
                      <td className="full">
                        <Result run={run} />
                        <div className="small sec" style={{ paddingLeft: 19 }}>{resultOf(run).reason}</div>
                      </td>
                      <td className="hide small sec" style={{ maxWidth: 150 }}>{decidedBy(run.decision_origin)}</td>
                      <td className="hide nowrap">
                        {last ? <Tag kind={last.decision === 'CONFIRMED' ? 'ok' : 'flat'} icon="review">{decisionName(last.decision, resultOf(run).key === 'STOPPED')}</Tag> : <Tag kind="open" icon="pending">Not reviewed</Tag>}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="body">
            <div className="none" style={{ border: 0 }}>
              <h3>No dispute matches these filters</h3>
              <p>{views.length} disputes are in this set. {filters.q ? `Nothing has an ID containing “${filters.q}”.` : ''}</p>
              <button type="button" className="btn" onClick={reset}>Reset filters</button>
            </div>
          </div>
        )}
        <footer>Results cannot be confirmed from this list, one by one or in bulk. A review starts from the evidence of one dispute.</footer>
      </section>
    </Page>
  );
}
