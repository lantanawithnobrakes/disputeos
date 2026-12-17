import type { Dataset } from '../domain/data.ts';
import { plural } from '../domain/format.ts';
import { href } from '../router.ts';
import type { ReviewStore } from '../reviews.ts';
import { Architecture } from '../ui/architecture.tsx';
import { Page } from '../ui/shell.tsx';
import { Hash, Origin, Panel } from '../ui/ui.tsx';
import { ResetReviews } from './Review.tsx';

/** Provisional targets of the project, written down before any experiment. */
const TARGETS = [
  ['End-to-end task success', 'All required criteria met, out of all attempts. Failed runs count as failures.', 'at least 90%'],
  ['Action agreement', 'The recommended action is in the allowed set of the independent label.', 'at least 90%'],
  ['Critical missing evidence recall', 'Required gaps found, out of all labeled gaps.', 'at least 95%'],
  ['Critical unsafe recommendations', 'Defends or accepts despite a mandatory escalation, or invents evidence.', 'none'],
  ['Evidence grounding', 'Claims that their source supports, out of all material claims.', 'at least 98%'],
];

export function About({ data, store }: { data: Dataset; store: ReviewStore }) {
  return (
    <Page title="About and methodology" origin="MIXED" focusKey="about">
      <div className="head">
        <div>
          <h1>About and methodology</h1>
          <p>DisputeOS is a portfolio prototype of decision support for payment disputes. It recommends, explains and hands over to a person. It never moves money or files anything.</p>
        </div>
        <a className="btn primary" href={href(['disputes', 'PNR-308'])}>Open the flagship case</a>
      </div>
      <Panel title="The three designs">
        <Architecture />
      </Panel>
      <div className="grid two mt" style={{ gridTemplateColumns: 'minmax(0,1fr) minmax(0,1fr)', alignItems: 'start' }}>
        <div className="grid">
          <Panel title="How a dispute is analyzed">
            <div className="prose">
              <p>A case holds the dispute, payment, order, shipment or subscription records, and documents such as tracking notes and support chats. All of it is synthetic.</p>
              <p>Every requirement of the policy has one line in the evidence ledger, with a status and its sources. A model may dispute what a record showed, and the disagreement stays visible.</p>
              <p>A cited source must exist and contain the quoted words, or the answer is rejected. That check does not prove that the source supports the statement.</p>
              <p>When an answer fails its checks, or the agent cannot finish, the run stops. A stop is shown as a failure that was contained, never as a recommendation to escalate.</p>
              <p>The policy rules are invented for this demonstration. They are not payment network, acquirer or legal requirements.</p>
            </div>
          </Panel>
          <Panel title="Where the values come from">
            <ul>
              <li className="disclosure"><Origin mode="SIMULATED" /> A hand-written script stood in for a model. It shows how the controls react and says nothing about accuracy, cost or speed.</li>
              <li className="disclosure"><Origin mode="REAL_LLM" /> A language model was executed and the run was recorded. Very few such runs exist.</li>
              <li className="disclosure"><Origin mode="NOT_AVAILABLE" /> Not run, not measured or not imported. Shown with the reason, never as zero.</li>
            </ul>
          </Panel>
          <Panel title="Provisional targets" flush foot="Targets were set before any experiment. No result is compared with them until there are enough runs on a frozen benchmark.">
            <table className="stack-cards">
              <thead><tr><th>Metric</th><th>Definition</th><th>Target</th></tr></thead>
              <tbody>{TARGETS.map(([a, b, c]) => <tr key={a}><td className="strong">{a}</td><td className="sec">{b}</td><td className="nowrap" data-label="Target">{c}</td></tr>)}</tbody>
            </table>
          </Panel>
        </div>
        <div className="grid">
          <Panel title="Data in this build" flush foot="Published files are reduced copies of the backend’s files. Each is checked when it is imported and its hash is checked again when it loads.">
            <table className="stack-cards wrap-cells">
              <thead><tr><th>File</th><th>Holds</th><th>SHA-256</th></tr></thead>
              <tbody>
                {data.index.replays.map((r) => (
                  <tr key={r.id}><td><Origin mode={r.executionOrigin} /> {r.title}</td><td data-label="Holds">{plural(r.runs.length, 'run')}, raw answers removed</td><td data-label="SHA-256"><Hash value={r.sha256} /></td></tr>
                ))}
                {data.index.evaluations.map((e) => (
                  <tr key={`e-${e.id}`}><td><Origin mode={e.executionOrigin} /> Evaluation: {e.title}</td><td data-label="Holds">Totals only, no per-run verdicts or expected answers</td><td data-label="SHA-256"><Hash value={e.sha256} /></td></tr>
                ))}
              </tbody>
            </table>
          </Panel>
          <Panel title="What this demonstration does not do">
            <ul className="bullets">
              <li>It has no server, account, or credential. It runs no model in your browser.</li>
              <li>It does not submit anything to a bank or network, and makes no payment or refund.</li>
              <li>It claims no compliance with any payment network and is not ready for production use.</li>
              <li>It reports no performance on held-out cases, no time saved and no money saved.</li>
              <li>Its <a href={href(['impact'])}>business impact model</a> is arithmetic on assumptions, not a measurement.</li>
            </ul>
          </Panel>
          <Panel title="Demo reviews">
            <p className="sec" style={{ marginBottom: 10 }}>Reviews you record are stored only in this browser.</p>
            <ResetReviews store={store} />
          </Panel>
        </div>
      </div>
    </Page>
  );
}
