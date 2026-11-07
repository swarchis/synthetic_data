import re, sys, glob, collections
rows = []
for f in sorted(glob.glob(sys.argv[1])):
    t = open(f).read()
    m = re.search(r"RESULT (.*)", t)
    if not m:
        rows.append((f, "NO RESULT", {})); continue
    kv = dict(re.findall(r"([A-Za-z_()&0-9, ]+?)=(\d+)", m.group(1)))
    kv = {k.strip(): int(v) for k, v in kv.items()}
    rows.append((f, "ok", kv))
tot = collections.Counter()
for f, s, kv in rows:
    name = f.split("/")[-1].replace(".log", "")
    if s != "ok":
        print(f"{name:40s} {s}"); continue
    keys = ["cycles", "mismatches", "resets", "rst_while_rdd1", "rel_with_stale_rdd1", "prop_attempt(rdd1&valid_pe,first edge)", "rdd1_persist_after_first_edge", "internal_cra_diffs", "rd_done"]
    print(f"{name:40s} " + " ".join(f"{k.split('(')[0]}={kv.get(k)}" for k in keys))
    for k in keys: tot[k] += kv.get(k, 0)
print("TOTAL", dict(tot), "runs", len(rows))
