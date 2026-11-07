"""diffcheck.py with the instrumented harness (covharness/diff_test.py): same golden-vs-candidate
port comparison every cycle, plus internal-state coverage of ac97_rst (u26) written to $S1COV_run<k>.json."""
import json
import sys
from pathlib import Path

sys.path.insert(0, "/work/scripts")
import diffcheck  # noqa: E402

diffcheck.HERE = Path("/work/scratch_refute/S1/covharness")
diffcheck.secrets.token_hex = lambda n=6: "s1cov0"      # fixed instance tag so the harness can find u26
r = diffcheck.diff_check(Path(sys.argv[1]).read_text(), Path(sys.argv[2]).read_text(), sys.argv[3])
print(json.dumps({k: v for k, v in r.items() if k != "log"}))
if r["status"] != "pass":
    print(diffcheck.first_mismatch(r["log"]) or r["log"][-2500:], file=sys.stderr)
