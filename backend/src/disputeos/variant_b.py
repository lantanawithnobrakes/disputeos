"""Variant B: an agent that chooses which read-only tools to call for one case.

The task, output contract, policy, gates and answer checks are those of Variant A.
The model starts with a case envelope instead of the whole packet and gathers facts
in a bounded loop. Any limit, refusal or failure ends in ESCALATE, never in a
recommendation, and every step is kept in a trace.
"""

import time
from collections.abc import Callable
from typing import Annotated, Literal

from pydantic import Field

from disputeos.budget import Budget
from disputeos.llm import FinishReason, LLMClient, LLMRequest, LLMResponse, ToolReply, ToolTurn
from disputeos.prompt import Prompt, build_agent_prompt
from disputeos.results import ModelAnalysis, Termination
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
from disputeos.tools import ToolBox, ToolError, refuse, tool_specs
from disputeos.trace import Tracer

_LIMIT = EscalationCode.EXECUTION_LIMIT_EXHAUSTED


class AgentLimits(CallLimits):
    """Every limit that bounds one agent run. Retries count as model calls."""

    max_turns: Annotated[int, Field(ge=1, le=30)]
    max_model_calls: Annotated[int, Field(ge=1)]
    max_tool_calls: Annotated[int, Field(ge=1)]
    max_refused_calls: Annotated[int, Field(ge=0)]  # Any call answered with an error.
    max_run_tokens: Annotated[int, Field(gt=0)]
    max_run_s: Annotated[float, Field(gt=0)]


class AgentConfig(AgentLimits):
    variant_id: Literal["B"]


def unread(packet: CasePacket, box: ToolBox, analysis: ModelAnalysis) -> tuple[str, ...]:
    """Problems with an answer that rests on something the agent never read.

    Variant A always has the dispute, the policy and every source in front of it. An
    agent can guess an ID, so reading has to be checked.
    """
    needed = [packet.case.dispute.case_id, *(card.policy_id for card in packet.policy_cards)]
    issues = [f"the agent did not read {x}" for x in needed if x not in box.retrieved]
    known = packet.case.records()
    for name, items in (("claim", analysis.claims), ("contradiction", analysis.contradictions)):
        for number, item in enumerate(items, start=1):
            issues += [
                f"{name} {number}: {ref.source_id} was cited but never read"
                for ref in item.evidence_refs
                if ref.source_id in known and ref.source_id not in box.retrieved
            ]
    return tuple(dict.fromkeys(issues))


class _Agent:
    """The state of one run: the conversation, the counters and the trace."""

    def __init__(
        self,
        box: ToolBox,
        config: AgentLimits,
        tracer: Tracer,
        outcome: Outcome,
        after_tool: Callable[[str], None],
    ) -> None:
        self.box, self.config, self.tracer, self.outcome = box, config, tracer, outcome
        self.after_tool = after_tool
        self.turns: list[ToolTurn] = []
        self.tool_calls = self.refused_calls = 0

    def _opaque_tokens(self, response: LLMResponse) -> int:
        """Nothing the model sent back can hold more tokens than its whole output."""
        if not response.opaque:
            return 0
        known = response.usage is not None
        return response.usage.output_tokens if known else self.config.max_output_tokens

    def run_tools(self, turn: int, parent: str, response: LLMResponse) -> bool:
        """Answer every requested call in order. False means the run has to stop."""
        replies = []
        for call in response.tool_calls:
            start = time.monotonic()
            if self.outcome.termination is None and self.tool_calls >= self.config.max_tool_calls:
                note = f"the agent asked for more than {self.config.max_tool_calls} tool calls"
                self.outcome.stop(Termination.TOOL_CALL_LIMIT, _LIMIT, note)
            if self.outcome.termination is not None:  # Recorded as requested, not executed.
                result = refuse(call, ToolError.LIMIT_REACHED, "the run has ended")
            else:
                self.tool_calls += 1
                result = self.box.run(call)
            duration = round((time.monotonic() - start) * 1000)
            self.tracer.tool_call(parent, turn, call, result, duration)
            self.after_tool(parent)
            if self.outcome.termination is not None:
                continue
            if result.error is ToolError.INTERNAL_ERROR:
                # Missing evidence that the system failed to read must not look like a fact.
                code = EscalationCode.TOOL_FAILURE
                self.outcome.stop(Termination.TOOL_FAILURE, code, "a tool failed while reading")
            elif result.error is not None:
                self.refused_calls += 1
                if self.refused_calls > self.config.max_refused_calls:
                    note = f"more than {self.config.max_refused_calls} tool calls were refused"
                    self.outcome.stop(Termination.REFUSED_CALL_LIMIT, _LIMIT, note)
            replies.append(
                ToolReply(
                    call_id=call.call_id,
                    content=result.content,
                    is_error=result.error is not None,
                )
            )
        self.turns.append(
            ToolTurn(
                text=response.text,
                tool_calls=response.tool_calls,
                replies=tuple(replies),
                opaque=response.opaque,
                opaque_tokens=self._opaque_tokens(response),
            )
        )
        return self.outcome.termination is None


def drive(
    packet: CasePacket,
    client: LLMClient,
    prompt: Prompt,
    config: AgentLimits,
    clock: RunClock,
    tracer: Tracer,
    sleep: Callable[[float], None],
    budget: Budget | None,
    box: ToolBox,
    check: Callable[[ModelAnalysis], tuple[str, ...]],
    after_tool: Callable[[str], None] = lambda parent: None,
) -> Outcome:
    """The bounded loop of the agentic variants. ``check`` adds rules for the answer.

    ``after_tool`` is told the model call behind each handled tool call.
    """
    request = LLMRequest(
        system=prompt.system,
        user=prompt.user,
        output_schema=prompt.output_schema,
        max_output_tokens=config.max_output_tokens,
        timeout_s=config.timeout_s,
        tools=tool_specs(box.tools),
    )
    outcome = Outcome()
    if stopped_by_gate(packet, outcome):
        return outcome
    agent = _Agent(box, config, tracer, outcome, after_tool)
    run_budget = Budget(config.max_run_tokens, config.max_model_calls, "run budget")
    budgets = (run_budget,) if budget is None else (run_budget, budget)
    for turn in range(1, config.max_turns + 1):
        spans: list[str] = []
        response = call_model(
            client,
            request.model_copy(update={"turns": tuple(agent.turns)}),
            config,
            outcome,
            sleep,
            budgets,
            deadline=clock.start + config.max_run_s,
            on_attempt=lambda attempt, turn=turn, spans=spans: spans.append(
                tracer.model_call(turn, len(spans) + 1, attempt)
            ),
        )
        if response is None:
            return outcome
        # A cut-off or refused answer is judged, and fails, even if it holds tool calls.
        if response.tool_calls and response.finish_reason is FinishReason.COMPLETE:
            if not agent.run_tools(turn, spans[-1], response):
                return outcome
            continue
        start = time.monotonic()
        judge_answer(packet, response, outcome, check)
        tracer.validation(spans[-1], outcome.issues, round((time.monotonic() - start) * 1000))
        return outcome
    note = f"no final answer within {config.max_turns} model turns"
    outcome.stop(Termination.TURN_LIMIT, _LIMIT, note)
    return outcome


def run_variant_b(
    packet: CasePacket,
    client: LLMClient,
    config: AgentConfig,
    *,
    experiment_id: str,
    dataset: str,
    sleep: Callable[[float], None] = time.sleep,
    budget: Budget | None = None,
) -> AgentRun:
    """Analyse one case. Model, tool and provider problems never raise; they escalate."""
    check_prompt_version(config)
    clock = RunClock()
    tracer = Tracer(clock.run_id, clock.start)
    box = ToolBox(packet)
    limits = {"max_turns": config.max_turns, "max_tool_calls": config.max_tool_calls}
    prompt = build_agent_prompt(packet, tool_specs(box.tools), limits)
    outcome = drive(
        packet,
        client,
        prompt,
        config,
        clock,
        tracer,
        sleep,
        budget,
        box,
        check=lambda analysis: unread(packet, box, analysis),
    )
    return finish(packet, client, config, prompt, outcome, clock, tracer, experiment_id, dataset)
