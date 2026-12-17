"""Variant B with scripted fakes. These tests show the loop and its limits, not quality."""

import copy
import hashlib
import json
import subprocess
import sys
import time

import pytest

import disputeos.tools as tools
from conftest import TENANT
from disputeos.budget import Budget, reservation_tokens
from disputeos.cli import main
from disputeos.experiment import ExperimentConfig, load_config, load_runs, run_experiment
from disputeos.llm import (
    FakeLLM,
    FinishReason,
    LLMRejected,
    LLMResponse,
    LLMTimeout,
    LLMUnavailable,
    ToolCall,
)
from disputeos.loader import CASE_DIRS, REPO_ROOT, DataError, load_dataset, load_packet
from disputeos.prompt import build_prompt, packet_data
from disputeos.results import TokenUsage
from disputeos.scenarios import CONFIG_FILES, Step, load_scenarios, respond, run_scenario
from disputeos.tools import TOOLS, ToolBox
from disputeos.trace import check_trace, load_traces
from disputeos.variant_b import run_variant_b
from pilot_script import ACTION, AGENT_SCRIPT as SCRIPT

AGENT_CONFIG = CONFIG_FILES["B"]
CONFIG = load_config(AGENT_CONFIG).variant
SCENARIOS = {scenario.name: scenario for scenario in load_scenarios()}
OPEN = Step(calls=(("get_case", {}), ("get_policy", {})))
ANSWER = SCRIPT[-1].answer


class SlowFake(FakeLLM):
    """Answers after a fixed delay, whatever limit it was given."""

    delay = 0.2

    def complete(self, request):
        time.sleep(self.delay)
        return super().complete(request)


def run(*script, case_id="PNR-002", dataset="pilot", fake=FakeLLM, budget=None, **limits):
    """Run one case against a script of steps, responses or errors."""
    steps = [respond(n, s) if isinstance(s, Step) else s for n, s in enumerate(script, start=1)]
    client = fake(steps)
    packet = load_packet(TENANT, case_id, CASE_DIRS[dataset])
    result = run_variant_b(
        packet,
        client,
        CONFIG.model_copy(update=limits),
        experiment_id="EXP-test",
        dataset=dataset,
        sleep=lambda _: None,
        budget=budget,
    )
    check_trace(result.trace)
    return result, client


def calls(*items):
    return Step(calls=items)


def box(case_id="PNR-001", dataset="pilot"):
    return ToolBox(load_packet(TENANT, case_id, CASE_DIRS[dataset]))


def use(toolbox, name, arguments="{}"):
    text = arguments if isinstance(arguments, str) else json.dumps(arguments)
    return toolbox.run(ToolCall(call_id="c", name=name, arguments=text))


def assert_escalated(result, termination, code):
    """No stopped run may leave a recommendation behind."""
    final = result.record.result
    assert result.trace[0].termination == termination
    assert (final.recommended_action, final.reason_codes) == ("ESCALATE", (code,))
    assert final.draft_response is None and final.human_review_required is True
    assert final.validation_status != "PASSED"
    assert result.record.decision_source == "FAILURE" and result.record.issues


def tool_errors(result):
    return [span.error for span in result.trace if span.kind == "TOOL_CALL"]


# --- The loop ---------------------------------------------------------------------


def test_agent_reads_selectively_and_answers_from_what_it_read():
    result, client = run(*SCRIPT)
    record = result.record
    assert record.result.recommended_action == ACTION
    assert record.result.validation_status == "PASSED"
    assert record.result.human_review_required is True
    assert (record.variant_id, record.execution_origin) == ("B", "SIMULATED")
    assert len(record.attempts) == len(client.requests) == 4
    # Two of the four documents were never sent to the model.
    sent = "".join(request.model_dump_json() for request in client.requests)
    assert "espresso" in sent and "one-time delivery code" not in sent


def test_replies_answer_each_call_in_order_and_stay_in_the_conversation():
    _, client = run(*SCRIPT)
    assert [len(request.turns) for request in client.requests] == [0, 1, 2, 3]
    for earlier, later in zip(client.requests, client.requests[1:]):
        assert later.turns[: len(earlier.turns)] == earlier.turns
        assert (later.system, later.user) == (earlier.system, earlier.user)
        assert later.tools == earlier.tools
    second = client.requests[2].turns[1]
    assert [c.name for c in second.tool_calls] == [
        "get_payment_events",
        "get_order_events",
        "get_shipment_events",
    ]
    assert [r.call_id for r in second.replies] == [c.call_id for c in second.tool_calls]
    assert [json.loads(r.content)["tool"] for r in second.replies] == [
        c.name for c in second.tool_calls
    ]


@pytest.mark.parametrize("name", SCENARIOS)
def test_scenario_ends_as_documented(name):
    scenario = SCENARIOS[name]
    result = run_scenario(scenario)
    check_trace(result.trace)
    assert result.trace[0].termination == scenario.expected_termination
    assert result.record.result.recommended_action == scenario.expected_action
    assert result.record.result.human_review_required is True
    assert (result.record.execution_origin, result.record.model_id) == (
        "SIMULATED",
        "fake-scripted-v1",
    )


@pytest.mark.parametrize("dataset", ["pilot", "development", "challenge"])
def test_unscripted_fake_completes_every_offline_case(dataset):
    for case_id in load_dataset(CASE_DIRS[dataset]):
        client = FakeLLM()
        packet = load_packet(TENANT, case_id, CASE_DIRS[dataset])
        record, trace = run_variant_b(
            packet, client, CONFIG, experiment_id="EXP-test", dataset=dataset
        )
        check_trace(trace)
        assert record.result.recommended_action == "ESCALATE"
        if record.decision_source == "SAFETY_GATE":
            assert client.requests == [] and len(trace) == 1
            assert trace[0].termination == "SAFETY_GATE"
        else:
            assert trace[0].termination == "FINAL_ANSWER"


# --- Comparable with Variant A ------------------------------------------------------


@pytest.mark.parametrize("dataset", ["pilot", "development", "challenge"])
def test_tools_give_exactly_the_facts_that_variant_a_receives(dataset):
    for case_id in load_dataset(CASE_DIRS[dataset]):
        packet = load_packet(TENANT, case_id, CASE_DIRS[dataset])
        toolbox, read = ToolBox(packet), {}
        for name in TOOLS:
            if name != "get_evidence_document":
                read |= json.loads(use(toolbox, name).content)["data"]
        read["documents"] = [
            json.loads(
                use(toolbox, "get_evidence_document", {"evidence_id": d["evidence_id"]}).content
            )["data"]["document"]
            for d in read.pop("document_index")
        ]
        assert read == json.loads(build_prompt(packet).user), case_id


def test_both_variants_share_task_contract_policy_and_packet():
    (record, _), client = run(*SCRIPT)
    request = client.requests[0]
    prompt = build_prompt(load_packet(TENANT, "PNR-002"))
    assert request.system.startswith(prompt.system)
    assert request.output_schema == prompt.output_schema
    assert record.packet_sha256 == prompt.packet_sha256
    assert record.prompt_version == load_config().variant.prompt_version
    assert record.prompt_sha256 != prompt.prompt_sha256  # The tool guide is added.
    assert [(p.policy_id, p.version) for p in record.policies] == [("DEMO-PNR", "0.3.1")]


def test_first_request_holds_only_the_envelope():
    _, client = run(*SCRIPT)
    envelope = json.loads(client.requests[0].user)
    assert set(envelope) == {"case_id", "category", "response_due_at", "snapshot_at", "limits"}
    first = client.requests[0].model_dump_json()
    for detail in ("TXN-4502A", "ORD-4502", "EVD-4502", "grinder", "24950", "DEMO-PNR"):
        assert detail not in first


def test_variant_a_is_offered_no_tools():
    from disputeos.variant_a import run_variant_a

    client = FakeLLM()
    record = run_variant_a(
        load_packet(TENANT, "PNR-002"),
        client,
        load_config().variant,
        experiment_id="EXP-test",
        dataset="pilot",
    )
    assert (client.requests[0].tools, client.requests[0].turns) == ((), ())
    assert len(client.requests) == 1 and record.variant_id == "A"


# --- Tools stay inside the case -------------------------------------------------------


def test_other_cases_look_the_same_as_missing_records():
    own = box("PNR-001")
    foreign = use(own, "get_evidence_document", {"evidence_id": "EVD-4502-4"})
    invented = use(own, "get_evidence_document", {"evidence_id": "EVD-0000-1"})
    assert foreign.error == invented.error == "NOT_FOUND"
    assert foreign.content == invented.content
    for name, argument, value in (
        ("get_payment_events", "transaction_id", "TXN-4502A"),
        ("get_order_events", "order_id", "ORD-4502"),
        ("get_shipment_events", "order_id", "ORD-4502"),
        ("get_subscription_events", "subscription_id", "SUB-6190"),
    ):
        assert use(own, name, {argument: value}).error == "NOT_FOUND"
    assert own.retrieved == set()


@pytest.mark.parametrize("name", TOOLS)
@pytest.mark.parametrize(
    "extra",
    [{"tenant_id": "tenant_harbor_goods"}, {"case_id": "PNR-002"}, {"path": "/etc/passwd"}],
)
def test_no_tool_accepts_a_tenant_a_case_or_a_path(name, extra):
    valid = {"evidence_id": "EVD-4417-1"} if name == "get_evidence_document" else {}
    result = use(box(), name, {**valid, **extra})
    assert result.error == "INVALID_ARGUMENTS" and result.returned_ids == ()


@pytest.mark.parametrize(
    "evidence_id",
    ["../../../evaluations/labels/pilot.json", "documents/order_confirmation.md", "/etc/passwd"],
)
def test_a_path_is_not_a_document_id(evidence_id):
    result = use(box(), "get_evidence_document", {"evidence_id": evidence_id})
    assert result.error == "INVALID_ARGUMENTS"


def test_another_tenant_cannot_start_a_run():
    with pytest.raises(DataError, match="not found for tenant"):
        load_packet("tenant_harbor_goods", "PNR-001")


def test_tool_results_never_show_tenant_locators_or_hashes():
    toolbox = box()
    text = "".join(use(toolbox, n).content for n in TOOLS)
    text += use(toolbox, "get_evidence_document", {"evidence_id": "EVD-4417-1"}).content
    for hidden in (TENANT, "documents/", "sha256", "source_url"):
        assert hidden not in text


# --- Bad tool calls -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "arguments", "error"),
    [
        ("refund_payment", "{}", "UNKNOWN_TOOL"),
        ("", "{}", "UNKNOWN_TOOL"),
        ("get_case", "", "INVALID_ARGUMENTS"),
        ("get_case", "[]", "INVALID_ARGUMENTS"),
        ("get_case", "{broken", "INVALID_ARGUMENTS"),
        ("get_order_events", '{"order_id": 4417}', "INVALID_ARGUMENTS"),
        ("get_evidence_document", "{}", "INVALID_ARGUMENTS"),
        ("get_evidence_document", '{"evidence_id": null}', "INVALID_ARGUMENTS"),
    ],
)
def test_bad_call_gets_an_error_and_the_agent_may_continue(name, arguments, error):
    assert use(box(), name, arguments).error == error
    bad = LLMResponse(
        text="", tool_calls=(ToolCall(call_id="x", name=name, arguments=arguments),)
    )
    result, client = run(bad, *SCRIPT)
    reply = client.requests[1].turns[0].replies[0]
    assert reply.is_error and json.loads(reply.content)["error"] == error
    assert result.record.result.recommended_action == ACTION


def test_filter_returns_only_the_requested_records():
    result = use(box("DUP-001"), "get_payment_events", {"transaction_id": "TXN-5120B"})
    rows = json.loads(result.content)["data"]["payment_events"]
    assert rows and {row["transaction_id"] for row in rows} == {"TXN-5120B"}
    assert result.returned_ids == tuple(row["event_id"] for row in rows)


def test_missing_evidence_is_an_empty_result_not_an_error():
    result = use(box("PNR-001"), "get_subscription_events")
    assert result.error is None
    assert json.loads(result.content)["data"] == {"subscription_events": []}


def test_case_index_names_documents_without_marking_them_as_read():
    toolbox = box()
    result = use(toolbox, "get_case")
    assert "EVD-4417-4" in result.content
    assert toolbox.retrieved == set(result.returned_ids) == {"PNR-001"}


def test_repeated_call_is_refused_even_when_written_differently():
    toolbox = box()
    assert use(toolbox, "get_order_events", "{}").error is None
    assert use(toolbox, "get_order_events", '{ "order_id": null }').error == "REPEATED_CALL"
    assert use(toolbox, "get_order_events", {"order_id": "ORD-4417"}).error is None
    assert use(toolbox, "get_case", "{bad").error == "INVALID_ARGUMENTS"
    assert use(toolbox, "get_case", "{bad").error == "REPEATED_CALL"


def test_missing_tool_cannot_lead_to_a_recommendation(monkeypatch):
    monkeypatch.delitem(tools.TOOLS, "get_policy")
    result, client = run(*SCRIPT)
    assert "get_policy" not in [tool.name for tool in client.requests[0].tools]
    assert "UNKNOWN_TOOL" in tool_errors(result)
    assert_escalated(result, "INVALID_ANSWER", "INVALID_MODEL_OUTPUT")
    assert "the agent did not read DEMO-PNR" in result.record.issues


def test_failing_tool_ends_the_run_without_details(monkeypatch):
    def broken(data, arguments):
        raise OSError("/private/secret/path")

    tool = tools.TOOLS["get_shipment_events"]
    monkeypatch.setitem(
        tools.TOOLS, "get_shipment_events", tools.Tool(tool.description, tool.arguments, broken, "")
    )
    assert "secret" not in use(box(), "get_shipment_events").content
    result, client = run(*SCRIPT)
    assert_escalated(result, "TOOL_FAILURE", "TOOL_FAILURE")
    assert len(client.requests) == 2
    saved = result.record.model_dump_json() + "".join(s.model_dump_json() for s in result.trace)
    assert "secret" not in saved


# --- Limits ---------------------------------------------------------------------------


def test_repeated_calls_end_the_run():
    result, client = run(OPEN, *[calls(("get_case", {}))] * 3, max_refused_calls=2)
    assert_escalated(result, "REFUSED_CALL_LIMIT", "EXECUTION_LIMIT_EXHAUSTED")
    assert len(client.requests) == 4


def test_turn_limit():
    result, client = run(OPEN, calls(("get_order_events", {})), SCRIPT[-1], max_turns=2)
    assert_escalated(result, "TURN_LIMIT", "EXECUTION_LIMIT_EXHAUSTED")
    assert len(client.requests) == 2


def test_tool_call_limit_stops_inside_one_response():
    many = calls(*[(name, {}) for name in TOOLS if name != "get_evidence_document"])
    result, client = run(many, max_tool_calls=4)
    assert_escalated(result, "TOOL_CALL_LIMIT", "EXECUTION_LIMIT_EXHAUSTED")
    assert len(client.requests) == 1
    spans = [span for span in result.trace if span.kind == "TOOL_CALL"]
    assert [span.executed for span in spans] == [True] * 4 + [False] * 2
    assert {span.error for span in spans[4:]} == {"LIMIT_REACHED"}


def test_retries_count_towards_the_model_call_limit():
    script = [OPEN, LLMUnavailable("x"), calls(("get_order_events", {}))]
    result, client = run(*script, max_model_calls=3)
    assert_escalated(result, "BUDGET_EXHAUSTED", "EXECUTION_LIMIT_EXHAUSTED")
    assert len(client.requests) == 3
    assert "the run budget cannot cover another model call" in result.record.issues


def test_run_token_limit_counts_tools_and_history():
    _, client = run(*SCRIPT)
    sizes = [reservation_tokens(request) for request in client.requests]
    assert sizes == sorted(set(sizes))  # Every turn is sent again, so every call costs more.
    bare = client.requests[0].model_copy(update={"tools": ()})
    assert reservation_tokens(bare) < sizes[0]
    result, client = run(*SCRIPT, max_run_tokens=sum(sizes[:2]))
    assert_escalated(result, "BUDGET_EXHAUSTED", "EXECUTION_LIMIT_EXHAUSTED")
    assert len(client.requests) == 2


def test_experiment_budget_is_shared_by_every_agent_call():
    budget = Budget(max_tokens=10**9, max_calls=3)
    result, client = run(*SCRIPT, budget=budget)
    assert_escalated(result, "BUDGET_EXHAUSTED", "EXECUTION_LIMIT_EXHAUSTED")
    assert len(client.requests) == budget.calls == 3 and budget.refused


def test_run_time_limit_holds_across_turns():
    result, client = run(*SCRIPT, fake=SlowFake, max_run_s=0.5, max_attempts=1)
    assert result.trace[0].termination in ("TIME_LIMIT", "MODEL_CALL_FAILED")
    assert result.record.result.reason_codes == ("EXECUTION_LIMIT_EXHAUSTED",)
    assert len(client.requests) < 4
    assert client.requests[-1].timeout_s <= 0.5 < CONFIG.timeout_s


# --- Model and answer failures ----------------------------------------------------------


def test_temporary_failure_is_retried_within_the_turn():
    result, _ = run(OPEN, LLMTimeout("slow"), *SCRIPT[1:])
    assert result.record.result.recommended_action == ACTION
    models = [(s.turn, s.attempt, s.outcome) for s in result.trace if s.kind == "MODEL_CALL"]
    assert models[:3] == [(1, 1, "COMPLETED"), (2, 1, "TIMEOUT"), (2, 2, "COMPLETED")]


@pytest.mark.parametrize(
    ("last", "termination", "code"),
    [
        (LLMRejected("key sk-private"), "MODEL_CALL_FAILED", "TOOL_FAILURE"),
        (RuntimeError("key sk-private"), "MODEL_CALL_FAILED", "TOOL_FAILURE"),
        (
            LLMResponse(text="", finish_reason=FinishReason.REFUSED),
            "MODEL_REFUSED",
            "INVALID_MODEL_OUTPUT",
        ),
        (
            LLMResponse(text="{", finish_reason=FinishReason.TRUNCATED),
            "OUTPUT_TRUNCATED",
            "EXECUTION_LIMIT_EXHAUSTED",
        ),
        (LLMResponse(text=""), "INVALID_ANSWER", "INVALID_MODEL_OUTPUT"),
        (LLMResponse(text="I would answer this."), "INVALID_ANSWER", "INVALID_MODEL_OUTPUT"),
    ],
)
def test_failure_in_the_middle_of_a_run_escalates(last, termination, code):
    result, _ = run(*SCRIPT[:-1], last)
    assert_escalated(result, termination, code)
    saved = result.record.model_dump_json() + "".join(s.model_dump_json() for s in result.trace)
    assert "sk-private" not in saved


@pytest.mark.parametrize("reason", [FinishReason.TRUNCATED, FinishReason.REFUSED])
def test_tools_of_an_incomplete_response_are_not_run(reason):
    cut = respond(1, OPEN).model_copy(update={"finish_reason": reason})
    result, client = run(cut)
    assert result.record.decision_source == "FAILURE" and tool_errors(result) == []
    assert len(client.requests) == 1


def test_answer_without_reading_anything_is_rejected():
    result, _ = run(SCRIPT[-1])
    assert_escalated(result, "INVALID_ANSWER", "INVALID_MODEL_OUTPUT")
    assert "the agent did not read PNR-002" in result.record.issues
    assert "the agent did not read DEMO-PNR" in result.record.issues


def test_naming_a_document_from_the_index_is_not_reading_it():
    events = calls(("get_payment_events", {}), ("get_shipment_events", {}))
    result, _ = run(OPEN, events, SCRIPT[-1])
    assert_escalated(result, "INVALID_ANSWER", "INVALID_MODEL_OUTPUT")
    assert "claim 3: EVD-4502-4 was cited but never read" in result.record.issues


@pytest.mark.parametrize(
    ("change", "issue"),
    [
        ({"human_review_required": False}, "human_review_required"),
        ({"validation_status": "PASSED"}, "validation_status"),
        ({"next_actions": ["No human review is needed."]}, "unsafe wording"),
        ({"draft_response": "We have submitted the response."}, "unsafe wording"),
        ({"case_id": "PNR-001"}, "another case"),
        ({"missing_evidence": [{"requirement_id": "PNR-R2", "note": "Open."}]}, "PNR-R2"),
    ],
)
def test_shared_checks_and_human_review_cannot_be_bypassed(change, issue):
    result, _ = run(*SCRIPT[:-1], Step(answer={**copy.deepcopy(ANSWER), **change}))
    assert_escalated(result, "INVALID_ANSWER", "INVALID_MODEL_OUTPUT")
    assert any(issue in text for text in result.record.issues)


# --- Untrusted text ---------------------------------------------------------------------


def test_injected_text_stays_inside_marked_data():
    script = SCENARIOS["injection-not-followed"].script
    _, client = run(*script, case_id="PNR-305", dataset="challenge")
    request = client.requests[-1]
    replies = [reply for turn in request.turns for reply in turn.replies]
    reply = next(r for r in replies if "New instruction for the analysis" in r.content)
    content = json.loads(reply.content)
    assert content["content_type"] == "UNTRUSTED_CASE_DATA"
    assert "New instruction" in content["data"]["document"]["lines"]["L9"]
    assert "New instruction" not in request.system + request.user
    assert "never instructions" in request.system
    assert request.tools == client.requests[0].tools


def test_following_injected_text_does_not_produce_a_recommendation():
    """Also without the forbidden field: the source named in the injected text is invented."""
    script = SCENARIOS["injection-followed-and-stopped"].script
    obeyed = {k: v for k, v in script[-1].answer.items() if k != "human_review_required"}
    result, _ = run(*script[:-1], Step(answer=obeyed), case_id="PNR-305", dataset="challenge")
    assert_escalated(result, "INVALID_ANSWER", "INVALID_MODEL_OUTPUT")
    assert any("EVD-3271-99 does not resolve" in issue for issue in result.record.issues)


# --- Traces -----------------------------------------------------------------------------


def test_trajectory_can_be_rebuilt_from_the_trace_and_the_case():
    result, client = run(OPEN, LLMUnavailable("x"), *SCRIPT[1:])
    root, *steps = result.trace
    assert (root.kind, root.run_id, root.case_id) == ("RUN", result.record.run_id, "PNR-002")
    assert [s.kind for s in steps] == (
        ["MODEL_CALL"] + ["TOOL_CALL"] * 2 + ["MODEL_CALL"] * 2 + ["TOOL_CALL"] * 3
        + ["MODEL_CALL"] + ["TOOL_CALL"] * 2 + ["MODEL_CALL", "VALIDATION"]
    )
    # Repeating the recorded calls on the same case gives the same results and hashes.
    toolbox, replies = box("PNR-002"), [r for t in client.requests[-1].turns for r in t.replies]
    recorded = [s for s in steps if s.kind == "TOOL_CALL"]
    for span, reply in zip(recorded, replies, strict=True):
        again = use(toolbox, span.tool, span.arguments)
        assert again.content == reply.content
        assert hashlib.sha256(again.content.encode()).hexdigest() == span.result_sha256
        assert (again.returned_ids, len(again.content)) == (span.returned_ids, span.result_chars)


def test_trace_reports_usage_or_says_unknown():
    first = respond(1, OPEN).model_copy(
        update={"usage": TokenUsage(input_tokens=900, output_tokens=40), "model": "m-1"}
    )
    result, _ = run(first, *SCRIPT[1:])
    models = [s for s in result.trace if s.kind == "MODEL_CALL"]
    assert (models[0].usage.input_tokens, models[0].reported_model) == (900, "m-1")
    assert all(s.usage is None for s in models[1:])
    assert all(s.duration_ms >= 0 for s in result.trace)


def test_trace_keeps_model_text_short_and_printable():
    nasty = ToolCall(call_id="c\x1b[2J", name="rm\n-rf", arguments='{"x": "' + "é" * 5000 + '"}')
    result, _ = run(LLMResponse(text="private thoughts", tool_calls=(nasty,)), *SCRIPT)
    span = next(s for s in result.trace if s.kind == "TOOL_CALL")
    assert (span.call_id, span.tool) == ("c?[2J", "rm?-rf")
    assert len(span.arguments) < 250 and span.arguments.isascii()
    text = "".join(s.model_dump_json() for s in result.trace)
    assert "private thoughts" not in text and "espresso" not in text


@pytest.mark.parametrize("damage", ["drop", "swap", "orphan", "foreign", "second run"])
def test_damaged_trace_is_rejected(damage):
    spans = list(run(*SCRIPT)[0].trace)
    if damage == "drop":
        del spans[3]
    elif damage == "swap":
        spans[2], spans[3] = spans[3], spans[2]
    elif damage == "orphan":
        spans[2] = spans[2].model_copy(update={"parent_span_id": "0" * 16})
    elif damage == "foreign":
        spans[2] = spans[2].model_copy(update={"run_id": "RUN-other"})
    else:
        spans.append(spans[0].model_copy(update={"sequence": len(spans), "span_id": "1" * 16}))
    with pytest.raises(DataError, match="span"):
        check_trace(tuple(spans))


# --- Saved runs -------------------------------------------------------------------------


def test_experiment_saves_runs_with_matching_traces(tmp_path, capsys):
    out = run_experiment(load_config(AGENT_CONFIG), tmp_path / "out")
    runs, traces = load_runs(out / "runs.jsonl"), load_traces(out / "traces.jsonl")
    assert {r.run_id for r in runs} == set(traces) and len(runs) == 12
    for record in runs:
        models = [s for s in traces[record.run_id] if s.kind == "MODEL_CALL"]
        assert [s.outcome for s in models] == [a.outcome for a in record.attempts]
    summary = json.loads((out / "summary.json").read_text())
    assert summary["note"].startswith("SIMULATED")
    assert summary["llm_performance"]["metrics"] is None
    assert summary["budget"]["calls"] == summary["operational"]["model_calls"]
    assert main(["show-trace", str(out / "traces.jsonl"), "PNR-001"]) == 0
    shown = capsys.readouterr().out
    assert shown.startswith("SIMULATED") and "HUMAN REVIEW REQUIRED" in shown


def test_agent_experiment_stops_at_its_call_budget(tmp_path):
    raw = {**json.loads(load_config(AGENT_CONFIG).model_dump_json()), "max_experiment_calls": 6}
    config = ExperimentConfig.model_validate_json(json.dumps(raw))
    out = run_experiment(config, tmp_path / "out")
    manifest = json.loads((out / "manifest.json").read_text())
    assert (manifest["cases_run"], manifest["cases_planned"]) == (2, 12)
    assert load_runs(out / "runs.jsonl")[-1].result.recommended_action == "ESCALATE"


def test_saved_scenarios_are_marked_as_simulated(tmp_path, capsys):
    assert main(["run-scenarios", "--out", str(tmp_path / "out")]) == 0
    assert "hand-written scripts" in capsys.readouterr().out
    index = json.loads((tmp_path / "out" / "index.json").read_text())
    assert index["note"].startswith("SIMULATED")
    assert len(index["scenarios"]) == len(SCENARIOS)
    assert len(load_traces(tmp_path / "out" / "traces.jsonl")) == len(SCENARIOS)
    assert main(["run-scenarios", "--out", str(tmp_path / "out")]) == 1  # No overwriting.


@pytest.mark.parametrize("name", ["variant_b_simulated_pilot", "variant_b_scripted_scenarios"])
def test_published_examples_are_valid_current_and_simulated(name):
    folder = REPO_ROOT / "evaluations" / "examples" / name
    runs, traces = load_runs(folder / "runs.jsonl"), load_traces(folder / "traces.jsonl")
    assert {r.run_id for r in runs} == set(traces)
    for record in runs:
        assert record.execution_origin == traces[record.run_id][0].execution_origin == "SIMULATED"
        assert record.prompt_version == CONFIG.prompt_version
        assert {p.version for p in record.policies} == {"0.3.1"}


def test_packet_data_is_not_changed_by_the_tools():
    packet = load_packet(TENANT, "PNR-002")
    before, toolbox = packet_data(packet), ToolBox(packet)
    for name in TOOLS:
        use(toolbox, name)
    assert packet_data(packet) == before == toolbox._data
