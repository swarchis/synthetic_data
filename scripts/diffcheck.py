"""Differential checker: does a candidate design behave like the golden one?

    python3 scripts/diffcheck.py <candidate.v> <golden.v> <seed_or_test_dir>

<seed_or_test_dir> holds diff.json (and optionally configs.json for parameter
sweeps). The golden design's modules are renamed (<name>__ref_<random>, new on
every run, so a candidate can't name the golden copy) so both versions live in one
simulation; a generated top module (diff_top) feeds them identical
inputs, and scripts/diff_test.py compares every output every cycle.

No hand-written reference model is needed: the golden design is the reference.

diff.json fields:
  top             top module name
  clock           {"name": "clk", "period_ns": 10}, or omit for combinational designs
  extra_clocks    optional [{"name": "bit_clk", "period_ps": 81400, "offset_ps": 30}]: free-running
                  clocks of other domains (inputs still change on the main clock)
  reset           {"name": "rst", "active": 1, "cycles": 2, "random_rate": 0.005}
  rules           {"<input>": rule} (see drivers.py); unlisted inputs use default_input
  default_input   rule for unlisted inputs (default: random)
  apb             optional legal APB driver: {"addresses": [...], ...}
  phases          optional [{"cycles": N, "inputs": {"<input>": overrides}}], repeated
  compare         {"<output>": "always" | "never" | python expression over signal values}
  cycles, runs    stimulus length per run, number of runs (different random seeds)
  timeout         optional: seconds allowed for the whole check (raises the caller's limit;
                  long seeds need it so correct designs never time out under load)
"""

import json
import secrets
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from grade import interface
from inject import tokenize
from sim import result, run_once

HERE = Path(__file__).parent

MAKEFILE = """SIM ?= icarus
TOPLEVEL_LANG = verilog
VERILOG_SOURCES = $(PWD)/design.v $(PWD)/ref.v $(PWD)/diff_top.v
COCOTB_TOPLEVEL = diff_top
COCOTB_TEST_MODULES = diff_test
include $(shell cocotb-config --makefiles)/Makefile.sim
"""


def rename_modules(src, suffix="__ref"):
    """Rename every module (definitions and instantiations) so the golden copy can
    sit next to the candidate in one simulation."""
    names = set(interface(src))
    out, last = [], 0
    for t in tokenize(src):
        if t.kind == "ident" and t.text in names:
            out.append(src[last:t.start] + t.text + suffix)
            last = t.end
    return "".join(out) + src[last:]


def wrapper(golden_src, top, suffix="__ref", tag="", ref_own=()):
    """diff_top: same ports as `top`, inputs shared, outputs doubled as dut_* / ref_*.
    `suffix` is the golden copy's module suffix (rename_modules); `tag` makes the
    instance names unguessable too. `ref_own` (APB wait mode only) names inputs the
    golden gets from its own diff_top port ref_in_<name>, driven by the testbench,
    instead of sharing the candidate's."""
    ports, params = interface(golden_src)[top]
    plist = ", ".join(f"parameter {k} = {v}" for k, v in params.items())
    decl, conn_dut, conn_ref = [], [], []
    for name, (direction, width) in ports.items():
        if direction == "input":
            decl.append(f"  input wire {width} {name}")
            conn_dut.append(f".{name}({name})")
            if name in ref_own:
                decl.append(f"  input wire {width} ref_in_{name}")
                conn_ref.append(f".{name}(ref_in_{name})")
            else:
                conn_ref.append(f".{name}({name})")
        elif direction == "output":
            decl += [f"  output wire {width} dut_{name}", f"  output wire {width} ref_{name}"]
            conn_dut.append(f".{name}(dut_{name})")
            conn_ref.append(f".{name}(ref_{name})")
        else:
            raise ValueError(f"inout port {name} is not supported")
    pov = f" #({', '.join(f'.{k}({k})' for k in params)})" if params else ""
    # Seeds may leave `default_nettype none active; the wrapper declares every net anyway.
    head = "`default_nettype wire\n" + (f"module diff_top #({plist}) (\n" if params else "module diff_top (\n")
    return (head + ",\n".join(decl) + "\n);\n"
            f"  {top}{pov} u_dut{tag} ({', '.join(conn_dut)});\n"
            f"  {top}{suffix}{pov} u_ref{tag} ({', '.join(conn_ref)});\n"
            "endmodule\n")


def diff_check(candidate_src, golden_src, cfg_dir, timeout=120, visible=False):
    """Returns {"status", "passed", "failed", "log"} like sim.run_tests.
    visible=True is agent mode's visible check: one short run with its own random
    seed, first parameter config only. The hidden check (the reward) uses the full
    settings and seeds the agent never sees."""
    cfg_dir = Path(cfg_dir)
    cfg = json.loads((cfg_dir / "diff.json").read_text())
    timeout = max(timeout, cfg.get("timeout", 0))
    top = cfg["top"]
    ports, _ = interface(golden_src)[top]
    cfg["inputs"] = [n for n, (d, _) in ports.items() if d == "input"]
    cfg["outputs"] = [n for n, (d, _) in ports.items() if d == "output"]
    cfg["inputs_rules"] = cfg.get("rules", {})
    sweep = cfg_dir / "configs.json"
    configs = json.loads(sweep.read_text())["configs"] if sweep.exists() else [{"name": "default", "params": {}}]
    if visible:
        cfg.update(runs=1, cycles=min(cfg.get("cycles", 2000), 1500), salt="visible")
        configs = configs[:1]

    work = Path(tempfile.mkdtemp(prefix="diff_"))
    try:
        (work / "design.v").write_text(candidate_src)
        tag = "_" + secrets.token_hex(6)       # fresh per run: the golden copy's names can't be guessed
        (work / "ref.v").write_text(rename_modules(golden_src, "__ref" + tag))
        apb = cfg.get("apb") or {}
        own = ()
        if apb.get("max_waits"):            # APB wait mode: the golden's PENABLE comes from the testbench
            n = {k: apb.get(k, k) for k in ("PSEL", "PENABLE", "PREADY")}
            problem = ("no clock" if not cfg.get("clock") else "extra_clocks are not supported" if cfg.get("extra_clocks")
                       else next((f"no port {v}" for k, v in n.items() if v not in ports), None))
            if problem:
                return result("config_error", [], [], f"APB wait mode: {problem}")
            own = (n["PENABLE"],)
        (work / "diff_top.v").write_text(wrapper(golden_src, top, "__ref" + tag, tag, own))
        (work / "diff_run.json").write_text(json.dumps(cfg))
        (work / "Makefile").write_text(MAKEFILE)
        for f in ("diff_test.py", "drivers.py"):
            shutil.copy(HERE / f, work)
        passed, logs = [], []
        for c in configs:
            args = " ".join(f"-Pdiff_top.{k}={v}" for k, v in c["params"].items())
            env = {"RTL_PARAMS": json.dumps(c["params"]), "COMPILE_ARGS": args}
            r = run_once(work, [f"SIM_BUILD=sim_build_{c['name']}"], env, timeout,
                         sources=("design.v", "ref.v", "diff_top.v"))
            logs.append(f"===== diff config {c['name']} {c['params']}: {r['status']}\n{r['log']}")
            if r["status"] != "pass":
                return result(r["status"], passed + [f"{c['name']}:{t}" for t in r["passed"]],
                              [f"{c['name']}:{t}" for t in r["failed"]], "\n".join(logs))
            passed += [f"{c['name']}:{t}" for t in r["passed"]]
        return result("pass", passed, [], "\n".join(logs))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def first_mismatch(log):
    """The first 'run R cycle C: output O = X, expected Y; inputs {...}' message."""
    import re
    m = re.search(r"Mismatch: (run \d+ cycle \d+: output .*)", log)
    return m.group(1).strip() if m else ""


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    r = diff_check(Path(sys.argv[1]).read_text(), Path(sys.argv[2]).read_text(), sys.argv[3])
    print(json.dumps({k: v for k, v in r.items() if k != "log"}))
    if r["status"] != "pass":
        print(first_mismatch(r["log"]) or r["log"][-1500:], file=sys.stderr)
