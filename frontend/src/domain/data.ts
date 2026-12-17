/** The loaded files, and lookups over them. */
import type {
  CaseBundle, DataIndex, ExecutionOrigin, PolicyCard, ReplayBundle, RunRecord, Scenario, Span, Variant,
} from '../contract/types.ts';
import type { EvaluationExport } from '../contract/evaluation.ts';

export interface RunView {
  replayId: string;
  origin: ExecutionOrigin;
  run: RunRecord;
  trace: Span[];
  item: CaseBundle;
  card: PolicyCard;
}

export interface Dataset {
  index: DataIndex;
  replays: Record<string, ReplayBundle>;
  evaluations: { id: string; title: string; replayId: string; data: EvaluationExport; removed: string[]; withheld: string[] }[];
  scenarios: Scenario[];
  runs: RunView[];
  caseIds: string[];
}

export function buildDataset(
  index: DataIndex,
  replays: Record<string, ReplayBundle>,
  evaluations: Dataset['evaluations'],
  scenarios: Scenario[],
): Dataset {
  const runs: RunView[] = [];
  const caseIds: string[] = [];
  for (const entry of index.replays) {
    const bundle = replays[entry.id];
    if (!bundle) continue;
    for (const { run, trace } of bundle.runs) {
      const found = bundle.cases.find((c) => c.case.dispute.case_id === run.case_id);
      if (!found) continue;
      const card =
        found.policy_cards.find((p) => run.policies.some((r) => r.policy_id === p.policy_id)) ?? found.policy_cards[0]!;
      runs.push({ replayId: entry.id, origin: bundle.execution_origin, run, trace, item: found.case, card });
      if (!caseIds.includes(run.case_id)) caseIds.push(run.case_id);
    }
  }
  return { index, replays, evaluations, scenarios, runs, caseIds };
}

/** One source of runs and one variant: the unit over which anything is counted. */
export interface Scope {
  replayId: string;
  variant: Variant;
}

export function scopes(data: Dataset): (Scope & { origin: ExecutionOrigin; runs: number; key: string })[] {
  const found = new Map<string, Scope & { origin: ExecutionOrigin; runs: number; key: string }>();
  for (const view of data.runs) {
    const key = `${view.replayId}:${view.run.variant_id}`;
    const entry = found.get(key) ?? {
      key, replayId: view.replayId, variant: view.run.variant_id, origin: view.origin, runs: 0,
    };
    entry.runs += 1;
    found.set(key, entry);
  }
  return [...found.values()].sort((a, b) =>
    a.origin === b.origin ? a.variant.localeCompare(b.variant) : a.origin === 'SIMULATED' ? -1 : 1,
  );
}

export function scopeFrom(data: Dataset, key: string | null) {
  const all = scopes(data);
  return (
    all.find((s) => s.key === key) ??
    all.find((s) => s.replayId === data.index.defaultReplay && s.variant === 'C') ??
    all[0]!
  );
}

/** The latest run of each dispute within a scope. */
export function runsIn(data: Dataset, scope: Scope): RunView[] {
  const latest = new Map<string, RunView>();
  for (const view of data.runs) {
    if (view.replayId !== scope.replayId || view.run.variant_id !== scope.variant) continue;
    const held = latest.get(view.run.case_id);
    if (!held || held.run.started_at < view.run.started_at) latest.set(view.run.case_id, view);
  }
  return [...latest.values()];
}

export const runById = (data: Dataset, id: string | null | undefined): RunView | undefined =>
  data.runs.find((view) => view.run.run_id === id);
export const runsOfCase = (data: Dataset, caseId: string): RunView[] =>
  data.runs.filter((view) => view.run.case_id === caseId);
