#!/usr/bin/env python3
"""Gate checks for one AI-generated design. Runs inside the rtl-env container, no network.

    python3 /check/check_inner.py <seed> <top> --pins rxd_i:in:1,txd_o:out:1 [--jobs 8]

Mounts (see check_design.sh): the sandbox read-only at /sandbox ({seed}.v, spec.md, diff.json, meta.json),
the repo's scripts/ read-only at /work/scripts. All work happens in /tmp/w.

Steps, stopping at the first failure:
  1. files and rules   required files, JSON fields, top-level ports, size, banned constructs, build size
  2. Icarus compile    -g2005 (the language rule) and -g2012 (what cocotb compiles with)
  3. Verilator lint    errors fail, warnings listed
  4. Yosys synthesis   no latches after proc, synth -top, check -assert
  5. self-check        the design against itself under diff.json (scripts/diffcheck.py); also fails when an
                       output that diff.json compares is X or Z
  6. bug build         scripts/build_tasks.build_seed: caught bugs, hidden-bug pool, survivors by type and line
Pass: every step clean, at least 40 caught bugs and at least 40 bug tasks. Exit 0 only on pass.
Output stays under 150 lines.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

SCRIPTS = Path("/work/scripts")
SANDBOX = Path("/sandbox")
WORK = Path("/tmp/w")
MIN_CAUGHT = 40
MIN_POOL = 40
MAX_SINGLE_CANDIDATES = 450      # more than this and the bug build cannot finish in time
LINES = (600, 2000)
APB_PORTS = [("PCLK", "input", 1), ("PRESETn", "input", 1), ("PSEL", "input", 1), ("PENABLE", "input", 1),
             ("PWRITE", "input", 1), ("PADDR", "input", 32), ("PWDATA", "input", 32), ("PRDATA", "output", 32),
             ("PREADY", "output", 1), ("IRQ", "output", 1)]

sys.path.insert(0, str(SCRIPTS))
from grade import interface                    # noqa: E402  (repo scripts, read-only)
from inject import mutate, tokenize            # noqa: E402

N_LINES = [0]


def out(text=""):
    for line in str(text).splitlines() or [""]:
        N_LINES[0] += 1
        print(line, flush=True)


def fail(step, why):
    out(f"RESULT: FAIL at {step}: {why}")
    sys.exit(1)


def run(cmd, timeout, cwd=None):
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr)
    except subprocess.TimeoutExpired:
        return 124, f"(timed out after {timeout}s)"


def width_bits(w):
    """'' -> 1, '[31:0]' -> 32, anything parameterized -> None."""
    if not w:
        return 1
    m = re.fullmatch(r"\[\s*(\d+)\s*:\s*(\d+)\s*\]", w.strip())
    return abs(int(m.group(1)) - int(m.group(2))) + 1 if m else None


def compact_lines(lines, limit):
    """'L12 L40x3 ...' from line numbers, capped."""
    c = Counter(lines)
    refs = [f"L{n}" + (f"x{k}" if k > 1 else "") for n, k in sorted(c.items())]
    return " ".join(refs[:limit]) + (f" +{len(refs) - limit} more" if len(refs) > limit else "")


# ---------------------------------------------------------------- step 1
def step_files(seed, top, pins):
    out("[1] files and rules")
    names = [f"{seed}.v", "spec.md", "diff.json", "meta.json"]
    missing = [n for n in names if not (SANDBOX / n).is_file()]
    if missing:
        fail("files", f"missing {', '.join(missing)} in this folder")
    problems, notes = [], []
    try:
        meta = json.loads((SANDBOX / "meta.json").read_text())
        assert isinstance(meta, dict)
    except Exception as e:
        fail("files", f"meta.json is not a JSON object: {e}")
    try:
        cfg = json.loads((SANDBOX / "diff.json").read_text())
        assert isinstance(cfg, dict)
    except Exception as e:
        fail("files", f"diff.json is not a JSON object: {e}")
    if meta.get("top") != top:
        problems.append(f'meta.json "top" must be "{top}"')
    for k in ("source", "license"):
        if not isinstance(meta.get(k), str) or not meta[k].strip():
            problems.append(f'meta.json needs a "{k}" string (see examples/meta.json)')
    if cfg.get("top") != top:
        problems.append(f'diff.json "top" must be "{top}"')
    if (cfg.get("clock") or {}).get("name") != "PCLK":
        problems.append('diff.json "clock" must be {"name": "PCLK"}')
    rst = cfg.get("reset") or {}
    if rst.get("name") != "PRESETn" or rst.get("active", 1) != 0:
        problems.append('diff.json "reset" must name PRESETn with "active": 0')
    apb = cfg.get("apb")
    if not isinstance(apb, dict) or not apb.get("addresses"):
        problems.append('diff.json needs an "apb" section with "addresses"')

    src = (SANDBOX / f"{seed}.v").read_text(errors="replace")
    n = len(src.splitlines())
    if not LINES[0] <= n <= LINES[1]:
        problems.append(f"{seed}.v has {n} lines; the rule is {LINES[0]} to {LINES[1]}")
    try:
        mods = interface(src)
    except Exception as e:
        fail("files", f"could not parse the module headers of {seed}.v: {type(e).__name__}: {e}")
    if len(mods) < 3:
        problems.append(f"{seed}.v has {len(mods)} module(s); the rule is at least 3")
    if top not in mods:
        fail("files", f"no module named {top} in {seed}.v (modules: {', '.join(mods) or 'none'})")
    for m, (ports, _) in mods.items():
        inouts = [p for p, (d, _) in ports.items() if d == "inout"]
        if inouts:
            problems.append(f"module {m} has inout ports {', '.join(inouts)}; use separate _o, _oe and _i pins")
    ports = mods[top][0]
    for name, direction, bits in APB_PORTS + pins:
        if name not in ports:
            problems.append(f"top module {top} has no port {name} ({direction}, {bits} bit)")
            continue
        d, w = ports[name]
        wb = width_bits(w)
        if d != direction or (wb is not None and wb != bits):
            problems.append(f"port {name} is {d} {w or '1 bit'}; expected {direction} {bits} bit")
    # Banned constructs, on tokens (comments and strings are skipped by the tokenizer).
    toks = [t for t in tokenize(src) if t.kind not in ("comment", "space", "string")]
    line_of = lambda t: src.count("\n", 0, t.start) + 1
    banned = []
    for i, t in enumerate(toks):
        if t.text == "#" and i + 1 < len(toks) and toks[i + 1].kind == "number":
            banned.append(f"L{line_of(t)}: '#' delay")
        elif t.kind == "ident" and t.text == "initial":
            banned.append(f"L{line_of(t)}: initial block")
        elif t.kind == "ident" and t.text in ("$random", "$urandom", "$urandom_range"):
            banned.append(f"L{line_of(t)}: {t.text}")
        elif t.kind == "ident" and t.text in ("`ifdef", "`ifndef", "`elsif"):
            banned.append(f"L{line_of(t)}: {t.text}")
        elif t.kind == "number" and "'" in t.text and re.search(r"[zZ]", t.text.split("'", 1)[1]):
            banned.append(f"L{line_of(t)}: high-impedance literal {t.text} (no tristates; casez items can use ?)")
    if banned:
        problems.append(f"banned constructs ({len(banned)}): " + "; ".join(banned[:6]) + (" ..." if len(banned) > 6 else ""))
    # Inputs other than the bus, clock and reset should each have a diff.json rule.
    bus = {p for p, _, _ in APB_PORTS}
    rules = cfg.get("rules") or {}
    dev_inputs = [p for p, (d, _) in ports.items() if d == "input" and p not in bus]
    unknown = [r for r in rules if r not in ports]
    if unknown:
        notes.append(f"note: diff.json rules for names that are not top-level ports (ignored): {', '.join(unknown)}")
    norule = [p for p in dev_inputs if p not in rules]
    if norule:
        notes.append(f"note: device inputs without a diff.json rule (random by default): {', '.join(norule)}")
    # The bug build simulates every single-bug candidate unless meta.json "build" samples them.
    presample = (meta.get("build") or {}).get("presample_per_op")
    try:
        mutants, _ = mutate(src)
        by_op = Counter(m["op"] for m in mutants)
        cands = sum(min(c, presample) for c in by_op.values()) if presample else len(mutants)
    except Exception as e:
        cands, by_op = None, {}
        notes.append(f"note: could not count bug candidates ({type(e).__name__}: {e})")
    if cands is not None and cands > MAX_SINGLE_CANDIDATES:
        problems.append(f"the bug build would simulate {cands} single-bug candidates (limit {MAX_SINGLE_CANDIDATES}); "
                        f'set meta.json "build": {{"presample_per_op": N}} (examples/meta.json uses 25)')
    for p in problems[:14]:
        out(f"  ERROR {p}")
    if len(problems) > 14:
        out(f"  ... {len(problems) - 14} more errors")
    for nline in notes[:3]:
        out(f"  {nline[:300]}")
    if problems:
        fail("files and rules", f"{len(problems)} problem(s) above")
    out(f"  ok: {n} lines, {len(mods)} modules, ports ok, {cands} single-bug candidates to simulate")
    return meta, cfg, src


def stage(seed, top):
    d = WORK / "designs" / seed
    d.mkdir(parents=True, exist_ok=True)
    shutil.copy(SANDBOX / f"{seed}.v", d / f"{top}.v")      # build_tasks reads <top>.v
    for f in ("spec.md", "diff.json", "meta.json"):
        shutil.copy(SANDBOX / f, d / f)
    return d


# ---------------------------------------------------------------- step 2
def step_icarus(path, top):
    out("[2] Icarus compile")
    for std, why in (("-g2005", "Verilog-2005 rule"), ("-g2012", "cocotb compiles with -g2012")):
        rc, log = run(["iverilog", std, "-Wall", "-o", str(WORK / f"a{std}.vvp"), "-s", top, str(path)], 300)
        lines = [l for l in log.splitlines() if l.strip()]
        if rc != 0:
            for l in lines[:20]:
                out("  " + l[:220])
            fail("Icarus compile", f"iverilog {std} failed ({why})")
        warns = list(dict.fromkeys(l for l in lines if "warning" in l.lower()))
        if std == "-g2005" and warns:
            out(f"  {len(warns)} warning(s):")
            for l in warns[:8]:
                out("    " + l[:220])
    out("  ok: compiles with -g2005 and -g2012")


# ---------------------------------------------------------------- step 3
def step_verilator(path, top):
    out("[3] Verilator lint")
    rc, log = run(["verilator", "--lint-only", "-Wall", "-Wno-fatal", "-Wno-DECLFILENAME",
                   "--default-language", "1364-2005", "--top-module", top, str(path)], 300)
    pat = re.compile(r"^%(Warning|Error)(?:-([A-Z0-9_]+))?: (?:[^:]*\.v):(\d+):(?:\d+:)? ?(.*)")
    errors, warns = [], defaultdict(list)
    for l in log.splitlines():
        m = pat.match(l)
        if m:
            (errors if m.group(1) == "Error" else warns[m.group(2) or "?"]).append((int(m.group(3)), m.group(4)))
        elif l.startswith("%Error"):
            errors.append((0, l))
    if errors or rc not in (0,):
        for line, msg in errors[:20]:
            out(f"  ERROR L{line}: {msg[:200]}")
        if not errors:
            for l in log.splitlines()[:12]:
                out("  " + l[:220])
        fail("Verilator lint", f"{len(errors)} error(s)")
    total = sum(len(v) for v in warns.values())
    if total:
        out(f"  {total} warning(s) by type:")
        for code, items in sorted(warns.items(), key=lambda kv: -len(kv[1]))[:12]:
            first = items[0][1][:110]
            out(f"    {code:<16} {len(items):>4}  e.g. L{items[0][0]}: {first}")
    out("  ok: no lint errors")


# ---------------------------------------------------------------- step 4
def step_yosys(path, top):
    out("[4] Yosys synthesis")
    script = WORK / "synth.ys"
    script.write_text(f"read_verilog {path}\nhierarchy -check -top {top}\nproc\n"
                      "select -assert-none t:$dlatch t:$adlatch t:$dlatchsr t:$sr t:$_DLATCH_* t:$_SR_*\n"
                      f"synth -top {top}\ncheck -assert\nstat\n")
    rc, log = run(["yosys", "-q", "-l", str(WORK / "yosys.log"), "-s", str(script)], 600)
    full = (WORK / "yosys.log").read_text(errors="replace") if (WORK / "yosys.log").exists() else log
    if rc != 0:
        errs = [l for l in full.splitlines() if "ERROR" in l or "Warning" in l or "latch" in l.lower()]
        for l in (errs or full.splitlines()[-10:])[:12]:
            out("  " + l[:220])
        if "selection is not empty" in full:
            fail("Yosys synthesis", "latches inferred (see above); every register must be clocked by PCLK")
        fail("Yosys synthesis", "yosys failed (see above)")
    cells = re.findall(r"Number of cells:\s+(\d+)", full)
    out(f"  ok: synthesized {top}" + (f", {cells[-1]} cells" if cells else ""))


# ---------------------------------------------------------------- step 5
X_ORIG = """        ref = value_of(getattr(dut, f"ref_{o}"))
        if ref is None:          # golden output undefined here: don't care
            continue
"""
X_NEW = """        ref = value_of(getattr(dut, f"ref_{o}"))
        if ref is None:
            shown = {k: v for k, v in env.items() if k in INPUTS}
            raise Mismatch(f"run {run} cycle {cycle}: output {o} is X or Z (undefined); inputs {shown}")
"""


LOG_RECORD = re.compile(r"^\s*[\d.]+\s*[a-z]*s\s+(INFO|WARNING|ERROR|DEBUG|CRITICAL)\s")


def first_error(log):
    """The first failing run's message and traceback from a cocotb log (left margin removed), else the
    error-looking lines, else the last lines."""
    lines = log.splitlines()
    for i, l in enumerate(lines):
        if re.search(r"diff_run_\d+ failed", l):
            block = [l]
            for m in lines[i + 1:]:
                if LOG_RECORD.match(m) or m.lstrip().startswith("**"):
                    break
                block.append(m)
            pad = min((len(b) - len(b.lstrip()) for b in block[1:] if b.strip()), default=0)
            return [block[0].strip()] + [b[pad:] for b in block[1:] if b.strip()]
    errs = [l.strip() for l in lines if re.search(r"Error|Exception|Traceback|error:", l) and "**" not in l]
    return errs[:20] or [l.strip() for l in lines if l.strip() and "**" not in l][-14:]


def step_selfcheck(design_dir, top, cfg, meta):
    out("[5] self-check under diff.json (design against itself; compared outputs must never be X or Z)")
    xs = WORK / "xscripts"
    xs.mkdir(exist_ok=True)
    for f in SCRIPTS.glob("*.py"):
        shutil.copy(f, xs / f.name)
    dt = (xs / "diff_test.py").read_text()
    if X_ORIG not in dt:
        out("  note: internal X check unavailable (diff_test.py changed); running the plain self-check")
    (xs / "diff_test.py").write_text(dt.replace(X_ORIG, X_NEW))
    simsrc = (xs / "sim.py").read_text()          # this private copy keeps the whole log, for the error message
    (xs / "sim.py").write_text(simsrc.replace('"log": log[-3000:]', '"log": log[-400000:]'))
    code = ("import json, sys; sys.path.insert(0, %r); from diffcheck import diff_check, first_mismatch\n"
            "src = open(%r).read(); r = diff_check(src, src, %r, 900)\n"
            "print(json.dumps({'status': r['status'], 'failed': r['failed'], 'mismatch': first_mismatch(r['log']),"
            " 'tail': r['log'][-200000:]}))") % (str(xs), str(design_dir / f"{top}.v"), str(design_dir))
    t0 = time.time()
    rc, log = run([sys.executable, "-c", code], 1000)
    dur = time.time() - t0
    try:
        r = json.loads(log.strip().splitlines()[-1])
    except Exception:
        for l in log.splitlines()[-12:]:
            out("  " + l[:220])
        fail("self-check", "the self-check crashed (see above)")
    runs, cycles = cfg.get("runs", 3), cfg.get("cycles", 2000)
    if r["status"] != "pass":
        if r["mismatch"]:
            out("  " + r["mismatch"][:600])
        else:
            for l in first_error(r["tail"])[:22]:
                out("  " + l[:220])
        why = {"timeout": "did not finish in 900s", "compile_error": "did not compile or crashed"}.get(r["status"], "")
        if not why and "is X or Z" in (r["mismatch"] or ""):
            why = ("an output is undefined (X/Z). Every output must be 0 or 1 at every cycle after reset, including "
                   "PRDATA outside read transfers and reads of empty FIFOs: give registers and storage that reach "
                   "outputs a reset or a defined value")
        elif not why and r["mismatch"]:
            why = "two copies of the design disagree, so it depends on something undefined (see above)"
        elif not why:
            why = ("the self-check stopped with an error (see above); usually diff.json asks for something the "
                   "stimulus driver does not support (compare with examples/diff.json)")
        fail("self-check", why)
    limit_golden = max(60, cfg.get("timeout", 0))
    limit_bug = max((meta.get("build") or {}).get("timeout", 30), cfg.get("timeout", 0))
    out(f"  ok: {runs} runs x {cycles} cycles in {dur:.0f}s")
    if dur > limit_bug / 2:
        out(f"  WARNING: each bug run is allowed {limit_bug}s (diff.json \"timeout\" / meta.json build.timeout); "
            f"under load runs take 2-3x longer and a slow correct run counts as a hang, not a catch")
    if dur > limit_golden * 0.8:
        out(f"  WARNING: the bug build's own self-check is allowed {limit_golden}s; raise diff.json \"timeout\"")


# ---------------------------------------------------------------- step 6
def step_build(design_dir, seed, src, jobs):
    out("[6] bug build (inject bugs, keep the ones the checker catches)")
    import build_tasks                  # the repo's build, unchanged
    # The gate needs bugs, not completion tasks: simulate at most 30 removed-block candidates (spread over the
    # file) so long designs finish in time. The install build still makes every completion task.
    all_holes = build_tasks.holes
    build_tasks.holes = lambda s: build_tasks.spread(all_holes(s), 30)
    args = argparse.Namespace(cap=10, multi=10, holes=4, jobs=jobs)
    t0 = time.time()
    row, tasks, survivors = build_tasks.build_seed(design_dir, args)
    dur = time.time() - t0
    if not row.get("generated"):
        fail("bug build", "the build's own self-check of the design did not pass (it allows max(60s, diff.json "
             "\"timeout\")); raise diff.json \"timeout\" or shorten cycles/runs")
    caught, survived = row.get("fail", 0), row.get("pass", 0)
    hangs, nocomp = row.get("timeout", 0), row.get("compile_error", 0)
    types = Counter(t["task_type"] for t in tasks)
    pool = types.get("bugfix", 0) + types.get("multibug", 0)
    out(f"  {row['generated']} single bugs simulated in {dur:.0f}s: {caught} caught, {survived} survived, "
        f"{hangs} hang (counted as not caught), {nocomp} did not compile")
    out(f"  hidden-bug pool: {types.get('bugfix', 0)} single + {types.get('multibug', 0)} multi = {pool} bug tasks "
        f"(need {MIN_POOL}); also {types.get('complete', 0) + types.get('module', 0)} completion tasks")
    kept = Counter(t["label"] for t in tasks if t["task_type"] == "bugfix")
    surv_by_op = defaultdict(list)
    hole_surv = defaultdict(list)
    cancelled = 0
    for what, kind, line, _, _ in survivors:
        if what == "bug":
            surv_by_op[kind].append(line)
        elif what == "hole":
            hole_surv[kind].append(line)
        else:
            cancelled += 1
    try:
        mutants, _ = mutate(src)
        made = Counter(m["op"] for m in mutants)
        pre = (json.loads((design_dir / "meta.json").read_text()).get("build") or {}).get("presample_per_op")
        if pre:
            made = Counter({op: min(c, pre) for op, c in made.items()})
    except Exception:
        made = Counter()
    out("  by bug type (simulated / survived / kept as tasks, max 10 per type):")
    for op in sorted(set(made) | set(surv_by_op) | set(kept)):
        out(f"    {op:<13} {made.get(op, 0):>4} / {len(surv_by_op.get(op, [])):>4} / {kept.get(op, 0):>3}")
    if surv_by_op:
        out("  surviving single bugs by type and line (a bug there changed nothing the checker saw):")
        for op, lines in sorted(surv_by_op.items(), key=lambda kv: -len(kv[1])):
            out(f"    {op:<13} ({len(lines)}) {compact_lines(lines, 18)}")
        by_line = Counter(l for ls in surv_by_op.values() for l in ls)
        src_lines = src.splitlines()
        out("  lines with the most surviving bugs:")
        for line, k in by_line.most_common(10):
            text = src_lines[line - 1].strip() if 0 < line <= len(src_lines) else ""
            out(f"    L{line:<5} {k:>2} survived   {text[:110]}")
    if hole_surv:
        out("  removed blocks that changed nothing: " +
            "; ".join(f"{k} ({len(v)}) {compact_lines(v, 8)}" for k, v in sorted(hole_surv.items()))[:400])
    if cancelled:
        out(f"  {cancelled} multi-bug combinations cancelled out")
    if hangs > max(5, row["generated"] // 10):
        out(f"  WARNING: {hangs} hangs; slow runs count as not caught. Raise diff.json \"timeout\" or shorten runs.")
    return caught, pool


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("seed")
    ap.add_argument("top")
    ap.add_argument("--pins", default="", help="name:in|out:bits,...  the brief's device pins")
    ap.add_argument("--jobs", type=int, default=8)
    a = ap.parse_args()
    pins = []
    for p in filter(None, a.pins.split(",")):
        name, d, bits = p.split(":")
        pins.append((name, {"in": "input", "out": "output"}[d], int(bits)))
    t0 = time.time()
    out(f"check.sh: {a.seed} (top module {a.top}); stops at the first failing step")
    try:
        meta, cfg, src = step_files(a.seed, a.top, pins)
        design_dir = stage(a.seed, a.top)
        path = design_dir / f"{a.top}.v"
        step_icarus(path, a.top)
        step_verilator(path, a.top)
        step_yosys(path, a.top)
        step_selfcheck(design_dir, a.top, cfg, meta)
        caught, pool = step_build(design_dir, a.seed, src, a.jobs)
    except SystemExit:
        raise
    except Exception as e:
        fail("internal", f"{type(e).__name__}: {e}")
    if caught < MIN_CAUGHT or pool < MIN_POOL:
        fail("bug build", f"{caught} caught bugs and {pool} bug tasks; need at least {MIN_CAUGHT} and {MIN_POOL}. "
             "Many survivors in one area mean diff.json never reaches it")
    out(f"RESULT: PASS ({caught} caught bugs, {pool} bug tasks, {time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
