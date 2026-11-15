"""Extract each golden-failing suite into triage/<tag>/ with grading's Makefile and golden design."""
import json, sys
from pathlib import Path
sys.path.insert(0, "scripts")
from testgen import MAKEFILE
RUNS = {
 "tp0": "results/gen/run2/probe/gen_r4_opus/v2_p0/testgen_openai-gpt-6.1-terra_20261115-1344",
 "tp1": "results/gen/run2/probe/gen_r4_opus/v2_p1/testgen_openai-gpt-6.1-terra_20261115-1351",
 "fp":  "results/gen/run2/cprobe/gen_r4_opus/v2/testgen_claude-code-claude-fable-5-2_20261115-0556",
 "tf":  "results/gen/run2/final/gen_r4_opus/terra/testgen_openai-gpt-6.1-terra_20261115-1924",
 "of":  "results/gen/run2/final/gen_r4_opus/opus/testgen_claude-code-claude-opus-5-5_20261115-1124",
}
out = Path("experiments/gen_designs/audit/gen_r4_opus/triage")
index = {}
golden = Path("designs/gen_r4_opus/gen_can.v").read_text()
for tag, run in RUNS.items():
    run = Path(run)
    ans = {json.loads(l)["task_id"]: json.loads(l) for l in (run/"answers.jsonl").read_text().splitlines()}
    for l in (run/"results.jsonl").read_text().splitlines():
        r = json.loads(l)
        if not r.get("golden_failed"): continue
        n = r["task_id"].split("#")[1]
        d = out/f"{tag}{n}"; d.mkdir(exist_ok=True)
        (d/"Makefile").write_text(MAKEFILE.format(top="gen_can"))
        (d/"design.v").write_text(golden)
        (d/"test_dut.py").write_text(ans[r["task_id"]]["code"])
        index[f"{tag}{n}"] = {"run": str(run), "task_id": r["task_id"], "golden_failed": r["golden_failed"]}
(out/"index.json").write_text(json.dumps(index, indent=1))
print(len(index), sum(len(v["golden_failed"]) for v in index.values()))
