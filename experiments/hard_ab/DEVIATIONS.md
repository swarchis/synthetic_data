# hard_ab: deviations and decisions after PREREG.md was hashed

PREREG.md was hashed in FROZEN.md at step 1, so it is not edited. Entries 1 to 7 and "Open" need the user's ok at
GATE 1, before the tooling freeze; entry 8, written at step 5, needs it at GATE 2 (this sentence was fixed after step
5: it said every entry needs the ok at GATE 1). The numbers come from `results/hard_ab/gate1/GATE1.md`, the files it
names, and the files each entry names.

## 1. Kill-rate time limit (PREREG item 4)

- **PREREG says:** "the diff.json timeout (30 s if none), scaled by the ratio of run lengths, times 3", and calls
  that nov15's.
- **nov15's code did something else.** It overwrote diff.json's runs and cycles before taking the ratio, so the ratio
  was always 1 and the limit was 3 x T.
- **Decision (the user's yes, 2026-12-04):** follow the PREREG text. The limit is
  `int(T x (200 x 1500) / (runs_d x cycles_d) x 3)`, with runs_d and cycles_d the diff.json's own values.
  `tier_bugs.py killrate --nov15-limit` keeps 3 x T, and check (a) uses it to reproduce nov15.
- **Cost, against nov15-style limits on the 16 designs_dec04 designs:** higher on 12 (up to 7.8x: gen_r10_opus,
  6986 s against 900 s), equal on gen_r14_fable, and 4 to 7% lower on gen_r10_fable, gen_r11_fable and gen_r11_opus
  (table: `results/hard_ab/gate1/tests/screen/time_limits.txt`). A mutant that times out, and times out again on the
  retry at 4x, holds one job slot for 5x the limit: 9.7 h on gen_r10_opus.
- **For scale:** nov15's gen_r3_opus run, at nov15's 75 s limit, retried 75 of 369 candidates after a timeout, and 2
  timed out again. The PREREG limit for that design is 468 s.
- **No floor:** tiny smoke settings get limits near 0 s. Only the frozen 200 x 1500 is used.

## 2. Equivalence screen and x (PREREG item 7)

- **PREREG says:** equiv_make, equiv_simple and equiv_induct with a fixed `-seq`; a mutant is equivalent only when
  every remaining match point is proven.
- **Problem:** without `-undef`, Yosys reads x constants as 0. The diff test runs Icarus: a mutant x where golden is
  defined is a kill, and `if (x)` takes the else branch. So the screen could call equivalent a mutant the diff test
  can kill.
- **Rule added:** a mutant is equivalent only if all three hold:
  1. neither source has an x or z literal (casez and casex wildcard labels excepted);
  2. the proof passes as before, without `-undef` (the same Yosys script as before the change);
  3. the proof passes again with `-undef` (it runs only when 2 passed).
- **Effect:** for the same Yosys outcomes, the rule can only move candidates from equivalent to unproven, so more go
  to the audit. A round cut at 300 s, or a Docker error, depends on load and can differ between two runs, in either
  direction. In GATE 1 no round timed out, and 0 of 75 verdicts changed against the screen without `-undef`.
- **What GATE 1 exercised:** the soundness check (nov15's 8 kept bugs) stopped at the plain proof on all 8, so it
  tests the plain proof only. In the 75-candidate screen, the `-undef` proof ran on the 65 that passed the plain
  proof, and all 65 passed it. The x-literal rule stopped none.
- **Known gap:** an x with no literal behind it (an out-of-range select, a division by zero, a register read before
  its first write) that feeds an if or case in a way both proofs miss. `test_screen.py` reports 3 such toys; the diff
  test kills each.
- **Exposure:** in the raw designs_dec04 output, only gen_r10_opus has an x literal in golden: 2 lines of forced-x
  logic marked "DEBUG PROBE (temporary)". Step 5's structural check bans forced-X logic, so they may be gone before
  any bug set is built. If they stay, every kill_runs 0 hard candidate of gen_r10_opus goes to the audit unproven.
  (Added after step 5: they are gone, before any designs_dec04 bug set was built. gen_r10_opus's fix round 1 removed
  the probe (`SPEC_CHANGES.md`, D1), and equiv_screen.py's xz_literal now finds no x or z literal in any of the 16
  designs_dec04 goldens. The only `?` digits left are casez wildcard labels in gen_r10_opus's gen_lin.v (lines 293 to
  299), which condition 1 above excepts.)
- **To be recorded in FROZEN.md at the tooling freeze:** `-seq 5`, 300 s per round, at most 25 rounds per proof (50
  per candidate), the three rules, and equiv_screen.py's sha256.

## 3. Verilator (PREREG item 3): a GATE 1 decision, as PREREG asks

- Verilator is not usable in rtl-env: cocotb 2.1.0 needs Verilator 5.036 or later, and the image has 5.020
  (`results/hard_ab/gate1/verilator.log`).
- So every blocking_assign candidate is dropped from the tiered sets (`tier_bugs.py queue --drop-op
  blocking_assign`). To be recorded in FROZEN.md at the tooling freeze.

## 4. Audit (PREREG items 8 and 9)

PREREG says: each candidate gets one valid audit; only a failed or unparseable audit call is retried, at most 2
times. The auditor sees spec.md, the RTL and the mutant's diff. Added:

- **The sandbox holds more:** the full mutant sources, RULES.md (the suite's test rules and skeleton, so the auditor
  can write a witness) and ./check.sh, which runs the auditor's witness on golden and on the mutant and prints the
  results. The harness reruns every witness itself. The file tools are confined to the call's sandbox
  (`claude -p --restricted`), and Bash runs only ./check.sh.
- **Calls that cost no try:**
  - a plan usage limit (the next call waits 30 minutes; the run stops after 8 such waits);
  - an authentication failure;
  - a call that fails the model check (another model did the work; its records are not used and the run stops);
  - a call the harness failed to run or record (a harness error; the run stops);
  - a failed call with no model output and no records (as in the 2026-12-04 connection drop);
  - candidates left without a record by a forced stop.

  A timed-out call is a try.
- **Docker during a call:** if Docker fails during a call, the call counts for nothing. None of its records is used,
  keep records included, it costs no try, and the run stops.
  - audit.py checks Docker at start, before each call, every 30 s while calls run, when each call ends and before
    each harness check. Each check is docker info, the image, and a trivial docker run.
  - The sandbox's ./check.sh notes the Docker failures it can see: docker info failing before the run, docker run
    exiting 125 to 127 (Docker's own errors), a failed run that created no container, and docker info failing right
    after a failed run. A container killed by a signal (exit 128 and up, as when the harness kills a timed-out call)
    is noted only if Docker does not answer after it.
  - The alternative, using only the keep records of such a call, was rejected: it re-audits only the candidates the
    auditor did not keep, a bias toward keep.
- **Harness check failure:** if the final harness check cannot run, the candidate stays received with no verdict,
  and the run stops.
- **Failed calls:** after a failed call the next one waits 120 s times the failed calls in a row. 3 in a row stop
  the run.
- **Screen verdicts:** an equivalent verdict skips only a kill_runs 0 candidate, as item 7 says.
- **Description check:** it lets the effect text use an RTL identifier that is also a word of spec.md, as item 8's
  check does. 21 of the 22 dry-run effects use such words (register and field names such as PSC or ARR; counted by
  the final review's script, not by a repository script).
- **Where the dry-run descriptions come from:** the 9 hard ones from check (d)'s audit (`check_d/audit`). The 13
  medium ones from a separate audit run, `results/hard_ab/gate1/dryrun_descriptions/medium`, started 2026-12-04 15:18
  with the audit.py from before the step 2 review fixes (4 calls, none failed). Its prompt sha256 is check (d)'s
  (`80cd10d2…`); its audit.py sha256 was not recorded.
- **Witness rules added (after the final review, the second and the third):** witness.py refuses, on top of
  testgen.check_source, for the auditor's witnesses and the certifier's:
  - any witness that uses the name `wraps` (final review). functools.wraps with `assigned` and `updated` arguments
    copies another function's globals into the test's own, which check_source does not see, and from there the
    test reaches `os` (see Open, below). The ban covers the name anywhere (also as a variable or attribute).
  - any name spelled with fullwidth or other compatibility characters (second review). Python reads such a name as
    the plain name (NFKC), so the first wraps rule could be passed with such a spelling (that rule now normalizes
    each name first), and so can a rule of check_source that compares raw text: `import random as` followed by
    `__builtins__` spelled with fullwidth low lines binds `__builtins__` to random, and a function defined after it
    finds random's `_os` as a builtin. check_source allows that file; only this rule refuses it (found by the third
    review).
  - a coding declaration in the first two lines for any encoding but UTF-8 (third review). The checks read the
    witness as text, but Python decodes the written file by its declaration, and under utf-7 a line that UTF-8
    reads as a comment can hold a statement. The review's probe in the rtl-env image passed both checks with
    `# coding: utf-7` and a hidden `open('design.v')`, and was certified on a mutant that differs from golden only in
    a comment. The rule also scans the first two lines itself: tokenize.detect_encoding misses a declaration after a
    `\r` that opens the file, and Python's import still reads it (tests for this were added after the fourth review).
    The scan uses PEP 263's pattern without its `#`, so it refuses any `coding:` or `coding=` text in the first two
    lines followed by a name other than UTF-8, even a word that is not an encoding, and even in a string or docstring
    that Python reads as UTF-8 (`MODE = "encoding=latin-1"`, or a docstring saying `address decoding: unmapped`); the
    prompts say only "a coding declaration" (found by the records review, 2026-12-05).
  - text that is not valid UTF-8 (third review), which made check_source raise instead of refusing. Only text that is
    already decoded can carry it to check(), such as a certifier answer whose JSON holds a lone surrogate. An
    auditor's witness is a file, and audit_check reads it as UTF-8, so a witness file that is not valid UTF-8 makes
    the harness check fail instead: the candidate stays received and the audit run stops, as for any harness check
    failure (found by the fourth review).

  The certifier's and the auditor's prompts state all three rules (witness.rules_text: wraps leaves the functools
  line of run_testgen's rules, and the banned list names it, compatibility characters and the coding declaration,
  in the narrower words above).
  The GATE 1 audit and the medium descriptions ran with the old prompt text, which listed wraps as allowed and named
  neither of the other rules; none of the 32 witnesses saved under results/hard_ab/gate1 breaks any of the three
  (`tests/spend/test_certify_check_fix4.log`, 51 of 51 pass, which also shows each rule refusing probes that
  check_source alone allows, and Python running the hidden code of the utf-7 and fullwidth-low-line probes; on the
  code before the third review's fixes 9 of the 51 fail, `test_certify_check_fix4_on_pre_fix4_code.log`, and on the
  code before the second review's 20 of the 50 that run there, `test_certify_check_fix4_on_pre_fix3_code.log`). Two
  of the utf-7 probes are refused only by the scan of the first two lines; three copies of witness.py with one change
  each (no scan, a scan whose lines are also split at `\r` and form feeds, no `utf-8-<name>` branch) fail 2, 1 and 1
  of the 51, each only the checks meant for it (`tests/spend/test_certify_check_fix4_mutant_*.log`, copies in
  `tests/spend/mutants/`).
- **Not checked by code:** item 9 and the certificate rule say a witness drives only inputs the spec allows. No code
  checks that, for the auditor or the certifier: it rests on their judgment, as in nov15. The record check only
  confirms that each input_limits quote is in spec.md, and all 32 keep records under results/hard_ab/gate1 have an
  empty input_limits, the 22 the dry run uses among them (`results/hard_ab/gate1/keep_limits.log`, from
  keep_limits.py).
  The risk is unfair kept bugs on hard_ab designs with real input limits (for example SCK at most PCLK/8, or LIN
  timing ranges).
- **Changed after the GATE 1 audit ran.** The audit ran with audit.py sha256 `32e927bb…`, which passed
  `results/hard_ab/gate1/tests/audit/test_audit.log` just before it started (a copy is in
  `tests/audit/gate1_audit_code/`, and `tests/audit/audit_changes_after_gate1_audit.diff` shows the changes):
  1. check.sh noted every docker run exit of 125 or more as a Docker failure, including a container the harness
     killed (exit 137). Now only 125 to 127.
  2. check.sh removed a leftover cidfile with `rm -f`, which fails on a directory of that name. Now `rm -rf`.
  3. A new out_dir at a path an earlier run used deleted that run's sandboxes call by call. Now the old sandboxes are
     kept under another name.
  4. (After the final review.) Two out_dirs whose paths match once "/" is read as "__" shared one sandbox folder,
     and a check container's label was its call name alone, which repeats across runs (001_...). A fresh run could
     rename a live run's sandboxes, and a timed-out call could kill another run's containers. Now the sandbox
     folder ends in 8 hex digits of the sha256 of the out_dir's resolved path, and the label is that folder plus the
     call name.
  5. (After the second review.) audit.py builds the auditor's RULES.md with witness.rules_text, so the auditor's
     prompt states hard_ab's own witness rules (wraps and compatibility characters; after the third review also the
     coding declaration, a change to witness.py only). audit.py is now sha256 `2760f56c…`; the diff above runs to it.

  Paths 1, 2 and 4 did not occur in the GATE 1 audit: no sandbox has a docker_errors.txt, none of the 3 calls failed
  or timed out, and GATE 1 ran one audit at a time. Path 3 did: the GATE 1 audit deleted the pre-fix audit's 3
  sandboxes (that audit's records and calls are kept in `check_d/audit_noundef`). It changed none of the GATE 1
  audit's own records. Changes 1 to 3 are tested in `test_audit_final.log` (90 of 90 pass; 4 of the 90 fail on the
  GATE 1 code, `test_audit_final_on_gate1_audit_code.log`); change 4 and the pinned 125-to-127 bounds in
  `test_audit_fix2.log` (95 of 95 pass; on the code before change 4 the 2 change-4 checks fail and the other 93
  pass, `test_audit_fix2_on_pre_fix2_code.log`). Change 5 changes only the auditor's prompt, which the GATE 1 audit
  ran without (see the witness rules above); test_audit.py checks the rules text in `test_audit_fix4.log` (99 of 99
  pass; on the audit.py before the second review's fixes that check is the one of the 99 that fails,
  `test_audit_fix4_on_pre_fix3_code.log`). Two copies of the new audit.py whose label is the call name alone, in
  ./check.sh only or in container_label, each fail 2 of the 99 (`test_audit_fix4_mutant_*.log`).

## 5. Certifier (PREREG "Certificates (S2, paid)"; Spend)

Within PREREG's guards:
- certify.py sends OpenAI background requests itself and writes each response id to the ledger the moment it
  exists. A resume polls those ids and never sends again.
- `ask --yes` sends only inside Docker. Docker Desktop shares the run-dir lock between containers but not with the
  host.
- At most 2 requests per model, bug and attempt. 3 failed requests in a row stop that ask call; dryrun.sh's second
  ask of the same attempt sends what the first left (a retry for each failed request, and a first request for each
  unit the first ask never reached), still at most 2 requests each, if the budget allows; a unit whose first request
  fails in the second ask gets no retry. A failed request counts its worst case against the $3.
- Witness checks run isolated: Docker, no network, no key, no .env, and a read-only run dir (only `checks/` is
  writable).
- **dryrun.sh stops (added after the final review):** it exits, before any later request, if both asks of an attempt
  exit non-zero (certify.py crashes, the run-dir lock is held, a key is missing, prompts/certify.md changed since
  init, or docker run fails, as with no .env) or the check step does. Before, it went on: attempt 2 asks again only
  for checked witnesses, so a failed check would have passed for a set of failed witnesses, and the report would have
  counted the unchecked bugs as not certified. GATE1.md now flags answered witnesses with no check row. Before any
  request, dryrun.sh also logs the sha256 of the code and inputs it uses. Tested in
  `tests/spend/test_certify_check_fix2.log` (25 of 25 pass; no test runs the sha256 logging).
- **dryrun.sh stops on an unfinished request (after the second review):** if a request OpenAI created is still not
  collected after both asks of an attempt (after an ask that crashed or was killed; a poll that gives up writes a
  done row), dryrun.sh stops before that attempt's check. Before, the check and attempt 2 went on without that bug's
  witness, and attempt 2 skipped the bug. Running dryrun.sh again polls such requests to their end without sending
  them again; one that ends in an error is booked at its worst case and retried like any failed request, if its unit
  has a request left and the budget allows. GATE1.md now also reports a dry
  run that started and has no report.json: the spend from the ledger (an unfinished request at its worst case), and
  per model the requests sent, units answered, checked and certified. dryrun.sh's log now also records the sha256 of
  each bug's design files and mutant source. Tested in `tests/spend/test_certify_check_fix4.log` (51 of 51 pass;
  on the code before the second review's fixes the dryrun.sh loop and in_flight checks fail),
  `tests/reports/test_reports_fix4.log` (94 of 94 pass; on the code before, 11 of the 92 that run there fail: 9 are
  checks of the dry-run and estimate lines the second review changed, and 2 crash only because the old-code folder
  has no test_spend_guard.py, which gate1_report.py reads) and,
  for a collected request that ends in an error, `tests/spend/test_spend_guard_fix4.log` (63 of 63 pass; a section
  added after the fourth review); no test runs the sha256 logging.
- **What does not stop dryrun.sh** (found by the records review, 2026-12-05; read from certify.py and scripts/llm.py's
  run_pool. test_spend_guard.py runs an ask against a fake server that fails every request and sees it stop after 3
  errors in a row, but no test runs dryrun.sh through an outage or checks the exit code of a stopped ask). An ask that
  stops sending after 3 failed requests in a row, or because the budget no longer covers the next request's worst
  case, prints STOPPED and exits 0, and dryrun.sh goes on. A witness that fails its check is not a failed check
  either: it sends that bug to attempt 2. So in an outage the run can end with "dryrun done" and bugs that no answer
  reached: they get no check row and no attempt 2, and report.json lists them as not certified with
  attempts_checked 0. GATE1.md does not flag them: per model it shows certified/bugs, the requests and how many failed
  (a bug never sent after the stop is in no request count), and warns only about answered witnesses never checked and
  requests never finished. A bug can also end that way with no STOPPED line, when its own 2 requests fail while the
  ask goes on; only its error rows show it: the log's error lines, and the "done" rows with status "error" in
  `certify_dryrun/ledger.jsonl`, which also give the reason. If only one model's requests fail, the other model's
  answers reset the count of errors in a row, and the failed requests, each counted at its worst case ($0.29 for a
  Terra request), can use up the $3 instead. dryrun.sh's header says "fail" in the same sense; it is left as it is,
  since its sha256 is in the estimate and the test logs.
- **Attempts:** PREREG says each bug gets at most 2 certifier attempts. The dry run gives 2 attempts per model, so
  with two models a bug can get up to 4 attempts (8 requests). The certifier for the real run is chosen at step 3.
- **Order and the $3 cap (a GATE 1 decision):** dryrun.sh sends all of attempt 1 first (bug by bug, S6-kept bugs
  first), then attempt 2 for each (bug, model) whose attempt-1 witness failed. **Decision (the user's ok,
  2026-12-05): keep this order and the $3 cap.** Before the ok the user had been told that attempt 2 would get 5 of
  its 44 requests if every attempt-1 answer failed, that a $5.24 cap (now $5.25) would send every request even then,
  and that the other order (both attempts of the S6-kept bugs first) can drop every S6-dropped bug when many attempts
  fail; the margin and failed-request figures below came after it. (Corrected after step 5: this said the ok was
  given before the margins below were known.) The numbers are from
  `results/hard_ab/gate1/certify_dryrun_estimate.txt` (dryrun_estimate.py), which plays certify.py's guard forward at
  the likely cost (input at len/4 tokens, 8,000 output tokens per request). Every dollar figure is in guard dollars,
  at twice list price as dryrun.sh sets the prices, so the OpenAI bill is about half. The witness rule texts added
  since the decision (wraps and compatibility characters, then the coding declaration) made the prompts a little
  longer, which moved these numbers: 9,233 to 9,224 tokens, $2.71 to $2.72, $14.04 to $14.05, and the likely
  attempt-1 cost of the S6-kept and S6-dropped bugs, $1.49 to $1.50 and $1.03 to $1.04 (now $1.4953 and $1.0352, each
  just past a half cent; the total still rounds to $2.53).
  - With no failed request, attempt 1 costs $2.53 and leaves $0.47. A Terra request is sent only when its $0.29
    worst case fits, so if every attempt-1 answer failed, attempt 2 would get 5 of its 44 requests (all S6-kept).
  - The margin is thin. The cap sends all 44 attempt-1 requests if every answer has at most 9,224 output tokens.
    The limit is on the total cost, so a longer answer fits if others are shorter; with every answer above it, the
    cap cuts attempt 1 itself, from the end of the list (the S6-dropped bugs; every answer at 9,225: 43 of 44 sent).
    For scale, run3's 16 final Terra suite answers (effort medium) had 7,466 output tokens on average, at most 8,442;
    a witness is usually shorter than a suite.
  - A failed request is billed at its worst case. One failed Luna request is retried ($2.55 spent after the first
    ask). After one failed Terra request $2.72 is spent and its retry ($0.29) no longer fits, so that bug, S6-kept or
    not, gets no Terra answer and no attempt 2.
  - Raising the cap would change this: $5.25 sends every request at the likely cost even if every attempt-1 answer
    fails (with no failed request); $14.05 sends every request even at its worst case.
  - The other order (added after step 5): both attempts of the S6-kept bugs, then those of the S6-dropped bugs. It
    sends the same 44 requests if no attempt-1 answer fails. If every attempt-1 answer fails, the $3 sends 23 of the
    26 S6-kept attempt-2 requests instead of 5, but 1 of the 18 S6-dropped attempt-1 requests instead of 18 (and 1 of
    their 18 attempt-2 requests), so most S6-dropped bugs get no answer. certify.py's ask takes every bug in its run
    dir, so this order needs dryrun.sh and certify.py (or the run layout) changed and retested.
  - **Started by Claude's error (added after step 5), 2026-12-05 09:22 PST, before the GATE 1 yes and before the
    tooling freeze.** For a `--print` check, Claude ran a copy of the overnight report's start block with the `&&`
    before its last line cut, so that line started dryrun.sh. Claude killed it 14 seconds later, after its first ask
    had sent 4 requests (attempt 1 of m0098 and m0103, to gpt-6-luna and to gpt-6.1-terra), which OpenAI created and
    nobody has collected (`results/hard_ab/gate1/certify_dryrun/ledger.jsonl`; worst case $0.64 in guard dollars).
    The tool files it ran match the sha256 lines of its log (`results/hard_ab/gate1/certify_dryrun.log`) and are
    unchanged since. A later run of dryrun.sh collects the 4 before sending anything (dryrun.sh's header;
    certify.py's ask polls requests sent before and never finished), so they count against the same $3 and are not
    sent again.

## 6. Tooling changed after the step 1 freeze

- `experiments/hard_ab/freeze.py` changed after FROZEN.md's Step 1 section hashed it (old sha256
  `30566a7cc45f17d30ab013dbfe599c1d1eb69c9c4b182fe4aa8ce6d7b941aeba`).
  - The changes: it labels git-ignored files, and calls a file clean only if git ls-files confirms it is tracked. It
    reads git status with -z, handles rename and copy pairs, and labels a path git lists only as a folder (a nested
    repository) as not in git. It adds a --print option.
  - None of the 25 Step 1 rows is under an ignored path, so their labels stand.
  - The tooling-freeze section hashes the new freeze.py.
- `scripts/diff_test.py` (a shared script) changed after Step 1 hashed it (old sha256
  `a2f012e257db9c51a3c5c474dba40c3ac1309f1893b7e3cf96c15188bafa05b0`, now
  `406da031a10823e738a7683cc4881fb43aa888aa35c9354959eb324adaaabe22`): the opt-in `phase_offset` key of PREREG
  deviation 2, 6 lines, off by default. Step 4's design checks ran on the new bytes (the first gate check was at
  15:29:59 on 2026-12-04, after the change at 14:47:46); with the key off they behave as before, and no designs_dec04
  or designs diff.json sets it. Check (a) ran with it off. Committing it needs the user's ok as a shared-script
  change. (Added after step 5: FROZEN.md's Step 5 section hashes these bytes, and 11 of step 5's search refuter runs
  set the key in their own diff.json variants; no design's diff.json sets it.)
- The step 2 review fixes changed audit.py, certify.py, dryrun.sh, equiv_screen.py, bugs.py, tier_bugs.py,
  gate1_report.py and make_dryrun_bugs.py, and added dryrun_estimate.py. The final review's fixes changed audit.py,
  dryrun.sh, dryrun_estimate.py, gate1_report.py and witness.py, and added gate1_regen.sh and dryrun_eta.py (an ETA
  for the dry run from measured durations; it changes no result). The second review's fixes changed witness.py,
  certify.py, audit.py, dryrun.sh, dryrun_estimate.py (its stale check now also covers witness.py, grade.py,
  holes.py, inject.py, sim.py and each design's diff.json) and gate1_report.py, and added keep_limits.py. The third
  review's fixes changed witness.py (the coding-declaration rule; check() refuses text that is not valid UTF-8 before
  check_source reads it), two comments in dryrun.sh and one docstring in audit.py. The fourth review found gaps in
  tests and records only: its fixes added checks to test_certify_check.py and test_spend_guard.py and changed
  dryrun.sh's header comment. gate1_fix4_tests.sh runs the tests of the second, third and fourth reviews' fixes (on
  the new code, on the code before the second and the third reviews' fixes, and on mutants); like gate1_regen.sh it
  changes no result. All of these, the test files that check them (test_audit.py, test_certify_check.py,
  test_reports.py, test_screen.py and test_spend_guard.py), and scripts/diff_test.py and scripts/diffcheck.py (every
  kill rate runs through them; PREREG's freeze list names tier_bugs.py but not them), are hashed at the tooling
  freeze, after GATE 1 and before the paid dry run. (Added after step 5: the freeze also hashes five files that this
  list did not name and no FROZEN.md section holds: audit_check.py, which audit.py imports; prompts/audit.md and
  prompts/certify.md, which audit.py and certify.py read; scripts/sim.py, which witness.py, diffcheck.py and
  testgen.py import; and scripts/check_agent_spend.py, whose fake server test_spend_guard.py imports and subclasses
  (PREREG's guard test runs against it). Every other shared script these files import, tests included, is hashed in
  FROZEN.md's Step 1 or Step 5 section and unchanged since. The freeze also hashes this file, whose entries 1 to 7
  and "Open" its note records as approved at GATE 1.)

## 7. GATE 1 run notes (not deviations)

- gate1_rerun.sh moved `check_d/screen_kept8.json` aside while a test_screen.py run was reading it, and that test
  run crashed (`tests/screen/test_screen_final_crashed.log`). No GATE 1 output was affected. test_screen.py now
  reads the kept copy, and its rerun passed (`tests/screen/test_screen_final.log`, 91 ok).
- Weak spots in gate1_rerun.sh, none of which caused a problem in this run (every step logged exit 0; the first and
  last of these always happen):
  - it writes its own log under results/hard_ab before it waits for test_reports;
  - a failed mv or cp would not stop it;
  - it accepts any test_audit.log that ends in ALL OK, without checking the audit.py sha256 in its header (it
    matched here);
  - it discards audit.py's output.

  It is kept as it ran.
- Docker Desktop can show a container an older copy of a file just written on the host. It happened once, to the
  first test_reports run after the wording fixes (a syntax error). `tests/reports/test_reports_gate1_wording.log`
  and `test_reports_fix2.log` record the sha256 of each file as the host and the container saw them; they match.
- GATE1.md and the estimate files were remade after gate1_rerun.sh, first by hand at 01:29 (a command in this
  session; no log file) and then by gate1_regen.sh after each later round of fixes (`gate1_regen.log` has each
  command's exit status and the sha256 of the scripts and outputs). GATE1.md now says when the estimate is stale.
- gate1_fix4_tests.sh ran twice (`tests/fix4_tests.log` has both summaries, with the same 13 results). The second
  run rewrote all 13 logs, so no file shows the first run's "git HEAD"; it was empty in every log (seen in this
  session). The first run's script, kept as `tests/gate1_fix4_tests.first_run.sh` (sha256 `80ae0e43…`, as in the
  log's first start line), runs `git rev-parse` under bash, and bash finds `/usr/local/bin/git` first, an x86_64
  build this Mac cannot run (it has no Rosetta), while the user's zsh aliases git to `/usr/bin/git`. The script now
  uses the first git that runs, and the second run wrote the logs with HEAD 9094c61, unchanged since the step 4
  commit (2026-12-04 20:46).
  zsh, with or without the alias, and Python's list-form calls (hard_ab's Python has one outside a test container,
  in freeze.py) go on to `/usr/bin/git`; bash, /bin/sh, `shutil.which` and `shell=True` do not.

## 8. Step 5 (validity gate): how the PREREG text is applied

Written before the first step 5 agent; needs the user's ok at GATE 2. **Approved at GATE 2 on 2026-12-05** (entry 9):
all of this entry, the 4 flagged arm B fixes and the rule for split structural issues included; gen_r15_opus's
alternative is not taken. The "Needs the user's ok" marks below record what needed it. The role prompts
(`experiments/hard_ab/prompts/validity/`), the tools, the workflow scripts and the design order are hashed in
FROZEN.md's Step 5 section before their first use.

- **Survivors** are the candidates the install build logged in `tasks_gen/<seed>/survivors.txt`: single bugs and
  holes (`holes.holes`) whose tests still passed. PREREG says "the mutants the install build did not catch", and a
  hole is such a mutant too. `survivors.py` rebuilds each one with the same deterministic generators and requires
  exactly one match per logged line (176 survivors in 96 clusters over the 16 designs;
  `results/hard_ab/step5/survivors.log`).
- **Clusters.** PREREG names always blocks and continuous assignments. A survivor elsewhere also needs a cluster, so:
  an initial block, a function and a task are each one cluster, a module instance's connections are one, and any
  other statement is its own ("other"). Tested in `results/hard_ab/step5/tests/test_survivors.log`. (Added after the
  first step 5 agent and reworded after step 5: the task rule is not tested there, since neither the test module nor
  any of the 16 designs has a task.)
- **Refuters.** The 2 refuters per cluster get different approaches: "directed" (work out from the RTL what must
  happen for a difference, then build it) and "search" (stress the logic with many diff.json variants). Each sees
  the mutant's full source as well as its diff: golden with the diff applied, so nothing beyond the diff.
  The 2 reachability verifiers see both refuters' reports.
- **Structural check.** PREREG gives it one agent and does not say how its issues are confirmed. Each issue gets the
  same 2 verifiers as a review finding (spec reader and simulation) and counts only if both uphold it, so every
  defect passes the same rule.
  (Added after step 5: this rule left 7 structural issues uncounted, each split with the simulation verifier
  upholding and the spec reader refuting: 5 in arm B, on gen_r9_opus, gen_r11_opus and gen_r11_fable (3), and 2 in
  arm A, on gen_r8_opus and gen_r10_fable; `results/hard_ab/step5/<seed>/round<n>.json`.)
- **Fixes** are written by one fixer agent per design per fix round (same model and effort, role prompt `fix.md`),
  from the confirmed defects and both verdicts of each. It groups them by root cause (PREREG's counting unit) and
  writes fixed copies; `step5_fixdiff.py` records each change in SPEC_CHANGES.md with its arm, and
  `step5_install.py` reruns check_design.sh and the staging build before anything is swapped in. For an unreachable
  cluster the fixer either removes the dead logic or, if the spec should allow the input that reaches it, fixes the
  spec. A round with no confirmed defect has no fixer.
- **After fixes**, the next round has the re-check reviewer (changed text only, `recheck.md`, its findings verified the
  same way), the structural check, and refutation of every cluster of the rebuilt install's survivors. At most 2 fix
  rounds.
- **Incomplete rounds.** An agent that returns nothing leaves its item incomplete. The round is rerun for those
  agents (workflow resume) before any fix; `step5_defects.py` refuses to hand an incomplete round to the fixer.
- **Where agents work.** Each design and round gets a read-only inputs folder outside the repository
  (`/Users/Shared/rtl-env-gen/hard_ab_step5/<seed>/r<n>/inputs`, made by `step5_prep.py`) and one work folder per
  agent next to it. `step5_access.py` screens every tool call afterwards and lists any that names another agent's
  folder, another design or round, a repository path other than the 3 tool files, or another path outside these
  folders; the lists are kept with each design's results. It cannot prove that nothing else was seen.
- **Order** (`step5_order.json`): arms alternate, A then B, and the designs run two at a time as pairs of one arm A
  and one arm B design of the same product and generator.
- **Pilot.** The machinery was tried on gen_r7_opus, a design outside this experiment, before the freeze; no
  experiment file holds its results. It led to two changes: common.md forbids listing other agents' folders (one
  verifier had listed one), and the access screen follows cd and shell variables.
- **While it ran (written during step 5, after the freeze):**
  - First rounds start in the order, two at a time. A pair's fix rounds and later rounds run alongside the next
    pair's first rounds, and first rounds of consecutive pairs can overlap (gen_r12/r13_fable with
    gen_r14/r15_opus, 04:18 to 04:23 PST), so up to 4 design-round workflows plus 1 fix workflow ran at once.
    Installs run one at a time (check_design.sh has a 20-minute limit).
  - gen_r9_fable round 2 (wf_0d70c5e9-ac8) ran a saved script copy with sha256 2def6ac2…, not the frozen 3544bb26…:
    it is step5_design.workflow.js without its final newline, and diff shows nothing else (`runs/runs.log`). So
    FROZEN.md's "byte-identical to the repository file before use" check did not hold for this one run; the code it
    ran is the same. (Quote fixed after step 5: it said "byte-identical before use".)
  - A later round's survivors come from survivors.py on the rebuilt install, written under
    `results/hard_ab/step5/r<n>/<seed>/survivors` so round 1's stay as they were.
  - gen_r9_fable (arm B), fix round 1: the confirmed structural issue was diff.json stimulus the spec calls illegal
    (SCK and CS levels shorter than 4 edges around reset, because scripts/diff_test.py's pin generators run through
    reset). The fixer set reset.cycles from 2 to 4 and reset.random_rate from 0.0004 to 0. That removed the illegal
    levels, and also every mid-run reset, which the spec allows. Round 2's re-check reviewer reported exactly that
    and both verifiers upheld it. Fix round 2 put reset.random_rate back to 0.0004 (reset.cycles stays 4) and changed
    the spec instead: a new bullet in "Legal input timing" makes legal the two kinds of short level that mid-run
    resets produce (PRESETn may fall at any time after the first reset, even partway through a level; a level shorter
    than 4 edges is legal if CTRL.EN = 0 before the event edges of both transitions that bound it). Round 3 confirmed
    nothing (added after step 5: its re-check finding that this restore adds legal stimulus, which the fix rules
    allow only to remove illegal stimulus, split: the simulation verifier upheld it, the spec reader refuted it;
    against the original diff.json the net change is reset.cycles 2 to 4), so the design passed after 2 fix rounds,
    keeping mid-run resets, with a spec rule relaxed in an arm B fix round (`SPEC_CHANGES.md`). **Needs the user's ok
    at GATE 2.**
  - gen_r13_opus (arm B), fix round 1 (added after step 5): the confirmed structural issue was diff.json stimulus the
    spec calls illegal. freeze_i must stay at each level for at least 2 PCLK cycles, the "steady" rule has no minimum
    hold, and run 4 has one level that only one edge samples (cycle 6302;
    `results/hard_ab/step5/gen_r13_opus/round1.json`). The fixer kept the spec and the RTL and replaced the steady
    rule (p_change 0.004) and its 2500-cycle phase with 6 const phases of 150 to 900 cycles. That removed the illegal
    level and also the random freeze_i levels, which were legal: every run now has the same 15 freeze_i levels (the
    phases repeat every 4,700 cycles of an 8,000-cycle run). Because const takes no random draw and diff_test.py
    draws all of this design's random stimulus from one generator, every later draw of each run (APB traffic, mid-run
    resets) changed too. gen_r9_fable's net change (reset.cycles 2 to 4) does the same from cycle 2 of each run:
    after the first reset, diff_test.py draws for a possible mid-run reset in every cycle that is not a reset cycle,
    whatever the rate (line 173), so the SPEC_CHANGES.md note that "the rest of the stimulus stream is unchanged"
    (gen_r9_fable, fix round 1) does not hold. gen_r13_opus's round 2 re-check, whose prompt asks that a diff.json
    change only remove illegal stimulus, reported nothing, so the design passed after 1 fix round. Read as
    gen_r9_fable round 2's re-check read the rule (both verifiers upheld it), the change goes beyond what fix.md and
    PREREG allow: a diff.json change beyond the fix rules in an arm B fix round, and none in arm A. **Needs the
    user's ok at GATE 2.** A no gives the design its second fix round.
  - gen_r15_opus (arm B), fix round 1: the confirmed structural issue was again diff.json stimulus the spec calls
    illegal. cap_i is driven by the drivers.py "toggle" kind, which has no minimum hold, so some levels are present
    at only one edge where the spec required 2 (the structural checker estimated about 200 over the 8 runs from a
    separate generator run; a verifier counted about 215 in them). No drivers.py kind gives the 4 cap_i bits
    independent random levels held for 2 cycles, and the fixer may not change drivers.py, so it changed the spec
    instead: "Input timing" now says there is no minimum level length (a one-edge level is sampled like any other and
    goes through the synchronizer and filter by their rules). The RTL and diff.json are unchanged. The fixer weighed
    only a single const cap_i (no capture coverage), not a schedule of const cap_i phases, which is how
    gen_r13_opus's fix made freeze_i legal with no spec change and how gen_r15_fable's diff.json drives cap_i;
    whether such a schedule stays legal around mid-run resets is unchecked (gen_r15_fable's needed a spec change for
    that). Keeping the spec and replacing the toggle rule with such a schedule is the alternative at GATE 2. (Added
    after step 5: that alternative changes diff.json beyond removing illegal stimulus, so it needs its own ok. The
    toggle flips each cap_i bit with p_flip 0.04, 0.012 and 0.025 by phase, about 6,800 flips over the 8 runs at
    diff.json's rates, and the verifier counted about 215 levels one edge long
    (`results/hard_ab/step5/gen_r15_opus/round1.json`); a schedule drops the legal rest and adds stimulus of its own.
    A round 3 re-check could flag it as gen_r9_fable round 2's re-check flagged the dropped resets, and with no fix
    round left a confirmed finding would make the design "cannot pass". gen_r13_opus's fix, the model for it,
    replaced a random freeze_i rule whose levels were all legal but one (bullet above), and its re-check reported
    nothing.) A second spec rule relaxed in an arm B fix round (`SPEC_CHANGES.md`). **Needs the user's ok at GATE
    2.**
  - gen_r15_fable (arm B), fix round 1: the same kind of issue as gen_r9_fable's. diff.json's random mid-run resets
    (1 or 2 cycles) cut cap_i levels short while the phase schedule runs on, so a level can be sampled by only one
    edge after a reset, which the spec called illegal. The fixer kept the resets and changed the spec: "Legal input
    timing" now says edges before and after a reset are not consecutive, so the last level before a reset and the
    first after it may each be shorter than 2 edges, with a worked example. The RTL and diff.json are unchanged. A
    third spec rule relaxed in an arm B fix round, and none in arm A, whose 8 designs are done. **Needs the user's
    ok at GATE 2.**
  - A later round's re-check reviewer gets only the last fix round's diff (gen_r9_fable's round 3 got fix2.diff):
    text that earlier fixes changed was re-checked in its own round, and the structural check reads the whole
    design every round.
  - The access screen's flags are sorted into kinds by `step5_access_classes.py` (added after the freeze; it changes
    no verdict): listing the round's work folder (other agents' folder names), brace words the screen cuts at a
    comma, `sed -i ''`, the agent's own background task output, and a relative path inside a container. It also lists
    the calls that ran `docker ps`, which can show other agents' check commands (mutant ids and folder names, no file
    contents) and which the path screen cannot see. Its output is `results/hard_ab/step5/access_classes.md`. The
    flags of no known kind and the `docker ps` calls are read by hand in
    `results/hard_ab/step5/access_other_read.md`: none showed the contents of another agent's files, and the other
    agents' commands and mounts they showed were cut short before any folder name or mutant id. The 35 listings of
    the round's work folder broke common.md ("Do not open, list or search anything else"): 31 printed the other
    agents' folder names (10 to 38 each) and 4 printed nothing (`head -0` failed; this sentence was added after step
    5). Two reach verifiers ran `ls` on the folder of their own cluster's directed refuter, whose report they were
    given, against common.md: one saw nothing (its `head -0` failed), the other four file names (gen_r14_opus round
    1). One more listed its round folder with the output thrown away (gen_r12_opus round 2), which common.md also
    forbids. Three refuters killed containers, each only its own simulation: gen_r9_fable round 1's c02 directed
    refuter by id, after a `docker inspect` of two containers' mounts (the other agent's had already exited, so it
    showed nothing); gen_r10_fable round 1's c03 search refuter by id, found by grepping for the name of its own
    diff.json folder (`v_subB_1`; that run checked golden against golden; fixed after step 5: it said "its own mutant
    folder name"), after a `pkill -f` on its run's command text that would also have hit another agent's run with the
    same arguments; and gen_r9_fable round 3's c02 directed refuter, every container whose mounts matched its
    folder's name, which every design's refuter of that cluster number shares.
  - Added after step 5: the 13 fix runs were not screened during step 5. `step5_access.py` (unchanged) screened them
    at 06:10 PST, one file per run (`results/hard_ab/step5/<seed>/access_fix<k>.txt`; STEP5.md does not read them):
    133 tool calls, 5 flagged. Three are one incident that broke two rules of common.md: gen_r10_opus's fixer wrote a
    56,843-byte dump of its own defects.json to the orchestrating session's scratchpad ("Only in your own work
    folder"; its environment names that folder as its scratchpad for temporary files) and read the dump back with 2
    Read calls ("Do not open, list or search anything else"). The other 2 read nothing: gen_r11_fable fix round 1's
    `cmp` of `../../inputs/$f`, a wrong relative path that failed, and gen_r15_fable fix round 1's `sed -i ''`
    artifact.
  - `step5_summary.py` (added after the freeze; read-only) writes `results/hard_ab/step5/STEP5.md`: each design's
    status, rounds, installs and access counts, and the step 5 defect rate per arm.
  - (Added after step 5.) `step5_summary.py` adds up each fix round's defects and does not merge one root cause
    across rounds. Two arm B designs have a fix round 2 that re-fixed what their fix round 1 changed: gen_r9_fable
    (round 2 put back the mid-run resets fix round 1 dropped) and gen_r11_fable (round 2 rewrote the spec.md sentence
    fix round 1 rewrote, Input path, line 129). No arm A design has one. Arm A is 7 defects with or without merges;
    arm B is 8 as counted, 7 with either merged into its fix round 1 root cause, 6 with both. PREREG's report.py
    computes the stop rule and is hashed before the first solver call, so the user picks the reading by GATE 2 at the
    latest (the overnight report of 2026-12-05 asks for it with the GATE 1 answers, item 5), and it is written here
    before report.py is frozen.
    - **Decided 2026-12-05, after the tooling freeze** (the user's ok on Claude's recommendation; Claude first asked
      4 read-only judges and 2 refuters, who agreed on every point but gen_r11_fable's wire, 3 to 1; their record:
      `results/hard_ab/gate2/item5_panel.json`). The step 5 part counts one defect per distinct root cause per design
      (PREREG's Counting), not one per fix round, in both arms. A fix round 2 defect that re-fixes the root cause of
      a fix round 1 defect merges into it: gen_r9_fable's (it repaired fix round 1's change for D2, the short levels
      mid-run resets make) and gen_r11_fable's (the same spec rule, the Input path sentence; its wrong claim was in
      the generator's text, and had fix round 1 found it the two would have been one defect). Every other defect
      counts as step 5 confirmed it: arm A's 4 unreachable lint-sink clusters and gen_r10_opus's probe count (PREREG
      counts an unreachable cluster and an RTL change); gen_r11_fable's lint-sink wire does not (no survivor landed
      on it, so step 5 never found it); the 7 split structural issues do not (step5_collect.py's rule, frozen before
      step 5 ran). So arm A is 7 defects (0.875 per design) and arm B 6 (0.75): the early warning is not tripped. The
      tooling freeze hashed this file before this bullet was added; it changes entry 8 only.

## 9. GATE 2 decisions (2026-12-05, after the dry run)

The user's yes at GATE 2 (2026-12-05, "yes to all 4, go with your recommendations") to Claude's four GATE 2 items:

- **Entry 8 approved** as written, with the 4 flagged arm B fixes (gen_r9_fable, gen_r13_opus, gen_r15_opus,
  gen_r15_fable) and the rule that a split structural issue does not count. gen_r15_opus's alternative (a cap_i
  schedule) is not taken.
- **Certifier (PREREG "Certificates (S2, paid)", fixed after the dry run): gpt-6-luna alone, for the medium and hard
  tiers; an easy-tier bug needs no certificate.** Prompt `prompts/certify.md` (sha256 66f6ae71…, hashed in
  FROZEN.md's tooling freeze) and certify.py with the dry run's settings: max output 24,000 tokens, effort medium, 4
  jobs, at most 2 attempts per bug, 2x list prices ($0.20 and $1.00 per 1M tokens). Reasons, from the dry run
  (`results/hard_ab/gate1/certify_dryrun/report.json`): on the 13 bugs with operators S6 keeps, both models certified
  13 of 13 (4 of 4 hard); gpt-6-luna cost $0.0064 per request against gpt-6.1-terra's $0.0515; and gpt-6-luna is not
  a step 7 solver, so no certificate comes from a model whose suites are measured. The medium and hard tiers are the
  ones the dry run measured; an easy-tier bug is killed in more than 10% of the random runs.
- **Set aside for step 7's and step 8's Terra calls (PREREG "Spend"): $21.38,** GATE2.md's highest figure: 128 suites
  at $14.19 and 64 re-measures at $7.19, at the longest of run3's 96 Terra suites (9,442 output tokens). With the dry
  run's $1.3385 spent, certificates (step 6's and step 7's cross-family survivor certificates) get at most $7.28.
  Estimate for step 6: at most 27 certified bugs per design (13 medium, 14 hard), 432 over the 16 designs, at the dry
  run's 1.09 gpt-6-luna requests per bug and $0.0064 per request (at most $0.0088): about $3.0, at most about $4.2,
  under $7.28, so PREREG's hard-only fallback is not needed. The dec04 specs average 4,326 words against
  gen_r3_opus's 8,305, so the prompts are shorter than the dry run's.
- **Paid runs:** the yes covers the certificates, the 128 Terra suites and the cross-family survivor certificates,
  under the $30 cap. Re-measures (step 8) need a separate yes.

## 10. Step 7: a Terra suite can be billed more than once (PREREG "Spend"; the user's choice, 2026-12-05)

PREREG's guards say "a resumed run never bills a finished call again". In step 7's Terra part a suite can be billed
more than once: up to 3 times, once per try.
- **Cause:** `scripts/llm.py` keeps a response's id only in memory, and `scripts/run_testgen.py ask --resume` sends
  every suite that has no answer row (an error row is not an answer).
- **Found by:** the step 7 review (finding critic-1).
- **Choice:** the user chose (2026-12-05) to leave both files unchanged and record it here. Both are frozen: llm.py
  with the solver files, and run_testgen.py because it is on the grading path. The alternative was:
  - change llm.py: retry 429 and 5xx on a poll, cancel on any give-up, record each response id;
  - change run_testgen.py's `ask --resume`: poll the recorded ids to their end before sending anything;
  - re-freeze both, and add a guard test of `run_testgen.py ask` against `scripts/check_agent_spend.py`'s fake server.
- **State:** no step 7 Terra request had been sent when this was written (2026-12-06).

- **A poll error** (the case the review simulated):
  - OpenAI creates a suite's background response.
  - Then one poll gets an HTTP error (any status, such as 503 or 429), or 21 other poll errors come in a row (about
    2 minutes or more offline).
  - llm.py's wait_response then gives up, with no cancel. After an HTTP error the error text has no response id.
    After 21 errors it has the id, in the error row's reason, which nothing reads back.
  - run_testgen.py writes an error row at the request's worst case. Nothing collects or cancels the response. In the
    simulation it ran to its end and was billed.
  - step7_solve.py counts the row as a failed try, as PREREG does for "a failed request (API error or timeout)",
    and a later ask sends the suite again. The first answer is lost.
- **An ask that ends early** (a crash, a Docker Desktop restart, an OOM kill, a reboot):
  - Requests in flight have no answer row, and are presumably billed (not measured).
  - step7_solve.py books each suite that may have had a request in flight at its worst case, in
    `<seed>/terra/charges.jsonl`. It does this after the ask once its container is gone, or before the next ask.
    Each booked suite counts as a try.
  - The booking is an upper bound: run_testgen.py sends its suites in order, at most TERRA_JOBS at a time (one at a
    time after an error). So it can book, and count as tries, suites that were never sent. The bound assumes every
    answer row run_testgen.py wrote survives: it flushes rows but does not fsync them.
  - With no asks.jsonl record of the ask, it books the design's largest worst cases, and the Terra part stops (a
    decision is needed).
  - A resume asks the booked suites again. A suite whose 3 tries include such a request is not made final as no
    answer: the Terra part stops, and a decision is needed.
- **Other routes with the same effect** (reasoned from llm.py, not simulated): each gives an error row at the worst
  case, and a later ask.
  - The create request's reply is lost after OpenAI made the response (its 120 s timeout, or a dropped connection),
    so no id is known at all.
  - A finished response has no usage information.
  - At the 40-minute deadline the cancel fails (its error is ignored), so the response runs on.
- **Money:**
  - Every such request is booked at its worst case, which is above what it bills: guard prices (2x list) and a full
    max-output answer. So the guard's totals never fall below the real spend, and the Terra allocation ($14.19,
    entry 9) and the $30 cap hold.
  - No suite is sent more than 3 times, PREREG's cap on Terra requests.
  - Each such event adds about one worst case ($0.26 to $0.27) to the spend.
  - The allocation was sized at run3's longest suite (entry 9), not at the worst case. If step 7's suites average
    run3's $0.095 (PREREG "Spend"), the margin is about $2.03, which is about 7 worst-case charges. Every other
    failed request draws on the same margin.
  - Past the margin, the guard refuses a request, or the projection check stops the Terra part before every suite is
    asked. PREREG runs no arm in part, so that would need a decision.
  - In the review's simulation (8 suites, one HTTP 503 on a poll), the fake server billed $0.7380 for 9 responses
    and the guard booked $0.8966. Without the error it was 8 responses, $0.6560 billed and booked. The fake server
    bills at the guard's prices.
- **Measurement:**
  - The kept answer is the later request's.
  - Which suites are hit depends on when transient errors happen. Exposure grows with how long a response runs (it is
    polled every 5 s), which depends on the design's prompt.
  - An outage hits the design that is running then. Terra runs one design at a time, in an order that alternates
    arms.
  - After the run, re-sends can be counted from two places: the error rows in each answers.jsonl whose reason starts
    with "model request failed: poll", and the rows of each design's charges.jsonl.
- **Evidence:**
  - The poll error was reproduced in simulation only, with fakes for OpenAI and docker. The other routes and the
    crash path are reasoned from the code.
  - That OpenAI bills a background response nobody collects rests on llm.py's own comment ("so it stops costing")
    and on entry 5's treatment of created, uncollected requests. It was not measured.
- **Unlike the certifier** (entry 5):
  - certify.py records each response id as soon as it exists, and a resume polls those ids to their end instead of
    sending again.
  - It retries 429 and 5xx polls, and on any give-up it cancels the response (best effort).
  - A request with no recorded id may be retried once.

## Open, not fixed here

- `scripts/testgen.py` (shared, committed): a model-written test can get past `check_source` in three ways found so
  far: `functools.wraps` (to `os`), a name spelled with compatibility characters (to `os`, through
  `__builtins__`), and a coding declaration for another encoding (any code, hidden from the check). Text that is not
  valid UTF-8 makes check_source raise. No network and no key stop leaks and spending, but not harm to the check
  itself: in the certifier check container the golden and every mutant source are mounted (RTL the certifier must
  never see), and `checks/checks.jsonl` is writable, so such a test could read the RTL or write a forged row.
  hard_ab's own witness rules (entry 4) close the three routes for the audit and certifier checks. The shared
  check_source still allows them, and step 7 grades model suites with it. A fix needs the user's ok to change a
  shared script (task chip: "Close three check_source bypasses in testgen.py").
- audit.py's sandbox folder and container labels come from the out_dir's path as Python resolves it, which keeps
  the letter case as typed and does not join firmlinked paths (/Users and /System/Volumes/Data/Users). The same
  out_dir typed two ways gets two sandbox folders, and a resume typed differently from a crashed run would not find
  that run's check containers to kill. Every hard_ab audit runs from a script with a fixed path.
- PREREG's guard test ("the guard is first tested against `scripts/check_agent_spend.py`'s fake server with a tiny
  budget", Spend) is met for certify.py (test_spend_guard.py) but not for step 7's Terra path, `run_testgen.py ask`
  through llm.py's Budget and run_pool (found by the step 7 review). llm.py reads OPENAI_BASE_URL, so an offline test
  against a fake server needs no change to a frozen file. Not written yet: offered to the user on 2026-12-06.
