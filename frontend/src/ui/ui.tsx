/** Shared pieces. State is always carried by text and an icon, never by color alone. */
import type { KeyboardEvent, ReactNode, SVGProps } from 'react';
import type { EvidenceRef, ExecutionOrigin, Status } from '../contract/types.ts';
import { placeOf } from '../domain/evidence.ts';
import { resultOf } from '../domain/result.ts';
import type { RunRecord } from '../contract/types.ts';
import { readable } from '../domain/words.ts';

const ICONS = {
  dash: 'M2.5 8.5h4v5h-4zM9.5 2.5h4v11h-4zM2.5 2.5h4v3h-4z',
  queue: 'M2.5 4h11M2.5 8h11M2.5 12h7',
  case: 'M7 2.5a4.5 4.5 0 1 0 0 9 4.5 4.5 0 0 0 0-9zM10.3 10.3l3.2 3.2',
  review: 'M8 2.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5zM3 13.5c.4-2.5 2.4-4 5-4s4.6 1.5 5 4',
  lab: 'M6 2.5h4M6.8 2.5v4L3 13.5h10L9.2 6.5v-4M5 10.5h6',
  trace: 'M2.5 3.5h6M5 8h7M7.5 12.5h6',
  check: 'M3.5 8.5l3 3 6-7',
  gap: 'M8 2.5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11zM5.5 8h5',
  split: 'M8 13.5V9L3.5 4.5M8 9l4.5-4.5M3.5 7.5v-3h3M9.5 4.5h3v3',
  opposite: 'M3 6h10M3 10h10M10.5 3l-5 10',
  pending: 'M8 3v5l3 2M8 2.5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11z',
  shield: 'M8 2l5 2v4c0 3-2.2 5-5 6-2.8-1-5-3-5-6V4z',
  accept: 'M6 4L2.5 7.5 6 11M2.5 7.5h7a4 4 0 0 1 4 4v1',
  person: 'M6.5 3a2.3 2.3 0 1 0 0 4.6 2.3 2.3 0 0 0 0-4.6zM2 13c.3-2.2 2-3.5 4.5-3.5 1 0 1.9.2 2.6.6M12.5 13V8.5M10.5 10.5l2-2 2 2',
  halt: 'M5.5 2.5h5l3 3v5l-3 3h-5l-3-3v-5zM8 5.5v3M8 10.7v.1',
  model: 'M3.5 3.5h9v9h-9zM6 6h4v4H6zM8 1.5v2M8 12.5v2M1.5 8h2M12.5 8h2',
  code: 'M5.5 4.5L2 8l3.5 3.5M10.5 4.5L14 8l-3.5 3.5',
  tool: 'M10 2.6a3.5 3.5 0 0 0-3.8 4.7l-3.7 3.7 2.5 2.5 3.7-3.7a3.5 3.5 0 0 0 4.7-3.8L11.3 8 8.5 7.5 8 4.7z',
  flag: 'M4 13.5v-11h8l-1.5 3L12 8.5H4',
  right: 'M3 8h10M9 4l4 4-4 4',
  info: 'M8 2.5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11zM8 7.5v3M8 5.2v.1',
  clock: 'M8 4.5V8l2.5 1.5M8 2.5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11z',
  lock: 'M4 7.5h8v6H4zM5.5 7.5V5a2.5 2.5 0 0 1 5 0v2.5',
};
export type IconName = keyof typeof ICONS;

export function Icon({ name, small, ...rest }: { name: IconName; small?: boolean } & SVGProps<SVGSVGElement>) {
  return (
    <svg className={small ? 'i s' : 'i'} viewBox="0 0 16 16" aria-hidden="true" focusable="false" {...rest}>
      <path d={ICONS[name]} />
    </svg>
  );
}

const ORIGIN = { SIMULATED: ['sim', 'Simulated'], REAL_LLM: ['real', 'Real LLM'], NOT_AVAILABLE: ['na', 'Not available'] } as const;

export function Origin({ mode }: { mode: ExecutionOrigin | 'NOT_AVAILABLE' }) {
  const [cls, text] = ORIGIN[mode];
  return (
    <span className={`org ${cls}`} title={mode}>
      {text}
    </span>
  );
}

export function Tag({ kind, icon, children, title }: { kind: string; icon: IconName; children: ReactNode; title?: string }) {
  return (
    <span className={`tag ${kind}`} title={title}>
      <Icon name={icon} small />
      {children}
    </span>
  );
}

const STATUS: Record<Status, [string, IconName]> = {
  SATISFIED: ['ok', 'check'],
  MISSING: ['warn', 'gap'],
  AMBIGUOUS: ['warn', 'split'],
  CONTRADICTED: ['flat', 'opposite'],
  UNEVALUATED: ['open', 'pending'],
};
export const statusName = (status: Status) => (status === 'UNEVALUATED' ? 'Not evaluated' : readable(status));
export function StatusTag({ value }: { value: Status }) {
  const [kind, icon] = STATUS[value];
  return (
    <Tag kind={kind} icon={icon} title={value}>
      {statusName(value)}
    </Tag>
  );
}

export const ACTION_ICON: Record<string, IconName> = {
  PREPARE_DEFENSE: 'shield',
  RECOMMEND_ACCEPT: 'accept',
  ESCALATE: 'person',
  STOPPED: 'halt',
};

export function Result({ run }: { run: RunRecord }) {
  const result = resultOf(run);
  return (
    <Tag kind={result.key === 'STOPPED' ? 'stop' : 'plain'} icon={ACTION_ICON[result.key]!} title={result.key}>
      {result.label}
    </Tag>
  );
}

export function Panel(props: {
  title: ReactNode;
  end?: ReactNode;
  foot?: ReactNode;
  flush?: boolean;
  className?: string;
  id?: string;
  children: ReactNode;
}) {
  return (
    <section className={`panel ${props.className ?? ''}`} id={props.id}>
      <header>
        <h2>{props.title}</h2>
        {props.end ? <span className="end small sec">{props.end}</span> : null}
      </header>
      {props.flush ? props.children : <div className="body">{props.children}</div>}
      {props.foot ? <footer>{props.foot}</footer> : null}
    </section>
  );
}

export function KV({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="kv">
      {rows.map(([key, value]) => (
        <div key={key} style={{ display: 'contents' }}>
          <dt>{key}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Unavailable({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="none">
      <Origin mode="NOT_AVAILABLE" />
      <h3>{title}</h3>
      <p>{children}</p>
    </div>
  );
}

/** A short "not available" inside a table cell or list; the reason is in the text. */
export function Missing({ reason }: { reason: string }) {
  return (
    <span className="sub" title={`NOT_AVAILABLE: ${reason}`}>
      Not available<span className="sr">: {reason}</span>
    </span>
  );
}

export function Cite({ refTo, onOpen, current }: { refTo: EvidenceRef; onOpen: (ref: EvidenceRef) => void; current?: boolean }) {
  return (
    <button type="button" className="cite" aria-pressed={current ?? false} onClick={() => onOpen(refTo)}>
      {refTo.source_id} {placeOf(refTo)}
    </button>
  );
}

export function Hash({ value }: { value: string }) {
  return (
    <span className="mono" title={value}>
      {value.slice(0, 12)}…
    </span>
  );
}

/** Left and right arrows move between the enabled buttons of a switch. */
export function arrowKeys(event: KeyboardEvent<HTMLElement>): void {
  const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
  if (!step) return;
  const buttons = [...event.currentTarget.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')];
  const index = buttons.indexOf(event.target as HTMLButtonElement);
  if (index < 0) return;
  event.preventDefault();
  buttons[(index + step + buttons.length) % buttons.length]!.focus();
}
