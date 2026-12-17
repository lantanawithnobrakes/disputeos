/** Planned, executed, failed and not-run counts of one evaluation export. */
import type { EvaluationCell, EvaluationExport } from '../contract/evaluation.ts';

export const FAILED_OUTCOMES = ['INVALID_MODEL_OUTPUT', 'EXECUTION_FAILURE'];

export function coverageOf(data: EvaluationExport) {
  const outcome = new Map(data.runs.map((r) => [r.run_id, r.outcome]));
  const executed = data.cells.filter((c) => c.status === 'EXECUTED');
  const rows = new Map<string, EvaluationCell[]>();
  for (const cell of data.cells) rows.set(cell.case_id, [...(rows.get(cell.case_id) ?? []), cell]);
  return {
    planned: data.cells.length,
    executed: executed.length,
    failed: executed.filter((c) => FAILED_OUTCOMES.includes(outcome.get(c.run_id!) ?? '')).length,
    validated: executed.filter((c) => outcome.get(c.run_id!) === 'VALIDATED_DECISION').length,
    gated: executed.filter((c) => outcome.get(c.run_id!) === 'SAFETY_GATE').length,
    notRun: data.cells.length - executed.length,
    rows: [...rows].map(([caseId, cells]) => ({ caseId, cells })),
    outcomeOf: (cell: EvaluationCell) => outcome.get(cell.run_id ?? '') ?? null,
  };
}
