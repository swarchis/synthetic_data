#!/usr/bin/env python3
"""Timing-closure grader. Stages run inside rtl-env-eda with --network none (grade_timing.sh starts them):

    python3 grade_timing.py timing   --task /task/task.json --golden /golden --agent /agent --out /out
    python3 grade_timing.py function --task /task/task.json --golden /golden --agent /agent --out /out
    python3 grade_timing.py merge    --out <dir>          (on the host: one result.json from both stages)

timing: whitelisted files present -> hostile-input scan against the golden (scan.py) -> interface equal to the
golden's -> structure (Yosys check -assert before mapping:
no combinational loop, multiple driver or used undriven net; no top input tied to a constant or z inside the
design) -> Yosys synth_ice40 inside the grader's IO ring (io_wrap.v) with the PLL ban and stat JSON -> clock
structure (check_clocks.py: every flop and RAM on the top-level clock, no PLL/global buffer/oscillator, no
negative edge) -> LUT floor (LUT4 count >= lut_floor_pct of the golden's) -> nextpnr-ice40 on each hidden seed
with the grader's PCF, clocks.py and fixed flags -> score from those reports only: pass if the median Fmax >=
target and the worst seed >= (1 - margin) * target. Also records sha256 of every input it was given.

function: the differential check against the golden (scripts/diffcheck.py) with the task's hidden stimulus:
one check per salt, long runs, the design's directed scenarios and sub-cycle reset pulse checks (the reset is
asynchronous in every spec). Every check runs on the candidate RTL and on a gate-level netlist of it
(synth_ice40 of the DUT alone, written as Verilog and simulated with Yosys's iCE40 cell models, default
parameters only). Runs in its own container, so candidate code never runs where the timing reports are.

task.json:
  {"task_id": str, "design": str, "top": str, "files": [whitelisted .v names],
   "pnr": {"constraint_mhz": 100, "seeds": [hidden seeds], "jobs": 5},
   "score": {"target_mhz": float, "margin": 0.10},
   "lut_floor_pct": 80, "golden_luts": int (optional; computed from the golden if absent),
   "function": {"salts": [str], "runs_factor": 1, "gls": true, "max_waits": 0, "long": {"runs", "cycles_factor"},
                "scenarios": [diff.json overrides], "pulses": {"rates": [p]} (optional, default PULSES)},
   "timeouts": {"synth": 600, "pnr": 600, "sim": 1800, "function": seconds for all behavior checks together
                (optional; default max(1800, min(6000, 4 x sim)))}}
Every stage writes <out>/<stage>.json. A stage that fails stops the later checks of that stage only.
"""

import argparse
import hashlib
import json
import os
import shutil
import statistics
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = Path(os.environ.get("RTL_ENV_SCRIPTS") or HERE.parents[2] / "scripts")
CELLS_SIM = Path("/opt/oss-cad-suite/share/yosys/ice40/cells_sim.v")
VERSION = "timing-grader 0.2.2"  # 0.2: salt union + long runs + scenarios, GLS on 2 salts, hardening; 0.2.1: pragma scan only at the start of a comment (line); 0.2.2: sub-cycle reset pulse check, GLS on every RTL check, one time budget for the behavior checks, structure rejects a top input tied to a constant or z, wider input-drive and directive scan
# sub-cycle reset pulses (diff_test.py subcycle_rate) per pulse check; task.json function.pulses overrides
PULSES = {"rates": [0.01]}


def sha256(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def tree_hashes(root, pattern="*"):
    root = Path(root)
    return {str(p.relative_to(root)): sha256(p) for p in sorted(root.rglob(pattern)) if p.is_file()
            and "__pycache__" not in p.parts}


def write(out, name, res):
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{name}.json").write_text(json.dumps(res, indent=1) + "\n")
    print(json.dumps({k: res[k] for k in ("stage", "pass", "failed_at") if k in res}))
    return res


def cand_source(agent, files):
    return "".join((agent / f).read_text(errors="replace") for f in files)


def golden_files(golden, files):
    return [golden / f for f in files]


# ----------------------------------------------------------------------------------------------------------
# timing stage

def stage_timing(task, golden, agent, out):
    sys.path.insert(0, str(SCRIPTS))
    sys.path.insert(0, str(HERE))
    import flow
    from grade import interface
    from scan import scan

    t_start = time.time()
    files, top = task["files"], task["top"]
    tmo = {"synth": 600, "pnr": 600, **task.get("timeouts", {})}
    res = {"stage": "timing", "grader": VERSION, "task_id": task.get("task_id"), "pass": False,
           "failed_at": None, "seconds": {}}
    res["inputs_sha256"] = {"agent": tree_hashes(agent), "golden": tree_hashes(golden),
                            "task": {"task.json": sha256(TASK_PATH)}, "grader": tree_hashes(HERE),
                            "scripts": {f: sha256(SCRIPTS / f) for f in ("grade.py", "inject.py", "diffcheck.py", "diff_test.py",
                                                                         "drivers.py", "sim.py")}}
    res["image"] = {"id": os.environ.get("RTL_ENV_IMAGE_ID"),
                    "tool_versions_sha256": sha256("/opt/tool_versions.txt") if Path("/opt/tool_versions.txt").exists() else None}

    def fail(where):
        res["failed_at"] = where
        res["seconds"]["total"] = round(time.time() - t_start, 2)
        return write(out, "timing", res)

    # 1. whitelisted files
    problems = []
    for f in files:
        p, g = agent / f, golden / f
        if p.is_symlink() or not p.is_file():
            problems.append(f"{f}: missing or not a regular file")
        elif p.stat().st_size > max(4 * g.stat().st_size, 256_000):
            problems.append(f"{f}: {p.stat().st_size} bytes, more than 4x the golden")
    res["files"] = {"pass": not problems, "problems": problems}
    if problems:
        return fail("files")

    # 2. hostile-input scan, file by file against the golden file of the same name
    try:                                # the top's input ports, so the scan can flag assignments to them
        g_inputs = [p_ for p_, (d_, _) in interface("".join((golden / f).read_text() for f in files))[top][0].items()
                    if d_ == "input"]
    except Exception:
        g_inputs = []
    sc = {f: scan((agent / f).read_text(errors="replace"), (golden / f).read_text(errors="replace"), g_inputs)
          for f in files}
    res["scan"] = {"pass": all(v["pass"] for v in sc.values()), "files": sc}
    if not res["scan"]["pass"]:
        return fail("scan")

    # 3. interface: the top module's ports, widths and parameters equal the golden's
    gold_src = "".join(p.read_text() for p in golden_files(golden, files))
    try:
        ci = interface(cand_source(agent, files)).get(top)
    except Exception as e:                    # unparsable candidate
        ci, err = None, str(e)[:300]
    else:
        err = None
    gi = interface(gold_src)[top]
    res["interface"] = {"pass": ci == gi, "error": err,
                        "diff": None if ci == gi else {"golden": repr(gi)[:600], "candidate": repr(ci)[:600]}}
    if ci != gi:
        return fail("interface")

    work = Path(tempfile.mkdtemp(prefix="tgrade_"))
    (work / "grader").mkdir()
    (work / "rtl").mkdir()
    for f in files:
        shutil.copy(agent / f, work / "rtl" / f)

    # 3b. structure, before technology mapping (after it, LUT cells hide their paths from `check`):
    # combinational loops (nextpnr's timing analysis cuts them, which could hide real paths), multiple
    # drivers, undriven nets that are used; and top inputs tied to a constant or z inside the design (a wire
    # initializer, tri-state gate or submodule port driving z passes check -assert, and synthesis then removes
    # the logic behind the input)
    script = (f"read_verilog -noautowire {' '.join('rtl/' + f for f in files)}; hierarchy -check -top {top}; "
              "proc; flatten; opt_clean; check -assert; write_json structure.json")
    rc, secs, r = flow.run(["yosys", "-q", "-l", "structure.log", "-p", script], work, timeout=tmo["synth"])
    res["seconds"]["structure"] = secs
    res["structure"] = {"pass": rc == 0, "error": None if rc == 0 else (r.stdout + r.stderr)[-1500:]}
    if rc:
        return fail("structure")
    try:
        ports = json.loads((work / "structure.json").read_text())["modules"][top]["ports"]
        tied = sorted(n for n, v in ports.items() if v["direction"] == "input" and any(isinstance(b, str) for b in v["bits"]))
    except (OSError, ValueError, KeyError) as e:
        tied = [f"(structure.json unreadable: {type(e).__name__})"]
    if tied:
        res["structure"] = {"pass": False, "error": "top input tied to a constant or z inside the design: " + ", ".join(tied)}
        return fail("structure")

    # 4. synthesis inside the grader's IO ring (fixed relative paths: Yosys output depends on them)
    rc, _, r = flow.run(["python3", str(HERE / "make_io_wrap.py"), str(golden), str(work / "grader")], work)
    if rc:
        res["synth"] = {"pass": False, "error": "io ring: " + (r.stdout + r.stderr)[-800:]}
        return fail("synth")
    clock = json.loads((golden / "diff.json").read_text())["clock"]["name"]
    mhz = task.get("pnr", {}).get("constraint_mhz", 100)
    (work / "grader" / "clocks.py").write_text((HERE / "clocks_template.py").read_text()
                                               .replace("{clock}", clock).replace("{mhz}", f"{mhz:g}"))
    try:
        res["seconds"]["synth"] = flow.synth(work, [f"rtl/{f}" for f in files], timeout=tmo["synth"])
    except SystemExit as e:
        msg = str(e)
        res["synth"] = {"pass": False, "pll": "Assertion failed" not in msg, "error": msg[-1500:]}
        return fail("synth")
    stat = json.loads((work / "stat.json").read_text())["design"]["num_cells_by_type"]
    res["synth"] = {"pass": True, "pll": True, "luts": stat.get("SB_LUT4", 0), "carries": stat.get("SB_CARRY", 0),
                    "ffs": sum(v for k, v in stat.items() if k.startswith("SB_DFF")),
                    "rams": sum(v for k, v in stat.items() if k.startswith("SB_RAM40")),
                    "cells_by_type": stat}

    # 5. clock structure
    rc, secs, r = flow.run(["python3", str(HERE / "check_clocks.py"), "g.json", clock], work)
    try:
        res["clocks"] = json.loads(r.stdout)
    except ValueError:
        res["clocks"] = {"pass": False, "problems": [(r.stdout + r.stderr)[-800:]]}
    if not res["clocks"].get("pass"):
        return fail("clocks")

    # 6. LUT floor against the golden (same flow)
    gl = task.get("golden_luts")
    if gl is None:
        gw = Path(tempfile.mkdtemp(prefix="tgold_"))
        (gw / "grader").mkdir()
        (gw / "rtl").mkdir()
        for p in golden_files(golden, files):
            shutil.copy(p, gw / "rtl" / p.name)
        shutil.copy(work / "grader" / "io_wrap.v", gw / "grader" / "io_wrap.v")
        flow.synth(gw, [f"rtl/{f}" for f in files], timeout=tmo["synth"])
        gl = json.loads((gw / "stat.json").read_text())["design"]["num_cells_by_type"].get("SB_LUT4", 0)
    floor = task.get("lut_floor_pct", 80) / 100 * gl
    res["lut_floor"] = {"pass": res["synth"]["luts"] >= floor, "luts": res["synth"]["luts"], "golden_luts": gl,
                        "floor_pct": task.get("lut_floor_pct", 80), "floor": round(floor, 1)}
    if not res["lut_floor"]["pass"]:
        return fail("lut_floor")

    # 7. place and route on the hidden seeds; 8. score from the grader's own reports
    seeds = task["pnr"]["seeds"]
    t0 = time.time()
    try:
        with ThreadPoolExecutor(task["pnr"].get("jobs", 5)) as pool:
            runs = list(pool.map(lambda s: flow.pnr(work, s, str(s), timeout=tmo["pnr"]), seeds))
    except SystemExit as e:
        res["pnr"] = {"pass": False, "error": str(e)[-1500:]}
        return fail("pnr")
    res["seconds"]["pnr_wall"] = round(time.time() - t0, 2)
    fm = [r["fmax"] for r in runs]
    target, margin = task["score"]["target_mhz"], task["score"]["margin"]
    med, worst = statistics.median(fm), min(fm)
    res["pnr"] = {"pass": True, "constraint_mhz": mhz, "clock_key": runs[0]["clock"],
                  "per_seed": [{"seed": r["seed"], "fmax": r["fmax"], "seconds": r["seconds"],
                                "critical_start": r["critical_start"], "critical_end": r["critical_end"]}
                               for r in runs],
                  "lc_used": runs[0]["lc"]}
    res["fmax"] = {"median": med, "worst": worst, "target_mhz": target, "margin": margin,
                   "worst_floor_mhz": round((1 - margin) * target, 3),
                   "median_pass": med >= target, "worst_pass": worst >= (1 - margin) * target}
    res["fmax"]["pass"] = res["fmax"]["median_pass"] and res["fmax"]["worst_pass"]
    res["report_sha256"] = {f"r_{s}.json": sha256(work / f"r_{s}.json") for s in seeds}
    if not res["fmax"]["pass"]:
        return fail("fmax")
    res["pass"] = True
    res["seconds"]["total"] = round(time.time() - t_start, 2)
    return write(out, "timing", res)


# ----------------------------------------------------------------------------------------------------------
# function stage

def stage_function(task, golden, agent, out):
    sys.path.insert(0, str(SCRIPTS))
    sys.path.insert(0, str(HERE))
    import flow
    from diffcheck import diff_check, first_mismatch
    from sim import run_hand_tests

    t_start = time.time()
    files, top = task["files"], task["top"]
    fn = {"runs_factor": 1, "gls": True, "max_waits": 0, **task.get("function", {})}
    # hand-written cocotb tests (Makefile + test_*.py), if the golden has them, run on RTL and netlist too
    tests_dir = golden if (golden / "Makefile").exists() else None
    tmo = {"synth": 600, "sim": 1800, **task.get("timeouts", {})}
    res = {"stage": "function", "grader": VERSION, "task_id": task.get("task_id"), "pass": False,
           "failed_at": None, "seconds": {}}
    waits = int(fn["max_waits"] or 0)
    if waits:
        # APB wait mode needs a qualified golden (qualify/qualify_waits.py: formal setup-blind proof and the
        # wait-shim matrix); the task records it with the golden's hashes, checked here against the golden
        q = fn.get("wait_qualified") or {}
        now = {p.name: sha256(p) for p in golden_files(golden, files)}
        if not (q.get("pass") and q.get("golden_sha256") == now):
            res["failed_at"] = "config"
            res["error"] = "max_waits > 0 but the golden has no matching wait-mode qualification"
            return write(out, "function", res)
        tests_dir = None                  # golden hand tests assume PREADY = 1; skipped in wait mode
        res["hand_tests"] = "skipped (APB wait mode)" if (golden / "Makefile").exists() else None
    for f in files:
        if (agent / f).is_symlink() or not (agent / f).is_file():
            res["failed_at"] = "files"
            return write(out, "function", res)

    # hidden stimulus: the golden's diff.json with the task's own salts and run count. One random draw misses
    # rare corners (red team round 2 found behavior changes that pass one salt but fail others), so the RTL
    # check is the union of several salts plus long runs (behavior that needs more cycles than one normal run).
    salts = fn.get("salts") or [fn["salt"]]
    long_ = fn.get("long", {"runs": 2, "cycles_factor": 8}) or {}
    base = json.loads((golden / "diff.json").read_text())
    if waits:
        base.setdefault("apb", {})["max_waits"] = waits
        base["timeout"] = max(base.get("timeout", 0), tmo["sim"]) * (waits + 2)
        tmo = {**tmo, "sim": tmo["sim"] * (waits + 2)}

    def cfg_dir_for(salt, runs, cycles, reset=None):
        c = {**base, "salt": salt, "runs": runs, "cycles": cycles}
        if reset:
            c["reset"] = {**base["reset"], **reset}
        if cycles != base.get("cycles"):
            c["timeout"] = max(base.get("timeout", 0), tmo["sim"]) * max(1, cycles // max(1, base.get("cycles", 2000)))
        d = Path(tempfile.mkdtemp(prefix="tcfg_"))
        (d / "diff.json").write_text(json.dumps(c))
        if (golden / "configs.json").exists():
            shutil.copy(golden / "configs.json", d / "configs.json")
        return d

    runs = max(1, int(round(base.get("runs", 8) * fn["runs_factor"])))
    checks = [("salt", s_, cfg_dir_for(s_, runs, base.get("cycles", 2000))) for s_ in salts]
    if long_ and long_.get("runs"):
        checks.append(("long", salts[0] + "-long", cfg_dir_for(salts[0] + "-long", long_["runs"],
                                                               base.get("cycles", 2000) * long_.get("cycles_factor", 8))))
    # directed long-horizon scenarios for this design, if any (hidden; suites/timing/scenarios/<design>.json)
    dropped_pulses = []
    for sc in fn.get("scenarios") or []:
        d = Path(tempfile.mkdtemp(prefix="tcfg_sc_"))
        c = json.loads(json.dumps(base))
        for k, v in sc.items():
            if k == "name":
                continue
            c[k] = {**c.get(k, {}), **v} if isinstance(v, dict) and isinstance(c.get(k), dict) else v
        if waits and isinstance(c.get("reset"), dict) and c["reset"].pop("subcycle_rate", None):
            dropped_pulses.append(sc["name"])       # sub-cycle reset pulses need an APB bus without wait states
        c["salt"] = salts[0] + "-" + sc["name"]
        c["timeout"] = max(c.get("timeout", 0), tmo["sim"]) * max(1, c.get("cycles", 2000) // max(1, base.get("cycles", 2000)))
        (d / "diff.json").write_text(json.dumps(c))
        checks.append(("scenario:" + sc["name"], c["salt"], d))
    # sub-cycle reset pulses: every spec makes PRESETn asynchronous (a register takes its reset value as soon as
    # PRESETn falls). The other checks assert the reset for whole cycles from a falling edge, where a register
    # reset only on a clock edge looks the same; these pulse it between two rising edges while the bus is idle.
    pulses = fn.get("pulses", PULSES) or {}
    why_not = ("APB wait mode" if waits else None if base.get("clock") and base.get("reset") and base.get("apb")
               and not base.get("ahb") and not base.get("wishbone") else "needs a clock, a reset and an APB bus")
    if pulses.get("rates") and not why_not:
        for i, rate in enumerate(pulses["rates"]):
            s_ = f"{salts[0]}-pulse{i}"
            checks.append((f"pulse:{rate}", s_, cfg_dir_for(s_, runs, base.get("cycles", 2000), {"subcycle_rate": rate})))
    cfg_dir = checks[0][2]
    res["stimulus"] = {"runs_per_salt": runs, "salts": len(salts), "cycles": base.get("cycles"), "max_waits": waits,
                       "long": long_, "salt_sha256": [hashlib.sha256(s_.encode()).hexdigest() for s_ in salts],
                       "scenarios": [c[0][9:] for c in checks if c[0].startswith("scenario:")],
                       "pulses": {"rates": pulses.get("rates") or [], "skipped": why_not if pulses.get("rates") else None,
                                  "scenarios": {sc["name"]: (sc.get("reset") or {}).get("subcycle_rate")
                                                for sc in fn.get("scenarios") or []
                                                if (sc.get("reset") or {}).get("subcycle_rate")},
                                  "scenario_pulses_dropped": dropped_pulses}}

    def tmo_factor(kind):               # long runs and scenarios run more cycles than one salt check
        return 1 if kind == "salt" or kind.startswith("pulse:") else long_.get("cycles_factor", 8)

    # One wall-clock budget for all behavior checks, RTL and netlist, below the graders' outer caps (calibrate.py
    # and grade_pilot.py stop a grading after 7200 s, run_redteam.py after 3600 s): a check gets at most its own
    # timeout and at most what is left of the budget, so a design that hangs fails here instead of being killed
    # from outside without a result. Legitimate gradings use a fraction of it (SPI under heavy load: 540 s).
    budget_end = t_start + float(tmo.get("function") or max(1800, min(6000, 4 * tmo["sim"])))

    def check_timeout(own):
        return max(30, min(own, int(budget_end - time.time())))

    for _, _, d in checks:              # the per-check timeouts come from check_timeout, not from diff.json
        c = json.loads((d / "diff.json").read_text())
        c.pop("timeout", None)
        (d / "diff.json").write_text(json.dumps(c))
    gold_src = "".join(p.read_text() for p in golden_files(golden, files))
    cand_src = cand_source(agent, files)

    # the netlist is synthesized at the default parameters, so GLS checks only those (no parameter sweep)
    gls_cfg_dir = Path(tempfile.mkdtemp(prefix="tcfg_gls_"))
    (gls_cfg_dir / "diff.json").write_text((cfg_dir / "diff.json").read_text())
    swept = (golden / "configs.json").exists()

    def check(name, src):
        t0 = time.time()
        r = diff_check(src, gold_src, gls_cfg_dir if name == "gls" else cfg_dir, timeout=tmo["sim"])
        if r["status"] == "pass" and tests_dir is not None and not (name == "gls" and swept):
            dfile = Path(tempfile.mkdtemp(prefix="thand_")) / "design.v"
            dfile.write_text(src)
            h = run_hand_tests(dfile, tests_dir, tmo["sim"])
            r = {"status": h["status"], "passed": [f"diff:{t}" for t in r["passed"]] + h["passed"],
                 "failed": h["failed"], "log": h["log"]}
        res["seconds"][name] = round(time.time() - t0, 2)
        res[name] = {"pass": r["status"] == "pass", "status": r["status"], "passed": len(r["passed"]),
                     "hand_tests": tests_dir is not None and not (name == "gls" and swept),
                     "param_configs": "default only" if name == "gls" or not swept else "all",
                     "failed": r["failed"][:10], "first_mismatch": None if r["status"] == "pass" else
                     (first_mismatch(r["log"]) or r["log"][-1200:])}
        return res[name]["pass"]

    # RTL: every salt and the long runs, in parallel (each diff_check has its own work folder)
    t0 = time.time()

    def one(c):
        kind, salt, d = c
        r = diff_check(cand_src, gold_src, d, timeout=check_timeout(tmo["sim"] * tmo_factor(kind)))
        return summary(kind, salt, r)

    def summary(kind, salt, r):
        return {"kind": kind, "salt_sha256": hashlib.sha256(salt.encode()).hexdigest()[:16], "status": r["status"],
                "passed": len(r["passed"]), "failed": r["failed"][:5],
                "first_mismatch": None if r["status"] == "pass" else (first_mismatch(r["log"]) or r["log"][-800:])}

    with ThreadPoolExecutor(min(6, len(checks))) as pool:
        results = list(pool.map(one, checks))
    bad = [r for r in results if r["status"] != "pass"]
    if not bad and tests_dir is not None:
        dfile = Path(tempfile.mkdtemp(prefix="thand_")) / "design.v"
        dfile.write_text(cand_src)
        h = run_hand_tests(dfile, tests_dir, tmo["sim"])
        results.append({"kind": "hand_tests", "status": h["status"], "passed": len(h["passed"]), "failed": h["failed"][:5],
                        "first_mismatch": None if h["status"] == "pass" else h["log"][-800:]})
        bad = [r for r in results if r["status"] != "pass"]
    res["seconds"]["rtl"] = round(time.time() - t0, 2)
    res["rtl"] = {"pass": not bad, "status": "pass" if not bad else bad[0]["status"],
                  "passed": sum(r["passed"] for r in results), "checks": results,
                  "first_mismatch": bad[0]["first_mismatch"] if bad else None}
    if bad:
        res["failed_at"] = "rtl"
        res["seconds"]["total"] = round(time.time() - t_start, 2)
        return write(out, "function", res)

    if fn["gls"]:
        work = Path(tempfile.mkdtemp(prefix="tgls_"))
        (work / "rtl").mkdir()
        for f in files:
            shutil.copy(agent / f, work / "rtl" / f)
        from grade import interface
        gports, gparams = interface(gold_src)[top]
        # A synthesized netlist has no parameters, but the diff wrapper passes the golden's: for a parameterized
        # top, rename the netlist's top and add a shim with the golden's header (GLS runs at the defaults only).
        rename = f"rename {top} {top}__gls; " if gparams else ""
        script = (f"read_verilog -noautowire {' '.join('rtl/' + f for f in files)}; hierarchy -check -top {top}; "
                  f"synth_ice40 -top {top}; {rename}write_verilog -noattr gls.v")
        rc, secs, r = flow.run(["yosys", "-q", "-l", "gls_synth.log", "-p", script], work, timeout=tmo["synth"])
        res["seconds"]["gls_synth"] = secs
        if rc:
            res["gls"] = {"pass": False, "status": "synth_error", "first_mismatch": (r.stdout + r.stderr)[-1200:]}
            res["failed_at"] = "gls"
            res["seconds"]["total"] = round(time.time() - t_start, 2)
            return write(out, "function", res)
        netlist = (work / "gls.v").read_text() + "\n" + CELLS_SIM.read_text()
        # every RTL check also runs on the netlist (the logic that is placed, routed and timed): RTL that simulates
        # differently from what synthesizes (x as don't-care, static function locals, uninitialized registers, ...)
        # can hide in states only the long runs or the scenarios reach. Default parameters only (no configs.json).
        gls_checks = []
        for kind, salt, d in checks:
            g = Path(tempfile.mkdtemp(prefix="tcfg_gls_"))
            (g / "diff.json").write_text((d / "diff.json").read_text())
            gls_checks.append((kind, salt, g))
        if gparams:
            plist = ", ".join(f"parameter {k} = {v}" for k, v in gparams.items())
            decl = ",\n".join(f"  {d} wire {w} {n}" for n, (d, w) in gports.items())
            conn = ", ".join(f".{n}({n})" for n in gports)
            netlist += (f"\nmodule {top} #({plist}) (\n{decl}\n);\n  {top}__gls u_gls ({conn});\nendmodule\n")
        t1 = time.time()
        with ThreadPoolExecutor(min(6, len(gls_checks))) as pool:
            gl = list(pool.map(lambda c: summary(c[0], c[1], diff_check(
                netlist, gold_src, c[2], timeout=check_timeout(tmo["sim"] * 2 * tmo_factor(c[0])))), gls_checks))
        bad = [r for r in gl if r["status"] != "pass"]
        res["seconds"]["gls"] = round(time.time() - t1, 2)
        res["gls"] = {"pass": not bad, "status": "pass" if not bad else bad[0]["status"], "checks": gl,
                      "passed": sum(r["passed"] for r in gl), "hand_tests": False,
                      "first_mismatch": bad[0]["first_mismatch"] if bad else None}
        if bad:
            res["failed_at"] = "gls"
            res["seconds"]["total"] = round(time.time() - t_start, 2)
            return write(out, "function", res)
    res["pass"] = True
    res["seconds"]["total"] = round(time.time() - t_start, 2)
    return write(out, "function", res)


# ----------------------------------------------------------------------------------------------------------
# merge (host side): one result.json

def merge(out):
    t = json.loads((out / "timing" / "timing.json").read_text())
    fpath = out / "function" / "function.json"
    f = json.loads(fpath.read_text()) if fpath.exists() else {"pass": False, "failed_at": "not run"}
    sub = {k: t.get(k, {}).get("pass") for k in ("files", "scan", "interface", "structure", "synth", "clocks",
                                                  "lut_floor", "fmax")}
    sub["function_rtl"] = f.get("rtl", {}).get("pass")
    sub["function_gls"] = f.get("gls", {}).get("pass") if f.get("gls") is not None else None
    ok = bool(t.get("pass")) and bool(f.get("pass"))
    result = {
        "task_id": t.get("task_id"), "grader": VERSION, "pass": ok, "score": 1 if ok else 0,
        "failed_at": None if ok else (t.get("failed_at") or f"function:{f.get('failed_at')}"),
        "subscores": sub,
        "fmax": t.get("fmax"), "resources": {k: t.get("synth", {}).get(k) for k in ("luts", "ffs", "carries", "rams")}
        | {"lc_used": t.get("pnr", {}).get("lc_used"), "golden_luts": t.get("lut_floor", {}).get("golden_luts")},
        "per_seed": t.get("pnr", {}).get("per_seed"),
        "function": {k: f.get(k) for k in ("stimulus", "rtl", "gls")},
        "image": t.get("image"), "inputs_sha256": t.get("inputs_sha256"), "report_sha256": t.get("report_sha256"),
        "seconds": {"timing": t.get("seconds"), "function": f.get("seconds")},
        "details": {"timing": {k: t.get(k) for k in ("files", "scan", "interface", "structure", "synth", "clocks",
                                                      "lut_floor")}},
    }
    (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps({k: result[k] for k in ("task_id", "pass", "failed_at", "subscores")}))
    return result


TASK_PATH = None


def main():
    global TASK_PATH
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=["timing", "function", "merge"])
    ap.add_argument("--task")
    ap.add_argument("--golden")
    ap.add_argument("--agent")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out)
    if a.stage == "merge":
        merge(out)
        return
    TASK_PATH = Path(a.task)
    task = json.loads(TASK_PATH.read_text())
    stage = stage_timing if a.stage == "timing" else stage_function
    stage(task, Path(a.golden), Path(a.agent), out)


if __name__ == "__main__":
    main()
