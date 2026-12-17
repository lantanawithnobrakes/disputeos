import type { RunView } from './data.ts';
import { secondsLeft } from './format.ts';
import { resultOf, type ResultKey } from './result.ts';

export type ResultFilter = 'all' | 'escalated' | 'ready' | 'stopped';
export const RESULT_FILTERS: ResultFilter[] = ['all', 'escalated', 'ready', 'stopped'];

export interface QueueFilters {
  result: ResultFilter;
  type: string;
  q: string;
}

/** Unknown deadlines first, then the least time left at each case's snapshot. */
export function byUrgency(a: RunView, b: RunView): number {
  const left = (v: RunView) => secondsLeft(v.item.snapshot_at, v.item.dispute.response_due_at) ?? -Infinity;
  return left(a) - left(b) || a.run.case_id.localeCompare(b.run.case_id);
}

const BUCKET: Record<ResultKey, ResultFilter> = {
  ESCALATE: 'escalated',
  PREPARE_DEFENSE: 'ready',
  RECOMMEND_ACCEPT: 'ready',
  STOPPED: 'stopped',
};
export const bucketOf = (view: RunView): ResultFilter => BUCKET[resultOf(view.run).key];

export function matchesSearch(view: RunView, q: string): boolean {
  const needle = q.trim().toLowerCase();
  if (!needle) return true;
  const { dispute, orders } = view.item;
  return [dispute.case_id, dispute.transaction_id, ...orders.map((o) => o.order_id)].some((id) =>
    id.toLowerCase().includes(needle),
  );
}

export function filterQueue(views: RunView[], filters: QueueFilters) {
  const matching = views.filter(
    (v) => matchesSearch(v, filters.q) && (filters.type === 'all' || v.item.dispute.category === filters.type),
  );
  const counts: Record<ResultFilter, number> = { all: matching.length, escalated: 0, ready: 0, stopped: 0 };
  for (const view of matching) counts[bucketOf(view)] += 1;
  const rows = matching.filter((v) => filters.result === 'all' || bucketOf(v) === filters.result).sort(byUrgency);
  return { rows, counts };
}
