/**
 * The only notes written by hand about a case: a headline, and the width of an uncertain
 * time. Each is tied to one run, and a test checks that the quoted source exists.
 */
import type { EvidenceRef } from '../contract/types.ts';

export interface Annotation {
  runId: string;
  headline?: string;
  uncertainTime?: { eventId: string; days: number; source: EvidenceRef };
}

export const ANNOTATIONS: Annotation[] = [
  {
    runId: 'RUN-3bd4a74ee0f14472',
    headline: 'Escalate to a person: the delivery time cannot be trusted',
    uncertainTime: {
      eventId: 'SEV-9289-3',
      days: 2,
      source: { source_id: 'EVD-9289-4', field: null, lines: 'L6', quote: 'It may be wrong by one or two days.' },
    },
  },
];

export const annotationFor = (runId: string): Annotation | undefined => ANNOTATIONS.find((a) => a.runId === runId);
