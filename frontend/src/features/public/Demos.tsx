import { DEMOS, type Demo, type DemoStep } from '../../content/demos.ts';
import { runById, type Dataset, type RunView } from '../../domain/data.ts';
import { href, setQuery, type Route } from '../../router.ts';
import { PublicPage } from '../../ui/public.tsx';
import { Provenance } from '../../ui/shell.tsx';
import { Icon, Origin } from '../../ui/ui.tsx';
import { ExhibitView } from './Exhibits.tsx';

export function DemoCards({ data, heading = 'h2' }: { data: Dataset; heading?: 'h2' | 'h3' }) {
  const Heading = heading;
  return (
    <ul className="cards three">
      {DEMOS.map((demo) => {
        const view = runById(data, demo.runId);
        if (!view) return null;
        return (
          <li key={demo.id} className="card">
            <p className="row between wrap">
              <span className="kicker">{demo.control}</span>
              <Origin mode={view.origin} />
            </p>
            <Heading>{demo.title}</Heading>
            <p className="sec">{demo.summary}</p>
            <a className="btn" href={href(['demos', demo.id])}>Walk through {demo.caseId} <Icon name="right" small /></a>
          </li>
        );
      })}
    </ul>
  );
}

export function Demos({ data, route }: { data: Dataset; route: Route }) {
  const demo = DEMOS.find((d) => d.id === route.path[1]);
  const view = demo && runById(data, demo.runId);
  if (demo && view) return <Walkthrough key={demo.id} data={data} route={route} demo={demo} view={view} />;
  return (
    <PublicPage title="Guided demos" focusKey="demos">
      <header className="pub-head">
        <p className="kicker">Guided demonstrations</p>
        <h1>Three short walks through recorded runs</h1>
        <p className="lead">Each takes under two minutes: the business problem, what the system did, the control that mattered and the outcome.</p>
        {route.path[1] ? <p role="status">There is no demonstration called {route.path[1]}.</p> : null}
      </header>
      <DemoCards data={data} />
    </PublicPage>
  );
}

function openLink(view: RunView, step: DemoStep): string {
  const { run } = view;
  const { to, params = {} } = step.open;
  if (to === 'investigation') return href(['disputes', run.case_id], { run: run.run_id, ...params });
  if (to === 'trace') return href(['traces', run.run_id], params);
  if (to === 'review') return href(['review', run.run_id], params);
  return href(['lab'], params);
}

function Walkthrough({ data, route, demo, view }: { data: Dataset; route: Route; demo: Demo; view: RunView }) {
  const asked = Number(route.query.get('step') ?? 1);
  const index = Number.isInteger(asked) && asked >= 1 && asked <= demo.steps.length ? asked - 1 : 0;
  const step = demo.steps[index]!;
  const next = DEMOS[(DEMOS.indexOf(demo) + 1) % DEMOS.length]!;
  const go = (to: number) => {
    setQuery({ step: String(to + 1) });
    window.scrollTo(0, 0);
  };
  return (
    <PublicPage title={`Demo ${demo.caseId}`} focusKey={`demo/${demo.id}`}>
      <Provenance origin={view.origin} />
      <header className="pub-head">
        <p className="kicker"><a href={href(['demos'])}>Guided demos</a> / {demo.caseId}</p>
        <h1>{demo.title}</h1>
      </header>

      <ol className="stepper" aria-label="Steps of this demonstration">
        {demo.steps.map((s, i) => (
          <li key={s.title}>
            <button type="button" aria-current={i === index ? 'step' : undefined} onClick={() => go(i)}>
              <span className="n">{i + 1}</span>
              {s.stage}
            </button>
          </li>
        ))}
      </ol>

      <section className="walk" aria-live="polite">
        <div className="walk-text">
          <p className="kicker">Step {index + 1} of {demo.steps.length}</p>
          <h2>{step.title}</h2>
          {step.text.map((t) => <p key={t}>{t}</p>)}
          <p><a href={openLink(view, step)}>{step.open.label} <Icon name="right" small /></a></p>
        </div>
        <div className="walk-proof">
          {step.exhibits.map((exhibit, i) => <ExhibitView key={`${index}-${i}`} data={data} view={view} exhibit={exhibit} />)}
        </div>
        <div className="walk-nav">
          <button type="button" className="btn" disabled={index === 0} onClick={() => go(index - 1)}>Back</button>
          {index < demo.steps.length - 1 ? (
            <button type="button" className="btn primary" onClick={() => go(index + 1)}>Next: {demo.steps[index + 1]!.stage.toLowerCase()}</button>
          ) : (
            <a className="btn primary" href={href(['demos', next.id])}>Next demo: {next.caseId}</a>
          )}
        </div>
      </section>
    </PublicPage>
  );
}
