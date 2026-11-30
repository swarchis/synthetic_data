#!/usr/bin/env python3
"""Qualify a design for the diff check's APB wait mode (run on the host; starts rtl-env-eda containers).

    python3 suites/timing/qualify/qualify_waits.py <design dir> [--max-waits 2] [--jobs 6]

1. Formal: setup_blind.py proves the golden depends on PSEL/PENABLE only through PSEL & PENABLE.
2. RTL matrix in wait mode (max_waits N): golden vs golden and the keyed shim must pass; the random, over,
   early, dup, stale, statewait and xready shims (make_shims.py) must fail.
3. Gate level: the keyed shim's netlist must pass and the stale shim's netlist must fail in wait mode.
Writes suites/timing/qualify/<design>.json: every result, the golden files' sha256, and pass (all expected).
The task generator copies that record into task.json; the grader refuses max_waits > 0 without it.
"""

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
IMAGE_SIM, IMAGE_EDA = "rtl-env", "rtl-env-eda"
EXPECT = {"golden": "pass", "keyed": "pass", "random": "fail", "over": "fail", "early": "fail", "dup": "fail",
          "stale": "fail", "statewait": "fail", "xready": "fail"}


def docker(image, mounts, cmd, timeout=3600):
    args = ["docker", "run", "--rm", "--network", "none", "-e", "RTL_ENV_SCRIPTS=/scripts"]
    for host, cont, mode in mounts:
        args += ["-v", f"{host}:{cont}:{mode}"]
    r = subprocess.run(args + [image] + cmd, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr


def diffcheck(cand, golden_v, cfg_dir, work):
    rc, out, err = docker(IMAGE_EDA, [(REPO / "scripts", "/scripts", "ro"), (cand.parent, "/c", "ro"),
                                      (golden_v.parent, "/g", "ro"), (cfg_dir, "/cfg", "ro")],
                          ["python3", "/scripts/diffcheck.py", f"/c/{cand.name}", f"/g/{golden_v.name}", "/cfg"])
    line = next((l for l in out.splitlines() if l.startswith('{"status"')), None)
    j = json.loads(line) if line else {"status": "no_result"}
    mm = next((l.strip() for l in (out + err).splitlines() if "cycle" in l and "output" in l), None)
    return {"status": j.get("status"), "passed": len(j.get("passed", [])), "failed": len(j.get("failed", [])),
            "first_mismatch": None if j.get("status") == "pass" else (mm or (out + err)[-400:])}


def gls_netlist(cand, top, work):
    """synth_ice40 of a candidate (the shim around the golden) + cell models, as one Verilog file."""
    w = Path(tempfile.mkdtemp(prefix="qgls_", dir=work))
    shutil.copy(cand, w / "cand.v")
    rc, out, err = docker(IMAGE_EDA, [(w, "/w", "rw")], ["bash", "-c",
                          f"cd /w && yosys -q -p 'read_verilog -noautowire cand.v; hierarchy -check -top {top}; "
                          f"synth_ice40 -top {top}; write_verilog -noattr gls.v' && cat gls.v "
                          "/opt/oss-cad-suite/share/yosys/ice40/cells_sim.v > gls_full.v"])
    return (w / "gls_full.v") if rc == 0 else None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("design")
    ap.add_argument("--max-waits", type=int, default=2)
    ap.add_argument("--jobs", type=int, default=6)
    a = ap.parse_args()
    design = Path(a.design).resolve()
    top = json.loads((design / "meta.json").read_text())["top"]
    gfiles = sorted(design.glob("*.v"))
    assert len(gfiles) == 1, "one golden .v file expected"
    golden_v = gfiles[0]
    work = Path(tempfile.mkdtemp(prefix=f"qualify_{design.name}_"))
    t0 = time.time()
    rec = {"design": design.name, "max_waits": a.max_waits,
           "golden_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in gfiles}}

    # 1. formal setup-blind proof
    rc, out, err = docker(IMAGE_EDA, [(REPO / "scripts", "/scripts", "ro"), (HERE, "/q", "ro"), (design, "/design", "ro"),
                                      (work, "/w", "rw")], ["python3", "/q/setup_blind.py", "/design", "/w/blind"])
    rec["setup_blind"] = json.loads(out.strip().splitlines()[-1]) if out.strip() else {"setup_blind": False,
                                                                                         "detail": err[-500:]}

    # 2. RTL matrix in wait mode
    shims = work / "shims"
    subprocess.run(["python3", str(HERE / "make_shims.py"), str(design), str(shims), "--max-waits",
                    str(a.max_waits)], check=True, capture_output=True, env={"RTL_ENV_SCRIPTS": str(REPO / "scripts"),
                                                                             "PATH": "/usr/bin:/bin:/usr/local/bin"})
    cfg = json.loads((design / "diff.json").read_text())
    cfg.setdefault("apb", {})["max_waits"] = a.max_waits
    cfg["timeout"] = max(cfg.get("timeout", 0), 1800)
    cfg_dir = work / "cfg"
    cfg_dir.mkdir()
    (cfg_dir / "diff.json").write_text(json.dumps(cfg))
    cands = {"golden": golden_v, **{p.stem: p for p in sorted(shims.glob("*.v"))}}
    with ThreadPoolExecutor(a.jobs) as pool:
        res = dict(zip(cands, pool.map(lambda c: diffcheck(cands[c], golden_v, cfg_dir, work), cands)))
    rec["rtl"] = {k: {**v, "expected": EXPECT.get(k), "ok": (v["status"] == "pass") == (EXPECT.get(k) == "pass")}
                  for k, v in res.items()}

    # 3. gate level: keyed must pass, stale must fail
    rec["gls"] = {}
    for m in ("keyed", "stale"):
        net = gls_netlist(cands[m], top, work)
        r = diffcheck(net, golden_v, cfg_dir, work) if net else {"status": "synth_error"}
        rec["gls"][m] = {**r, "expected": EXPECT[m], "ok": (r["status"] == "pass") == (EXPECT[m] == "pass")}

    rec["pass"] = bool(rec["setup_blind"].get("setup_blind")) and all(v["ok"] for v in rec["rtl"].values()) \
        and all(v["ok"] for v in rec["gls"].values())
    rec["seconds"] = round(time.time() - t0, 1)
    out_path = HERE / f"{design.name}.json"
    out_path.write_text(json.dumps(rec, indent=1) + "\n")
    print(json.dumps({"design": design.name, "pass": rec["pass"], "setup_blind": rec["setup_blind"].get("setup_blind"),
                      "rtl": {k: v["status"] for k, v in rec["rtl"].items()},
                      "gls": {k: v["status"] for k, v in rec["gls"].items()}, "seconds": rec["seconds"]}))
    shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
