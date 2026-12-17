# DisputeOS backend

The three analysis designs, their safeguards, the evaluator and synthetic cases. Overview, results and limitations are
in the [main README](../README.md).

Python 3.11 or newer is intended; 3.12 is tested. Only installation needs the network.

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

The editable install is required because the cases live in this folder, not in the package.

## Demonstrations

All of these are **simulated**: a fake model follows a fixed sequence or a hand-written script.

```bash
disputeos list                                    # the 12 pilot cases
disputeos inspect PNR-001                         # facts, numbered source lines and policy
disputeos run                                     # Variant A, saved under artifacts/
disputeos run --config evaluations/configs/variant_b_offline.json
disputeos run --config evaluations/configs/variant_c_offline.json
disputeos run-scenarios --variant C --out artifacts/scenarios
disputeos show-run evaluations/examples/variant_c_scripted_scenarios/runs.jsonl PNR-308
disputeos show-trace evaluations/examples/variant_c_scripted_scenarios/traces.jsonl PNR-308
disputeos import-runs evaluations/examples/variant_c_scripted_scenarios
disputeos history PNR-308                         # prints the run ID to review
disputeos review-run <RUN-ID> --decision CONFIRMED --reason "..." --reviewer analyst-1
python scripts/reproduce_demos.py                 # reruns them and compares with the published records
```

Replay files are in `evaluations/examples/exports`. Treat model text as untrusted: show it as text, never as HTML.

Commands that need reference labels (`review-label`, evaluation, benchmark) stop with an error here, because the
labels are not published.

## Documents

[Architecture](docs/ARCHITECTURE.md) · [Data](docs/DATA.md) · [Evaluation](docs/EVALUATION.md) ·
[Results](docs/RESULTS.md) · [Testing](docs/TESTING.md) · [Observability](docs/OBSERVABILITY.md) ·
[Local inference](docs/LOCAL_INFERENCE.md) · [Provider integration](docs/PROVIDER_INTEGRATION.md)
