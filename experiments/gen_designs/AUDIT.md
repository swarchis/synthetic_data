# Audit: why suites fail on the reference designs (all 6 designs)

Audited 2026-11-10, after the run. A suite whose checks fail on the golden RTL scores 0 strict, so these failures
drive most of the low strict scores in REPORT.md. The question for each one: is the spec wrong or ambiguous, or is
the test wrong?

**The tests, every time.** All 115 checks that fail on a golden RTL (final suites and the final version's probe
suites) come from solver mistakes. The audit found no spec error, no spec ambiguity and no RTL bug. The three
"likely spec errors" listed in REPORT.md (gen_r1_opus MSR, gen_r2_opus INTSTAT.ERR, gen_r2_fable abort and polling)
are all test errors.

So the strict scores stand as measured, but read them as "how often a solver writes a suite that is wrong about the
design", not "how many bugs slipped past correct suites". Final suites that fail on golden: Terra 20 of 48, Opus 10
of 48, Fable 10 of 48.

## Per design

| design | made by | checks failing on golden | root causes | reviewed by analyst + adversary | triage only | spec errors |
|---|---|---|---|---|---|---|
| gen_r1_opus | Opus | 20 (Opus 12, Fable 8) | 15 | 2 | 13 | 0 |
| gen_r1_fable | Fable | 20 (Terra 18, probe 2) | 6 | 4 | 2 | 0 |
| gen_r2_opus | Opus | 36 (Terra 4, Opus 5, Fable 19, probe 8) | 14 | 3 + 2 extra reviews | 9 | 0 |
| gen_r2_fable | Fable | 24 (Terra 10, Opus 2, Fable 1, probe 11) | 6 | 2 + 3 extra reviews | 1 | 0 |
| gen_r3_opus | Opus | 3 (Terra 1, Fable 1, probe 1) | 3 | 0 | 3 | 0 |
| gen_r3_fable | Fable | 12 (Terra 8, Opus 1, probe 3) | 8 | 5 | 3 | 0 |

"Reviewed": an analyst proved the point with a directed simulation on the golden RTL and an independent reviewer tried
to refute the verdict, rerunning the simulation; all 21 verdicts held. "Triage only": the triage agent reran the suite
on golden and showed the cause with a per-edge trace and a copy of the suite with one fix that then passes (gen_r3_opus:
the three are Python errors in the test code, read from the grading output).

### gen_r1_opus (UART). Opus 35.6%, Fable 36.2% strict; Terra no golden failures

- MSR read as 0x00 in a "read-only registers" step (6 checks: Opus #0, #3, #5, #6; Fable #4, #5). Each suite's own
  earlier MCR sweep turned loopback on with DTR/RTS/OUT set and then off, which sets the MSR delta bits; the spec says
  only an MSR read clears them, so MSR reads 0x0F. Reviewed. This is REPORT.md's flagged "MSR" spec error: it is not one.
  Two of these suites, and several passing ones, model 0x0F correctly elsewhere.
- THRE after an FCR write that "empties" an already empty TX FIFO (Opus #0): the spec's trigger is the FIFO going from
  not empty to empty. Reviewed. The one place where wording (a parenthetical, spec line 369) could be read the other way.
- 13 one-off mistakes, triage only: checks made too early (TX check before the frame, IRQ sampled half a cycle
  early), state the test forgot (FIFO never enabled, PTIME still on, DLAB still set, loopback off, interrupt flags set
  or cleared by its own writes), arithmetic (break frame 176 instead of 160 ticks, timeout spacing), and sticky versus
  stateless LSR bits.

### gen_r1_fable (UART). Terra 22.2% strict; Opus and Fable no golden failures

- Testbench race (14 checks, Terra #0 and #5): the clock helper changes the APB inputs in the same simulation step
  as PCLK rises, so no write ever happens (the spec judges inputs "just before the edge", and Icarus agrees). Reviewed.
  I reran #0: 0 of 7 tests pass as written, 7 of 7 with a short settle before the clock edge.
- Test forgot its own sweep: THRIP set by its IER=0xFFFFFFFF write (2 checks), glitch filter left enabled (2),
  loopback left on (1), FCR write reset the RX trigger level (1). Reviewed except the last two.
- Error flags of a received character appear only when it becomes the FIFO head (probe #2). Reviewed.

### gen_r2_opus (SPI flash controller). Opus 60.6%, Fable 60.3%, Terra 57.5% strict

- Python bug (16 checks, Fable #6): the suite's model never initializes `shift`, so every test dies with an
  AttributeError before comparing anything. Reviewed. I reran it: 1 of 17 pass as written, 17 of 17 with that one line.
- Testbench race (7 checks, probe #2), same as gen_r1_fable. Reviewed.
- INTSTAT.DONE assumed cleared by a new command or an abort (2 checks, Opus #2 and #5); the spec keeps it until a
  write-1-to-clear. Reviewed.
- REPORT.md's flagged "INTSTAT.ERR" spec error is two unrelated test errors, both reviewed separately: Terra #2 left
  INTEN at 7 from its own sweep and then expected no IRQ; Fable #5's reset-value sweep read RXDATA on an empty FIFO,
  which sets the RX underflow error, and then expected INTSTAT to still read 0.
- 9 more one-offs, triage only (frame byte counting, monitoring that starts too late, off-by-one edge counts, a missing
  hold half-period, starved test stimulus, stale PADDR, a sample read before the test's own monitor recorded it, FIFO
  level and pause-length slips). With all fixes applied, all 11
  failing suites pass in full on golden.

### gen_r2_fable (SPI flash controller). Opus and Fable 87.5%, Terra 61.3% strict

- Testbench race (16 checks, Terra #5, #6 and probe #2), same as above. Reviewed.
- FIFO write or read on the same edge the engine leaves a wait state (4 checks, Terra): the spec says FIFO levels are
  judged before the edge, so the engine moves one edge later. Reviewed.
- REPORT.md's flagged "abort/HOLD" and "polling" spec errors are three test errors, each reviewed separately: Opus #5
  test_abort left LEN at 2 from an earlier step, so its "no data" command had 2 data bytes; Fable #7 test_abort never
  emptied the RX FIFO, so the engine correctly waited once it was full; Opus #5 test_poll_timeouts failed its own
  "trace long enough" check by one cycle while the DUT matched its model. The fourth flagged check (Terra #6 polling)
  is the testbench race.
- Probe #1's flash model changed MISO on the wrong SCK edge (triage only).

### gen_r3_opus (timer). One Fable suite and one Terra suite at 0%

- Terra #7: NameError in the test code. Fable #3: SyntaxError (a keyword argument repeated). Probe #0: no tests found.

### gen_r3_fable (timer)

See AUDIT_gen_r3_fable.md: 8 test-side causes, no spec errors, and one RTL oddity (a hidden second implementation
that turns outputs to X where the two disagree).

## Patterns across designs

- **Testbench race in Terra's harness** (37 checks; Terra final suites on gen_r1_fable #0, #5 and gen_r2_fable #5,
  #6, plus probes on gen_r2_opus and gen_r2_fable). It is not tied to one designer: it also hit a probe suite on
  Opus's gen_r2_opus.
- **Suites losing track of their own register sweeps.** Writing all-ones or random values to every register has side
  effects (loopback, error flags, interrupt enables, capture mode, filter settings) that later checks forget. All three
  solvers do this, including the 6 Claude suites behind the MSR failures on gen_r1_opus.
- **Plain code bugs**: an uninitialized attribute (16 checks), a shadowed loop variable, NameError, SyntaxError.
- **Same-edge timing**: what changes on the edge where a write lands (DIR, PSC, FIFO waits, restarts).

## Optional spec clarifications

None is needed: the text already settles every point. Where solvers tripped more than once, one sentence could help:
leaving loopback sets the MSR delta bits (gen_r1_opus); starting or aborting a command does not clear DONE
(gen_r2_opus); a FIFO write or read on the edge where the engine waits is seen one edge later (gen_r2_fable); inputs
that change at the same instant as a rising edge are not seen at that edge (all APB designs); and the three timer
points in AUDIT_gen_r3_fable.md.

## Method and evidence

Workflow per design: one triage agent reran every failing suite on its golden RTL in the rtl-env container (network
off, grading seed 12345, grading's Makefile), traced each failing check to its first disagreement, and grouped them by
cause; one analyst per main cause (up to 4 per design) proved the point with a directed simulation; one reviewer per
verdict tried to refute it. Five triage-only causes behind REPORT.md's flagged spec errors got their own adversarial
review (rerunning the original suite and the fixed copy, and judging whether the fix only corrects the test). I reran
three original suites and their one-fix copies myself (gen_r1_fable Terra #0, gen_r2_opus Fable #6, gen_r1_opus
Opus #0) and two of the gen_r3_fable directed tests, with the same results.

Evidence: experiments/gen_designs/audit/<design>/ (triage/ with every rerun, trace and fixed copy; one folder per
analyzed cause; verify-* and review-* for reviewers). Full agent output: audit/<design>/workflow_result.json.
