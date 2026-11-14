"""Helpers the runner runs inside the rtl-env container (always --network none).

    python3 /gate/inner_tools.py prompts <tasks_dir> <seed> <samples> <out.json>
        The suite prompts run_testgen.py would send for this seed (build_prompt, pick_units), plus SYSTEM.
    python3 /gate/inner_tools.py golden_failures <run_dir> <out.json>
        For every suite in <run_dir> that failed on the golden design: rerun it on golden and record,
        per failing test, cocotb's failure message and the traceback lines (assertion, expected, actual).
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, "/work/scripts")
import run_testgen as rt                       # noqa: E402
from testgen import MAKEFILE, SEED, TIMEOUT, check_source, _ports   # noqa: E402


def prompts(tasks_dir, seed, samples, out):
    config = {"mode": "suite", "tasks": tasks_dir, "seeds": seed, "samples": int(samples)}
    rows = []
    for u in rt.pick_units(config):
        meta, prompt = rt.build_prompt(u, config)
        rows.append({"task_id": u[0], "seed": meta["seed"], "prompt_task": u[1].name, "prompt": prompt})
    Path(out).write_text(json.dumps({"system": rt.SYSTEM, "prompt_version": rt.SUITE_PROMPT_VERSION,
                                     "units": rows}, indent=1))
    print(f"{len(rows)} prompts")


def run_on_golden(task_dir, code):
    top, _, _ = _ports(task_dir)
    work = Path(tempfile.mkdtemp(prefix="gf_"))
    try:
        (work / "Makefile").write_text(MAKEFILE.format(top=top))
        shutil.copy(Path(task_dir) / "golden.v", work / "design.v")
        (work / "test_dut.py").write_text(code)
        base = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL", "VIRTUAL_ENV", "PYTHONHOME") if k in os.environ}
        env = dict(base, COCOTB_RANDOM_SEED=SEED, RANDOM_SEED=SEED, PYTHONDONTWRITEBYTECODE="1", PWD=str(work))
        try:
            p = subprocess.run(["make", f"VERILOG_SOURCES={work / 'design.v'}"], cwd=work, env=env, capture_output=True,
                               text=True, timeout=TIMEOUT, start_new_session=True)
            log = p.stdout + p.stderr
        except subprocess.TimeoutExpired:
            return [{"test": "(whole suite)", "message": f"timed out after {TIMEOUT}s on the golden design", "trace": ""}]
        xml = work / "results.xml"
        if not xml.exists():
            tail = "\n".join(l for l in log.splitlines()[-30:] if l.strip())
            return [{"test": "(whole suite)", "message": "did not run on the golden design", "trace": tail[-1500:]}]
        out = []
        for case in ET.parse(xml).iter("testcase"):
            f = case.find("failure")
            if f is None:
                f = case.find("error")
            if f is None:
                continue
            msg = (f.get("message") or "").strip()
            text = (f.text or "").strip()
            # cocotb puts the traceback in the log, not always in results.xml: take the block for this test.
            block = ""
            m = re.search(rf"{re.escape(case.get('name'))} failed\n(.*?)(?=\n\s*\d+\.\d+ns \w+ |\Z)", log, re.S)
            if m:
                block = m.group(1)
            trace = "\n".join(l.rstrip() for l in (text or block).splitlines() if l.strip())
            out.append({"test": case.get("name"), "message": msg[:1500], "trace": trace[-2500:]})
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)


def golden_failures(run_dir, out):
    run_dir = Path(run_dir)
    config = json.loads((run_dir / "config.json").read_text())
    answers = {r["task_id"]: r for r in rt.read_rows(run_dir / "answers.jsonl") if r["status"] != "error"}
    results = rt.read_rows(run_dir / "results.jsonl")
    rows = []
    for r in results:
        if r.get("status") != "fails_golden":
            continue
        a = answers.get(r["task_id"])
        if not a or not a.get("code") or check_source(a["code"]):
            continue
        fails = run_on_golden(Path(config["tasks"]) / a["prompt_task"], a["code"])
        rows.append({"task_id": r["task_id"], "model": config["model"], "golden_failed": r.get("golden_failed", []),
                     "failures": fails})
    Path(out).write_text(json.dumps(rows, indent=1))
    print(f"{len(rows)} suites failed on golden")


if __name__ == "__main__":
    if sys.argv[1] == "prompts":
        prompts(*sys.argv[2:6])
    elif sys.argv[1] == "golden_failures":
        golden_failures(*sys.argv[2:4])
    else:
        sys.exit(__doc__)
