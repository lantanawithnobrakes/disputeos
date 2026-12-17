/**
 * The backend's replay file, version 0.1.0, as `disputeos export-replay` writes it.
 * Names stay in snake_case so a field can be searched in both repositories.
 */
export type ExecutionOrigin = 'SIMULATED' | 'REAL_LLM';
export type Variant = 'A' | 'B' | 'C';
export type Action = 'PREPARE_DEFENSE' | 'RECOMMEND_ACCEPT' | 'ESCALATE';
export type Status = 'SATISFIED' | 'MISSING' | 'CONTRADICTED' | 'AMBIGUOUS' | 'UNEVALUATED';
export type AssessedBy = 'DETERMINISTIC' | 'LLM';
export type DecisionOrigin = 'MODEL' | 'DETERMINISTIC' | 'HYBRID' | 'FAIL_SAFE';
export type DecisionSource = 'VALIDATED_OUTPUT' | 'SAFETY_GATE' | 'FAILURE';
export type Category = 'PRODUCT_NOT_RECEIVED' | 'DUPLICATE_PAYMENT' | 'CANCELLED_SUBSCRIPTION';

export interface EvidenceRef {
  source_id: string;
  field: string | null;
  lines: string | null;
  quote: string | null;
}

export interface Dispute {
  tenant_id: string;
  case_id: string;
  transaction_id: string;
  category: Category;
  claim_text: string;
  currency: string;
  disputed_amount_minor: number;
  opened_at: string;
  response_due_at: string | null;
  status: string;
}

/** Orders and events share a few fields; the rest is read generically. */
export type SourceRow = Record<string, string | number | boolean | null> & { case_id: string };
export type Order = SourceRow & {
  order_id: string;
  item_summary: string;
  ordered_at: string;
  promised_delivery_by: string | null;
  source_id: string;
};
export type CaseEvent = SourceRow & {
  event_id: string;
  event_type: string;
  occurred_at: string;
  source_id: string;
};

export interface CaseDocument {
  evidence_id: string;
  document_type: string;
  title: string;
  content: string;
  locator: string;
  sha256: string;
  created_at: string;
}

export interface CaseBundle {
  snapshot_at: string;
  dispute: Dispute;
  payment_events: CaseEvent[];
  orders: Order[];
  shipment_events: CaseEvent[];
  subscription_events: CaseEvent[];
  documents: CaseDocument[];
}

export interface Requirement {
  requirement_id: string;
  supports: Action[];
  description: string;
}

export interface PolicyCard {
  policy_id: string;
  version: string;
  label: string;
  category: Category;
  rule_text: string;
  precedence: string;
  time_rules: string[];
  required_evidence: Requirement[];
  escalation_triggers: { code: string; description: string }[];
  source_url: string;
  access_date: string;
  source_note: string;
}

export interface LedgerEntry {
  requirement_id: string;
  policy_version: string;
  status: Status;
  origin: AssessedBy;
  evidence_refs: EvidenceRef[];
  explanation: string;
  ambiguity: string | null;
  replaces: LedgerEntry | null;
}

export interface Trigger {
  code: string;
  origin: AssessedBy;
  evidence_refs: EvidenceRef[];
  explanation: string;
}

export interface Ledger {
  policy_id: string;
  entries: LedgerEntry[];
  triggers: Trigger[];
}

export interface TokenUsage {
  input_tokens: number;
  output_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
  reasoning_tokens: number | null;
}

export interface Attempt {
  outcome: string;
  duration_ms: number;
  usage: TokenUsage | null;
  reported_model: string | null;
  cost: { charged_microusd: number; basis: string } | null;
  error: string | null;
  request_id?: string | null;
}

export interface Claim {
  statement: string;
  evidence_refs: EvidenceRef[];
  policy_refs: { policy_id: string; item: string }[];
}

export interface RunResult {
  case_id: string;
  run_id: string;
  recommended_action: Action;
  reason_codes: string[];
  claims: Claim[];
  contradictions: { description: string; evidence_refs: EvidenceRef[] }[];
  missing_evidence: { requirement_id: string; note: string }[];
  next_actions: string[];
  draft_response: string | null;
  validation_status: 'PASSED' | 'FAILED' | 'NOT_RUN';
  human_review_required: true;
}

export interface RunRecord {
  tenant_id: string;
  case_id: string;
  record_version: string;
  run_id: string;
  experiment_id: string;
  dataset: string;
  variant_id: Variant;
  variant_version: string;
  execution_origin: ExecutionOrigin;
  model_id: string;
  provider: string;
  local_runtime: {
    server_version: string;
    model_digest: string;
    quantization: string;
    context_tokens: number;
    thinking: boolean;
  } | null;
  prompt_version: string;
  prompt_sha256: string;
  packet_sha256: string;
  config_sha256: string;
  policies: { policy_id: string; version: string }[];
  started_at: string;
  ended_at: string;
  duration_ms: number;
  attempts: Attempt[];
  decision_source: DecisionSource;
  decision_origin: DecisionOrigin;
  issues: string[];
  raw_output: string | null;
  /** Both added by the publication projection, which removes the raw answer. */
  proposed_action?: Action | null;
  raw_output_withheld?: boolean;
  ledger: Ledger | null;
  decision: {
    action: Action;
    origin: 'DETERMINISTIC' | 'HYBRID';
    triggers: Trigger[];
    missing: string[];
    unresolved: string[];
    model_action: Action | null;
  } | null;
  result: RunResult;
}

interface SpanBase {
  run_id: string;
  trace_id: string;
  span_id: string;
  parent_span_id: string | null;
  sequence: number;
  status: 'OK' | 'ERROR';
  start_offset_ms: number;
  duration_ms: number;
}

export interface LedgerChange {
  requirement_id: string;
  before: Status | null;
  after: Status;
  source_ids: string[];
}

export type Span = SpanBase &
  (
    | {
        kind: 'RUN';
        case_id: string;
        variant_id: Variant;
        execution_origin: ExecutionOrigin;
        model_id: string;
        started_at: string;
        termination: string;
        decision_origin: DecisionOrigin;
        decision_source: DecisionSource;
      }
    | {
        kind: 'MODEL_CALL';
        turn: number;
        attempt: number;
        outcome: string;
        error: string | null;
        usage: TokenUsage | null;
        cost: { charged_microusd: number } | null;
        reported_model: string | null;
      }
    | {
        kind: 'TOOL_CALL';
        turn: number;
        call_id: string;
        tool: string;
        arguments: string;
        executed: boolean;
        error: string | null;
        result_sha256: string;
        result_chars: number;
        returned_ids: string[];
      }
    | { kind: 'VALIDATION'; issues: string[] }
    | { kind: 'ASSESSMENT'; origin: AssessedBy; changes: LedgerChange[]; triggers: { code: string; origin: AssessedBy }[] }
    | {
        kind: 'DECISION';
        ledger: LedgerChange[];
        triggers: { code: string; origin: AssessedBy }[];
        unresolved: string[];
        model_action: Action | null;
        action: Action;
        origin: DecisionOrigin;
      }
  );

export interface ReplayBundle {
  bundle_version: string;
  presentation_mode: 'REPLAY';
  execution_origin: ExecutionOrigin;
  notice: string;
  cases: { case: CaseBundle; policy_cards: PolicyCard[] }[];
  runs: { run: RunRecord; trace: Span[] }[];
}

export interface Scenario {
  name: string;
  description: string;
  case_id: string;
  run_id: string;
  termination: string;
}

export interface DataIndex {
  indexVersion: '1';
  defaultReplay: string;
  replays: {
    id: string;
    title: string;
    file: string;
    sha256: string;
    bytes: number;
    executionOrigin: ExecutionOrigin;
    runs: { runId: string; caseId: string; variant: Variant }[];
    /** What the import removed from the backend's file, and that file's hash. */
    removed: string[];
    sourceSha256: string;
  }[];
  evaluations: {
    id: string;
    title: string;
    file: string;
    sha256: string;
    bytes: number;
    executionOrigin: ExecutionOrigin;
    replayId: string;
    removed: string[];
    /** Measures left out because they would give an expected answer away. */
    withheld: string[];
    sourceSha256: string;
  }[];
  scenarios: string | null;
}
