import glob, json, sys
from collections import Counter
tot = {k: Counter() for k in ("cyc_cnt", "dut_cnt", "force_at", "force_psce_at", "rst_at", "pad_hist")}
scal = Counter()
viol = []
for f in sorted(glob.glob(sys.argv[1] if len(sys.argv) > 1 else "cov/covmut__*_run*.json")):
    c = json.load(open(f))
    for k in tot:
        tot[k].update(c[k])
    for k in ("rises", "falls", "inv_viol", "cycles_checked", "resets", "forces"):
        scal[k] += c[k]
    scal["max_high_run"] = max(scal["max_high_run"], c["max_high_run"])
    if c["first_viol"]:
        viol.append((f, c["first_viol"]))
    print(f.split("/")[-1], "cycles", c["cycles_checked"], "forces", c["forces"], "resets", c["resets"],
          "rises", c["rises"], "inv_viol", c["inv_viol"], "force_at", dict(sorted(c["force_at"].items())),
          "rst_at", dict(sorted(c["rst_at"].items())))
print("TOTAL", dict(scal))
for k, v in tot.items():
    print(k, dict(sorted(v.items())))
print("violations:", viol)
