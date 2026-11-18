# Audit: why suites fail on the reference designs (run3: RTC and 1-Wire master, 4 candidates)

Audited 2026-11-16, after run3 (results/gen/run3, ts3 solver prompt). Same question and method as AUDIT.md and
AUDIT_run2.md: for every check that fails on a golden RTL, is the spec wrong or ambiguous, the RTL wrong, or the
test wrong?

**The tests, every time.** All 45 checks that fail on a golden RTL (final suites, the final version's Terra probes and
the Claude probes) are solver mistakes. No spec error, no spec ambiguity, no RTL bug. Every failing suite has a copy
with the minimal fix to the test that passes in full on golden; no check was removed.

**One trap worth fixing in the 1-Wire prompt.** Both 1-Wire designs, made independently by Opus and Fable, have the
same behavior: in overdrive with the divisor at 0 (one tick per PCLK), every bus reset reports a short, even with no
device on the bus. The master's own pulldown ends on edge G+H, is first seen in the bus one edge later, and reaches
the filtered level two edges after that (FILT = 0), which is exactly the overdrive short-check edge G+H+3. The spec
states every ingredient (gen_r7_opus spec 38, 224-226, 240-242, 336; gen_r7_fable spec 162-176, 215), so it is not
an ambiguity, but neither spec states the consequence, and no real master behaves this way at a legal setting. It
caused 10 failing checks directly (10 suites) and was latent in 4 more suites behind another mistake: 14 Terra suites
in all, none from Claude.
Verified: I reran the directed test on gen_r7_opus golden (rtl-env, --network none): standard speed DIV 0 no short;
overdrive DIV 0 short, reset ends at edge 294; overdrive DIV 0x100 and the reset divisors no short. Fix for the next
1-Wire round: have prompts/onewire.md require that the short check come after the synchronizer and filter latency at
every legal divisor (or a minimum overdrive divisor), or at least that the spec state the consequence.

Strict scores in REPORT.md stand as measured. Read gen_r7_opus's Terra 34.4% with that trap in mind: of the 5 Terra
final suites that fail on golden, 2 fail on it directly and 2 more contain it behind another mistake.

## Per design

| design | product | selected | checks failing on golden | causes | spec errors |
|---|---|---|---|---|---|
| gen_r7_opus | 1-Wire | winner | 27 (Terra probe 11, Fable probe 2, Terra final 6, Opus final 8, Fable final 0) | 10 | 0 |
| gen_r6_fable | RTC | winner | 10 (Terra probe 5, Terra final 1, Opus final 3, Fable final 1) | 5 | 0 |
| gen_r7_fable | 1-Wire | no | 7 (Terra probe 7) | 5 | 0 |
| gen_r6_opus | RTC | no | 1 (Terra probe 1) | 1 | 0 |

### gen_r7_opus (1-Wire, winner). Terra 34.4%, Opus 50.0%, Fable 100% strict

- Overdrive reset at DIV_OD = 0 reports a short (8 checks, all Terra): the trap above.
- CFG word 0x0F is valid (5, Terra 4 and Opus 1): the complement rule (spec 100-103) accepts 0x0F; the tests used it
  as a "bad" word.
- Harness bug (5, Opus final #7): the tests look up a monitor sample for an edge that has not happened yet (KeyError);
  fails on any design. One added idle cycle: 23/23.
- Tick 0 consumed by an observation cycle (2, Terra final), next slot numbered from the wrong edge (1), a reset-value
  sweep whose RXDATA read sets RXUF (1), an abort after the first write slot's CRC update (1), standard-speed timing
  applied to a command that the loop had switched to overdrive (1), recovery-wait start off by one (1), PADDR not
  restored after an async-reset helper (2, Fable probe).

### gen_r6_fable (RTC, winner). Terra 68.1%, Opus 83.1%, Fable 86.9% strict

- First edge after reset not modelled (7: Terra probe 4 and final 1, same bench; Opus final 2, a 17 ns read scan that
  crosses the edge). Spec 9: an edge is a rising edge with PRESETn = 1. One Opus test also hid a stale PADDR.
- One each: BCD unit F carried into the tens digit (spec 162-176: unit + 1 mod 16), a WKEN write expected to be
  refused while WKWF = 1 (spec 73 accepts it), a stimulus value wider than 32 bits on PWDATA.

### gen_r7_fable (1-Wire, not selected)

- Overdrive DIV_OD = 0 short (2, latent in 2 more suites): the same trap.
- A presence pulse that starts before the short sample (2), a timeout expected one edge early (1), TXLOW from a stored
  TX threshold (1), a Python TypeError in a write helper (1).

### gen_r6_opus (RTC, not selected)

- A shift due during the restart delay is discarded (spec 275, 277, 397); the test ignored the delay.

## Method and evidence

One triage agent per design (the two RTC candidates shared one) reran every failing suite on golden in the rtl-env
container (network off, grading seed 12345, grading's Makefile), traced each failing check to its first disagreement,
grouped them by cause, and proved each cause with a fixed copy that passes in full, plus directed simulations where
the behavior needed showing. No cause blamed the spec or the RTL. I checked the spec text behind the overdrive trap,
the RTC edge definition, WKEN and BCD rules, reran the overdrive directed test myself (results above), and read the
result log of the BCD fixed copy (1/1).

Evidence: experiments/gen_designs/audit/<design>/ (triage/ with reruns and fixed copies, fix.diff or fix scripts, one
folder per cause; workflow_result.json where the agent wrote one).
