"""Run diffcheck jobs (name, design, candidate, golden, cfg dir) with a given scripts dir; print status, pulse counts and first mismatch."""
import json, re, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
scripts, jobs_file, out_file, par = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
sys.path.insert(0, scripts)
from diffcheck import diff_check, first_mismatch
jobs = [l.rstrip("\n").split("\t") for l in Path(jobs_file).read_text().splitlines() if l.strip()]
def run(j):
    name, d, cand, gold, cfg = j
    try:
        r = diff_check(Path(cand).read_text(), Path(gold).read_text(), cfg, timeout=3600)
    except Exception as e:
        return {"name": name, "status": "harness_exception", "error": str(e)[:300]}
    log = r.get("log", "") or ""
    pulses = [int(x) for x in re.findall(r"sub-cycle reset pulses: run \d+: (\d+)", log)]
    return {"name": name, "status": r["status"], "passed": r.get("passed"), "failed": r.get("failed"),
            "pulses": pulses, "first": (first_mismatch(log) or "")[:300] if r["status"] != "pass" else ""}
with ThreadPoolExecutor(par) as pool:
    res = list(pool.map(run, jobs))
Path(out_file).write_text("".join(json.dumps(x) + "\n" for x in res))
from collections import Counter
print(Counter(x["status"] for x in res))
