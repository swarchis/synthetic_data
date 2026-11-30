#!/bin/bash
# GATE 1 c, for each named design whose chosen break is in runs/gate1/<design>/broken_final/<file>: re-check
# behavior against the golden (diffcheck, every run must pass), place-and-route the broken version over 20 seeds,
# and run the same-seed determinism check on it (seeds 1 and 7, 3 runs each). Then print where the worst path
# runs. The gate table over all designs is suites/timing/experiments/gate1.py.
#
#   suites/timing/experiments/gate1_broken.sh gen_r2_opus [gen_r4_opus gen_r3_opus]
#
# Stops on the first failure (a break that fails diffcheck is not used).
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
cd "$ROOT"
G=suites/timing/runs/gate1
SEEDS20=1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20
for d in "$@"; do
  case $d in
    gen_r4_opus) f=gen_can.v ;;
    gen_r2_opus) f=gen_spiflash.v ;;
    gen_r3_opus) f=gen_timer.v ;;
    *) echo "unknown design $d"; exit 1 ;;
  esac
  echo "== $d $(date +%T) diffcheck"
  out=$(docker run --rm --network none -v "$ROOT":/work -w /work rtl-env \
        python3 scripts/diffcheck.py "$G/$d/broken_final/$f" "designs/$d/$f" "designs/$d" | tail -1) || true
  echo "$out"
  echo "$out" > "$G/$d/broken_diffcheck.json"
  python3 -c 'import json,sys; s=json.loads(sys.argv[1]); sys.exit(0 if s.get("status")=="pass" else 1)' "$out" \
    || { echo "$d: broken version fails diffcheck; stopping"; exit 1; }
  echo "== $d $(date +%T) broken, 20 seeds"
  docker run --rm --network none -v "$ROOT":/work:ro -v "$ROOT/$G":/g rtl-env-eda \
    python3 /work/suites/timing/grader/flow.py --design "/work/designs/$d" --rtl "/g/$d/broken_final/$f" \
      --out "/g/$d/broken20" --seeds "$SEEDS20" --mhz 100 --jobs 8
  echo "== $d $(date +%T) broken, same-seed determinism"
  docker run --rm --network none -v "$ROOT":/work:ro -v "$ROOT/$G":/g rtl-env-eda \
    python3 /work/suites/timing/grader/flow.py --design "/work/designs/$d" --rtl "/g/$d/broken_final/$f" \
      --out "/g/$d/broken_det" --seeds 1,7 --repeat 3 --mhz 100 --jobs 6
  python3 suites/timing/experiments/gate1.py --where "$G/$d/broken20" "$G/$d/broken_final/$f" "designs/$d/$f" \
    | python3 -c 'import json,sys; w=json.load(sys.stdin); s=w["seeds"][0]; print("changed", w["changed_ranges"], "in_injected", w["in_injected"], "| seed 1:", s["start"][:50], s["start_src"], "->", s["end"][:50], s["end_src"])'
  echo "== $d $(date +%T) done"
done
