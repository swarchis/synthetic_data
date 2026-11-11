# gen_r3_fable v4: why suites fail on the reference design

Audited 2026-11-10, after the run. **No spec errors found.** All 12 checks that fail on the golden RTL (8 in Terra's
final suites, 3 in Terra's probe, 1 in Opus's final) are solver errors: read in full, the spec requires what the RTL
does. So Terra's 9.1% strict on this design is real difficulty (its suites build wrong reference models of a long,
exact spec), not a broken design. Opus scored 86.9% strict and Fable 100% on the same spec.

## Root causes

| # | root cause | checks | verdict | review | evidence (directed sim on the golden RTL) |
|---|---|---|---|---|---|
| 1 | DIR when a CTRL write lands on a center-aligned overflow or underflow. The models keep the old DIR. Spec: DIR is written only under Direction rule 1, which needs CMS = 0 (old value), so rule 4 still inverts DIR. | Terra final #4, Terra final #7 (randomized_timebase_and_compare), Terra probe #3 | solver error | upheld, sim reproduced | CMS = 1, overflow edge with a CTRL write: DIR goes 0 to 1 |
| 2 | OFC and DTC[n] when DTG is lowered. The models clamp the counters to the new DTG. Spec: the rules only add 1 while below DTG, otherwise the value is kept. | Terra final #3, #5 | solver error | upheld, sim reproduced | OFC = 5 stays 5 when DTG drops to 2; suite #3 with only the clamp fixed passes 5/5 |
| 3 | SMC (0x28) and WDG (0x54) modeled as read-only (read 0 after a write). Spec: both are RW, and the watchdog section restates that a WDG write stores WDE, WDS and WDV. | Terra final #1, Terra probe #1 | solver error | upheld, sim reproduced | 0x957be553 written to SMC reads back 0x553; 0xc24cf010 written to WDG reads back 0x1010 |
| 4 | PSC write on a load edge. The model loads the newly written PSC into PSC_A. Spec: rules use values from before the edge, so PSC_A takes the old PSC. | Terra probe #0 | solver error | upheld, sim reproduced | PSC_A stays 0 on the write edge and takes 4 at the next load event |
| 5 | CNT after a software update in center-aligned mode. Opus's hand-written expectation is one count ahead (a restart edge does not also count). | Opus final #1 test_center_aligned | solver error | upheld, sim reproduced | trace reads 1, 2, 3, 2; the check expected 2, 3, 2 |
| 6 | Python bug: the filter loop's `n` overwrites the channel index, so ICF lands on channel 3. | Terra final #2 | solver error | triage only | the suite with that one variable fixed passes 4/4 on golden |
| 7 | Address arithmetic: 0xFFFFFF23 decodes to unmapped offset 0xF20, not RCR (only PADDR[11:2] is decoded). | Terra final #6 | solver error | triage only | directed run: word 0x3C8, RCR unchanged |
| 8 | The suite had written 0xFFFFFFFF to CCMR0 earlier (capture mode), so its later CCR0 write is refused, as the spec says. | Terra final #7 bus_and_reset | solver error | triage only | directed run: CCS[0] = 1, CCR0 reads 0, PEF set |

Terra final #5, once its clamp is fixed, fails later on root cause 1 (the DIR bit of a CTRL read).

## Optional spec clarifications

The text already settles every point. Three points tripped Terra more than once and could each get one sentence:
after Direction rule 4 (a CTRL write in center-aligned mode does not stop the turnaround), at Limit values (lowering
DTG does not change OFC or DTC[n]), and after Prescaler (a PSC write on a load edge reaches PSC_A only at a later load
event).

## RTL observation (not a spec issue; effect not measured)

v4's gen_timer.v contains a second, compact implementation of the whole timer (module gen_timer_ref and helpers,
from about line 1949, written as very long one-line modules) and drives the outputs as
`PRDATA = rdata_r ^ ((rdata_r ^ x_prdata) & 32'hxxxxxxxx)`, and the same for pwm_o and IRQ (lines 1942 to 1946). Any
bit where the two implementations disagree reads as X. None of the 12 failures involved X, and every directed test
read clean values, so the two implementations agree on every point checked here. Fable
added this only in its last two redesign attempts (the one killed by the 15:47 pause and the final one), not in v3.
Possible effect, not measured: a hidden bug that changes any output bit turns it to X, and a test that converts the
whole bus to an integer then fails even if it only compares some bits, so bugs may be easier to catch. If redundant
implementations or deliberate X are unwanted, TASK.md needs a rule against them.

## Method

1. One triage agent reran all 12 failing checks on the golden RTL in the rtl-env container (network off, seed 12345,
   grading's Makefile), compared each suite's model with the RTL's internal state on every edge, and grouped the
   checks by the first point where they disagree.
2. One analyst per root cause (1 to 5) read the governing spec sections in full, wrote a directed cocotb test that
   isolates the point, ran it on the golden RTL, and checked how Fable's and Opus's passing suites model the point
   (they model it like the RTL in every case).
3. One reviewer per verdict tried to refute it: re-read the spec, reran the simulation, checked the failing suite's
   code. All 5 verdicts were upheld.
4. I reran the directed tests for root causes 1 and 3 myself and got the same output.

Root causes 6 to 8 were found by the triage agent with directed runs and had no separate reviewer.
Evidence: experiments/gen_designs/audit/gen_r3_fable/ (one folder per root cause, triage/ with every rerun and
instrumented copy, verify-*/ for reviewers' own tests). Full agent output: audit/gen_r3_fable/workflow_result.json.
