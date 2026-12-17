# DisputeOS

**Evidence-grounded, human-supervised decision support for merchant-side card payment disputes.**
A portfolio project: a Python analysis backend and a static web interface that replays recorded runs.

> **Portfolio prototype on synthetic data.** Not production software, not certified, and not affiliated with any
> payment network, processor or bank. The policy rules are invented for this demonstration. A small model was run on
> one case, once per design, and **none of the three runs gave a validated decision.** Model performance is not
> demonstrated.

**Live demo:** <https://lantanawithnobrakes.github.io/disputeos/> · **Run it locally:** [below](#run-and-test-it-locally)

![Project page](docs/images/project-page.png)

## The problem

When a customer questions a card payment, an operations analyst has to reconcile payment, order and delivery records
and written messages before a deadline, then contest the dispute, accept it or hand it to someone else. A language
model can read all of that, and it can also invent a source, miss a contradiction or push past a rule while sounding
sure.

DisputeOS asks one question: **how much should a model decide?** It drafts a recommendation, ties statements to
sources, stops when a check fails and leaves the decision to a person.

## Interactive demo

Three guided walkthroughs, each a few minutes of reading with links into the application:

| Walkthrough | What it shows | Origin of the run |
|---|---|---|
| `PNR-308` Conflicting delivery evidence | A carrier note overturns a tracking record; the case is escalated to a person | **Simulated** |
| `PNR-003` A rejected model proposal | A scripted answer contradicts the record and is refused | **Simulated** |
| `PNR-002` A real model that failed | A small open-weight model is stopped in all three designs | **Real LLM** |

"Simulated" means a hand-written script stood in for a model. It shows how the controls react and says nothing about
accuracy, cost or speed.

The application also has a dispute queue, a case investigation with its sources, a human review screen, an evaluation
lab and execution traces. It has no server, calls no model and moves no money.

| | |
|---|---|
| ![Guided demonstration](docs/images/guided-demo.png) | ![Case investigation](docs/images/investigation.png) |
| Guided demonstration | Case investigation: ledger beside sources |
| ![Human review](docs/images/human-review.png) | ![Evaluation lab](docs/images/evaluation-lab.png) |
| Human review, nothing preselected | Evaluation lab: what was and was not run |

## Architecture

![Three designs sharing a safety gate, output checks, a fail-safe and human review](docs/architecture.svg)

| | A: single call | B: tool agent | C: hybrid |
|---|---|---|---|
| How it reads | Code assembles the whole case into one model call | The model chooses what to read through seven read-only tools | As B, after code has settled what structured records can show |
| Evidence ledger | No | No | One line per policy requirement |
| Who applies the policy | The model | The model | Code, over the ledger |
| A recommendation stands if | The checks pass | The checks pass | The checks pass and the model agrees with the rules |
| Cost of the design | One call, the whole case in the prompt | Several calls, selective reading, more ways to fail | Several calls; the most tokens in the one observed run |

No ranking of the three is supported by the results so far. Details: [architecture](backend/docs/ARCHITECTURE.md).

## Evidence ledger and human review

- Each policy requirement has a status (satisfied, contradicted, missing, ambiguous or not yet evaluated), its sources
  and who set it: code or model. A model may dispute a line that records settled; it has to quote the source, and the
  earlier entry stays visible.
- A cited source has to exist, and quoted words, amounts, dates and times have to be in it. **This does not show that
  the source supports the statement**: a claim that reverses its source passes, and one test records that as an
  expected failure.
- A limit, error or failed check ends the run with no recommendation. That technical stop is reported apart from a
  business escalation, where the analysis worked and a person has to decide.
- Every result requires human review. Nothing is filed, refunded or paid. In the web interface a review is stored in
  your browser only; the backend records reviews by appending them, never by changing the run.

These controls are enforced in code and covered by offline tests on the included cases. They reduce particular risks;
they are not a proof of safety.

## Evaluation

### Method

- Only a validated decision can count as correct. A failed run is a miss, even if its fail-safe action would match.
- A run that never happened is `NOT_RUN`: it is in no denominator, and the planned number is always shown.
- Real and simulated runs are never added up.
- The evaluator is deterministic code over saved runs. The reference labels were written with AI assistance and are not
  published; no payments expert certified them.

Details: [evaluation](backend/docs/EVALUATION.md) and [results](backend/docs/RESULTS.md).

### Observed: real runs

`qwen3.5:4b-q4_K_M` on a free cloud GPU, one development case (`PNR-002`), 16 December 2026. Nine runs were planned; a
stop rule ended the experiment after two runs in a row without an answer.

| | A | B | C |
|---|---|---|---|
| Executed of planned | 1 of 3 | 1 of 3 | 1 of 3 |
| Validated, correct decisions | 0 of 1 | 0 of 1 | 0 of 1 |
| How the run ended | Answer rejected by the checks | Refused-call limit | Refused-call limit |
| Tokens, input and output | 7,229 | 39,458 | 52,213 |
| Run time | 23.6 s | 11.7 s | 20.8 s |

This is a first observation on one case, not an accuracy figure.

### Observed: semantic check, `EXPLORATORY`

Whether a source supports a statement is not something the run checks decide. An AI judge was tried once. It was
**`NOT_ELIGIBLE`**: it agreed on approval in 68 of 72 reference examples and on the exact verdict in 66 of 72, but
approved 2 of 42 that should have been refused, both critical, where none was allowed. On the one rejected answer of
variant A it found 1 of 4 claims supported by their own references and failed all five rationale criteria. These
findings are **exploratory**, are not metrics of the system or the model, and "not supported" does not mean false.

### Not evaluated

| Item | Status |
|---|---|
| Formal semantic support and rationale correctness | Not available |
| `qwen3.5:9b-q4_K_M` | `NOT_EVALUATED` |
| Held-out test set, 48 cases (30 core, 18 safety), frozen 17 December 2026 | `NOT_EVALUATED` |

The held-out set is not in this repository. Its manifest SHA-256 is
`78788a5edae04c771bba219c9d020bf8d389455ec01ba98e9d21c7698327b90f`; this and the counts are statements of the author.

## Illustrative business impact model

> **Assumptions, not measurements.** No pilot was run and no time or money was measured. Every input is editable in
> the application, and the model's results come from the inputs alone.

| Assumption | Default |
|---|---|
| Disputes per year | 100,000 |
| Share handled with AI assistance | 60 % |
| Minutes per dispute, manual and assisted (review included) | 15 and 5 |
| Loaded cost per analyst hour | USD 25 |
| AI processing per dispute, applied to every dispute | USD 0.30 |
| Fixed operating cost per year, one-time implementation | USD 50,000 and USD 100,000 |

| At these defaults | |
|---|---|
| Baseline annual handling cost | USD 625,000 |
| Annual labor savings | USD 250,000 |
| New annual operating cost | USD 80,000 |
| Annual net benefit (27.2 % of baseline) | USD 170,000 |
| Simple payback | 7.1 months |
| First-year ROI, assuming the full benefit in year one | 70 % |

The model does not assume autonomous decisions or fewer staff. It shows the handling time at which the benefit
disappears, so the assumption that matters most can be tested.

![Business impact model](docs/images/business-impact.png)

## Run and test it locally

### Web interface

Needs Node.js 22.12 or newer.

```bash
cd frontend
```

```bash
npm ci
```

```bash
npm run build
```

```bash
npm run preview
```

Open `http://localhost:4173/`. The build uses relative paths, so it also works under a GitHub Pages sub-path. Opening
`dist/index.html` from disk does not work, because browsers block `fetch` on `file:` pages.

`npm test` runs the unit and data checks. `npm run e2e` drives the built site in Google Chrome under a sub-path (set
`CHROME` if it is not in `/Applications`).

### Backend

No model and no key is needed for the tests or demonstrations. Run from `backend/`:

```bash
python3.12 -m venv .venv
```

```bash
source .venv/bin/activate
```

```bash
python -m pip install -r requirements.lock
```

```bash
python -m pip install --no-deps -e .
```

```bash
python -m pytest
```

```bash
python scripts/reproduce_demos.py
```

More commands: [backend/README.md](backend/README.md).

### What was tested

| | Tested | Intended, not tested |
|---|---|---|
| Python | 3.11 and 3.12 | newer releases (`requires-python >=3.11`) |
| Node.js | 22.12 | newer releases |
| Operating system | macOS on Apple silicon; Linux on GitHub Actions | Windows |
| Browser | Google Chrome 159 | Safari, Firefox |
| Accessibility | Keyboard and layout checks in the browser tests | Screen readers |

The [Tests workflow](.github/workflows/tests.yml) runs the backend tests, the data check, and the web interface's type check, unit,
build and browser checks on GitHub Actions.

## Repository

| Folder | Content |
|---|---|
| [backend/](backend/) | The three designs, safeguards, evaluator, synthetic cases, demonstrations, tests |
| [frontend/](frontend/) | The static web interface and its reduced copy of the data |
| [docs/](docs/) | Diagram, screenshots, [privacy and reproducibility](docs/PRIVACY_AND_REPRODUCIBILITY.md) |
| [scripts/](scripts/) | A check that the two halves tell the same story |

## Limitations and future research

**Limitations.** Synthetic data written with AI assistance, and no expert certification. The only real results are
three runs on one case with one small model. No formal semantic evaluation. Invented policy rules. No login, no
connection to a payment system, no live backend. Published cases show expected behaviour and must not be used as a
blind test.

**Questions worth answering next**

- Does the hybrid design reduce unsupported or unsafe recommendations, on enough held-out cases to say so?
- Can semantic support be judged reliably, by a judge that meets its targets or by human reviewers?
- How does a larger open-weight model behave on the same protocol?
- Would payments professionals agree with the reference labels?
- How much analyst time does an evidence ledger save or cost in a real review?

## Author

**Yernur Galym**, Independent Product Owner & AI Systems Designer

Led product conception, payment dispute workflow design, AI architecture selection, evaluation methodology, business case development and release decisions, supported by AI-assisted engineering and review.

[LinkedIn](https://www.linkedin.com/in/yernoontis/) · [GitHub](https://github.com/lantanawithnobrakes) · [Portfolio](https://lantanawithnobrakes.github.io/projects/disputeos.html)

## License

[MIT](LICENSE)
