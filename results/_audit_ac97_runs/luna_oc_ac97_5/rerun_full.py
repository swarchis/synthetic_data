"""Audit helper: like patch_rerun.py, but print every test_dut.py frame and the error line of each rerun,
plus any log lines matching an optional regex. Run only in the rtl-env container with --network none."""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, "/work/scripts")
from patch_rerun import rerun

d, patches = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text())
grep = re.compile(sys.argv[3]) if len(sys.argv) > 3 else None
answers = {json.loads(l)["task_id"]: json.loads(l) for l in (d / "answers.jsonl").read_text().splitlines()}
for key, pairs in patches.items():
    uid, test = key.split("|")
    r = rerun(answers[uid], test, pairs)
    log = r["log"]
    frames = re.findall(r'test_dut\.py", line (\d+)', log)
    err = re.findall(r"(\w+Error: [^\n]*)", log)
    print(f"== {r['status']:5} {key}  frames={frames}")
    print("   error:", err[0] if err else "")
    for m in re.findall(r"(\d+\.\d+ns) \w+ +cocotb\.regression +\S+ (failed|passed)", log):
        print("   ", m)
    if grep:
        for line in log.splitlines():
            if grep.search(line):
                print("   |", line.rstrip()[:220])
