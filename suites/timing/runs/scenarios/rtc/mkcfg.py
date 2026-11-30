"""Build one config folder per scenario, merged exactly like grade_timing.py does:
dict values merge into the design's diff.json dict of the same key, other values replace it.
usage: python3 mkcfg.py <design> <scenario_json> <out_root>"""
import json, sys
from pathlib import Path

design, sc_file, out_root = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
base = json.loads((Path("designs") / design / "diff.json").read_text())
for sc in json.loads(sc_file.read_text())["scenarios"]:
    c = json.loads(json.dumps(base))
    for k, v in sc.items():
        if k == "name":
            continue
        c[k] = {**c.get(k, {}), **v} if isinstance(v, dict) and isinstance(c.get(k), dict) else v
    c["salt"] = "local-" + sc["name"]
    c["timeout"] = max(c.get("timeout", 0), 150) * max(1, c.get("cycles", 2000) // max(1, base.get("cycles", 2000)))
    d = out_root / ("cfg_" + sc["name"])
    d.mkdir(parents=True, exist_ok=True)
    (d / "diff.json").write_text(json.dumps(c, indent=1))
    print(d)
