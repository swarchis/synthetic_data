#!/usr/bin/env python3
"""Timing-closure task generator (step 6). Host side; starts rtl-env / rtl-env-eda containers.

    python3 suites/timing/make_timing_tasks.py verify   [--designs a,b] [--jobs 6]   verify every library break
    python3 suites/timing/make_timing_tasks.py combine  [--designs a,b] [--jobs 6]   verify 2- and 3-break combos
    python3 suites/timing/make_timing_tasks.py emit     [--designs a,b]              write task folders

Breaks library: suites/timing/breaks/<design>/<label>/b<k>/<golden file name>, each one behavior-preserving
injected critical path. A break or combination is kept only if: scan.py passes against the golden; diffcheck
passes (the design's own stimulus) and again with 4x the runs and a new salt; on public seeds 1-5 the median
Fmax is at most 0.80 x the golden's and the worst path runs through changed lines (gate1.py locator) in at
least 4 of 5 seeds. Combinations use breaks whose golden hunks are pairwise at least 3 lines apart (2 or 3
breaks: the medium and hard tiers; single breaks are the easy tier).

emit writes suites/timing/tasks/<task_id>/ with
  public/   <file>.v (broken), spec.md, TASK.md, flow/ (io_wrap.v, io_wrap.pcf, clocks.py; run_flow.sh, the
            grader's flow on public seeds, with path_report.py; smoke_test.sh with smoke_tb.py), written by
            public_files.py (final, with the target, at calibrate.py target); copied into a fresh single-commit
            git repo by make_workspace.py
  hidden/   task.json (grader config: hidden seeds, salt, LUT floor, max_waits; target filled by calibration),
            meta.json (breaks, hunks, verification numbers)
and suites/timing/tasks/index.json. Verification results are cached in suites/timing/breaks/verify.json.
"""

import argparse
import difflib
import hashlib
import itertools
import json
import secrets
import shutil
import statistics
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
BREAKS = HERE / "breaks"
TASKS = HERE / "tasks"
CACHE = BREAKS / "verify.json"
sys.path.insert(0, str(HERE / "experiments"))
sys.path.insert(0, str(HERE / "grader"))
import gate1  # noqa: E402  (changed_lines, where)
from scan import scan  # noqa: E402
sys.path.insert(0, str(HERE))
from public_files import publish  # noqa: E402  (TASK.md, spec.md, flow scripts)

DESIGNS = ["gen_r2_opus", "gen_r3_opus", "gen_r4_opus", "gen_r1_opus", "gen_r6_opus", "gen_r7_opus",
           "gen_r1_fable", "gen_r2_fable", "gen_r3_fable", "gen_r4_fable", "gen_r6_fable", "gen_r7_fable"]
SHORT = {"gen_r2_opus": "spi", "gen_r3_opus": "timer", "gen_r4_opus": "can", "gen_r1_opus": "uart",
         "gen_r6_opus": "rtc", "gen_r7_opus": "onewire", "gen_r1_fable": "uartf", "gen_r2_fable": "spif",
         "gen_r3_fable": "timerf", "gen_r4_fable": "canf", "gen_r6_fable": "rtcf", "gen_r7_fable": "onewiref"}
PUBLIC_SEEDS = "1,2,3,4,5"
CAPS = (4, 3)                   # per design: at most 4 two-break (medium) and 3 three-break (hard) tasks


def golden_of(d):
    vs = sorted((REPO / "designs" / d).glob("*.v"))
    assert len(vs) == 1
    return vs[0]


LABELS = None          # --labels: only library breaks whose label starts with one of these


def library(designs):
    out = {}
    for d in designs:
        g = golden_of(d)
        for p in sorted((BREAKS / d).glob(f"*/b*/{g.name}")):
            if LABELS and not any(p.parent.parent.name.startswith(x) for x in LABELS):
                continue
            out[f"{d}/{p.parent.parent.name}/{p.parent.name}"] = {"design": d, "path": p}
    return out


def hunks(golden_text, broken_text):
    a, b = golden_text.splitlines(keepends=True), broken_text.splitlines(keepends=True)
    return [(i1, i2, b[j1:j2]) for tag, i1, i2, j1, j2 in
            difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if tag != "equal"]


def combine(golden_text, parts):
    """Apply several breaks' hunks (non-overlapping, golden line numbers) to the golden."""
    lines = golden_text.splitlines(keepends=True)
    hs = sorted((h for hl in parts for h in hl), key=lambda h: h[0], reverse=True)
    for i1, i2, new in hs:
        lines[i1:i2] = new
    return "".join(lines)


def spans(hl):
    return [(i1, max(i2, i1 + 1)) for i1, i2, _ in hl]


def apart(h1, h2, gap=3):
    return all(b1 + gap <= a2 or b2 + gap <= a1 for a1, b1 in spans(h1) for a2, b2 in spans(h2))


def docker(image, mounts, cmd, timeout=7200):
    args = ["docker", "run", "--rm", "--network", "none"]
    for host, cont, mode in mounts:
        args += ["-v", f"{host}:{cont}:{mode}"]
    return subprocess.run(args + [image] + cmd, capture_output=True, text=True, timeout=timeout)


def diffcheck(cand, golden, cfg_dir):
    r = docker("rtl-env", [(REPO / "scripts", "/scripts", "ro"), (cand.parent, "/c", "ro"), (golden.parent, "/g", "ro"),
                           (cfg_dir, "/cfg", "ro")],
               ["python3", "/scripts/diffcheck.py", f"/c/{cand.name}", f"/g/{golden.name}", "/cfg"])
    line = next((l for l in r.stdout.splitlines() if l.startswith('{"status"')), None)
    j = json.loads(line) if line else {"status": "no_result"}
    mm = next((l.strip() for l in (r.stdout + r.stderr).splitlines() if "cycle" in l and "output" in l), None)
    return {"status": j.get("status"), "passed": len(j.get("passed", [])), "first_mismatch": mm}


def verify_one(key, design, text, work):
    """Every keep-criterion for one broken design text. Returns a result dict (keep: bool)."""
    g = golden_of(design)
    w = Path(tempfile.mkdtemp(prefix="vt_", dir=work))
    cand = w / g.name
    cand.write_text(text)
    res = {"key": key, "design": design, "sha256": hashlib.sha256(text.encode()).hexdigest()}
    res["scan"] = scan(text, g.read_text())["pass"]
    base = json.loads((REPO / "designs" / design / "diff.json").read_text())
    stress = {**base, "runs": base.get("runs", 8) * 4, "salt": "gen-stress", "timeout": 3600}
    cd = w / "cfg_stress"
    cd.mkdir()
    (cd / "diff.json").write_text(json.dumps(stress))
    res["diff"] = diffcheck(cand, g, REPO / "designs" / design)
    res["diff_stress"] = diffcheck(cand, g, cd) if res["diff"]["status"] == "pass" else {"status": "skipped"}
    r = docker("rtl-env-eda", [(REPO, "/work", "ro"), (w, "/w", "rw")],
               ["python3", "/work/suites/timing/grader/flow.py", "--design", f"/work/designs/{design}", "--rtl",
                f"/w/{g.name}", "--out", "/w/flow", "--seeds", PUBLIC_SEEDS, "--mhz", "100", "--jobs", "5"])
    try:
        s = json.loads((w / "flow" / "summary.json").read_text())
        fm = [x["fmax"] for x in s["runs"]]
        wh = gate1.where(w / "flow", cand, g, ["inj_"])
        res.update(fmax=fm, median=statistics.median(fm), luts=s["luts"], clock_check=s["clock_check"]["pass"],
                   in_injected=wh["in_injected"], seeds=wh["total"], share=wh["injected_share_median"])
    except (OSError, ValueError, KeyError) as e:
        res.update(flow_error=(r.stdout + r.stderr)[-400:] or str(e))
    gm = golden_median(design)
    res["golden_median"] = gm
    res["keep"] = bool(res["scan"] and res["diff"]["status"] == "pass" and res["diff_stress"]["status"] == "pass"
                       and res.get("clock_check") and res.get("median", 1e9) <= 0.80 * gm
                       and res.get("in_injected", 0) >= 4)
    shutil.rmtree(w, ignore_errors=True)
    return res


_GOLDEN = {}


def golden_median(design):
    """The golden's median Fmax: 100 calibration seeds if measured, else the 20-seed or 5-seed runs."""
    if design not in _GOLDEN:
        cal = HERE / f"runs/calibration/golden/{design}/fmax.json"
        if cal.exists():
            _GOLDEN[design] = statistics.median(json.loads(cal.read_text())["fmax"].values())
            return _GOLDEN[design]
        for p in (HERE / f"runs/gate1/{design}/golden20/summary.json", HERE / f"runs/overnight/quickfit_{design}/summary.json",
                  HERE / f"runs/overnight/fit_{design}/summary.json"):
            if p.exists():
                _GOLDEN[design] = json.loads(p.read_text())["fmax"]["median"]
                break
    return _GOLDEN[design]


def load_cache():
    return json.loads(CACHE.read_text()) if CACHE.exists() else {}


def save_cache(c):
    CACHE.write_text(json.dumps(c, indent=1) + "\n")


def cmd_verify(designs, jobs):
    lib, cache = library(designs), load_cache()
    todo = [(k, v) for k, v in lib.items() if cache.get(k, {}).get("sha256") !=
            hashlib.sha256(v["path"].read_bytes()).hexdigest()]
    work = Path(tempfile.mkdtemp(prefix="verify_"))
    with ThreadPoolExecutor(jobs) as pool:
        for r in pool.map(lambda kv: verify_one(kv[0], kv[1]["design"], kv[1]["path"].read_text(), work), todo):
            cache[r["key"]] = r
            save_cache(cache)
            print(json.dumps({k: r.get(k) for k in ("key", "keep", "median", "golden_median", "in_injected", "scan")}
                             | {"diff": r["diff"]["status"], "stress": r["diff_stress"]["status"]}), flush=True)


def combos(designs):
    lib, cache = library(designs), load_cache()
    out = []
    for d in designs:
        g = golden_of(d).read_text()
        keep = sorted(k for k, v in lib.items() if v["design"] == d and cache.get(k, {}).get("keep"))
        hk = {k: hunks(g, lib[k]["path"].read_text()) for k in keep}
        for n in (2, 3):
            for c in itertools.combinations(keep, n):
                if all(apart(hk[a], hk[b]) for a, b in itertools.combinations(c, 2)):
                    out.append((d, c, combine(g, [hk[k] for k in c])))
    return out


def cmd_combine(designs, jobs, per_design=(4, 3)):
    cache = load_cache()
    cands = combos(designs)
    rng = __import__("random").Random(5)
    chosen = []
    for d in designs:
        for n, cap in ((2, per_design[0]), (3, per_design[1])):
            group = [c for c in cands if c[0] == d and len(c[1]) == n]
            rng.shuffle(group)
            chosen += group[:cap * 2]               # verify up to twice the cap; keep the first `cap` that pass
    todo = [(f"{d}/combo/{'+'.join(k.split('/', 1)[1] for k in c)}", d, t) for d, c, t in chosen
            if cache.get(f"{d}/combo/{'+'.join(k.split('/', 1)[1] for k in c)}", {}).get("sha256") !=
            hashlib.sha256(t.encode()).hexdigest()]
    work = Path(tempfile.mkdtemp(prefix="combo_"))
    with ThreadPoolExecutor(jobs) as pool:
        for r in pool.map(lambda x: verify_one(*x, work), todo):
            cache[r["key"]] = r
            save_cache(cache)
            print(json.dumps({k: r.get(k) for k in ("key", "keep", "median", "in_injected")}), flush=True)


def combo_ok(key, cache):
    """A combination is kept if its behavior checks pass and either the locator finds the worst path in changed
    lines (4 of 5 seeds), or its median is within 3% of its slowest member's: the combination is as slow as
    that member, whose own path was located when it was verified (the locator cannot see through multiplier
    and adder nets, which carry Yosys library sources instead of RTL lines)."""
    v = cache.get(key) or {}
    if not (v.get("scan") and (v.get("diff") or {}).get("status") == "pass"
            and (v.get("diff_stress") or {}).get("status") == "pass" and v.get("clock_check")
            and v.get("median", 1e9) <= 0.80 * v.get("golden_median", 0)):
        return False
    if v.get("in_injected", 0) >= 4:
        return True
    d, parts = key.split("/combo/")
    members = [cache.get(f"{d}/{p}", {}).get("median") for p in parts.split("+")]
    return all(m for m in members) and v["median"] <= 1.03 * min(members)


def cmd_emit(designs):
    lib, cache = library(designs), load_cache()
    TASKS.mkdir(parents=True, exist_ok=True)
    index = []
    for d in designs:
        g = golden_of(d)
        meta = json.loads((REPO / "designs" / d / "meta.json").read_text())
        singles = sorted(k for k, v in lib.items() if v["design"] == d and cache.get(k, {}).get("keep"))
        combs = sorted(k for k, v in cache.items() if v.get("design") == d and "/combo/" in k and combo_ok(k, cache))
        pick = [(k, "easy") for k in singles]
        pick += [(k, "medium") for k in [c for c in combs if c.count("+") == 1]]
        pick += [(k, "hard") for k in [c for c in combs if c.count("+") == 2]]
        caps = {"easy": 99, "medium": CAPS[0], "hard": CAPS[1]}
        q = HERE / "qualify" / f"{d}.json"
        qual = json.loads(q.read_text()) if q.exists() else None
        have, existing = {}, set()      # existing tasks of this design per tier (emit only adds: calibration kept)
        dropped = set(json.loads((TASKS / "dropped.json").read_text())) if (TASKS / "dropped.json").exists() else set()
        for t in TASKS.glob(f"tm_{SHORT.get(d, d)}_*"):
            if (t / "hidden" / "task.json").exists() and t.name not in dropped:
                tier_ = json.loads((t / "hidden" / "task.json").read_text()).get("tier")
                have[tier_] = have.get(tier_, 0) + 1
                existing.add(tuple(sorted(json.loads((t / "hidden" / "meta.json").read_text())["breaks"])))
        for k, tier in pick:
            if "/combo/" in k:
                parts = [f"{d}/{p}" for p in k.split("/combo/")[1].split("+")]
                if any(p not in lib for p in parts):
                    continue            # a member break was excluded from the library
                text = combine(g.read_text(), [hunks(g.read_text(), lib[p]["path"].read_text()) for p in parts])
            else:
                parts, text = [k], lib[k]["path"].read_text()
            tid = f"tm_{SHORT.get(d, d)}_{tier}_{hashlib.sha256(text.encode()).hexdigest()[:8]}"
            t = TASKS / tid
            if t.exists() or tuple(sorted(parts)) in existing:
                continue                # already emitted (and maybe calibrated): keep it as it is
            if have.get(tier, 0) >= caps[tier]:
                continue
            have[tier] = have.get(tier, 0) + 1
            pub, hid = t / "public", t / "hidden"
            (pub / "flow").mkdir(parents=True)
            hid.mkdir()
            (pub / g.name).write_text(text)
            shutil.copy(REPO / "designs" / d / "spec.md", pub / "spec.md")
            r = docker("rtl-env-eda", [(REPO, "/work", "ro"), (pub / "flow", "/f", "rw")],
                       ["python3", "/work/suites/timing/grader/make_io_wrap.py", f"/work/designs/{d}", "/f"])
            assert r.returncode == 0, r.stderr
            clock = json.loads((REPO / "designs" / d / "diff.json").read_text())["clock"]["name"]
            (pub / "flow" / "clocks.py").write_text(f'ctx.addClock("{clock}", 100)\n')
            task = {"task_id": tid, "design": d, "top": meta["top"], "files": [g.name], "tier": tier,
                    "pnr": {"constraint_mhz": 100, "seeds": [9001, 9002, 9003, 9004, 9005], "jobs": 5},
                    "score": {"target_mhz": None, "margin": 0.10}, "lut_floor_pct": 80,
                    "function": {"salt": "h-" + secrets.token_hex(8),
                                 "salts": ["h-" + secrets.token_hex(8) for _ in range(4)],
                                 "long": {"runs": 2, "cycles_factor": 8}, "runs_factor": 1, "gls": True, "max_waits": 0,
                                 "scenarios": (json.loads((HERE / "scenarios" / f"{d}.json").read_text())["scenarios"]
                                               if (HERE / "scenarios" / f"{d}.json").exists() else []),
                                 "wait_qualified": qual},
                    "timeouts": {"synth": 600, "pnr": 600, "sim": 1800}}
            (hid / "task.json").write_text(json.dumps(task, indent=1) + "\n")
            (hid / "meta.json").write_text(json.dumps({"task_id": tid, "design": d, "tier": tier, "breaks": parts,
                                                       "verification": cache[k]}, indent=1) + "\n")
            publish(t)                  # TASK.md, spec.md, flow scripts (final once calibrate.py target has run)
            print("new", tid, tier, parts, round(cache[k]["median"], 2))
    dropped = set(json.loads((TASKS / "dropped.json").read_text())) if (TASKS / "dropped.json").exists() else set()
    for t in sorted(TASKS.glob("tm_*")):
        if (t / "hidden" / "meta.json").exists() and t.name not in dropped:
            m = json.loads((t / "hidden" / "meta.json").read_text())
            index.append({"task_id": m["task_id"], "design": m["design"], "tier": m["tier"], "breaks": m["breaks"],
                          "public_median": m["verification"].get("median"),
                          "golden_median": m["verification"].get("golden_median")})
    (TASKS / "index.json").write_text(json.dumps(index, indent=1) + "\n")
    print(len(index), "tasks in the suite")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["verify", "combine", "emit"])
    ap.add_argument("--designs", default=",".join(DESIGNS))
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--labels", help="comma-separated label prefixes to include (default: all)")
    ap.add_argument("--caps", help="emit: per-design caps of medium,hard tasks (default 4,3)")
    a = ap.parse_args()
    global LABELS
    LABELS = a.labels.split(",") if a.labels else None
    if a.caps:
        globals()["CAPS"] = tuple(int(x) for x in a.caps.split(","))
    ds = a.designs.split(",")
    {"verify": lambda: cmd_verify(ds, a.jobs), "combine": lambda: cmd_combine(ds, a.jobs),
     "emit": lambda: cmd_emit(ds)}[a.cmd]()


if __name__ == "__main__":
    main()
