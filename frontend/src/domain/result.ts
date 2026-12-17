/** How a run ended, in words. These functions describe a record and never decide anything. */
import type { Action, RunRecord } from '../contract/types.ts';
import { actionName, reasonName } from './words.ts';

export type ResultKey = Action | 'STOPPED';

/** The only reading of a result. A fail-safe stop is never counted as an escalation. */
export function resultOf(run: RunRecord): { key: ResultKey; label: string; reason: string } {
  const codes = run.result.reason_codes.map(reasonName).join(', ');
  if (run.decision_origin === 'FAIL_SAFE') return { key: 'STOPPED', label: 'Stopped by fail-safe', reason: codes };
  const action = run.result.recommended_action;
  const reason = codes || (action === 'ESCALATE' ? 'No reason code recorded' : 'No escalation reason applies');
  return { key: action, label: actionName(action), reason };
}

const ACTIONS: readonly string[] = ['PREPARE_DEFENSE', 'RECOMMEND_ACCEPT', 'ESCALATE'];

/** What the model itself proposed, also when the answer was rejected. */
export function modelAnswerOf(run: RunRecord): Action | null {
  if (run.decision?.model_action) return run.decision.model_action;
  if (run.proposed_action !== undefined) return run.proposed_action;
  if (!run.raw_output) return null;
  try {
    const value: unknown = JSON.parse(run.raw_output);
    const action = (value as { recommended_action?: unknown } | null)?.recommended_action;
    return typeof action === 'string' && ACTIONS.includes(action) ? (action as Action) : null;
  } catch {
    return null;
  }
}

/** What the policy rules made of the ledger. Only the hybrid variant records this. */
export const rulesGave = (run: RunRecord): Action | null => run.decision?.action ?? null;

export const calledNoModel = (run: RunRecord): boolean => run.attempts.length === 0;
