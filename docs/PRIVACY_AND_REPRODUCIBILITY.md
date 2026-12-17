# Privacy and reproducibility

This repository is a publication copy of a private working repository. Some material was left out, and that limits
what can be reproduced.

| Left out | Why | What you cannot do here |
|---|---|---|
| Reference labels and benchmark manifests | They would end the value of the cases as a test, and state expected answers | Score runs or re-run the evaluator. Published totals cannot be recomputed |
| Judge calibration set, rubric and submissions | Same | Reproduce the judge's eligibility figures |
| Held-out cases and labels | They have to stay unseen to be a test | Check anything about them beyond the stated counts and hash |
| Raw model answers, model-written explanations, request IDs | Model text from private runs is not needed to show what happened | Re-check the failed answer yourself. The failed checks, proposed action, tool calls, tokens and timings are kept |
| Scripted demonstrations on the case the real model ran on | A demonstration states an action, and this repository states no expected action for that case | Replay a scripted run of that case |
| Internal specifications, phase reports, execution tooling | Working material | Rebuild the history of decisions |

**Kept on purpose**

- The runtime prompt templates (`backend/src/disputeos/prompts/`). The code does not run without them.
- Scripted scenarios with their `expected_action` field. The field says how the loop must react to the script; for
  those cases it amounts to showing an answer, so they cannot serve as a blind test.

**Effects on records and hashes**

- The real run's `runs.jsonl` and `traces.jsonl` are reduced, so their hashes differ from those of the original files.
  The hashes listed inside the real evaluation export identify the originals.
- The tests take the action of a hand-written answer from the policy code at run time
  (`backend/tests/pilot_script.py`) instead of writing it down.
- The web interface holds its own reduced copy of the data and checks each file's SHA-256 before showing it.
  `scripts/check_consistency.py` checks that it still matches the backend's exports.
