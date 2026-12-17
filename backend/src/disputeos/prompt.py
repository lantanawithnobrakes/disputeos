"""Prompt assembly: fixed instructions plus a case packet or a case envelope as JSON."""

import hashlib
import json
from pathlib import Path

from disputeos.llm import ToolSpec
from disputeos.results import ModelAnalysis
from disputeos.schemas import CasePacket, Model, Text

PROMPT_VERSION = "0.3.1"
_PROMPTS = Path(__file__).resolve().parent / "prompts"
TASK_FILE = _PROMPTS / "analysis_task.md"  # The same task for every variant.
TOOLS_FILE = _PROMPTS / "agent_tools.md"  # Added for the tool-calling variant only.

HYBRID_FILE = _PROMPTS / "hybrid_assessment.md"  # Added for the hybrid variant only.

# Internal bookkeeping with no bearing on the dispute.
_HIDDEN = {"tenant_id", "case_id"}


class Prompt(Model):
    system: Text
    user: Text
    output_schema: dict
    prompt_sha256: Text
    packet_sha256: Text


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def packet_data(packet: CasePacket) -> dict:
    """One case as a model may see it, whole or through tools.

    Documents become numbered lines so that citations can be checked. JSON escaping
    keeps document text inside its string: it cannot close a delimiter and pose as
    instructions. That limits prompt injection but does not prevent it.
    """
    case = packet.case
    data = case.model_dump(mode="json", exclude={"documents"})
    for name in ("payment_events", "orders", "shipment_events", "subscription_events"):
        data[name] = [{k: v for k, v in r.items() if k not in _HIDDEN} for r in data[name]]
    del data["dispute"]["tenant_id"], data["dispute"]["status"]
    data["documents"] = [
        {
            "evidence_id": doc.evidence_id,
            "document_type": doc.document_type,
            "title": doc.title,
            "created_at": doc.model_dump(mode="json")["created_at"],
            "lines": {
                f"L{number}": line
                for number, line in enumerate(doc.content.splitlines(), start=1)
            },
        }
        for doc in case.documents
    ]
    data["policy_cards"] = [
        card.model_dump(mode="json", exclude={"source_url", "access_date", "source_note"})
        for card in packet.policy_cards
    ]
    return data


def packet_json(packet: CasePacket) -> str:
    return json.dumps(packet_data(packet), indent=1, ensure_ascii=False)


def build_prompt(packet: CasePacket) -> Prompt:
    system = TASK_FILE.read_text(encoding="utf-8").strip()
    schema = ModelAnalysis.model_json_schema()
    user = packet_json(packet)
    return Prompt(
        system=system,
        user=user,
        output_schema=schema,
        prompt_sha256=_sha256(system + json.dumps(schema, sort_keys=True)),
        packet_sha256=_sha256(user),
    )


def build_agent_prompt(
    packet: CasePacket,
    tools: tuple[ToolSpec, ...],
    limits: dict,
    assessment: dict | None = None,
) -> Prompt:
    """The same task and output contract, but only an envelope instead of the packet.

    ``assessment`` is what code established for the hybrid variant. It names records of
    the case but repeats no free text from them.
    """
    files = [TASK_FILE, TOOLS_FILE] + ([] if assessment is None else [HYBRID_FILE])
    texts = [f.read_text(encoding="utf-8").strip() for f in files]
    system = "\n\n".join(texts)
    schema = ModelAnalysis.model_json_schema()
    data = packet_data(packet)
    envelope = {name: data["dispute"][name] for name in ("case_id", "category", "response_due_at")}
    envelope |= {"snapshot_at": data["snapshot_at"], "limits": limits}
    if assessment is not None:
        envelope["assessment"] = assessment
    offered = [tool.model_dump(mode="json") for tool in tools]
    return Prompt(
        system=system,
        user=json.dumps(envelope, indent=1),
        output_schema=schema,
        prompt_sha256=_sha256(system + json.dumps([schema, offered], sort_keys=True)),
        packet_sha256=_sha256(packet_json(packet)),
    )
