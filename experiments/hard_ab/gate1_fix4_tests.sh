#!/bin/bash
# hard_ab GATE 1: run the tests of the second, third and fourth reviews' fixes (fix3, fix4 and the fourth review's
# added checks), on the new code and on the code before the second and the third reviews' fixes, one after another,
# each into its own log under results/hard_ab/gate1/tests/. Free: no model or API call.
#   experiments/hard_ab/gate1_fix4_tests.sh
# Each log starts with a header: the time, git HEAD, the command, and the sha256 of the test file and of the code under
# test (for a Docker test, as the container sees each file too: Docker Desktop can show a container an older copy of
# a file just written). results/hard_ab/gate1/tests/fix4_tests.log gets one line per test: exit status, ok and FAIL
# counts, and the last line. The old code is kept in tests/pre_fix3_code/ (and tests/reports/pre_fix3_code/ for
# test_reports, which loads three scripts from one folder) and tests/pre_fix4_code/; tests/audit/mutants/ holds two
# copies of the new audit.py with the call name alone as a label, one in ./check.sh only and one in container_label;
# tests/spend/mutants/ holds three copies of the new witness.py with one change each (no scan of the first two lines
# for a coding declaration, that scan's lines split at \r and form feeds too, no utf-8-<name> branch).
set -u
# The first git on PATH that runs. Here /usr/local/bin/git is an x86_64 build that this Mac cannot run (no Rosetta),
# and bash finds it before /usr/bin/git (the user's zsh aliases git to /usr/bin/git).
GIT=
for g in $(type -ap git) /usr/bin/git; do "$g" --version >/dev/null 2>&1 && { GIT=$g; break; }; done
[ -n "$GIT" ] || { echo "gate1_fix4_tests.sh: no git that runs" >&2; exit 1; }
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$REPO" || exit 1
T=results/hard_ab/gate1/tests
H=experiments/hard_ab
OLD=$T/pre_fix3_code
OLD4=$T/pre_fix4_code
SUM=$T/fix4_tests.log
DOCKER_TEST=(docker run --rm --network none -v "$REPO/scripts":/work/scripts:ro -v "$REPO/$H":/work/$H:ro
             -v "$REPO/results/hard_ab":/work/results/hard_ab:ro)

header() {    # header <log> <command text> <files...>
    local log=$1 cmd=$2; shift 2
    { echo "# $(date '+%F %T %Z'); git HEAD $("$GIT" rev-parse --short HEAD); command: $cmd"
      shasum -a 256 "$@" | sed 's/^/# sha256 /'; } > "$log"
}
summary() {   # summary <name> <log> <rc>
    local ok fail
    ok=$(grep -c '^ok ' "$2"); fail=$(grep -c '^FAIL ' "$2")    # not the closing FAILED: line
    echo "[$(date '+%F %T %Z')] $1: exit $3, $ok ok, $fail FAIL; last line: $(tail -1 "$2")" >> "$SUM"
}
host_test() { # host_test <name> <log> <files to hash> -- <command...>
    local name=$1 log=$2; shift 2
    local files=(); while [ "$1" != "--" ]; do files+=("$1"); shift; done; shift
    header "$log" "$*" "${files[@]}"
    "$@" >> "$log" 2>&1
    local rc=$?
    summary "$name" "$log" "$rc"
}
docker_test() {  # docker_test <name> <log> <files to hash> -- <docker args...> -- <command...>
    local name=$1 log=$2; shift 2
    local files=(); while [ "$1" != "--" ]; do files+=("$1"); shift; done; shift
    local dargs=(); while [ "$1" != "--" ]; do dargs+=("$1"); shift; done; shift
    header "$log" "${DOCKER_TEST[*]} ${dargs[*]} -w /work rtl-env $*" "${files[@]}"
    local f
    for f in "${files[@]}"; do
        echo "# sha256 in the container $("${DOCKER_TEST[@]}" -w /work rtl-env sha256sum "/work/$f" | cut -d' ' -f1) $f" >> "$log"
    done
    "${DOCKER_TEST[@]}" "${dargs[@]}" -w /work rtl-env "$@" >> "$log" 2>&1
    local rc=$?
    summary "$name" "$log" "$rc"
}

echo "[$(date '+%F %T %Z')] gate1_fix4_tests start; $(shasum -a 256 $H/gate1_fix4_tests.sh)" >> "$SUM"

host_test test_certify_check $T/spend/test_certify_check_fix4.log \
    $H/test_certify_check.py $H/certify.py $H/dryrun.sh $H/witness.py -- \
    python3 -B $H/test_certify_check.py
host_test test_certify_check_on_pre_fix4_code $T/spend/test_certify_check_fix4_on_pre_fix4_code.log \
    $H/test_certify_check.py $H/certify.py $OLD4/dryrun.sh $OLD4/witness.py -- \
    python3 -B $H/test_certify_check.py --dryrun $OLD4/dryrun.sh --witness $OLD4/witness.py
host_test test_certify_check_on_pre_fix3_code $T/spend/test_certify_check_fix4_on_pre_fix3_code.log \
    $H/test_certify_check.py $OLD/certify.py $OLD/dryrun.sh $OLD/witness.py -- \
    python3 -B $H/test_certify_check.py --certify $OLD/certify.py --dryrun $OLD/dryrun.sh --witness $OLD/witness.py

for m in witness_no_scan witness_scan_splitlines witness_no_utf8_suffix; do
    host_test "test_certify_check_on_mutant_$m" "$T/spend/test_certify_check_fix4_mutant_${m#witness_}.log" \
        $H/test_certify_check.py $H/certify.py $H/dryrun.sh $T/spend/mutants/$m.py -- \
        python3 -B $H/test_certify_check.py --witness $T/spend/mutants/$m.py
done

docker_test test_spend_guard $T/spend/test_spend_guard_fix4.log \
    $H/test_spend_guard.py $H/certify.py $H/witness.py -- \
    --label hard_ab_test=spend -v "$REPO/designs_nov15/gen_r3_opus":/work/designs_nov15/gen_r3_opus:ro -- \
    python3 -B $H/test_spend_guard.py
docker_test test_reports $T/reports/test_reports_fix4.log \
    $H/test_reports.py $H/gate1_report.py $H/certify.py $H/freeze.py $H/make_dryrun_bugs.py -- \
    --label hard_ab_test=reports -- \
    python3 -B $H/test_reports.py
docker_test test_reports_on_pre_fix3_code $T/reports/test_reports_fix4_on_pre_fix3_code.log \
    $H/test_reports.py $T/reports/pre_fix3_code/gate1_report.py $T/reports/pre_fix3_code/freeze.py \
    $T/reports/pre_fix3_code/make_dryrun_bugs.py -- \
    --label hard_ab_test=reports -e HARD_AB_CODE=/work/$T/reports/pre_fix3_code -- \
    python3 -B $H/test_reports.py

host_test test_audit $T/audit/test_audit_fix4.log $H/test_audit.py $H/audit.py $H/witness.py -- \
    python3 -B $H/test_audit.py
host_test test_audit_on_pre_fix3_code $T/audit/test_audit_fix4_on_pre_fix3_code.log \
    $H/test_audit.py $OLD/audit.py -- \
    python3 -B $H/test_audit.py --audit-py $OLD/audit.py
for m in audit_checksh_label_callname audit_container_label_callname; do
    host_test "test_audit_on_mutant_$m" "$T/audit/test_audit_fix4_mutant_${m#audit_}.log" \
        $H/test_audit.py $T/audit/mutants/$m.py -- \
        python3 -B $H/test_audit.py --audit-py $T/audit/mutants/$m.py
done
echo "[$(date '+%F %T %Z')] gate1_fix4_tests done" >> "$SUM"
