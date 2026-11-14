"""Gates for one generated design. Runs inside the rtl-env container.

    python3 /gate/gate_inner.py --seed S --top T --pins a,b,c [--jobs N] [--out DIR]

/in holds the generator's files (read-only): <seed>.v, spec.md, diff.json, meta.json.
/work/scripts is the repo's scripts/ (read-only). Everything is built in a temp dir.
Steps, stopping at the first failure:
  rules, Icarus compile, Verilator lint, Yosys synthesis, golden-vs-golden differential check
  (also fails if a compared output is X/Z), build_tasks.py (caught bugs, survivors).
Pass = every step clean and at least 40 caught single bugs and 40 bug tasks. Exit 0 only on pass.
With --out, the built tasks are copied to DIR/tasks and a JSON summary to DIR/gate.json.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

MIN_CAUGHT = 40
OUT_LINES = []
SUMMARY = {"steps": [], "pass": False}


def say(line=""):
    OUT_LINES.append(line)


def finish(ok, out_dir):
    SUMMARY["pass"] = ok
    say("")
    say("RESULT: PASS" if ok else "RESULT: FAIL")
    lines = OUT_LINES
    if len(lines) > 148:
        lines = lines[:120] + [f"... ({len(lines) - 146} lines cut) ..."] + lines[-25:]
    text = "\n".join(lines)
    print(text)
    if out_dir:
        SUMMARY["output"] = text
        (out_dir / "gate.json").write_text(json.dumps(SUMMARY, indent=1))
    sys.exit(0 if ok else 1)


def step(name, ok, detail=None, **extra):
    SUMMARY["steps"].append({"step": name, "ok": ok, **extra})
    say(f"[{'PASS' if ok else 'FAIL'}] {name}")
    for l in (detail or []):
        say(f"    {l}")


def run(cmd, timeout, cwd=None):
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout + p.stderr
    except subprocess.TimeoutExpired as e:
        return 124, f"timed out after {timeout}s\n" + ((e.stdout or b"").decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or ""))


def strip_comments(src):
    src = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), src, flags=re.S)
    return re.sub(r"//[^\n]*", "", src)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", required=True)
    ap.add_argument("--top", required=True)
    ap.add_argument("--pins", default="")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--out")
    ap.add_argument("--no-x-check", action="store_true", help="testing only")
    ap.add_argument("--skip-rules", action="store_true", help="testing only: rules step reported, not enforced")
    args = ap.parse_args()
    out_dir = Path(args.out) if args.out else None
    seed, top = args.seed, args.top
    t0 = time.time()
    src_dir = Path("/in")
    work = Path(tempfile.mkdtemp(prefix="gate_"))
    shutil.copytree("/work/scripts", work / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    sys.path.insert(0, str(work / "scripts"))
    say(f"gates for {seed} (top {top})")

    # 0. files and rules
    need = [f"{seed}.v", "spec.md", "diff.json", "meta.json"]
    missing = [f for f in need if not (src_dir / f).is_file()]
    if missing:
        step("files", False, [f"missing: {', '.join(missing)}"])
        finish(False, out_dir)
    problems = []
    try:
        meta = json.loads((src_dir / "meta.json").read_text())
    except Exception as e:
        meta = {}
        problems.append(f"meta.json is not valid JSON: {e}")
    try:
        diff = json.loads((src_dir / "diff.json").read_text())
    except Exception as e:
        diff = {}
        problems.append(f"diff.json is not valid JSON: {e}")
    if meta and meta.get("top") != top:
        problems.append(f'meta.json "top" is {meta.get("top")!r}, must be {top!r}')
    if diff and diff.get("top") != top:
        problems.append(f'diff.json "top" is {diff.get("top")!r}, must be {top!r}')
    if diff and (diff.get("clock") or {}).get("name") != "PCLK":
        problems.append('diff.json "clock" must name PCLK')
    if diff and ((diff.get("reset") or {}).get("name") != "PRESETn" or (diff.get("reset") or {}).get("active") != 0):
        problems.append('diff.json "reset" must be {"name": "PRESETn", "active": 0, ...}')
    rtl = (src_dir / f"{seed}.v").read_text(errors="replace")
    nlines = rtl.count("\n") + (not rtl.endswith("\n"))
    code = strip_comments(rtl)
    if not 600 <= nlines <= 2000:
        problems.append(f"{seed}.v has {nlines} lines; it must have 600 to 2,000")
    nmods = len(re.findall(r"^\s*module\s+\w+", code, re.M))
    if nmods < 3:
        problems.append(f"{seed}.v has {nmods} modules; it needs at least 3")
    banned = [(r"\binitial\b", "initial block"), (r"#\s*[0-9]", "# delay"), (r"\$random\b|\$urandom\b", "$random"),
              (r"`\s*(ifdef|ifndef|elsif)\b", "`ifdef"), (r"\binout\b", "inout port"), (r"1'bz|'hz|'bz|'dz", "tristate (z)"),
              (r"\b(always_ff|always_comb|always_latch|typedef)\b", "SystemVerilog keyword")]
    for i, line in enumerate(code.splitlines(), 1):
        for pat, what in banned:
            if re.search(pat, line, re.I if "z" in what else 0):
                problems.append(f"line {i}: {what}: {line.strip()[:90]}")
    try:
        from grade import interface
        ifc = interface(rtl)
        if top not in ifc:
            problems.append(f"no module named {top}")
        else:
            ports = ifc[top][0]
            want = {"PCLK": "input", "PRESETn": "input", "PSEL": "input", "PENABLE": "input", "PWRITE": "input",
                    "PADDR": "input", "PWDATA": "input", "PRDATA": "output", "PREADY": "output", "IRQ": "output"}
            for p in [x for x in args.pins.split(",") if x]:
                want[p.split("[")[0]] = "output" if p.split("[")[0].endswith("_o") else "input"
            for p, d in want.items():
                if p not in ports:
                    problems.append(f"top module has no port {p}")
                elif ports[p][0] != d:
                    problems.append(f"port {p} must be an {d}")
            for p in ("PADDR", "PWDATA", "PRDATA"):
                if p in ports and ports[p][1].replace(" ", "") != "[31:0]":
                    problems.append(f"port {p} must be [31:0] (is {ports[p][1] or '1 bit'})")
            if ifc[top][1]:
                SUMMARY["params"] = ifc[top][1]
    except Exception as e:
        problems.append(f"could not parse the module header: {e}")
    step("rules (files, ports, Verilog-2005 subset, size)", not problems, problems[:30], lines=nlines, modules=nmods)
    SUMMARY.update(lines=nlines, modules=nmods)
    if problems and not args.skip_rules:
        finish(False, out_dir)

    # 1. Icarus
    vfile = work / f"{top}.v"
    vfile.write_text(rtl)
    rc, log = run(["iverilog", "-g2005", "-Wall", "-s", top, "-o", str(work / "a.out"), str(vfile)], 300)
    lines = [l for l in log.splitlines() if l.strip()]
    warns = [l for l in lines if "warning" in l.lower()]
    step("Icarus compile (iverilog -g2005 -Wall)", rc == 0, (lines if rc else warns)[:25])
    if rc:
        finish(False, out_dir)

    # 2. Verilator lint
    rc, log = run(["verilator", "--lint-only", "-Wall", "-Wno-fatal", "-Wno-DECLFILENAME", "--top-module", top,
                   str(vfile)], 300)
    errs = [l for l in log.splitlines() if l.startswith("%Error")]
    warns = [l for l in log.splitlines() if l.startswith("%Warning")]
    kinds = Counter(re.match(r"%Warning-(\w+)", w).group(1) for w in warns if re.match(r"%Warning-(\w+)", w))
    detail = errs[:25] if errs or rc else []
    if warns:
        detail.append(f"{len(warns)} warnings: " + ", ".join(f"{k} {v}" for k, v in kinds.most_common()))
        detail += [w.replace(str(vfile), f"{seed}.v")[:160] for w in warns[:15]]
    bad = bool(errs) or rc != 0 or "LATCH" in kinds
    if "LATCH" in kinds:
        detail.insert(0, "latches are not allowed")
    step("Verilator lint (errors fail; warnings listed)", not bad, [d.replace(str(vfile), f"{seed}.v") for d in detail])
    SUMMARY["lint_warnings"] = dict(kinds)
    if bad:
        finish(False, out_dir)

    # 3. Yosys
    ys = (f"read_verilog {vfile}; synth -top {top}; check -assert; "
          "select -assert-none t:$dlatch t:$adlatch t:$_DLATCH_* t:$_DLATCHSR_* t:$tribuf t:$_TBUF_; stat")
    rc, log = run(["yosys", "-q", "-p", ys], 900)
    keep = [l for l in log.splitlines() if re.search(r"error|warning|assert|latch|tribuf|failed", l, re.I)]
    cells = re.search(r"Number of cells:\s+(\d+)", log)
    step("Yosys synthesis (synth, check -assert, no latches or tristates)", rc == 0,
         [l.replace(str(vfile), f"{seed}.v")[:160] for l in keep[:25]] + ([f"{cells.group(1)} cells"] if cells and rc == 0 else []))
    if rc:
        finish(False, out_dir)

    # 4. golden vs golden, with X/Z on a compared output counted as a failure
    xs = work / "xscripts"
    shutil.copytree(work / "scripts", xs)
    dt = (xs / "diff_test.py").read_text()
    old = "        if ref is None:          # golden output undefined here: don't care\n            continue\n"
    assert old in dt, "diff_test.py changed; update gate_inner.py"
    dt = dt if args.no_x_check else dt.replace(old, "        if ref is None:\n            raise Mismatch(f\"run {run} cycle {cycle}: output {o} is X or Z \"\n"
                         "                           f\"(not allowed in a generated design)\")\n")
    (xs / "diff_test.py").write_text(dt)
    cfg = work / "cfg"
    cfg.mkdir()
    shutil.copy(src_dir / "diff.json", cfg / "diff.json")
    probe = ("import json,sys; sys.path.insert(0, sys.argv[1]); from diffcheck import diff_check, first_mismatch; "
             "src=open(sys.argv[2]).read(); r=diff_check(src, src, sys.argv[3], timeout=590); "
             "print(json.dumps({'status': r['status'], 'passed': r['passed'], 'failed': r['failed'], "
             "'first': first_mismatch(r['log']), 'tail': r['log'][-1500:]}))")
    t1 = time.time()
    rc, log = run([sys.executable, "-c", probe, str(xs), str(vfile), str(cfg)], 600)
    try:
        r = json.loads(log.strip().splitlines()[-1])
    except Exception:
        r = {"status": "crash", "failed": [], "first": "", "tail": log[-1500:]}
    secs = time.time() - t1
    ok = r["status"] == "pass"
    detail = [f"{r['status']} in {secs:.0f}s, runs passed: {len(r.get('passed', []))}"]
    if not ok:
        detail += [r["first"]] if r.get("first") else [l for l in r["tail"].splitlines() if l.strip()][-25:]
    budget = (diff.get("timeout") or meta.get("build", {}).get("timeout") or 30)
    if ok and secs > 0.8 * budget:
        detail.append(f"warning: the check took {secs:.0f}s, close to its limit ({budget}s from diff.json/meta.json timeout); "
                      "bugs may be counted as hangs. Raise \"timeout\" or shorten cycles.")
    step("golden vs golden differential check under diff.json (X/Z outputs fail)", ok, detail, seconds=round(secs))
    if not ok:
        finish(False, out_dir)

    # 5a. predict build time: every injected bug, multi-bug and hole is one differential check like the one above;
    # a bug that hangs costs the per-check limit (meta.json build.timeout, raised by diff.json timeout).
    try:
        from inject import mutate
        from holes import holes as find_holes
        ms, _ = mutate(rtl)
        pre = meta.get("build", {}).get("presample_per_op")
        if pre:
            per = Counter(m["op"] for m in ms)
            n_single = sum(min(v, pre) for v in per.values())
        else:
            n_single = len(ms)
        b = meta.get("build", {})
        n_multi = 2 * len(b.get("multi_k", [2, 3])) * b.get("multi_per_k", 10)
        n_holes = len(find_holes(rtl))
        n_total = n_single + n_multi + n_holes
        limit = max(b.get("timeout", 30), diff.get("timeout", 0))
        est = n_total * max(secs, 1.0) / args.jobs     # upper bound: caught bugs usually stop the check early
        left = 1180 - (time.time() - t0)
        note = [f"predicted build time: {n_total} checks ({n_single} single bugs, up to {n_multi} multi-bug, {n_holes} "
                f"holes) x at most {secs:.0f}s each / {args.jobs} in parallel = at most about {est:.0f}s (caught bugs usually "
                f"stop early, so typically much less), plus {limit}s for every bug "
                f"that hangs (per-check limit); {left:.0f}s left of the 20 minutes"]
        if limit > 4 * max(secs, 5):
            note.append(f"warning: the per-check limit ({limit}s, meta.json build.timeout / diff.json timeout) is far "
                        f"above the {secs:.0f}s a check takes; each hanging bug costs the full limit. About 3x the "
                        "check time is enough.")
        if est > left:
            note.append("if the build does not finish in time: shorten the differential check (fewer cycles or runs "
                        "in diff.json), lower the per-check limit, or reduce presample_per_op, keeping every feature reached")
        for l in note:
            say(f"    {l}")
    except SystemExit:
        raise
    except Exception as e:
        say(f"    (build time not predicted: {e})")

    # 5. build_tasks
    d = work / "designs" / seed
    d.mkdir(parents=True)
    (d / f"{top}.v").write_text(rtl)
    for f in ("spec.md", "diff.json", "meta.json"):
        shutil.copy(src_dir / f, d / f)
    t1 = time.time()
    rc, log = run([sys.executable, str(work / "scripts" / "build_tasks.py"), seed, "--out", str(work / "tasks"),
                   "--jobs", str(args.jobs)], max(60, 1180 - (time.time() - t0)))
    secs = time.time() - t1
    summ = work / "tasks" / "summary.txt"
    if rc or not summ.exists():
        why = ["build_tasks.py did not finish within check.sh's 20-minute limit (make the differential check faster: "
               "fewer cycles or runs)"] if rc == 124 else []
        step("build_tasks.py", False, why + [l for l in log.splitlines() if l.strip()][-20:])
        finish(False, out_dir)
    row = next((l.split() for l in summ.read_text().splitlines() if l.startswith(seed + " ")), None)
    names = ["made", "no_compile", "hang", "survived", "capped", "bugfix", "multi2", "multi3", "multi4", "complete",
             "module", "total"]
    c = dict(zip(names, map(int, row[1:]))) if row else {}
    caught = c.get("made", 0) - c.get("no_compile", 0) - c.get("hang", 0) - c.get("survived", 0)
    bug_tasks = c.get("bugfix", 0) + c.get("multi2", 0) + c.get("multi3", 0) + c.get("multi4", 0)
    by_label = Counter(json.loads((t / "meta.json").read_text())["label"] for t in (work / "tasks").glob("t_*"))
    survivors = defaultdict(list)
    holes = []
    text = (work / "tasks" / "survivors.txt").read_text().splitlines()
    for i, l in enumerate(text):
        m = re.match(r"\S+\s+(bug|hole|multi\d)\s+(\S+)\s+L(\d+)\s+(.*)", l)
        if not m:
            continue
        what, kind, line, before = m.groups()
        after = text[i + 1].strip()[2:].strip() if i + 1 < len(text) else ""
        if what == "bug":
            survivors[kind].append((int(line), before.strip()[:50], after[:50]))
        elif what == "hole":
            holes.append(f"L{line} {after[:70]}")
    ok = caught >= MIN_CAUGHT and bug_tasks >= MIN_CAUGHT
    detail = [f"built in {secs:.0f}s",
              f"single bugs: {c.get('made', 0)} made, {caught} caught, {c.get('survived', 0)} survived, "
              f"{c.get('hang', 0)} hung, {c.get('no_compile', 0)} did not compile",
              f"caught bugs: {caught} (need {MIN_CAUGHT}); bug tasks kept (bugfix + multibug, the pool hidden bugs are "
              f"drawn from): {bug_tasks} (need {MIN_CAUGHT})",
              "caught bug tasks by type: " + ", ".join(f"{k} {v}" for k, v in sorted(by_label.items())),
              f"survivors by bug type ({sum(map(len, survivors.values()))} single bugs the check did not catch; "
              "each is harmless or a blind spot of diff.json):"]
    for kind, items in sorted(survivors.items(), key=lambda kv: -len(kv[1])):
        lines = Counter(l for l, _, _ in items)
        detail.append(f"  {kind:<14} {len(items):>3}: " + ", ".join(f"L{l}" + (f"x{n}" if n > 1 else "")
                                                               for l, n in sorted(lines.items()))[:150])
    shown = 0
    for kind, items in sorted(survivors.items(), key=lambda kv: -len(kv[1])):
        for l, b, a in items[:2]:
            if shown < 16:
                detail.append(f"    e.g. {kind} L{l}: {b} -> {a}")
                shown += 1
    if holes:
        detail.append(f"removed logic that changed nothing ({len(holes)}): " + "; ".join(holes[:6])[:300])
    step("build_tasks.py (bugs injected, caught by the differential check)", ok, detail, caught=caught,
         bug_tasks=bug_tasks, counts=c, seconds=round(secs))
    SUMMARY.update(caught=caught, bug_tasks=bug_tasks, counts=c, survivors=sum(map(len, survivors.values())))
    if out_dir:
        if (out_dir / "tasks").exists():
            shutil.rmtree(out_dir / "tasks")
        shutil.copytree(work / "tasks", out_dir / "tasks")
    say(f"total {time.time() - t0:.0f}s")
    finish(ok, out_dir)


if __name__ == "__main__":
    main()
