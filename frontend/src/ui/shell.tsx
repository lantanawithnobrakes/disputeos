import { useEffect, useRef, type ReactNode } from 'react';
import type { ExecutionOrigin } from '../contract/types.ts';
import { NOTICES } from '../contract/validate.ts';
import { href, type Route } from '../router.ts';
import { Icon, Origin, type IconName } from './ui.tsx';

const NAV: [string, IconName, string][] = [
  ['overview', 'dash', 'Overview'],
  ['disputes', 'queue', 'Disputes'],
  ['investigation', 'case', 'Investigation'],
  ['review', 'review', 'Human review'],
  ['lab', 'lab', 'Evaluation lab'],
  ['traces', 'trace', 'Traces'],
  ['about', 'info', 'About'],
];

const activeSection = (route: Route): string =>
  route.path[0] === 'disputes' && route.path[1] ? 'investigation' : (route.path[0] ?? '');

export function Shell(props: { route: Route; caseId: string; reviewRun: string; children: ReactNode }) {
  const { route, caseId, reviewRun, children } = props;
  const active = activeSection(route);
  const scope = route.query.get('data');
  return (
    <div className="shell">
      <button type="button" className="btn skip" onClick={() => document.querySelector('main')?.focus()}>
        Skip to content
      </button>
      <a className="topbrand" href={href([])}>
        <img src="./favicon.svg" alt="" width="20" height="20" />
        DisputeOS <span className="sub">project page</span>
      </a>
      <nav className="nav" aria-label="Main">
        <a className="brand" href={href([])} title="DisputeOS project page">
          <img src="./favicon.svg" alt="" width="22" height="22" />
          <span>DisputeOS</span>
        </a>
        <ul>
          {NAV.map(([path, icon, label]) => (
            <li key={label}>
              <a
                href={
                  path === 'investigation'
                    ? href(['disputes', caseId])
                    : path === 'review'
                      ? href(['review', reviewRun])
                      : href([path], path === 'overview' || path === 'disputes' ? { data: scope } : {})
                }
                aria-current={active === path ? 'page' : undefined}
                title={label}
              >
                <Icon name={icon} />
                <span>{label}</span>
              </a>
            </li>
          ))}
        </ul>
        <ul className="extra" aria-label="Project">
          <li><a href={href(['demos'])}>Guided demos</a></li>
          <li><a href={href(['impact'])}>Business impact</a></li>
        </ul>
        <p className="foot">
          Independent portfolio prototype on synthetic data. Not affiliated with any payment network.
        </p>
      </nav>
      <div className="main">{children}</div>
    </div>
  );
}

/** Where the shown values come from. The notice is the backend's own text. */
export function Provenance({ origin }: { origin: ExecutionOrigin | 'MIXED' }) {
  if (origin === 'MIXED')
    return (
      <div className="prov mixed" role="note">
        <Origin mode="REAL_LLM" />
        <Origin mode="SIMULATED" />
        <span>This view shows both kinds of runs. Each is marked, and their figures are never added together.</span>
      </div>
    );
  const text = NOTICES[origin].replace(/^(SIMULATED|REAL): /, '');
  return (
    <div className={`prov ${origin === 'SIMULATED' ? 'sim' : 'real'}`} role="note">
      <Origin mode={origin} />
      <span>{text.charAt(0).toUpperCase() + text.slice(1)}</span>
      <span className="end sec">Replay of a saved file</span>
    </div>
  );
}

/** Sets the document title, and after a change of view starts at the top of the content. */
export function usePageFocus(title: string, focusKey: string) {
  const main = useRef<HTMLElement>(null);
  const first = useRef(true);
  useEffect(() => {
    document.title = `${title} · DisputeOS`;
  }, [title]);
  useEffect(() => {
    if (first.current && !document.body.dataset.visited) {
      document.body.dataset.visited = 'yes';
    } else {
      window.scrollTo(0, 0);
      main.current?.focus({ preventScroll: true });
    }
    first.current = false;
  }, [focusKey]);
  return main;
}

export function Page(props: { title: string; origin: ExecutionOrigin | 'MIXED'; focusKey: string; children: ReactNode }) {
  const main = usePageFocus(props.title, props.focusKey);
  return (
    <>
      <Provenance origin={props.origin} />
      <main className="page" ref={main} tabIndex={-1}>
        {props.children}
      </main>
    </>
  );
}
