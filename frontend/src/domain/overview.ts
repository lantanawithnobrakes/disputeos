/** Totals over one scope, and the places where a control changed an outcome. */
import type { RunView } from './data.ts';
import { secondsLeft, totalsByCurrency } from './format.ts';
import { isDispute } from './ledger.ts';
import { calledNoModel, modelAnswerOf, resultOf, rulesGave, type ResultKey } from './result.ts';
import { actionName, reasonName, terminationName } from './words.ts';

export interface Intervention {
  view: RunView;
  happened: string;
  control: string;
}

export function interventionOf(view: RunView): Intervention | null {
  const { run, trace } = view;
  const model = modelAnswerOf(run);
  const rules = rulesGave(run);
  if (resultOf(run).key === 'STOPPED') {
    const end = trace.find((s) => s.kind === 'RUN');
    const happened =
      model && rules && model !== rules
        ? `The model said “${actionName(model)}”; the records gave “${actionName(rules)}”`
        : model
          ? `The model said “${actionName(model)}”, and the answer failed its checks`
          : `The run ended early: ${terminationName(end?.kind === 'RUN' ? end.termination : 'unknown').toLowerCase()}`;
    return { view, happened, control: 'No recommendation was issued' };
  }
  if (run.decision_source === 'SAFETY_GATE' && calledNoModel(run))
    return { view, happened: run.result.reason_codes.map(reasonName).join(', '), control: 'Escalated before any model call' };
  if (model && rules && model !== rules)
    return { view, happened: `The model said “${actionName(model)}”`, control: `The rules returned “${actionName(rules)}”` };
  if (run.result.recommended_action === 'ESCALATE' && run.ledger?.entries.some(isDispute))
    return { view, happened: 'A document disputed what a record showed', control: 'The settled record did not stand' };
  return null;
}

export function overviewOf(views: RunView[]) {
  const results: Record<ResultKey, number> = { ESCALATE: 0, PREPARE_DEFENSE: 0, RECOMMEND_ACCEPT: 0, STOPPED: 0 };
  const categories = new Map<string, number>();
  for (const view of views) {
    results[resultOf(view.run).key] += 1;
    const category = view.item.dispute.category;
    categories.set(category, (categories.get(category) ?? 0) + 1);
  }
  const dated = views
    .map((view) => ({ view, left: secondsLeft(view.item.snapshot_at, view.item.dispute.response_due_at) }))
    .filter((x): x is { view: RunView; left: number } => x.left !== null)
    .sort((a, b) => a.left - b.left);
  return {
    disputes: views.length,
    results,
    categories: [...categories].map(([category, n]) => ({ category, n })).sort((a, b) => b.n - a.n),
    totals: totalsByCurrency(
      views.map((v) => ({ currency: v.item.dispute.currency, minor: v.item.dispute.disputed_amount_minor })),
    ),
    shortest: dated[0]?.view ?? null,
    unknownDeadlines: views.length - dated.length,
    interventions: views.map(interventionOf).filter((x): x is Intervention => x !== null),
  };
}
