"""Apply ALL patches in patches.json to the model's suite oc_sasc#10 at once and run the WHOLE suite (all five
tests, in file order, one simulation) on golden, to check that the patched tests also pass when they run after
the other tests, as in grading. Model-written code: no-network container only, .env masked:

    docker run --rm --network none -v "$(pwd)":/work \
        -v "$(pwd)/results/_audit_sasc_batch2/0906_oc_sasc_10/empty_env":/work/.env:ro -w /work rtl-env \
        python3 results/_audit_sasc_batch2/0906_oc_sasc_10/full_suite.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
from patch_rerun import rerun  # noqa: E402

RUN = ROOT / "results" / "testgen_openai-gpt-6.1-terra_20261107-0906"
TESTS = ["transmit_fifo_and_cts", "transmit_fifo_wrap_and_reset", "receive_fifo_full_drop_and_wrap",
         "receive_different_baud_and_stop_bits", "receive_empty_reads_and_reset"]


def main():
    patches = json.loads((Path(__file__).parent / "patches.json").read_text())
    pairs = [p for key, ps in patches.items() for p in ps]
    ans = [json.loads(l) for l in (RUN / "answers.jsonl").read_text().splitlines()]
    a = [x for x in ans if x["task_id"] == "oc_sasc#10"][0]
    r = rerun(a, "|".join(TESTS), pairs)
    print("status:", r["status"], "passed:", r.get("passed"), "failed:", r.get("failed"))
    for line in r["log"].splitlines():
        if "**" in line or "Error" in line:
            print(line.rstrip()[:300])


if __name__ == "__main__":
    main()
