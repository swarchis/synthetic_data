#!/bin/bash
# Step 4 chain: Claude Code (Opus 5.5, medium) answers the exported requests, then grading, then per-test
# failure messages for suites that fail on the correct design. Each stage starts when the previous one ends.
set -u
cd /Users/swarchisk./Downloads/rtl-env || exit 1
S=experiments/pilot_prep/step4

grade_and_detail() {
    # Grade only what was attempted (expected_manifest.json, written by the runner), in the offline container.
    mkdir -p $S/graded
    docker run --rm --network none --memory 8g --pids-limit 1024 -v "$(pwd)/scripts":/work/scripts:ro \
        -v "$(pwd)/tasks":/work/tasks:ro -v "$(pwd)/tasks_gen":/work/tasks_gen:ro -v "$(pwd)/$S/returned":/in:ro \
        -v "$(pwd)/$S/expected_manifest.json":/expected/manifest.json:ro -v "$(pwd)/$S/graded":/out \
        rtl-env python3 scripts/handoff.py grade --in /in --expected /expected/manifest.json --out /out \
        --label claude-opus-5-5 > $S/grade.log 2>&1
    echo "grade done rc=$? $(date '+%F %T')"
    # Per-test failure messages for suites that fail on the correct design, one file per run folder.
    for run in $S/graded/*/; do
        name=$(basename $run)
        docker run --rm --network none -v "$(pwd)/scripts":/work/scripts:ro -v "$(pwd)/tasks":/work/tasks:ro \
            -v "$(pwd)/tasks_gen":/work/tasks_gen:ro -v "$(pwd)/$S/graded":/out:ro \
            -v "$(pwd)/experiments/gen_designs/golden_detail.py":/gd/gd.py:ro \
            rtl-env python3 /gd/gd.py /out/$name > $S/graded/golden_detail_$name.json 2> $S/golden_detail_$name.err
        echo "golden detail $name done rc=$? $(date '+%F %T')"
    done
}

if [ "${1:-}" = "grade" ]; then grade_and_detail; exit; fi
echo "agent start $(date '+%F %T')"
python3 experiments/pilot_prep/run_claude_agent.py --export $S/export --out $S/returned --jobs 3 \
    --model claude-opus-5-5 --effort medium
echo "agent done $(date '+%F %T')"
grade_and_detail   # defined above; run grading alone with: bash experiments/pilot_prep/step4_chain.sh grade
