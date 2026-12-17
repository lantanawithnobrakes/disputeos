# Architecture

Three variants solve the same task. A and B differ in how the model gets the facts. C adds deterministic checks and
lets code apply the policy.

```text
                      case packet (one tenant, one case, its policy card)
                                        │
                                  shared gates ──► ESCALATE without a model call
            ┌───────────────────────────┼───────────────────────────┐
        Variant A                   Variant B                   Variant C
        whole packet,               envelope, then              records checked by code ► ledger
        one model call              model ⇄ read-only tools     model ⇄ read-only tools + ledger
            └───────────────────────────┼───────────────────────────┘
                     schema ► source checks ► wording screen
                                        │         (C: then policy precedence applied to the ledger)
                     recommendation or ESCALATE ──► human review required
```

## What is the same and what differs

| | Variant A | Variant B | Variant C |
|---|---|---|---|
| Task instructions, output schema, policy cards, gates, answer checks, failure handling | Shared code and text | The same | The same |
| Case facts available | The packet | Exactly the packet, through tools. A test rebuilds one from the other for every case available | As B |
| First message | The packet | Case ID, category, deadline, snapshot time, limits | As B, plus what code established from the records |
| Extra instructions | None | `agent_tools.md` | Also `hybrid_assessment.md` |
| Extra checks | None needed | The dispute, the policy and every cited source must have been read | As B; the answer must also follow from the ledger |
| Who decides | The model | The model | The policy precedence, in code. A recommendation also needs the model to agree |
| Model calls | 1 plus retries | Up to the limits below | As B, with 32 instead of 24 tool calls for the assessments |

`packet_sha256` is equal for all variants on the same case, so paired runs can be matched. `prompt_sha256` differs,
because B and C add guides and tool definitions.

The reading check is what makes A and B comparable: A has every source in front of it, while an agent could guess an ID
that follows the usual pattern. It asks whether something was read, not whether it supports the claim.

## Variant C: code for records, a model for documents

```text
1  assess.py    structured records ► one ledger entry per requirement, plus triggers such as PARTIAL_REFUND
2  the loop     the model reads documents and calls record_assessment for what is open or disputed
3  the answer   same schema and checks as in A and B
4  decide.py    policy precedence over the ledger ► action, codes, gaps, origin
```

**What code settles.** Only what a structured record answers: settlement, order of payment events, amounts and
currencies, refunds, links between payment, order and subscription, delivery and cancellation times. Amounts are
integers in minor units, compared within one currency. Payment events are the record of what was charged, so a missing
settlement is a fact. Elsewhere, silence proves nothing: if no shipment is recorded, the requirement stays
`UNEVALUATED`, because a document may hold the answer.

**The evidence ledger** has one entry per requirement: policy version, status, origin (`DETERMINISTIC` or `LLM`),
references and a short explanation.

| Status | Meaning |
|---|---|
| `SATISFIED` | A source establishes it |
| `MISSING` | No qualifying evidence, or a record that fails a policy rule |
| `CONTRADICTED` | A record shows the opposite. This is not a gap |
| `AMBIGUOUS` | Sources disagree, or a link is uncertain. Carries the matching escalation code |
| `UNEVALUATED` | Nobody has answered it yet. Never counted as missing |

**What the model may do.** It answers open requirements. It may dispute a settled one by citing a source: as
`AMBIGUOUS` if sources disagree, or as `MISSING` if a source shows that the record is unreliable. The original entry
is kept, and a dispute that matters always escalates. Any other change to a settled entry is refused. Each assessment
must cite sources that were read, with exact quotes, and passes the same fact and wording checks as a claim.

**How the decision is made.** `decide.py` follows the precedence of the card.

| Situation | Result |
|---|---|
| A trigger applies, from records or from the model | `ESCALATE` with every code and its source |
| Exactly one requirement set is complete, and the model agrees | That recommendation |
| The model's answer does not follow from the ledger | The run fails closed: `ESCALATE` with `INVALID_MODEL_OUTPUT` |
| A requirement that matters was never assessed | The same. It is named, not reported as missing evidence |
| The model recommends, but the policy escalates | `ESCALATE`. The model's recommendation stays visible |
| No action is possible, every fact is known, no trigger explains it | `ESCALATE` with `NO_APPLICABLE_DECISION_RULE` |

`MISSING_CRITICAL_EVIDENCE` and `NO_APPLICABLE_DECISION_RULE` follow from the ledger. The model cannot set them.

**Who decided** is stored in every run record as `decision_origin`:

| Value | Meaning |
|---|---|
| `MODEL` | The model's recommendation, accepted after the checks (A and B) |
| `DETERMINISTIC` | A shared gate, or an action that records alone already give |
| `HYBRID` | The action needed the model's assessments |
| `FAIL_SAFE` | The run failed and escalated |

**No shortcut around the model.** Records can look complete and still be wrong. In SUB-101 and SUB-108 they point to a
defense, and only a document shows the conflict. So only the shared gates skip the model. Such a run has no attempts,
no tokens and the origin `DETERMINISTIC`.

## Tools

Defined in `tools.py`. Each has typed arguments and returns JSON.

| Tool | Argument | Returns | Use it |
|---|---|---|---|
| `get_case` | none | The dispute and an index of documents, without their text | First |
| `get_policy` | none | The policy card for this dispute | Before any recommendation |
| `get_payment_events` | `transaction_id`, optional | Authorizations, captures, settlements, refunds | To see what was charged or returned |
| `get_order_events` | `order_id`, optional | Orders with item, amount, promised date, address token | To link a payment to a purchase |
| `get_shipment_events` | `order_id`, optional | Carrier events with times and address tokens | When delivery or fulfilment matters |
| `get_subscription_events` | `subscription_id`, optional | Starts, renewals, cancellations | For subscription disputes |
| `get_evidence_document` | `evidence_id` | One document as numbered lines | To check or quote a source |
| `record_assessment` (C only) | Requirement, status, references, explanation | A confirmation | To answer an open requirement or dispute a settled one |

`record_assessment` writes only to the ledger of the current run. It is the one tool that is not read-only.

**Scope.** A `ToolBox` is built from one packet that the loader has already limited to a tenant and a case. No tool
accepts a tenant, a case or a path, and none of the tools changes a case, runs code, uses the network or reads labels. An ID
of another case gets the same answer as an ID that does not exist.

**Untrusted data.** Results other than the policy are marked `UNTRUSTED_CASE_DATA`. Text stays inside a JSON string.
This lowers the risk of prompt injection but does not remove it. What limits the damage is that the tools can only
read this case, and that every answer is checked.

**Errors** are structured: `UNKNOWN_TOOL`, `INVALID_ARGUMENTS`, `NOT_FOUND`, `REPEATED_CALL`, `LIMIT_REACHED`,
`INTERNAL_ERROR`. An empty list is not an error: it means that nothing is recorded.

## The loop

`variant_b.py` asks the model, runs the requested tools in order, adds the results to the conversation and asks again,
until the model answers without tool calls. The answer then goes through the same checks as in Variant A. An invalid
answer is not retried.

| Limit (offline configuration) | Value | When reached |
|---|---:|---|
| Model turns | 10 | `TURN_LIMIT` |
| Model calls, including retries | 14 | `BUDGET_EXHAUSTED` |
| Attempts per turn, temporary failures only | 2 | `MODEL_CALL_FAILED` |
| Tool calls | 24 (C: 32) | `TOOL_CALL_LIMIT` |
| Tool calls answered with an error | 3 | `REFUSED_CALL_LIMIT` on the fourth |
| Tokens reserved or used per run | 800,000 | `BUDGET_EXHAUSTED` |
| Time per run | 600 s | `TIME_LIMIT`, and each call's own limit shrinks to what is left |
| Tokens and calls per experiment | 8,000,000 and 200 | `BUDGET_EXHAUSTED`, and the experiment stops |

These values are assumptions for offline use. They are not tuned to any model. Every end except a validated answer
gives `ESCALATE` with a run-failure code and no draft. A tool that fails internally ends the run, so that a reading
error cannot look like missing evidence.

The time limit relies on the adapter to honour the timeout it is given. The loop cannot interrupt a running call; it
rejects a late answer.

## Traces

Every run has a trace: one span for the run, each model call, each requested tool call and the final validation. Variant C adds ledger changes and the policy decision. Runs and traces share the `run_id`.

```text
RUN                      why it stopped, who decided, model, origin
├─ ASSESSMENT (C)        by code: the first status of every requirement, triggers, duration
├─ MODEL_CALL turn 1     attempt, outcome, error class, duration, tokens or null, estimated cost
│  ├─ TOOL_CALL          name, arguments, executed or refused, result hash, size and IDs
│  └─ ASSESSMENT (C)     by the model: requirement, status before and after, cited sources
└─ MODEL_CALL turn 2
   ├─ VALIDATION         problems found
   └─ DECISION (C)       final ledger, codes with their source, the model's action, the result, its origin
```

- Fields follow the OpenTelemetry span model (trace, span and parent IDs, start, duration, status). `otel.py` converts
  them for Arize Phoenix. No server is needed to run or read anything ([observability](OBSERVABILITY.md)).
- A trace has no tool results and no model text. A result is stored as a hash, size and list of record IDs, and can be
  produced again from the case. Tool names, arguments and messages are cut to 200 printable ASCII characters.
- Token usage is `null` when unknown. Durations in the published examples measure a fake model and mean nothing.
- `check_trace` rejects missing, reordered or foreign spans.

```bash
disputeos show-trace evaluations/examples/variant_c_scripted_scenarios/traces.jsonl PNR-308
```

## Running a local model

```text
configuration ─► preflight-local (server facts only) ─► probe-local (made-up data) ─► same runner, checks and records
```

`local.py` and `ollama_adapter.py` talk to Ollama at a loopback address. The variants do not know which adapter they
use. One difference stays inside the adapter: for Variants B and C, the final answer is requested a second time without
tools, under the schema. [Local inference](LOCAL_INFERENCE.md#how-the-adapter-works) explains why.

## Running a paid model

```text
configuration ─► preflight (no call) ─► authorization by SHA-256 ─► adapter ─► same runner, checks and records
```

This path is **disabled**: the budget for paid APIs is USD 0. `real.py` is the only way to the adapter. Its configuration lists cases and variants, one model, prices and one budget
for everything. All variants of a case run before the next case, so that an early stop leaves complete comparisons.
The variants do not know which adapter they use. [Provider setup](PROVIDER_INTEGRATION.md) describes the safeguards.

A client with canned provider responses is always `SIMULATED` and has a `fake-` model ID. The run record rejects any
other combination.

## Storage and human review

`store.py` keeps runs and reviews in one SQLite file, by default `artifacts/disputeos.db`.

| Table | Content |
|---|---|
| `runs` | The complete run record and its trace, as saved, with a SHA-256 |
| `reviews` | Decision (`CONFIRMED`, `REJECTED`, `ESCALATED`), reason, reviewer ID, time, and the hash of the run that was reviewed |

Both are append-only: database triggers refuse changes and deletions, and a run that no longer matches its hash is not
shown. This catches mistakes, not a person with full access to the file. A later review does not replace an earlier
one; the last one counts. Every read and review names a tenant.

`Store.case` returns a `CaseView`: the case, all runs with evidence and trace, and their reviews. It is the read model
for a later browser interface, and `disputeos history <case> --json` prints it. There is no login. The reviewer ID is
what the person types.

## Replay file

`export-replay` writes cases, run records and traces into one JSON file with a version, one `execution_origin` and the
notice to show with it. A file with mixed origins or the wrong notice is rejected, which is meant to keep a page from showing
simulated runs as real ones. Reviews are left out because they may name people. A static page needs nothing else.

## Modules

| Module | Role |
|---|---|
| `runs.py` | What all variants share: bounded call, answer check, escalation, run record |
| `local.py`, `ollama_adapter.py` | Preflight, probe and runs with a local model |
| `real.py`, `anthropic_adapter.py`, `pricing.py` | Runs with Claude, disabled, and what they would cost |
| `otel.py`, `store.py`, `replay.py` | Trace export, SQLite review workflow, replay file |
| `variant_a.py`, `variant_b.py`, `variant_c.py` | The three variants. C uses the loop of B |
| `assess.py`, `ledger.py`, `decide.py` | Deterministic assessment, evidence ledger, policy decision |
| `tools.py`, `trace.py` | Tool registry and spans |
| `scenarios.py` | Runs hand-written scripts through the real loop |
| `llm.py` | Model interface and the fake model |
| `safety.py`, `results.py`, `budget.py`, `prompt.py` | Checks, contracts, budget, prompts |

## Not built

A public backend, a login and any connection to a payment system. The browser interface in `frontend/` only replays
recorded runs. The
local adapter has run one small model on one case ([results](RESULTS.md)). The paid adapter is switched off and has never
been called.
