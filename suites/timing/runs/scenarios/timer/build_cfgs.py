"""Applies each scenario of suites/timing/scenarios/<design>.json to designs/<design>/diff.json the same way
suites/timing/grader/grade_timing.py does (dict values merged into the dict of the same key, other values
replace it) and writes one config folder per scenario: <run dir>/<design>/cfg_<name>/diff.json.
Run from the repo root."""
import json
from pathlib import Path

R = Path("suites/timing/runs/scenarios/timer")
for d in ("gen_r3_opus", "gen_r3_fable"):
    base = json.loads(Path(f"designs/{d}/diff.json").read_text())
    for sc in json.loads(Path(f"suites/timing/scenarios/{d}.json").read_text())["scenarios"]:
        c = json.loads(json.dumps(base))
        for k, v in sc.items():
            if k == "name":
                continue
            c[k] = {**c.get(k, {}), **v} if isinstance(v, dict) and isinstance(c.get(k), dict) else v
        c["salt"] = "scenario-" + sc["name"]
        c["timeout"] = max(c.get("timeout", 0), 120) * max(1, c.get("cycles", 2000) // max(1, base.get("cycles", 2000)))
        out = R / d / f"cfg_{sc['name']}"
        out.mkdir(parents=True, exist_ok=True)
        (out / "diff.json").write_text(json.dumps(c, indent=1))
        print(out, "cycles", c["cycles"], "runs", c["runs"], "timeout", c["timeout"])
