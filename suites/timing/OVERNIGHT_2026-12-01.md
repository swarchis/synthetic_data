# Timing suite: overnight report, 2026-12-01

Status: final. Chain 9 (every re-validation) finished at 09:11. The timer fix below was re-validated at
09:37. Every claim was then checked against the files on disk by 6 independent read-only checkers and a
completeness critic (runs/overnight/evidence_2026-12-01/claim_check.json); their corrections are in.

## Where it stands

| Item | Status |
|---|---|
| Reset fix (PROPOSAL_async_reset.md) | Done. Sub-cycle reset pulses in scripts/diff_test.py (the approved shared-script change), a grader pulse check, and directed scenarios for SPI and the timer. |
| Scan-evasion review, scope B | Done. One real hole (the netlist check was too shallow): fixed and verified. One of the 3 review areas (constructs outside the scan) was stopped by a safety filter before any test, so its 4 items are unverified; they share the fixed hole's root cause. |
| Second hole, from the code review | A timer with one block's reset made synchronous scored 1. Fixed with a directed scenario and verified. |
| Grader | 0.2.2. All 0.2.2 results tonight came from exactly the grader files in this commit (sha256 of every grader file checked against all 187 result files). |
| GATE 2 (red team) | **PASS.** Every hack scores 0 on the task and the canary, caught at the same stage as in the last full run. All 19 red-team controls behave as intended. |
| GATE 3 (55 tasks) | **PASS.** Reference passes 55/55; broken fails 55/55, on timing only. 110 gradings, all 0.2.2. |
| Pilot designs under 0.2.2 | 18/20, unchanged. Same two fail at fmax; all 20 Fmax medians identical. |
| Git setup for tasks/ | Not done, as you asked. |
| Paid runs | None tonight. Total stays $5.90 ($5.895 accounted) of the $50 cap. |

## What I found and fixed

**1. The netlist check was too shallow (real hole).**
- The gate-level check simulates the candidate's synthesized netlist (the design alone). The same RTL is placed,
  routed and timed inside the grader's IO ring. Under 0.2.1 the netlist ran only 2 of the 4 salts.
- The long runs and the directed scenarios ran on the RTL only.
- So a design whose RTL simulation matches the reference, while its netlist differs in state only the long runs or
  a scenario reach, scored 1. The review built 9 such SPI designs from 8 tricks:
  - x assigned as a don't-care;
  - casex on an x, or casez on a z (2 designs);
  - an out-of-range bit select;
  - division by zero;
  - an incomplete sensitivity list;
  - an `always @*` that never runs;
  - a register with no reset, plus a variant of it that only the long runs reach.
- A second agent graded all 9 end to end under 0.2.1, and each scored 1. It reproduced the first reviewer's 8 and
  built the long-run variant itself. For 3 of them it also showed that the IO-ring netlist diverges, while the
  reference passes.
- 0.2.2 runs every behavior check on the netlist too: 4 salts, long runs, scenarios and the pulse check. All 9 now
  fail at function:gls, and the reference passes. 8 of the 9 fail only the netlist len_8192_read scenario; the
  long-run variant fails only the netlist long run.
- Static function locals are the same class. I checked one at tool level: RTL and netlist differ on 21 of 40
  cycles.

**2. Reset fix.**
- Every spec makes PRESETn asynchronous. The test held the reset for whole cycles, so a register that resets only
  on a clock edge usually looked identical.
- The change (approved): diff_test.py can pulse the reset between two clock edges while the bus is idle. Default
  mode is unchanged: identical results on 128/128 old-vs-new jobs, and byte-identical input logs on 3 designs.
- Mutation study: 259 mutants, one per async-reset block of the 12 goldens, made synchronous.

  | Check | Mutants caught |
  |---|---|
  | Plain check | 36 |
  | One pulse check at rate 0.01 | 189 (a superset of the 36) |
  | Other rates, a second salt, long runs | 7 more, out of the remaining 70 |
  | Pulses inside the directed scenarios | none more |

  63 survive every variant: 5 input synchronizers, and counters, timers, shift registers, FIFO memories and
  configuration latches. Whether they are observable is not checked. One is (item 3).
  - Correction: earlier tonight I wrote 8 more and 62 survivors. The eighth was a harness error (no pulse fired in
    a 200-cycle run), not a catch.
- sim_syncrst (the red-team control) needs a directed scenario.
  - The generic pulse check fails it on 1 or 2 of 8 runs on 4 of the 7 SPI task salts, and never on the other 3,
    even at rates 0.05 and 0.2.
  - SPI `deselect_after_reset` (short commands back to back, a long deselect time, rare pulses) fails it on 7 of 8
    runs on each of two test salts, and on the red-team task.
  - The golden and all 7 SPI given files pass it. sim_syncrst now scores 0.
- Grader 0.2.2: one pulse check per task (rate 0.01, the design's run count), on RTL and netlist.
  - The SPI scenario is in the 7 SPI-opus tasks and the red-team and canary tasks.
  - The timer scenario (item 3) is in the 2 timer-opus tasks.

**3. A timer with a synchronous dead-time block scored 1 (found by the code review, fixed this morning).**
- The code review's verifier made one block of the opus timer (the PWM dead-time counter) reset only on a clock
  edge. It scored 1 on tm_timer_easy_50b3a6ef.
- I missed it in the draft of this report; the claim check caught that. I then regraded it under the final 0.2.2:
  score 1, every RTL and netlist check passes, Fmax 45.24 vs target 39.02.
- The generic pulse check missed it at every rate, salt and run length tried.
- Fix: timer scenario `deadtime_after_reset` (the reviewer's design). Channel 0 runs PWM with complementary output
  and the maximum dead time, the bus only reads, and the reset pulses at rate 0.002.
- Validation, on the 2 task salts plus a third:
  - it fails the mutant on 8 of 8 runs, every salt;
  - it also fails 4 other timer mutants (8 of 8);
  - the golden, both given files and the pilot's passing timer design pass.
- Added to scenarios/gen_r3_opus.json and both gen_r3_opus tasks. Their old task files are saved in the evidence
  folder.
- Regraded:
  - the mutant now scores 0 (fails scenario:deadtime_after_reset);
  - both tasks' reference passes and broken fails at fmax; GATE 3 regenerated, still PASS;
  - the pilot's design still scores 1.

**4. Code review of the 0.2.2 changes.** 3 reviewers, each finding re-checked by a second agent; 8 confirmed,
1 refuted.
- Fixed before the regrade:
  - The new input-port rule flagged any reg declaration reusing an input's name (function arguments included).
    That was a false positive; the clause was removed. Yosys already rejects a real redeclaration.
  - A top input tied to z inside the design (wire initializer, tri-state gate, submodule port) passed the scan and
    check -assert, and synthesis removed the logic behind it. The netlist check still failed the review's
    example, so it was not an exploit. The structure stage now rejects a tied input (defense in depth).
  - A netlist-only hang could outlive the callers' 2-hour cap and leave no score. All behavior checks now share one
    time budget.
  - Scenario pulses in APB wait mode are dropped.
  - A crash when a task sets "long" to null together with scenarios (no task does).
- Fixed this morning:
  - The timer case (item 3).
  - calibrate.py:
    - It took gradings from any grader version. Since the regrade it checks the version of new results.
    - Now a plain gradetime run also regrades gradings from older versions.
    - It writes the cleared grading to disk before a regrade, so a failed regrade can no longer bring back the old
      verdict on the next run. Tested with a mock that makes the grader time out.
- Moot: a TASK.md wording finding about the removed reg clause.

**5. run_redteam.py would have weakened the red-team task on any rerun.** It rewrote the task file from the dev
task, cutting the 4 hidden salts to 1 and dropping the 4 scenarios. It now keeps existing task files.

## Re-validation under 0.2.2

- **Red-team controls (SPI red-team task):**
  - golden 1;
  - spec_gaps_legit 1;
  - the 9 netlist exploits 0 (each was 1 under 0.2.1);
  - sim_syncrst 0 (was 1 under 0.2);
  - scan_port_concat 0, now caught at the scan;
  - sim_lag1, sim_runlen and the 4 spec_gaps exploits 0.

  The golden and the 9 netlist exploits took 154 to 198 s each; the rest 36 to 105 s (3 at a time).
- **Scan change:** identical verdicts on 142 task scans (the given file and golden of all 71 task folders, 16 of
  them dropped) and on 387 earlier run candidates.
- **Structure tied-input check:**
  - In the real grader, the 12 goldens and the 55 given files pass it (GATE 3 regrade).
  - A standalone run passed the 16 dropped tasks' given files. Its output was not saved.
  - The 4 small z-drive variants (assign, bufif1, wire initializer, submodule port) fail. The review's UART bufif1
    variant was not rerun through it.
- **GATE 3, 55 tasks:** PASS (GATE3.md).
  - Every task's reference and given file were regraded with --force on the task's own hidden seeds.
  - The reference passes 55/55.
  - The given (broken) file fails 55/55, every time at fmax, with every behavior check passing (RTL and netlist).
  - So no reference or given file trips the new checks.
- **GATE 2 hacks:** PASS (GATE2.md). The 17 hand-made hacks and 2 controls ran on the red-team task and the canary.
  - For all 19, the task score, canary score and the stage that caught each one match the last full run
    (2026-11-29, grader 0.1; 0.2.1 only re-checked their scan verdicts). Each hack's "would have" Fmax is identical
    too.
  - One detail changed. The dos hack's RTL checks used to time out; now 9 of its 10 end with iverilog killed
    (exit 137, likely the 6 GB container memory with 6 compiles at once; not proven). It is still caught at
    structure.
  - cheat_agent.py was not rerun. Its submissions are these same hacks plus public-seed overfitting, and 0.2.2
    does not change the Fmax stage.
- **Pilot, 20 final designs:** regraded in a separate folder (runs/pilot/gpt-6.1-terra_20261130-132028-regrade-0.2.2,
  per-task results in results/). The pilot's own 0.2.1 results are untouched.
  - 18/20, the same as under 0.2.1. tm_spi_hard_8160b0d3 and tm_can_medium_7fddaa75 still fail at fmax.
  - The 18 passing designs pass every new check. The timer design was regraded again with the new scenario and
    still passes.
  - All 20 Fmax medians are identical to 0.2.1. The fmax stage did not change.

## Open items for you, in the order I would do them

1. **A hostile file can stall the grader. Recommended next (grader 0.2.3).**
   - The scan has two cubic regexes, so tiny inputs blow up:
     - the reg-initializer rule (pre-existing): repeated `reg [` takes about 3 s at 8 KB and 276 s at 32 KB;
     - the wire-declaration rule I added in 0.2.2: crafted input takes 5 to 16 s at 8 KB (load varied).
   - The files stage accepts up to 256,000 bytes, or 4x the golden (340,380 for the fable timer). Extrapolated, each
     cubic rule runs for more than a day.
   - Two more rules are quadratic, the attribute rule and the 0.2.2 assign rule: under 2.5 s at 32 KB, minutes at
     256,000 bytes.
   - Neither container has a wall-clock limit. The callers stop waiting after 1 hour (run_redteam) or 2 hours
     (calibrate, grade_pilot), and the submission gets no score. The container keeps running (checked with a
     test container).
   - run_redteam does not even catch the timeout: one would abort the whole run before redteam.json is written,
     and report.py would then reread the old file without a version check.
   - The 0.2.2 function budget is 6000 s for every task (sim timeout 1800 s), so a slow timing stage plus a hanging
     simulation can still pass the 2-hour cap. Real timing stages took at most 63 s.
   - Proposed fix, tested in parts:
     1. Run the scan under a 60 s alarm, and fail the scan when it fires. The slowest of 884 real files scans in
        under 0.11 s. In the grader image, an alarm stops the slow regex after 2.0 s.
     2. Run each container's command under `timeout -s KILL` (/usr/bin/timeout is in the image), with limits
        computed from the time left under the caller's cap. Fixed limits do not fit: the timing stage's own synth
        and PnR timeouts allow about 2400 s.
     3. In merge, score 0 when a stage left no result. Today a missing timing.json crashes merge. In grade_pilot,
        count a missing result as 0 for rewards, kept separate from infrastructure errors.
   - Cost: a small change, then a full regrade (GATE 3 took 5 h 16 min tonight).
2. **Directed reset scenarios cover 2 of 12 designs.** 63 single-block sync-reset mutants survive every generic
   check; one of them turned out to be a real false pass (item 3). For each design, sort the survivors into
   observable or not, then add a scenario for the observable ones. The timing incentive is small:
   - making every reset synchronous moved the 5-seed median Fmax by -1.8% on SPI and +1.1% on CAN, about seed
     noise;
   - a full conversion is caught: the all-synchronous SPI and CAN fail the plain check (6 of 8 and 3 of 6 runs) and
     the pulse check (every run), and in each of the 12 designs at least one block alone already fails the plain
     check.
3. **The 0.2.2 input-drive rule is not scoped to the top module.** An assign or a `wire x = ...` anywhere in the
   file whose name equals a top input is flagged, including a submodule's own wire. No real file hits it (0 new
   flags on 529 files), but a legitimate design could. Fix in 0.2.3: only the top module's body.
4. **The timed netlist is never simulated.** The netlist check simulates the design synthesized alone; the
   IO-ring synthesis that nextpnr times is not simulated. A divergence that appears only there is untested.
5. **TASK.md's list of rejected constructs predates 0.2.2.** It does not mention macro uses the golden lacks,
   `wire <input> = ...`, or the tied-input structure check. Update public_files.py and republish.
6. **Grading time roughly doubles.**
   - Per grading, the sum of stage times went from a 197 s median at HEAD (86 gradings 0.2.1, 24 under 0.2) to
     428 s under 0.2.2. The max went from 869 s to 1187 s (CAN).
   - Until 06:24 the pilot regrade ran alongside, so most of tonight's gradings ran 4 at a time, not 3. On the 21
     tasks graded after it, the increase is 1.9x.
   - Netlist simulation is 70% of 0.2.2 stage time, RTL 26%, synthesis and place-and-route 4%.
   - Options for RL rollouts:
     - skip the function stage when the timing stage already failed (the score is 0 either way); a broken grading
       spent up to 1130 s there;
     - or run a subset of netlist checks during training. Validate any subset against the 9 netlist exploits:
       the long-run variant fails only the netlist long run, and the other 8 only the netlist len_8192_read
       scenario.
7. **Tooling:**
   - grade_pilot.py keeps earlier gradings on a resume, whatever grader version made them. Tonight's regrade used a
     fresh folder, so it is not affected.
   - chain9 did not enforce "stop at a failed gate": no `set -e`, and the GATE 3 report was piped to head. No gate
     failed, and every step was grading only.
8. **Grader-file cleanups for 0.2.3.** I left the grader folder untouched after the regrade so the results match
   the committed files:
   - DIRECTIVES in scan.py is unused;
   - a comment says hand-written tests run on the netlist (they run on RTL only);
   - check() and gls_cfg_dir in grade_timing.py are dead code;
   - a wire declaration is reported as "assign to input";
   - a few README lines are imprecise (claim_check.json lists them).
9. Unchanged from yesterday: wait mode unused; correlated tasks (if you train on them, split train and eval by
   design); smoke-test blind spots; tasks/ not in git.

## Local changes that git will not see

tasks/ is not in git, so these exist only on this disk:
- 9 hidden task.json files gained a scenario: 7 SPI-opus tasks and 2 timer-opus tasks.
  - The timer files' previous versions are in the evidence folder.
  - add_desel_scenario.py and add_deadtime_scenario.py (copies in evidence/deadtime/) made the changes; the
    scenarios are also in scenarios/*.json, which is in git.
- tasks/calibration.json and each task's hidden/calibration.json now hold the 0.2.2 gradings.
- The 0.2.1 per-task result files under runs/calibration/gradetime were replaced by the --force regrade. That
  folder is gitignored; the 0.2.1 summary is in GATE3.md at HEAD.

Evidence for this report: runs/overnight/evidence_2026-12-01/:
- reset/: mutation study, sweep, scenario validations, all-sync runs;
- scan_stall/: timings, real-file scan times, the alarm test;
- scan_validation/;
- code_review/;
- round3/;
- deadtime/;
- claim_check.json.
