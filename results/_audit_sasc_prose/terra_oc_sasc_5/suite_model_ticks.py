"""Measure bit-tick spacing of the SUITE's own cycle model (model-written code: run only in the container,
--network none). Uses div0=3, div1=2 as in the suite."""
import json, sys
code = [json.loads(l) for l in open(sys.argv[1]) if json.loads(l)["task_id"] == "oc_sasc#5"][0]["code"]
ns = {}
exec(compile(code, "suite", "exec"), ns)
m = ns["Model"]()
ticks = []
for cyc in range(400):
    rst = 0 if cyc < 49 else 1
    if m.zero_h1 and not m.zero_h2:   # the suite's bit_tick for this edge
        ticks.append(cyc)
    m.step(rst, 3, 2, 0, 1, m.txd, 1, 0, 0, 0)
print("suite model bit ticks:", ticks, "spacing:", [b - a for a, b in zip(ticks, ticks[1:])])
