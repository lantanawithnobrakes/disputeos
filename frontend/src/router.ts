/** A hash router: GitHub Pages needs no rewrite rule, and every view has a shareable link. */
import { useMemo, useSyncExternalStore } from 'react';

export interface Route {
  path: string[];
  query: URLSearchParams;
}
export type Params = Record<string, string | null | undefined>;

export function parseHash(hash: string): Route {
  const [path = '', query = ''] = hash.replace(/^#\/?/, '').split('?');
  return {
    path: path.split('/').filter(Boolean).map((part) => {
      try {
        return decodeURIComponent(part);
      } catch {
        return part;
      }
    }),
    query: new URLSearchParams(query),
  };
}

export function href(path: string[], params: Params = {}): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) if (value) query.set(key, value);
  const text = query.toString();
  return `#/${path.map(encodeURIComponent).join('/')}${text ? `?${text}` : ''}`;
}

/** Changes query values of the current view without adding a history entry. */
export function setQuery(patch: Params): void {
  const route = parseHash(window.location.hash);
  const params: Params = Object.fromEntries(route.query);
  window.history.replaceState(null, '', href(route.path, { ...params, ...patch }));
  window.dispatchEvent(new HashChangeEvent('hashchange'));
}

export const go = (to: string): void => {
  window.location.hash = to;
};

const subscribe = (notify: () => void) => {
  window.addEventListener('hashchange', notify);
  return () => window.removeEventListener('hashchange', notify);
};

export function useRoute(): Route {
  const hash = useSyncExternalStore(subscribe, () => window.location.hash);
  return useMemo(() => parseHash(hash), [hash]);
}
