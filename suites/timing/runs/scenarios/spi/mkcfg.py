"""Build a config folder for one scenario, merging it into a design's diff.json exactly as
suites/timing/grader/grade_timing.py does (dict values merged one level, others replaced).
usage: python3 mkcfg.py <design dir> <scenario json> <scenario name> <out folder> [salt]"""
import json, sys
from pathlib import Path
design, scen, name, out = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4])
salt = sys.argv[5] if len(sys.argv) > 5 else "s1"
base = json.loads((design / "diff.json").read_text())
sc = next(s for s in json.loads(scen.read_text())["scenarios"] if s["name"] == name)
c = json.loads(json.dumps(base))
for k, v in sc.items():
    if k == "name":
        continue
    c[k] = {**c.get(k, {}), **v} if isinstance(v, dict) and isinstance(c.get(k), dict) else v
c["salt"] = salt + "-" + name
c["timeout"] = 3000
out.mkdir(parents=True, exist_ok=True)
(out / "diff.json").write_text(json.dumps(c, indent=1))
print(out)
