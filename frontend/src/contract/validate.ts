/**
 * The checks a data file must pass before it is published or shown. The import script and the
 * tests run all of them; the browser runs the cheap ones again when it loads a file.
 */
import type { CaseBundle, EvidenceRef, ReplayBundle } from './types.ts';
import { CRITERIA, ENTAILMENT, EVALUATION_EXPORT_VERSION, RATIONALE_VERDICTS, type EvaluationExport, type Tally } from './evaluation.ts';
import { resolve } from '../domain/evidence.ts';

export const BUNDLE_VERSIONS = ['0.1.0'];
export const RECORD_VERSIONS = ['0.5.0'];
export const PUBLIC_DATASETS = ['pilot', 'development', 'calibration', 'challenge'];
const SIMULATED_NOTICE =
  'SIMULATED: a test adapter produced these runs. They are not LLM results and say nothing about accuracy, cost or speed.';

/** The texts the backend writes into a replay file. */
export const BACKEND_NOTICES = {
  SIMULATED: SIMULATED_NOTICE,
  REAL_LLM:
    'REAL: a language model produced these runs on synthetic cases. They have not been scored. Any cost shown is an estimate.',
} as const;

/** The texts of published files. The real runs have since been scored by automated checks. */
export const NOTICES = {
  SIMULATED: SIMULATED_NOTICE,
  REAL_LLM:
    'REAL: a language model produced these runs on synthetic cases. Automated checks scored them; no formal evaluation of whether sources support the statements exists. Any cost shown is an estimate.',
} as const;

type Notices = Record<'SIMULATED' | 'REAL_LLM', string>;

/** Version, origin and notice. Cheap enough to repeat in the browser. */
export function checkHeader(bundle: ReplayBundle, notices: Notices = NOTICES): string[] {
  const problems: string[] = [];
  if (!BUNDLE_VERSIONS.includes(bundle.bundle_version))
    problems.push(`unsupported bundle_version ${bundle.bundle_version}`);
  const origin = bundle.execution_origin;
  if (origin !== 'SIMULATED' && origin !== 'REAL_LLM') problems.push(`unknown execution_origin ${origin}`);
  else if (bundle.notice !== notices[origin]) problems.push('the notice does not fit the execution_origin');
  if (!Array.isArray(bundle.runs) || bundle.runs.length === 0) problems.push('the file has no runs');
  if (!Array.isArray(bundle.cases)) problems.push('the file has no cases');
  return problems;
}

function refsOfRun(run: ReplayBundle['runs'][number]['run']): EvidenceRef[] {
  const refs: EvidenceRef[] = [];
  for (const entry of run.ledger?.entries ?? []) {
    refs.push(...entry.evidence_refs, ...(entry.replaces?.evidence_refs ?? []));
  }
  for (const trigger of run.ledger?.triggers ?? []) refs.push(...trigger.evidence_refs);
  for (const claim of run.result.claims) refs.push(...claim.evidence_refs);
  for (const item of run.result.contradictions) refs.push(...item.evidence_refs);
  return refs;
}

const ISO = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$/;

export function checkBundle(bundle: ReplayBundle, notices: Notices = NOTICES): string[] {
  const problems = checkHeader(bundle, notices);
  if (problems.length) return problems;
  const cases = new Map<string, CaseBundle>(bundle.cases.map((c) => [c.case.dispute.case_id, c.case]));
  if (cases.size !== bundle.cases.length) problems.push('a case appears twice');
  const seenRuns = new Set<string>();

  for (const { run, trace } of bundle.runs) {
    const at = run.run_id;
    if (seenRuns.has(at)) problems.push(`${at}: the run appears twice`);
    seenRuns.add(at);
    if (!RECORD_VERSIONS.includes(run.record_version))
      problems.push(`${at}: unsupported record_version ${run.record_version}`);
    if (run.execution_origin !== bundle.execution_origin) problems.push(`${at}: mixed execution_origin`);
    if (run.model_id.startsWith('fake-') !== (run.execution_origin === 'SIMULATED'))
      problems.push(`${at}: model ${run.model_id} does not fit origin ${run.execution_origin}`);
    if (!PUBLIC_DATASETS.includes(run.dataset)) problems.push(`${at}: dataset "${run.dataset}" is not public`);
    if (run.result.run_id !== at || run.result.case_id !== run.case_id)
      problems.push(`${at}: the result belongs to another run`);

    const found = cases.get(run.case_id);
    if (!found) {
      problems.push(`${at}: case ${run.case_id} is not in the file`);
      continue;
    }
    for (const ref of refsOfRun(run)) {
      const target = resolve(found, ref);
      if (!target.ok) problems.push(`${at}: ${ref.source_id} ${ref.field ?? ref.lines}: ${target.reason}`);
    }

    const ids = new Set<string>();
    trace.forEach((span, index) => {
      if (span.run_id !== at) problems.push(`${at}: a span belongs to another run`);
      if (span.sequence !== index) problems.push(`${at}: spans are not in order`);
      if (span.parent_span_id !== null && !ids.has(span.parent_span_id))
        problems.push(`${at}: span ${span.sequence} has no parent`);
      ids.add(span.span_id);
      if (span.kind === 'RUN' && span.execution_origin !== bundle.execution_origin)
        problems.push(`${at}: the run span has another origin`);
    });
    if (trace[0]?.kind !== 'RUN') problems.push(`${at}: the trace does not start with the run`);
  }

  for (const { case: item, policy_cards } of bundle.cases) {
    const id = item.dispute.case_id;
    if (!ISO.test(item.snapshot_at)) problems.push(`${id}: snapshot_at is not a UTC time`);
    if (!policy_cards.length) problems.push(`${id}: no policy card`);
  }
  return problems;
}

export function checkEvaluationHeader(data: EvaluationExport): string[] {
  if (data.export_version !== EVALUATION_EXPORT_VERSION)
    return [`unsupported export_version ${data.export_version}; this build reads ${EVALUATION_EXPORT_VERSION}`];
  const problems: string[] = [];
  if (data.execution_origin !== 'SIMULATED' && data.execution_origin !== 'REAL_LLM')
    problems.push('unknown execution_origin');
  if (data.metadata?.execution_origin !== data.execution_origin) problems.push('mixed execution_origin');
  if (data.ranking !== null) problems.push('an export must not rank variants');
  return problems;
}

export function checkEvaluation(data: EvaluationExport): string[] {
  const problems = checkEvaluationHeader(data);
  if (problems.length) return problems;
  if (data.runs.some((run) => run.execution_origin !== data.execution_origin))
    problems.push('a run has another execution_origin');
  const executed = data.cells.filter((c) => c.status === 'EXECUTED').map((c) => c.run_id);
  if (executed.length !== data.runs.length || data.runs.some((r) => !executed.includes(r.run_id)))
    problems.push('the executed cells and the runs differ');
  if (data.execution_origin === 'SIMULATED' && data.variants.some((v) => v.metrics.length || v.cost))
    problems.push('simulated runs must not be added up');
  // A source that spans several datasets lists them with commas.
  if (data.metadata.sources.some((s) => s.dataset.split(', ').some((name) => !PUBLIC_DATASETS.includes(name))))
    problems.push('a source dataset is not public');
  return [...problems, ...checkExploratory(data), ...checkHoldout(data)];
}

const SEMANTIC_METRICS = ['semantic_support', 'rationale_correctness'];
const isTally = (t: Tally | undefined) =>
  !!t && Number.isInteger(t.hits) && Number.isInteger(t.total) && t.hits >= 0 && t.total > 0 && t.hits <= t.total;

/** Exploratory findings must stay what they are: never a metric, never from an unfit build. */
function checkExploratory(data: EvaluationExport): string[] {
  const problems: string[] = [];
  for (const id of SEMANTIC_METRICS) {
    if (!data.unavailable_metrics.some((m) => m.metric_id === id && m.status === 'NOT_AVAILABLE'))
      problems.push(`${id} must be listed as not available`);
    if (data.variants.some((v) => v.metrics.some((m) => m.metric_id === id))) problems.push(`${id} must not be a measured metric`);
  }
  for (const run of data.runs)
    if (run.statements?.some((s) => s.semantic_support && s.semantic_support !== 'NOT_AVAILABLE'))
      problems.push(`${run.run_id}: a statement carries a formal semantic verdict`);

  const found = data.exploratory_semantic;
  if (found === undefined) return [...problems, 'exploratory_semantic is missing'];
  if (found === null) return problems;
  if (data.execution_origin !== 'REAL_LLM') return [...problems, 'simulated runs must not carry semantic findings'];
  if (found.label !== 'EXPLORATORY' || !found.notice?.startsWith('EXPLORATORY:')) problems.push('findings are not marked exploratory');
  const check = found.calibration;
  // This build has no honest way to present an eligible judge, so it refuses one.
  if (check.eligibility !== 'NOT_ELIGIBLE') problems.push('only a judge that is not eligible can be shown');
  const tallies = [check.approval_agreement, check.exact_agreement, check.false_approvals, found.claims_supported];
  if (!tallies.every(isTally)) problems.push('a count of the findings is not a count');
  if (!(check.critical_false_approvals >= 0 && check.critical_false_approvals <= check.false_approvals.hits))
    problems.push('more critical false approvals than false approvals');
  const verdicts: string[] = [];
  for (const answer of found.answers) {
    const run = data.runs.find((r) => r.run_id === answer.run_id);
    if (!run) problems.push(`findings name an unknown run ${answer.run_id}`);
    for (const [claim, verdict] of Object.entries(answer.claims)) {
      verdicts.push(verdict);
      if (!(ENTAILMENT as readonly string[]).includes(verdict)) problems.push(`unknown claim verdict ${verdict}`);
      if (run?.statements && !run.statements.some((s) => s.where === claim)) problems.push(`${answer.run_id} has no ${claim}`);
    }
    for (const [criterion, verdict] of Object.entries(answer.rationale))
      if (!(CRITERIA as readonly string[]).includes(criterion) || !(RATIONALE_VERDICTS as readonly string[]).includes(verdict))
        problems.push(`unknown rationale criterion or verdict ${criterion}`);
  }
  if (found.claims_supported.total !== verdicts.length || found.claims_supported.hits !== verdicts.filter((v) => v === 'SUPPORTED').length)
    problems.push('the supported-claim count does not match the verdicts');
  return problems;
}

const HOLDOUT_KEYS = ['version', 'frozen_on', 'cases', 'core_cases', 'safety_cases', 'manifest_sha256', 'evaluation_status', 'basis'];

/** Totals only: any other field could describe a held-out case. */
function checkHoldout(data: EvaluationExport): string[] {
  const holdout = data.holdout;
  if (holdout === undefined) return ['holdout is missing'];
  if (holdout === null) return [];
  const problems: string[] = [];
  if (data.execution_origin !== 'REAL_LLM') problems.push('the simulated export must not describe the holdout');
  const extra = Object.keys(holdout).filter((key) => !HOLDOUT_KEYS.includes(key));
  if (extra.length) problems.push(`the holdout summary has fields beyond totals: ${extra.join(', ')}`);
  if (holdout.evaluation_status !== 'NOT_EVALUATED') problems.push('this build shows no holdout result');
  if (holdout.cases !== holdout.core_cases + holdout.safety_cases) problems.push('holdout totals do not add up');
  if (!/^[0-9a-f]{64}$/.test(holdout.manifest_sha256)) problems.push('the holdout manifest hash is malformed');
  return problems;
}

/** Fields that would publish expected answers or reviewer material. */
const PRIVATE_KEY = /^(expected_|reference_label|adjudicat|reviewer_note|label_note|submission_sha256)/i;
const PRIVATE_TEXT: [string, RegExp][] = [
  ['an API key or token', /\b(sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|hf_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})\b/],
  ['a private key', /-----BEGIN [A-Z ]*PRIVATE KEY-----/],
  ['an email address', /[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}/],
  ['a home folder path', /(\/Users\/|\/home\/|[A-Z]:\\\\Users\\\\)/],
];

export function checkNothingPrivate(text: string): string[] {
  const problems = PRIVATE_TEXT.filter(([, pattern]) => pattern.test(text)).map(([name]) => `contains ${name}`);
  const walk = (value: unknown): void => {
    if (Array.isArray(value)) value.forEach(walk);
    else if (value && typeof value === 'object')
      for (const [key, child] of Object.entries(value)) {
        if (PRIVATE_KEY.test(key)) problems.push(`contains the field ${key}`);
        walk(child);
      }
  };
  walk(JSON.parse(text));
  return [...new Set(problems)];
}
