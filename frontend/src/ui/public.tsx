/** The frame of the pages a first visitor sees: project page, walkthroughs, business case. */
import type { ReactNode } from 'react';
import { href, type Route } from '../router.ts';
import { usePageFocus } from './shell.tsx';
import '../styles/public.css';

const LINKS: [string, string, string][] = [
  ['demos', 'Guided demos', href(['demos'])],
  ['architecture', 'Architecture', href([], { to: 'architecture' })],
  ['lab', 'Evaluation', href(['lab'])],
  ['impact', 'Business impact', href(['impact'])],
];

export function PublicShell({ route, children }: { route: Route; children: ReactNode }) {
  const active = route.path[0] ?? (route.query.get('to') ?? '');
  return (
    <div className="public">
      <button type="button" className="btn skip" onClick={() => document.querySelector('main')?.focus()}>
        Skip to content
      </button>
      <header className="pub-bar">
        <a className="pub-brand" href={href([])}>
          <img src="./favicon.svg" alt="" width="24" height="24" />
          DisputeOS
        </a>
        <nav aria-label="Project">
          {LINKS.map(([key, label, to]) => (
            <a
              key={key}
              href={to}
              aria-current={active === key ? 'page' : undefined}
              // Already on the project page, the link changes nothing, so scroll by hand.
              onClick={key === 'architecture' ? () => document.getElementById(key)?.scrollIntoView() : undefined}
            >
              {label}
            </a>
          ))}
        </nav>
        <a className="btn primary" href={href(['overview'])}>Open the application</a>
      </header>
      {children}
      <footer className="pub-foot">
        <p>
          Independent portfolio project on synthetic data. Not a commercial product, not certified by or affiliated with any payment
          network, and no operational saving has been measured.
        </p>
        <p><a href={href(['about'])}>Methodology and data files</a></p>
      </footer>
    </div>
  );
}

export function PublicPage(props: { title: string; focusKey: string; children: ReactNode }) {
  const main = usePageFocus(props.title, props.focusKey);
  return (
    <main className="pub-page" ref={main} tabIndex={-1}>
      {props.children}
    </main>
  );
}
