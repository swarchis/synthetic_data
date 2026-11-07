"""Run scripts/diffcheck.diff_check unchanged and print the result plus the cocotb summary table (sim time per run)."""
import json, re, sys
from pathlib import Path
sys.path.insert(0, "/work/scripts")
from diffcheck import diff_check, first_mismatch
r = diff_check(Path(sys.argv[1]).read_text(), Path(sys.argv[2]).read_text(), sys.argv[3])
print(json.dumps({k: v for k, v in r.items() if k != "log"}))
for line in r["log"].splitlines():
    if re.search(r"diff_run_\d+\s+(PASS|FAIL)|TESTS=|SIM TIME|Mismatch", line):
        print(line.strip()[:250])
