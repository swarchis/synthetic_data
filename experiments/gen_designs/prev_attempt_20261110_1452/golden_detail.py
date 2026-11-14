#!/usr/bin/env python3
"""For suites that failed on the golden design: rerun each such suite on golden (same random seed as
grading) and report every failing test's error message with the test code at the failing line.

    docker run --rm --network none -v "$(pwd)/scripts":/work/scripts:ro -v "$(pwd)/tasks_gen":/work/tasks_gen:ro \\
        -v "$(pwd)/results/gen":/work/results/gen:ro -v "$(pwd)/experiments/gen_designs/golden_detail.py":/gd/gd.py:ro \\
        rtl-env python3 /gd/gd.py results/gen/<...>/<run_dir> [task_id ...]

Model-written code: run it only in the container with --network none and no .env. Prints one JSON object:
{task_id: {"grade_reason": ..., "status": ..., "failures": [{"test", "message", "line", "context"}]}}
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, "/work/scripts")
from testgen import MAKEFILE, SEED, TIMEOUT, _ports  # noqa: E402

LOG_RECORD = re.compile(r"^\s*[\d.]+\s*[a-z]*s\s+(INFO|WARNING|ERROR|DEBUG|CRITICAL)\s")


def run_suite(task_dir, code):
    """The suite once on golden.v, exactly as grading runs it, keeping the full log and results.xml."""
    work = Path(tempfile.mkdtemp(prefix="gd_"))
    try:
        top, _, _ = _ports(task_dir)
        (work / "Makefile").write_text(MAKEFILE.format(top=top))
        (work / "design.v").write_text((task_dir / "golden.v").read_text())
        (work / "test_dut.py").write_text(code)
        base = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL", "VIRTUAL_ENV", "PYTHONHOME")
                if k in os.environ}
        env = dict(base, PWD=str(work), COCOTB_RANDOM_SEED=SEED, RANDOM_SEED=SEED, PYTHONDONTWRITEBYTECODE="1")
        proc = subprocess.Popen(["make", f"VERILOG_SOURCES={work / 'design.v'}"], cwd=work, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
        try:
            log, _ = proc.communicate(timeout=TIMEOUT + 30)
            status = "ran"
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            log, _ = proc.communicate()
            status = "timeout"
        cases = {}
        xml = work / "results.xml"
        if xml.exists():
            for case in ET.parse(xml).iter("testcase"):
                bad = case.find("failure")
                if bad is None:
                    bad = case.find("error")
                if bad is not None:
                    cases[case.get("name")] = ((bad.get("message") or "") + "\n" + (bad.text or "")).strip()
        return status, log, cases
    finally:
        shutil.rmtree(work, ignore_errors=True)


def test_block(log, test):
    """The log record that reports `test` failed, with its continuation lines (the traceback)."""
    lines = log.splitlines()
    for i, l in enumerate(lines):
        if re.search(rf"\b{re.escape(test)} failed\b", l):
            block = [l]
            for m in lines[i + 1:]:
                if LOG_RECORD.match(m):
                    break
                block.append(m)
            return "\n".join(block)
    return ""


def describe(test, block, xml_text, code_lines):
    text = block or xml_text
    frames = [int(n) for n in re.findall(r'test_dut\.py", line (\d+)', text)]
    errs = re.findall(r"^\s*((?:\w+\.)*\w*(?:Error|Exception|Timeout)\w*:.*)$", text, re.M)
    message = errs[-1].strip() if errs else ""
    # pytest-style assertion rewriting adds the compared values on the lines after the error line
    if message:
        after = text.split(errs[-1], 1)[-1].splitlines()[1:4]
        extra = [re.sub(r" \(at /tmp/[^)]*\)", "", a.strip())[:160] for a in after
                 if a.strip() and not a.strip().startswith("File ")]
        if extra:
            message += " | " + " | ".join(extra)
    if not message and xml_text:
        message = xml_text.splitlines()[0][:300]
    line = frames[-1] if frames else None
    ctx = []
    if line and 0 < line <= len(code_lines):
        for k in range(max(1, line - 6), line + 1):
            ctx.append(f"{k:5} {'>' if k == line else '|'} {code_lines[k - 1][:160]}")
    return {"test": test, "message": message[:600], "line": line, "context": ctx}


def main():
    run = Path(sys.argv[1])
    only = set(sys.argv[2:])
    config = json.loads((run / "config.json").read_text())
    answers = {json.loads(l)["task_id"]: json.loads(l) for l in (run / "answers.jsonl").read_text().splitlines()}
    out = {}
    for l in (run / "results.jsonl").read_text().splitlines():
        r = json.loads(l)
        if not r.get("golden_failed") or (only and r["task_id"] not in only):
            continue
        a = answers[r["task_id"]]
        task_dir = Path(config["tasks"]) / a["prompt_task"]
        status, log, cases = run_suite(task_dir, a["code"])
        code_lines = a["code"].splitlines()
        fails = []
        for t in r["golden_failed"]:
            name = t.split(":")[-1]
            fails.append(describe(name, test_block(log, name), cases.get(name, ""), code_lines))
        out[r["task_id"]] = {"grade_reason": r.get("reason", "")[:400], "status": status, "failures": fails}
    print(json.dumps(out))


if __name__ == "__main__":
    main()
