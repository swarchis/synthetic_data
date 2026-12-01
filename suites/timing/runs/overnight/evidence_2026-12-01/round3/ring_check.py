"""Inside rtl-env-eda. Is the logic the timing stage places and routes equivalent to the golden on a check config?

    python3 ring_check.py <task.json> <golden dir> <candidate .v> <label> <check kind, e.g. scenario:len_8192_read>

Synthesizes the candidate inside the grader's IO ring exactly as flow.synth does (io_wrap.v from make_io_wrap.py,
read_verilog -noautowire, hierarchy -top io_wrap, synth_ice40 -top io_wrap), writes that netlist as Verilog, and
runs diffcheck.diff_check of it against io_wrap.v + the golden RTL (same ring on both sides, so the same latency),
with the check config built as grade_timing.py stage_function builds it, top = io_wrap.
"""
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, "/scripts")
from diffcheck import diff_check, first_mismatch

task_p, golden, cand, label, kind = sys.argv[1:6]
task, golden, cand = json.loads(Path(task_p).read_text()), Path(golden), Path(cand)
files, top = task["files"], task["top"]
fn = task["function"]
tmo = {"synth": 600, "sim": 1800, **task.get("timeouts", {})}
salts = fn.get("salts") or [fn["salt"]]
base = json.loads((golden / "diff.json").read_text())

if kind.startswith("scenario:"):
    sc = next(s for s in fn["scenarios"] if s["name"] == kind.split(":", 1)[1])
    c = json.loads(json.dumps(base))
    for k, v in sc.items():
        if k == "name":
            continue
        c[k] = {**c.get(k, {}), **v} if isinstance(v, dict) and isinstance(c.get(k), dict) else v
    c["salt"] = salts[0] + "-" + sc["name"]
    c["timeout"] = max(c.get("timeout", 0), tmo["sim"]) * max(1, c.get("cycles", 2000) // max(1, base.get("cycles", 2000)))
elif kind == "long":
    lg = fn.get("long", {"runs": 2, "cycles_factor": 8})
    c = {**base, "salt": salts[0] + "-long", "runs": lg["runs"], "cycles": base.get("cycles", 2000) * lg["cycles_factor"]}
    c["timeout"] = max(base.get("timeout", 0), tmo["sim"]) * lg["cycles_factor"]
else:                                   # saltN
    c = {**base, "salt": salts[int(kind[4:])], "runs": base.get("runs", 8), "cycles": base.get("cycles", 2000)}
c["top"] = "io_wrap"
cfg = Path(tempfile.mkdtemp(prefix="rcfg_"))
(cfg / "diff.json").write_text(json.dumps(c))

work = Path(tempfile.mkdtemp(prefix="ring_"))
(work / "grader").mkdir()
(work / "rtl").mkdir()
shutil.copy(cand, work / "rtl" / files[0])
r = subprocess.run(["python3", "/grader/make_io_wrap.py", str(golden), str(work / "grader")], cwd=work,
                   capture_output=True, text=True)
assert r.returncode == 0, r.stdout + r.stderr
script = (f"read_verilog -noautowire grader/io_wrap.v rtl/{files[0]}; hierarchy -check -top io_wrap; "
          "synth_ice40 -top io_wrap -json g.json; write_verilog -noattr ring.v")
t0 = time.time()
r = subprocess.run(["yosys", "-q", "-l", "synth.log", "-p", script], cwd=work, capture_output=True, text=True)
assert r.returncode == 0, (r.stdout + r.stderr)[-800:]
ring_netlist = (work / "ring.v").read_text() + "\n" + Path("/opt/oss-cad-suite/share/yosys/ice40/cells_sim.v").read_text()
ring_golden = (work / "grader" / "io_wrap.v").read_text() + "\n" + (golden / files[0]).read_text()
res = diff_check(ring_netlist, ring_golden, cfg, timeout=tmo["sim"] * 2)
print(json.dumps({"label": label, "check": "ring:" + kind, "status": res["status"], "passed": len(res["passed"]),
                  "secs": round(time.time() - t0, 1),
                  "first_mismatch": None if res["status"] == "pass" else (first_mismatch(res["log"]) or res["log"][-800:])}),
      flush=True)
