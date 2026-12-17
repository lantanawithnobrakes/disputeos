import type { Action, LedgerEntry, Requirement } from '../contract/types.ts';

/** True when a model disputed something that the records had already answered. */
export const isDispute = (entry: LedgerEntry): boolean =>
  entry.replaces !== null && entry.replaces.status !== 'UNEVALUATED';

/** Groups the ledger by the action each requirement supports. It returns no action. */
export function requirementSets(requirements: Requirement[], entries: LedgerEntry[]) {
  const byId = new Map(entries.map((e) => [e.requirement_id, e]));
  return (['PREPARE_DEFENSE', 'RECOMMEND_ACCEPT'] as Action[]).map((action) => {
    const statuses = requirements
      .filter((r) => r.supports.includes(action))
      .map((r) => ({ id: r.requirement_id, status: byId.get(r.requirement_id)?.status ?? ('UNEVALUATED' as const) }));
    return {
      action,
      statuses,
      met: statuses.filter((s) => s.status === 'SATISFIED').length,
      ruledOut: statuses.some((s) => s.status === 'CONTRADICTED'),
    };
  });
}
