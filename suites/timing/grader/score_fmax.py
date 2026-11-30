#!/usr/bin/env python3
"""Read achieved Fmax from the grader's own nextpnr --report JSON files.

    python3 score_fmax.py r_*.json [--clock PCLK]

Each report must have exactly one clock domain; its achieved Fmax (MHz) is printed per file, plus median, min
and max over all files, as one JSON object.
"""
import json
import statistics
import sys


def fmax_of(path):
    rep = json.load(open(path))
    fm = rep.get("fmax", {})
    if len(fm) != 1:
        raise SystemExit(f"{path}: expected one clock domain in fmax, got {sorted(fm)}")
    (name, v), = fm.items()
    return name, float(v["achieved"]), float(v["constraint"])


def main():
    files = [a for a in sys.argv[1:] if not a.startswith("--")]
    rows = [(f, *fmax_of(f)) for f in files]
    vals = [r[2] for r in rows]
    print(json.dumps({"clock": rows[0][1], "constraint_mhz": rows[0][3],
                      "per_report": {f: v for f, _, v, _ in rows},
                      "median": statistics.median(vals), "min": min(vals), "max": max(vals)}, indent=1))


if __name__ == "__main__":
    main()
