#!/bin/bash
# Gate checks for one generated design, in the rtl-env container with no network.
#   check_design.sh <sandbox_dir> <seed> <top> <pins>      pins: name:in|out:bits,...
# Env: GEN_MODE (container label, default run), GEN_CHECK_JOBS (parallel simulations, default 8).
# The sandbox is mounted read-only, scripts/ read-only, work happens inside the container.
# Exit 0 only on pass. Hard limit 20 minutes. Each sandbox's check.sh calls this file;
# the runner calls it directly for the gates, so an edited sandbox copy can never pass a gate.
set -u
SB="$1"; SEED="$2"; TOP="$3"; PINS="$4"
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
NAME="gencheck_${SEED}_$$_${RANDOM}"
DPID=""; WPID=""
cleanup() {
  docker kill "$NAME" >/dev/null 2>&1
  [ -n "$DPID" ] && kill "$DPID" 2>/dev/null
  [ -n "$WPID" ] && kill "$WPID" 2>/dev/null
}
trap 'cleanup; exit 143' INT TERM
trap cleanup EXIT
# The container runs in the background and this script waits for it, so a signal runs the trap at once
# (bash defers traps while a foreground command runs) and the container is killed by name.
docker run --rm --name "$NAME" --label gen_designs=check --label "gen_seed=$SEED" --label "gen_mode=${GEN_MODE:-run}" \
  --network none -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$SB":/sandbox:ro -v "$REPO/scripts":/work/scripts:ro -v "$HERE/check_inner.py":/check/check_inner.py:ro \
  rtl-env timeout 1200 python3 /check/check_inner.py "$SEED" "$TOP" --pins "$PINS" --jobs "${GEN_CHECK_JOBS:-8}" &
DPID=$!
( sleep 1260; docker kill "$NAME" ) >/dev/null 2>&1 &
WPID=$!
wait "$DPID"
rc=$?
DPID=""
if [ $rc -eq 124 ] || [ $rc -eq 137 ]; then
  echo "RESULT: FAIL: the check did not finish within 20 minutes (shorten diff.json cycles/runs or lower meta.json build.presample_per_op)"
fi
exit $rc
