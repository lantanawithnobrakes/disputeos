"""Deterministic, read-only loading of cases and policy cards."""

import json
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from disputeos.schemas import (
    CaseBundle,
    CasePacket,
    EvidenceDocument,
    EvidenceRef,
    Identifier,
    PolicyCard,
)

# Datasets sit in the repository, not in the package: use an editable install.
REPO_ROOT = Path(__file__).resolve().parents[2]
CASE_DIRS = {
    name: REPO_ROOT / "datasets" / name / "cases"
    for name in ("pilot", "development", "calibration", "challenge")
}
PILOT_CASES_DIR = CASE_DIRS["pilot"]
POLICIES_DIR = Path(__file__).resolve().parent / "policies"

_IDENTIFIER = TypeAdapter(Identifier)


class DataError(Exception):
    """Source data is missing, malformed or inconsistent."""


class CaseNotFoundError(DataError):
    """No such case for this tenant (also raised when another tenant owns it)."""


def read_text(path: Path) -> str:
    # Bytes, not read_text(): newline translation would break the sha256 check.
    try:
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise DataError(f"{path.name}: cannot read file ({exc.__class__.__name__})") from exc


def describe(error: ValidationError) -> str:
    """One line per problem, without echoing input values."""
    lines = []
    for item in error.errors(include_url=False, include_input=False):
        where = ".".join(str(part) for part in item["loc"]) or "record"
        lines.append(f"  {where}: {item['msg']}")
    return "\n".join(lines)


def _read_case(case_dir: Path) -> CaseBundle:
    """Read ``case.json`` and attach the text of each referenced document."""
    name = case_dir.name
    try:
        raw = json.loads(read_text(case_dir / "case.json"))
        documents = raw["documents"]
        for document in documents:
            path = (case_dir / document["locator"]).resolve()
            if not path.is_relative_to(case_dir.resolve()):
                raise DataError(f"{name}: document locator escapes the case directory")
            document["content"] = read_text(path)
    except json.JSONDecodeError as exc:
        raise DataError(f"{name}: case.json is not valid JSON ({exc})") from exc
    except (KeyError, TypeError) as exc:
        raise DataError(f"{name}: case.json needs documents[] with a locator each") from exc

    try:
        bundle = CaseBundle.model_validate_json(json.dumps(raw))
    except ValidationError as exc:
        raise DataError(f"{name}: invalid case\n{describe(exc)}") from exc
    if bundle.dispute.case_id != name:
        raise DataError(f"{name}: directory name does not match {bundle.dispute.case_id}")
    return bundle


def load_dataset(cases_dir: Path = PILOT_CASES_DIR) -> dict[str, CaseBundle]:
    """Load every case, sorted by ID, and reject record IDs reused across cases."""
    bundles = {d.name: _read_case(d) for d in sorted(cases_dir.iterdir()) if d.is_dir()}
    owner: dict[str, str] = {}
    for case_id, bundle in bundles.items():
        for record_id in bundle.records():
            if record_id in owner:
                raise DataError(f"duplicate ID {record_id} in {owner[record_id]} and {case_id}")
            owner[record_id] = case_id
    return bundles


def load_policies(policies_dir: Path = POLICIES_DIR) -> tuple[PolicyCard, ...]:
    """Load policy cards; at most one active card per category."""
    cards: dict[str, PolicyCard] = {}
    for path in sorted(policies_dir.glob("*.json")):
        try:
            card = PolicyCard.model_validate_json(read_text(path))
        except ValidationError as exc:
            raise DataError(f"{path.name}: invalid policy card\n{describe(exc)}") from exc
        if card.category in cards:
            raise DataError(f"{path.name}: second policy card for {card.category}")
        cards[card.category] = card
    return tuple(cards.values())


def load_packet(
    tenant_id: str, case_id: str, cases_dir: Path = PILOT_CASES_DIR
) -> CasePacket:
    """Build the runtime context for one case, scoped to the requesting tenant.

    An unsupported category yields no policy cards; callers must escalate it.
    """
    not_found = CaseNotFoundError(f"case {case_id!r} not found for tenant {tenant_id!r}")
    try:
        _IDENTIFIER.validate_python(case_id)
    except ValidationError:
        raise not_found from None
    case_dir = cases_dir / case_id
    if not case_dir.is_dir():
        raise not_found
    bundle = _read_case(case_dir)
    if bundle.dispute.tenant_id != tenant_id:
        raise not_found
    cards = tuple(c for c in load_policies() if c.category == bundle.dispute.category)
    return CasePacket(case=bundle, policy_cards=cards)


def resolve_ref(bundle: CaseBundle, ref: EvidenceRef) -> str:
    """Return the text a reference points to, or raise if it does not resolve.

    Only this case's records are searched, so a reference cannot reach another
    case. Resolving proves the source exists, not that it supports a claim.
    """
    record = bundle.records().get(ref.source_id)
    if record is None:
        raise DataError(f"{ref.source_id} does not resolve in {bundle.dispute.case_id}")

    if ref.field is not None:
        values = record.model_dump(mode="json")
        if ref.field not in values:
            raise DataError(f"{ref.source_id} has no field {ref.field!r}")
        return str(values[ref.field])

    if not isinstance(record, EvidenceDocument):
        raise DataError(f"{ref.source_id} is not a document, so it has no lines")
    first, _, last = ref.lines.partition("-")
    start, end = int(first[1:]), int((last or first)[1:])
    lines = record.content.splitlines()
    if not start <= end <= len(lines):
        raise DataError(f"{ref.source_id} has no lines {ref.lines}")
    text = "\n".join(lines[start - 1 : end])
    if ref.quote is not None and ref.quote not in text:
        raise DataError(f"{ref.source_id} {ref.lines} does not contain the quoted text")
    return text
