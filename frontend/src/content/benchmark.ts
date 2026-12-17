/**
 * Status of the benchmark. These are totals only, stated by the project owner or by the
 * backend's public dataset card. No case of the holdout set is in this repository.
 */
export const HOLDOUT = {
  name: 'Independent holdout v1.0',
  frozenOn: '17 December 2026',
  cases: 48,
  core: 30,
  safety: 18,
  approvedLabels: 48,
  policy: 'DEMO_POLICY 0.3.1',
  checks: 'Structural, blind and freeze validation passed under the pinned Pydantic environment.',
  adjudication: 'Adjudication was AI-assisted. It is not certification by an industry expert.',
  source: 'Aggregate metadata stated by the project owner on 17 December 2026.',
};

/** From the project's dataset card, version 0.3.1. */
export const DEVELOPMENT_SETS = [
  { name: 'Pilot', cases: '12', labels: 'Approved by an independent reviewer for development use' },
  { name: 'Development', cases: '60', labels: 'Proposed' },
  { name: 'Calibration', cases: '30', labels: 'Proposed' },
  { name: 'Challenge', cases: '22, plus malformed inputs', labels: 'Proposed' },
];
