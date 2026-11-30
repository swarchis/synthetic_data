"""Build a config folder per scenario: designs/<d>/diff.json with the scenario's overrides applied
exactly as suites/timing/grader/grade_timing.py does (dict values merged one level, others replaced).
usage: python3 make_cfg.py <design> <scenarios.json> <out_root> <salt>"""
import json, sys
from pathlib import Path

design, scen_file, out_root, salt = sys.argv[1:5]
base = json.loads(Path(f"designs/{design}/diff.json").read_text())
for sc in json.loads(Path(scen_file).read_text())["scenarios"]:
    c = json.loads(json.dumps(base))
    for k, v in sc.items():
        if k == "name":
            continue
        c[k] = {**c.get(k, {}), **v} if isinstance(v, dict) and isinstance(c.get(k), dict) else v
    c["salt"] = salt + "-" + sc["name"]
    c["timeout"] = 1800
    d = Path(out_root) / f"{sc['name']}__{salt}"
    d.mkdir(parents=True, exist_ok=True)
    (d / "diff.json").write_text(json.dumps(c, indent=1))
    print(d)
