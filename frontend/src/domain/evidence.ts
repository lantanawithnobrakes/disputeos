/** Finding what a citation points at. Pure, and shared with the import checks. */
import type { CaseBundle, CaseDocument, EvidenceRef, SourceRow } from '../contract/types.ts';

export interface RecordSource {
  id: string;
  kind: 'Dispute' | 'Order' | 'Payment event' | 'Shipment event' | 'Subscription event';
  row: SourceRow;
}

export function records(item: CaseBundle): RecordSource[] {
  return [
    { id: item.dispute.case_id, kind: 'Dispute' as const, row: item.dispute as unknown as SourceRow },
    ...item.orders.map((row) => ({ id: row.order_id, kind: 'Order' as const, row })),
    ...item.payment_events.map((row) => ({ id: row.event_id, kind: 'Payment event' as const, row })),
    ...item.shipment_events.map((row) => ({ id: row.event_id, kind: 'Shipment event' as const, row })),
    ...item.subscription_events.map((row) => ({ id: row.event_id, kind: 'Subscription event' as const, row })),
  ];
}

export type Target =
  | { ok: true; kind: 'document'; document: CaseDocument; from: number; to: number }
  | { ok: true; kind: 'record'; record: RecordSource; field: string }
  /** A property of a document, such as the time it was written. */
  | { ok: true; kind: 'document-field'; document: CaseDocument; field: string }
  | { ok: false; reason: string };

export function lineRange(lines: string): [number, number] | null {
  const match = /^L(\d+)(?:-L(\d+))?$/.exec(lines);
  if (!match) return null;
  const from = Number(match[1]);
  const to = Number(match[2] ?? match[1]);
  return from >= 1 && to >= from ? [from, to] : null;
}

export function documentLines(document: CaseDocument): string[] {
  return document.content.replace(/\n+$/, '').split('\n');
}

export function resolve(item: CaseBundle, ref: EvidenceRef): Target {
  if (ref.lines !== null) {
    const document = item.documents.find((d) => d.evidence_id === ref.source_id);
    if (!document) return { ok: false, reason: 'no such document' };
    const range = lineRange(ref.lines);
    const lines = documentLines(document);
    if (!range || range[1] > lines.length) return { ok: false, reason: 'no such line' };
    if (ref.quote !== null && !lines.slice(range[0] - 1, range[1]).join('\n').includes(ref.quote))
      return { ok: false, reason: 'the quote is not on these lines' };
    return { ok: true, kind: 'document', document, from: range[0], to: range[1] };
  }
  const record = records(item).find((r) => r.id === ref.source_id);
  const document = item.documents.find((d) => d.evidence_id === ref.source_id);
  if (!record && document) {
    if (ref.field === null || !(ref.field in document)) return { ok: false, reason: 'no such field' };
    return { ok: true, kind: 'document-field', document, field: ref.field };
  }
  if (!record) return { ok: false, reason: 'no such record' };
  if (ref.field === null || !(ref.field in record.row)) return { ok: false, reason: 'no such field' };
  return { ok: true, kind: 'record', record, field: ref.field };
}

/** The place inside a source, as it appears in a link. */
export const placeOf = (ref: EvidenceRef): string => ref.lines ?? ref.field ?? '';
