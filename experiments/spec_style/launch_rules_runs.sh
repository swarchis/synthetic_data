#!/bin/bash
# Paid runs for the rules-only specs: Terra and Luna, 13 spec-only suites per chip, the same hidden bugs as the
# original-spec runs (grading is unchanged; only the spec text shown to the model differs).
# Usage, from the repository root:  experiments/spec_style/launch_rules_runs.sh <log_dir> <terra_cap> <luna_cap> seed...
# Each run has its own hard budget (prices at 2x list). Launches are 70 s apart: run folders are named by model
# and minute, so two runs of the same model must not start in the same minute.
set -u
L=$1; TC=$2; LC=$3; shift 3
mkdir -p "$L"
for s in "$@"; do
  docker run --rm --env-file .env -v "$(pwd)":/work -w /work rtl-env python3 scripts/run_testgen.py ask \
    --model openai:gpt-6.1-terra --price-in 2 --price-out 10 --budget "$TC" --mode suite --samples 13 \
    --seeds "$s" --spec-file "designs/$s/spec_rules.md" --yes > "$L/ask_terra_$s.log" 2>&1 &
  sleep 2
  docker run --rm --env-file .env -v "$(pwd)":/work -w /work rtl-env python3 scripts/run_testgen.py ask \
    --model openai:gpt-6-luna --price-in 0.2 --price-out 1 --budget "$LC" --mode suite --samples 13 \
    --seeds "$s" --spec-file "designs/$s/spec_rules.md" --yes > "$L/ask_luna_$s.log" 2>&1 &
  sleep 70
done
wait
