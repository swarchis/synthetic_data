"""Build one config folder per scenario: designs/<d>/diff.json with the scenario's overrides applied the way
suites/timing/grader/grade_timing.py applies them (dict values merged one level deep, other values replace).
usage: make_cfgs.py <design> [<scenario json>]   (default: suites/timing/scenarios/<design>.json)"""
import json, pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parents[6]
OUT = pathlib.Path(__file__).resolve().parents[1] / "configs"
design = sys.argv[1]
scen = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "suites/timing/scenarios" / f"{design}.json"
base = json.loads((ROOT / "designs" / design / "diff.json").read_text())
for sc in json.loads(scen.read_text())["scenarios"]:
    c = json.loads(json.dumps(base))
    for k, v in sc.items():
        if k == "name":
            continue
        c[k] = {**c.get(k, {}), **v} if isinstance(v, dict) and isinstance(c.get(k), dict) else v
    c["salt"] = "scn-" + sc["name"]
    c["timeout"] = max(c.get("timeout", 0), 600)
    d = OUT / design / sc["name"]
    d.mkdir(parents=True, exist_ok=True)
    (d / "diff.json").write_text(json.dumps(c, indent=1))
    print(d.relative_to(ROOT), "cycles", c["cycles"], "runs", c["runs"])
