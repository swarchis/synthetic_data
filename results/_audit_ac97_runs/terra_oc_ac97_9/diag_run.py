"""Diagnostic runner (audit oc_ac97#9): apply patches to the suite, run ONE test on golden, print the full log.

    python3 results/_audit_ac97_runs/terra_oc_ac97_9/diag_run.py <run> <patches.json> <key>

Same mechanics as scripts/patch_rerun.py, but prints the whole log (for print-based probes).
Run only in the rtl-env container with --network none.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path("/work")
sys.path.insert(0, str(ROOT / "scripts"))
from sim import run_once
from testgen import MAKEFILE, SEED, _ports


def main():
    run, patches, key = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text()), sys.argv[3]
    uid, test = key.split("|")
    ans = {json.loads(l)["task_id"]: json.loads(l) for l in (run / "answers.jsonl").read_text().splitlines()}[uid]
    code = ans["code"]
    for old, new in patches[key]:
        assert code.count(old) == 1, (code.count(old), old[:80])
        code = code.replace(old, new)
    task = ROOT / "tasks" / ans["prompt_task"]
    top, _, _ = _ports(task)
    work = Path(tempfile.mkdtemp())
    (work / "Makefile").write_text(MAKEFILE.format(top=top))
    (work / "design.v").write_text((task / "golden.v").read_text())
    (work / "test_dut.py").write_text(code)
    env = {"COCOTB_RANDOM_SEED": SEED, "RANDOM_SEED": SEED, "COCOTB_TEST_FILTER": f"'(^|\\.)({test})\\Z'"}
    r = run_once(work, [], env, 300, base_env={k: os.environ[k] for k in ("PATH", "HOME") if k in os.environ})
    print("STATUS", r["status"])
    print(r["log"][-int(sys.argv[4]) if len(sys.argv) > 4 else -6000:])


if __name__ == "__main__":
    main()
