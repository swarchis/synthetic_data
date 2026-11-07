# Test-writing failures on the correct design: audit

When a model's test suite fails on the correct (golden) design, it scores 0 (strict). Each such
failure is either the model's mistake or a spec gap (the spec doesn't pin the behavior down).
We check every one in simulation with `scripts/patch_rerun.py`:

1. Replace only the failing check(s) with the value the spec states.
2. Rerun that test alone on the golden design, to the end.
3. Count it as the model's mistake only if the test then passes and every patched value is
   stated by a spec sentence. Otherwise it's a spec gap, and the spec gets fixed.

Patches are saved next to each run as `golden_failure_patches.json`, so anyone can rerun them.

## ef_gpio8, Luna (results/testgen_openai-gpt-6-luna_20261106-0028), 2026-11-05

9 of 13 suites failed on golden (12 tests). After patching, all 12 pass to the end.
**0 spec gaps.**

| Mistake | Tests | Spec sentence it contradicts |
|---|---|---|
| Expected RIS = 0 after reset, or forgot that the other pins' level bits keep setting | #10, #1, #6, #7, #12 (6 tests) | "Because bits 0-15 are levels, once s[i] is defined one of bits i and 8+i sets on every rising edge." |
| Forgot RIS bits are sticky (expected high-level bits gone, or set for pins that never went high) | #1, #4 | "RIS bits are sticky otherwise: they stay 1 after the condition goes away." |
| Clock timing: its read helper waits extra clock edges, so it missed the one-cycle clear window or the 2-flop delay | #11, #4 | "IC holds the written value for one cycle ..." and the input-path latency paragraph |
| Lost track of its own state (mask still set, a bit it had cleared, a bit it had set) | #5, #0, #4, #10 | MIS = RIS AND IM |
| Read PRDATA without pointing PADDR at DATAI | #0, #7 | "PRDATA is combinational and depends only on PADDR[15:0]" |

Terra on the same seed: 13 of 13 suites passed on golden (nothing to audit).

## oc_i2c, first runs on spec v1 (2026-11-05): a spec gap found, runs superseded

Terra (results/testgen_openai-gpt-6.1-terra_20261106-0316): 33.3% strict, 8 of 13 suites failed on golden
(16 tests). All 16 pass to the end after patching (`golden_failure_patches.json`), **0 spec gaps**:

| Mistake | Tests | What the spec says |
|---|---|---|
| Asserted TIP = 0 the first time it saw IF = 1 | 13 (7 suites) | TIP is a register loaded with RD OR WR every clock, and CR's RD/WR clear on the same edge IF sets, so TIP stays 1 for one clock after IF rises |
| Asserted BUSY = 0 the first time it saw IF after a STOP | 1 | BUSY clears on the filtered STOP condition, a few clocks after `done` |
| Waited 60 clocks for BUSY with the filter counter loaded from a large PRER | 1 (plus a TIP check) | the filter counter reloads only when it reaches 0 |

Luna (results/testgen_openai-gpt-6-luna_20261106-0318): 0% strict, 12 of 13 suites failed on golden.
**One spec gap found:** 9 of the 12 suites ran transfers at PRER = 0 or 1, and at those speeds the
golden master reports a false arbitration loss on every command (filtered SDA lags the released line
during the WRITE check step; shown by a PRER 0-5 sweep and an `al_bit` probe). The spec never said
so. Fix: spec.md now states that transfers need PRER ≥ 2. Luna also made plain mistakes the spec
covers (read address 3 expecting TXR, which is at address 5; forgot the target pointer increments
after each data byte; never loaded the address into TXR), but its score on spec v1 is not meaningful.

Both models were re-asked on the fixed spec; those runs are the ones reported.

## oc_i2c on the fixed spec (spec v2), reported runs (2026-11-05)

Terra (results/testgen_openai-gpt-6.1-terra_20261106-0649): **40.0% strict, 69.6% partial**; 6 of 13 suites
passed golden and caught 34-35 of 40 hidden bugs each. 7 suites failed on golden (15 tests): all 15 pass to
the end after patching, **0 spec gaps**. Same mistakes as on spec v1: TIP checked in the one clock it overlaps
IF (12 tests, 6 suites), BUSY checked the moment IF rises after a STOP (1), and SCL pulled low in the same
clock the master's START appeared, so the target (which needs SCL high on two samples) never saw the START (1).
Across both Terra runs, 13 of 26 suites made the TIP/IF mistake: the spec implies the one-clock overlap
(TIP is a register copy of RD|WR; RD/WR clear on the edge IF sets) but never says it in words.

Luna (results/testgen_openai-gpt-6-luna_20261106-0652): **15.8% strict, 20.6% partial**; 3 suites passed
golden (26-29 of 40 caught). 10 suites failed on golden (15 tests). **0 spec gaps found.** 6 tests pass to the
end after patching. The other 9 were patched past 2-3 failures each in simulation (each one a mistake the spec
covers) but were not chased to the end; they stack many mistakes. Mistakes seen:
- addressed the target without loading TXR (address 0x00, NACK) (#3, #10)
- read address 3 expecting TXR (it is RXR; TXR is at 5), address 4 expecting CR (it is SR; CR is at 6) (#0, #11, #12)
- forgot the first byte after the address is the pointer, or that the pointer increments after each data byte (#6, #9, #12)
- expected RxACK = 0 after a read it ended with NACK (RxACK takes the master's own NACK) (#4, #5, #12)
- checked BUSY the moment IF rose after a STOP (#0, #4, #9, #10, #11)
- enabled the core with PRER = 0xFFFF, so the filter counter loaded 0x3FFF and stalled BUSY (#2)
- a Wishbone write helper that drops WE before the write edge (#9); CR with RD and WR both set (#11);
  IEN left 0 but expected the interrupt (#0); cocotb writes during ReadOnly (#11)

## GPT-6 Astra on the two hardest designs (results/testgen_openai-gpt-6-astra_20261106-0708), 2026-11-05

5 suites each on ef_uart and oc_i2c (spec v2), $4.73 at list price. **UART 70.0% strict / 86.5% partial,
I2C 53.5% / 55.5%; overall 61.7% / 71.2%.** (Terra on the same designs: 12.1% and 40.0% strict.)
3 suites failed on golden (8 tests); all 8 pass to the end after patching, **0 spec gaps**:
- UART: lowered PR from 3 to 0 while the baud counter sat above 0. The spec: the counter "returns to 0
  after reaching PR, otherwise increments", so it counts up to its 16-bit wrap with no ticks (this is the
  quirk the UART spec already implies; confirmed by a probe of the failing loop iteration).
- I2C #0: read its own inputs in the same step it wrote them (cocotb applies writes after an await),
  first as Z, then as stale values in its Wishbone ACK model. Testbench mechanics, not the spec.
- I2C #4: BUSY checked 4 clocks after IF following a STOP (BUSY lags `done`); TIP checked in its one-clock
  overlap with IF; and expected the target to ACK after holding SCL low before a START. The spec's
  `slave_wait` sets only "when the master has just released SCL"; before a START SCL is already released,
  so the master drives SDA low while SCL is still held low, no START appears, and the target NACKs
  (shown by a target-state trace).

### Follow-up (same day): all remaining Luna tests run to the end, and a second, narrow spec gap

All 15 of Luna's failing tests now pass to the end after patching. One of them (#10) exposed a second gap,
and spec v2's own fix invited it: v2 said "transfers need PRER ≥ 2", Luna used exactly PRER = 2 with clock
stretching, and at PRER = 2 a repeated START issued within about 2 clocks of the previous byte, while the
target still holds SCL low, is generated with SDA falling while SCL is low. `slave_wait` sets in the same
clock `cnt` reaches 0, and the `cnt` = 0 rule wins. The target misses the START and shifts the address in
one bit late (shown by a master/target trace, then a sweep: PRER 2, gaps 0-2 fail; PRER 3-9, gaps 0-29
pass; no stretching passes everywhere). Fix (spec v3): with stretch_en = 1, use PRER ≥ 3.
**No reported score changes:** suite #10 also failed golden through its own verified mistakes (commands
sent without loading TXR, BUSY checked at IF), and no other suite in any I2C run hit this case.
The reported runs used spec v2; the tasks now carry v3.

## oc_aes (new design), 2026-11-06

Spec checked before any model run by an independent cycle model (scripts/spec_checks/test_oc_aes_spec.py),
which caught one draft error (decrypt restart rule), fixed before release.

Terra (results/testgen_openai-gpt-6.1-terra_20261106-0750): **84.6% strict**; 11 of 13 suites passed golden
and each caught all 40 hidden bugs. 2 suites failed golden (2 tests): both pass to the end after patching,
**0 spec gaps**. Both checked `done` after only one reset edge; the spec says done has no reset and is
computed from the counter value before each edge, so it is X until two edges have passed.

Luna (results/testgen_openai-gpt-6-luna_20261106-0753): **46.2% strict**; 6 passed, 5 failed golden, 2 were
refused by the grader (they used `getattr`, which the prompt bans). Of the 7 failing tests, 6 pass to the end
after patching and 1 fails on its own Python AES before touching the design (its implementation gives the
wrong FIPS-197 ciphertext). **0 spec gaps.** Mistakes: misremembered NIST SP 800-38A vectors (a garbled
plaintext, a shifted pair); decrypted a block with another vector's key loaded; read the text outputs as
integers while X (unspecified outside the done clock); expected done one clock early (twice in one suite);
checked done at the very first edge.

## oc_spi (new design), 2026-11-06

Spec checked before release by an independent cycle model (scripts/spec_checks/test_oc_spi_spec.py; 0
mismatches on 299,975 values). The model cannot catch ambiguous wording, and Terra found one:

- **Spec v1 runs** (Terra results/testgen_openai-gpt-6.1-terra_20261106-0759: 76.9% strict; Luna
  ...-luna_20261106-0802, not graded): Terra suite #6 failed golden only because the spec did not say that
  a FIFO write on an edge where SPE = 0 still stores its byte (Terra's model skipped the store). With only
  that line fixed in Terra's model, its whole test passes to the end. **Spec gap, fixed**; both runs redone.
- **Spec v2 runs (reported).** Terra (...-terra_20261106-0807): **100% strict**, 13 of 13 suites pass golden
  and each catches all 40 hidden bugs. Luna (...-luna_20261106-0809): **6.9% strict**; 11 suites failed
  golden (21 tests), 1 refused (private attributes `_rrp`, `_rwp`). Verified: 6 tests pass to the end after
  patching (5 only converted X to int: the FIFO storage is never cleared, so SPDR reads and MOSI in IDLE are X
  until written; 1 also wrote 0x54 for "CPOL = 1", which sets CPHA). **Not verified to the end:** the other
  15 tests; their first remaining failures are Luna's own bookkeeping (status values that contradict its
  comments, a FIFO it expects to stay full after an overwriting write, clock edges off by one). No spec gap
  was seen in them, but they were not run to the end.

## oc_fpu (new design), 2026-11-06: a spec gap found by Terra, runs superseded

Before release the spec passed its cycle-model check (681,494 values) and a handful of targeted probes.
The first runs (Terra results/testgen_openai-gpt-6.1-terra_20261106-1019: 0% strict, all 13 suites failed
golden; Luna ...-luna_20261106-1021: 13.5%) showed it was still wrong. Terra's suites aim straight at
boundary cases that random traffic rarely makes, and most of them failed on the underflow flag of
multiply/divide results near the smallest normal number. A structured boundary sweep (144,988 operations:
every pair from powers of two, their neighbors one unit up and down, extremes and subnormals, all ops and
modes) confirmed **the spec was wrong** there: for multiply and divide results that are zero, subnormal or
±2^-126, the design's rounding (exact results one unit too large, ties away from zero, the 2^-150 case
both ways) and its underflow flag (missing for some tiny inexact quotients, raised for a product slightly
above 2^-126) do not follow any simple rule. Terra was right on those checks (including one I had first
counted as its mistake: a product slightly above 2^-126 is not tiny, before or after rounding).
**Fix (spec v2):** for multiply/divide of finite nonzero operands with such results, `out`, `zero` and
`underflow` are not specified (deviation 2); the checker masks them there. Validated on 202,004 recorded
operations (0 violations) and by the cycle model (656,195 values, 0 mismatches). Tasks were rebuilt and
both models re-run on spec v2; those are the reported runs.

Reported runs on spec v2: Terra (results/testgen_openai-gpt-6.1-terra_20261106-1040) **86.5% strict**, 12 of
13 suites pass golden; the 13th crashes in its own Python reference model (`pack()` called with 9 arguments,
defined with 7 or 8): Terra's mistake. Luna (...-luna_20261106-1042) **0% strict**: 9 suites refused by the
grader (`getattr`, `.format`), 4 failed golden, each at its first failure on a check that contradicts an
explicit spec sentence: underflow expected from an exact-zero add (spec: add/subtract never underflow);
(+0) × (-0) expected +0 (spec: sign is the XOR, -0); qnan expected 0 for qNaN + qNaN (spec: qnan means the
result is a NaN); and a check of a tiny divide result the spec leaves unspecified. These 4 were not run to the end.

## ef_i2s (new design), 2026-11-06

Spec checked before release by a cycle model (scripts/spec_checks/test_ef_i2s_spec.py): 1.9 million values,
0 mismatches; the `abs` rule needed forced constant-data runs before a broken variant showed up.

Terra (results/testgen_openai-gpt-6.1-terra_20261106-2012): **92.7% strict**, all 13 suites pass golden.
Luna (...-luna_20261106-2015): **14.6% strict** (50.0% partial); 10 suites failed golden. **No spec gap seen**,
but these were examined only at their first failure, not run to the end:
- 7 suites expect RIS bit 0 (FIFOE) to be 0 when the FIFO is empty; the spec makes it a level condition that
  sets on every edge while the FIFO is empty (so it is 1 right after reset).
- 2 suites read RXDATA (once through the alias 0x10000; only PADDR[15:0] is decoded) while the FIFO entry was
  never written (undefined, X).
- sck expected as a one-clock pulse every PR+1 clocks; the spec says it toggles (half-period PR+1).
- a cycle model that skipped the clocks spent inside its own APB writes.
- a level check right after a refill that had made the FIFO full (full reports level 0, as Luna itself wrote).

## ef_psram (new design), 2026-11-06

Spec checked before release by a cycle model driven by a legal reactive AHB-Lite master
(scripts/spec_checks/test_ef_psram_spec.py): 359,907 values, 0 mismatches; broken variants caught.

Terra (results/testgen_openai-gpt-6.1-terra_20261106-2007): **75.6% strict**; 10 of 13 suites pass golden.
2 were refused by the grader (they call `exit`), 1 fails in its own code (`await` on a plain method). One
request had to be re-asked: the first try produced nothing in 40 minutes and was cancelled by the
background-mode deadline.
Luna (...-luna_20261106-2049): **27.7% strict**; 6 suites failed golden, 2 gave no code, 1 refused.
Examined at the first failure only, **no spec gap seen**: one counted 65 serial clock pulses for an SPI word
write (simulation shows 64, matching the spec's count formula); several helpers change HWDATA while the slave
still holds HREADYOUT low, and the spec says configuration registers are written on every edge of a stalled
data phase, so the registers end up with the wrong value (consistent with the wrong command bits seen;
not proven by patch-and-rerun).

## oc_sasc (new design, "subtle timing" pick), 2026-11-07

Usselmann's simple async serial controller (8N1, 4-entry FIFOs, CTS/RTS, two-stage baud generator, DPLL
receiver), with an in-house top adding loopback. Chosen because, like the UART and I2C cores that are hard
for Terra, its timing rules interact. The spec gives the baud generator, transmitter and receiver as
register tables. Spec check (scripts/spec_checks/test_oc_sasc_spec.py): 998,557 values, 0 mismatches;
broken variants caught. Checking the spec's prose summaries against the verified model found two wrong
sentences (tick spacing at div0 = 0; br_clr high time), fixed before release.

Terra (results/testgen_openai-gpt-6.1-terra_20261107-0604): **91.0% strict**, 12 of 13 suites pass golden
(each catches 39 or 40 of 40). The one failure (oc_sasc#11) was patched and rerun to the end on golden
(results/_audit_sasc/patches.json): its cycle model writes a new byte into the transmit FIFO *before*
reading the head for a load in the same cycle, so on an overflow write that lands on the head entry it
sends the new byte. The spec says the load takes the head byte (read combinationally, before the edge's
write), and the suite's own comment says it meant to read the old head: a coding slip, **not a spec gap**.
Luna (...-luna_20261107-0604): **60.6% strict** (76.5% partial); 3 fail golden, 1 refused (`getattr`).
Two of the failures (oc_sasc#4, #7) assume a simple divider formula for the bit period: the spec's register
rules give 48 and 20 clocks for their settings (computed with the verified model; the hardware matches) and
they expected 64 and 16. The third (oc_sasc#3, `assert 9 == 10`) was not examined: **unverified**.

**Finding:** interacting timing alone did not make this design hard. When every rule is stated
(here as register tables), Terra transcribes them into a cycle model and passes. UART and I2C were hard
because their interacting rules are implied by prose, not because the timing interacts.

## Harness issue found 2026-11-07: the starting test skeleton misread three designs

The skeleton test file given with every prompt (scripts/testgen.py `skeleton`) found the clock and reset by
name only. For ef_psram (`HCLK`, `HRESETn`) and oc_spi (`clk_i`, `rst_i`) it found no clock and offered a
"combinational design" `settle()` helper; for oc_sasc it read the active-low `rst` as active-high (so its
`start()` left the chip in reset) and idled `rxd_i` at 0. Fixed: the skeleton now takes the clock, reset,
polarity and reset length from the task's tests/diff.json, and idles rx-style inputs at 1. For the other
18 designs the skeleton is unchanged (checked by diffing one task per design before and after).
Effect on the reported runs: the 5 suites that kept the `settle()` helper (Luna: 1 SPI, 4 PSRAM) all drive
the clock themselves, and the failures examined earlier have other causes. Whether the misleading
skeleton lowered any other score is **unverified**; future runs on these three designs use the fixed one.

## oc_ac97 (new design), pre-release checks, 2026-11-07

Usselmann's WISHBONE AC'97 controller: two clock domains (the codec bit clock is driven as an input that
toggles on clk_i falling edges, with retiming and stops), 256-bit AC-link frames, 6 output and 3 input
FIFOs, codec register access, interrupts, DMA, cold reset, suspend/resume. Before any model run:

- Spec check (scripts/spec_checks/test_oc_ac97_spec.py): ~11 million values over four stimulus variants,
  0 mismatches; it found one gap itself (a reset starting on a bit clock edge).
- Independent spec review (8 reviewers + 2 adversarial verifiers per finding): 4 confirmed defects and 1
  clarification, all fixed (results/_audit_ac97/README.md). The most important, a field with no reset that
  the spec said was reset, could not be seen by our spec check because its model was written by the
  spec's author, who knew the RTL. **Lesson:** a spec check by the spec's author verifies the author's
  understanding, not the text; independent readers find what it cannot.
- Survivor refutation (2 agents per survivor): 7 survivors proven or shown harmless; 1 (input-FIFO
  overrun interrupt) was a real stimulus blind spot that I had wrongly called unreachable. The stimulus was
  improved; coverage of those three interrupt bits remains partial (documented).

## Spec-style experiment on oc_sasc (prose spec), 2026-11-07

Same chip and hidden mutants, spec rewritten as rules-only prose (experiments/spec_style/). Terra 75.0% strict
(table spec 91.0%), Luna 0.0% (table spec 60.6%). All 14 failing suites audited (Terra to the end, Luna at the first
failure), each challenged: all model errors, 0 spec defects. Details and statistics in experiments/spec_style/README.md.

## oc_ac97 model runs, 2026-11-07

Terra (results/testgen_openai-gpt-6.1-terra_20261107-0800): **11.5% strict**, 54.4% partial; 11 of 13 suites fail golden.
Luna (...-luna_20261107-0800): **1.9% strict**, 17.1% partial; 11 fail golden, 1 refused.

Audit (results/_audit_ac97_runs/; workflow: one auditor per failing Terra suite, patching and rerunning every failing
test to the end with each patch justified by a spec quote, then an adversarial challenger per suite; Luna at the first
failure): every Terra test passes golden after its patches; all causes are model or coding errors except **one spec
gap** (confirmed by auditor and challenger): the spec did not say what unknown values do. A handshake register with no
reset starts unknown, the hardware treats an unknown read pulse as no read but still latches the slot-valid flag, so
the first frame can carry a valid tag with stale data. It was latent (in the graded run that suite had already failed
on two model errors) and is fixed: the spec now states X semantics (an unknown condition does not make an action
happen). No score changes. What went wrong for Terra:

- reading unknown outputs as integers (first frame before any load, CRAC write data never written, SYNC before the
  bit clock ever ran): the spec says which registers have no reset;
- the tag bits: assuming a set tag means "this slot carries a new sample"; in this core the tag is a latched handshake
  flag that can be 0 on the frame carrying the last sample and 1 on a frame with stale data, which follows from the
  spec's handshake rules but is not spelled out (the same pattern as SASC and UART);
- frame timing (which frame carries a new codec command), cold reset length off by one or two, address arithmetic;
- coding errors (cocotb.parametrize misuse that stopped a whole file from loading; a bit clock that never stopped).

As with UART and I2C, the hard part is consequences that follow from stated rules but are not stated themselves.
Second Terra batches (13 per arm, -0906 prose 73.7%, -0907 table 84.4%): 5 failing suites audited to the end and
challenged; all model or coding errors, 0 spec defects. Pooled Terra (26 per arm): 87.7% table vs 74.3% prose, p = 0.14.

## GPT-6 Astra on oc_ac97 (results/testgen_openai-gpt-6-astra_20261107-0852), 2026-11-07

3 of 5 planned suites (the $5.50 cap stopped the run at $4.04; ~$1.35 per answer): **0.0% strict**, 25.8% partial; all
3 fail golden. Audited to the end and challenged (results/_audit_ac97_astra/): every test passes golden after its
patches. All 3 suites fail on Astra's own mistakes: chiefly a cocotb coding error in its shared bench (reading back
`rst_i` in the same step it was written, so its frame model runs one count behind), then the same model errors as
Terra (a set tag bit taken to mean a new sample; the frame already in flight). One suite also hit **an ambiguous
sentence in our spec** (confirmed by auditor and challenger): the register read value for address bits [4:2] = 7
said it "keeps" the old value and, in a parenthetical, "then follows the selected register's current contents". The
hardware freezes the value. Fixed after the run (the sentence now says when it follows and when it is frozen,
including a reset at the same instant). That suite also fails on the coding error, so the 0/3 does not depend on it.
