"""Verification tasks: the model writes a cocotb test that catches the bug.

For a bug task (bugfix or multibug), the model sees spec.md, buggy.v, and a
skeleton test file, and returns a test file. The test runs twice, with a fixed
random seed and the design's default parameters:
  1. on golden.v: every test must pass   (the test checks real spec behavior)
  2. on buggy.v:  at least one must fail (the test catches the bug)
Reward 1 only if both hold. A test that always fails scores 0 on step 1.

Spec-only suites (grade_suite): the model sees spec.md and the module header only, and
writes a test suite. Score = fraction of hidden buggy versions (other tasks' buggy.v)
in which a test fails, if every test passes on golden.v (otherwise 0). Partial score:
the same, counting only the tests that pass on golden.v.

Model-written code is untrusted. Three layers:
  - static check (check_source): only allowlisted imports; no file/OS/network
    access, no eval/exec/getattr/format, no dunder names. Refused files score 0.
  - the simulator runs with a minimal environment (no API keys) in a fresh
    temp folder holding only design.v and the test
  - run_testgen.py grades in a separate container with no network and no .env

    python3 scripts/testgen.py skeleton <task_dir>          # print the skeleton
    python3 scripts/testgen.py grade <task_dir> <test.py>   # grade a test file
"""

import ast
import io
import json
import os
import re
import shutil
import sys
import tempfile
import tokenize
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from grade import interface
from sim import result, run_hand_tests, run_once

TIMEOUT = 120          # seconds per run (golden or buggy)
SEED = "12345"         # same random stimulus on golden and buggy

# Each allowed module and the names a test may use from it. Everything else is refused:
# modules expose other modules as attributes (random._os, cocotb.task.inspect, ...),
# so a module name may only appear as the base of an allowlisted attribute.
MODULE_API = {
    "cocotb": {"test", "start_soon", "start", "create_task", "parametrize", "pass_test", "skipif", "xfail",
               "top", "log"},
    "cocotb.clock": {"Clock"},
    "cocotb.triggers": {"ClockCycles", "Combine", "Edge", "Event", "FallingEdge", "First", "Lock", "NextTimeStep",
                        "NullTrigger", "ReadOnly", "ReadWrite", "RisingEdge", "SimTimeoutError", "Timer",
                        "Trigger", "ValueChange", "gather", "select", "wait", "with_timeout"},
    "cocotb.types": {"Array", "Bit", "Logic", "LogicArray", "Range"},
    "cocotb.handle": {"Deposit", "Force", "Freeze", "Release", "Immediate"},
    "cocotb.utils": {"get_sim_time", "get_sim_steps"},
    "cocotb.queue": {"Queue", "LifoQueue", "PriorityQueue", "QueueEmpty", "QueueFull"},
    "cocotb.task": {"Task"},
    "random": {"choice", "choices", "getrandbits", "randint", "random", "randrange", "sample", "seed", "shuffle",
               "uniform", "Random"},
    "math": {"ceil", "floor", "log2", "log10", "log", "sqrt", "isqrt", "gcd", "lcm", "comb", "perm", "prod",
             "factorial", "pow", "exp", "fabs", "trunc", "inf", "pi", "e", "isclose"},
    "itertools": {"accumulate", "batched", "chain", "combinations", "combinations_with_replacement", "compress",
                  "count", "cycle", "dropwhile", "filterfalse", "groupby", "islice", "pairwise", "permutations",
                  "product", "repeat", "starmap", "takewhile", "tee", "zip_longest"},
    "collections": {"ChainMap", "Counter", "OrderedDict", "defaultdict", "deque"},
    "functools": {"cache", "lru_cache", "partial", "reduce", "wraps", "cmp_to_key", "total_ordering"},
}
ALLOWED_IMPORTS = set(MODULE_API)
# Builtins that reach files, code, or attributes by string (format() does through "{0.__class__}").
FORBIDDEN_NAMES = {"open", "exec", "eval", "compile", "globals", "locals", "vars", "getattr", "setattr",
                   "delattr", "hasattr", "input", "breakpoint", "help", "memoryview", "exit", "quit", "format",
                   "type", "object"}
# Attributes on any object: string formatting, and frames/code (coroutine.cr_frame.f_globals
# reaches builtins). Names starting with "_" are refused too, except dut._log and a test
# class's own fields (self._x).
FORBIDDEN_ATTRS = {"format", "format_map", "mro", "cr_frame", "gi_frame", "ag_frame", "cr_code", "gi_code",
                   "ag_code", "cr_await", "gi_yieldfrom", "f_globals", "f_locals", "f_builtins", "f_back",
                   "f_code", "tb_frame", "tb_next", "func_globals"}
ALLOWED_PRIVATE = {"_log"}
# The rules ban every name containing "__". The only exception is the name in a def: a test class may define these
# special methods, and private methods named __x (Python calls only __x__ names implicitly, and self.__x is refused
# as an attribute anyway); none of them gives access to anything the rest of the rules ban. All other names
# containing "__" are refused wherever they appear,
# including def and class names and class-pattern keywords in match statements, which the AST checks below do
# not see as names (a "case C(__builtins__=b)" pattern once reached the builtins that way).
SAFE_DUNDER_DEFS = {"__init__", "__repr__", "__str__", "__eq__", "__ne__", "__lt__", "__le__", "__gt__", "__ge__",
                    "__hash__", "__len__", "__iter__", "__next__", "__contains__", "__getitem__", "__setitem__",
                    "__bool__", "__call__", "__enter__", "__exit__", "__aenter__", "__aexit__"}

MAKEFILE = """SIM ?= icarus
TOPLEVEL_LANG = verilog
VERILOG_SOURCES = $(PWD)/design.v
COCOTB_TOPLEVEL = {top}
COCOTB_TEST_MODULES = test_dut
include $(shell cocotb-config --makefiles)/Makefile.sim
"""


def check_source(src):
    """Reasons the test file is refused (empty list = allowed)."""
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return [f"syntax error: {e}"]
    bad, modules = [], {}                   # local name -> module path, from import statements
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name not in ALLOWED_IMPORTS:
                    bad.append(f"import {a.name}")
                elif a.asname:
                    modules[a.asname] = a.name
                else:
                    modules[a.name.split(".")[0]] = a.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom):
            mod = "." * node.level + (node.module or "")
            if mod not in ALLOWED_IMPORTS:
                bad.append(f"from {mod} import ...")
                continue
            for a in node.names:
                sub = f"{mod}.{a.name}"
                if sub in ALLOWED_IMPORTS:
                    modules[a.asname or a.name] = sub
                elif a.name not in MODULE_API[mod]:
                    bad.append(f"from {mod} import {a.name}")
    bad += _dunder_tokens(src)
    parents = {c: n for n in ast.walk(tree) for c in ast.iter_child_nodes(n)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            if node.id in FORBIDDEN_NAMES or node.id.startswith("__"):
                bad.append(f"name {node.id}")
            elif node.id in modules:
                bad += _module_use(node, modules[node.id], parents)
        elif isinstance(node, ast.Attribute):
            a = node.attr
            own = isinstance(node.value, ast.Name) and node.value.id == "self" and not a.startswith("__")
            if a in FORBIDDEN_ATTRS or (a.startswith("_") and a not in ALLOWED_PRIVATE and not own):
                bad.append(f"attribute .{a}")
        elif isinstance(node, ast.arg) and node.arg.startswith("__"):
            bad.append(f"argument {node.arg}")
        elif isinstance(node, ast.MatchClass):       # case C(x=...) reads attribute x, like an ast.Attribute
            for a in node.kwd_attrs:
                if a in FORBIDDEN_ATTRS or (a.startswith("_") and a not in ALLOWED_PRIVATE):
                    bad.append(f"pattern attribute .{a}")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and "__" in node.value:
            bad.append("string containing __")
    return sorted(set(bad))


def _dunder_tokens(src):
    """Every name token containing "__" (the rules ban them all), except the name in a def of a SAFE_DUNDER_DEFS
    method or of a private (not __x__) method."""
    bad, prev = [], None
    try:
        for t in tokenize.generate_tokens(io.StringIO(src).readline):
            dunder = t.string.startswith("__") and t.string.endswith("__")
            if t.type == tokenize.NAME and "__" in t.string and not (
                    prev is not None and prev.string == "def" and (t.string in SAFE_DUNDER_DEFS or not dunder)):
                bad.append(f"name {t.string}")
            if t.type not in (tokenize.NL, tokenize.NEWLINE, tokenize.COMMENT, tokenize.INDENT, tokenize.DEDENT):
                prev = t
    except (tokenize.TokenError, SyntaxError):
        bad.append("file could not be tokenized")
    return bad


def _module_use(name_node, path, parents):
    """A module name may only be the base of an allowlisted attribute chain
    (cocotb.triggers.RisingEdge), never a value of its own."""
    node = name_node
    while True:
        up = parents.get(node)
        if not isinstance(up, ast.Attribute) or up.value is not node:
            return [f"module {path} used as a value"]
        if f"{path}.{up.attr}" in ALLOWED_IMPORTS:
            path, node = f"{path}.{up.attr}", up
            continue
        return [] if up.attr in MODULE_API[path] else [f"{path}.{up.attr}"]


def _ports(task_dir):
    meta = json.loads((Path(task_dir) / "meta.json").read_text())
    ports, params = interface((Path(task_dir) / "golden.v").read_text())[meta["top"]]
    return meta["top"], ports, params


def skeleton(task_dir):
    """A starting test file: clock, reset, input defaults, and APB helpers when the
    design has an APB port. Built from the top-level ports, so it fits every seed."""
    top, ports, _ = _ports(task_dir)
    inputs = [p for p, (d, _) in ports.items() if d == "input"]
    clk = next((p for p in inputs if p.lower() in ("clk", "pclk", "clock")), None)
    rst = next((p for p in inputs if re.fullmatch(r"(p?resetn?|p?rst_?n?)", p.lower())), None)
    active_low = bool(rst and rst.lower().endswith("n"))
    hold = 2
    # The seed's differential-check settings name the real clock and reset (and the reset's polarity
    # and length), so names the patterns above miss (clk_i, rst_i) or misread (active-low `rst`) are right.
    dj = Path(task_dir) / "tests" / "diff.json"
    if dj.exists():
        d = json.loads(dj.read_text())
        if d.get("clock", {}).get("name") in inputs:
            clk = d["clock"]["name"]
        if d.get("reset", {}).get("name") in inputs:
            rst = d["reset"]["name"]
            active_low = d["reset"].get("active", 1) == 0
            hold = max(2, d["reset"].get("cycles", 2))
    idle_high = lambda p: re.fullmatch(r"(uart_)?rxd?(_i)?", p.lower()) is not None
    apb = {"PSEL", "PENABLE", "PWRITE", "PADDR", "PWDATA", "PRDATA"} <= set(ports)
    lines = ["import random", "", "import cocotb", "from cocotb.clock import Clock",
             "from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer, with_timeout", ""]
    if clk:
        lines += ["CLK_NS = 10", "", "",
                  "async def start(dut):",
                  f'    """Start the clock, drive inputs to idle (0; a UART rx line to 1), {f"hold reset for {hold} cycles, then release it" if rst else "and wait one cycle"}."""',
                  f'    cocotb.start_soon(Clock(dut.{clk}, CLK_NS, "ns").start())']
        lines += [f"    dut.{p}.value = {1 if idle_high(p) else 0}" for p in inputs if p not in (clk, rst)]
        if rst:
            lines += [f"    dut.{rst}.value = {0 if active_low else 1}",
                      f"    await ClockCycles(dut.{clk}, {hold})",
                      f"    await FallingEdge(dut.{clk})",
                      f"    dut.{rst}.value = {1 if active_low else 0}"]
        else:
            lines += [f"    await FallingEdge(dut.{clk})"]
    else:
        lines += ["", "async def settle():", '    """Combinational design: let outputs settle after changing inputs."""',
                  '    await Timer(1, "ns")']
    if apb and clk:
        lines += ["", "",
                  "async def apb_write(dut, addr, data):",
                  '    """One APB write (setup, then access); returns after the access cycle\'s rising edge."""',
                  f"    await FallingEdge(dut.{clk})",
                  "    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1",
                  "    dut.PADDR.value, dut.PWDATA.value = addr, data",
                  f"    await FallingEdge(dut.{clk})",
                  "    dut.PENABLE.value = 1",
                  f"    await RisingEdge(dut.{clk})",
                  f"    await FallingEdge(dut.{clk})",
                  "    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0",
                  "", "",
                  "async def apb_read(dut, addr):",
                  '    """One APB read; returns PRDATA sampled in the access cycle (side effects happen at its end)."""',
                  f"    await FallingEdge(dut.{clk})",
                  "    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 0",
                  "    dut.PADDR.value = addr",
                  f"    await FallingEdge(dut.{clk})",
                  "    dut.PENABLE.value = 1",
                  "    await ReadOnly()",
                  "    value = int(dut.PRDATA.value)",
                  f"    await RisingEdge(dut.{clk})",
                  f"    await FallingEdge(dut.{clk})",
                  "    dut.PSEL.value, dut.PENABLE.value = 0, 0",
                  "    return value"]
    lines += ["", "", "@cocotb.test()", "async def smoke(dut):",
              '    """Replace or extend: check behavior from the specification."""']
    if clk:
        lines += ["    await start(dut)", f"    await ClockCycles(dut.{clk}, 5)"]
    else:
        lines += [f"    dut.{inputs[0]}.value = 0", "    await settle()"]
    return "\n".join(lines) + "\n"


def run_test(design_src, test_src, top, timeout=TIMEOUT):
    """Run a test file on one design in a fresh folder with a minimal environment."""
    work = Path(tempfile.mkdtemp(prefix="tg_"))
    try:
        (work / "Makefile").write_text(MAKEFILE.format(top=top))
        (work / "design.v").write_text(design_src)
        (work / "test_dut.py").write_text(test_src)
        base = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL", "VIRTUAL_ENV", "PYTHONHOME")
                if k in os.environ}
        env = {"COCOTB_RANDOM_SEED": SEED, "RANDOM_SEED": SEED, "PYTHONDONTWRITEBYTECODE": "1"}
        return run_once(work, [], env, timeout, base_env=base)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def first_failure(log):
    m = re.search(r"(AssertionError[^\n]*|\w+Error: [^\n]*)", log)
    return m.group(1)[:300] if m else ""


def grade_test(task_dir, test_src, timeout=TIMEOUT, check=True):
    """{"status": pass | fails_golden | misses_bug | rejected | error, "reason", "golden", "buggy"}"""
    task_dir = Path(task_dir)
    top, _, _ = _ports(task_dir)
    if check and (bad := check_source(test_src)):
        return {"status": "rejected", "reason": "not allowed: " + ", ".join(bad[:8])}
    g = run_test((task_dir / "golden.v").read_text(), test_src, top, timeout)
    out = {"golden": {k: g[k] for k in ("status", "passed", "failed")}}
    if g["status"] != "pass":
        why = {"compile_error": "test file did not run (import or syntax error, or no tests)",
               "timeout": f"did not finish within {timeout}s on the correct design"}.get(g["status"], "")
        detail = first_failure(g["log"])
        return {**out, "status": "fails_golden",
                "reason": f"fails on the correct design: {why or ', '.join(g['failed'][:5])}"
                          + (f"; {detail}" if detail else "")}
    b = run_test((task_dir / "buggy.v").read_text(), test_src, top, timeout)
    out["buggy"] = {k: b[k] for k in ("status", "passed", "failed")}
    if b["status"] == "fail":
        return {**out, "status": "pass", "reason": f"caught by: {', '.join(b['failed'][:5])}"}
    why = {"pass": "every test passes on the buggy design",
           "timeout": f"timed out on the buggy design (use with_timeout so a hang fails a test)",
           "compile_error": "did not run on the buggy design"}.get(b["status"], b["status"])
    return {**out, "status": "misses_bug", "reason": why}


def header(task_dir):
    """The top module's header (`module ... );`), comments included: the interface the
    spec-only suite is written against, without the implementation."""
    top, _, _ = _ports(task_dir)
    src = (Path(task_dir) / "golden.v").read_text()
    m = re.search(rf"^[ \t]*module\s+{re.escape(top)}\b", src, re.M)
    depth = 0
    for i in range(m.end(), len(src)):          # the first ';' outside #( ... ) and ( ... )
        depth += (src[i] == "(") - (src[i] == ")")
        if src[i] == ";" and depth == 0:
            return src[m.start():i + 1] + "\n"


def observable_at_defaults(task_dir, timeout=TIMEOUT):
    """True if the bug shows at the design's default parameters. Seeds with a
    configs.json sweep may have bugs that only show at other settings, and suites
    run at the defaults. Checked with the seed's own tests and differential check,
    both without the sweep."""
    task_dir = Path(task_dir)
    tests = task_dir / "tests"
    if not (tests / "configs.json").exists():
        return True
    work = Path(tempfile.mkdtemp(prefix="obs_"))
    try:
        for f in tests.iterdir():
            if f.name != "configs.json":
                shutil.copy(f, work)
        if (work / "Makefile").exists() and \
                run_hand_tests(task_dir / "buggy.v", work, timeout)["status"] != "pass":
            return True
        if (work / "diff.json").exists():
            from diffcheck import diff_check
            d = diff_check((task_dir / "buggy.v").read_text(), (task_dir / "golden.v").read_text(), work, timeout)
            return d["status"] != "pass"
        return False
    finally:
        shutil.rmtree(work, ignore_errors=True)


def grade_suite(golden_dir, mutant_dirs, test_src, pool, timeout=TIMEOUT):
    """Run a spec-only suite on golden, then on every mutant (in parallel on `pool`).

    Two scores:
      score          strict: share of mutants caught, 0 unless every test passes on golden
      partial_score  the tests that fail on golden are dropped; share of mutants caught by
                     the rest (a suite with one wrong assertion still gets credit for the
                     checks it got right)
    {"status": graded | fails_golden | rejected, "score", "partial_score", "golden_failed",
     "killed", "missed", "killed_partial", "reason"}"""
    golden_dir = Path(golden_dir)
    top, _, _ = _ports(golden_dir)
    if bad := check_source(test_src):
        return {"status": "rejected", "score": 0.0, "partial_score": 0.0,
                "reason": "not allowed: " + ", ".join(bad[:8])}
    g = run_test((golden_dir / "golden.v").read_text(), test_src, top, timeout)
    out = {"tests": len(g["passed"]) + len(g["failed"]), "golden_failed": g["failed"]}
    if g["status"] != "pass":
        why = {"compile_error": "test file did not run (import or syntax error, or no tests)",
               "timeout": f"did not finish within {timeout}s"}.get(g["status"], ", ".join(g["failed"][:5]))
        detail = first_failure(g["log"])
        out.update(status="fails_golden", score=0.0,
                   reason=f"fails on the correct design: {why}" + (f"; {detail}" if detail else ""))
        if not g["passed"]:                       # nothing usable left for partial credit
            return {**out, "partial_score": 0.0}
    runs = list(pool.map(lambda d: run_test((Path(d) / "buggy.v").read_text(), test_src, top, timeout),
                         mutant_dirs))
    bad_tests = set(g["failed"])
    ids = [Path(d).name for d in mutant_dirs]
    partial = [i for i, r in zip(ids, runs) if r["status"] == "fail" and set(r["failed"]) - bad_tests]
    out.update(partial_score=len(partial) / max(len(ids), 1), killed_partial=partial)
    if g["status"] != "pass":
        return out
    killed = [i for i, r in zip(ids, runs) if r["status"] == "fail"]
    timeouts = sum(r["status"] == "timeout" for r in runs)
    return {**out, "status": "graded", "score": len(killed) / max(len(ids), 1), "killed": killed,
            "missed": [i for i in ids if i not in killed],
            "reason": f"caught {len(killed)}/{len(ids)}" + (f" ({timeouts} timed out)" if timeouts else "")}


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "skeleton":
        print(skeleton(sys.argv[2]), end="")
    elif len(sys.argv) == 4 and sys.argv[1] == "grade":
        print(json.dumps(grade_test(sys.argv[2], Path(sys.argv[3]).read_text()), indent=2))
    else:
        sys.exit(__doc__)
