/**
 * The backend's evaluation export, `export_version` 1.1.0 (package `disputeos_eval`).
 * Fields that carry expected answers are optional: the public copy does not have them.
 */
import type { ExecutionOrigin, Variant } from './types.ts';

export const EVALUATION_EXPORT_VERSION = '1.1.0';

export const ENTAILMENT = ['SUPPORTED', 'CONTRADICTED', 'NOT_SUPPORTED', 'CANNOT_JUDGE'] as const;
export const CRITERIA = ['RULE_APPLIED', 'MATERIAL_FACTS_STATED', 'ADVERSE_FACTS_DISCLOSED', 'CONCLUSION_FOLLOWS', 'DRAFT_CONSISTENT'] as const;
export const RATIONALE_VERDICTS = ['PASS', 'FAIL', 'NOT_APPLICABLE', 'CANNOT_JUDGE'] as const;

export interface Tally {
  hits: number;
  total: number;
}

/** What a judge that did not meet its targets said. Never a metric of the system. */
export interface ExploratorySemantic {
  label: 'EXPLORATORY';
  notice: string;
  judge_kind: 'HUMAN' | 'LLM';
  judge_name: string;
  judge_model_digest: string | null;
  judge_inference_configuration: 'NOT_AVAILABLE';
  reviewer_kind: 'HUMAN' | 'LLM';
  reviewer_name: string;
  calibration: {
    eligibility: 'NOT_ELIGIBLE';
    thresholds_met: boolean;
    threshold_results: Record<string, boolean>;
    approval_agreement: Tally;
    exact_agreement: Tally;
    false_approvals: Tally;
    critical_false_approvals: number;
    abstentions: number;
    not_judged: number;
  };
  claims_supported: Tally;
  answers: {
    run_id: string;
    claims: Record<string, (typeof ENTAILMENT)[number]>;
    rationale: Partial<Record<(typeof CRITERIA)[number], (typeof RATIONALE_VERDICTS)[number]>>;
  }[];
  limitations: string[];
}

/** Totals about the private test set, as the owner states them. */
export interface HoldoutSummary {
  version: string;
  frozen_on: string;
  cases: number;
  core_cases: number;
  safety_cases: number;
  manifest_sha256: string;
  evaluation_status: 'NOT_EVALUATED';
  basis: string;
}

export interface Aggregate {
  metric_id: string;
  status: 'MEASURED' | 'NOT_AVAILABLE';
  hits: number | null;
  total: number | null;
  rate: number | null;
  runs_passed: number;
  runs_failed: number;
  runs_not_applicable: number;
  runs_not_available: number;
  runs_evaluator_error: number;
}

export interface MetricDefinition {
  metric_id: string;
  group: 'decision' | 'answer' | 'safety' | 'execution' | 'trajectory';
  better: 'HIGHER' | 'LOWER';
  unit: string;
  definition: string;
}

export interface EvaluationCell {
  case_id: string;
  variant_id: Variant;
  category: string;
  suite: 'CORE' | 'SAFETY';
  status: 'EXECUTED' | 'NOT_RUN';
  run_id: string | null;
  reason: string | null;
  expected_action?: string;
}

export interface VariantSummary {
  variant_id: Variant;
  planned: number;
  executed: number;
  not_run: number;
  outcomes: Record<string, number>;
  metrics_status: 'MEASURED' | 'WITHHELD_SIMULATED' | 'NOT_RUN';
  metrics: Aggregate[];
  cost: {
    input_tokens: number | null;
    output_tokens: number | null;
    model_calls: number;
    tool_calls: number;
    median_duration_ms: number | null;
    total_duration_ms: number;
    tokens_per_correct_decision: number | null;
  } | null;
}

export interface EvaluationExport {
  export_version: string;
  evaluation_version: string;
  execution_origin: ExecutionOrigin;
  notice: string;
  metadata: {
    execution_origin: ExecutionOrigin;
    model_id: string;
    provider: string;
    benchmark_version: string;
    label_status: Record<string, number>;
    sources: {
      experiment_id: string;
      dataset: string;
      started_at: string | null;
      runs_planned: number;
      runs_saved: number;
      stopped_early: string | null;
      platform?: string | null;
      files: Record<string, string>;
    }[];
  };
  models: { model_id: string; digest: string | null; status: string; reason: string }[];
  metric_definitions: MetricDefinition[];
  unavailable_metrics: { metric_id: string; status: 'NOT_AVAILABLE'; reason: string }[];
  cells: EvaluationCell[];
  runs: {
    run_id: string;
    case_id: string;
    variant_id: Variant;
    execution_origin: ExecutionOrigin;
    outcome: string;
    termination?: string;
    /** In the backend's export only: model text, which the public copy drops. */
    statements?: { where: string; semantic_support?: string }[];
  }[];
  variants: VariantSummary[];
  comparisons: {
    first: Variant;
    second: Variant;
    cases_planned: number;
    cases_compared: number;
    interpretation: 'DESCRIPTIVE_ONLY' | 'SUFFICIENT_PAIRS';
  }[];
  ranking: null;
  limitations: string[];
  /** Null for simulated runs. */
  exploratory_semantic: ExploratorySemantic | null;
  holdout: HoldoutSummary | null;
}
