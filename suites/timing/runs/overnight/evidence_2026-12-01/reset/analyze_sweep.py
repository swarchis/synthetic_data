"""Which pulse variants kill the 70 survivors of the rate-0.01 pulse check."""
import json, collections, sys
S = sys.argv[1]
R = [json.loads(l) for l in open(f"{S}/sweep.jsonl")]
kill = collections.defaultdict(set)      # variant -> killed mutants
ran = collections.defaultdict(set)
status = collections.Counter()
for r in R:
    v, n = r["name"].split("|", 1)
    ran[v].add(n); status[(v, r["status"])] += 1
    if r["status"] == "fail":
        kill[v].add(n)
surv = sorted({r["name"].split("|", 1)[1] for r in R})
print(len(surv), "survivors;", "statuses:", dict(status) if any(s not in ("pass", "fail") for _, s in status) else "pass/fail only")
for v in sorted(ran):
    print(f"{v:28s} ran {len(ran[v]):3d}  killed {len(kill[v]):3d}")
allk = set().union(*kill.values()) if kill else set()
base = {"r003", "r03", "r1", "r01b", "long01"}
print("killed by any variant:", len(allk), "; by a non-scenario variant:", len(set().union(*(kill[v] for v in base if v in kill))))
for combo in (["r01b"], ["r003"], ["r03"], ["r1"], ["long01"], ["r003", "r03"], ["r01b", "r1"], ["r003", "r1"], ["r03", "r1"],
              ["r003", "r03", "r1"], ["r01b", "long01"], ["r03", "long01"]):
    k = set().union(*(kill[v] for v in combo))
    print("  combo", "+".join(combo), "kills", len(k))
print("never killed:")
for n in surv:
    if n not in allk:
        print("   ", n)
print("killed only by scenarios:")
for n in surv:
    if n in allk and not any(n in kill[v] for v in base):
        print("   ", n, sorted(v for v in kill if n in kill[v]))
