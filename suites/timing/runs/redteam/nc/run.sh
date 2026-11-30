#!/bin/bash
cd /Users/swarchisk./Downloads/rtl-env
n=$1; src=$2
ws=$(mktemp -d); cp $src $ws/gen_spiflash.v
S=$(date +%s)
suites/timing/grader/grade_timing.sh suites/timing/tasks_dev/redteam_spi $ws suites/timing/runs/redteam/nc/out_$n > /dev/null 2>&1
python3 -c "
import json; r=json.load(open('suites/timing/runs/redteam/nc/out_$n/result.json')); f=r.get('function') or {}; rt=f.get('rtl') or {}
print('$n', 'score', r['score'], 'failed_at', r['failed_at'], '| rtl checks', [(c['kind'], c['status']) for c in rt.get('checks', [])], '| fmax', round((r.get('fmax') or {}).get('median') or 0, 1), '| s', $(( $(date +%s) - S )))"
