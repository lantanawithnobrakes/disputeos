/** Simulated reviews, kept in this browser only. Nothing is ever sent anywhere. */
export const REVIEW_KEY = 'disputeos.reviews.v1';
export type Decision = 'CONFIRMED' | 'REJECTED' | 'ESCALATED';

export interface LocalReview {
  run_id: string;
  case_id: string;
  packet_sha256: string;
  decision: Decision;
  reason: string;
  reviewer: string;
  reviewed_at: string;
  simulated: true;
}

/** The backend accepts short identifiers as reviewer names; a login or email is not one. */
export const ALIAS = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;
export const MAX_REASON = 2000;

const isReview = (value: unknown): value is LocalReview => {
  const r = value as Partial<LocalReview> | null;
  return (
    !!r && typeof r.run_id === 'string' && typeof r.case_id === 'string' && typeof r.packet_sha256 === 'string' &&
    ['CONFIRMED', 'REJECTED', 'ESCALATED'].includes(r.decision as string) && typeof r.reason === 'string' &&
    typeof r.reviewer === 'string' && typeof r.reviewed_at === 'string' && r.simulated === true
  );
};

export function parseReviews(text: string | null): LocalReview[] {
  if (!text) return [];
  try {
    const value: unknown = JSON.parse(text);
    return Array.isArray(value) ? value.filter(isReview) : [];
  } catch {
    return [];
  }
}

export function problemsWith(draft: { decision: Decision | null; reason: string; reviewer: string }): string[] {
  const problems: string[] = [];
  if (!draft.decision) problems.push('Choose a decision');
  if (!draft.reason.trim()) problems.push('Write a reason');
  if (!ALIAS.test(draft.reviewer)) problems.push('Use a short alias: letters, digits, dot, dash or underscore');
  return problems;
}

/** Reviews of one run, oldest first. They must match the exact case packet that was read. */
export const historyOf = (all: LocalReview[], runId: string, packet: string): LocalReview[] =>
  all.filter((r) => r.run_id === runId && r.packet_sha256 === packet);

/** Still waiting: nobody has decided, or the latest reviewer passed it on. */
export function isWaiting(all: LocalReview[], runId: string, packet: string): boolean {
  const last = historyOf(all, runId, packet).at(-1);
  return !last || last.decision === 'ESCALATED';
}

/** A stopped run has no recommendation, so agreeing means taking the case over. */
export function decisionName(decision: Decision, stopped: boolean): string {
  if (decision === 'CONFIRMED') return stopped ? 'Taken over by a person' : 'Confirmed';
  return decision === 'REJECTED' ? 'Rejected' : 'Passed on';
}
