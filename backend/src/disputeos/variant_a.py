"""Variant A: one bounded model call over a preassembled case packet.

The model makes the recommendation. Code around it only assembles the packet,
limits the run and validates the answer. Every way this can go wrong ends in
ESCALATE with a run-failure code, and the reason is kept on the run record.
"""

import time
from collections.abc import Callable
from typing import Annotated, Literal

from pydantic import Field

from disputeos.budget import Budget
from disputeos.llm import LLMClient, LLMRequest
from disputeos.prompt import build_prompt
from disputeos.results import RunRecord, Termination
from disputeos.runs import (
    AgentRun,
    CallLimits,
    Outcome,
    RunClock,
    call_model,
    check_prompt_version,
    finish,
    judge_answer,
    stopped_by_gate,
)
from disputeos.schemas import CasePacket, EscalationCode
from disputeos.trace import Tracer


class VariantConfig(CallLimits):
    """Every limit that bounds one run."""

    variant_id: Literal["A"]
    max_packet_chars: Annotated[int, Field(gt=0)]


def _analyse(
    packet: CasePacket,
    client: LLMClient,
    request: LLMRequest,
    config: VariantConfig,
    sleep: Callable[[float], None],
    budget: Budget | None,
    tracer: Tracer,
) -> Outcome:
    outcome = Outcome()
    if stopped_by_gate(packet, outcome):
        return outcome
    if len(request.user) > config.max_packet_chars:
        outcome.stop(
            Termination.BUDGET_EXHAUSTED,
            EscalationCode.EXECUTION_LIMIT_EXHAUSTED,
            f"case packet is longer than {config.max_packet_chars} characters",
        )
        return outcome
    budgets = () if budget is None else (budget,)
    spans: list[str] = []
    response = call_model(
        client,
        request,
        config,
        outcome,
        sleep,
        budgets,
        on_attempt=lambda attempt: spans.append(tracer.model_call(1, len(spans) + 1, attempt)),
    )
    if response is not None:
        start = time.monotonic()
        judge_answer(packet, response, outcome)
        tracer.validation(spans[-1], outcome.issues, round((time.monotonic() - start) * 1000))
    return outcome


def trace_variant_a(
    packet: CasePacket,
    client: LLMClient,
    config: VariantConfig,
    *,
    experiment_id: str,
    dataset: str,
    sleep: Callable[[float], None] = time.sleep,
    budget: Budget | None = None,
) -> AgentRun:
    """Analyse one case. Model and provider problems never raise; they escalate."""
    check_prompt_version(config)
    clock = RunClock()
    tracer = Tracer(clock.run_id, clock.start)
    prompt = build_prompt(packet)
    request = LLMRequest(
        system=prompt.system,
        user=prompt.user,
        output_schema=prompt.output_schema,
        max_output_tokens=config.max_output_tokens,
        timeout_s=config.timeout_s,
    )
    outcome = _analyse(packet, client, request, config, sleep, budget, tracer)
    return finish(packet, client, config, prompt, outcome, clock, tracer, experiment_id, dataset)


def run_variant_a(
    packet: CasePacket, client: LLMClient, config: VariantConfig, **options: object
) -> RunRecord:
    """The record alone, for callers that need no trace."""
    return trace_variant_a(packet, client, config, **options).record
