"""Run patched copies of a suite test alone on golden and print the DIAG log lines.
Same mechanics as scripts/patch_rerun.py, but shows the log. Run in the container."""
import json, sys
from pathlib import Path
sys.path.insert(0, "/work/scripts")
from patch_rerun import rerun

run, pfile = Path(sys.argv[1]), Path(sys.argv[2])
answers = {json.loads(l)["task_id"]: json.loads(l) for l in (run / "answers.jsonl").read_text().splitlines()}
for key, pairs in json.loads(pfile.read_text()).items():
    uid, test = key.split("|")
    r = rerun(answers[uid], test, pairs)
    print("STATUS", r["status"], key)
    for line in r["log"].splitlines():
        if "DIAG" in line or "Error" in line or "FAIL" in line or "PASS" in line:
            print("  ", line.strip()[:400])
