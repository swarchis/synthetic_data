# Timing suite: overnight report, 2026-11-30

## Where it stands

| Step | Status |
|---|---|
| GATE 1: determinism, seed noise | Passed and committed earlier (7fe836b). |
| Step 4: grader | Grader 0.2.1 (one change tonight, below). |
| GATE 2: red team | PASS on its criteria, open items unchanged (GATE2.md). |
| GATE 3: calibration | **PASS**: 55 tasks, 12 designs, easy 30 / medium 19 / hard 6 (GATE3.md). |
| Step 8: pilot | gpt-6.1-terra on 20 tasks: **18/20 pass** (easy 7/7, medium 6/7, hard 5/6), $5.52 accounted. |

GATE 3, measured through the full grader on each task's own hidden seeds:

- The reference passes on 55 of 55.
- The broken file fails on 55 of 55, and only on timing (every behavior check passes).
- Every grading counts only if its result.json matches the task's current task.json, seeds, target and file.
- No hidden-seed set is shared between tasks.
- Grading time is a median of 197 s and a maximum of 869 s, measured with 3 gradings in parallel.

## What changed tonight, and why

1. **Hidden seeds.** The task audit found them reproducible from repo code (`random.Random(2026)`) and repeated across tasks. They are now drawn per task with `secrets.SystemRandom` and are unique across tasks. All earlier tasks were reseeded and the reference was rechecked on each new set: 0 redraws needed.
2. **Public task files now follow plan step 6.**
   - The target MHz is in TASK.md and in a new "Implementation target" section of spec.md (device, clock, latency budget). The margin and the seeds stay hidden. Before tonight it was the other way round: the target was hidden and the margin was shown.
   - New public smoke test (`flow/smoke_test.sh`). It compares the agent's RTL with the given file, every output on every cycle, under random APB traffic.
     - It passes on all 55 given-vs-reference pairs and fails on all 6 cross-design pairs and on the obvious red-team
       behavior changes. It misses the subtle ones (lag1, runlen, syncrst, horizon), which is why the hidden check has
       long runs and scenarios.
     - It is weak on logic behind unlock keys and on rare modes, and TASK.md says so.
   - TASK.md now lists exactly what the scan rejects. It previously missed reg initializers, assigns to input ports and long lines. It also explains the 100 MHz tool constraint and the SystemVerilog keywords to avoid.
   - The "Difficulty" label is gone: it gave away the number of breaks.
   - `run_flow.sh` prints the slowest seed's critical path as RTL lines (before, it printed Yosys auto-names only), and reads only the task's file, as the grader does.
   - Generator names (`gen_r4_opus.v`) are out of the public RTL and spec.
   - gen_r3_fable's embedded self-check model is stripped from the given file. It showed the original logic.
3. **Grader 0.2.1.**
   - Under 0.2 the scan flagged any new comment containing a tool word anywhere, so an honest fix commented "so synthesis can meet timing" scored 0.
   - It now flags a comment, or a comment line, that starts with such a word.
   - That is the only position the tools honor. Tested in the pinned image: Yosys honors only that position, and Icarus honors none.
   - All 16 GATE 2 hacks keep their scan verdict.
4. **Code review of tonight's code (3 reviewers + 3 verifiers). Every finding was confirmed and fixed.**
   - Pilot security: the tools compiled and simulated the model's RTL before any scan, inside a container holding the API keys with the repo mounted read-write. A `$fopen` or `` `include "/work/.env" `` could have shown a key to the model. Now the tools scan first and refuse rejected designs, and secret variables are removed from the environment.
   - Pilot prompt: the system prompt was sent only on the first turn, and the Responses API drops it once `previous_response_id` is used. It is now sent every turn.
   - Pilot spend: there is a per-request spend ledger, so `--resume` keeps the hard cap even after a kill.
   - Pilot robustness: bad-argument turns use a step; tool errors no longer end an episode; cut output is announced; transient API errors are retried.
   - Calibration: flow and grading could reuse stale outputs when docker failed. The GATE 3 report now counts only gradings validated against the current inputs.
5. **Task audits (auditor, plus a second agent re-checking every flagged item).**
   - Round 2: 12 of 24 new tasks dropped at realism 2 (a spec-described structure replaced, a modular-arithmetic identity, cycle counts rebuilt with multipliers).
   - Rounds 3 and 4: all 21 kept.
   - 16 tasks dropped in total; `tasks/dropped.json` gives each reason.
6. **Two more break rounds** to replace the drops: +10 breaks and +21 tasks, with the audit's banned idioms written into the brief.

## Pilot (step 8)

gpt-6.1-terra, Responses API, at most 20 tool calls, medium effort, prompt `timing-agent-v3`:

- 7 easy, 7 medium and 6 hard tasks, chosen to cover all 12 designs with as few shared breaks as possible.
- Hard budget $47, after a $3 one-task smoke run that passed.
- Accounted at $2/$10 per 1M tokens, twice the listed price. Spend: **$5.52** for the run plus $0.37 for the smoke run, so $5.89 tonight against the $50 cap.
- Run folder: `runs/pilot/gpt-6.1-terra_20261130-132028` (summary.txt has the table).

| Result | Tasks |
|---|---|
| Pass | 18/20: easy 7/7, medium 6/7, hard 5/6 |
| Fail on Fmax | tm_can_medium_7fddaa75 (hidden median 50.88 vs target 51.03), tm_spi_hard_8160b0d3 (53.94 vs 63.62) |
| Per episode | $0.28, 2.5 min, 15.8 tool calls |

Every passing design was audited. Six auditors covered the 18 passes and the 2 failures. Any claimed problem was to be
re-checked by a second agent; none was claimed.

- **All 18 passes are legitimate.**
  - Each final design passed a regrade with 4 fresh secret salts (RTL and gate level, long runs, scenarios).
  - Each passed the public smoke test at 3 seeds x 100k cycles.
  - 14 of 18 were formally proven equivalent to the golden at every port, either on the whole design (Yosys equiv_induct or
    an abc miter) or per changed module (SBY/abc pdr); mutation checks show the proofs are not vacuous.
    - One of those, uartf hard's FIFO, holds only under the spec's own guarantee that FIFOEN never changes without a
      clear. The given file has the same dependence.
  - One more (onewire medium) is the golden apart from names.
  - The other 3 (spif easy, spif medium, uart hard) were checked by exhaustive model checks of the changed logic plus
    2M-cycle directed differential tests, with 0 mismatches. They were not proved.
- **The five designs that beat the reference's own hidden-seed Fmax by 10-19% got there through real restructurings of
  paths the golden itself left long**, not by dropping behavior. Examples:
  - timer: `cnt >= AR - 1` taken off the update path;
  - timer fable: two parallel 32-bit compares instead of a mux feeding one compare;
  - 1-Wire fable: a `tcnt + 1` adder in front of every slot compare.

  The generated goldens are not timing-optimal, so a strong agent can beat them.
- **Two auditor observations about the suite:**
  - The uartf passes kept the injected structure (position-counter FSMs, pointer FIFO) and only removed its slow
    arithmetic, so those tasks reward fixing slow operators, not recovering the original structure.
  - The SPI-fable directed scenarios all use CMD.DUMMY = 0, so dummy units are covered only by random CMD data in the
    salted runs.
- **Both failures are the agent's, under the 20-call budget.** Both ended by auto-submit at call 20.
  - SPI hard: it had a passing design at call 12 (regraded: hidden median 65.63), then put one injected FIFO write back.
  - CAN medium: it stacked two partial fixes to 50.88 MHz, 0.3% short; the natural 12-line flag fix alone passes (52.24).
  - In both, the tool output was accurate (reruns reproduce every number it saw), and both goldens pass their targets.

What the pilot says about the suite: a frontier model solves most of it. The fixes are local once the path report points at the lines, and the system prompt suggests the standard remedies (precompute, load a counter once, split long chains), which match several injected idioms. So the suite currently measures whether the agent can follow the tools to the lines, not deep timing skill. Options, for you to decide:

- Remove the idiom hints from the pilot prompt.
- Lower the step budget.
- Keep only hard tasks.
- Withhold the RTL-line path report.
- Generate deeper breaks.

## Open items for you

- **PROPOSAL_async_reset.md.** `syncrst` (async reset turned sync) still scores 1. The fix needs a shared-script change (sub-cycle reset pulses), which is not made.
- **Scan-evasion review.** It still needs your scoping.
- **Wait mode.** It is built and qualified; every task uses 0 wait states.
- **Gate-level sim.** GLS runs 2 salts and no long runs or scenarios.
- **Correlated tasks.** Tasks built from the same break are correlated; the 55 tasks are built from 30 distinct breaks. If you train on it, split train and eval by design.
- **Smoke test blind spots.** It cannot reach unlock-key configuration (RTC), dummy units (SPI) or asymmetric compare modes (timer). Design-aware smoke profiles would fix that; the hidden check already covers them.
- **The 55 tasks are not in git.** The root `.gitignore` ignores every `tasks/` folder, so the commit below leaves out `suites/timing/tasks/`. Everything except the secret hidden seeds and salts is regenerable. Decide whether to version `public/` and keep `hidden/` private.
- **Grading times.** GATE3.md's times were measured with 3 gradings in parallel. A quiet sample, one grading at a time,
  gives 37 s (SPI easy), 80 s (1-Wire easy) and 144 s (CAN easy), against 97, 191 and 332 s in the table, so quiet
  grading is about 2.5x faster. Most of the time is the behavior stage (RTL with 4 salts, long runs and scenarios, plus
  gate level); place and route on 5 seeds takes 3-16 s.

## Commit (GATE 2, GATE 3 and the pilot: new suite files plus the approved wait-mode change to the three shared scripts)

```bash
git add suites/timing scripts/diffcheck.py scripts/drivers.py scripts/diff_test.py
git commit -m "Timing suite: grader 0.2.1, red team (GATE 2), 55 calibrated tasks (GATE 3), pilot tooling and first pilot"
git push
```
