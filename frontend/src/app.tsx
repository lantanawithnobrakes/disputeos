import { lazy, Suspense, useEffect, useState } from 'react';
import { loadDataset } from './contract/load.ts';
import { chooseRun } from './domain/choose.ts';
import type { Dataset } from './domain/data.ts';
import { useReviews } from './reviews.ts';
import { href, useRoute } from './router.ts';
import { PublicPage, PublicShell } from './ui/public.tsx';
import { Page, Shell } from './ui/shell.tsx';

// Each view is loaded when it is first opened.
const Landing = lazy(() => import('./features/public/Landing.tsx').then((m) => ({ default: m.Landing })));
const Demos = lazy(() => import('./features/public/Demos.tsx').then((m) => ({ default: m.Demos })));
const Impact = lazy(() => import('./features/public/Impact.tsx').then((m) => ({ default: m.Impact })));
const Overview = lazy(() => import('./features/Overview.tsx').then((m) => ({ default: m.Overview })));
const Disputes = lazy(() => import('./features/Disputes.tsx').then((m) => ({ default: m.Disputes })));
const Investigation = lazy(() => import('./features/investigation/Investigation.tsx').then((m) => ({ default: m.Investigation })));
const Review = lazy(() => import('./features/Review.tsx').then((m) => ({ default: m.Review })));
const Lab = lazy(() => import('./features/Lab.tsx').then((m) => ({ default: m.Lab })));
const Traces = lazy(() => import('./features/Traces.tsx').then((m) => ({ default: m.Traces })));
const About = lazy(() => import('./features/About.tsx').then((m) => ({ default: m.About })));

const FLAGSHIP = 'PNR-308';

type Loaded = { data: Dataset; problems: string[] } | { error: string } | null;

export function App() {
  const route = useRoute();
  const store = useReviews();
  const [state, setState] = useState<Loaded>(null);
  const [attempt, setAttempt] = useState(0);
  const [lastCase, setLastCase] = useState(FLAGSHIP);

  useEffect(() => {
    let live = true;
    setState(null);
    loadDataset().then(
      (loaded) => live && setState(loaded),
      (error: Error) => live && setState({ error: error.message }),
    );
    return () => {
      live = false;
    };
  }, [attempt]);

  const [section = '', param] = route.path;
  useEffect(() => {
    if (section === 'disputes' && param) setLastCase(param);
  }, [section, param]);

  const loading = <p className="loading" role="status">Loading the recorded runs…</p>;
  // The business case is plain arithmetic: it needs none of the recorded runs.
  if (section === 'impact')
    return (
      <PublicShell route={route}>
        <Suspense fallback={loading}><Impact /></Suspense>
      </PublicShell>
    );
  if (!state) return <p className="loading" role="status">Loading the recorded runs…</p>;
  if ('error' in state)
    return (
      <div className="loading" role="alert">
        <h1>The data could not be loaded</h1>
        <p>{state.error}</p>
        <p style={{ marginTop: 12 }}><button type="button" className="btn" onClick={() => setAttempt(attempt + 1)}>Try again</button></p>
      </div>
    );

  const { data, problems } = state;
  const props = { data, route };
  const warning = problems.length ? (
    <div className="note stop" role="alert" style={{ margin: 12 }}>
      <span>Some data could not be loaded: {problems.join('. ')}</span>
    </div>
  ) : null;

  if (section === '' || section === 'demos')
    return (
      <PublicShell route={route}>
        {warning}
        <Suspense fallback={<PublicPage title="Loading" focusKey="loading">{loading}</PublicPage>}>
          {section === 'demos' ? <Demos {...props} /> : <Landing {...props} />}
        </Suspense>
      </PublicShell>
    );

  let view;
  if (section === 'overview') view = <Overview {...props} reviews={store.reviews} />;
  else if (section === 'disputes' && !param) view = <Disputes {...props} reviews={store.reviews} />;
  else if (section === 'disputes') view = <Investigation key={param} {...props} reviews={store.reviews} />;
  else if (section === 'review') view = <Review {...props} store={store} />;
  else if (section === 'lab') view = <Lab {...props} />;
  else if (section === 'traces') view = <Traces {...props} />;
  else if (section === 'about') view = <About data={data} store={store} />;
  else
    view = (
      <Page title="Not found" origin="MIXED" focusKey="missing">
        <h1>There is no such page</h1>
        <p className="sec"><a href={href(['overview'])}>Go to the overview</a></p>
      </Page>
    );

  return (
    <Shell route={route} caseId={lastCase} reviewRun={chooseRun(data, lastCase, null, route.query.get('data'))?.run.run_id ?? ''}>
      {warning}
      <Suspense fallback={loading}>{view}</Suspense>
    </Shell>
  );
}
