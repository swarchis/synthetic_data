"""Tabulate S4 search results: logs/summary.txt (job verdicts) + logs/cov_*.jsonl (probe counts)."""
import json
import re
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent
LOGS = HERE / "logs"

print("== job verdicts (summary.txt)")
for line in (LOGS / "summary.txt").read_text().splitlines():
    m = re.match(r"(\S+) (\S+) (\S+) exit=(\d+) secs=(\d+) (\{.*?\})?", line)
    if not m:
        print("  ??", line[:200])
        continue
    kind, cand, cfg, rc, secs, js = m.groups()
    st = json.loads(js)["status"] if js else "NO-JSON"
    mism = ""
    if "Mismatch" in line or "run " in line.split("|", 1)[-1]:
        mism = line.split("|", 1)[-1].strip()[:150]
    print(f"  {kind:8s} {cand:18s} {cfg:22s} status={st:6s} secs={secs:5s} {mism}")

print("\n== probe counts per config (instrumented runs; all after the first reset)")
tot = defaultdict(int)
hdr = f"  {'config':24s} {'runs':>4s} {'cycles':>8s} {'resets':>6s} {'re':>7s} {'rf_we':>7s} {'trig':>4s} {'re2diff':>7s} {'Xre':>4s} {'XrfWe':>5s} {'mind':>4s} {'d=2':>6s} {'re<=4 after rst':>15s} status"
print(hdr)
for f in sorted(LOGS.glob("cov_*.jsonl")):
    if f.name == "cov_smoke.jsonl":
        continue
    rows = [json.loads(l) for l in f.read_text().splitlines() if l.strip()]
    if not rows:
        continue
    agg = defaultdict(int)
    dist = defaultdict(int)
    sts = set()
    for r in rows:
        for k in ("cycles", "reset_cycles", "re", "rf_we", "trigger", "re2_state_diff", "x_re", "x_rf_we", "re_first_after_reset"):
            agg[k] += r[k]
        for d, n in r["dist_rfwe_to_re"].items():
            dist[int(d)] += n
        sts.add(r["status"])
    for k, v in agg.items():
        tot[k] += v
    tot["runs"] += len(rows)
    mind = min(dist) if dist else None
    name = f.name[4:-6]
    print(f"  {name:24s} {len(rows):4d} {agg['cycles']:8d} {agg['reset_cycles']:6d} {agg['re']:7d} {agg['rf_we']:7d} "
          f"{agg['trigger']:4d} {agg['re2_state_diff']:7d} {agg['x_re']:4d} {agg['x_rf_we']:5d} {str(mind):>4s} "
          f"{dist.get(2, 0):6d} {agg['re_first_after_reset']:15d} {','.join(sorted(sts))}")
print(f"  {'TOTAL':24s} {tot['runs']:4d} {tot['cycles']:8d} {tot['reset_cycles']:6d} {tot['re']:7d} {tot['rf_we']:7d} "
      f"{tot['trigger']:4d} {tot['re2_state_diff']:7d} {tot['x_re']:4d} {tot['x_rf_we']:5d}")
