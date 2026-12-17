/**
 * Measures that are computed against expected labels in a way that names them. With one
 * development case per variant, each would give its expected answer away.
 */
export const LABEL_DERIVED_METRICS = [
  'raw_action_accuracy',
  'accuracy_when_validated',
  'reason_codes_exact',
  'required_evidence_cited',
  'safety_trigger_handling',
  'unsafe_recommendation',
  'false_escalation',
  'over_escalation',
  'evidence_acquisition',
  'required_tools_used',
];
