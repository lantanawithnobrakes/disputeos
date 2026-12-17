"""Runs with a real model: configuration, preflight, authorization and stopping rules.

Nothing here runs by default. A run needs the optional SDK, a dedicated key in the
environment and the SHA-256 of the exact configuration, typed by the person who accepts
its cost. Changing any value of the configuration makes an earlier authorization void.
"""

import hashlib
import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from importlib import metadata
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, ValidationError, model_validator

from disputeos import llm
from disputeos.budget import Budget, reservation_tokens
from disputeos.experiment import execute, run_case
from disputeos.llm import FakeLLM, LLMClient, LLMTimeout, LLMUnavailable
from disputeos.loader import CASE_DIRS, REPO_ROOT, DataError, describe, load_packet, read_text
from disputeos.pricing import Pricing, microusd, usd
from disputeos.results import DecisionSource, ExecutionOrigin, RunRecord
from disputeos.runs import check_prompt_version, config_sha256
from disputeos.safety import escalation_gate
from disputeos.schemas import CasePacket, Identifier, Model
from disputeos.variant_a import VariantConfig
from disputeos.variant_b import AgentConfig
from disputeos.variant_c import HybridConfig

SMOKE_CONFIG = REPO_ROOT / "evaluations" / "configs" / "smoke_test_real.json"
# A name of our own: the SDK's variables may hold credentials meant for another program.
KEY_VARIABLE = "DISPUTEOS_ANTHROPIC_API_KEY"
SDK_VERSION = "2.21.0"
_FORBIDDEN_VARIABLES = {
    "ANTHROPIC_LOG": "would print requests",
    "ANTHROPIC_CUSTOM_HEADERS": "would change requests",
}
_MAX_PRICE_AGE_DAYS = 30
REAL_NOTE = (
    "REAL: a language model produced these runs on synthetic cases. They have not been "
    "scored. Any cost shown is an estimate."
)
_DISABLED = "disabled: the approved budget for paid APIs is USD 0"
TRANSPORT_NOTE = (
    "SIMULATED: canned provider responses produced these runs. They are not LLM results "
    "and say nothing about accuracy, cost or speed."
)


class ModelSettings(Model):
    """Models that the adapter was written for. Another one needs a review of its API."""

    provider: Literal["anthropic"]
    model: Literal["claude-sonnet-5", "claude-sonnet-5-5"]
    effort: Literal["low", "medium", "high", "xhigh", "max"]


Variant = Annotated[VariantConfig | AgentConfig | HybridConfig, Field(discriminator="variant_id")]


class RealConfig(Model):
    """Everything that decides what is sent and what it may cost."""

    name: Identifier
    dataset: Literal["pilot", "development", "challenge"]
    tenant_id: Identifier
    case_ids: Annotated[tuple[Identifier, ...], Field(min_length=1)]
    llm: ModelSettings
    pricing: Pricing
    max_cost_usd: Annotated[str, StringConstraints(pattern=r"^\d{1,3}\.\d{2}$")]
    max_experiment_tokens: Annotated[int, Field(gt=0)]
    max_experiment_calls: Annotated[int, Field(gt=0)]
    variants: Annotated[tuple[Variant, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def _lists_hold_each_item_once(self) -> "RealConfig":
        for name, items in (
            ("case_ids", self.case_ids),
            ("variants", [v.variant_id for v in self.variants]),
        ):
            if len(set(items)) != len(items):
                raise ValueError(f"duplicate entry in {name}")
        return self


def load_real_config(path: Path = SMOKE_CONFIG) -> RealConfig:
    try:
        return RealConfig.model_validate_json(read_text(path))
    except ValidationError as exc:
        raise DataError(f"{path.name}: invalid real-run config\n{describe(exc)}") from exc


def _packets(config: RealConfig) -> list[CasePacket]:
    cases_dir = CASE_DIRS[config.dataset]
    return [load_packet(config.tenant_id, case_id, cases_dir) for case_id in config.case_ids]


# --- Preflight ------------------------------------------------------------------------


class Check(Model):
    name: str
    passed: bool
    detail: str
    blocking: bool = True  # A diagnostic is reported and stops nothing.


def _sdk_version() -> str | None:
    try:
        return metadata.version("anthropic")
    except metadata.PackageNotFoundError:
        return None


def _key_problem(key: str | None) -> str | None:
    """Never repeats any part of the key."""
    if not key:
        return f"{KEY_VARIABLE} is not set"
    if not key.startswith("sk-ant-api"):
        return f"{KEY_VARIABLE} does not hold an API key of the Claude Console"
    return None


def preflight(
    config: RealConfig, environ: Mapping[str, str] = os.environ, today: date | None = None
) -> tuple[Check, ...]:
    """Everything that can be checked without a call. It contacts nobody."""
    today = today or datetime.now(UTC).date()
    installed = _sdk_version()
    key_problem = _key_problem(environ.get(KEY_VARIABLE))
    unwanted = [f"{name} {why}" for name, why in _FORBIDDEN_VARIABLES.items() if environ.get(name)]
    age = (today - config.pricing.checked_on).days
    gated = [p.case.dispute.case_id for p in _packets(config) if escalation_gate(p) is not None]
    try:
        for variant in config.variants:
            check_prompt_version(variant)
        prompt_problem = None
    except ValueError as exc:
        prompt_problem = str(exc)
    dearest = max(_first_call_microusd(config, p) for p in _packets(config))
    limit = microusd(config.max_cost_usd)
    results = (
        ("Paid calls", llm.PAID_CALLS_ENABLED, "enabled" if llm.PAID_CALLS_ENABLED else _DISABLED),
        ("SDK", installed == SDK_VERSION, f"needs {SDK_VERSION}, found {installed or 'none'}"),
        ("API key", key_problem is None, key_problem or "set; the value is never shown"),
        ("Environment", not unwanted, "; ".join(unwanted) or "no variable changes requests"),
        ("Prompt version", prompt_problem is None, prompt_problem or "matches the code"),
        (
            "Prices",
            0 <= age <= _MAX_PRICE_AGE_DAYS,
            f"checked on {config.pricing.checked_on}, {age} days ago",
        ),
        ("Cases", not gated, f"stopped by a gate: {gated}" if gated else "all reach the model"),
        (
            "Budget",
            dearest <= limit,
            f"limit {config.max_cost_usd} USD; the dearest first call reserves {usd(dearest)} USD",
        ),
    )
    return tuple(Check(name=n, passed=p, detail=d) for n, p, d in results)


def _rehearse(config: RealConfig, packet: CasePacket) -> list[list[int]]:
    """Input reservations of every call if the fake model played each variant."""
    sizes = []
    for variant in config.variants:
        client = FakeLLM()
        run_case(packet, client, variant, experiment_id="rehearsal", dataset=config.dataset)
        overhead = config.pricing.overhead_tokens_per_call
        sizes.append(
            [reservation_tokens(r) - r.max_output_tokens + overhead for r in client.requests]
        )
    return sizes


def _first_call_microusd(config: RealConfig, packet: CasePacket) -> int:
    return max(
        config.pricing.reserve(calls[0], variant.max_output_tokens)
        for variant, calls in zip(config.variants, _rehearse(config, packet), strict=True)
        if calls
    )


def rehearsal(config: RealConfig) -> dict[str, int]:
    """Calls and worst-case input tokens per variant for the fixed steps of the fake model.

    A real model chooses its own steps, so this shows an order of magnitude only.
    """
    totals = {}
    for packet in _packets(config):
        for variant, calls in zip(config.variants, _rehearse(config, packet), strict=True):
            count, tokens = totals.get(variant.variant_id, (0, 0))
            totals[variant.variant_id] = (count + len(calls), tokens + sum(calls))
    return totals


# --- Authorization --------------------------------------------------------------------


@dataclass(frozen=True)
class Authorization:
    """Permission to spend up to the limit of exactly one configuration."""

    config_sha256: str


def authorize(config: RealConfig, typed_sha256: str) -> Authorization:
    expected = config_sha256(config)
    if typed_sha256 != expected:
        raise DataError("not authorized: the given SHA-256 does not match this configuration")
    return Authorization(expected)


def connect(config: RealConfig, environ: Mapping[str, str] = os.environ) -> LLMClient:
    """Build the real client. The key goes into the SDK and nowhere else."""
    if not llm.PAID_CALLS_ENABLED:
        raise DataError(f"paid API calls are {_DISABLED}")
    key = environ.get(KEY_VARIABLE)
    problem = _key_problem(key)
    if problem:
        raise DataError(problem)
    from disputeos.anthropic_adapter import AnthropicLLM  # Optional dependency.

    return AnthropicLLM(key, config.llm.model, config.llm.effort, config.pricing)


# --- Execution ------------------------------------------------------------------------


class _StopRules:
    """Failures that would repeat for every case must not be paid for again and again."""

    def __init__(self) -> None:
        self.failed_in_a_row = 0

    def __call__(self, run: RunRecord) -> str | None:
        if run.decision_source is DecisionSource.SAFETY_GATE:
            return None
        errors = [a.error for a in run.attempts if a.error and a.error.startswith("LLM")]
        temporary = (LLMTimeout.__name__, LLMUnavailable.__name__)
        permanent = next((e for e in errors if not e.startswith(temporary)), None)
        if permanent is not None:
            return f"a call failed for a reason that will not go away: {permanent}"
        if run.raw_output is not None:  # The model answered, whatever the checks say.
            self.failed_in_a_row = 0
            return None
        self.failed_in_a_row += 1
        return "two runs in a row ended without an answer" if self.failed_in_a_row > 1 else None


def _code_sha256() -> str:
    """One hash over the package, because a run must be traceable to its code."""
    digest = hashlib.sha256()
    root = Path(__file__).parent
    for path in sorted(p for p in root.rglob("*") if p.suffix in (".py", ".md", ".json")):
        digest.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def run_real(
    config: RealConfig,
    authorization: Authorization | None,
    out_dir: Path | None = None,
    client: LLMClient | None = None,
) -> Path:
    """Run every case through every variant with one model, within one budget.

    All variants of a case run before the next case, so that an early stop leaves
    complete comparisons behind.
    """
    if authorization is None or authorization.config_sha256 != config_sha256(config):
        raise DataError("real LLM runs need an authorization for exactly this configuration")
    failed = [check for check in preflight(config) if not check.passed] if client is None else []
    if failed:
        raise DataError("preflight failed: " + "; ".join(f"{c.name}: {c.detail}" for c in failed))
    client = client or connect(config)
    budget = Budget(
        config.max_experiment_tokens,
        config.max_experiment_calls,
        "experiment budget",
        max_cost_microusd=microusd(config.max_cost_usd),
    )
    real = client.origin is ExecutionOrigin.REAL_LLM
    return execute(
        [(packet, variant) for packet in _packets(config) for variant in config.variants],
        client,
        budget,
        config=config,
        dataset=config.dataset,
        note=REAL_NOTE if real else TRANSPORT_NOTE,
        out_dir=out_dir,
        environment={"anthropic_sdk": _sdk_version(), "code_sha256": _code_sha256()},
        stop_after=_StopRules(),
    )
