"""Apply patches to the model's suite oc_sasc#10 (run testgen_openai-gpt-6.1-terra_20261107-0906), run ONE test
on golden, and print every log line that contains DIAG, Error or assert (patch_rerun.py only shows 600 chars).
Model-written code: run only in the no-network container, with .env masked by an empty file:

    docker run --rm --network none -v "$(pwd)":/work \
        -v "$(pwd)/results/_audit_sasc_batch2/0906_oc_sasc_10/empty_env":/work/.env:ro -w /work rtl-env \
        python3 results/_audit_sasc_batch2/0906_oc_sasc_10/rerun_log.py <patches.json> '<test name>'
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
from patch_rerun import rerun  # noqa: E402

RUN = ROOT / "results" / "testgen_openai-gpt-6.1-terra_20261107-0906"


def main():
    patches = json.loads(Path(sys.argv[1]).read_text())
    test = sys.argv[2]
    ans = [json.loads(l) for l in (RUN / "answers.jsonl").read_text().splitlines()]
    a = [x for x in ans if x["task_id"] == "oc_sasc#10"][0]
    r = rerun(a, test, patches.get(f"oc_sasc#10|{test}", []))
    print("status:", r["status"])
    for line in r["log"].splitlines():
        if any(k in line for k in ("DIAG", "Error", "assert", "FAIL", "PASS")):
            print(line.rstrip()[:600])


if __name__ == "__main__":
    main()
