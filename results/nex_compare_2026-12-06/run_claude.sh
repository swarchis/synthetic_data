#!/bin/sh
# Claude Code baselines for the NEX comparison on request oc_ac97-0 (2026-12-06).
# Two agents answer the identical request in parallel (Opus 5.5 and Fable 5.2, claude -p on the subscription, sandboxed
# by experiments/pilot_prep/run_claude_agent.py); then each answer is graded, one grading at a time, in the offline
# rtl-env container by scripts/handoff.py grade against the copy of what NEX was sent (sent/).
REPO=/Users/swarchisk./Downloads/rtl-env
R=$REPO/results/nex_compare_2026-12-06
cd "$REPO" || exit 1

agent() {   # label model
  /usr/local/bin/python3 experiments/pilot_prep/run_claude_agent.py --export "$R/sent" --out "$R/$1/returned" \
    --model "$2" --effort medium --jobs 1 > "$R/$1.runner.out" 2>&1
  echo "$(date +%H:%M:%S) $1 agent exit $?"
}

grade() {   # label
  docker run --rm --network none --memory 8g --pids-limit 1024 --label nex_compare=grade \
    -v "$REPO/scripts":/work/scripts:ro -v "$REPO/tasks":/work/tasks:ro -v "$REPO/tasks_gen":/work/tasks_gen:ro \
    -v "$R/$1/returned":/in:ro -v "$R/sent":/expected:ro -v "$R/$1/graded":/out \
    rtl-env python3 scripts/handoff.py grade --in /in --expected /expected --out /out --label "$1" --jobs 6 \
    > "$R/$1.grade.out" 2>&1
  echo "$(date +%H:%M:%S) $1 grade exit $?"
}

echo "$(date +%H:%M:%S) start"
agent claude_opus claude-opus-5-5 &
agent claude_fable claude-fable-5-2 &
wait
grade claude_opus
grade claude_fable
echo "$(date +%H:%M:%S) done"
