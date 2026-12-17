/** Places a case's events on a time axis. Pure, so that the layout can be tested. */
import type { CaseBundle } from '../contract/types.ts';
import { clock, day, money } from './format.ts';
import { documentName, readable } from './words.ts';

export interface ChronEvent {
  id: string;
  time: string;
  lane: number;
  label: string;
}
export interface Point {
  x: number;
  y: number;
  events: ChronEvent[];
  label: { text: string; x: number; y: number; anchor: 'start' | 'end' | 'middle' } | null;
}
export interface Marker {
  x: number;
  kind: 'opened' | 'snapshot' | 'promised' | 'due';
  text: string;
  row: number;
  anchor: 'start' | 'end';
}

export const WIDTH = 1170;
export const LEFT = 132;
export const RIGHT = 1140;
export const LANES_Y = [58, 102, 146];
export const BASE = 176;
export const HEIGHT = 202;
const CHAR = 6.3;

export function eventsOf(item: CaseBundle): { lanes: string[]; events: ChronEvent[] } {
  const second = item.subscription_events.length && !item.shipment_events.length ? 'Subscription' : 'Shipment';
  const events: ChronEvent[] = [
    ...item.payment_events.map((e) => ({
      id: e.event_id,
      time: e.occurred_at,
      lane: 0,
      label:
        typeof e.amount_minor === 'number' && /SETTLED|REFUND/.test(e.event_type)
          ? `${readable(e.event_type)} ${money(e.amount_minor, String(e.currency))}`
          : readable(e.event_type),
    })),
    ...[...item.shipment_events, ...item.subscription_events].map((e) => ({
      id: e.event_id,
      time: e.occurred_at,
      lane: 1,
      label: readable(e.event_type),
    })),
    ...item.documents.map((d) => ({
      id: d.evidence_id,
      time: d.created_at,
      lane: 2,
      label: documentName(d.document_type),
    })),
  ];
  events.sort((a, b) => a.time.localeCompare(b.time) || a.id.localeCompare(b.id));
  return { lanes: ['Payment', second, 'Documents'], events };
}

const DAY = 86_400_000;

export function layout(item: CaseBundle) {
  const { lanes, events } = eventsOf(item);
  const promised = item.orders.find((o) => o.promised_delivery_by)?.promised_delivery_by ?? null;
  const marks = [
    { kind: 'opened' as const, time: item.dispute.opened_at, text: `Dispute opened ${day(item.dispute.opened_at)}, ${clock(item.dispute.opened_at)}` },
    { kind: 'snapshot' as const, time: item.snapshot_at, text: `Snapshot ${day(item.snapshot_at)}` },
    ...(promised ? [{ kind: 'promised' as const, time: promised, text: `Promised by ${day(promised)}` }] : []),
  ];
  const times = [...events.map((e) => e.time), ...marks.map((m) => m.time), ...item.orders.map((o) => o.ordered_at)].map(Date.parse);
  const first = Math.floor(Math.min(...times) / DAY) * DAY;
  const last = (Math.floor(Math.max(...times) / DAY) + 1) * DAY;
  const x = (time: string | number) => {
    const t = typeof time === 'number' ? time : Date.parse(time);
    return Math.round((LEFT + ((RIGHT - LEFT) * (t - first)) / (last - first)) * 10) / 10;
  };

  const days = Math.round((last - first) / DAY);
  const step = [1, 2, 3, 7, 14, 30, 61, 91, 183].find((s) => days / s <= 14) ?? 365;
  const ticks: { x: number; label: string }[] = [];
  for (let n = 0; n <= days; n += step) {
    const iso = new Date(first + n * DAY).toISOString();
    ticks.push({ x: x(first + n * DAY), label: day(iso, days > 200) });
  }

  // Events closer than a marker's width share one point; the detail lists them all.
  const points: Point[] = [];
  for (let lane = 0; lane < 3; lane += 1) {
    for (const event of events.filter((e) => e.lane === lane)) {
      const at = x(event.time);
      const held = points.at(-1);
      if (held && held.y === LANES_Y[lane] && at - held.x < 12) held.events.push(event);
      else points.push({ x: at, y: LANES_Y[lane]!, events: [event], label: null });
    }
  }
  const taken: { y: number; from: number; to: number }[] = points.map((p) => ({ y: p.y, from: p.x - 7, to: p.x + 7 }));
  for (const point of points) {
    const main = point.events.at(-1)!;
    const text = point.events.length > 1 ? `${main.label} +${point.events.length - 1}` : main.label;
    const width = text.length * CHAR;
    const options = [
      { x: point.x + 10, y: point.y + 4, anchor: 'start' as const, from: point.x + 9, to: point.x + 10 + width, row: point.y },
      { x: point.x - 10, y: point.y + 4, anchor: 'end' as const, from: point.x - 10 - width, to: point.x - 9, row: point.y },
      { x: point.x, y: point.y + 20, anchor: 'middle' as const, from: point.x - width / 2, to: point.x + width / 2, row: point.y + 16 },
    ];
    const free = options.find(
      (o) => o.from >= LEFT - 6 && o.to <= WIDTH - 2 && !taken.some((t) => t.y === o.row && o.from < t.to && t.from < o.to),
    );
    if (free) {
      taken.push({ y: free.row, from: free.from, to: free.to });
      point.label = { text, x: free.x, y: free.y, anchor: free.anchor };
    }
  }

  const used: { row: number; from: number; to: number }[] = [];
  const markers: Marker[] = marks
    .map((m) => ({ ...m, x: x(m.time) }))
    .sort((a, b) => a.x - b.x)
    .map((m) => {
      const width = m.text.length * CHAR;
      for (const row of [0, 1]) {
        for (const anchor of ['start', 'end'] as const) {
          const from = anchor === 'start' ? m.x + 5 : m.x - 5 - width;
          const to = from + width;
          if (from < 2 || to > WIDTH - 2 || used.some((u) => u.row === row && from < u.to + 8 && u.from < to + 8)) continue;
          used.push({ row, from, to });
          return { x: m.x, kind: m.kind, text: m.text, row, anchor };
        }
      }
      return { x: m.x, kind: m.kind, text: m.text, row: 2, anchor: 'end' as const };
    });

  return { lanes, events, points, markers, ticks, x };
}
