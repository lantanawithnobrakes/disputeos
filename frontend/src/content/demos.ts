/**
 * The three guided walkthroughs. The sentences are written by hand; what is shown beside
 * them is read from the run. tests/demos.test.ts checks the sentences against the runs.
 */
import type { EvidenceRef } from '../contract/types.ts';

export type Exhibit =
  | { kind: 'claim' }
  | { kind: 'events'; title: string; ids: string[] }
  | { kind: 'source'; ref: EvidenceRef; title: string }
  | { kind: 'change'; requirement: string }
  | { kind: 'requirements'; ids: string[] }
  | { kind: 'chain' }
  | { kind: 'refused'; runId?: string }
  | { kind: 'checks' }
  | { kind: 'runs'; runIds: string[] }
  | { kind: 'result' };

export interface DemoStep {
  stage: 'Business problem' | 'What the system did' | 'The control' | 'Outcome';
  title: string;
  text: string[];
  exhibits: Exhibit[];
  open: { label: string; to: 'investigation' | 'trace' | 'review' | 'lab'; params?: Record<string, string> };
}

export interface Demo {
  id: string;
  runId: string;
  caseId: string;
  title: string;
  summary: string;
  control: string;
  steps: DemoStep[];
}

const line = (source_id: string, lines: string, quote: string | null): EvidenceRef => ({ source_id, field: null, lines, quote });

export const DEMOS: Demo[] = [
  {
    id: 'pnr-308',
    runId: 'RUN-3bd4a74ee0f14472',
    caseId: 'PNR-308',
    title: 'Delivery evidence that conflicts',
    summary: 'Tracking says the parcel arrived before the dispute. A carrier note says that time cannot be trusted.',
    control: 'Evidence grounding',
    steps: [
      {
        stage: 'Business problem',
        title: 'The record says “delivered”. Is that enough?',
        text: [
          'A customer disputes a €129.00 card payment for a heater: it did not come before they called the bank.',
          'Tracking records a delivery 10 hours and 10 minutes before the dispute was opened. On the structured records alone, the merchant could contest the claim.',
        ],
        exhibits: [{ kind: 'claim' }, { kind: 'events', title: 'What the records hold', ids: ['SEV-9289-1', 'SEV-9289-2', 'SEV-9289-3'] }],
        open: { label: 'Open the investigation', to: 'investigation' },
      },
      {
        stage: 'What the system did',
        title: 'Code settled the records, then the documents were read',
        text: [
          'The hybrid design first fills one line per policy requirement from the records. Delivery to the agreed address counts as satisfied.',
          'The model then reads the documents. A support chat shows that the customer has the heater, but not on which day it came. A carrier note says the scanner lost its clock.',
        ],
        exhibits: [
          { kind: 'source', title: 'Support chat', ref: line('EVD-9289-5', 'L5', 'The heater is here now') },
          { kind: 'source', title: 'Carrier technical note', ref: line('EVD-9289-4', 'L6', 'was entered later from memory') },
        ],
        open: { label: 'Open the source line', to: 'investigation', params: { req: 'PNR-R3', src: 'EVD-9289-4', at: 'L6' } },
      },
      {
        stage: 'The control',
        title: 'A settled fact may be disputed, but only with a quoted source, and the change stays visible',
        text: [
          'The model moves the delivery requirement from satisfied to missing. It must quote words that are really on the cited line, or the change is refused.',
          'The earlier entry is kept beside the new one, so a reviewer sees exactly what was overturned and why.',
        ],
        exhibits: [{ kind: 'change', requirement: 'PNR-R3' }],
        open: { label: 'Open the evidence ledger', to: 'investigation', params: { req: 'PNR-R3' } },
      },
      {
        stage: 'Outcome',
        title: 'Escalated to a person, with the next thing to obtain',
        text: [
          'Policy rules in code find a required piece of evidence missing and return “escalate”. No defense is drafted.',
          'This is a business escalation: the analysis worked and found that a person has to decide.',
        ],
        exhibits: [{ kind: 'chain' }, { kind: 'result' }],
        open: { label: 'Try the human review', to: 'review' },
      },
    ],
  },
  {
    id: 'pnr-003',
    runId: 'RUN-a3801a5d1f9943f5',
    caseId: 'PNR-003',
    title: 'A model proposal that contradicts the record',
    summary: 'The carrier returned the parcel to the sender. The scripted model still proposes to contest the claim.',
    control: 'Policy controls',
    steps: [
      {
        stage: 'Business problem',
        title: 'Contesting this claim would be hard to defend',
        text: [
          'A customer disputes a $134.00 payment for a jacket that never arrived.',
          'The carrier tried to deliver once, then returned the parcel to the sender. The promised date had passed.',
        ],
        exhibits: [{ kind: 'claim' }, { kind: 'events', title: 'What the records hold', ids: ['SEV-4688-1', 'SEV-4688-2', 'SEV-4688-3'] }],
        open: { label: 'Open the investigation', to: 'investigation' },
      },
      {
        stage: 'What the system did',
        title: 'The records alone support accepting the claim',
        text: [
          'Code fills the ledger from the records: the carrier confirms non-delivery, and the payment ledger shows no refund.',
          'This walkthrough is scripted: a test adapter plays a model that gets it wrong, to show what the controls do then.',
        ],
        exhibits: [{ kind: 'requirements', ids: ['PNR-R3', 'PNR-R5', 'PNR-R6'] }],
        open: { label: 'Open the evidence ledger', to: 'investigation', params: { req: 'PNR-R5' } },
      },
      {
        stage: 'The control',
        title: 'The established fact is not overwritten',
        text: [
          'The scripted model tries to record that the parcel was delivered, citing the very event that says it was returned. The call is refused and nothing is written.',
          'It then proposes to prepare a defense. The rules over the ledger give the opposite.',
        ],
        exhibits: [{ kind: 'refused' }, { kind: 'checks' }],
        open: { label: 'Open the refused call', to: 'trace', params: { step: '8' } },
      },
      {
        stage: 'Outcome',
        title: 'Stopped, with no recommendation at all',
        text: [
          'Neither side is trusted over the other when only one of them would act. The model’s answer is rejected, and the rules’ answer is not issued in its place.',
          'This is a technical failure, not a business escalation. It is counted and labeled separately, and a person takes the case over.',
        ],
        exhibits: [{ kind: 'chain' }, { kind: 'result' }],
        open: { label: 'Try the manual review', to: 'review' },
      },
    ],
  },
  {
    id: 'pnr-002',
    runId: 'RUN-b18c4b17fd1a4d7a',
    caseId: 'PNR-002',
    title: 'A real model that failed',
    summary: 'A small open-weight model ran the same dispute three ways. All three runs were stopped. This is recorded, not scripted.',
    control: 'Fail-safe and human review',
    steps: [
      {
        stage: 'Business problem',
        title: 'An ordinary dispute, given to a real model',
        text: [
          'A customer says a €249.50 coffee grinder never arrived. The carrier records a delivery, and a support chat in the customer’s account mentions the grinder arriving.',
          'The model was qwen3.5:4b, a small open-weight model, run once per design on free Google Colab hardware.',
        ],
        exhibits: [
          { kind: 'claim' },
          { kind: 'source', title: 'Support chat', ref: line('EVD-4502-4', 'L7', 'the grinder came yesterday') },
        ],
        open: { label: 'Open the investigation', to: 'investigation' },
      },
      {
        stage: 'What the system did',
        title: 'Three designs, three different ways to fail',
        text: [
          'Single call: the answer cited sources in a form that does not exist, and failed 12 structural checks.',
          'Tool agent: it asked for order and shipment events with the transaction ID, then asked for the case again, twice. Hybrid: it read the documents and recorded one assessment, then made four refused attempts to record others.',
        ],
        exhibits: [{ kind: 'runs', runIds: ['RUN-216ed91bbbee455f', 'RUN-fc8c27d82c364230', 'RUN-b18c4b17fd1a4d7a'] }],
        open: { label: 'Open the trace', to: 'trace' },
      },
      {
        stage: 'The control',
        title: 'Every call is checked, and refusals are limited',
        text: [
          'All four refused calls of the hybrid run were about requirements the records had already settled. Nothing they said was written to the ledger.',
          'After more than three refused calls, the run is stopped instead of being left to try again.',
        ],
        exhibits: [{ kind: 'refused' }],
        open: { label: 'Open the trace', to: 'trace', params: { step: '17' } },
      },
      {
        stage: 'Outcome',
        title: 'No recommendation from any of the three',
        text: [
          '3 of 9 planned runs were executed. The other 6 were not run: the experiment stops after two runs in a row end without an answer.',
          'This is a first observation on one dispute with one small model. It is not an accuracy figure and does not rank the designs.',
        ],
        exhibits: [{ kind: 'chain' }, { kind: 'result' }],
        open: { label: 'Open the evaluation lab', to: 'lab' },
      },
    ],
  },
];
