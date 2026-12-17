# Results

As of 2026-12-17. Everything here is about synthetic data.

## Real runs: `qwen3.5:4b-q4_K_M`

Executed on 2026-12-16 on a free cloud GPU (Tesla T4, Ollama 0.40.22), one case (PNR-002). Nine runs were planned. A stop
rule ended the experiment after two runs in a row gave no answer, so **six runs are `NOT_RUN`**, and they are not missing
at random.

| | A | B | C |
|---|---|---|---|
| Validated, correct decisions | 0 of 1 | 0 of 1 | 0 of 1 |
| 95 % interval | 0 % to 79 % | 0 % to 79 % | 0 % to 79 % |
| How the run ended | Answer rejected by the checks | Refused-call limit | Refused-call limit |
| Delivered action | `ESCALATE` (fail-safe) | `ESCALATE` (fail-safe) | `ESCALATE` (fail-safe) |
| Valid source references | 0 of 7 | no answer | no answer |
| Exact quotes | 5 of 6 | no answer | no answer |
| Invented amounts, dates or times | 0 of 14 | no answer | no answer |
| Refused tool calls | no tools | 4 of 13 | 4 of 14 |
| Ledger entries consistent with the records | no ledger | no ledger | 6 of 6 |
| Tokens, input and output | 7,229 | 39,458 | 52,213 |
| Run time | 23.6 s | 11.7 s | 20.8 s |

A fail-safe escalation contains a failure. It is not a decision and gets no credit.

- **A** answered, but its source references broke the required format, and one source and one policy item do not exist.
- **B** repeated a call and used a wrong ID until it reached the limit for refused calls.
- **C** read its sources and kept a consistent ledger, then tried to change settled entries instead of answering.

The run records are in [`evaluations/results`](../evaluations/results), with raw model answers and model-written text
removed. They keep the note written at run time, "not scored"; automated checks scored them afterwards, and no formal
semantic evaluation exists. The counts that depend on reference labels cannot be recomputed from this release; that
no run produced a validated decision can.

## Semantic findings: `EXPLORATORY`

The run checks do not compare meanings, so an AI judge was tried once. It was **not eligible**:

| Calibration of the judge | Result | Target |
|---|---|---|
| Approval agreement | 68 of 72 | at least 90 % |
| False approvals | 2 of 42 | at most 5 % |
| Critical false approvals | **2** | none |
| Exact verdict agreement, abstentions | 66 of 72, 0 | reported |

On the one rejected answer of Variant A it found 1 of 4 claims supported by their own references and failed all five
rationale criteria. **These are not metrics of the system or of the model.** "Not supported" does not mean false.

Limits of that cycle: the reference verdicts had an AI-assisted review only; reviewer and judge came from the same named
model family, which the eligibility check compares by name only and did not detect; each batch ran in one conversation
instead of one per task; the exact model digest and settings are not available.

Formal semantic support and rationale correctness are **not available**.

## Not evaluated

| Item | Status | Note |
|---|---|---|
| `qwen3.5:9b-q4_K_M` | `NOT_EVALUATED` | Configuration prepared; no free GPU was available |
| Held-out test set v1.0 | `NOT_EVALUATED` | 48 cases, 30 core and 18 safety, frozen on 2026-12-17 |

Held-out manifest SHA-256: `78788a5edae04c771bba219c9d020bf8d389455ec01ba98e9d21c7698327b90f`. These are statements of
the author. Nothing in this release verifies them.
