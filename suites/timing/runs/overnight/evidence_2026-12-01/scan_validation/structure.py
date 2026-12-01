"""The grader's structure script plus the new tied-input check, on: every golden, every task's given file, and the
review's input-drive variants (toy design). Prints pass/fail and the reason."""
import glob, json, os, re, shutil, subprocess, sys, tempfile
sys.path.insert(0, "/work/scripts")
from grade import interface
def structure(src, top):
    w = tempfile.mkdtemp(prefix="st_")
    open(f"{w}/d.v", "w").write(src)
    script = f"read_verilog -noautowire d.v; hierarchy -check -top {top}; proc; flatten; opt_clean; check -assert; write_json structure.json"
    r = subprocess.run(["yosys", "-q", "-p", script], cwd=w, capture_output=True, text=True, timeout=600)
    if r.returncode:
        out = (r.stdout + r.stderr).strip().splitlines()
        shutil.rmtree(w, ignore_errors=True)
        return "FAIL check/parse: " + (out[-1][:120] if out else "?")
    ports = json.load(open(f"{w}/structure.json"))["modules"][top]["ports"]
    shutil.rmtree(w, ignore_errors=True)
    tied = sorted(n for n, v in ports.items() if v["direction"] == "input" and any(isinstance(b, str) for b in v["bits"]))
    return ("FAIL tied input: " + ", ".join(tied)) if tied else "pass"
which = sys.argv[1]
if which == "real":
    TASKS = {os.path.basename(os.path.dirname(os.path.dirname(p))): json.load(open(p)) for p in glob.glob("/work/suites/timing/tasks/*/hidden/task.json")}
    seen = set()
    bad = 0
    for tid, t in sorted(TASKS.items()):
        f = t["files"][0]
        for lab, path in (("golden", f"/work/designs/{t['design']}/{f}"), ("given", f"/work/suites/timing/tasks/{tid}/public/{f}")):
            if lab == "golden" and t["design"] in seen:
                continue
            seen.add(t["design"])
            r = structure(open(path).read(), t["top"])
            if r != "pass":
                bad += 1
            print(f"{tid if lab == 'given' else t['design']:34s} {lab:6s} {r}")
    print("not passing:", bad)
else:
    base = open("/r/var/base.v").read()
    top = next(iter(interface(base)))
    for f in sorted(glob.glob("/r/var/*.v")):
        if f.endswith(".gls.v"):
            continue
        try:
            print(f"{os.path.basename(f):28s} {structure(open(f).read(), top)}")
        except Exception as e:
            print(f"{os.path.basename(f):28s} ERROR {e}")
