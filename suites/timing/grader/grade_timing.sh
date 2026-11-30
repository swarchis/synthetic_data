#!/bin/bash
# Grade one timing-closure attempt.
#
#   suites/timing/grader/grade_timing.sh <task dir with task.json> <agent workspace> <out dir>
#
# Copies only the task's whitelisted .v files (regular files, no symlinks) out of the agent workspace, then
# runs the two grader stages, each in a fresh rtl-env-eda container with --network none, limited memory, CPUs
# and processes, and every input mounted read-only:
#   timing    scan, synthesis in the grader's IO ring, clock check, LUT floor, nextpnr on the hidden seeds, score
#   function  hidden differential check on the RTL and on the gate-level netlist (candidate code runs here only)
# and merges both into <out dir>/result.json with the image id and sha256 of every input.
# The golden comes from designs/<design> unless task.json names "golden_dir" (relative to the repo).
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
TASK=$(cd "$1" && pwd)
WS=$(cd "$2" && pwd)
mkdir -p "$3"
OUT=$(cd "$3" && pwd)
IMAGE=${RTL_ENV_EDA_IMAGE:-rtl-env-eda}
IMAGE_ID=$(docker image inspect "$IMAGE" --format '{{.Id}}')
GOLDEN=$(python3 -c 'import json,sys; t=json.load(open(sys.argv[1])); print(t.get("golden_dir") or "designs/"+t["design"])' "$TASK/task.json")
GOLDEN=$ROOT/$GOLDEN
STAGE=$(mktemp -d "${TMPDIR:-/tmp}/tgrade_stage.XXXXXX")
trap 'rm -rf "$STAGE"' EXIT
rm -rf "$OUT/timing" "$OUT/function" "$OUT/result.json"
mkdir -p "$OUT/timing" "$OUT/function"

# whitelisted files only; anything else in the workspace is never seen by the grader
python3 - "$TASK/task.json" "$WS" "$STAGE" <<'EOF'
import json, os, shutil, stat, sys
task, ws, stage = json.load(open(sys.argv[1])), sys.argv[2], sys.argv[3]
for f in task["files"]:
    if os.path.basename(f) != f or f.startswith("."):
        sys.exit(f"bad whitelisted name {f!r}")
    p = os.path.join(ws, f)
    try:
        st = os.lstat(p)
    except FileNotFoundError:
        continue                         # the timing stage reports it missing
    if stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_size <= 4_000_000:   # no symlinks, no hard links
        shutil.copyfile(p, os.path.join(stage, f))
EOF

LIMITS=(--rm --network none --memory 6g --cpus 8 --pids-limit 1024 -e RTL_ENV_SCRIPTS=/scripts
        -e RTL_ENV_IMAGE_ID="$IMAGE_ID" -v "$ROOT/suites/timing/grader":/grader:ro -v "$ROOT/scripts":/scripts:ro
        -v "$GOLDEN":/golden:ro -v "$TASK":/task:ro -v "$STAGE":/agent:ro)
ARGS=(--task /task/task.json --golden /golden --agent /agent --out /out)
docker run "${LIMITS[@]}" -v "$OUT/timing":/out "$IMAGE" python3 /grader/grade_timing.py timing "${ARGS[@]}" \
  > "$OUT/timing/stdout.txt" 2>&1 || true
docker run "${LIMITS[@]}" -v "$OUT/function":/out "$IMAGE" python3 /grader/grade_timing.py function "${ARGS[@]}" \
  > "$OUT/function/stdout.txt" 2>&1 || true
python3 "$ROOT/suites/timing/grader/grade_timing.py" merge --out "$OUT"
