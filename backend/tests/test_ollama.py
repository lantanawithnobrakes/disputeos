"""The local adapter against a scripted stand-in for the Ollama server.

No model runs here and nothing is sent anywhere; ``conftest`` blocks the network besides.
Every run made this way is marked SIMULATED. The stand-in answers as Ollama's source and
documentation describe, which is not the same as having seen the server do it.
"""

import json

import pytest
from pydantic import ValidationError

from conftest import TENANT
from disputeos import local, otel
from disputeos.cli import main
from disputeos.experiment import load_runs
from disputeos.llm import (
    FinishReason,
    LLMError,
    LLMRejected,
    LLMRequest,
    LLMTimeout,
    LLMUnavailable,
    ToolSpec,
)
from disputeos.loader import CASE_DIRS, DataError, load_packet
from disputeos.ollama_adapter import LocalModel, OllamaLLM
from disputeos.prompt import TASK_FILE, build_prompt
from disputeos.replay import build_bundle
from disputeos.results import ExecutionOrigin, RunRecord, TokenUsage
from disputeos.safety import escalation_gate
from disputeos.variant_b import run_variant_b
from disputeos.variant_c import run_variant_c

CONFIG = local.load_local_config()
LLM = CONFIG.llm
SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}
TOOL = ToolSpec(name="get_case", description="The case.", input_schema={"type": "object"})


def reply(content="", *calls, done="stop", model=LLM.model, **more):
    message = {"role": "assistant", "content": content}
    if calls:
        message["tool_calls"] = [{"function": {"name": n, "arguments": a}} for n, a in calls]
    message |= more.pop("message", {})
    return {
        "model": model, "message": message, "done": True, "done_reason": done,
        "prompt_eval_count": 100, "eval_count": 20, "prompt_eval_cached_count": 40,
        "load_duration": 2_000_000, "prompt_eval_duration": 3_000_000, "eval_duration": 4_000_000,
        **more,
    }  # fmt: skip


class Server:
    """Answers the administrative paths and plays a script for ``/api/chat``."""

    def __init__(self, *script, chat=None, **changes):
        self.script, self.chat = list(script), chat
        self.bodies = []
        self.facts = {
            "version": LLM.server_version, "cloud_off": True, "name": LLM.model,
            "digest": LLM.digest, "quantization": LLM.quantization, "remote": None,
            "capabilities": ["completion", "tools", "thinking"], "context": 262144,
            **changes,
        }  # fmt: skip

    def __call__(self, method, path, body, timeout):
        f = self.facts
        if path == "/api/version":
            return 200, {"version": f["version"]}
        if path == "/api/status":
            return 200, {"cloud": {"disabled": f["cloud_off"]}}
        if path == "/api/tags":
            details = {"quantization_level": f["quantization"]}
            found = {"name": f["name"], "digest": f["digest"], "details": details}
            if f["remote"]:
                found["remote_host"] = f["remote"]
            return 200, {"models": [found]}
        if path == "/api/show":
            info = {"qwen35.context_length": f["context"]}
            return 200, {"capabilities": f["capabilities"], "model_info": info}
        assert (method, path) == ("POST", "/api/chat")
        self.bodies.append(body)
        step = self.chat(body) if self.chat else self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step if isinstance(step, tuple) else (200, step)


def ask(**changes):
    values = {
        "system": "Task.", "user": "Case.", "output_schema": SCHEMA,
        "max_output_tokens": 500, "timeout_s": 30.0, **changes,
    }  # fmt: skip
    return LLMRequest(**values)


def complete(*script, **changes):
    server = Server(*script)
    return OllamaLLM(LLM, server).complete(ask(**changes)), server


# --- Where requests may go --------------------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        {"endpoint": "http://192.168.1.10:11434"},
        {"endpoint": "http://localhost:11434"},
        {"endpoint": "https://127.0.0.1:11434"},
        {"endpoint": "http://127.0.0.1:11434/proxy"},
        {"endpoint": "http://ollama.com:80"},
        {"model": "gemma4:cloud"},
        {"model": "qwen4:35b-cloud"},
    ],
)
def test_only_this_computer_and_no_cloud_model(change):
    with pytest.raises(ValidationError):
        LocalModel(**{**LLM.model_dump(), **change})


# --- What is sent -----------------------------------------------------------------------


def test_request_fixes_context_and_forbids_silent_truncation():
    _, server = complete(reply('{"ok": true}'))
    (body,) = server.bodies
    assert body["model"] == LLM.model and body["stream"] is False and body["think"] is False
    assert (body["truncate"], body["shift"]) == (False, False)
    assert body["options"] == {
        "num_ctx": 16384, "num_predict": 500, "temperature": 0.0, "seed": 7,
        "presence_penalty": 0.0,
    }  # fmt: skip
    assert body["format"] == SCHEMA and "tools" not in body
    system = body["messages"][0]["content"]
    assert system.startswith("Task.") and json.dumps(SCHEMA) in system


def test_schema_and_tools_are_never_sent_together():
    response, server = complete(reply("draft"), reply('{"ok": true}'), tools=(TOOL,))
    with_tools, with_schema = server.bodies
    assert "tools" in with_tools and "format" not in with_tools
    assert "format" in with_schema and "tools" not in with_schema
    assert with_tools["messages"] == with_schema["messages"]
    assert response.text == '{"ok": true}' and response.tool_calls == ()
    assert response.usage == TokenUsage(input_tokens=200, output_tokens=40, cache_read_tokens=80)
    assert response.timing.model_dump() == {
        "requests": 2, "load_ms": 4, "prompt_ms": 6, "generation_ms": 8,
    }  # fmt: skip


def test_tool_calls_and_results_round_trip_in_order():
    calls = (("get_case", {}), ("get_policy", {"x": 1}))
    first, server = complete(
        reply("", *calls, message={"thinking": "hmm"}), tools=(TOOL,)
    )
    assert [(c.call_id, c.name, c.arguments) for c in first.tool_calls] == [
        ("call-1-1", "get_case", "{}"), ("call-1-2", "get_policy", '{"x": 1}'),
    ]  # fmt: skip
    assert len(server.bodies) == 1 and "hmm" not in first.model_dump_json()


# --- What comes back --------------------------------------------------------------------


def test_answer_is_translated():
    response, _ = complete(reply('{"ok": true}'))
    assert (response.finish_reason, response.model) == (FinishReason.COMPLETE, LLM.model)
    assert response.usage.input_tokens == 100 and response.timing.requests == 1


def test_output_limit_means_truncated_and_no_second_request():
    response, server = complete(reply("{", done="length"), tools=(TOOL,))
    assert response.finish_reason is FinishReason.TRUNCATED and len(server.bodies) == 1


@pytest.mark.parametrize(
    "counts", [{"prompt_eval_count": None}, {"prompt_eval_cached_count": 101}]
)
def test_counts_that_cannot_be_right_are_unknown(counts):
    response, _ = complete(reply('{"ok": true}', **counts))
    assert response.usage is None


@pytest.mark.parametrize(
    ("answer", "note"),
    [
        (reply("x", model="qwen3.5:2b"), "another model answered"),
        (reply("x", remote_host="https://ollama.com:443"), "answered by a remote model"),
        (reply("x", done="unload"), "unexpected stop reason"),
        (reply("x", message={"tool_calls": [{"nothing": 1}]}), "malformed tool call"),
    ],
)
def test_unexpected_answers_are_rejected(answer, note):
    with pytest.raises(LLMRejected) as caught:
        complete(answer)
    assert caught.value.note == note


@pytest.mark.parametrize(
    ("step", "expected", "note"),
    [
        (TimeoutError("private"), LLMTimeout, None),
        (ConnectionRefusedError("private"), LLMUnavailable, "no connection"),
        ((500, {"error": "private"}), LLMUnavailable, "HTTP 500"),
        ((503, {}), LLMUnavailable, "HTTP 503"),
        ((404, {"error": "private"}), LLMRejected, "HTTP 404"),
        ((400, {"error": "private"}), LLMRejected, "HTTP 400"),
        (
            (400, {"error": "request exceeds the available context size"}),
            LLMError,
            "the conversation does not fit the context window",
        ),
    ],
)
def test_failures_are_normalized_without_server_text(step, expected, note):
    with pytest.raises(expected) as caught:
        complete(step)
    assert type(caught.value) is expected and caught.value.note == note
    assert "private" not in str(caught.value)


# --- The three variants -----------------------------------------------------------------


def variant(letter):
    return next(v for v in CONFIG.variants if v.variant_id == letter)


def analysis(body):
    """A well-formed escalation for whatever case the first user message names."""
    user = json.loads(body["messages"][1]["content"])
    case_id = user.get("dispute", user)["case_id"]
    claim = {"source_id": case_id, "field": "claim_text"}
    return json.dumps({
        "case_id": case_id, "recommended_action": "ESCALATE",
        "reason_codes": ["MISSING_CRITICAL_EVIDENCE"],
        "claims": [{"statement": "Scripted.", "evidence_refs": [claim], "policy_refs": []}],
        "contradictions": [], "missing_evidence": [], "next_actions": ["Look."],
        "draft_response": None,
    })  # fmt: skip


def test_variant_c_runs_its_tools_through_the_adapter():
    looked = (("get_case", {}), ("get_policy", {}))
    steps = []

    def chat(body):
        steps.append(body)
        return reply("", *looked) if len(steps) == 1 else reply(analysis(body))

    server = Server(chat=chat)
    record, trace = run_variant_c(
        load_packet(TENANT, "PNR-002"), OllamaLLM(LLM, server), variant("C"),
        experiment_id="EXP-x", dataset="pilot",
    )  # fmt: skip
    assert record.execution_origin is ExecutionOrigin.SIMULATED
    assert (record.provider, record.model_id) == ("ollama", f"fake-transport-{LLM.model}")
    assert record.local_runtime.model_digest == LLM.digest
    assert [a.cost for a in record.attempts] == [None, None]
    assert record.attempts[-1].server_timing.requests == 2
    sent = server.bodies[1]["messages"]
    assert [m["role"] for m in sent] == ["system", "user", "assistant", "tool", "tool"]
    assert [m["tool_name"] for m in sent[3:]] == ["get_case", "get_policy"]
    assert sent[3]["tool_call_id"] == sent[2]["tool_calls"][0]["id"] == "call-1-1"
    assert "UNTRUSTED_CASE_DATA" in sent[3]["content"]
    assert [s.tool for s in trace if s.kind == "TOOL_CALL"] == ["get_case", "get_policy"]


def test_invalid_local_output_fails_closed():
    server = Server(chat=lambda body: reply('{"case_id": "DUP-001"}'))
    record, _ = run_variant_b(
        load_packet(TENANT, "DUP-001"), OllamaLLM(LLM, server), variant("B"),
        experiment_id="EXP-x", dataset="pilot",
    )  # fmt: skip
    assert record.result.reason_codes == ("INVALID_MODEL_OUTPUT",)
    assert record.result.human_review_required


# --- Preflight and probe ----------------------------------------------------------------


def checks(**changes):
    return {c.name: c for c in local.preflight(CONFIG, Server(**changes))}


def test_preflight_passes_without_generating_anything():
    server = Server()
    assert all(c.passed for c in local.preflight(CONFIG, server)) and server.bodies == []


@pytest.mark.parametrize(
    ("name", "change"),
    [
        ("Server", {"version": "0.40.21"}),
        ("Cloud", {"cloud_off": False}),
        ("Model", {"name": "qwen3.5:2b"}),
        ("Model", {"remote": "https://ollama.com:443"}),
        ("Digest", {"digest": "0" * 64}),
        ("Quantization", {"quantization": "Q8_0"}),
        ("Tool calling", {"capabilities": ["completion"]}),
        ("Context", {"context": 4096}),
    ],
)
def test_preflight_names_what_is_wrong(name, change):
    assert not checks(**change)[name].passed


def test_commands_say_that_no_server_answers(monkeypatch, capsys):
    def refused(*args):
        raise ConnectionRefusedError

    monkeypatch.setattr(local, "loopback", lambda endpoint: refused)
    assert main(["preflight-local"]) == 1 and main(["probe-local"]) == 1
    assert "no local model server" in capsys.readouterr().out
    assert main(["run-local"]) == 1
    assert "preflight failed" in capsys.readouterr().err


def behaving(body, *, truncates=False):
    """A stand-in model that does what the probe asks for."""
    if body["options"]["num_ctx"] == 2048:
        refusal = (400, {"error": "exceeds the context size"})
        return reply("ok") if truncates else refusal
    if "PROBE-1" in body["messages"][1]["content"]:
        return reply(analysis(body))
    if "tools" in body and body["messages"][-1]["role"] != "tool":
        return reply("", ("get_receipt", {"order_id": "A-17"}))
    return reply('{"paid": true, "amount_minor": 4200}')


def test_probe_reports_each_ability():
    found = {c.name: c for c in local.probe(CONFIG, Server(chat=behaving))}
    assert all(c.passed for c in found.values() if c.blocking), found
    assert len(found) == 6 and "still called" in found["Schema with tools (for information)"].detail
    assert [c.name for c in found.values() if not c.blocking] == ["Analysis quality (diagnostic)"]


def test_probe_notices_silent_truncation_and_a_model_that_ignores_tools():
    def careless(body):
        if "tools" in body:
            return reply('{"paid": false, "amount_minor": 0}')
        return behaving(body, truncates=True)

    found = {c.name: c for c in local.probe(CONFIG, Server(chat=careless))}
    assert not found["Too long a prompt is refused"].passed
    assert not found["Tool round trip"].passed
    assert "NOT called" in found["Schema with tools (for information)"].detail


def grounded(ref=None, **changes):
    """An answer about the probe case that cites a line of its carrier export."""
    ref = ref or {"source_id": "EVD-PROBE-2", "lines": "L2", "quote": "label created"}
    claim = {"statement": "Scripted.", "evidence_refs": [ref], "policy_refs": []}
    return json.dumps({
        "case_id": "PROBE-1", "recommended_action": "ESCALATE",
        "reason_codes": ["MISSING_CRITICAL_EVIDENCE"], "claims": [claim],
        "contradictions": [], "missing_evidence": [], "next_actions": ["Look."],
        "draft_response": None, **changes,
    })  # fmt: skip


def probe_with(answer, **options):
    def chat(body):
        if "PROBE-1" in body["messages"][1]["content"]:
            return reply(answer)
        return behaving(body)

    checks = local.probe(CONFIG, Server(chat=chat), **options)
    found = {c.name: c for c in checks}
    return found["Analysis schema"], found["Analysis quality (diagnostic)"]


def test_probe_case_is_citable_and_is_asked_like_a_variant_a_run():
    packet = local.probe_packet()
    request = local._analysis_request(packet, CONFIG.variants[0])
    assert escalation_gate(packet) is None and packet.case.documents
    assert request.system == TASK_FILE.read_text(encoding="utf-8").strip()
    assert request.user == build_prompt(packet).user and '"L2"' in request.user
    assert request.max_output_tokens == CONFIG.variants[0].max_output_tokens
    assert "recommended_action" not in request.user  # No answer to copy.
    assert not [d for d in CASE_DIRS.values() if (d / "PROBE-1").exists()]


def test_probe_accepts_a_grounded_answer_and_keeps_what_it_saw():
    exchanges = []
    schema, quality = probe_with(grounded(), exchanges=exchanges)
    assert schema.passed and quality.passed
    first = next(e for e in exchanges if e["path"] == "/api/chat")
    assert first["response"]["message"]["content"] == grounded()
    assert "desk lamp" in first["request"]["messages"][1]["content"]


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        # What qwen3.5:4b returned on 2026-12-16: neither a field nor lines.
        (grounded({"source_id": "PROBE-1", "field": None, "lines": None}), "exactly one of"),
        (grounded({"source_id": "EVD-NONE", "lines": "L1", "quote": "x"}), "does not resolve"),
        (grounded({"source_id": "EVD-PROBE-2", "lines": "L2", "quote": "delivered"}), "quoted"),
        (grounded(reason_codes=["AUTHORIZATION_ONLY"]), "not a trigger"),
        (grounded(next_actions=["Refund 512.00 EUR."]), "not in the cited sources"),
    ],
)
def test_probe_reports_what_a_run_would_reject_and_does_not_block(answer, problem):
    schema, quality = probe_with(answer)
    assert schema.passed and not schema.detail.startswith("INVALID")
    assert not quality.passed and not quality.blocking and problem in quality.detail


@pytest.mark.parametrize(
    "answer",
    [
        "The dispute should be escalated.",
        '{"case_id": "PROBE-1"}',
        grounded(confidence=0.9),
        grounded(claims=[]),
        grounded(recommended_action="REFUND"),
        reply(grounded(), done="length"),
    ],
)
def test_probe_still_blocks_on_structured_output_that_does_not_work(answer):
    def chat(body):
        if "PROBE-1" in body["messages"][1]["content"]:
            return answer if isinstance(answer, dict) else reply(answer)
        return behaving(body)

    found = {c.name: c for c in local.probe(CONFIG, Server(chat=chat))}
    assert not found["Analysis schema"].passed and found["Analysis schema"].blocking


@pytest.mark.parametrize(("answer", "code"), [(grounded(next_actions=["Pay 9 EUR."]), 0), ("x", 1)])
def test_probe_command_fails_only_on_a_blocking_check(monkeypatch, capsys, answer, code):
    def chat(body):
        probe_case = "PROBE-1" in body["messages"][1]["content"]
        return reply(answer) if probe_case else behaving(body)

    monkeypatch.setattr(local, "loopback", lambda endpoint: Server(chat=chat))
    assert main(["probe-local"]) == code
    assert "DIAG  Analysis quality (diagnostic)" in capsys.readouterr().out


def test_probe_command_saves_evidence(monkeypatch, tmp_path):
    monkeypatch.setattr(local, "loopback", lambda endpoint: Server(chat=behaving))
    evidence = tmp_path / "evidence.json"
    assert main(["probe-local", "--evidence", str(evidence)]) == 0
    saved = json.loads(evidence.read_text())["exchanges"]
    assert [e["path"] for e in saved].count("/api/chat") >= 6


# --- Whole experiments ------------------------------------------------------------------


def test_nine_runs_with_one_model_and_no_external_charge(tmp_path):
    server = Server(chat=lambda body: reply(analysis(body)))
    out = local.run_local(CONFIG, tmp_path / "out", server)
    runs = load_runs(out / "runs.jsonl")
    assert [(r.case_id, r.variant_id) for r in runs] == [
        (case_id, letter) for case_id in CONFIG.case_ids for letter in "ABC"
    ]
    assert len({(r.model_id, r.local_runtime) for r in runs}) == 1
    manifest = json.loads((out / "manifest.json").read_text())
    summary = json.loads((out / "summary.json").read_text())
    assert manifest["environment"]["external_api_charge_usd"] == "0.00"
    assert "not free" in manifest["environment"]["cost_note"]
    assert manifest["stopped_early"] is None and manifest["note"].startswith("SIMULATED")
    assert "max_cost_usd" not in summary["budget"]
    assert build_bundle(out).execution_origin is ExecutionOrigin.SIMULATED
    spans = otel.export_directory(out)["resourceSpans"][0]["scopeSpans"][0]["spans"]
    keys = {a["key"] for s in spans for a in s["attributes"]}
    assert {"llm.provider", "disputeos.local.quantization"} <= keys
    assert "llm.cost.total" not in keys


def test_setup_failure_stops_the_experiment_at_once(tmp_path):
    server = Server(chat=lambda body: (404, {}))
    out = local.run_local(CONFIG, tmp_path / "out", server)
    assert len(load_runs(out / "runs.jsonl")) == 1
    assert "HTTP 404" in json.loads((out / "manifest.json").read_text())["stopped_early"]


def test_a_case_that_does_not_fit_does_not_stop_the_others(tmp_path):
    seen = []

    def chat(body):
        seen.append(body)
        full = (400, {"error": "exceeds the context size"})
        return full if len(seen) == 1 else reply(analysis(body))

    out = local.run_local(CONFIG, tmp_path / "out", Server(chat=chat))
    runs = load_runs(out / "runs.jsonl")
    assert len(runs) == 9 and len(runs[0].attempts) == 1  # Not retried.
    assert "context window" in runs[0].attempts[0].error


def test_run_local_refuses_after_a_failed_preflight(tmp_path):
    with pytest.raises(DataError, match="Cloud"):
        local.run_local(CONFIG, tmp_path / "out", Server(cloud_off=False))
    assert not (tmp_path / "out").exists()


def test_smoke_config_matches_the_paid_one_in_what_is_compared():
    assert len(CONFIG.case_ids) * len(CONFIG.variants) == 9
    assert CONFIG.case_ids == ("PNR-002", "DUP-001", "SUB-001")
    assert len({(v.max_attempts, v.max_output_tokens, v.timeout_s) for v in CONFIG.variants}) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"local_runtime": None},
        {"provider": "anthropic"},
        {"provider": "fake", "local_runtime": None},
    ],
)
def test_a_record_cannot_contradict_its_provenance(tmp_path, change):
    server = Server(chat=lambda body: reply(analysis(body)))
    out = local.run_local(CONFIG, tmp_path / "out", server)
    saved = json.loads(load_runs(out / "runs.jsonl")[0].model_dump_json())
    RunRecord.model_validate_json(json.dumps(saved))
    # A real record, so that only the provider rules can object.
    real = {**saved, "execution_origin": "REAL_LLM", "model_id": LLM.model}
    with pytest.raises(ValidationError):
        RunRecord.model_validate_json(json.dumps({**real, **change}))


# --- What is kept from a run -------------------------------------------------------------


def test_outcomes_never_pass_a_fail_safe_off_as_a_decision(tmp_path):
    calls = []

    def chat(body):
        calls.append(body)
        if len(calls) == 1:
            return reply("not json")
        if len(calls) == 2:
            return (400, {"error": "exceeds the context size"})
        return reply(analysis(body))

    evidence = tmp_path / "exchanges.jsonl"
    out = local.run_local(CONFIG, tmp_path / "out", Server(chat=chat), evidence)
    rows = json.loads((out / "outcomes.json").read_text())
    assert rows == json.loads(json.dumps(local.outcomes(out))) and len(rows) == 9
    invalid, failed = rows[0], rows[1]
    assert (invalid["outcome"], invalid["escalation"]) == ("INVALID_MODEL_OUTPUT",) * 2
    assert (failed["outcome"], failed["escalation"]) == ("EXECUTION_FAILURE",) * 2
    for row in (invalid, failed):
        assert row["final_action"] == "ESCALATE" and row["validated_action"] is None
    assert invalid["issues"]["other"] and failed["attempt_errors"]
    decided = [r for r in rows if r["outcome"] == "VALIDATED_DECISION"]
    assert decided and all(r["validated_action"] == r["final_action"] for r in decided)
    assert {r["escalation"] for r in decided} <= {None, "BUSINESS"}
    assert all(r["raw_proposed_action"] for r in decided)

    saved = [json.loads(line) for line in evidence.read_text().splitlines()]
    ended = [e["end_of_run"]["run_id"] for e in saved if "end_of_run" in e]
    assert ended == [r["run_id"] for r in rows]
    answers = [e["response"] for e in saved if e.get("path") == "/api/chat"]
    assert len(answers) == len(calls) and answers[0]["message"]["content"] == "not json"


def test_issues_are_grouped_by_what_they_break():
    found = local._issues_by_kind(
        (
            "claim 1: dispute does not resolve in PROBE-1",
            "claim 3: EVD-PROBE-2 L4 needs a quote",
            "claims.0.evidence_refs.0: Value error, evidence ref needs exactly one of 'field'",
            "reason_codes: AUTHORIZATION_ONLY is not a trigger of the applicable policy",
            "claim 1: policy reference DEMO-PNR X is unknown",
            "next_action 1: unsafe wording (claimed execution)",
            "the answer reached the output token limit",
        )
    )
    assert [len(found[k]) for k in ("evidence_or_quotation", "business_policy")] == [3, 2]
    assert len(found["wording"]) == 1 and len(found["other"]) == 1


def test_recording_does_not_change_the_origin_and_never_overwrites(tmp_path):
    client = OllamaLLM(LLM)
    client.observe(lambda send: Server())
    assert client.origin is ExecutionOrigin.REAL_LLM and client.model_id == LLM.model
    evidence = tmp_path / "exchanges.jsonl"
    evidence.write_text("kept")
    with pytest.raises(DataError, match="cannot be written"):
        local.run_local(CONFIG, tmp_path / "out", Server(), evidence)
    assert evidence.read_text() == "kept" and not (tmp_path / "out").exists()


def test_the_9b_candidate_changes_the_model_and_nothing_else():
    path = local.LOCAL_CONFIG.with_name("smoke_test_local_9b.json")
    small, large = CONFIG.model_dump(), local.load_local_config(path).model_dump()
    assert {k for k in small if small[k] != large[k]} == {"name", "llm"}
    assert {k for k in small["llm"] if small["llm"][k] != large["llm"][k]} == {"model", "digest"}
    assert large["llm"]["model"] == "qwen3.5:9b-q4_K_M"

