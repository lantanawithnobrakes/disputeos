import { useState } from 'react';
import { DEFAULTS, FIELDS, impactOf, problemWith, sensitivityOf, type AssumptionKey, type Assumptions } from '../../domain/impact.ts';
import { PublicPage } from '../../ui/public.tsx';
import { Panel, Tag } from '../../ui/ui.tsx';

const usd = (value: number) =>
  `${value < 0 ? '−' : ''}$${Math.abs(value).toLocaleString('en-US', { maximumFractionDigits: 0 })}`;
const percent = (share: number) => `${share < 0 ? '−' : ''}${Math.abs(share * 100).toLocaleString('en-US', { maximumFractionDigits: 1 })}%`;
const plain = (value: number) => value.toLocaleString('en-US', { maximumFractionDigits: 3 });
const price = (value: number) =>
  value.toLocaleString('en-US', { minimumFractionDigits: Number.isInteger(value) ? 0 : 2, maximumFractionDigits: 3 });

const asText = (a: Assumptions) =>
  Object.fromEntries(Object.entries(a).map(([k, v]) => [k, String(v)])) as Record<AssumptionKey, string>;

const SHARES = [20, 40, 60, 80, 100];
const MINUTES = [3, 5, 8, 10, 12, 15];

export function Impact() {
  const [text, setText] = useState(() => asText(DEFAULTS));
  const problems = Object.fromEntries(FIELDS.map((f) => [f.key, problemWith(f.key, text[f.key])])) as Record<AssumptionKey, string | null>;
  const valid = FIELDS.every((f) => !problems[f.key]);
  const values = Object.fromEntries(FIELDS.map((f) => [f.key, Number(text[f.key])])) as unknown as Assumptions;
  const changed = FIELDS.some((f) => text[f.key] !== String(DEFAULTS[f.key]));

  return (
    <PublicPage title="Business impact model" focusKey="impact">
      <header className="pub-head">
        <p className="kicker">Illustrative model, not a measurement</p>
        <h1>What would have to be true for this to pay off?</h1>
        <p className="lead">
          Every number below is an assumption you can edit. Nobody has measured handling time with or without DisputeOS, and nothing
          here comes from its test runs.
        </p>
      </header>

      <div className="impact-grid">
        <Panel
          title="Assumptions"
          end={<Tag kind="open" icon="info">Illustrative</Tag>}
          foot="A person still reviews every dispute. No headcount change is assumed or implied."
        >
          {valid ? <Glance a={values} /> : null}
          <form className="assumptions" onSubmit={(e) => e.preventDefault()} noValidate>
            {FIELDS.map((f) => (
              <div key={f.key} className="field">
                <label htmlFor={f.key}>{f.label}</label>
                <div className="with-unit">
                  <input
                    id={f.key}
                    className="input num"
                    type="number"
                    inputMode="decimal"
                    min={0}
                    max={f.max}
                    step={f.step}
                    value={text[f.key]}
                    aria-invalid={!!problems[f.key]}
                    aria-describedby={`${f.key}-note`}
                    onChange={(e) => setText({ ...text, [f.key]: e.target.value })}
                  />
                  <span className="sub small">{f.unit}</span>
                </div>
                <p id={`${f.key}-note`} className={problems[f.key] ? 'small problem' : 'small sub'}>{problems[f.key] ?? f.note}</p>
              </div>
            ))}
            <button type="button" className="btn" disabled={!changed} onClick={() => setText(asText(DEFAULTS))}>Reset to the defaults</button>
          </form>
        </Panel>

        <div className="grid" aria-live="polite">
          {valid ? <Results a={values} /> : (
            <div className="none"><h3>No result</h3><p>Fix the highlighted assumption to see the calculation.</p></div>
          )}
        </div>
      </div>
    </PublicPage>
  );
}

/** The answer beside the inputs, for screens where the results sit below the form. */
function Glance({ a }: { a: Assumptions }) {
  const r = impactOf(a);
  return (
    <p className="glance num">
      Net annual benefit <b className={r.netBenefit <= 0 ? 'bad' : undefined}>{usd(r.netBenefit)}</b>
      {r.payback.kind === 'months' ? <>, payback in {r.payback.months.toLocaleString('en-US', { maximumFractionDigits: 1 })} months</> : null}
    </p>
  );
}

function Results({ a }: { a: Assumptions }) {
  const r = impactOf(a);
  const loss = r.netBenefit <= 0;
  const payback =
    r.payback.kind === 'never' ? 'Never' : r.payback.kind === 'immediate' ? 'Immediate' : `${r.payback.months.toLocaleString('en-US', { maximumFractionDigits: 1 })} months`;
  return (
    <>
      <section className="panel tiles num" aria-label="Results">
        <div>
          <h2 className="sec">Annual net benefit</h2>
          <div className={loss ? 'v bad' : 'v'} data-result="net">{usd(r.netBenefit)}</div>
          <p className="small sec">Labor savings less new operating cost</p>
        </div>
        <div>
          <h2 className="sec">Net annual cost reduction</h2>
          <div className={loss ? 'v bad' : 'v'} data-result="reduction">{r.netReductionShare === null ? 'Undefined' : percent(r.netReductionShare)}</div>
          <p className="small sec">{loss ? 'Negative: cost would rise' : 'Of the baseline handling cost'}</p>
        </div>
        <div>
          <h2 className="sec">Simple payback</h2>
          <div className={loss ? 'v bad' : 'v'} data-result="payback">{payback}</div>
          <p className="small sec">{loss ? 'No benefit to repay the one-time cost' : 'One-time cost over monthly net benefit'}</p>
        </div>
        <div>
          <h2 className="sec">First-year ROI</h2>
          <div className={r.firstYearRoi !== null && r.firstYearRoi < 0 ? 'v bad' : 'v'} data-result="roi">
            {r.firstYearRoi === null ? 'Undefined' : percent(r.firstYearRoi)}
          </div>
          <p className="small sec">{r.firstYearRoi === null ? 'There is no one-time cost' : '(Net benefit − one-time cost) ÷ one-time cost'}</p>
        </div>
      </section>

      {loss ? (
        <div className="note warn" role="status">
          <span><b>Under these assumptions the change does not pay for itself.</b> The new operating cost is not covered by the time saved.</span>
        </div>
      ) : null}

      <Panel title="How the figures are built" flush foot="Assumes the full yearly benefit in year one, with no ramp-up, ramp-down or discounting. A real case would have all three.">
        <table className="stack-cards">
          <thead><tr><th>Line</th><th>Calculation</th><th className="r">USD a year</th></tr></thead>
          <tbody>
            <Row name="Baseline annual handling cost" how={`${plain(a.disputes)} × ${plain(a.manualMinutes)} min × $${plain(a.hourlyCost)} an hour`} value={usd(r.baseline)} id="baseline" />
            <Row name="Annual labor savings" how={`${plain(a.disputes)} × ${plain(a.assistedSharePct)}% × (${plain(a.manualMinutes)} − ${plain(a.assistedMinutes)}) min; ${plain(Math.round(r.hoursReleased))} analyst hours`} value={usd(r.laborSavings)} id="savings" />
            <Row name="Incremental operating costs" how={`${plain(a.disputes)} × $${price(a.aiCostPerDispute)} processing, plus $${plain(a.fixedCost)} fixed`} value={usd(r.operatingCost)} id="opex" />
            <Row name="Annual net benefit" how="Labor savings − operating costs" value={usd(r.netBenefit)} id="net-row" strong />
            <Row name="Annual cost after the change" how="Baseline − net benefit" value={usd(r.newAnnualCost)} id="new" />
          </tbody>
        </table>
      </Panel>

      <p className="small sec">
        The value of saved time is realized only if the freed hours are used for other work.
        {r.breakEvenMinutesSaved !== null ? (
          <> <b>Break-even:</b> assistance must save more than {plain(r.breakEvenMinutesSaved)} minutes per assisted dispute{r.breakEvenSharePct !== null ? (
            r.breakEvenSharePct <= 100 ? <>, or reach more than {plain(r.breakEvenSharePct)}% of disputes at the assumed times</> : <>; at the assumed times, no share of disputes is enough</>
          ) : null}.</>
        ) : null}
      </p>

      <Tornado a={a} />
      <Grid a={a} />
    </>
  );
}

function Row({ name, how, value, id, strong }: { name: string; how: string; value: string; id: string; strong?: boolean }) {
  return (
    <tr>
      <td className={strong ? 'strong' : undefined}>{name}</td>
      <td className="sec num">{how}</td>
      <td className={`r num nowrap${strong ? ' strong' : ''}`} data-result={id}>{value}</td>
    </tr>
  );
}

/** Which assumption the answer depends on most. Bars run from today's benefit. */
function Tornado({ a }: { a: Assumptions }) {
  const rows = sensitivityOf(a);
  const base = impactOf(a).netBenefit;
  const reach = Math.max(1, ...rows.flatMap((r) => [Math.abs(r.atLow - base), Math.abs(r.atHigh - base)]));
  const bar = (value: number) => {
    const width = (Math.abs(value - base) / reach) * 50;
    return { left: `${value >= base ? 50 : 50 - width}%`, width: `${width}%` };
  };
  return (
    <Panel
      title="Sensitivity: each assumption moved by 25%"
      end={<span className="legend"><i className="up" />Benefit rises <i className="down" />Benefit falls</span>}
      foot={`Net annual benefit with one assumption 25% lower or higher, the others unchanged. The middle line is ${usd(base)}: a bar to its left is a fall, to its right a rise.`}
    >
      <table className="tornado">
        <thead><tr><th>Assumption</th><th className="r">25% lower</th><th aria-label="Change in net benefit" /><th>25% higher</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key}>
              <td>{r.label}<span className="sub small"> {plain(r.low)} to {plain(r.high)}</span></td>
              <td className="r num nowrap">{usd(r.atLow)}</td>
              <td className="track" aria-hidden="true">
                <span>
                  {[r.atLow, r.atHigh].map((value, i) => (
                    <i key={i} className={value >= base ? 'up' : 'down'} style={bar(value)} title={`${i ? 'Higher' : 'Lower'}: ${usd(value)}`} />
                  ))}
                </span>
              </td>
              <td className="num nowrap">{usd(r.atHigh)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}

/** The two assumptions nobody has measured, together. */
function Grid({ a }: { a: Assumptions }) {
  return (
    <Panel title="Net annual benefit by the two least certain assumptions" flush foot="Rows: share of disputes assisted. Columns: minutes per assisted dispute, including review. Losses are marked with a minus sign.">
      <div className="scroll" tabIndex={0} role="region" aria-label="Benefit by assisted share and handling time">
        <table className="matrix-table num">
          <thead>
            <tr><th>Share \ minutes</th>{MINUTES.map((m) => <th key={m} className="r">{m} min</th>)}</tr>
          </thead>
          <tbody>
            {SHARES.map((share) => (
              <tr key={share}>
                <th scope="row">{share}%</th>
                {MINUTES.map((minutes) => {
                  const net = impactOf({ ...a, assistedSharePct: share, assistedMinutes: minutes }).netBenefit;
                  const current = share === a.assistedSharePct && minutes === a.assistedMinutes;
                  return (
                    <td key={minutes} className={`r nowrap ${net <= 0 ? 'loss' : 'gain'}${current ? ' current' : ''}`}>
                      {usd(net)}{current ? <span className="sr"> (current assumptions)</span> : null}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}
