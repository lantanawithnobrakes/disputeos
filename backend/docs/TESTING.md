# Testing

```bash
python -m pytest
```

One test is an **expected failure**: the checks accept a statement that reverses its source. It is kept to show the
limit of the checks.

Tests that read the private reference labels, the judge calibration material or cases that are not published cannot run
here. They were removed from this copy instead of being skipped, because some of them state reference answers. Tests
that loop over datasets run on the 17 published cases only, so they check less than in the private repository.

## Changed for this release

Three scripted demonstrations are not published: all three ran on the case that the real model ran on,
and this repository states no expected action for that case. The tests that need a script for it use
`tests/pilot_script.py`, which takes the action from the policy code at run time.

## Removed from this release

| Test | Reason |
|---|---|
| `tests/test_labels.py` (whole file) | needs reference labels |
| `tests/test_benchmark.py` (whole file) | needs reference labels and benchmark manifests |
| `tests/test_colab_package.py` (whole file) | tests execution tooling that is not published |
| `tests/test_cli.py::test_inspect_shows_sources_but_not_the_label` | needs reference labels |
| `tests/test_cli.py::test_review_label_is_explicitly_marked` | needs reference labels |
| `tests/test_experiment.py::test_grounded_rationales_pass_the_output_checks` | needs reference labels |
| `tests/test_experiment.py::test_no_label_content_reaches_a_prompt` | needs reference labels |
| `tests/test_pilot_dataset.py::test_twelve_cases_cover_every_category_and_action` | needs reference labels |
| `tests/test_pilot_dataset.py::test_every_case_is_a_distinct_scenario` | needs reference labels |
| `tests/test_pilot_dataset.py::test_pilot_contains_a_partial_refund` | states what distinguishes particular cases |
| `tests/test_pilot_dataset.py::test_pilot_contains_a_delivery_to_another_address` | states what distinguishes particular cases |
| `tests/test_pilot_dataset.py::test_pilot_contains_an_authorization_without_settlement` | states what distinguishes particular cases |
| `tests/test_pilot_dataset.py::test_pilot_covers_each_cancellation_timing` | states what distinguishes particular cases |
| `tests/test_validation_closeout.py::test_label_conflict_cannot_repeat_a_source` | needs reference labels |
| `tests/test_variant_a.py::test_gates_escalate_without_calling_the_model` | needs cases that are not published |
| `tests/test_variant_a.py::test_document_text_stays_data_inside_the_packet` | needs cases that are not published |
| `tests/test_variant_b.py::test_labels_are_out_of_reach` | needs reference labels |
| `tests/test_variant_c.py::test_experiment_reports_decision_origins_and_skipped_calls` | needs cases that are not published |
| Most of `tests/test_evaluation.py` | needs reference labels or judge material |

## Not covered publicly

- Scoring of runs against reference labels, paired comparison and the published evaluation files.
- Judge calibration, eligibility and the import of judgments.
- Label validation and benchmark manifests.
