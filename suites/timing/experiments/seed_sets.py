#!/usr/bin/env python3
"""Can a hidden-seed target separate golden from broken? From the 100-seed runs of GATE 1.

    python3 suites/timing/experiments/seed_sets.py [--variant=gen_r3_opus:_b]

The planned score: over K hidden seeds, pass if median Fmax >= T and the worst seed >= (1 - m) * T. A seed set
passes at T exactly when T <= s, with s = min(median, worst / (1 - m)). For each design, K and m:
  T_hi  the largest T at which golden passes >= 95% of random K-seed sets (5th percentile of golden s over
        20,000 sets drawn without replacement from the 100 golden seeds);
  T_lo  the smallest T at which broken never passes: the s of the broken's best K seeds (the top-K of its
        100 seeds), which is the most favourable set a broken design could get;
  window = T_hi - T_lo; a positive window means some target works. Reads golden20 + golden_ext and
  broken20 + broken_ext (seeds 1-100). Writes runs/gate1/seed_sets.json.
"""

import json
import random
import statistics
import sys
from pathlib import Path

G = Path(__file__).resolve().parents[1] / "runs" / "gate1"
DESIGNS = ["gen_r4_opus", "gen_r2_opus", "gen_r3_opus"]


def fmax(d, *runs):
    out = []
    for r in runs:
        out += [x["fmax"] for x in json.loads((G / d / r / "summary.json").read_text())["runs"]]
    return out


def s_score(seeds, m):
    return min(statistics.median(seeds), min(seeds) / (1 - m))


def main():
    variants = [(d, "") for d in DESIGNS]
    for a in sys.argv[1:]:
        if a.startswith("--variant="):
            variants += [tuple(kv.split(":")) for kv in a.split("=", 1)[1].split(",")]
    rng = random.Random(1)
    out = {}
    for d, sfx in variants:
        try:
            g = fmax(d, "golden20", "golden_ext")
            b = fmax(d, f"broken20{sfx}", f"broken_ext{sfx}")
        except FileNotFoundError as e:
            print(f"{d}{sfx}: skipped, missing {e.filename}")
            continue
        rows = []
        for k in (3, 5, 7):
            sets = [rng.sample(g, k) for _ in range(20000)]
            top = sorted(b)[-k:]
            for m in (0.05, 0.10, 0.15):
                gs = sorted(s_score(x, m) for x in sets)
                t_hi = gs[int(0.05 * len(gs))]
                t_lo = s_score(top, m)
                rows.append({"k": k, "margin": m, "t_hi": round(t_hi, 2), "t_lo": round(t_lo, 2),
                             "window_mhz": round(t_hi - t_lo, 2)})
        out[d + sfx] = {"golden_seeds": len(g), "broken_seeds": len(b),
                        "golden": [round(min(g), 2), round(statistics.median(g), 2), round(max(g), 2)],
                        "broken": [round(min(b), 2), round(statistics.median(b), 2), round(max(b), 2)], "rows": rows}
    (G / "seed_sets.json").write_text(json.dumps(out, indent=1) + "\n")
    for name, r in out.items():
        print(f"{name}: golden {r['golden_seeds']} seeds [min, median, max] {r['golden']}; broken {r['broken_seeds']} "
              f"seeds {r['broken']}")
        for x in r["rows"]:
            print(f"   K={x['k']} margin={x['margin']:.2f}: golden passes >=95% for T <= {x['t_hi']:6.2f}; broken never "
                  f"passes for T > {x['t_lo']:6.2f}; window {x['window_mhz']:6.2f} MHz")


if __name__ == "__main__":
    main()
