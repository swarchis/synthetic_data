# Audit: why suites fail on the reference designs (run2: CAN and I2S/TDM, 4 candidates)

Audited 2026-11-15, after run2 (results/gen/run2, ts3 solver prompt). Same question and method as AUDIT.md: for
every check that fails on a golden RTL, is the spec wrong or ambiguous, the RTL wrong, or the test wrong?

**The tests, every time.** All 82 checks that fail on a golden RTL (final suites, the final version's Terra probes and
the Claude probes) are solver mistakes. No spec error, no spec ambiguity, no RTL bug. Every failing suite has a copy
with the minimal fix to the test that passes in full on golden; no check was removed to get there.

So the strict scores in REPORT.md stand as measured. As in AUDIT.md, read strict as "how often a solver writes a
suite that is fully right about the design".

**No testbench race this time.** Last run, 37 golden failures were the same-step-as-PCLK-rise input race. In run2,
with the ts3 timing paragraph in the prompt, none of the 82 is that race. (One related timing slip remains: reading
PRDATA in the same step as the helper sets PSEL low, 3 checks on gen_r5_opus.)

## Per design

| design | product | selected | checks failing on golden | causes | spec errors |
|---|---|---|---|---|---|
| gen_r4_opus | CAN | winner | 51 (Terra probe 15, Fable probe 21, Terra final 5, Opus final 10, Fable final 0) | 12 | 0 |
| gen_r4_fable | CAN | no | 16 (Terra probe 2, Opus probe 2, Opus final 5, Fable final 7) | 14 | 0 |
| gen_r5_opus | I2S/TDM | winner | 11 (Terra probe 1, Terra final 2, Opus final 4, Fable final 4) | 6 | 0 |
| gen_r5_fable | I2S/TDM | no | 4 (Terra probe 4) | 3 | 0 |

Final suites of the two winners that fail on golden: gen_r4_opus Terra 3 of 8, Opus 5 of 8, Fable 0 of 7;
gen_r5_opus Terra 2 of 8, Opus 2 of 8, Fable 3 of 8.

### gen_r4_opus (CAN, winner). Terra 46.2%, Opus 0.0%, Fable 27.9% (7 suites) strict

- Default acceptance filter (17 checks, one Fable probe suite): five setup helpers never write AMASK, which resets to
  0 (1 = don't care), so only identifier word 0 is accepted (spec 56, 257). The same suite sets AMASK elsewhere and
  passes there. With AMASK written: 59 of 59.
- MODE load rule (7 checks, 5 Terra suites; repeated in one Opus suite): spec 364 loads LISTEN/LOOPBACK on a MODE write
  "only at an edge where RESET = 1 before the edge", which includes the write that leaves reset mode. The tests
  assumed that write keeps the old LISTEN/LOOPBACK. The text is explicit; it is just a rule many readers skip.
- Frame-wait limits too short (5 checks, Terra): poll limits of 1200 to 1800 cycles against frames that take 1602 to
  2113 at the suite's own bit timing. Raising only the limit passes every content check.
- Stale interrupt bits the test set itself (4), test arithmetic or bookkeeping (5), harness bugs that fail on any
  design (5, Opus: a second ReadOnly, a helper that rejects the current cycle, a tuple passed as an int), reads one
  edge before a derived bit updates (3), and one each: TXREQ while still in reset, an APB write left asserted, two
  channels integrating out of phase, the other channel's error flag on the shared bus, reset-mode state misread.

### gen_r4_fable (CAN, not selected)

14 causes, all one-offs: stale or mistyped expected values (BTR, a STATUS bit, IDLE in reset mode, GINT bits swapped,
GINT read at a channel offset), REC = 127 not counted as error warning, an ERRCNT write outside reset mode, a sticky
RXI never cleared, one bit short when forcing an overload, RXIN read against the wrong bus sample, and the other
channel on the shared bus reacting to the test's own pulse (in isolation golden matches the test exactly).

### gen_r5_opus (I2S/TDM, winner). Terra 57.8%, Opus 23.8%, Fable 62.5% strict

- Clock-loss detector fires while the test leaves bclk idle (4 checks, Terra 2, Opus 2): spec 287 counts reset as the
  last transition, so the sticky CLKLOSS sets before the tests expect it.
- PRDATA read in the same step as PSEL is set low (3, Fable): golden drives 0 once PSEL = 0 (spec 37); a 1 ns wait
  makes the check pass and still checks it.
- One each: RXREQ expected with a watermark above 8 (spec 315 forces 0), a TXREQ expectation copied from an earlier
  step, a CTRL value arithmetic slip, a sticky FSMISS left out of a later expectation.

### gen_r5_fable (I2S/TDM, not selected)

- TDM last slot bit (2): with DELAY = 1 the last bit of the last slot falls on the next frame's start edge; both
  suites drove 0 there.
- CLKLOST checked one PCLK after enabling detection; it sets 4 PCLKs later (the same suite models this right earlier).
- RXHIGH expected with RXTHR = 15 and an empty FIFO.

## Method and evidence

One triage agent per design reran every failing suite on golden in the rtl-env container (network off, grading seed
12345, grading's Makefile), traced each failing check to its first disagreement, grouped them by cause, and proved
each cause with a fixed copy that passes in full (and a directed simulation where the behavior needed showing). No
cause blamed the spec or the RTL, so no adversarial reviewer was needed under the AUDIT.md rule. I checked the two
largest causes against the spec text myself (MODE line 364; AMASK lines 56 and 257) and read the result logs (not rerun) of
five fixed suites (gen_r4_opus Fable probe #0 59/59, gen_r4_fable Fable #4 26/26, gen_r5_opus Opus #5 23/23 and Fable #6
26/26, gen_r5_fable Terra #4 5/5).

Evidence: experiments/gen_designs/audit/<design>/ (triage/ with every rerun and fixed copy, fix.diff per fix, one
folder per cause).
