"""Check that the web interface's data still matches the backend's published exports.

Usage: python scripts/check_consistency.py   (standard library only)
"""

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "backend" / "evaluations" / "examples"
DATA = ROOT / "frontend" / "public" / "data"
EXPORTS = {"simulated": "replay_simulated.json", "real-qwen35-4b": "replay_real_4b.json"}


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    problems: list[str] = []

    def check(ok: bool, message: str) -> None:
        if not ok:
            problems.append(message)

    index = load(DATA / "index.json")
    for entry in [*index["replays"], *index["evaluations"]]:
        check(sha(DATA / entry["file"]) == entry["sha256"], f"{entry['file']}: hash differs from index")
    for entry in index["replays"]:
        export = EXAMPLES / "exports" / EXPORTS[entry["id"]]
        check(sha(export) == entry["sourceSha256"], f"{entry['id']}: built from another export")
        ours = {r["run"]["run_id"]: r for r in load(DATA / entry["file"])["runs"]}
        theirs = {r["run"]["run_id"]: r for r in load(export)["runs"]}
        check(ours.keys() == theirs.keys(), f"{entry['id']}: different runs")
        for run_id in ours.keys() & theirs.keys():
            for field in ("case_id", "variant_id", "execution_origin", "decision_origin", "result",
                          "ledger", "issues"):
                same = ours[run_id]["run"][field] == theirs[run_id]["run"][field]
                check(same, f"{run_id}: {field} differs")
            for side in (ours, theirs):
                check(side[run_id]["run"]["raw_output"] is None or entry["id"] == "simulated",
                      f"{run_id}: raw model answer present")
    scripted = EXAMPLES / "variant_c_scripted_scenarios"
    source = load(DATA / "evaluations" / "simulated.json")["metadata"]["sources"][0]
    for name, expected in source["files"].items():
        check(sha(scripted / name) == expected, f"simulated evaluation: {name} differs")

    for line in problems:
        print("FAIL", line)
    print("consistent" if not problems else f"{len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
