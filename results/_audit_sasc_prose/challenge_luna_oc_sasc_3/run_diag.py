"""Like scripts/patch_rerun.py, but also prints the DIAG lines the instrumented patches log.
Run only in the no-network container (it runs model-written code):
    docker run --rm --network none -v "$(pwd)":/work -w /work rtl-env \\
        python3 results/_audit_sasc_prose/challenge_luna_oc_sasc_3/run_diag.py <patches.json>
"""
import json
import sys
from pathlib import Path

ROOT = Path("/work")
sys.path.insert(0, str(ROOT / "scripts"))
from patch_rerun import rerun  # noqa: E402

RUN = ROOT / "results/testgen_openai-gpt-6-luna_20261107-0815"
answers = {json.loads(l)["task_id"]: json.loads(l) for l in (RUN / "answers.jsonl").read_text().splitlines()}
patches = json.loads(Path(sys.argv[1]).read_text())
for key, pairs in patches.items():
    uid, test = key.split("|")
    r = rerun(answers[uid], test, pairs)
    print(f"{r['status']:5} {uid} {test} passed={r['passed']} failed={r['failed']}")
    for line in r["log"].splitlines():
        if "DIAG" in line or "Error" in line or "assert" in line:
            print("   ", line.strip()[:1500])
