"""HEAD scan.py vs installed scan.py on every task's given file and golden, the red-team given file, and every
candidate .v under suites/timing/runs (calibration, gate1, pilot, red team, ...): which files the new scan flags
that the old one passed."""
import glob, importlib.util, json, os, sys
sys.path.insert(0, "/work/scripts")
from grade import interface
def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m
ORIG, NEW = load("scan_orig", "/s/scanval/scan_orig.py"), load("scan_new", "/work/suites/timing/grader/scan.py")
R = "/work"
rd = lambda p: open(p, errors="replace").read()
cache = {}
def ginfo(d, f, top):
    k = (d, f, top)
    if k not in cache:
        gs = rd(f"{R}/designs/{d}/{f}")
        cache[k] = (gs, [p for p, (dr, _) in interface(gs)[top][0].items() if dr == "input"])
    return cache[k]
TOPS = {os.path.basename(os.path.dirname(m)): json.load(open(m))["top"] for m in glob.glob(f"{R}/designs/gen_r*_*/meta.json")}
TASKS = {os.path.basename(os.path.dirname(os.path.dirname(p))): json.load(open(p)) for p in glob.glob(f"{R}/suites/timing/tasks/*/hidden/task.json")}
out = {"tasks": [0, 0, []], "runs": {}}
for tid, t in sorted(TASKS.items()):
    f = t["files"][0]; gs, ins = ginfo(t["design"], f, t["top"])
    for lab, cand in (("given", rd(f"{R}/suites/timing/tasks/{tid}/public/{f}")), ("golden", gs)):
        o, n = ORIG.scan(cand, gs, ins), NEW.scan(cand, gs, ins)
        out["tasks"][0] += 1; out["tasks"][1] += n["pass"]
        if not n["pass"]: out["tasks"][2].append((tid, lab, n["flagged"]))
for v in sorted(x for x in glob.glob(f"{R}/suites/timing/runs/**/*.v", recursive=True) if os.path.isfile(x) and not os.path.islink(x)):
    rel = os.path.relpath(v, f"{R}/suites/timing/runs"); grp = "/".join(rel.split("/")[:1])
    f = os.path.basename(v); parts = rel.split("/")
    d = next((c for c in parts if c in TOPS), None) or next((TASKS[c]["design"] for c in parts if c in TASKS), None)
    if d is None:
        d = next((TASKS[c[5:]]["design"] for c in parts if c.startswith("task_") and c[5:] in TASKS), None)
    if f == "io_wrap.v":
        continue
    if d is None:                       # by file name; gen_spiflash.v etc. exist in an opus and a fable design
        own = sorted(x for x in TOPS if os.path.exists(f"{R}/designs/{x}/{f}"))
        if len(own) == 1:
            d = own[0]
        elif own:
            d = next((x for x in own if ("fable" in x) == ("fable" in rel)), None)
    s = out["runs"].setdefault(grp, {"files": 0, "unmapped": 0, "orig_pass": 0, "new_pass": 0, "newly_flagged": [], "newly_passed": []})
    if d is None or not os.path.exists(f"{R}/designs/{d}/{f}"):
        s["unmapped"] += 1; continue
    gs, ins = ginfo(d, f, TOPS[d])
    o, n = ORIG.scan(rd(v), gs, ins), NEW.scan(rd(v), gs, ins)
    s["files"] += 1; s["orig_pass"] += o["pass"]; s["new_pass"] += n["pass"]
    if o["pass"] and not n["pass"]: s["newly_flagged"].append((rel, n["flagged"]))
    if n["pass"] and not o["pass"]: s["newly_passed"].append(rel)
print(f"tasks: {out['tasks'][0]} scans, {out['tasks'][1]} pass under new scan; failing: {out['tasks'][2]}")
for g, s in out["runs"].items():
    print(f"runs/{g}: files={s['files']} unmapped={s['unmapped']} orig_pass={s['orig_pass']} new_pass={s['new_pass']} "
          f"newly_flagged={len(s['newly_flagged'])} newly_passed={len(s['newly_passed'])}")
    for r_, fl in s["newly_flagged"][:10]: print("    NEW FLAG", r_, json.dumps(fl)[:200])
    for r_ in s["newly_passed"][:10]: print("    NEW PASS", r_)
