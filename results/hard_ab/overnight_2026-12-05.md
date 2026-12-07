# hard_ab overnight report, 2026-12-05

Written by Claude during the run; updated as steps finish. **Resumed at 11:40 PST on your word ("resume GATE 2 ...
then the rest of the paid runs under the $30 cap"). GATE 2 approved at 11:45 ("yes to all 4, go with your
recommendations"): DEVIATIONS entry 8 and the decisions in entry 9.** Next: step 6 (bug sets), then step 7.

**Step 6 started at 12:40 PST.** FROZEN.md section "Step 6: before the first hard_ab bug set is built" (12:40, 102
files) holds the certifier decision, the kill-rate, queue, screen and audit settings, and the 16 current sets
(`results/hard_ab/step6/current/`, 40 bugs each). `experiments/hard_ab/step6_killrates.py` runs the frozen
tier_bugs.py kill rates, queue and screen for all 16 designs, 4 at a time (log: `results/hard_ab/step6/chain.log`;
status: `python3 experiments/hard_ab/step6_killrates.py --status`). 3,364 candidates in all, 420 of them
blocking_assign (measured, then dropped at the queue as entry 3 says). First design done at 12:57: gen_r13_fable (B)
66 easy, 5 medium, 5 hard. Its screen hit a Yosys error on every candidate: equiv_make crashes on its signal
`req_gate` (the name equiv_make gives `req`'s gate copy); PREREG item 7 sends such candidates to the audit, and no
other design has a `_gate` or `_gold` name. Not started: the audit and certificates (`step6_select.py`, in review
before its freeze), the current-set kill rates (`step6_current_killrates.py`) and the tiered task folders
(`step6_tasks.py`).

**Status as of 11:30 PST: GATE 1 is done, and the
experiment stops here on your word ("stop progressing on more designs just finish what we have done").** You answered
items 1 to 5 (next section). The tooling freeze ran at 11:07 and the paid certifier dry run from 11:08 to 11:29:
gpt-6-luna and gpt-6.1-terra each certified 21 of the 22 bugs, all 13 S6-kept bugs included; 47 requests, none
failed; $1.34 of the $3 cap in guard dollars, about $0.67 billed (GATE 1 section). It collected the 4 requests of my
09:22 error first and sent none twice. Item 5 is decided in DEVIATIONS entry 8: step 5 defects count per root cause
per design, arm A 7 (0.875 per design) and arm B 6 (0.75), so the early warning is not tripped. GATE 2 is not
approved and not started; if the experiment resumes, it still needs your OK on entry 8's 4 flagged arm B fixes.
Sections not marked otherwise are as of 09:26.

As of 09:26 PST: **My error at 09:22 PST: the paid certifier dry run started without your yes.** Rechecking the
freeze command, I ran a copy of it that still held its last line, which started dryrun.sh. I killed it 14 seconds
later, after it had sent 4 requests: at most $0.64 in guard dollars (about $0.32 at list price). Item 1 has the
details. Step 5 is done (all 16 designs passed under DEVIATIONS entry 8's rules, which need your OK at GATE 2; entry
8 flags 4 of the passes, all arm B: 3 fixes relaxed a spec rule, and 1 changed diff.json beyond removing illegal
stimulus). GATE 1 waits for your yes. GATE 2's per-design table and the part of its estimate that needs no dry run
are in `results/hard_ab/gate2/GATE2.md`; the rest of GATE 2 waits for the dry run (certification at its rate) and
your OK. As counted, step 5 trips the stop rule's early warning (arm B 1.00 defects per design, arm A 0.88). Whether
it stays tripped turns on readings you pick (item 5): merging a defect re-fixed in a second fix round lowers arm B's
count; counting gen_r11_fable's lint wire, or the 7 split structural issues (5 of them arm B's), raises it; leaving
out arm A's 4 lint wires, or gen_r10_opus's probe, lowers arm A's. The rule itself is decided at GATE 4, after step
7's confirmed spec defects and golden bugs are added (PREREG). Numbers come from the files named next to them.

## What I needed from you (answered 2026-12-05)

Your answers: 1 yes; 2 yes, on my recommendation; 3 yes, on my recommendation (committed as ab9b016); 4 not now; 5 ok
on my recommendation, made after an independent check (4 read-only judges and 2 refuters:
`results/hard_ab/gate2/item5_panel.json`) and written into DEVIATIONS entry 8. The items below are as of 09:26.

1. **Yes or no on the paid certifier dry run, cap $3.** Only the 4 requests of my 09:22 error have been sent (next
   bullet).
   - **What happened (my error):** at 09:22:27 PST, to recheck the freeze command with `--print`, I ran a copy of the
     GATE 1 block from which I had cut the `&&` before its last line, so that line ran on its own and started
     dryrun.sh (gate1_regen.sh would have followed it). I killed the chain, dryrun.sh and its container at 09:22:41.
     Its first ask had sent 4 requests at 09:22:29, attempt 1 of bugs m0098 and m0103 to gpt-6-luna and to
     gpt-6.1-terra, and OpenAI created all 4 (`results/hard_ab/gate1/certify_dryrun/ledger.jsonl`: 4 sent, 4 created,
     no other entry). The guard booked their worst case, $0.64 in guard dollars (about $0.32 at list price); at
     certify.py's likely cost (largest prompt) they are about $0.23 (about $0.12). OpenAI finishes and bills them
     whether or not anyone collects them. The tool files it ran match the sha256 lines in
     `results/hard_ab/gate1/certify_dryrun.log` and are unchanged since, so they are the bytes the freeze will hash;
     FROZEN.md and GATE1.md are unchanged. With your yes, the start command resumes this run dir: dryrun.sh's first
     ask collects the 4 without sending them again, and they count against the same $3. With a no, they stay
     uncollected. I did not cancel them: that is a call with your API key, and your yes would use them. DEVIATIONS
     entry 5 records this.
   - Your "go with A" stands: dryrun.sh's order (all of attempt 1 first, S6-kept bugs first within it) and the $3
     cap. You gave it knowing that attempt 2 gets 5 of its 44 requests if every attempt-1 witness fails, and that the
     other order can drop every S6-dropped bug when many attempts fail, but before two margins were known (DEVIATIONS
     entry 5): how long the answers may be before the cap cuts attempt 1 (9,224 output tokens each), and that one
     failed Terra request leaves that bug with no Terra answer. Numbers in the GATE 1 section.
   - The other order, S6-kept first (both attempts of the S6-kept bugs, then those of the S6-dropped bugs), sends the
     same 44 requests if no attempt-1 answer fails. If every attempt-1 answer fails, the same $3 sends 23 of the 26
     S6-kept attempt-2 requests instead of 5, but 1 of the 18 S6-dropped attempt-1 requests instead of 18, and 1 of
     their 18 attempt-2 requests (`results/hard_ab/gate1/certify_dryrun_estimate.txt`; every request at its likely
     cost, none failing). PREREG rests the decision on which tiers need certificates on the 13 S6-kept bugs, and the
     build prompt asks for each model's count certified out of 22, which that case leaves without answers for most of
     the 9 S6-dropped bugs. The S6-dropped bugs take $1.04 of attempt 1's likely $2.53. dryrun.sh does not run that
     order, and certify.py's ask takes every bug in its run dir, so it needs dryrun.sh and certify.py (or the run
     layout) changed and retested before the freeze, which hashes both.
   - Order: first the commit block (Commit section; answer item 3 before it), then your yes here and your OK on item
     2, then one command that runs the tooling freeze and, only if the freeze succeeds, dryrun.sh and then
     gate1_regen.sh (GATE 1 section). If your OK on item 2 asks for changes, or your item 5 answer comes after the
     commit, I make those DEVIATIONS.md edits and give you a one-file commit to run before the freeze, so the freeze
     labels the file clean and the text it hashes is in a commit. If your yes comes before you run the commit block,
     I give you the block with its last line changed to say only GATE 2 is not approved yet. DEVIATIONS entry 6 puts
     the freeze after GATE 1 and before the paid dry run; dryrun.sh freezes nothing (it writes sha256 lines to its
     own log only).
   - For scale: GATE2.md's early estimate leaves $9.42 of the $30 at run3's mean final answer length, $7.54 at its
     longest final answer and $5.62 at the longest of all 96 run3 Terra suites, after the dry run's $3 cap, 128 Terra
     suites and up to 64 re-measures. That money is for certificates and cross-family survivor certificates, so step
     3's certifier proposal has to fit in it with room left for the survivor certificates. PREREG sets the GATE 2
     Terra estimate aside before any certificate is bought; no record says yet which figure, and none of them counts
     failed requests, the guard's send rule or certificates bought again after a rebuild (GATE 2 section).
2. **OK on `experiments/hard_ab/DEVIATIONS.md`** (entries 1 to 7 and "Open"). The tooling freeze waits for it and
   hashes the file as you approve it. Entry 8 does not hold it up: it needs your OK at GATE 2 (I fixed the file's
   header, which said every entry needs it at GATE 1), and GATE 2's full estimate waits for the dry run. Entry 8
   flags four arm B fixes for that OK, and none in arm A. Three relaxed a spec rule on legal input timing, so that
   stimulus diff.json makes became legal instead of being removed (gen_r9_fable, gen_r15_opus, gen_r15_fable); entry
   8 does not call them beyond the fix rules (PREREG's fix rules limit RTL and diff.json changes, not spec changes,
   and fix.md asks a spec fix to state what the RTL does). gen_r13_opus's fix changed diff.json beyond removing
   illegal stimulus, which entry 8 reads as beyond what fix.md and PREREG allow. Entry 8's rule that a structural
   issue counts only if both verifiers uphold it left 7 split issues uncounted, 5 of them in arm B. All of this needs
   your OK at GATE 2 (step 5 section). Entry 8 also names an alternative for gen_r15_opus, which changes diff.json
   beyond what the fix rules allow and so needs its own OK. A no to gen_r9_fable's fix drops that design from the
   analysis unless you allow it a third fix round; a no to one of the other three fixes gives that design its second
   fix round (for gen_r15_fable, likely with no fix inside the rules either; step 5 section). I also corrected entry
   5: before your "go with A" you had been told the 5-of-44 figure, so only the margins came after it, and it now
   gives the other order's numbers. GATE 2's estimate under the $30 cap needs the dry run's certification rate (step
   3), so it waits for item 1.
3. **OK or no on committing `scripts/diff_test.py`** (a shared script: the opt-in `phase_offset` key, 6 lines, off by
   default). Step 4's design checks ran on these bytes, and so did step 5 (FROZEN.md's Step 5 section hashes them,
   406da031…, as a tool its agents and reinstall run). 11 search refuter runs in step 5 set the key in their own
   diff.json variants (gen_r8_opus, gen_r9_fable, gen_r10_opus, gen_r11_opus, gen_r11_fable). PREREG's kill rates
   (step 6) need it on, and `experiments/hard_ab/bugs.py` writes it into their config. The main commit adds those
   records and bugs.py but not this script (an OK adds a commit of its own before it; Commit section), and the
   committed diff_test.py has no such key (every run starts at phase 0). So a no leaves them resting on an
   uncommitted change; decide this together with the commit.
4. Optional: the check_source fix in `scripts/testgen.py` (shared script; task chip "Close three check_source
   bypasses in testgen.py"). hard_ab's own witness rules close all three bypasses for the audit and the certifier.
   Step 7 grades model suites with the shared check_source, which still allows them.
5. **Which step 5 count the stop rule uses, best fixed now, before any solver data.** I write your answer into
   DEVIATIONS entry 8: given with item 3, before you run the commit block, so the commit and the freeze hold it;
   given later, in a one-file commit before the freeze (item 1's Order); entry 8 takes it by GATE 2 at the latest.
   PREREG counts one defect per distinct root cause that needs its own fix, per design (Counting). Arm A is 7 defects
   (0.875 per design) unless a reading below changes it. Arm B is 8 (1.00) as `step5_summary.py` counts (it adds up
   each fix round's defects); 7 with either gen_r9_fable's or gen_r11_fable's fix round 2 merged into its fix round 1
   root cause; 6 with both. Counting gen_r11_fable's lint wire adds 1 to arm B. Counting the 7 split structural
   issues (a no on entry 8's rule for them, item 2) adds 5 to arm B (4 with gen_r11_fable's repeat merged) and 2 to
   arm A. Two readings lower arm A, each a departure from PREREG's Counting, as counting gen_r11_fable's wire is:
   leaving out its 4 lint wires (each counted only because a sampled mutant landed on it) gives 3 (0.375); leaving
   out gen_r10_opus's probe, if the generator's kill left it there (not checked), gives 6 (0.75); both give 2 (0.25).
   At 3 or 2, arm B is above arm A under every merge reading; at 6, unless both merges are taken. PREREG has
   report.py compute the stop rule and hashes it before the first solver call (a later change only logged, with both
   outputs shown), so a reading picked at GATE 4 would be picked with step 7's results known. The step 5 section has
   the facts behind each reading.

## GATE 1 (step 2): approved; dry run done at 11:29 PST

- **Dry run result** (`results/hard_ab/gate1/certify_dryrun/report.json`; GATE1.md): gpt-6-luna certified 21 of 22
  bugs (S6 kept 13/13, S6 dropped 8/9; m0288, hard, blocking_assign, failed both attempts; m0098 passed on attempt 2)
  and gpt-6.1-terra 21 of 22 (S6 kept 13/13, S6 dropped 8/9; m0017, medium, reset_missing, failed both attempts). 47
  requests (Luna 24, Terra 23), 0 failed, 0 at the output limit; $1.3385 of $3.00 in guard dollars (Luna $0.153,
  Terra $1.1855), about $0.67 billed. The ledger sends every request unit once; the 4 of my 09:22 error were
  collected first. Order: the commits ab9b016 and 5a8da6c (pushed), the tooling freeze at 11:07:57 (28 files, all
  clean; the section matches its `--print` check), dryrun.sh from 11:08:53 to 11:29:19, then gate1_regen.sh (done
  11:29:20; GATE1.md not stale). The bullets below are as of 09:26.


- Checks (a) to (d) pass (`results/hard_ab/gate1/GATE1.md`).
- My 09:22 PST error ran the dry run for 14 seconds before your yes and the freeze: 4 requests sent, not yet
  collected (item 1).
- Three more adversarial review rounds ran (the second, third and fourth). Every finding was checked by a skeptic
  before it was fixed. Each code fix is tested on the new code and on the code before it, except three that no test
  runs: dryrun.sh's sha256 logging; dryrun_estimate.py's second-review changes (a wider stale check, the spend after
  the first ask, and a reworded budget line); and keep_limits.py, added in the second review (it counts the audit
  records for DEVIATIONS entry 4; rerun at 05:26, same output). Rerun at 05:17, dryrun_estimate.py gives the same
  estimate but for its time stamp. None changed a GATE 1 result.
  - Second review: two ways a model-written test gets past `check_source` (`functools.wraps`, and names spelled with
    compatibility characters), now refused by hard_ab's own witness rules; dryrun.sh now stops if a request is still
    unfinished after both asks of an attempt; GATE1.md reports a dry run that started and has no report.
  - Third review: a third bypass (a `# coding: utf-7` line hides code from the check, and Python runs it), now
    refused; certifier text that is not valid UTF-8 is refused instead of crashing the check. An auditor's witness
    file that is not valid UTF-8 still fails the audit's harness check, which stops the audit run (DEVIATIONS
    entry 4).
  - Fourth review: gaps in tests and records only. New tests: two utf-7 openings only the new scan catches, a
    collected request that ends in an error, and three one-line mutants of witness.py that the tests must catch.
- The dry run at $3 (`results/hard_ab/gate1/certify_dryrun_estimate.txt`; guard dollars, twice list price, so the
  OpenAI bill is about half):
  - Attempt 1 is 44 requests (22 bugs x Luna and Terra): likely $2.53, worst case $7.02; $0.47 left for attempt 2.
  - If every attempt-1 witness fails its check, attempt 2 gets 5 of its 44 requests (the other order: item 1).
  - The cap sends all of attempt 1 while every answer has at most 9,224 output tokens (run3's 16 final Terra suite
    answers: 7,466 on average, at most 8,442; its 80 Terra probe suites, same settings, reached 9,442).
  - One failed Terra request is billed at its worst case: $2.72 spent, and its retry no longer fits (that bug gets no
    Terra answer). One failed Luna request: $2.55, retry fits.
  - $5.25 sends every request at the likely cost even if every attempt-1 answer fails; $14.05 sends every request at
    its worst case.
  - ETA (`results/hard_ab/gate1/dryrun_eta.txt`): about 18 min at the runner's median Terra rate, 172 min at its
    slowest; 21 and 191 min if every attempt-1 witness fails.
- Start, after the commit block (Commit section), your yes on item 1 and your OK on item 2, from the repository root.
  First the tooling freeze: it appends a section to FROZEN.md with the sha256 of the files DEVIATIONS entry 6 lists
  (freeze.py included); of five more that entry 6 now names as added after step 5 and no FROZEN.md section holds
  (audit.py imports audit_check.py; audit.py and certify.py read prompts/audit.md and prompts/certify.md; witness.py,
  diffcheck.py and testgen.py import scripts/sim.py; test_spend_guard.py imports the fake server of
  scripts/check_agent_spend.py, which PREREG names for the guard test); of DEVIATIONS.md itself, the text the note
  says you approved; and the settings entries 2 and 3 say go there. Every other shared script these files import,
  tests included, is hashed in FROZEN.md's Step 1 or Step 5 section and unchanged since (checked with an import
  scan). I ran its freeze line alone, with `--print` and no start line, at 09:26 PST: 28 files, FROZEN.md unchanged
  (item 1 has what my earlier attempt at this check did). The `&&` starts the dry run, and gate1_regen.sh after it,
  only if the freeze succeeds (it prints "appended 'Tooling freeze: after GATE 1, before the paid dry run' with 28
  files to experiments/hard_ab/FROZEN.md"):

      H=experiments/hard_ab
      N="DEVIATIONS entries 1 to 7 and Open approved at GATE 1 (DEVIATIONS.md is hashed in this section)."
      N="$N Equivalence screen (entry 2): -seq 5, 300 s per round, at most 25 rounds per proof (50 per candidate),"
      N="$N its three rules. Every blocking_assign candidate is dropped from the tiered sets (entry 3: tier_bugs.py"
      N="$N queue --drop-op blocking_assign)."
      python3 $H/freeze.py "Tooling freeze: after GATE 1, before the paid dry run" --note "$N" \
          $H/freeze.py $H/audit.py $H/certify.py $H/dryrun.sh $H/equiv_screen.py $H/bugs.py $H/tier_bugs.py \
          $H/gate1_report.py $H/make_dryrun_bugs.py $H/dryrun_estimate.py $H/witness.py $H/gate1_regen.sh \
          $H/dryrun_eta.py $H/keep_limits.py $H/gate1_fix4_tests.sh $H/test_audit.py $H/test_certify_check.py \
          $H/test_reports.py $H/test_screen.py $H/test_spend_guard.py scripts/diff_test.py scripts/diffcheck.py \
          $H/audit_check.py $H/prompts/audit.md $H/prompts/certify.md scripts/sim.py scripts/check_agent_spend.py \
          $H/DEVIATIONS.md &&
      { nohup sh -c 'experiments/hard_ab/dryrun.sh; experiments/hard_ab/gate1_regen.sh' >/dev/null 2>&1 & }

  Log: `results/hard_ab/gate1/certify_dryrun.log`. It stops on its own before any later request if both ask processes
  of an attempt exit with an error, the check step does, or a request OpenAI created is still not collected after
  both asks. Failed requests do not stop it: an ask stops sending after 3 in a row, or when the budget no longer
  covers the next request's worst case, and the run goes on. So an outage can end the run with bugs no answer
  reached, which report.json lists as not certified with 0 attempts checked; GATE1.md does not flag them (DEVIATIONS
  entry 5). The log's STOPPED lines show only an ask that stopped sending. A bug can also end with no answer and no
  STOPPED line, if its requests fail while the ask goes on (never 3 failures in a row, and the budget still covers
  the next request); the log's error lines for that bug show it. A witness that fails its check does not stop it
  either: that sends the bug to attempt 2. When dryrun.sh ends, done or stopped, the command runs
  `experiments/hard_ab/gate1_regen.sh`, which puts the result in GATE1.md (its log:
  `results/hard_ab/gate1/gate1_regen.log`). dryrun.sh resumes the run dir my 09:22 error left, and its log keeps that
  start's lines: its first ask collects the 4 requests before it sends any new one.

## Tests (free; `results/hard_ab/gate1/tests/fix4_tests.log`)

Each test runs on the new code. test_certify_check, test_reports and test_audit also run on the code from before the
review fixes they cover, and test_certify_check and test_audit on mutants. The old code and the mutants fail only
checks of those fixes, apart from 2 setup crashes in test_reports (see its row). 8 of these checks are older ones
(4 dryrun.sh loop checks, 4 GATE1.md lines) that later fixes changed to expect the new calls or text.

| Test | New code | Code before the fixes | Mutants |
|---|---|---|---|
| test_certify_check (witness rules, dryrun.sh stop rules) | 51 of 51 pass | before the third review: 9 fail; before the second: 20 of 50 fail | 3 witness.py mutants fail 2, 1 and 1 |
| test_spend_guard (the $ guard, fake OpenAI server) | 63 of 63 pass | | |
| test_reports (GATE1.md and the estimate) | 94 of 94 pass | before the second review: 11 of 92 fail (9 checks of its fixes; 2 crash because the old-code folder has no test_spend_guard.py) | |
| test_audit (audit harness, auditor prompt) | 99 of 99 pass | before the second review: 1 fails (the rules text) | 2 label mutants fail 2 each |

The chain ran twice with the same 13 results; the second run's logs record git HEAD 9094c61 (see "Found in passing").

## Step 5, the validity gate (free; `results/hard_ab/step5/STEP5.md`)

All 16 designs passed: 5 with no fix, 9 after 1 fix round, 2 after 2. Per arm, from STEP5.md (the step 5 part of the
stop rule's spec-defect rate):

- Arm A: 8 of 8 designs reached step 5; 8 passed, 0 cannot pass; 7 defects, 0.88 per design that reached step 5.
- Arm B: 8 of 8 designs reached step 5; 8 passed, 0 cannot pass; 8 defects, 1.00 per design that reached step 5.
- Spec length (GATE2.md, from `designs_dec04/<seed>/spec.md`; PREREG reports it alongside the rate): at step 4
  (commit 9094c61, the text step 5's first round reviewed) arm A's specs average 3,958 words and 266 lines, arm B's
  4,632 words and 276 lines (17% more words, 4% more lines). After step 5's fixes: A 3,964 and 266, B 4,689 and 276.
  The rate stays per design, not per rule (PREREG). 6 of arm A's 7 defects were fixed in the RTL and none of arm B's
  8 (Fixes by arm, below), so a per-word rate would not compare like with like.

**Early warning** (PREREG's stop rule, decided at GATE 4): arm B's step 5 rate is above arm A's (1.00 vs 0.88), so it
is tripped as counted. `step5_summary.py` adds up the defects of each fix round and does not merge one root cause
across rounds, and two arm B designs, and no arm A design, have a fix round 2 that re-fixed what their fix round 1
changed:

- gen_r9_fable's round 2 fixed step 5's own fix round 1, which had dropped the legal mid-run resets (the short levels
  they make were already fix round 1's D2).
- gen_r11_fable's round 2 rewrote the spec.md sentence its fix round 1 had rewritten (Input path, line 129). The
  claim it corrected (a frame in STATE PID or RXR on a recessive line ends by a timeout, false when a byte field is
  already in reception, for example PARERR in PID or RXDONE in RXR) was in the generator's sentence from the start,
  and fix round 1 kept it.

Arm A has 7 defects over its 8 designs (0.875) with or without merges. Arm B is 8 (1.00) as counted; 7 (0.875) with
either one merged into its fix round 1 root cause (gen_r9_fable's is the one defect a step 5 fix brought in); 6
(0.75) with both merged. Only the first is above arm A. Three facts point the other way:

- 4 of arm A's 7 defects are dead lint-sink wires with no reader, each counted only because a mutant the install
  sampled landed on it and its cluster was judged unreachable. Arm B's gen_r11_fable has the same kind of wire, still
  in the design (`gen_lin.v:1021`, `wire unused_ok = &{1'b0, PADDR[31:8], PADDR[1:0]};`), but none of its 13
  survivors (`tasks_gen/gen_r11_fable/survivors.txt`) is on it, so it is not counted. Counted wherever such a wire
  is, arm B has one more defect: 9 as counted, 8 with one merge (still above arm A), 7 with both. Counted nowhere,
  arm A has 3 (0.375), below arm B under every merge reading.
- gen_r10_opus's defect (arm A) is a probe its RTL marked "DEBUG PROBE (temporary)", and that design's only generator
  call was killed at the 120-minute limit (GATE 2 section). I did not check whether the kill left the probe in;
  gen_r10_fable (arm A, 0 defects) and gen_r11_fable (arm B) were killed the same way (corrected after step 5: this
  named only gen_r11_fable; the GATE 2 section lists all three). Without the probe, arm A has 6 (0.75), and arm B is
  above that unless both merges are taken.
- 7 structural issues are split (the simulation verifier upheld, the spec reader refuted) and not counted under
  DEVIATIONS entry 8's rule for them, which needs your OK at GATE 2: 5 in arm B (gen_r9_opus, gen_r11_opus, and
  gen_r11_fable's 3, one of them a round 2 repeat of its two round 1 issues) and 2 in arm A (gen_r8_opus,
  gen_r10_fable). Counted, they put arm B above arm A under every reading ("Also needs your OK at GATE 2", below).

You decide which reading counts: item 5 of "What I need from you". PREREG decides the rule at GATE 4, but report.py
computes it and is hashed before the first solver call, so the reading is best fixed before then. At GATE 4 the rate
also counts step 7's confirmed spec defects and golden bugs, so the outcome there does not turn on this reading
alone.

| Seed | Arm | Product | Status | Defects | Fix rounds |
|---|---|---|---|---|---|
| `gen_r8_opus` | A | SPI target | passed after 1 fix round | 2 | 1 |
| `gen_r9_opus` | B | SPI target | passed with no fix | 0 | 0 |
| `gen_r8_fable` | A | SPI target | passed after 1 fix round | 1 | 1 |
| `gen_r9_fable` | B | SPI target | passed after 2 fix rounds | 3 | 2 |
| `gen_r10_opus` | A | LIN responder | passed after 1 fix round | 1 | 1 |
| `gen_r11_opus` | B | LIN responder | passed with no fix | 0 | 0 |
| `gen_r10_fable` | A | LIN responder | passed with no fix | 0 | 0 |
| `gen_r11_fable` | B | LIN responder | passed after 2 fix rounds | 2 | 2 |
| `gen_r12_opus` | A | windowed watchdog | passed after 1 fix round | 1 | 1 |
| `gen_r13_opus` | B | windowed watchdog | passed after 1 fix round | 1 | 1 |
| `gen_r12_fable` | A | windowed watchdog | passed with no fix | 0 | 0 |
| `gen_r13_fable` | B | windowed watchdog | passed with no fix | 0 | 0 |
| `gen_r14_opus` | A | general-purpose timer | passed after 1 fix round | 1 | 1 |
| `gen_r15_opus` | B | general-purpose timer | passed after 1 fix round | 1 | 1 |
| `gen_r14_fable` | A | general-purpose timer | passed after 1 fix round | 1 | 1 |
| `gen_r15_fable` | B | general-purpose timer | passed after 1 fix round | 1 | 1 |

- **How it ran.** Each design went through PREREG's validity gate as DEVIATIONS entry 8 applies it, in Claude
  workflows run from this session (Opus 5.5, effort high), from 02:53 to 05:56 PST. Round 1 has 3 spec reviewers and
  a structural check; a round after a fix has a re-check of the changed text instead of the 3 reviewers, and the
  structural check again. Each finding gets 2 verifiers (spec reader and simulation) and is a defect only if both
  uphold it. Each cluster of the install's surviving mutants gets 2 refuters (directed and search); a cluster neither
  tells apart goes to 2 reach verifiers and is a defect (logic no input can reach) only if both say so. One fixer per
  design writes each round's fixes, and the fixed design is installed again (check_design.sh and the staging build)
  before the next round. At most 2 fix rounds. One run (gen_r9_fable round 2) used a saved script copy that differs
  from the frozen file only by its missing final newline (sha256 2def6ac2…, not 3544bb26…), so FROZEN.md's
  "byte-identical to the repository file before use" check did not hold for it (DEVIATIONS entry 8,
  `results/hard_ab/step5/runs/runs.log`).
- **Fixes by arm** (`experiments/hard_ab/SPEC_CHANGES.md`). Arm A's 7 defects are 6 in the RTL and 1 in the spec: 4
  lint wires with no reader (gen_r8_fable, gen_r12_opus, gen_r14_opus, gen_r14_fable), a redundant register and a spec
  sentence with two readings (gen_r8_opus), and a leftover debug probe that drove X onto lin_tx_o and IRQ
  (gen_r10_opus; 8 findings, one root cause). Arm B's 8 change no RTL. 5 are about diff.json stimulus and the spec's
  input-timing rules: stimulus the spec called illegal, fixed in diff.json (gen_r9_fable round 1, gen_r13_opus) or by
  relaxing the rule (gen_r15_opus, gen_r15_fable), and gen_r9_fable's first fix dropping the mid-run resets the spec
  allows, fixed in round 2 by putting them back and relaxing the rule. 3 are spec text that gave two answers or a
  wrong one, fixed to state what the RTL does (gen_r9_fable round 1, gen_r11_fable rounds 1 and 2).
- **Needs your OK at GATE 2:** the 3 arm B relaxations and gen_r13_opus's diff.json change (DEVIATIONS entry 8). Each
  relaxation widened what the spec calls legal to cover stimulus diff.json makes; the RTL is unchanged.
  gen_r13_opus's fix kept the spec and the RTL but went beyond removing illegal stimulus. It replaced a random
  freeze_i rule (steady, p_change 0.004, over a 2500-cycle phase), whose levels were all legal but one (run 4, cycle
  6302: `results/hard_ab/step5/gen_r13_opus/round1.json`), with 6 const phases, so every run now has the same 15
  freeze_i levels (diff.json's phases). And since const takes no random draw and diff_test.py draws all of this
  design's random stimulus from one generator, every later draw of each run (APB traffic, mid-run resets) changed
  too. That shift does not set this fix apart: after the first reset, diff_test.py draws for a possible mid-run reset
  in every cycle that is not a reset cycle, whatever the rate (line 173), so gen_r9_fable's net change (reset.cycles
  2 to 4, listed above as removing illegal stimulus) also changes every later draw of each run from cycle 2 on.
  gen_r13_opus's round 2 re-check, whose prompt asks that a diff.json change only remove illegal stimulus, reported
  nothing. gen_r9_fable has no fix round left; gen_r13_opus, gen_r15_opus and gen_r15_fable have one each. A no
  reopens that design's defect: gen_r13_opus, gen_r15_opus or gen_r15_fable gets its second fix round, but
  gen_r9_fable "cannot pass" under PREREG's Counting (2 fix rounds used, a confirmed defect not fixed), so it leaves
  the analysis (its defects still count for the stop rule) and arm B has 7 designs, unless you allow a third fix
  round as a deviation. For gen_r15_opus there is an alternative its fixer did not weigh: keep the spec and drive
  cap_i with a schedule of const phases, as gen_r15_fable's diff.json does. gen_r15_opus has the same mid-run resets
  (random_rate 0.001), and gen_r15_fable's schedule needed a spec exception at resets, so this alternative may still
  need that narrower relaxation (not checked). It also changes diff.json beyond removing illegal stimulus, so it
  needs its own OK. The toggle rule flips each of cap_i's 4 bits with p_flip 0.04, 0.012 and 0.025 by phase, about
  6,800 flips over the 8 runs at diff.json's rates (212.5 per bit per run), and step 5's verifier counted about 215
  levels that last one edge (`results/hard_ab/step5/gen_r15_opus/round1.json`); a schedule drops the rest, which are
  legal, and adds stimulus of its own. fix.md and PREREG allow a diff.json change only to remove stimulus the spec
  calls illegal, and step 5 applied that strictly once: gen_r9_fable round 2's re-check finding that dropping legal
  mid-run resets breaks the rule was confirmed by both verifiers. A round 3 re-check could flag the schedule the same
  way, and with no fix round left a confirmed finding would make gen_r15_opus "cannot pass". The rule was not applied
  evenly: gen_r13_opus's fix (above) is the model for this alternative, and its re-check reported nothing;
  gen_r9_fable round 3's re-check finding that a diff.json change adds legal stimulus split. gen_r15_fable's second
  fix round, after a no, would face gen_r9_fable's choice. Its one-edge cap_i levels come from mid-run resets (1 or 2
  cycles, diff_test.py line 174) that cut a level short while the phase schedule runs on (line 163); diff.json sets
  only how often a reset comes. So a diff.json change removes them all only by dropping the mid-run resets or holding
  cap_i constant, both of which drop legal stimulus, and a no there likely needs another OK or ends in "cannot pass"
  (read from diff_test.py and drivers.py; not run).
- **Also needs your OK at GATE 2: how structural issues are confirmed** (DEVIATIONS entry 8). PREREG gives the
  structural check one agent and does not say how its issues are confirmed; entry 8 gives each issue the 2 verifiers
  and counts it only if both uphold it. That rule keeps 7 structural issues out of the defect count, each split (the
  simulation verifier upheld, the spec reader refuted): 5 in arm B (gen_r9_opus, gen_r11_opus, and gen_r11_fable 2 in
  round 1 and 1 in round 2) and 2 in arm A (gen_r8_opus, gen_r10_fable). 5 of the 7 (gen_r11_opus, gen_r11_fable's 3,
  gen_r8_opus) report duplicated state, a register whose value always follows from another's, and the structural
  agent marked each fix optional. The other 2 (gen_r9_opus, gen_r10_fable) are spec wording about legal stimulus.
  gen_r11_fable's round 2 issue repeats its two round 1 issues. A no leaves PREREG's text, which does not settle
  these. If each issue then counted as one defect, arm B would gain 5 (4 with that repeat merged) and arm A 2, so arm
  B would be above arm A under every reading of the early warning; gen_r9_opus, gen_r11_opus and gen_r10_fable would
  need a first fix round and gen_r8_opus its second, and gen_r11_fable has none left, so it would be "cannot pass"
  unless you allow a third (the registers are still in its RTL; its round 3 structural check reported nothing).
- **Split findings** (`STEP5.md`, Rounds column). The 29 design rounds had 35 findings and structural issues, each
  checked by both verifiers: 20 confirmed (both upheld), 15 split (one upheld, one refuted), 0 refuted by both. The
  simulation verifier refuted none of the 35, so in practice the spec reader alone decided which were confirmed and
  which split. 8 of the 15 splits are review or re-check findings, which PREREG logs and leaves alone. 7 are
  structural-check issues (5 in arm B, 2 in arm A), left alone under DEVIATIONS entry 8's rule for them, which needs
  your OK at GATE 2 (bullet before this one). 10 splits are in arm B (5 on gen_r11_fable), 5 in arm A, 6 on designs
  that passed with no fix (3 of those 6 are structural issues, one each on gen_r9_opus, gen_r10_fable and
  gen_r11_opus). In all 15 the simulation verifier upheld and the spec reader refuted. One is gen_r9_fable round 3's
  re-check finding: fix round 2's diff.json change (reset.random_rate from 0 back to 0.0004) adds legal stimulus,
  which fix.md and PREREG allow only to remove illegal stimulus. Against the original diff.json the net change is
  reset.cycles 2 to 4.
- **Access** (`results/hard_ab/step5/access_classes.md`; DEVIATIONS entry 8). Over the 29 design rounds the screen
  flagged 150 of 7,427 tool calls (sums of its table). `step5_access_classes.py` sorts the 152 flagged paths into
  kinds: 35 are `ls` calls on the round's work folder (31 printed the other agents' folder names, 4 nothing:
  `head -0` failed); 106 are screen artifacts or the agent's own files (44 brace words, 31 own task outputs, 19
  `sed -i ''`, 12 paths inside a container); 11 fit no kind. I read those 11 and all 11 `docker ps` calls by hand
  (`results/hard_ab/step5/access_other_read.md`). None showed the contents of another agent's files. Against
  common.md ("Do not open, list or search anything else"): those 35 listings; 2 reach verifiers ran `ls` on the
  folder of their cluster's directed refuter, whose report they had (one saw 4 file names, the other nothing); and
  one listed its round folder with the output thrown away. Three refuters killed containers, each only its own
  simulation; one matched by a folder name that every design's refuter of that cluster number shares, and one also
  ran a `pkill -f` by command text that would have hit another agent's run with the same arguments. The 13 fix runs
  were not screened during step 5. I screened them at 06:10 PST (`access_fix<k>.txt` in each fixed design's folder:
  133 calls, 5 flagged). 3 flags are one incident that broke two rules of common.md (DEVIATIONS entry 8):
  gen_r10_opus's fixer wrote a dump of its own defects.json to this session's scratchpad, outside its work folder,
  and read it back twice. The other 2 read nothing (a `cmp` with a wrong relative path, which failed, and a
  `sed -i ''` artifact).


## GATE 2 (step 5): partly ready (`results/hard_ab/gate2/GATE2.md`)

- Built by `experiments/hard_ab/gate2_report.py` (free; read-only apart from its `--snapshot` mode, which wrote
  runner_record.json; added after the freeze) from: the runner's record of the 16 designs (the fields it uses from
  `experiments/gen_designs/state.json` and `calls.jsonl`, plus a few kept as provenance, copied with both files'
  sha256 to `results/hard_ab/gate2/runner_record.json` at 07:06 PST, so the runner's logs stay out of the commit as
  PREREG asks); step5_summary.py and step 5's round records; the installs after fixes; the designs as they are now
  (suite prompts built from designs_dec04, run3's from designs/; tasks_gen gives the same prompts); the specs at step
  4 (git 9094c61); and run3's measured Terra suites. All of these are in git after the commit below. I rebuilt
  GATE2.md at 09:19 PST in a clean clone of HEAD plus the commit's files (HEAD's shared scripts and state.json, no
  tasks_gen): byte-identical. The command in the script's docstring now writes through GATE2.md.tmp and removes it
  after a failure, so a check that fails leaves the last good GATE2.md in place and nothing for the commit to pick up
  (the script itself prints the report to stdout).
- Per design: arm, generator, lines, caught bugs and pool (at step 4 and now), gate retries, generator minutes and
  calls, step 5 status, defects found and fixed, and fix rounds. Defects per arm are STEP5.md's, with spec length
  (step 5 section). Gate retries are 0 for all 16. Lines and caught bugs changed only in the 6 arm A designs whose
  RTL was fixed; no pool changed. A note under the table lists what waits for your OK at GATE 2 (the 4 arm B passes,
  gen_r15_opus's alternative, and the 7 uncounted structural issues, with what a no to each would do), and a line
  under the arm lines names the 2 designs with a second fix round and gives each arm's count under each merge reading
  (item 5).
- Three generator calls (gen_r10_opus, gen_r10_fable, gen_r11_fable) hit the runner's 120-minute limit and were
  killed, so no token counts were recorded; the files each had written by then passed the gate as the design.
- Four generator calls ended in an API error (SSL certificate hostname mismatch) and the runner retried them:
  gen_r11_opus (84 minutes, then 88), gen_r14_fable (22, then 88), gen_r13_opus and gen_r14_opus (0.03 each).
  gen_r11_opus's retry carried on from the failed call's files: its final message says the folder already held a
  design from an earlier session, and the installed meta.json is one the failed call wrote (15:53, during that call).
  So gen_r11_opus (arm B) had about 173 generator minutes over two sessions, while three designs were cut off at 120.
  GATE2.md counts every call; `results/hard_ab/step4_summary.md`, built from state.json, shows only the retries, in
  its minutes and in its "Hours to install" (gen_r11_opus 1.7 there, 4.5 from its first try).
- Estimate, the parts that need no dry run (guard dollars), at three answer lengths: the mean (7,466 output tokens)
  and the longest (8,442) of run3's 16 final Terra suites, and the longest of all 96 run3 Terra suites (9,442; its 80
  probe suites ran at the same settings; mean over all 96 7,146). A Terra suite is $0.088 to $0.095 at the final
  mean; the guard's worst case per request is $0.262 to $0.273 (24,000 output tokens). 128 Terra suites: $11.66,
  $12.91 and $14.19. Up to 64 re-measures: $5.93, $6.55 and $7.19. Left of the $30 after the dry run's $3 cap, for
  certificates and cross-family survivor certificates: $9.42, $7.54 and $5.62. PREREG sets the step 7 and step 8
  Terra estimate aside before any certificate is bought; which figure is not chosen yet. Against the final mean, the
  final max sets aside $1.87 more and the all-96 max $3.79 more; the final mean keeps no margin. None of them counts
  these, though the guard does: failed requests (each booked at its worst case, about $0.27; PREREG asks a failed
  Terra request at most 2 more times), the guard's send rule (the last suite under each guard budget needs $0.174 to
  $0.179 more than its likely cost), and certificates bought again if a later tool fix or a step 8 RTL fix rebuilds
  the tiered sets. Each 1,000 more output tokens per suite adds $1.28 over the 128 suites and $0.64 over the
  re-measures.
- Certification at the step 3 rate waits for the dry run.

## Found in passing

- `/usr/local/bin/git` is an Intel-only build (old Homebrew, 2.48.1), and this Mac has no Rosetta, so it cannot run.
  bash and /bin/sh find it first on PATH and fail ("Bad CPU type", exit 126). zsh also finds it first but goes on to
  `/usr/bin/git` (and your interactive zsh aliases `git` to it), so in zsh you never see it. Python's list-form
  subprocess calls also go on to `/usr/bin/git`, but `shutil.which('git')` returns the Intel one and `shell=True`
  fails through /bin/sh. One such call is in your `suites/timing/redteam/run_redteam.py:57` (output captured, no
  check, so it fails silently while /usr/local/bin comes before /usr/bin on PATH, as here). That script runs on this
  Mac, not in Docker (`suites/timing/runs/overnight/chain9.sh` calls it with python3; its grading and its synthesis
  step run in Docker, but this git call does not), and none of the 37 workspaces in `suites/timing/runs/redteam/ws`
  has a .git folder. That fits this failure, but I did not prove the cause. The Intel git also cost the GATE 1 test
  logs their "git HEAD" field; `gate1_fix4_tests.sh` now picks a git that runs. I did not touch the Intel git or
  suites/.

## Commit

The diff_test.py commit (ab9b016) and the step 5 commit (5a8da6c) are in and pushed. This one adds what came after
them: the tooling freeze (FROZEN.md), item 5 in DEVIATIONS entry 8, the dry run's log and run dir (without its empty
lock file), GATE1.md and the files gate1_regen.sh remade, the item 5 panel's record and this report. Run from the
repository root:

    cd /Users/swarchisk./Downloads/rtl-env
    git add experiments/hard_ab/FROZEN.md experiments/hard_ab/DEVIATIONS.md
    git add results/hard_ab/gate1 ':(exclude)results/hard_ab/gate1/check_d/audit/.lock' \
      ':(exclude)results/hard_ab/gate1/certify_dryrun/.lock'
    git add results/hard_ab/gate2/item5_panel.json results/hard_ab/overnight_2026-12-05.md
    git commit -m "hard_ab GATE 1: tooling freeze and paid certifier dry run; the experiment stops here for now" \
      -m "FROZEN.md: tooling freeze (28 files) after GATE 1 and before the dry run; DEVIATIONS 1 to 7 approved." \
      -m "Dry run: Luna and Terra each 21/22 certified (S6 kept 13/13); 47 requests, 0 failed; USD 1.34 of 3 at 2x." \
      -m "It collected the 4 requests of the 09:22 mistaken start first and sent no request twice (ledger.jsonl)." \
      -m "DEVIATIONS entry 8: item 5 decided (step 5 defects per root cause per design: A 7, B 6; panel in gate2)." \
      -m "GATE 2 is not approved."
    git push

Left out on purpose: your uncommitted work (pilot_prep, the Gemini runs, the smoke files, race_check, suites/,
brief.html, your edits to scripts/llm.py, run_model.py, cvdp_infer.py and run_testgen.py);
`results/hard_ab/step4.log`; the empty lock files `results/hard_ab/gate1/check_d/audit/.lock` and
`results/hard_ab/gate1/certify_dryrun/.lock`.
