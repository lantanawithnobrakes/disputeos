"""Hand-written model scripts for one pilot case, for the tests only.

No file states which action is right for the case. The scripted answer takes its action
from the policy code, which is asked once when the tests are imported.
"""

from conftest import TENANT
from disputeos.experiment import load_config
from disputeos.llm import FakeLLM
from disputeos.loader import CASE_DIRS, load_packet
from disputeos.scenarios import CONFIG_FILES, Step, respond
from disputeos.variant_c import run_variant_c

CASE = "PNR-002"

READ = (
    Step(calls=(("get_case", {}), ("get_policy", {}))),
    Step(
        calls=(
            ("get_payment_events", {}),
            ("get_order_events", {"order_id": "ORD-4502"}),
            ("get_shipment_events", {"order_id": "ORD-4502"}),
        )
    ),
    Step(
        calls=(
            ("get_evidence_document", {"evidence_id": "EVD-4502-2"}),
            ("get_evidence_document", {"evidence_id": "EVD-4502-4"}),
        )
    ),
)

_CHAT = {"source_id": "EVD-4502-4", "lines": "L7", "quote": "the grinder came yesterday"}

RECORD = Step(
    calls=(
        (
            "record_assessment",
            {
                "requirement_id": "PNR-R4",
                "status": "SATISFIED",
                "evidence_refs": [_CHAT],
                "explanation": "The customer wrote that the grinder came.",
            },
        ),
    )
)


def _claim(statement, evidence_refs, *items):
    policy_refs = [{"policy_id": "DEMO-PNR", "item": item} for item in items]
    return {"statement": statement, "evidence_refs": evidence_refs, "policy_refs": policy_refs}


_BODY = {
    "case_id": CASE,
    "reason_codes": [],
    "claims": [
        _claim(
            "The disputed charge of 249.50 EUR settled for ORD-4502 and no refund is recorded.",
            [
                {"source_id": "PEV-4502-3", "field": "amount_minor"},
                {"source_id": "EVD-4502-2", "lines": "L13", "quote": "Refund entries: none"},
            ],
            "PNR-R1",
        ),
        _claim(
            "SHP-4502 was delivered to ADDR-B14 on 2026-09-18.",
            [{"source_id": "SEV-4502-3", "field": "address_token"}],
            "PNR-R2",
            "PNR-R3",
        ),
        _claim("The customer later wrote that the grinder had arrived.", [_CHAT], "PNR-R4"),
    ],
    "contradictions": [],
    "missing_evidence": [],
    "next_actions": ["Check the draft and attach the tracking history."],
    "draft_response": "Order ORD-4502 was delivered to ADDR-B14 on 2026-09-18.",
}


def _action_the_policy_gives() -> str:
    """Run the hybrid design with an answer that only escalates, and read the code's decision."""
    escalating = {
        **_BODY,
        "recommended_action": "ESCALATE",
        "reason_codes": ["MISSING_CRITICAL_EVIDENCE"],
        "draft_response": None,
    }
    steps = [*READ, RECORD, Step(answer=escalating)]
    probe = run_variant_c(
        load_packet(TENANT, CASE, CASE_DIRS["pilot"]),
        FakeLLM([respond(number, step) for number, step in enumerate(steps, start=1)]),
        load_config(CONFIG_FILES["C"]).variant,
        experiment_id="EXP-test",
        dataset="pilot",
        sleep=lambda _: None,
    )
    return probe.record.decision.action.value


ACTION = _action_the_policy_gives()
ANSWER = {**_BODY, "recommended_action": ACTION}

# What the agent variants are fed: the hybrid design also records its assessment.
AGENT_SCRIPT = (*READ, Step(answer=ANSWER))
HYBRID_SCRIPT = (*READ, RECORD, Step(answer=ANSWER))
