#!/bin/bash
# hard_ab step 4: generate the 16 designs (rounds 8 to 15), then write the summary. One chain, so nothing waits on
# a person. Start it detached:  nohup experiments/hard_ab/step4.sh >/dev/null 2>&1 &
# The runner calls setsid itself and keeps the Mac awake with caffeinate while it runs. FABLE_API_KEY is removed
# from its environment, so every Claude call goes through claude -p on the plan.
set -u
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$REPO" || exit 1
mkdir -p results/hard_ab
LOG=results/hard_ab/step4.log
echo "step4 start $(date '+%F %T %Z')" >> "$LOG"
env -u FABLE_API_KEY python3 experiments/gen_designs/runner.py run --stop-after install \
    --run-results hard_ab --max-limit-waits 24 >> experiments/gen_designs/nohup.out 2>&1
echo "runner exit $? $(date '+%F %T %Z')" >> "$LOG"
python3 experiments/hard_ab/step4_summary.py > results/hard_ab/step4_summary.md 2>> "$LOG"
echo "step4 done $(date '+%F %T %Z')" >> "$LOG"
