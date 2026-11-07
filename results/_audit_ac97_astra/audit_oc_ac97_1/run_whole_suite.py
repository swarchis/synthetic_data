"""Run the whole patched suite oc_ac97#1 on golden the way the grader does (testgen.run_test: no test
filter, 120 s limit, minimal environment).

    docker run --rm --network none -v "$(pwd)":/work -w /work rtl-env \
        python3 results/_audit_ac97_astra/audit_oc_ac97_1/run_whole_suite.py \
        results/testgen_openai-gpt-6-astra_20261107-0852 results/_audit_ac97_astra/audit_oc_ac97_1/patches.json

Run only inside the rtl-env container with --network none (model-written code).
"""

import json
import sys
import time
from pathlib import Path

ROOT = Path("/work")
sys.path.insert(0, str(ROOT / "scripts"))
from testgen import _ports, run_test  # noqa: E402

UID = "oc_ac97#1"


def main():
    run, patches = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text())
    ans = {json.loads(l)["task_id"]: json.loads(l) for l in (run / "answers.jsonl").read_text().splitlines()}[UID]
    code = ans["code"]
    n = 0
    for key, pairs in patches.items():
        if key.split("|")[0] != UID:
            continue
        for old, new in pairs:
            assert code.count(old) == 1, f"{key}: patch text found {code.count(old)} times: {old[:60]!r}"
            code = code.replace(old, new)
            n += 1
    task = ROOT / "tasks" / ans["prompt_task"]
    top, _, _ = _ports(task)
    t0 = time.time()
    r = run_test((task / "golden.v").read_text(), code, top)
    print(f"whole suite {UID} with {n} patch(es) on golden: status={r['status']} "
          f"passed={r['passed']} failed={r['failed']} wall={time.time() - t0:.1f}s")
    if r["status"] != "pass":
        print(r["log"][-2000:])


if __name__ == "__main__":
    main()
