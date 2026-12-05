#!/bin/bash
# hard_ab certifier dry run (PREREG.md, "Certificates (S2, paid)"; GATE 1). PAID: run only after the user's yes.
# One chain: Luna and Terra each write witnesses for the dry-run bugs, attempt 1, a second ask (retries, and units
# the first never reached), the check, then attempt 2 for bugs whose attempt-1 witness failed, its second ask and
# check, then the report. One $3 budget over everything (certify.py's guard: worst case reserved before each request,
# ledger before and after each request).
# It stops (exit 1, before any later request) if both asks of an attempt fail, if a request is still in flight after
# them (an ask died while OpenAI was answering: run dryrun.sh again, and its first ask collects that request without
# sending it again; if it ends in an error, it is retried like any failed request), or if a check fails: attempt 2
# asks again only for checked witnesses, so an unchecked attempt would pass for a set of failed ones. Before any
# request, the log records the sha256 of the code, the prompt template, the bug list, and each bug's design files
# and mutant source.
# Every ask passes --budget $BUDGET, and an existing config.json is used only if it has this script's budget, models,
# prices, max_output, effort and bug list.
# Prices are 2x list: Luna $0.20/$1.00, Terra $2/$10 per million tokens (the runner's PRICE_IN/PRICE_OUT).
# .env is never read here: Docker passes it to the container (--env-file), as the runner does. The check runs the
# model-written tests with no .env, no key and no network: only scripts/, experiments/hard_ab/ and the bug list's
# design and bugs folders are mounted (read-only), the run dir read-only, and only $RUN/checks writable.
#   nohup experiments/hard_ab/dryrun.sh >/dev/null 2>&1 &
set -u
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$REPO" || exit 1
RUN=results/hard_ab/gate1/certify_dryrun
LOG=results/hard_ab/gate1/certify_dryrun.log
BUGS=results/hard_ab/gate1/certify_dryrun_bugs.json
BUDGET=3
MODELS=(openai:gpt-6-luna:0.2:1.0 openai:gpt-6.1-terra:2.0:10.0)
MAX_OUTPUT=24000
EFFORT=medium
echo "dryrun start $(date '+%F %T %Z')" >> "$LOG"
shasum -a 256 experiments/hard_ab/certify.py experiments/hard_ab/witness.py experiments/hard_ab/dryrun.sh \
    experiments/hard_ab/prompts/certify.md "$BUGS" scripts/llm.py scripts/run_testgen.py scripts/build_tasks.py \
    scripts/holes.py scripts/inject.py scripts/sim.py scripts/testgen.py scripts/grade.py >> "$LOG" 2>&1 || exit 1
python3 - "$BUGS" >> "$LOG" 2>&1 <<'EOF' || exit 1
import hashlib, json, sys
from pathlib import Path
files = []
for b in json.load(open(sys.argv[1])):
    d = Path(b["design"])
    top = json.load(open(d / "meta.json"))["top"]
    for f in (d / "spec.md", d / f"{top}.v", d / "meta.json", d / "diff.json", d / "tests" / "diff.json",
              Path(b["bugs"]) / "sources" / f"m{b['idx']:04d}.v"):
        if f.exists() and f not in files:
            files.append(f)
for f in files:
    print(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f}")
EOF
if [ ! -f "$RUN/config.json" ]; then
    python3 experiments/hard_ab/certify.py init "$RUN" --bugs "$BUGS" --model "${MODELS[0]}" --model "${MODELS[1]}" \
        --budget "$BUDGET" --max-output "$MAX_OUTPUT" --effort "$EFFORT" --jobs 4 >> "$LOG" 2>&1 || exit 1
fi
# never use an old config silently
python3 - "$RUN/config.json" "$BUGS" "$BUDGET" "$MAX_OUTPUT" "$EFFORT" "${MODELS[@]}" >> "$LOG" 2>&1 <<'EOF' || exit 1
import json, sys
config, bugs = json.load(open(sys.argv[1])), json.load(open(sys.argv[2]))
models = [(m.rsplit(":", 2)[0], {"price_in": float(m.rsplit(":", 2)[1]), "price_out": float(m.rsplit(":", 2)[2])})
          for m in sys.argv[6:]]
want = {"budget": float(sys.argv[3]), "models": models, "max_output": int(sys.argv[4]), "effort": sys.argv[5],
        "bugs": bugs}
have = dict(config, models=list(config["models"].items()))
bad = [k for k in want if have.get(k) != want[k]]
if bad:
    sys.exit(f"{sys.argv[1]} differs from dryrun.sh in: {', '.join(bad)}. Not using it: stopped before any request.")
print(f"{sys.argv[1]}: budget, models, prices, max_output, effort and bugs match dryrun.sh")
EOF
ask() {
    docker run --rm --env-file "$REPO/.env" --label hard_ab=certify -v "$REPO":/work:ro -v "$REPO/$RUN":/work/$RUN \
        -w /work rtl-env python3 experiments/hard_ab/certify.py ask "$RUN" --attempt "$1" --budget "$BUDGET" --yes \
        >> "$LOG" 2>&1
}
bug_dirs() {     # the design and bugs folders the bugs list names, each a plain folder path inside the repo
    python3 - "$BUGS" <<'EOF'
import json, os, re, sys
dirs = []
for b in json.load(open(sys.argv[1])):
    for d in (b["design"], b["bugs"]):
        plain = re.fullmatch(r"[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)*", d) and not set(d.split("/")) & {".", ".."}
        if not plain or not os.path.isdir(d):
            sys.exit(f"bugs list folder {d!r}: not a plain folder path inside the repo")
        if d not in dirs:
            dirs.append(d)
print("\n".join(dirs))
EOF
}
in_flight() {     # requests OpenAI created that have no "done" row yet; exit 3 if there are any
    python3 - "$RUN" <<'EOF'
import sys
sys.path.insert(0, "experiments/hard_ab")
from certify import Ledger
n = len(Ledger(sys.argv[1]).in_flight())
print(f"in flight: {n} requests")
sys.exit(3 if n else 0)
EOF
}
check() {
    local mounts=() d dirs
    dirs=$(bug_dirs 2>> "$LOG") || { echo "check: not run" >> "$LOG"; return 1; }
    for d in scripts experiments/hard_ab $dirs; do
        mounts+=(-v "$REPO/$d:/work/$d:ro")
    done
    mkdir -p "$RUN/checks"
    docker run --rm --network none --label hard_ab=certify "${mounts[@]}" -v "$REPO/$RUN:/work/$RUN:ro" \
        -v "$REPO/$RUN/checks:/work/$RUN/checks" -w /work rtl-env \
        python3 experiments/hard_ab/certify.py check "$RUN" >> "$LOG" 2>&1
}
for attempt in 1 2; do
    first=0; second=0
    ask "$attempt" || first=$?
    ask "$attempt" || second=$?     # sends what the first left: retries, and units it never reached (2 at most)
    if [ "$first" -ne 0 ] && [ "$second" -ne 0 ]; then
        echo "dryrun stopped: both asks of attempt $attempt failed (exit $first, $second) $(date '+%F %T %Z')" >> "$LOG"
        exit 1
    fi
    in_flight >> "$LOG" 2>&1 || { echo "dryrun stopped: attempt $attempt has requests still in flight after both asks" \
        "(exit $?); run dryrun.sh again to collect them $(date '+%F %T %Z')" >> "$LOG"; exit 1; }
    check || { echo "dryrun stopped: the attempt $attempt check failed (exit $?) $(date '+%F %T %Z')" >> "$LOG"; exit 1; }
done
python3 experiments/hard_ab/certify.py report "$RUN" >> "$LOG" 2>&1
echo "dryrun done $(date '+%F %T %Z')" >> "$LOG"
