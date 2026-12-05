#!/bin/bash
# hard_ab GATE 1 reruns after the step 2 review fixes. No paid call: the hard audit runs claude -p on the plan.
# The pre-fix outputs are kept beside the new ones (*_prefix, *_noundef, *_v1). Each step is timed in gate1_rerun.log.
#   1. the screen of check (d)'s 75 kill_runs 0 hard candidates (plain and -undef proofs, x-literal rule);
#   2. once test_audit.log ends in ALL OK: the hard audit with that screen, beside the screen of nov15's 8 kept
#      kill_runs 0 hard bugs (soundness), check (a) with --nov15-limit and check (b);
#   3. the certifier dry-run bug list, check (c)'s log from the final spend test, then GATE1.md.
# The medium audit (dryrun_descriptions/medium) is kept: it does not use the screen, and all 13 candidates are done.
#   nohup experiments/hard_ab/gate1_rerun.sh >/dev/null 2>&1 &
set -u
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$REPO" || exit 1
G=results/hard_ab/gate1
T=$G/tests
LOG=$G/gate1_rerun.log
D=designs_nov15/gen_r3_opus
B=experiments/nov15/bugs/gen_r3_opus
log() { echo "[$(date '+%F %T')] $*" >> "$LOG"; }
keep() {    # keep <path> <new name>: move a pre-fix output aside, never over another file
    if [ -e "$1" ]; then
        if [ -e "$2" ]; then log "STOP: $2 exists"; exit 1; fi
        mv "$1" "$2" && log "kept $1 as $2"
    fi
}
ends_ok() {   # ends_ok <log> <max minutes>: 0 once the log ends in ALL OK, 1 if it ends in FAILED or time runs out
    local i
    for ((i = 0; i < $2 * 6; i++)); do
        if [ -f "$1" ]; then
            tail -1 "$1" | grep -q '^ALL OK$' && return 0
            tail -1 "$1" | grep -q '^FAILED' && return 1
        fi
        sleep 10
    done
    return 1
}
log "start"
# test_reports.py hashes results/hard_ab (gate1/tests aside) before and after its run: touch nothing until it ends
ends_ok $T/reports/test_reports_final.log 30 || log "test_reports_final.log does not end in ALL OK (see it)"
keep $G/check_a $G/check_a_prefix
keep $G/check_b/current_gen_r7_opus.json $G/check_b/current_gen_r7_opus_prefix.json
keep $G/check_c/test_spend_guard.log $G/check_c/test_spend_guard_prefix.log
keep $G/check_d/screen.json $G/check_d/screen_noundef.json
keep $G/check_d/screen.log $G/check_d/screen_noundef.log
keep $G/check_d/screen_kept8.json $G/check_d/screen_kept8_noundef.json
keep $G/check_d/screen_kept8.log $G/check_d/screen_kept8_noundef.log
keep $G/check_d/audit $G/check_d/audit_noundef
keep $G/certify_dryrun_bugs.json $G/certify_dryrun_bugs_v1.json
keep $G/certify_dryrun_bugs.log $G/certify_dryrun_bugs_v1.log
keep $G/GATE1.md $G/GATE1_prefix.md
mkdir -p $G/check_a

log "screen (75) start"
python3 -B experiments/hard_ab/equiv_screen.py $D $B --queue-tier hard --jobs 3 --out $G/check_d/screen.json \
    > $G/check_d/screen.log 2>&1
rc=$?
log "screen (75) rc=$rc: $(tail -1 $G/check_d/screen.log)"
[ $rc -eq 0 ] || { log "STOP: the screen failed"; exit 1; }

if ends_ok $T/audit/test_audit.log 30; then
    log "hard audit start (test_audit.log: ALL OK)"
    python3 -B experiments/hard_ab/audit.py $D $B $G/check_d/audit --tier hard --screen $G/check_d/screen.json \
        --batch 4 --parallel 2 > /dev/null 2>&1 &
    U=$!
else
    log "test_audit.log does not end in ALL OK: no hard audit"
    U=
fi
log "screen (kept 8) start"
python3 -B experiments/hard_ab/equiv_screen.py $D $B --idx 16,98,240,144,103,315,288,290 --jobs 2 \
    --out $G/check_d/screen_kept8.json > $G/check_d/screen_kept8.log 2>&1
log "screen (kept 8) rc=$?: $(tail -1 $G/check_d/screen_kept8.log)"
log "check (a) start"
python3 -B experiments/hard_ab/tier_bugs.py killrate $D $G/check_a/gen_r3_opus --salt nov15-killrate --limit 30 \
    --jobs 2 --nov15-limit > $G/check_a/killrate.log 2>&1
log "check (a) rc=$?: $(tail -1 $G/check_a/killrate.log)"
python3 -B experiments/hard_ab/tier_bugs.py current gen_r7_opus $G/check_b/current_gen_r7_opus.json \
    > $G/check_b/current.log 2>&1
log "check (b) rc=$?"
if [ -n "$U" ]; then
    wait $U
    log "hard audit rc=$?: $(tail -1 $G/check_d/audit/audit.log)"
fi

python3 -B experiments/hard_ab/make_dryrun_bugs.py > $G/certify_dryrun_bugs.log 2>&1
log "dry-run bug list rc=$?: $(tail -1 $G/certify_dryrun_bugs.log)"
if ends_ok $T/spend/test_spend_guard_final.log 30; then
    cp $T/spend/test_spend_guard_final.log $G/check_c/test_spend_guard.log
    log "check (c): the final spend test's log copied"
else
    log "check (c): test_spend_guard_final.log does not end in ALL OK; nothing copied"
fi
python3 -B experiments/hard_ab/gate1_report.py > $G/GATE1.md 2> $G/gate1_report.err
log "GATE1.md rc=$?"
log "done"
