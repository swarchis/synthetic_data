"""Compare an independently written cycle model of a seed with its golden RTL, on the hidden checker's stimulus.

    python3 experiments/spec_style/model_check.py <seed> <model.py> [--runs N] [--cycles N] [--salt S]
        [--trace RUN:FROM:TO] [--json out.json]

Run it in the rtl-env container, without network (the model is agent-written code):

    docker run --rm --network none -v "$(pwd)":/work -w /work rtl-env \
        python3 experiments/spec_style/model_check.py ef_gpio8 experiments/spec_style/models/ef_gpio8_r1.py

The model file defines class Model with eval(inp) and edge(inp) (experiments/spec_style/MODEL_INTERFACE.md).
Stimulus: the seed's diff.json drivers, phases, resets and random seeds, exactly as the hidden checker uses them
(at default parameters); --runs/--cycles change the amount and --salt gives fresh random stimulus. Compared: every
output the hidden checker compares, in every cycle it compares it, where the RTL value is defined. An output the
model reports as None ("unknown") is counted separately, not compared.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from grade import interface  # noqa: E402

MAKEFILE = """SIM ?= icarus
TOPLEVEL_LANG = verilog
VERILOG_SOURCES = {src}
COCOTB_TOPLEVEL = {top}
COCOTB_TEST_MODULES = model_test
include $(shell cocotb-config --makefiles)/Makefile.sim
"""


def check(seed, model_path, runs=None, cycles=None, salt=None, trace=None, timeout=3600):
    seed_dir = ROOT / "designs" / seed
    cfg = json.loads((seed_dir / "diff.json").read_text())
    if cfg.get("extra_clocks"):
        raise SystemExit("extra_clocks are not supported by the model check")
    srcs = sorted(seed_dir.glob("*.v"))
    if len(srcs) != 1:
        raise SystemExit(f"expected one .v file in {seed_dir}, found {len(srcs)}")
    src = srcs[0].read_text()
    top = cfg["top"]
    ports, _ = interface(src)[top]
    cfg["inputs"] = [n for n, (d, _) in ports.items() if d == "input"]
    cfg["outputs"] = [n for n, (d, _) in ports.items() if d == "output"]
    cfg["inputs_rules"] = cfg.get("rules", {})
    sweep = seed_dir / "configs.json"          # parameter sweep: use the config with the default parameters, so the
    if sweep.exists():                         # random stimulus is the hidden checker's for that config
        defaults = {k: str(v) for k, v in interface(src)[top][1].items()}
        match = [c for c in json.loads(sweep.read_text())["configs"]
                 if {k: str(v) for k, v in c["params"].items()} == {k: defaults[k] for k in c["params"]}]
        if not match:
            raise SystemExit("no config in configs.json has the default parameters")
        cfg["params"] = match[0]["params"]
    if runs:
        cfg["runs"] = runs
    if cycles:
        cfg["cycles"] = cycles
    if salt:
        cfg["salt"] = salt
    if trace:
        r, a, b = (int(x) for x in trace.split(":"))
        cfg["trace"] = {"run": r, "from": a, "to": b}
    work = Path(tempfile.mkdtemp(prefix="modelchk_"))
    try:
        (work / "design.v").write_text(src)
        (work / "model_run.json").write_text(json.dumps(cfg))
        (work / "Makefile").write_text(MAKEFILE.format(src=work / "design.v", top=top))
        shutil.copy(ROOT / "scripts" / "drivers.py", work)
        shutil.copy(HERE / "model_test.py", work)
        shutil.copy(model_path, work / "reader_model.py")
        env = dict(os.environ, MODEL_FILE=str(work / "reader_model.py"))
        try:
            p = subprocess.run(["make"], cwd=work, env=env, capture_output=True, text=True, timeout=timeout)
            log = p.stdout + p.stderr
        except subprocess.TimeoutExpired:
            log = "TIMEOUT"
        res_file = work / "model_result.json"
        res = json.loads(res_file.read_text()) if res_file.exists() else {"error": "no result", "cycles": 0}
        res["seed"], res["model"] = seed, str(model_path)
        res["runs_planned"], res["cycles_per_run"] = cfg.get("runs", 3), cfg.get("cycles", 2000)
        if res.get("error") or res.get("runs_done", 0) < res["runs_planned"]:
            res["log_tail"] = log[-4000:]
        return res
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("seed")
    ap.add_argument("model")
    ap.add_argument("--runs", type=int)
    ap.add_argument("--cycles", type=int)
    ap.add_argument("--salt")
    ap.add_argument("--trace", help="RUN:FROM:TO, dump inputs/RTL/model outputs for those cycles")
    ap.add_argument("--json", help="write the full result here")
    a = ap.parse_args()
    res = check(a.seed, a.model, a.runs, a.cycles, a.salt, a.trace)
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=1))
    print(f"{a.seed} {a.model}: {res['cycles']} cycles, {res.get('runs_done', 0)}/{res['runs_planned']} runs, "
          f"{res.get('compared', 0)} values compared, {res.get('mismatches', 0)} mismatches "
          f"{res.get('by_output', {})}, model-unknown {res.get('unknown', {})}")
    for line in res.get("first", [])[:12]:
        print("  " + line)
    if res.get("error"):
        print(res["error"])
    if res.get("log_tail"):
        print(res["log_tail"][-2000:])
    if res.get("trace"):
        for c in res["trace"]:
            print(json.dumps(c))
    sys.exit(0 if res.get("mismatches", 1) == 0 and not res.get("error") and
             res.get("runs_done", 0) == res["runs_planned"] else 1)


if __name__ == "__main__":
    main()
