"""Challenger helper: apply a patches.json to oc_ac97#5 and run the WHOLE suite (all tests,
one simulation, grader order) on golden. Run only in the rtl-env container, --network none.

    python3 results/_audit_ac97_runs/challenge_oc_ac97_5/run_full.py <run> <patches.json>
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
from testgen import _ports, run_test  # noqa: E402

run, patches_path = Path(sys.argv[1]), Path(sys.argv[2])
patches = json.loads(patches_path.read_text())
ans = next(json.loads(l) for l in (run / "answers.jsonl").read_text().splitlines()
           if json.loads(l)["task_id"] == "oc_ac97#5")
code = ans["code"]
for key, pairs in patches.items():
    for old, new in pairs:
        assert code.count(old) == 1, (key, old[:60], code.count(old))
        code = code.replace(old, new)
task = ROOT / "tasks" / ans["prompt_task"]
top, _, _ = _ports(task)
r = run_test((task / "golden.v").read_text(), code, top)
print("status:", r["status"])
log = r.get("log", "")
for line in log.splitlines():
    if re.search(r"(PASS|FAIL)\b|TESTS=|PROBE", line):
        print(line[:400])
