"""Run scripts/diffcheck.py's diff_check and also print PROBE lines / mismatch from the log tail."""
import json, re, sys
from pathlib import Path
sys.path.insert(0, "scripts")
from diffcheck import diff_check, first_mismatch
cand, gold, cfg = sys.argv[1:4]
r = diff_check(Path(cand).read_text(), Path(gold).read_text(), cfg)
probes = re.findall(r"PROBE .*", r["log"])
print(json.dumps({"cfg": cfg, "cand": cand, "status": r["status"], "passed": r["passed"], "failed": r["failed"],
                  "mismatch": first_mismatch(r["log"]), "last_probe": probes[-1] if probes else None}))
