#!/usr/bin/env python3
"""Synthesize and place-and-route one design version under the grader's flow, over several seeds.
Runs inside the rtl-env-eda container.

    python3 flow.py --design /work/designs/<seed> --out <dir> [--rtl a.v b.v ...] [--seeds 1,2,3] [--mhz 100]
                    [--jobs 8] [--repeat 1]

--design gives the golden folder: the IO ring, pin file and clock come from its interface. --rtl defaults to the
golden's own .v files (a candidate passes its files here). --repeat N runs every seed N times (determinism
check: run k writes r_<seed>_<k>.json). Writes <out>/summary.json with resource counts (Yosys stat and nextpnr
utilization), achieved Fmax per seed, the critical path's cells, and the time of every stage.
"""

import argparse
import json
import shutil
import statistics
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run(cmd, cwd, log=None, timeout=None):
    t0 = time.time()
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        text = lambda b: b.decode(errors="replace") if isinstance(b, bytes) else (b or "")
        r = subprocess.CompletedProcess(cmd, 124, text(e.stdout), f"{text(e.stderr)}\ntimed out after {timeout} s")
    if log:
        (Path(cwd) / log).write_text(r.stdout + r.stderr)
    return r.returncode, round(time.time() - t0, 2), r


def synth(out, rtl, timeout=None):
    files = " ".join(rtl)
    script = (f"read_verilog -noautowire grader/io_wrap.v {files}; hierarchy -check -top io_wrap; "
              "synth_ice40 -top io_wrap -json g.json; select -assert-none t:SB_PLL40*; tee -q -o stat.json stat -json")
    rc, secs, r = run(["yosys", "-q", "-l", "synth.log", "-p", script], out, timeout=timeout)
    if rc:
        raise SystemExit(f"yosys failed (rc {rc}): {(r.stdout + r.stderr)[-1500:]}")
    return secs


def pnr(out, seed, tag, timeout=None):
    cmd = ["nextpnr-ice40", "--hx8k", "--package", "ct256", "--json", "g.json", "--pcf", "grader/io_wrap.pcf",
           "--pre-pack", "grader/clocks.py", "--seed", str(seed), "--placer", "heap", "--router", "router1",
           "--timing-allow-fail", "--report", f"r_{tag}.json", "-q", "-l", f"pnr_{tag}.log"]
    rc, secs, r = run(cmd, out, timeout=timeout)
    if rc:
        raise SystemExit(f"nextpnr seed {seed} failed (rc {rc}): {(r.stdout + r.stderr)[-1500:]}")
    rep = json.loads((Path(out) / f"r_{tag}.json").read_text())
    (clk, fm), = rep["fmax"].items()
    cp = rep["critical_paths"][0]["path"] if rep["critical_paths"] else []
    return {"seed": seed, "tag": tag, "seconds": secs, "fmax": fm["achieved"], "constraint": fm["constraint"],
            "clock": clk, "lc": rep["utilization"]["ICESTORM_LC"]["used"],
            "critical_start": cp[0]["from"]["cell"] if cp else None,
            "critical_end": cp[-1]["to"]["cell"] if cp else None,
            "critical_steps": len(cp)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--design", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--rtl", nargs="*")
    ap.add_argument("--seeds", default="1,2,3")
    ap.add_argument("--mhz", type=float, default=100)
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--repeat", type=int, default=1)
    args = ap.parse_args()
    design, out = Path(args.design), Path(args.out)
    if out.exists():
        shutil.rmtree(out)
    (out / "grader").mkdir(parents=True)
    (out / "rtl").mkdir()
    rtl = [Path(p) for p in (args.rtl or sorted(str(p) for p in design.glob("*.v")))]
    for p in rtl:
        shutil.copy(p, out / "rtl" / p.name)
    rc, wrap_s, r = run(["python3", str(HERE / "make_io_wrap.py"), str(design), str(out / "grader")], out)
    if rc:
        raise SystemExit(r.stdout + r.stderr)
    clock = json.loads((design / "diff.json").read_text())["clock"]["name"]
    (out / "grader" / "clocks.py").write_text((HERE / "clocks_template.py").read_text()
                                               .replace("{clock}", clock).replace("{mhz}", f"{args.mhz:g}"))
    synth_s = synth(out, [f"rtl/{p.name}" for p in rtl])
    stat = json.loads((out / "stat.json").read_text())["design"]["num_cells_by_type"]
    rc, clk_s, r = run(["python3", str(HERE / "check_clocks.py"), "g.json", clock], out)
    clocks = json.loads(r.stdout)
    seeds = [int(s) for s in args.seeds.split(",")]
    jobs = [(s, f"{s}" if args.repeat == 1 else f"{s}_{k}") for s in seeds for k in range(args.repeat)]
    t0 = time.time()
    with ThreadPoolExecutor(args.jobs) as pool:
        runs = list(pool.map(lambda j: pnr(out, *j), jobs))
    wall = round(time.time() - t0, 1)
    fm = [r["fmax"] for r in runs]
    summary = {
        "design": design.name, "rtl": [p.name for p in rtl], "mhz_constraint": args.mhz,
        "luts": stat.get("SB_LUT4", 0), "carries": stat.get("SB_CARRY", 0),
        "ffs": sum(v for k, v in stat.items() if k.startswith("SB_DFF")),
        "rams": sum(v for k, v in stat.items() if k.startswith("SB_RAM40")), "lc_used": runs[0]["lc"],
        "lc_available": 7680, "clock_check": clocks,
        "seconds": {"io_wrap": wrap_s, "synth": synth_s, "clock_check": clk_s,
                    "pnr_each": sorted(r["seconds"] for r in runs), "pnr_wall": wall, "pnr_jobs": args.jobs},
        "fmax": {"median": statistics.median(fm), "min": min(fm), "max": max(fm),
                 "spread_pct": round(100 * (max(fm) - min(fm)) / statistics.median(fm), 2)},
        "runs": runs,
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps({k: summary[k] for k in ("design", "luts", "ffs", "carries", "rams", "lc_used", "fmax",
                                              "seconds")}, indent=None))


if __name__ == "__main__":
    main()
