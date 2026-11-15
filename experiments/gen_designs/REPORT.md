# AI-generated designs, cross-solved (overnight run)

Started 2026-11-10 00:26:21, report written 2026-11-15 13:38:58. All rounds finished.

Scores are strict / partial % caught of 40 hidden bugs, mean over the suites (n). Every check that failed on a golden design (115 checks across all 6 designs) was audited after the run (AUDIT.md): all are mistakes in the solvers' tests (testbench timing races, Python bugs, state the test lost track of, same-edge timing slips), and none is a spec error, spec ambiguity or RTL bug. So a low strict score here means the solver wrote suites that are wrong about the design, not that the design is broken.

| design | made by | lines | gate retries | regenerations (disputes, too easy) | caught bugs (bug tasks) | probe strict % by version | Opus | Fable | Terra |
|---|---|---|---|---|---|---|---|---|---|
| gen_r1_opus | opus | 1167 | 0 | 0, 2 | 178 (110) | v1: 87.5; v2: 92.5; v3: 85.0 | 35.6 / 93.4 (n=8) | 36.2 / 96.2 (n=8) | 84.1 / 84.1 (n=8) |
| gen_r1_fable | fable | 947 | 0 | 1, 0 | 181 (110) | v1: 66.9; v2: 43.8 | 99.7 / 99.7 (n=8) | 100.0 / 100.0 (n=8) | 22.2 / 65.3 (n=8) |
| gen_r2_opus | opus | 905 | 0 | 1, 0 | 182 (110) | v1: 70.0; v2: 45.0 | 60.6 / 97.5 (n=8) | 60.3 / 90.6 (n=8) | 57.5 / 88.1 (n=8) |
| gen_r2_fable | fable | 1336 | 1 | 1, 0 | 182 (110) | v1: 48.8; v2: 0.0 | 87.5 / 100.0 (n=8) | 87.5 / 100.0 (n=8) | 61.3 / 73.1 (n=8) |
| gen_r3_opus | opus | 810 | 0 | 0, 0 | 177 (107) | v1: 73.8 | 99.7 / 99.7 (n=8) | 87.5 / 87.5 (n=8) | 87.2 / 87.2 (n=8) |
| gen_r3_fable | fable | 1999 | 0 | 1, 2 | 196 (110) | v1: 74.4; v2: 98.8; v3: 95.0; v4: 20.0 | 86.9 / 97.8 (n=8) | 100.0 / 100.0 (n=8) | 9.1 / 56.2 (n=8) |
| gen_r4_opus | opus | 1463 | 0 | 1, 0 | 179 (110) | v1: 28.4; v2: 38.8, 19.4 | 0.0 / 56.2 (n=8) | 27.9 / 27.9 (n=7) | 46.2 / 67.2 (n=8) |
| gen_r4_fable (not_selected) | fable | 1386 | 0 | 1, 0 | 140 (120) | v1: 44.1; v2: 53.8, 70.9 | 32.5 / 67.8 (n=8) | 24.1 / 60.6 (n=8) | n/a |
| gen_r5_opus | opus | 1051 | 0 | 1, 0 | 177 (110) | v1: 59.1; v2: 65.6 | 23.8 / 48.4 (n=8) | 62.5 / 100.0 (n=8) | 57.8 / 74.1 (n=8) |
| gen_r5_fable (not_selected) | fable | 1522 | 0 | 1, 0 | 177 (110) | v1: 47.8; v2: 47.5, 83.1 | n/a | n/a | n/a |

## Products (selection: Opus and Fable each made one candidate, the harder one was solved)

Probes and finals use solver prompt ts3. Hardness = max(Terra pooled strict, cross-family Claude probe strict); lower is harder; within 5% the lower Terra partial wins; hard tier <= 50%. Terra probes: 8 suites, one more 8 when pooled strict is 35% to 65%; Claude probe (4 suites, the model that did not make it) when Terra pooled strict <= 65%.

| round | candidate | version | Terra probe strict (n, 95% interval) | Terra partial | Claude probe strict (model, n) | hardness | result |
|---|---|---|---|---|---|---|---|
| 4 | gen_r4_opus | v2 | 29.1 (n=16, 9.8 to 48.3) | 70.0 | 48.8 (fable, n=4) | 48.8 | **winner, hard**, unresolved golden failures |
| 4 | gen_r4_fable | v2 | 62.3 (n=16, 48.9 to 71.6) | 70.6 | 24.4 (opus, n=4) | 62.3 | not selected, unresolved golden failures |
| 4 | | | | | | | AUDIT before reporting: both candidates have unresolved golden failures |
| 5 | gen_r5_opus | v2 | 65.6 (n=8, 45.9 to 78.4) | 73.8 | skipped | 65.6 | **winner, medium**, unresolved golden failures |
| 5 | gen_r5_fable | v2 | 65.3 (n=16, 41.7 to 84.4) | 85.6 | skipped | 65.3 | not selected, unresolved golden failures |
| 5 | | | | | | | AUDIT before reporting: both candidates have unresolved golden failures |

## Own design vs the other model's design

- Opus as solver: own designs 43.9% strict over 5 design(s), the other model's designs 76.6% over 4.
  - gen_r1_opus (own): 35.6% strict, 93.4% partial, suites [0.975, 0.0, 0.0, 0.925, 0.0, 0.0, 0.0, 0.95]
  - gen_r1_fable (other): 99.7% strict, 99.7% partial, suites [1.0, 1.0, 1.0, 1.0, 0.975, 1.0, 1.0, 1.0]
  - gen_r2_opus (own): 60.6% strict, 97.5% partial, suites [0.0, 0.975, 0.975, 0.0, 0.975, 0.0, 0.95, 0.975]
  - gen_r2_fable (other): 87.5% strict, 100.0% partial, suites [1.0, 1.0, 0.0, 1.0, 1.0, 1.0, 1.0, 1.0]
  - gen_r3_opus (own): 99.7% strict, 99.7% partial, suites [1.0, 1.0, 1.0, 1.0, 1.0, 0.975, 1.0, 1.0]
  - gen_r3_fable (other): 86.9% strict, 97.8% partial, suites [1.0, 1.0, 1.0, 0.975, 1.0, 1.0, 0.0, 0.975]
  - gen_r4_opus (own): 0.0% strict, 56.2% partial, suites [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
  - gen_r4_fable (other): 32.5% strict, 67.8% partial, suites [0.825, 0.925, 0.0, 0.0, 0.0, 0.85, 0.0, 0.0]
  - gen_r5_opus (own): 23.8% strict, 48.4% partial, suites [0.0, 0.0, 0.0, 0.0, 0.975, 0.925, 0.0, 0.0]
- Fable as solver: own designs 77.9% strict over 4 design(s), the other model's designs 54.9% over 5.
  - gen_r1_opus (other): 36.2% strict, 96.2% partial, suites [0.975, 0.0, 0.0, 0.95, 0.0, 0.0, 0.0, 0.975]
  - gen_r1_fable (own): 100.0% strict, 100.0% partial, suites [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0]
  - gen_r2_opus (other): 60.3% strict, 90.6% partial, suites [0.975, 0.0, 0.0, 0.0, 0.975, 0.975, 0.975, 0.925]
  - gen_r2_fable (own): 87.5% strict, 100.0% partial, suites [1.0, 1.0, 1.0, 1.0, 0.0, 1.0, 1.0, 1.0]
  - gen_r3_opus (other): 87.5% strict, 87.5% partial, suites [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.0, 1.0]
  - gen_r3_fable (own): 100.0% strict, 100.0% partial, suites [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0]
  - gen_r4_opus (other): 27.9% strict, 27.9% partial, suites [0.975, 0.0, 0.0, 0.0, 0.975, 0.0, 0.0]
  - gen_r4_fable (own): 24.1% strict, 60.6% partial, suites [0.0, 0.95, 0.0, 0.0, 0.975, 0.0, 0.0, 0.0]
  - gen_r5_opus (other): 62.5% strict, 100.0% partial, suites [0.0, 1.0, 1.0, 1.0, 1.0, 0.0, 0.0, 1.0]

## Hard designs (Terra final strict mean under 50%)

gen_r1_fable (22.2%), gen_r3_fable (9.1%), gen_r4_opus (46.2%)

## Likely spec errors (flagged during the run, then audited)

Checks that failed on the golden design for 2 or more solvers on the same behavior (grouped by an Opus call over the failing checks; verify before trusting any of it).

Audit result (AUDIT.md): none of the entries below is a spec error. Every check listed was traced to a test-side mistake, shown in simulation on the golden RTL, and upheld by an adversarial review.

- gen_r1_opus: Modem status register: MSR bits [3:0] (DCTS, DDSR, TERI, DDCD) reset to 0 and read 0 after reset when loopback is off; the checks read 0xF instead.
  - opus gen_r1_opus#0 `test_register_rw`: AssertionError:  read 0x18: got 0xf expected 0x0 | assert 15 == 0
  - opus gen_r1_opus#3 `test_register_access`: AssertionError: MSR RO: got 0xf expected 0x0 | assert 15 == 0
  - opus gen_r1_opus#5 `test_register_rw`: AssertionError: peek 0x18 got 0xf exp 0x0 | assert 15 == 0
  - opus gen_r1_opus#6 `test_register_rw`: AssertionError: assert 15 == 0
  - fable gen_r1_opus#4 `test_register_rw`: AssertionError:  addr 0x18: got 0xf expected 0x0 | assert 15 == 0
  - fable gen_r1_opus#5 `test_reg_rw`: AssertionError: : reg 0x18 = 0xf, expected 0x0 | assert 15 == 0
- gen_r2_opus: INTSTAT.ERR ("Interrupts and errors") reads as the OR of the ERRSRC bits. An RXDATA read transfer while the RX FIFO is empty sets ERRSRC.RXUNF, so ERR (and IRQ when INTEN.ERR = 1) is 1 after such a read.
  - terra gen_r2_opus#2 `registers_and_errors`: AssertionError: assert 1 == 0 | +  where 1 = int(Logic('1')) | +    where Logic('1') = LogicObject(gen_spiflash.IRQ).value | +      where LogicObject(gen_spiflash.IRQ) = HierarchyObject(gen_spiflash with definition gen_s
  - fable gen_r2_opus#5 `test_reset_and_registers`: AssertionError: reset value at 0x30: got 0x2 expected 0x0 | assert 2 == 0
- gen_r2_fable: Abort and the Sequencer rules: ABORTP should move the engine to HOLD and end the operation ABORTED, but the implementation does not reach HOLD or end the operation as specified.
  - opus gen_r2_fable#5 `test_abort`: AssertionError: abort in hold: edge 328 (cycle 17) STATE 2 exp 6 | assert ((83898915 >> 8) & 7) == 6
  - fable gen_r2_fable#7 `test_abort`: AssertionError: operation did not end | assert 2 == 0 | +  where 2 = <test_dut.Model object at 0xffffa37ebce0>.seq | +    where <test_dut.Model object at 0xffffa37ebce0> = <test_dut.Env object at 0xffffa37ebcb0>.m
- gen_r2_fable: Status polling (Poll sequence, PWAIT/TEXP timeout): a polling operation should end DONE or TIMEOUT at the specified edge, but in the implementation it ends at a different time or not at all.
  - terra gen_r2_fable#6 `polling`: AssertionError: poll operation did not finish | assert False
  - opus gen_r2_fable#5 `test_poll_timeouts`: AssertionError: timeout pwait: trace too short | assert (54 + 3) < 57 | +  where 57 = len([(1, 0, 0, 0, -1, 0), (1, 0, 0, 0, 0, 0), (1, 0, 0, 0, 0, 0), (1, 0, 0, 0, 4, 83886080), (1, 0, 0, 0, 52, 15), (1, 0, 0, 0, 52, 15
- gen_r5_opus: Clock-loss detection / Interrupts: RIS.CLKLOSS (bit 8) is set when STATUS.CLKLOST becomes 1, and the implementation sets it at a different time than the tests expect, including in the RIS value read soon after reset.
  - terra gen_r5_opus#3 `registers_and_fifo`: AssertionError: 44 | assert 257 == 1
  - terra gen_r5_opus#4 `registers_fifo_and_interrupts`: AssertionError: 0x2c | assert 257 == 1
  - opus gen_r5_opus#5 `test_lossrst_hold`: AssertionError: CLKLOSS t-tc=0 | assert ((384 >> 8) & 1) == 0
  - opus gen_r5_opus#5 `test_loss_no_lossrst`: AssertionError: assert ((384 >> 8) & 1) == 0

## Dropped designs

none

## Notes

- gen_r3_opus: 2026-11-10 10:04:42 a pause killed the initial generator call about 12 min in; it restarted from the start at 10:26 with a fresh 90 min. The work folder was not reset, so the restarted call could see anything the killed call wrote; every final design file was last written by the restarted call.
- gen_r3_fable: 2026-11-10 10:04:42 a pause killed the initial generator call about 12 min in; it restarted from the start at 10:26 with a fresh 90 min. The work folder was not reset, so the restarted call could see anything the killed call wrote; one scratch file from the killed call (scratch/envprobe.py) survived, and every final design file was last written by later calls.
- gen_r3_fable: 2026-11-10 14:50:28 a pause killed the TOO EASY redesign call 21 min in, after it had rewritten the .v (1068 -> 1721 lines) but not spec.md, diff.json or meta.json. Before resuming, the .v was restored to v2 (snapshots/gen_r3_fable/003_gen_disputes) and the partial file kept in snapshots/gen_r3_fable/004_gen_too_easy_killed, so the redesign restarts clean from v2.
- gen_r3_fable: 2026-11-10 15:47:15 a pause killed the restarted TOO EASY redesign call 45 min in, after it had rewritten spec.md, diff.json, meta.json and the .v (1068 -> 1978 lines). Before resuming, all four were restored to v2 (snapshots/gen_r3_fable/003_gen_disputes) and the partial files kept in snapshots/gen_r3_fable/005_gen_too_easy_killed, so the redesign restarts clean from v2 again.
- gen_r3_fable: 2026-11-10 22:33:57 audit (AUDIT_gen_r3_fable.md): all 12 checks that fail on the v4 golden RTL (8 Terra final, 3 Terra probe, 1 Opus final) are solver errors, proven by directed simulations; 5 of the 8 root causes also survived an adversarial review. No spec errors, so Terra's 9.1% strict here is real difficulty. v4's RTL also holds a second implementation (gen_timer_ref) and turns PRDATA, pwm_o and IRQ to X wherever the two disagree.
- gen_r4_opus: 2026-11-15 reopened round 4 after the Terra cap cut its re-probes; cap 8 -> 14
- gen_r4_fable: 2026-11-15 05:54:50 probe skipped: no Terra budget left
- gen_r4_fable: 2026-11-15 reopened round 4 after the Terra cap cut its re-probes; cap 8 -> 14
- 2026-11-15 05:54:50 gen_r4_fable: Terra cap reached, 8 suites not asked
- 2026-11-15 05:55:57 gen_r4_opus: Terra cap reached, 6 suites not asked
- 2026-11-15 06:54:22 gen_r4_fable: Terra cap reached, 8 suites not asked
- 2026-11-15 round 4 reopened (old decision: winner gen_r4_fable, kept in state.before_r4_reopen.json)

## Terra spend (this run: results/gen/run2)

$9.78 counted against the $14 cap, at $2/$10 per 1M tokens in/out (twice the list price): answered requests $9.78; failed requests charged at their worst case $0.00 (0 rows); asks killed before finishing $0.00 (granted, not recorded).

Per run: results/gen/run2/final/gen_r4_opus/terra/testgen_openai-gpt-6.1-terra_20261115-1924 $0.730; results/gen/run2/final/gen_r5_opus/terra/testgen_openai-gpt-6.1-terra_20261115-1340 $0.698; results/gen/run2/probe/gen_r4_fable/v1_p0/testgen_openai-gpt-6.1-terra_20261115-1300 $0.769; results/gen/run2/probe/gen_r4_fable/v2_p0/testgen_openai-gpt-6.1-terra_20261115-1337 $0.766; results/gen/run2/probe/gen_r4_fable/v2_p1/testgen_openai-gpt-6.1-terra_20261115-1853 $0.762; results/gen/run2/probe/gen_r4_opus/v1_p0/testgen_openai-gpt-6.1-terra_20261115-1252 $0.822; results/gen/run2/probe/gen_r4_opus/v2_p0/testgen_openai-gpt-6.1-terra_20261115-1344 $0.832; results/gen/run2/probe/gen_r4_opus/v2_p1/testgen_openai-gpt-6.1-terra_20261115-1351 $0.781; results/gen/run2/probe/gen_r5_fable/v1_p0/testgen_openai-gpt-6.1-terra_20261115-1238 $0.718; results/gen/run2/probe/gen_r5_fable/v2_p0/testgen_openai-gpt-6.1-terra_20261115-1330 $0.745; results/gen/run2/probe/gen_r5_fable/v2_p1/testgen_openai-gpt-6.1-terra_20261115-1335 $0.748; results/gen/run2/probe/gen_r5_opus/v1_p0/testgen_openai-gpt-6.1-terra_20261115-1207 $0.703; results/gen/run2/probe/gen_r5_opus/v2_p0/testgen_openai-gpt-6.1-terra_20261115-1247 $0.707

## Claude usage

Generator calls:

| design | call | model | minutes | input tokens (incl. cache) | output tokens | turns | ok |
|---|---|---|---|---|---|---|---|
| gen_r1_opus | 001_gen_initial | claude-opus-5-5 | 29.68 | 3,495,416 | 136,477 | 47 | yes |
| gen_r1_opus | 002_gen_too_easy | claude-opus-5-5 | 27.06 | 2,098,042 | 91,332 | 35 | yes |
| gen_r1_fable | 001_gen_initial | claude-fable-5-2 | 90.01 | 0 | 0 | None | TIMEOUT |
| gen_r1_opus | 003_gen_too_easy | claude-opus-5-5 | 44.73 | 3,972,562 | 133,745 | 46 | yes |
| gen_r1_fable | 002_gen_disputes | claude-fable-5-2 | 13.58 | 230,607 | 16,851 | 11 | yes |
| gen_r2_opus | 001_gen_initial | claude-opus-5-5 | 33.85 | 4,256,914 | 181,160 | 44 | yes |
| gen_r2_opus | 002_gen_disputes | claude-opus-5-5 | 6.57 | 316,928 | 31,036 | 12 | yes |
| gen_r2_fable | 001_gen_initial | claude-fable-5-2 | 90.01 | 0 | 0 | None | TIMEOUT |
| gen_r2_fable | 002_gen_gates | claude-fable-5-2 | 62.38 | 9,956,770 | 210,958 | 125 | yes |
| gen_r2_fable | 003_gen_disputes | claude-fable-5-2 | 28.92 | 1,400,153 | 103,080 | 21 | yes |
| gen_r3_opus | 001_gen_initial | claude-opus-5-5 | 11.78 | 0 | 0 | None | no |
| gen_r3_fable | 001_gen_initial | claude-fable-5-2 | 11.78 | 0 | 0 | None | no |
| gen_r3_opus | 002_gen_initial | claude-opus-5-5 | 30.76 | 3,495,731 | 146,852 | 42 | yes |
| gen_r3_fable | 002_gen_initial | claude-fable-5-2 | 83.65 | 13,371,367 | 281,406 | 119 | yes |
| gen_r3_fable | 003_gen_disputes | claude-fable-5-2 | 46.12 | 3,668,556 | 177,648 | 39 | yes |
| gen_r3_fable | 004_gen_too_easy | claude-fable-5-2 | 21.3 | 0 | 0 | None | no |
| gen_r3_fable | 005_gen_too_easy | claude-fable-5-2 | 45.08 | 0 | 0 | None | no |
| gen_r3_fable | 006_gen_too_easy | claude-fable-5-2 | 90.01 | 0 | 0 | None | TIMEOUT |
| gen_r3_fable | 007_gen_too_easy | claude-fable-5-2 | 90.02 | 0 | 0 | None | TIMEOUT |
| gen_r5_opus | 001_gen_initial | claude-opus-5-5 | 62.31 | 8,493,939 | 261,926 | 75 | yes |
| gen_r5_fable | 001_gen_initial | claude-fable-5-2 | 95.45 | 7,893,106 | 379,896 | 104 | yes |
| gen_r5_opus | 002_gen_disputes | claude-opus-5-5 | 10.86 | 242,739 | 7,039 | 12 | yes |
| gen_r4_opus | 001_gen_initial | claude-opus-5-5 | 96.23 | 8,170,190 | 376,515 | 61 | yes |
| gen_r4_fable | 001_gen_initial | claude-fable-5-2 | 120.01 | 0 | 0 | None | TIMEOUT |
| gen_r5_fable | 002_gen_disputes | claude-fable-5-2 | 23.17 | 503,110 | 111,032 | 12 | yes |
| gen_r4_fable | 002_gen_disputes | claude-fable-5-2 | 13.54 | 648,401 | 45,181 | 13 | yes |
| gen_r4_opus | 002_gen_disputes | claude-opus-5-5 | 27.03 | 755,021 | 99,746 | 15 | yes |

Solver calls (each row is one design and model; every call is in calls.jsonl):

| design | model | calls | failed | minutes mean / max | input tokens mean | output tokens mean |
|---|---|---|---|---|---|---|
| gen_r1_fable | claude-fable-5-2 | 8 | 0 | 8.7 / 9.8 | 11,632 | 55,898 |
| gen_r1_fable | claude-opus-5-5 | 8 | 0 | 7.1 / 7.7 | 11,643 | 48,968 |
| gen_r1_opus | claude-fable-5-2 | 8 | 0 | 14.5 / 16.8 | 16,116 | 93,702 |
| gen_r1_opus | claude-opus-5-5 | 8 | 0 | 14.8 / 18.9 | 16,127 | 98,571 |
| gen_r2_fable | claude-fable-5-2 | 8 | 0 | 9.0 / 11.3 | 14,019 | 57,755 |
| gen_r2_fable | claude-opus-5-5 | 8 | 0 | 11.0 / 18.3 | 14,030 | 76,303 |
| gen_r2_opus | claude-fable-5-2 | 8 | 0 | 10.7 / 14.8 | 12,135 | 67,176 |
| gen_r2_opus | claude-opus-5-5 | 8 | 0 | 14.1 / 18.8 | 12,146 | 95,902 |
| gen_r3_fable | claude-fable-5-2 | 8 | 0 | 9.0 / 11.0 | 18,951 | 61,044 |
| gen_r3_fable | claude-opus-5-5 | 8 | 0 | 9.5 / 16.3 | 18,962 | 68,891 |
| gen_r3_opus | claude-fable-5-2 | 8 | 0 | 6.5 / 8.1 | 11,780 | 41,661 |
| gen_r3_opus | claude-opus-5-5 | 8 | 0 | 4.9 / 7.1 | 11,791 | 34,013 |
| gen_r4_fable | claude-fable-5-2 | 8 | 0 | 19.6 / 21.9 | 74,982 | 121,513 |
| gen_r4_fable | claude-opus-5-5 | 12 | 0 | 18.5 / 25.8 | 63,916 | 121,090 |
| gen_r4_opus | claude-fable-5-2 | 19 | 8 | 20.4 / 24.7 | 87,291 | 126,264 |
| gen_r4_opus | claude-opus-5-5 | 8 | 0 | 22.1 / 32.0 | 80,593 | 144,691 |
| gen_r5_opus | claude-fable-5-2 | 8 | 0 | 16.4 / 19.6 | 18,307 | 100,763 |
| gen_r5_opus | claude-opus-5-5 | 8 | 0 | 18.4 / 21.9 | 91,494 | 120,071 |

Other calls (failure grouping): 7, 1.2 minutes.

Plan usage-limit waits: 3 of 8.

## Exact flags

Generator (cwd = the sandbox, prompt on stdin):

```
caffeinate -i /Users/swarchisk./.local/bin/claude -p --model <claude-opus-5-5|claude-fable-5-2> --effort xhigh --restricted --tools Read,Write,Edit,Bash --allowedTools 'Bash(./check.sh),Read,Write,Edit' --disallowedTools 'Write(//<sandbox>/check.sh),Edit(//<sandbox>/check.sh),Write(//<sandbox>/TASK.md),Edit(//<sandbox>/TASK.md)' --settings '{"autoMemoryEnabled": false}' --permission-mode dontAsk --strict-mcp-config --disable-slash-commands --no-session-persistence --output-format json
```

Solver (cwd = an empty folder, prompt from run_testgen.build_prompt on stdin):

```
caffeinate -i /Users/swarchisk./.local/bin/claude -p --model <model> --effort medium --restricted --tools '' --system-prompt 'You are an expert digital design and verification engineer.' --settings '{"autoMemoryEnabled": false}' --permission-mode dontAsk --strict-mcp-config --disable-slash-commands --no-session-persistence --output-format json
```

Both run with a clean environment: HOME, USER, LOGNAME, TMPDIR, LANG, SHELL, PATH, CLAUDE_CODE_DISABLE_AUTO_MEMORY=1, CLAUDE_CODE_NO_MODEL_FALLBACK=1, CLAUDE_CODE_DISABLE_REFUSAL_FALLBACK=1; generators also BASH_DEFAULT_TIMEOUT_MS=BASH_MAX_TIMEOUT_MS=1500000 and CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1. Generator check.sh runs use 6 parallel simulations, the runner's gates 8.

Changes from RUN_OVERNIGHT.md, all found in the smoke test or before it:
- `--model fable` resolves to claude-fable-5-1 in this Claude Code version (2.1.301); `--model claude-fable-5-2` reaches Fable 5.2, so it is used, and every call's modelUsage is checked (the run stops on a mismatch).
- Sandboxes are in /Users/Shared/rtl-env-gen/sandboxes (experiments/gen_designs/sandboxes links there): Claude Code always asks before writing under /Users/swarchisk./ (trailing dot), and in -p mode that is a denial, so a generator in the repo could not write files.
- `--allowedTools` also lists Read,Write,Edit (dontAsk otherwise denies every write); `--restricted` keeps them inside the sandbox. check.sh and TASK.md are denied to Write/Edit and carry the macOS uchg flag.
- The installed RTL is designs/<seed>/<top>.v (build_tasks.py reads <top>.v), copied from <seed>.v.
- A probe is repeated after a SPEC DISPUTES retry, so the too-easy decision uses the current design.
- Solver calls time out after 40 minutes, not 20 (the same deadline Terra's requests get in llm.py): the smoke test's Fable suite took 16.3 minutes at medium effort (100k output tokens), so 20 would have cut many Fable suites on larger designs. A solver call that times out gets one more try.
- Each sandbox's examples/ also has diff_format.md, a reference of every diff.json field the checker reads (TASK.md asks for phases, rules and timeouts, which examples/diff.json does not show; the smoke-test generator could not find the phases format).
- The gate's self-check also fails when a compared output is X or Z (TASK.md bans behavior that depends on undefined values).
- Solvers see, besides SYSTEM and the prompt: Claude Code's one-line SDK identity before SYSTEM, the account email, and a short environment block (cwd, platform, date).
