"""Run the simulated demonstrations again and compare them with the published records.

Calls no model and needs no key. Run IDs, times and durations are not compared.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "evaluations" / "examples"
REAL = ROOT / "evaluations" / "results" / "qwen3.5-4b-2026-12-16" / "run"
STABLE = (
    "case_id", "variant_id", "dataset", "execution_origin", "prompt_sha256", "packet_sha256",
    "config_sha256", "decision_source", "decision_origin", "issues", "raw_output", "ledger",
    "decision", "result",
)
RUNS = {
    "variant_a_simulated_pilot": ["run", "--config", "evaluations/configs/variant_a_offline.json"],
    "variant_b_simulated_pilot": ["run", "--config", "evaluations/configs/variant_b_offline.json"],
    "variant_c_simulated_pilot": ["run", "--config", "evaluations/configs/variant_c_offline.json"],
    "variant_b_scripted_scenarios": ["run-scenarios", "--variant", "B"],
    "variant_c_scripted_scenarios": ["run-scenarios", "--variant", "C"],
}
EXPORTS = {
    "replay_simulated.json": ("export-replay", EXAMPLES / "variant_c_scripted_scenarios"),
    "replay_real_4b.json": ("export-replay", REAL),
    "phoenix_traces_simulated.json": ("export-traces", EXAMPLES / "variant_c_scripted_scenarios"),
}


def cli(*args: str) -> None:
    command = [sys.executable, "-m", "disputeos", *args]
    subprocess.run(command, cwd=ROOT, check=True, capture_output=True)


def decisions(folder: Path) -> list[str]:
    lines = (folder / "runs.jsonl").read_text(encoding="utf-8").splitlines()
    stable = []
    for line in lines:
        record = json.loads(line)
        record["result"].pop("run_id", None)  # New for every run.
        stable.append(json.dumps({k: record[k] for k in STABLE}, sort_keys=True))
    return sorted(stable)


def main() -> int:
    failed = []
    with tempfile.TemporaryDirectory() as temporary:
        for name, command in RUNS.items():
            out = Path(temporary) / name
            cli(*command, "--out", str(out))
            same = decisions(out) == decisions(EXAMPLES / name)
            print(f"{'same' if same else 'DIFFERENT'}  {name}: {len(decisions(out))} runs")
            failed += [] if same else [name]
        for name, (command, folder) in EXPORTS.items():
            out = Path(temporary) / name
            cli(command, str(folder), "--out", str(out))
            same = out.read_bytes() == (EXAMPLES / "exports" / name).read_bytes()
            print(f"{'same' if same else 'DIFFERENT'}  exports/{name}")
            failed += [] if same else [name]
    outcomes = json.loads((REAL / "outcomes.json").read_text(encoding="utf-8"))
    print("\nReal runs, as recorded:")
    for run in outcomes:
        print(f"  {run['case_id']} {run['variant_id']}: {run['outcome']}, "
              f"delivered {run['final_action']}")
    validated = sum(run["validated_action"] is not None for run in outcomes)
    print(f"  validated decisions: {validated} of {len(outcomes)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
