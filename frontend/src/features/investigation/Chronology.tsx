import { useEffect, useRef, useState } from 'react';
import type { CaseBundle } from '../../contract/types.ts';
import { annotationFor } from '../../content/annotations.ts';
import { BASE, HEIGHT, LANES_Y, LEFT, RIGHT, WIDTH, layout, type ChronEvent } from '../../domain/chronology.ts';
import { clock, day, stamp } from '../../domain/format.ts';
import { Panel } from '../../ui/ui.tsx';

export function Chronology({ item, runId, onOpen }: { item: CaseBundle; runId: string; onOpen: (id: string) => void }) {
  const [picked, setPicked] = useState<number | null>(null);
  const chart = layout(item);
  const annotation = annotationFor(runId)?.uncertainTime;
  const unsure = annotation && chart.events.find((e) => e.id === annotation.eventId);
  const laneOf = (e: ChronEvent) => chart.lanes[e.lane]!;
  const selected = picked === null ? null : chart.points[picked];
  const wrap = useRef<HTMLDivElement>(null);
  const openedX = chart.markers.find((m) => m.kind === 'opened')?.x ?? WIDTH;
  // Where the chart is wider than the screen, start around the day the dispute was opened.
  useEffect(() => {
    const box = wrap.current;
    if (box && box.scrollWidth > box.clientWidth) box.scrollLeft = (openedX / WIDTH) * box.scrollWidth - box.clientWidth * 0.55;
  }, [openedX]);
  const describe = (e: ChronEvent) => `${laneOf(e)}: ${e.label}, ${stamp(e.time, true)} UTC`;

  return (
    <Panel title="Chronology" end="All times UTC, as recorded by each source" flush>
      <div className="chronwrap" ref={wrap}>
        <svg className="chron" viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="group" aria-label="Dispute chronology. Each point is a button; the same events are listed below.">
          <defs>
            <pattern id="unsure" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <rect width="6" height="6" fill="#fcf2df" />
              <path d="M0 0v6" stroke="#c67a00" strokeWidth="1.6" />
            </pattern>
          </defs>
          {chart.lanes.map((name, i) => (
            <g key={name}>
              <text x="16" y={LANES_Y[i]! + 4}>{name}</text>
              <path d={`M${LEFT} ${LANES_Y[i]}H${RIGHT}`} stroke="#e2e5eb" />
            </g>
          ))}
          {chart.ticks.map((t) => (
            <g key={t.x}>
              <path d={`M${t.x} ${BASE}v4`} stroke="#c6ccd7" />
              <text className="m num" x={t.x} y={BASE + 18} textAnchor="middle">{t.label}</text>
            </g>
          ))}
          <path d={`M${LEFT} ${BASE}H${RIGHT}`} stroke="#c6ccd7" />
          {chart.markers.map((m) => (
            <g key={m.kind}>
              <path
                d={`M${m.x} 36V${BASE}`}
                stroke={m.kind === 'opened' ? '#141a25' : '#626c7d'}
                strokeWidth={m.kind === 'opened' ? 2 : 1}
                strokeDasharray={m.kind === 'promised' ? '3 3' : undefined}
              />
              <text className={m.kind === 'opened' ? 't' : undefined} x={m.x + (m.anchor === 'start' ? 5 : -5)} y={14 + m.row * 14} textAnchor={m.anchor}>
                {m.text}
              </text>
            </g>
          ))}
          {unsure && annotation ? (
            <rect
              x={chart.x(Date.parse(unsure.time) - annotation.days * 86_400_000)}
              y={LANES_Y[1]! - 11}
              width={chart.x(Date.parse(unsure.time) + annotation.days * 86_400_000) - chart.x(Date.parse(unsure.time) - annotation.days * 86_400_000)}
              height="22"
              rx="4"
              fill="url(#unsure)"
              stroke="#c67a00"
              opacity="0.85"
            >
              <title>Uncertain time: {annotation.source.quote}</title>
            </rect>
          ) : null}
          {chart.points.map((p, i) => (
            <g
              key={p.events[0]!.id}
              className={picked === i ? 'pt on' : 'pt'}
              tabIndex={0}
              role="button"
              aria-pressed={picked === i}
              aria-label={p.events.map(describe).join('; ')}
              onClick={() => setPicked(picked === i ? null : i)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  setPicked(picked === i ? null : i);
                }
              }}
            >
              <title>{p.events.map((e) => `${e.id}: ${describe(e)}`).join('\n')}</title>
              <circle cx={p.x} cy={p.y} r="5" />
              {p.label ? (
                <text x={p.label.x} y={p.label.y} textAnchor={p.label.anchor}>{p.label.text}</text>
              ) : null}
            </g>
          ))}
        </svg>
      </div>
      <div className="chronfoot" aria-live="polite">
        <span className="narrow-only sec">Scroll the chart sideways to see the other dates.</span>
        {selected ? (
          selected.events.map((e) => (
            <span key={e.id}>
              <b>{e.label}</b> <span className="sec">{stamp(e.time, true)} UTC</span>{' '}
              <button type="button" className="cite" onClick={() => onOpen(e.id)}>{e.id}</button>
            </span>
          ))
        ) : (
          <span className="sec">Select a point to see its time and open its source.</span>
        )}
        {unsure && annotation ? (
          <span className="sec">
            Hatched: the delivery recorded on {day(unsure.time)}, {clock(unsure.time)}, “{annotation.source.quote}”
          </span>
        ) : null}
      </div>
      <details className="chronlist">
        <summary style={{ padding: '8px 16px' }}>Show all {chart.events.length} events as a list</summary>
        <div className="scroll">
          <table className="stack-cards">
            <thead>
              <tr><th>Time (UTC)</th><th>Lane</th><th>Event</th><th>Source</th></tr>
            </thead>
            <tbody>
              {chart.events.map((e) => (
                <tr key={e.id}>
                  <td className="num nowrap">{stamp(e.time, true)}</td>
                  <td data-label="Lane">{laneOf(e)}</td>
                  <td>{e.label}</td>
                  <td><button type="button" className="cite" onClick={() => onOpen(e.id)}>{e.id}</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </Panel>
  );
}
