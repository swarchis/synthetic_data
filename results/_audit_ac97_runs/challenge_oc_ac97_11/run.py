"""Challenger helper. Run ONLY in the rtl-env container with --network none (model-written code).

    python3 results/_audit_ac97_runs/challenge_oc_ac97_11/run.py <run> <uid> <patches.json> <key> <filter> [extra.json]

Applies the [[old, new], ...] pairs stored under <key> in patches.json (plus optional extra
pairs, e.g. debug probes), runs the tests matching <filter> on golden in ONE simulation
(filter ".*" = whole suite, like the grader), and prints per-test pass/fail, the failing
lines of the test file, and log lines matching $GREP (or the log tail).
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, "/work/scripts")
from testgen import MAKEFILE, SEED, _ports

ROOT = Path("/work")


def main():
    run, uid, pfile, key, filt = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), sys.argv[4], sys.argv[5]
    extra = json.loads(Path(sys.argv[6]).read_text()) if len(sys.argv) > 6 else []
    ans = {json.loads(l)["task_id"]: json.loads(l) for l in (run / "answers.jsonl").read_text().splitlines()}[uid]
    pairs = json.loads(pfile.read_text()).get(key, []) + extra
    code = ans["code"]
    for old, new in pairs:
        assert code.count(old) == 1, f"patch text found {code.count(old)} times: {old[:80]!r}"
        code = code.replace(old, new)
    task = ROOT / "tasks" / ans["prompt_task"]
    top, _, _ = _ports(task)
    work = Path(tempfile.mkdtemp())
    (work / "Makefile").write_text(MAKEFILE.format(top=top))
    (work / "design.v").write_text((task / "golden.v").read_text())
    (work / "test_dut.py").write_text(code)
    env = {k: os.environ[k] for k in ("PATH", "HOME") if k in os.environ}
    env.update({"PWD": str(work), "COCOTB_RANDOM_SEED": SEED, "RANDOM_SEED": SEED,
                "COCOTB_TEST_FILTER": f"'(^|\\.)({filt})\\Z'"})
    p = subprocess.run(["make", "VERILOG_SOURCES=" + str(work / "design.v")], cwd=work, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=600)
    log = p.stdout
    if (work / "results.xml").exists():
        for case in ET.parse(work / "results.xml").iter("testcase"):
            bad = case.find("failure") is not None or case.find("error") is not None
            print("RESULT", "FAIL" if bad else "pass", case.get("name"))
    else:
        print("RESULT no results.xml")
    lines = code.splitlines()
    for m in re.finditer(r'test_dut\.py", line (\d+)', log):
        n = int(m.group(1))
        print(f"  frame line {n}: {lines[n - 1].strip()[:140]}")
    for m in re.finditer(r"(\w+Error: [^\n]*|AssertionError[^\n]*)", log):
        print("  ERR", m.group(1)[:200])
    g = os.environ.get("GREP")
    if g:
        for l in log.splitlines():
            if re.search(g, l):
                print(l)
    else:
        print("---- log tail ----")
        print(log[-int(os.environ.get("TAIL", "1500")):])


if __name__ == "__main__":
    main()
