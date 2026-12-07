# hard_ab step 7: decisions needed, 2026-12-06

Nothing has been billed. Step 7 has not started, no paid call is waiting, and the rest of step 6 has not been started
(you said "later, on request"). Scratchpad paths below start with
`/private/tmp/claude-501/-Users-swarchisk--Downloads-rtl-env/d585e866-5242-44ba-9716-b7543cc59f06/scratchpad`,
written `$SP`. PREREG line numbers are those of `experiments/hard_ab/PREREG.md`.

## 1. What changed since your "b"

**report.py, defect D01 (fixed in the scratchpad copy, not in the repo):**
- The golden-failure audit looked up each check's root cause by id alone. Cause ids need only be unique within a
  design, so when two designs both had a "c1", every check took the class of the last one listed.
- Effect: wrong per-class counts in the RESULTS.md audit table (test tree t01, arm A model_error: 0 suites / 0 checks
  instead of 9 / 31), and a second review's defect could look inconsistent, which leaves Fair and the stop rule's
  rate part undecided.
- Fix: key causes by (design, id). 3 lookup lines and 2 docstring lines.
- Checks: a new test scenario fails first (4 of its 6 checks on the copy before the fix); 83 of 83 checks pass after.
  The differential test over the 10 complete test trees gives 0 differences against the two PREREG-only checkers,
  and 30 of 30 runs exit cleanly. A separate count straight from causes.json matches the new audit tables for t01 and
  t09. `$SP/fix_report/d01/RESULT.md` has the details.

**step7_solve.py, fix rounds v3 and v4 (in the repo, uncommitted, not frozen):**
- v3: 12 findings fixed, 4 partly (grading-1, grading-2, terra-4, claude-1).
- v4, 8 items: it finished grading-1 and grading-2, fixed 5 new problems the v3 verifiers and critic found, and
  corrected terra-4's docstring. The other two partial ones, claude-1 and terra-4, are behaviors that wait for your
  decisions D1 and D2. Every v4 item is FIXED except v4-terra-1, which is PARTLY and log-only (section 4).
- Tests: 57 of 57 pass, 3 runs in a row, no flakes, no leftover processes. On the v3 code the same tests give 47 of
  57: the 10 new or changed tests fail there, as they should.
- Current hashes: step7_solve.py `d25e5a1b2cdc56f2...`, test_step7_solve.py `45125bf664aa4baa...`.

**DEVIATIONS.md (uncommitted):**
- Entry 10, your "b": a Terra suite can be billed more than once in step 7, after a poll error or an ask that ends
  early. Every such request is booked at its worst case, so the $14.19 Terra allocation and the $30 cap still hold.
  Each claim was checked against the code.
- The "Open, not fixed here" list gained one bullet: the PREREG guard test (line 402) is met for the certifier but
  not yet for step 7's Terra path (section 5, offer A).

## 2. Four decisions for you

### D1. Claude outage: is a call where no model wrote anything a try?

- **Now (runtime rule R15):** a Claude call where no model wrote anything, and which did not time out, is not a try.
  The Claude part stops, and a rerun asks that suite again. This covers an API or connection failure, a CLI that
  fails before its first output, and a CLI that dies by any signal before any model output.
- **PREREG lines 229-230:** "The second happens only if the first failed (error, nonzero exit or the 40-minute
  timeout)". Read literally, an outage is a failed try.
- **Why it matters:** an outage takes seconds per call. Under the letter, both tries of every suite it reaches are
  used up back to back, and those suites score 0 strict for a reason that is not the model's.
- **Options:**
  - (a) Keep it as it is: not a try, the part stops, you rerun by hand. One DEVIATIONS entry.
  - (b) **My recommendation.** Not a try. Wait, then go on: 120 s times the failed calls in a row, and stop after 3
    in a row. This is the rule DEVIATIONS entry 4 already uses for the audit's Claude calls ("a failed call with no
    model output and no records" costs no try; "after a failed call the next one waits 120 s times the failed calls
    in a row. 3 in a row stop the run"), so both Claude paths in the experiment behave the same way, and a short
    outage overnight no longer needs you. One DEVIATIONS entry.
  - (c) Follow the letter: count it as a try. No DEVIATIONS entry. The risk above stays.
- **Not affected by any option:** a hang with no output that runs to the 40-minute timeout is a try, as PREREG says
  (R21).

### D1b. A failure that repeats on one suite and never becomes a try

- **Now:** two cases never become a try, so every rerun stops on the same suite and that suite never reaches PREREG's
  "no answer":
  - an outside kill that repeats on one suite (R18), for example a macOS memory kill (SIGKILL) each time the CLI's
    memory grows on a long 128k-token output;
  - a CLI crash before any model output that repeats (it falls under the outage rule, R15).
- Shown in the critic's simulation (`$SP/fix7/v4/work/critic/sim_interact.out`, cases memory_kill_repeats and
  crash_before_output): three reruns, three identical stops, no answer row.
- **Options:**
  - (a) **My recommendation.** Count these per suite across runs. The first one on a suite is free; each later one
    on the same suite counts as a failed try. A suite that fails this way every time then ends as "no answer" after
    its 2 counted tries, as PREREG says. A one-off kill (a logout, a reboot) still costs nothing. The cost: two
    unrelated outside kills that happen to hit the same suite would spend a try.
  - (b) At the second one on the same suite, stop with "repeats on this suite: needs a decision" and ask you.
  - (c) Leave it. The run stops each time, and you decide by hand.

### D2. Terra: an ask that mixes answers and errors is re-asked at once

- **Now (R6):** if an ask writes both answers and errors (1 or 2 failed requests, or an outage that starts near the
  end of an ask), the failed suites are asked again at once, in the same run. During an outage a suite can use 2 or
  all 3 of its tries within seconds. An ask whose new rows are all errors, or that prints STOPPED (3 errors in a row),
  already stops the Terra part (R5).
- **PREREG line 228:** "a failed request (API error or timeout) is asked again, at most 2 more times." Nothing about
  when.
- Shown in simulation (`$SP/fix7/v3/verify/terra/v4_variants.py`): in a first ask of 8, the last suite fails as an
  outage starts and is re-asked at once (0.004 s later in `$SP/review7/terra/verify/t4_outage.py`); in a resume of 4
  suites where 3 fail, each failed suite spends 2 tries in one run.
- **Options:**
  - (a) Leave it. It is the letter of PREREG.
  - (b) **My recommendation.** Wait before re-asking a suite that failed in the previous ask (for example 120 s times
    the asks in a row that had errors, matching D1). It stays within PREREG's wording, costs nothing when there are no
    errors, and keeps a short outage from using up tries. No DEVIATIONS entry needed, only a runtime-rule note.
  - (c) Stop the Terra part after any ask with an error row, and rerun by hand.
- **Money:** no option changes the spend guard. Every request is reserved at its worst case first.

### D3. Grading: rows of a grading that was cut off, when the next run cannot check them

- **Now (R28):** a grading writes a marker before its docker run. If the script dies while the grading container
  goes on, the next run waits for the container, checks the frozen files, and keeps the rows if the check passes or
  moves them aside (to be graded again) if it fails.
- **The gap:** a frozen file is edited while the orphaned container grades; the next run cannot check that grading
  (Docker does not answer, a signal comes, or only `claude` or `terra` runs and stops on the edit in its own check);
  then the edit is undone. The run after that passes the check and keeps rows graded with the edited file, with
  nothing flagged.
- The verifier's kill matrix (`$SP/fix7/v4/verify/grading/g4_kill_matrix.py`, log
  `$SP/fix7/v4/work/verify_grading/matrix2.log`) ran 1,024 kill points and edit timings: 24 keep rows graded with an
  edited file, and all 24 are the "Docker does not answer" route. The signal and `claude`/`terra` routes are reasoned
  from the code, not simulated.
- It needs all of these at once: the script dies mid-grading, a frozen grader or task file is edited during that
  grading, the next run cannot check, and the edit is undone before a check sees it. Task files are not tracked by
  git, so for them only a hand edit can do it; the grader scripts are tracked, so a git checkout could too.
- **Options:**
  - (a) Keep the code, and say exactly this in the docstring and in the runtime-rule entry.
  - (b) Always move a cut-off grading's rows aside and grade those suites again. Costs grading time only, no money.
    But it adds regrades that PREREG line 246 rules out ("There are no other regrades"), so it needs its own
    DEVIATIONS entry.
  - (c) **My recommendation.** Any frozen-file check that fails, in any part, records the failure in every grading
    marker still open, and it runs that check even when Docker does not answer (the check needs no Docker). After the
    revert, the next run then sees the recorded failure and moves those rows aside, as R27 already does. This closes
    all three routes above, costs only grading time when it fires, and adds no new kind of regrade beyond R27. What
    stays open: an edit made and undone with no run at all in between, which no point check can see.

## 3. Runtime rules to approve

The final critic listed every rule step7_solve.py applies at run time and checked each against PREREG (31 rules,
`$SP/fix7/v4/result/runtime_rules.txt`): 9 implement PREREG as written, 15 go beyond it (rules where PREREG is silent
or asks for less), and 7 depart from its wording. I propose one DEVIATIONS entry (11) for step 7's runtime rules, listing the 7 departures and
the 15 additions.

**The 7 that depart from PREREG's wording:**

| Rule | What step 7 does | PREREG says | Why |
|---|---|---|---|
| R2 | An ask that ends early has its possibly in-flight requests booked at their worst case, each counted as a try. With no record of the ask, the design's largest worst cases are booked and the Terra part stops. | 228, 399, 401 | Otherwise a request billed with no answer row is not counted: a suite could get a 4th request, and spend could pass the allocation. Part of entry 10 already. |
| R3 | A suite that reaches 3 tries only by counting a possibly in-flight request is not made "no answer": the Terra part stops for a decision. | 233: every try failed means no answer | Such a suite may have had fewer than 3 real requests. |
| R15 | A Claude call where no model wrote anything is not a try (decision D1). | 229-230 | An outage would use up both tries. |
| R16 | If the named model wrote nothing and another model did, the call is not a try and the Claude part stops. If both wrote and the other wrote more than max(500 tokens, 2%), the call fails and is a try. | 224-225, 229-230 | A fallback or misrouted model would use up the suite's tries. No test covers this yet. |
| R17 | A Claude login failure is not a try, and the Claude part stops. | 229-230 | A logged-out CLI would use up both tries of every suite it reaches. Entry 4 has the same rule for the audit. |
| R18 | A Claude call killed from outside (SIGHUP, SIGINT, SIGKILL or SIGTERM that this script did not send) is not a try (decision D1b for repeats). | 229-230 | A logout, a shutdown or a memory kill would use up a try. |
| R27 | If the frozen-file check after a grading fails, that grading's rows are moved aside and graded again. | 246: no other regrades | Grades made with a changed grader or task file would become final. |

**The 15 additions, grouped:**
- **Terra tries and stops (R4, R5, R12):** stop when some suites have used their 3 tries and others have not
  (`run_testgen.py ask --resume` cannot pick suites, so it would send a 4th request); stop on an outage (STOPPED, or
  every new row an error); stop after a design ends with any "no answer" suite, before the next design.
- **Terra money (R8, R9, R10, R11):** a projection check before each design, once 2 designs are final (stop if the
  projected total, with room for the largest worst case left, passes $14.19; `--past-projection` overrides); the
  script never kills a Terra ask; no ask or booking while an earlier ask's container still runs; stop on a cut-off
  ledger row, an unknown ask, a nonzero exit or a wrong run config.
- **Frozen files (R13):** the full import closure of the grader, this script and report.py is checked against
  FROZEN.md before each Terra ask, each Claude call, each grading and after each grading. PREREG asks for 3 files
  before each ask and each Claude batch.
- **Claude (R14, R20, R23):** a usage limit waits 30 minutes and is not a try, with at most 16 waits; calls this script
  kills on your stop are not tries; the Claude part reports done only when every cell has a row for every suite.
- **Grading (R25, R28, R29):** grading inputs are written once, whole, and a rerun stops if one differs; the open
  grading marker (decision D3); a grading cut mid-row has its partial last line moved aside, and that suite gets a
  first grade.
- **Running (R31):** one run at a time (a lock); any unexpected error stops its part with the traceback in chain.log;
  first signal starts nothing new, second kills Claude calls and grading containers, third exits; the commands exit 1
  after a stop so a chained next step does not run.

**One reading to confirm (R26, marked as implementing PREREG):** PREREG lines 245-246 say a regrade runs "alone, at
4 jobs". Step 7 reads "alone" as one grading at a time. Claude calls and a Terra ask can run at the same time as a
regrade. The run3 runner held off its other heavy jobs instead. If you want the stricter reading, the regrade would
wait for Claude and Terra to be idle, which slows the run but takes load off the regrade.

## 4. Small items left (fixed in the next round unless you object)

- **Terra:** a second run's stop at the loop-top wait does not say an earlier ask is unbooked (log only; the next run
  books it before any budget); the docstring's "outage that starts mid-ask" example is imprecise; the projection
  message rounds the needed amount to cents, so a stop can show equal figures.
- **Claude:** the error text can cut the CLI's last stderr line or the signal name; the docstring says every failed
  call's error names its rc, which is not true for model-check failures.
- **Grading:** a kill between moving rows aside and removing the marker gives one needless stop that says "0 rows
  moved"; the stop when the wait before the after-check fails should say the rows are not checked yet; an unreadable
  marker should give a clear stop (now it is an "unexpected error" traceback); the wait log says "(left by an earlier
  run?)" for this run's own container; a few docstring lines.
- **Tests:** the crash test crashes real Python processes (section 5, item C). One new test also passes on v3; it
  stays as a regression guard.

## 5. Offers and side effects

- **A. Offline guard test for step 7's Terra path.** PREREG line 402: "the guard is first tested against
  `scripts/check_agent_spend.py`'s fake server with a tiny budget". That is done for the certifier, not for
  `run_testgen.py ask` as step 7 calls it. llm.py reads OPENAI_BASE_URL, so the test can point step 7 at the fake
  server without touching a frozen file. Free, offline. I recommend doing it before the first Terra ask.
- **B. report.py install.** The copy holds every report.py fix so far: incomplete inputs, per-set pools, the audit
  check by check, booked Terra charges in the spend total, the stop rule and completeness gate, rendering, C01-C04 and
  D01. Diffs against the repo:
  `$SP/fix_report/report_repo_vs_copy.diff` (315 lines) and `$SP/fix_report/test_report_repo_vs_copy.diff`. I
  install it only after you have looked. report.py is untracked in the repo, so no committed version changes.
- **C. Crash reports.** The crash test (`t_crash_signal_is_a_try`) kills real Python processes with SIGABRT, SIGSEGV
  and SIGBUS. macOS wrote 30 `Python-2026-12-06-*.ips` crash reports to `~/Library/Logs/DiagnosticReports`, dated
  00:36 to 01:30, the times of tonight's test runs. The critic opened the 5 from 00:55:09 and they match the test;
  I did not open the other 25. I will
  change the test so it fakes the exit code instead of crashing anything, and I will not run the suite again before
  that. I have not deleted the reports; say if you want them gone.

## 6. What I need from you

1. D1: a, b or c (I recommend b).
2. D1b: a, b or c (I recommend a).
3. D2: a, b or c (I recommend b).
4. D3: a, b or c (I recommend c).
5. OK to write DEVIATIONS entry 11 for the step 7 runtime rules as in section 3 (after the fixes, so it matches the
   final code), and whether R26 keeps the current reading of "alone".
6. Offer A (the offline guard test): yes or no.
7. Offer B: after you look at the diff, OK to install the report.py copy.
8. Offer C: delete the 30 crash reports or leave them.

After your answers: one fix round (your decisions, the section 4 items, the test change), then tests and
simulations, then entry 11. Then the freeze of step7_solve.py, report.py, step5_summary.py and their tests in a
FROZEN.md section. That freeze, the rest of step 6 (when you ask for it) and the GATE 3 report come before any step 7
call.
