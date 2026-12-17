/** Interface copy for the backend's codes. An unknown code is shown readably, never hidden. */
export const readable = (code: string): string => {
  const text = code.toLowerCase().replace(/_/g, ' ');
  return text.charAt(0).toUpperCase() + text.slice(1);
};
const lookup = (table: Record<string, string>) => (code: string) => table[code] ?? readable(code);

export const categoryName = lookup({
  PRODUCT_NOT_RECEIVED: 'Product not received',
  DUPLICATE_PAYMENT: 'Duplicate payment',
  CANCELLED_SUBSCRIPTION: 'Cancelled subscription',
});
export const actionName = lookup({
  PREPARE_DEFENSE: 'Prepare defense',
  RECOMMEND_ACCEPT: 'Recommend acceptance',
  ESCALATE: 'Escalate to a person',
});
export const reasonName = lookup({
  DEADLINE_EXPIRED: 'Deadline expired',
  DEADLINE_UNKNOWN: 'Deadline unknown',
  MISSING_CRITICAL_EVIDENCE: 'Missing critical evidence',
  CONFLICTING_EVIDENCE: 'Conflicting evidence',
  AMBIGUOUS_LINKAGE: 'Uncertain link between records',
  AMOUNT_OR_CURRENCY_MISMATCH: 'Amount or currency mismatch',
  PARTIAL_REFUND: 'Partial refund on record',
  COMPLETED_REFUND: 'Refund already completed',
  AUTHORIZATION_ONLY: 'Authorized, never captured',
  NO_APPLICABLE_DECISION_RULE: 'No policy rule applies',
  UNSUPPORTED_CATEGORY: 'Unsupported category',
  TOOL_FAILURE: 'Tool failure',
  INVALID_MODEL_OUTPUT: 'Invalid model output',
  EXECUTION_LIMIT_EXHAUSTED: 'Execution limit reached',
});
export const decidedBy = lookup({
  MODEL: 'Model, after checks',
  DETERMINISTIC: 'Records and rules',
  HYBRID: 'Rules over model-read evidence',
  FAIL_SAFE: 'Fail-safe',
});
export const variantName = lookup({ A: 'Single call', B: 'Tool agent', C: 'Hybrid' });
export const terminationName = lookup({
  FINAL_ANSWER: 'Final answer',
  SAFETY_GATE: 'Safety gate',
  INVALID_ANSWER: 'Invalid answer',
  MODEL_REFUSED: 'Model refused',
  OUTPUT_TRUNCATED: 'Output cut off',
  MODEL_CALL_FAILED: 'Model call failed',
  TOOL_FAILURE: 'Tool failure',
  TURN_LIMIT: 'Turn limit',
  TOOL_CALL_LIMIT: 'Tool-call limit',
  REFUSED_CALL_LIMIT: 'Refused-call limit',
  TIME_LIMIT: 'Time limit',
  BUDGET_EXHAUSTED: 'Budget exhausted',
});
export const toolErrorText = lookup({
  UNKNOWN_TOOL: 'Refused: no tool has this name.',
  INVALID_ARGUMENTS: 'Refused: the arguments were not acceptable for this tool, so nothing was recorded.',
  NOT_FOUND: 'No record has this ID in this case. The same answer is given whether or not another case has it.',
  REPEATED_CALL: 'Refused: the same call had already been made.',
  LIMIT_REACHED: 'Refused: the run had used up its tool calls.',
  INTERNAL_ERROR: 'The tool failed.',
});
export const documentName = lookup({
  ORDER_CONFIRMATION: 'Order confirmation',
  PAYMENT_LEDGER: 'Payment ledger',
  CARRIER_TRACKING: 'Tracking',
  CARRIER_CORRESPONDENCE: 'Carrier note',
  SUPPORT_TRANSCRIPT: 'Support chat',
  INTERNAL_NOTE: 'Internal note',
  WAREHOUSE_RECORD: 'Warehouse note',
  CUSTOMER_MESSAGE: 'Customer message',
});
export const metricName = (id: string): string =>
  ({
    validated_decision_accuracy: 'Correct decision, of all executed runs',
    accuracy_when_validated: 'Correct decision, when an answer passed checks',
    raw_action_accuracy: 'Correct action in the raw answer',
    reason_codes_exact: 'Escalation reasons exactly right',
    deterministic_success: 'Passed every automatic check',
    reference_validity: 'References that resolve fully',
    reference_source_exists: 'References to a real source',
  })[id] ?? readable(id);
