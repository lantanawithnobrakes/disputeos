import { useEffect } from 'react';
import { HOLDOUT } from '../../content/benchmark.ts';
import { DEMOS } from '../../content/demos.ts';
import { coverageOf } from '../../domain/coverage.ts';
import { runById, type Dataset } from '../../domain/data.ts';
import { DEFAULTS, impactOf } from '../../domain/impact.ts';
import { resultOf } from '../../domain/result.ts';
import { href, type Route } from '../../router.ts';
import { Architecture } from '../../ui/architecture.tsx';
import { PublicPage } from '../../ui/public.tsx';
import { Icon, Origin, Tag } from '../../ui/ui.tsx';
import { DemoCards } from './Demos.tsx';
import { LedgerChange, SourceLines } from './Exhibits.tsx';

export function Landing({ data, route }: { data: Dataset; route: Route }) {
  const flagship = DEMOS[0]!;
  const view = runById(data, flagship.runId);
  const real = data.evaluations.find((e) => e.data.execution_origin === 'REAL_LLM');
  const coverage = real && coverageOf(real.data);
  const scripted = data.runs.filter((v) => v.origin === 'SIMULATED').length;
  const impact = impactOf(DEFAULTS);
  const to = route.query.get('to');

  useEffect(() => {
    if (to) document.getElementById(to)?.scrollIntoView();
  }, [to]);

  const change = view?.run.ledger?.entries.find((e) => e.requirement_id === 'PNR-R3');
  const note = change?.evidence_refs[0];

  return (
    <PublicPage title="Payment dispute decision support" focusKey="landing">
      <section className="hero">
        <div>
          <p className="kicker">Portfolio project · synthetic data</p>
          <h1>Dispute recommendations you can check, line by line</h1>
          <p className="lead">
            DisputeOS reads the records and documents of a disputed card payment, applies a written policy and drafts a recommendation
            tied to its sources. A person makes the decision.
          </p>
          <p className="actions">
            <a className="btn primary big" href={href(['demos', flagship.id])}>Start the guided demo</a>
            <a className="btn big" href={href(['overview'])}>Open the application</a>
          </p>
          <p className="small sec">A replay of recorded runs in your browser. No server, no sign-in, no model called.</p>
        </div>
        {view && change && note ? (
          <figure className="exhibit hero-proof">
            <figcaption>
              <b>{view.run.case_id}: “delivered” before the dispute. Or was it?</b>
              <Origin mode={view.origin} />
            </figcaption>
            <LedgerChange entry={change} />
            <SourceLines view={view} source={note} around={0} />
            <p className="hero-result"><Icon name="person" /> <b>{resultOf(view.run).label}</b> <span className="sec">{resultOf(view.run).reason}</span></p>
          </figure>
        ) : null}
      </section>

      <dl className="proofs" aria-label="The project in figures">
        <div><dt>AI designs built and compared</dt><dd>3</dd></div>
        <div><dt>Scripted runs that exercise the controls</dt><dd>{scripted}</dd></div>
        {coverage ? (
          <div>
            <dt>Planned real-model runs executed; {coverage.validated} gave a validated answer</dt>
            <dd>{coverage.executed} of {coverage.planned}</dd>
          </div>
        ) : null}
        <div><dt>Holdout cases frozen, not yet run</dt><dd>{HOLDOUT.cases}</dd></div>
      </dl>

      <section aria-labelledby="problem">
        <p className="kicker">The problem</p>
        <h2 id="problem">A dispute is a short deadline and scattered evidence</h2>
        <div className="cols three">
          <div>
            <h3>The facts live in many places</h3>
            <p className="sec">Payment events, orders, carrier scans, emails and chats. An analyst has to assemble them before judging anything.</p>
          </div>
          <div>
            <h3>The answer has to be defensible</h3>
            <p className="sec">Contesting a claim means showing which evidence meets which requirement. “The system suggested it” is not evidence.</p>
          </div>
          <div>
            <h3>A fluent wrong answer is the real risk</h3>
            <p className="sec">A language model can invent a source, miss a contradiction or push past a rule, and still sound sure.</p>
          </div>
        </div>
      </section>

      <section aria-labelledby="solution">
        <p className="kicker">The solution</p>
        <h2 id="solution">Three controls between a model and a decision</h2>
        <div className="cols three">
          <div>
            <h3><Icon name="case" /> Evidence grounding</h3>
            <p className="sec">Each requirement has a status and its sources. A quoted line must really be on that line.</p>
            <p><a href={href(['demos', 'pnr-308'])}>See a carrier note overturn a record</a></p>
          </div>
          <div>
            <h3><Icon name="shield" /> Policy controls</h3>
            <p className="sec">In the hybrid design the policy is code. The model does not overwrite a settled fact, and every result goes to a person.</p>
            <p><a href={href(['demos', 'pnr-003'])}>See a wrong proposal rejected</a></p>
          </div>
          <div>
            <h3><Icon name="person" /> Human review</h3>
            <p className="sec">Every result waits for a person, with the evidence first and nothing preselected. Failures say they are failures.</p>
            <p><a href={href(['demos', 'pnr-002'])}>See a real model get stopped</a></p>
          </div>
        </div>
      </section>

      <section aria-labelledby="demos">
        <p className="kicker">Guided demonstrations</p>
        <h2 id="demos">Three cases, under two minutes each</h2>
        <DemoCards data={data} heading="h3" />
      </section>

      <section aria-labelledby="architecture-title" id="architecture">
        <p className="kicker">Architecture</p>
        <h2 id="architecture-title">The same dispute, three ways</h2>
        <p className="sec intro">The question of the project: how much should a model decide? The three designs share every safeguard and differ in authority.</p>
        <Architecture />
      </section>

      <section aria-labelledby="evidence">
        <p className="kicker">Status</p>
        <h2 id="evidence">What is built, what is measured, what is not</h2>
        <div className="cols three status">
          <div>
            <h3><Tag kind="ok" icon="check">Built</Tag></h3>
            <ul className="bullets">
              <li>The three designs, with read-only tools and limits</li>
              <li>Policy rules in code and an evidence ledger</li>
              <li>Source, quote and wording checks</li>
              <li>A deterministic evaluator and versioned export</li>
              <li>This interface, over recorded runs</li>
            </ul>
          </div>
          <div>
            <h3><Tag kind="warn" icon="split">Measured, narrowly</Tag></h3>
            <ul className="bullets">
              {coverage ? (
                <li>
                  {coverage.executed} real runs on one development case with one small open-weight model, all {coverage.failed} stopped by the fail-safe
                </li>
              ) : null}
              <li>Automated checks only: whether a source supports a statement has not been formally judged</li>
              <li>Scripted runs show that controls react, not how often a model needs them</li>
            </ul>
            <p><a href={href(['lab'])}>Open the evaluation lab</a></p>
          </div>
          <div>
            <h3><Tag kind="open" icon="pending">Not done</Tag></h3>
            <ul className="bullets">
              <li>No run on the {HOLDOUT.cases} holdout cases</li>
              <li>The larger 9B model was not run: no free GPU was available</li>
              <li>No formal semantic evaluation: the one AI judge tried did not qualify</li>
              <li>No expert certification</li>
              <li>No pilot with analysts, no measured time or money</li>
              <li>No live backend and no payment network integration</li>
            </ul>
          </div>
        </div>
      </section>

      <section aria-labelledby="limits">
        <p className="kicker">Limitations</p>
        <h2 id="limits">Read the results with these in mind</h2>
        <ul className="bullets limits">
          <li>All cases and documents are synthetic. The policy is invented for this demonstration.</li>
          <li>Reference labels were written with AI assistance. A reviewer approved the pilot and holdout labels; no payment expert certified any.</li>
          <li>Too few real runs exist to compare the three designs, and none is ranked.</li>
          <li>Human review is simulated: it stays in your browser and nothing is sent.</li>
        </ul>
      </section>

      <section className="teaser" aria-labelledby="value">
        <div>
          <p className="kicker">Business impact</p>
          <h2 id="value">What would have to be true?</h2>
          <p className="sec">
            An editable model, not a result. Under its default assumptions, assistance must save more than{' '}
            {impact.breakEvenMinutesSaved?.toFixed(1)} minutes per assisted dispute to pay for its running cost.
          </p>
        </div>
        <a className="btn big" href={href(['impact'])}>Open the business impact model</a>
      </section>
    </PublicPage>
  );
}
