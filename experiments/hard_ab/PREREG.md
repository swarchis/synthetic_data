# hard_ab: pre-registered design and analysis

Written 2026-12-04, before any generator call for these designs. No solver has seen them. Revised the same day after
an independent review of the first draft (3 reviewers, 47 findings), still before any generator call.

## Question

Does the hard_v2 generator prompt make designs harder without making them unfair, and how much of any change comes
from tiered bug selection instead? Every suite is graded against two frozen bug sets per design, so one set of suites
gives the full 2x2 (prompt arm x bug set) that nov15 mixed up.

## Designs

16 designs: 4 products x 2 generators (Claude Opus 5.5, Claude Fable 5.2) x 2 prompt arms. Products, pins and briefs
come from `reports/Hard design generator prompt draft.md`, Part 1. Seeds are `gen_r<round>_opus` and
`gen_r<round>_fable`.

| Product | Top | Pins | Arm A round | Arm B round |
|---|---|---|---|---|
| SPI target (M1) | `gen_spi_tgt` | `sck_i:in:1,cs_n_i:in:1,mosi_i:in:1,miso_o:out:1,miso_oe:out:1` | 8 | 9 |
| LIN responder (M2) | `gen_lin` | `lin_rx_i:in:1,lin_tx_o:out:1` | 10 | 11 |
| windowed watchdog (M3) | `gen_wdt` | `rst_req_o:out:1,freeze_i:in:1` | 12 | 13 |
| general-purpose timer (control) | `gen_timer` | `cap_i:in:4,pwm_o:out:4` | 14 | 15 |

- **Arm A:** `experiments/gen_designs/generate_prompt.md` (sha256 `e9958d9a1973da2a...`), with the product paragraph
  only: the brief up to "Mechanisms:".
- **Arm B:** `experiments/gen_designs/prompts/hard_v2.md` (sha256 `c8b7ed186cbcec9a...`), with the whole brief. It is
  lines 96 to 329 of the draft (234 lines), extracted as the draft's header says. The runner's `load_prompts()`
  accepts it.
- **Briefs:** `experiments/hard_ab/briefs.json`, written by `make_briefs.py` from the draft, with one added sentence
  (see Deviations). The arm A timer brief is identical to round 3's. The runner's `ROUNDS` and `RUN_OVERNIGHT.md`
  carry the same text word for word, and the runner's preflight checks that they match. The four full briefs:
  - SPI target: An SPI target (slave) controller. The external controller drives `sck_i`, `cs_n_i` and `mosi_i`, and the block drives `miso_o` with `miso_oe`. All three inputs are sampled on PCLK through a 2-stage synchronizer, and SCK is at most PCLK/8. Four clock modes defined by edge index, word sizes of 8, 16 and 32 bits, MSB or LSB first, 4-entry TX and RX FIFOs, a transmit-arm bit sampled when CS falls, an underrun pattern register, overflow, underrun and CS-abort flags, a CS-inactive timeout, and interrupts. Mechanisms: (A) an external clock sampled with PCLK, (F) FIFO push and pop on the same edge, (C) reconfiguration while a transaction runs. Interaction points: a TX FIFO write completes on the PCLK edge where the synchronized SCK edge loads the next word; CS rises in the middle of a word while the RX FIFO is full; the underrun pattern register is written while the pattern is being shifted out; an APB read pops the RX FIFO on the edge a completed word is pushed.
  - LIN responder: A LIN responder (slave) node controller on one shared line. `lin_rx_i` is the bus level and `lin_tx_o` drives it dominant (0), and the block judges the AND of the bus and its own drive. A break detector and an auto-baud measurement of the sync field, both timed in PCLK through a 2-stage synchronizer and a programmable glitch filter; header reception with an identifier parity check; a response table of 8 identifiers, each set to publish, subscribe or ignore with a data length of 1 to 8 bytes; classic and enhanced checksums; bit-error detection while transmitting; header and response timeouts; a sleep command and wake-up pulse detection; error flags and interrupts. Mechanisms: (B) an input judged against the block's own timebase through a synchronizer and a filter, (D) a second agent sharing the line, (E) a multi-step protocol with abort and error recovery. Interaction points: the filter length is changed while the sync field is being measured; a bit error is detected on the last data byte of a published response; a new break arrives while a response is being transmitted; the measured bit time from a sync field falls outside the accepted range while a response is pending.
  - Windowed watchdog: A windowed watchdog with a key-protected register interface. A 12-bit down-counter clocked by a prescaled tick derived from PCLK; start, unlock, refresh and relock key values; prescaler, reload, window and early-warning registers that update through busy flags and take effect at stated later events; stated outcomes for a refresh outside the window and for a refresh while a previous refresh is pending; an early-warning interrupt; a reset-request output held until a stated clear; a sticky reset-cause register; a debug freeze input. Pins: `rst_req_o`, `freeze_i`, `IRQ`. Mechanisms: (C) reconfiguration while the counter runs, (G) shadow registers that load at a later event, (F) a counter where reload and count can land on the same edge. Interaction points: a prescaler write completes in the middle of a division; a window write lands on the edge the counter reaches the window value; a refresh is issued on the edge a reload update completes; the freeze input rises while a busy flag is set.
  - Timer: A general-purpose timer in the style of a microcontroller timer: 32-bit counter, 16-bit prescaler; up, down and center-aligned modes; 4 channels, each capture or compare/PWM; capture input filter (programmable sample count) and edge select; preload (shadow) registers applied at the update event; software update event; one-pulse mode; per-channel flags, write-1-to-clear, with overcapture flags; interrupt enables. Pins: `cap_i[3:0]`, `pwm_o[3:0]`, `IRQ`. Mechanisms: (G) shadow registers that load at the update event, (C) reconfiguration while counting, (B) capture inputs judged through a synchronizer and a filter. Interaction points: a preload write lands on the update-event edge; the direction changes at a center-aligned turnaround on the same edge as a compare match; a capture edge arrives on the edge the filter length is changed; a software update event and an overflow land on the same edge.
- **Generation:**
  - Run3's generator settings: `claude -p` on the plan, effort xhigh, 120 minutes for the first call and 90 for
    retries, at most 3 GATES retries, and the runner's confinement.
  - All 8 rounds launch together, with arms alternating in round order.
  - The runner runs with `--stop-after install`. So there are no Terra probes, no SPEC DISPUTES, no TOO EASY
    (`MAX_TOO_EASY` is 0) and no selection, and both arms get the same processing.
  - The launch uses a new run name (`--run-results hard_ab`), so the runner's plan-limit counter starts at 0 (run3's
    stands at 6 of 8), and allows 24 waits of 30 minutes (`--max-limit-waits 24`), since the Fable limit resets at
    1 am Pacific.
  - Each hard_ab round carries `"hold": True`. After install the seed goes to a new terminal stage, `held`, so no
    later runner call can take it into paid probes.
  - A stopped run resumes with the same command, and finished seeds are not redone. Generator calls cut short by a
    stop are logged per design.
  - A design the runner drops is reported, not regenerated.
  - A run-mode launch rewrites the runner's tracked logs (`REPORT.md`, `state.json`, `log.txt`, `calls.jsonl`).
    Run3's `REPORT.md` stays in git history. These logs are never mixed into the experiment commits.

## Validity gate (step 5), the same for both arms

This gate runs per design, after generation and before any bug set is built. No solver suite exists at this point.
Designs are handled in an order that alternates arms.

**What agents see.** Every agent in this step and in step 2's audit sees only spec.md, the RTL, diff.json and, where
it judges a mutant, the mutant's diff. None sees the generator's messages, calls or notes.

**Agents.** Claude Opus 5.5 at effort high, run as Workflow agents in this session, on the plan. Each role has one
prompt, the same for both arms, hashed in `FROZEN.md` before its first use.

1. **Runner gate and install:** the runner's `check_design.sh` passes, with at least 40 caught bugs and a pool of at
   least 40.
2. **Independent-reader spec review.**
   - 3 reviewers per design, one per area: (a) registers, reset and APB access; (b) the core function and its timing,
     including same-edge events and reconfiguration while running; (c) input limits, errors, flags and interrupts.
   - A finding is a spec rule that is missing, has two readings, contradicts another rule, or does not match the
     RTL.
   - Each finding gets 2 adversarial verifiers: a spec reader, who checks the text, and a simulation verifier, who
     runs the RTL (diffcheck or a cocotb test) to show what it does. For an ambiguity, the simulation verifier upholds
     the finding by showing that the RTL takes one reading and that a test written for the other reading fails on
     golden. A finding is confirmed only if both verifiers uphold it.
   - One review round. After fixes, one fresh reviewer re-checks only the changed text, with the same verification.
3. **Survivor refutation.**
   - Survivors are the mutants the install build did not catch. A script groups them into clusters: survivors whose
     edit lies in the same always block or continuous assignment.
   - 2 refuters per cluster each try to build a legal distinguishing stimulus with `scripts/diffcheck.py` and their
     own diff.json. This step never edits the design's diff.json.
   - If either refuter distinguishes a survivor from golden, the cluster is reachable and is not a defect.
   - If neither does, 2 verifiers judge from the RTL and the spec whether any legal input reaches the mutated logic.
     If both say no, the cluster is unreachable logic, which is a defect. Otherwise it is logged as reachable but
     equivalent, which is not a defect.
4. **Structural check**, by one agent per design:
   - every APB register in the RTL is in the spec's register map, and every register in the map is in the RTL;
   - every state element serves behavior the spec describes, with no second implementation and no forced-X logic;
   - diff.json drives only stimulus the spec allows.

**Fixes:**
- Only confirmed findings are fixed. A finding whose verifiers split is logged and left alone.
- Spec defects are fixed in the spec text.
- The RTL is changed only where a real product would never behave that way.
- The design's diff.json is changed only to remove stimulus the spec calls illegal.
- Every change goes in `SPEC_CHANGES.md` with its arm, before any kill rate is measured.
- After a design's last fix:
  - `check_design.sh` is rerun on the fixed files;
  - `tasks_gen/<seed>` is rebuilt by `build_tasks.py` through `do_install`'s staging path, with the same rule (at
    least 40 caught, pool at least 40);
  - survivor refutation and the structural check are redone for that design.

  The current set and the solvers' spec.md come from this last build.

**Counting:**
- One defect per distinct root cause that needs its own fix (a spec rule, an RTL change, a diff.json change or an
  unreachable cluster), per design.
- A design "cannot pass" if, after at most 2 fix rounds, it still fails the runner gate, the install rule or the
  structural check, or still has a confirmed defect that is not fixed. It is left out of the analysis and reported,
  and its defects still count for the stop rule.
- A "kept design" is one that passed this gate and was frozen.

## Bug sets: two per design, frozen before any solver call

Both sets are built from each kept design's final golden, as installed by the last build.

**Current set:** `run_testgen.pick_mutants` with 40 bugs, spread over the id-sorted bug tasks of the last install.
It is computed without running any suite. Multi-bug tasks stay in, as in the current pipeline. The pick is frozen in
`FROZEN.md` before any tiered task folder exists.

**Tiered set (levers S1, S2, S5, S6):**
1. **Candidates:** every single-edit mutant `scripts/inject_subtle.py` makes on the golden, deduplicated by source
   text. No multi-bug mutants (S5).
2. **S6, reset:** a reset_wrong operator replaces reset_missing. It covers every reset branch reset_missing would
   edit. Each nonblocking assignment there whose right side holds only number literals, parameter or localparam names
   declared in the file, operators, parentheses and braces gets one mutant: its right side E becomes `(E) ^ 1`, which
   flips the lowest bit of the reset value. Skipped assignments are logged per design, with the reason.
3. **S6, blocking assigns:** a blocking_assign candidate is kept only if its witness passes golden and fails the
   mutant under both Icarus and Verilator.
   - Verilator counts as usable if a nov15 golden witness builds and passes under `SIM=verilator` in the rtl-env
     image (Verilator 5.020, cocotb 2.1.0). This is decided at GATE 1 and recorded in `FROZEN.md`.
   - If it is not usable, every blocking_assign candidate is dropped.
   - A mutant that does not build under Verilator counts as not failing, so the candidate is dropped.
4. **Kill rate:**
   - Measured with `diffcheck` under the design's own diff.json, with 200 runs of 1,500 cycles, salt
     `hard_ab-killrate`, and `phase_offset` on (see Deviations): each run starts at a seeded point of the design's
     phase schedule instead of at phase 0.
   - The time limit is nov15's: the diff.json timeout (30 s if none), scaled by the ratio of run lengths, times 3.
   - kill_runs is the number of runs in which any output differs from golden.
   - A candidate is dropped if it does not compile, or if it times out again after one retry at 4x the time limit.
   - Reported per design: the share of the phase schedule the 200 runs cover.
5. **Tiers:** easy is kill_runs 21 or more (above 10%), medium is 2 to 20 (1% to 10%), and hard is 0 or 1 (below 1%).
   Quotas are 13 easy, 13 medium and 14 hard. A short tier is never filled from another.
6. **Queue order:** within each tier, all candidates are shuffled with `random.Random("hard_ab-<seed>-<tier>")`, then
   interleaved round robin by operator, as nov15's `interleave` does. There is no `in_new` grouping, because there is
   no original design. The order is fixed before the screen, and screened-out candidates are skipped in place.
7. **Equivalence screen**, on every hard-tier candidate with kill_runs 0. A kill_runs 1 candidate already has a
   witnessed difference, so it is never screened out.
   - Yosys (0.70+186, rtl-env-eda image) reads golden and mutant, flattens them, runs memory_map and maps async resets
     to sync for the proof. Then equiv_make, equiv_simple and equiv_induct run with a fixed `-seq`, recorded in
     `FROZEN.md`.
   - Internal match points that stay unproven are excluded by rerunning equiv_make with `-blacklist` naming them,
     until nothing changes. They are not removed with equiv_remove or equiv_purge, which would be unsound, because
     equiv_make has already merged the two circuits at those points.
   - A mutant is dropped as equivalent only when every remaining match point, including every output port, is
     proven. A Yosys error or timeout counts as unproven, and the candidate goes to the audit.
   - Reported per design and arm: candidates per tier, and hard candidates screened out.
8. **Audit (Claude, free).**
   - Claude Opus 5.5 runs through `claude -p` with the runner's confinement and audits several candidates per call,
     in queue order, until the tier's quota is met.
   - The auditor sees the golden RTL, the mutant diff and spec.md, and never a model suite.
   - Per candidate it returns:
     - whether the mutant is equivalent at the ports;
     - the spec sentences the bug violates, checked verbatim against spec.md (whitespace, backticks and case ignored,
       as nov15's `select_bugs.py` does);
     - a plain-language description of the effect at the ports, with no RTL names. The check: the description
       contains no RTL identifier other than port names and words that appear in spec.md;
     - the spec's input limits that the witness relies on;
     - a witness test that drives only inputs the spec allows.
   - Each candidate gets one valid audit. Only a failed or unparseable audit call is retried, at most 2 times. A
     dropped candidate is never audited again.
9. **Keep rule.** A candidate is kept only if all of these hold:
   - it is not equivalent;
   - its quotes are found in spec.md and its description is clean;
   - its witness is allowed by `testgen.check_source` and drives only inputs the spec allows;
   - its witness passes golden and fails the mutant when the harness runs it, with no network;
   - it has a certificate, where its tier needs one (below).

   Otherwise it is dropped and the reason is logged.

**Certificates (S2, paid):**
- A non-Claude model gets spec.md, the port list (module header and skeleton, as suites get them) and the auditor's
  description, never RTL. It writes its own witness test, which must drive only inputs the spec allows, and the
  harness checks it the same way.
- Each bug gets at most 2 certifier attempts. A bug that needs a certificate and fails is dropped, and the queue
  continues.
- The step 3 dry run uses the 22 medium and hard bugs nov15 kept for gen_r3_opus, with descriptions from the new
  automated auditor that pass the description check, not nov15's effect texts. 9 of the 22 are reset_missing or
  blocking_assign, which S6 removes or filters. The certification rates of the other 13 (4 of them hard) are reported
  separately, and the decision on which tiers need certificates rests on them.
- The certifier model, the tiers that need certificates and the certifier prompt are fixed after the dry run.

**Frozen before the first hard_ab bug set is built:** `tier_bugs.py`, the equivalence-screen script and its
parameters (`-seq`, time limit), the kill-rate parameters, the queue rule, the auditor prompt and settings (effort,
batch size), and the certifier model, prompt and tiers, each with its sha256 and reasons in `FROZEN.md`. The tooling
is tuned on nov15 data only, never on hard_ab designs. A later tool fix rebuilds every kept design's tiered set
before any solver call, and is logged.

**Task layout:** each design's tiered set gets its own tasks folder, `results/hard_ab/tasks_tiered/<seed>/`. It holds
a byte-identical copy of the current set's prompt_task folder, plus one `t_*` folder (buggy.v, meta.json) per tiered
bug. `tasks_gen/<seed>` is not changed. The two grading copies differ only in config.json's `tasks` and in
mutants.json.

**Frozen per design (step 6):**
- each set's bug list, with task id, tier, kill rate, operator, line, before and after, and the sha256 of each buggy
  source;
- every design file;
- the sha256 of the spec.md and golden.v in the task folders that solvers and the grader read, checked equal to the
  final design files.

All of it goes in `FROZEN.md` before the first solver call. The current set's bugs also get kill rates by the same
procedure, so both sets can be shown by tier. That does not change the current set. A current-set bug whose kill rate
cannot be measured (compile error, second timeout) stays in the set, untiered.

## Solvers and samples (step 7)

- **Per design:** 8 GPT-6.1 Terra suites, 4 Claude Opus 5.5 suites and 4 Claude Fable 5.2 suites.
- **All solvers:** spec-only suite mode, prompt `ts3`, run3's final-step settings, effort medium.
- **Terra:** through `run_testgen.py ask`, with 24,000 max output tokens and 4 jobs.
- **Claude:**
  - through `claude -p` with no tools and `run_testgen.SYSTEM`, and a 40-minute timeout;
  - nov15's cut-off handling: stream-json, all turns joined, `CLAUDE_CODE_MAX_OUTPUT_TOKENS=128000`;
  - the run config sets prompt version `ts3`, and every saved prompt is checked for the `TIMING_TS3` text;
  - the runner's model check applies: the named model must do the work, and a call where another model wrote more
    than a tiny share fails.
- **Calls per suite:**
  - A usage-limit hit pauses the run. The wait does not count as a try.
  - Terra: a failed request (API error or timeout) is asked again, at most 2 more times.
  - Claude: at most 2 tries, as in nov15. The second happens only if the first failed (error, nonzero exit or the
    40-minute timeout) or its joined code does not parse. This parse retry is the one retry based on content. It is
    kept because it is part of nov15's cut-off handling, and it applies the same way in both arms.
  - No suite is asked again because of its score or its golden verdict.
  - If every try fails, the suite counts as no answer: not golden-clean, 0 strict. It stays in every denominator.
  - If the spend guard refuses a reservation, the run stops and I report. No cell is analyzed with suites missing.
- **Order:** calls interleave arms and designs, so a stop, a limit wait or a model change hits both arms alike.
- **Frozen before the first solver call:** `scripts/llm.py`, the hard_ab solver script and the report script. Their
  hashes are checked before each Terra ask and each Claude batch.

## Grading

- Every suite is graded twice with no network by `scripts/run_testgen.py grade`, at `--jobs 6` (the runner's
  `GRADE_JOBS`): once against the current set, from `tasks_gen/<seed>`, and once against the tiered set, from its own
  tasks folder. The frozen `mutants.json` is placed in each grading copy. The script is the working-tree copy, and
  its sha256 is in `FROZEN.md`.
- **Regrades:** in each grading, any suite whose grade reports a timeout (the runner's `regrade_timeouts` test) or a
  grader error is graded once more, alone, at 4 jobs. The regraded row is final. There are no other regrades.
- **Golden check:** status, tests and golden_failed must match between the two gradings. A suite where they still
  differ after regrades counts as not golden-clean in both sets, and it is listed.
- A golden-clean suite is one that passes golden. A suite with no answer, no code, refused code or a golden failure
  is not golden-clean, and it scores 0 strict.

## Golden-failure audit (step 7)

Every golden-failing suite is audited, check by check.

- **Auditor:** Claude Opus 5.5 at effort high, as Workflow agents, with one prompt for both arms, hashed in
  `FROZEN.md` before the first audit. It sees what step 5's agents see, plus the suite and its failure log.
- **Classes:**
  - **Model error,** only if the auditor quotes spec sentences (checked verbatim, as in the audit above) that fix
    golden's behavior with one reading, and a copy of the test patched to that reading passes on golden. A harness
    fault also counts as model error when patching the harness use in a scratch copy makes the test pass on golden.
    This is nov15's rule.
  - **Golden bug:** the spec rule is clear, and the RTL contradicts it in simulation.
  - **Spec defect:** anything else. The spec is silent, has two readings or contradicts itself, or it sets a trap
    that hard_v2 bans: a trap at a legal setting no real user would choose, a side effect with no product reason, or
    dependence on X or on an event order the spec does not fix. This applies to both arms.
  - A clause behind golden failures from 2 or more families on one design is a spec defect unless both verifiers
    refute that (the report's lever P5).
- Each verdict gets step 5's 2 adversarial verifiers. A split verdict counts as a spec defect.
- **Counting:** one per distinct root cause per design, however many suites, checks or families it affects, as in
  step 5. Counts by suite and by check are also reported.
- Frozen designs are not edited.

## Metrics

All metrics are per family (Terra, Opus, Fable), arm and bug set.

- **P(golden-clean):** the share of suites that pass golden.
- **Lenient:** per suite, bugs killed out of bugs in the set, averaged over golden-clean suites.
- **Lenient by tier:** per suite, the tier's bugs killed out of the tier's bugs in the set, averaged over golden-clean
  suites. The current set uses its measured tiers, and its untiered bugs are listed and left out. A design with no
  bugs in a tier is left out of that tier, and the count is shown.
- **Strict:** kill share, with 0 for a suite that is not golden-clean.
- **Partial:** run_testgen's partial score, which drops tests that fail on golden.
- **Certified hard bugs per design:** kept hard-tier bugs in the tiered set.
- **Golden-failure causes per arm,** from the audit above.
- **Cross-family survivors.**
  - A bug survives a family if that family has at least one golden-clean suite on the design and none of them kills
    it.
  - Every bug that survives at least 2 families goes to the certifier, with 2 attempts. It is certified if a spec-only
    witness passes golden and fails the bug. It is refuted if both attempts fail and a reviewer finds no spec
    sentence the bug violates. Otherwise it is unresolved.
  - Results are reported per arm and set. The criteria use only the frozen sets. Any recomputation without refuted
    bugs is labeled secondary and changes no criterion.
- **Also reported:** Claude cut-off rate, spec length, and spend.

**Averaging:**
- An arm's value is the mean over its designs of each design's mean, so each design counts once.
- Strict and P(golden-clean) use all of a family's suites on the design.
- Lenient uses only designs with at least one golden-clean suite from that family, and the number of designs used is
  shown.
- A design with no graded suite from a family is left out of that family's values.

## Effects and intervals

- **Prompt effect:** arm B minus arm A, per family, bug set and metric.
- **Bug-set effect:** tiered minus current, per family, arm and metric, paired within suites.
- **Interaction:** (B minus A on tiered) minus (B minus A on current).
- **Intervals:** a clustered bootstrap.
  - 10,000 resamples, with Python `random.Random(0)` for each interval.
  - Each resample draws designs with replacement within each arm, then suites with replacement within each drawn
    design.
  - For lenient, designs are drawn only from those with at least one golden-clean suite from that family, and within
    a drawn design only its golden-clean suites are redrawn.
  - The 95% interval runs from sorted value 250 to sorted value 9749, counting from 0, as nov15's `report.py` does.
- Every comparison with a threshold uses unrounded values.
- **Report script:** `experiments/hard_ab/report.py` computes every metric, effect, interval, criterion and the stop
  rule. It is written and run on nov15 data or synthetic rows before the first solver call, and its sha256 goes in
  `FROZEN.md`. Any later change is logged, and both outputs are shown.

## Pass criteria

Copied word for word from `reports/Design difficulty levers.md`, Validation plan step 8. The optional Learnable
criterion (the Luna probe) is skipped.

> Harder: lenient on the tiered set falls by at least 15 points in arm B for at least 2 of 3 families, with the
> clustered 95% interval excluding 0. Fair: 0 confirmed spec defects among arm B's golden failures, no single rule
> causing more than half of one family's golden failures on a design without a second review, and every kept design
> golden-clean for at least one family on at least half its suites. Not one-family: a design counts as hard only if it
> is hard for at least 2 families, including one that did not generate it.

How each is computed:

- **Harder.**
  - Per family, the change is arm B's lenient minus arm A's lenient on the tiered set, in points.
  - A family passes if the change is -15 or lower and the upper end of its 95% interval is below 0.
  - A family fails if, in either arm, fewer than 3 designs have a golden-clean suite from it. This is how "no
    conclusion rests on one 8-suite cell" is enforced.
  - Harder passes if at least 2 of the 3 families pass.
- **Fair.** All three parts must hold, and each is reported per arm.
  1. Arm B's golden failures include 0 confirmed spec defects. A confirmed golden bug counts as a spec defect here,
     because either way the design failed the suite, not the solver.
  2. This part covers every kept design in both arms.
     - For each design and family, the checks behind golden failures are grouped into rules by one fixed step, with
       one prompt for both arms, hashed before use.
     - A rule behind more than half of that family's golden-failing suites (those with at least one failing check),
       or behind more than half of its failing checks, needs a second review by a fresh agent that did not do the
       first audit.
     - A rule the second review finds missing, open to two readings or contradicted elsewhere becomes a confirmed
       spec defect. A consistent restatement is not a defect.
     - This part fails if any such case lacks a second review.
  3. Every kept design, in both arms, has at least one family with at least half of that family's graded suites
     golden-clean.
- **Not one-family.**
  - A design is hard for a family if that family's lenient on the tiered set is at most 50% (the value of the
    runner's `HARD_FLOOR`), with P(golden-clean) shown beside it. A family with no golden-clean suite on the design
    does not count for it.
  - A design counts as hard if it is hard for at least 2 of the 3 families. Each design has one generator family, so
    any 2 families include one that did not generate it.
  - The criterion passes if more kept arm B designs than kept arm A designs count as hard.

## Stop rule

Copied word for word from the Validation plan, step 10:

> If arm B's spec-defect rate exceeds arm A's, or any family has P(golden-clean) of 0 on every arm B design, fix the
> prompt before any RL use.

How it is computed:
- **Spec-defect rate per arm:** confirmed defects per design that reached step 5. It counts step 5 defects plus the
  spec defects and golden bugs confirmed in step 7, all counted one per distinct root cause per design. Both parts
  are shown. "Exceeds" compares the point values.
- **The P(golden-clean) part** triggers if, for some family, no arm B design has a golden-clean suite from it.
  Designs with no graded suite from that family are left out.
- **When it is decided:** GATE 2 shows the step 5 part alone, as an early warning. The rule is decided at GATE 4.

## Step 8: re-measures, only on your yes

- A fresh batch of 8 Terra suites per design picked for RL, with step 7's Terra settings, inside the $30 cap.
- The label comes from that batch alone: Terra strict and lenient on the tiered set. The design is labeled hard if
  Terra's lenient is at most 50%. This is a Terra-only label, reported apart from the 2-family hard count.
- A spec-text fix keeps both frozen sets: the new spec.md replaces the old one in every task folder and is hashed
  again. An RTL fix rebuilds and re-freezes both sets before the batch.
- Step 8 batches are not part of this analysis.

## Spend

- **Cap:** one hard cap of $30 over every paid call: the certifier dry run (its own $3 cap inside the $30),
  certificates, cross-family survivor certificates, 128 Terra suites and up to 64 re-measures.
- **Prices,** already twice list price, with no further doubling: Terra at $2 per 1M input and $10 per 1M output (the
  runner's `PRICE_IN` and `PRICE_OUT`), and gpt-6-luna at $0.20 and $1.00.
- **Expected Terra cost:** run3's 16 final Terra suites cost $0.095 each on average ($0.105 at most), so 192 suites
  come to about $18.
- **When the cap binds:**
  - Before any certificate is bought, the step 7 and step 8 Terra cost estimated at GATE 2 is set aside.
  - Certificates get only the rest. If their estimate is higher, only hard-tier bugs are certified.
  - No arm is ever run in part.
- **Guards:**
  - the worst case is reserved before each call;
  - retries are capped;
  - a resumed run never bills a finished call again;
  - the guard is first tested against `scripts/check_agent_spend.py`'s fake server with a tiny budget.
- **Claude:** only through `claude -p` and Workflow agents on the plan, with no `FABLE_API_KEY` and no paid credits.

## Data rules

- Nothing derived from a solver suite chooses, tiers or drops a hidden bug, or changes a design, before `FROZEN.md`
  lists it.
- After freezing, designs are not edited.
  - Spec defects found in step 7 are reported.
  - A fix and a fresh re-measure come only in step 8, on the user's yes.
  - Step 8 batches are not part of this analysis.
- Every number in RESULTS.md comes from a script.

## Deviations and added rules

These go beyond the plan or the draft, and each needs the user's ok before this file is hashed.

1. **Watchdog pins.** The draft's watchdog paragraph names no pins, while the other three do, and both prompts expect
   the brief to name them. Both watchdog briefs get "Pins: `rst_req_o`, `freeze_i`, `IRQ`." before "Mechanisms:", in
   the timer brief's style (`make_briefs.py`, `ADDED`).
2. **Phase offset.** `diff_test.py` picks each cycle's phase as `cycle % sum(phases)`, so every run starts in phase 0.
   In all 12 generated designs that use phases, phase 0 lasts 1,500 to 8,000 cycles, and the full schedule 4,000 to
   30,000. So 1,500-cycle kill runs never leave phase 0, and nov15 had the same cut. Kill-rate runs here set a new
   opt-in diff.json key, `phase_offset`, off by default so that check (a) still reproduces nov15. Each run starts at
   a seeded point of the schedule, from its own generator.
3. **Hard uses lenient.** Not one-family's "hard for a family" uses lenient on the tiered set, the report's own
   measure of hardness, instead of strict, which lets golden failures alone make a design hard.
4. **Not one-family gets a pass or fail:** it passes if arm B has more hard designs than arm A.
5. **Harder needs 3 designs:** a family fails Harder if either arm has fewer than 3 designs with a golden-clean suite
   from it.

## Known limits

- Each design's own generator is also one of the solver families.
- The auditor is Claude. The certificate is the non-Claude check.
- With 8 designs per arm, only differences of about 15 to 20 points are detectable.
- Arm B specs are longer, so more rules can go wrong. The defect rate is per design, not per rule. Spec length is
  reported alongside it.
- The arms are told to write diff.json differently. generate_prompt.md asks for phases that reach every feature,
  while hard_v2.md says to add no phase whose purpose is to force the rare behaviors. Tiers are measured with each
  design's own diff.json, so arm B's hard tier may be measured with weaker stimulus. That mixes design difficulty with
  stimulus strength in Harder and in the interaction. Per arm, the report shows candidates per tier, hard candidates
  screened out, and schedule coverage.

## Not in this experiment

- the Luna learnability probe;
- TOO EASY and ADD FEATURE retries;
- Terra probes and selection;
- levers S7 to S10;
- NVIDIA CVDP data and its source repos.
