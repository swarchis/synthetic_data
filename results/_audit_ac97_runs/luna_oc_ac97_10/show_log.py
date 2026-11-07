"""Rerun one patched test on golden (via scripts/patch_rerun.rerun) and print the log tail.
Run inside the rtl-env container with --network none:
    python3 results/_audit_ac97_runs/luna_oc_ac97_10/show_log.py <run_dir> <patches.json>
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, "/work/scripts")
from patch_rerun import rerun

d, patches = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text())
answers = {json.loads(l)["task_id"]: json.loads(l) for l in (d / "answers.jsonl").read_text().splitlines()}
for key, pairs in patches.items():
    uid, test = key.split("|")
    r = rerun(answers[uid], test, pairs)
    print(f"== {key}: {r['status']}")
    print(r["log"])
