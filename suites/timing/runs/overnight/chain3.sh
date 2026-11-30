#!/bin/bash
# Overnight chain 3: verify each break agent's output as it finishes, then combine, emit, calibrate, report.
cd /Users/swarchisk./Downloads/rtl-env
J=/Users/swarchisk./.claude/projects/-Users-swarchisk--Downloads-rtl-env/d585e866-5242-44ba-9716-b7543cc59f06/subagents/workflows/wf_79037358-ed7/journal.jsonl
L=suites/timing/runs/overnight
done_labels=""
echo "start $(date +%T)"
while :; do
  labels=$(python3 - "$J" <<'PY'
import json, sys
lab, out = {}, []
for l in open(sys.argv[1]):
    r = json.loads(l)
    if r.get("type") == "started": lab[r["agentId"]] = r["label"].replace("brk:", "")
    if r.get("type") == "result" and r["agentId"] in lab: out.append(lab[r["agentId"]])
print(" ".join(out))
PY
)
  for lb in $labels; do
    case " $done_labels " in *" $lb "*) continue ;; esac
    echo "== verify $lb $(date +%T)"
    python3 suites/timing/make_timing_tasks.py verify --labels $lb --jobs 4 2>&1 | tail -4
    done_labels="$done_labels $lb"
  done
  n=$(echo $done_labels | wc -w | tr -d ' ')
  [ "$n" -ge 9 ] && break
  sleep 30
done
echo "== combine $(date +%T)"; python3 suites/timing/make_timing_tasks.py combine --jobs 6 2>&1 | tail -40
echo "== emit $(date +%T)"; python3 suites/timing/make_timing_tasks.py emit 2>&1 | tail -70
echo "== calibrate broken $(date +%T)"; python3 suites/timing/calibrate.py broken --jobs 8 2>&1 | tail -80
echo "== calibrate target $(date +%T)"; python3 suites/timing/calibrate.py target 2>&1 | tail -70
echo "== gradetime $(date +%T)"; python3 suites/timing/calibrate.py gradetime --jobs 3 2>&1 | tail -70
echo "== report $(date +%T)"; python3 suites/timing/gate3_report.py 2>&1 | tail -5
echo "done $(date +%T)"
