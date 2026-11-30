# Timing-closure suite: steps 1 and 2, GATE 1

Suite location: `suites/timing/` (new; no better place existed in the repo). Everything below ran offline
(`--network none`) in the pinned image on this Mac (linux-arm64). Reference numbers for calibration (step 7)
still need the linux-x64 build of the same suite date.

## Step 1: pinned image `rtl-env-eda`

Built by `suites/timing/image/build.sh` with `docker build --network none` from the local `rtl-env` base plus one
vendored OSS CAD Suite tarball, checked against GitHub's published sha256 inside the build.

| Item | Value |
|---|---|
| Image id | sha256:598dff328e8fd7b6ca7331781ae85a6584ab261bec88461af8238a2645a0dbf2 (arm64) |
| Image size | 5,799,576,385 bytes as Docker reports it (base rtl-env reports 1.34 GB); the added layers are the extracted suite (2.42 GB) and the copied tarball (0.69 GB) |
| Base | rtl-env sha256:6e90ca777452b170bf9d54299e4ca78f6d8b66bfc8e60422de55695abd350bbe |
| OSS CAD Suite | 2026-10-21, linux-arm64, sha256 f550d9c71988f474ba4e420677c39955255e6929db02d887aea40c5614c6e51b (x64: dde9f1700dece195a98a9b15845a4f4043b2aab1dacf9be498bbad0c3be1f247, not downloaded yet) |
| Yosys | 0.70+186 (git sha1 3718f7f13) |
| nextpnr-ice40 / -ecp5 | 0.11.1-77-g6b438a1c |
| Icarus / Verilator / Python / cocotb | 12.0 / 5.020 / 3.12.3 / 2.1.0 (all from the base image, unchanged) |

`/opt/tool_versions.txt` in the image holds these lines. The tarball layer (0.69 GB) could be dropped by
bind-mounting vendor/ in the RUN step instead of COPY; not done, because it changes the image digest the gate
numbers were measured with.

### Smoke test of the report's suite-1 sketch on gen_r4_opus (CAN)

| Sketch step | Result | Correction |
|---|---|---|
| 0. Hostile scan `grep -nE 'lint_off\|translate_off\|synthesis\|...\|`include'` | Ran. No hits on CAN, but the same regex hits 5 golden designs (gen_r3_opus `lint_off`; oc_ac97, oc_aes "synthesis" in comments; oc_fpu `translate_off`; oc_i2c `` `include ``) | Flag only constructs not present in the golden (diff against golden), to build in step 4 |
| 1. `yosys ... read_verilog -noautowire grader/io_wrap.v agent/*.v; hierarchy -check -top io_wrap; synth_ice40 -top io_wrap -json g.json; select -assert-none t:SB_PLL40*; tee -q -o stat.json stat -json` | Ran as written. `t:SB_PLL40*` matches SB_PLL40_CORE, _PAD, _2_PAD, _2F_CORE, _2F_PAD. stat keys: `design.num_cells_by_type.{SB_LUT4, SB_DFF*, SB_CARRY}` | Yosys output depends on input file paths (agent/ gave 3194 LUTs, rtl/ gave 3168 for the same file), so the grader copies files to fixed paths `rtl/<name>.v` |
| 2. `check_clocks.py g.json PCLK` | Ran (written for this step): 1740 flops on PCLK | Also bans SB_GB, oscillators, negative-edge flops; checks RAM clocks |
| 3. `nextpnr-ice40 --hx8k --package ct256 --json g.json --pcf grader/io_wrap.pcf --pre-pack grader/clocks.py --seed S --placer heap --router router1 --timing-allow-fail --report r_S.json -q -l pnr_S.log` | Ran as written; `--package ct256` accepted. 7 s per seed for 4,595 LCs (the report estimated 32 to 34 s) | None |
| 4. `score_fmax.py r_*.json` reading `fmax.<clk>.achieved` | Works | The clock key is the packed net `PCLK$SB_IO_IN_$glb_clk`, not `PCLK`; the scorer takes the single domain and fails if there is more than one |

## Step 2: fit check (HX8K ct256, 206 user IOs, 7,680 LCs; 100 MHz constraint; 3 seeds)

The IO ring (`grader/make_io_wrap.py`, generated per design from the golden interface) registers every DUT
input and output on PCLK; the PCF puts PCLK on global-buffer pin C8 and every other port bit on a fixed pin.

| Design | LUT4 | FF | CARRY | LC used | Fmax seeds 1-3 (MHz) | io_wrap | synth | clock check | PnR per seed |
|---|---|---|---|---|---|---|---|---|---|
| gen_r4_opus CAN | 3168 | 1740 | 206 | 4571 (59.5%) | 58.50 to 60.13 | 0.45 s | 2.76 s | 0.03 s | 7.4 to 7.6 s |
| gen_r2_opus SPI flash | 973 | 617 | 122 | 1305 (17.0%) | 70.67 to 72.06 | 0.42 s | 0.98 s | 0.02 s | 1.3 s |
| gen_r3_opus timer | 1457 | 722 | 344 | 2074 (27.0%) | 43.49 to 49.08 | 0.38 s | 1.24 s | 0.02 s | 3.0 to 3.5 s |

All three fit; ECP5 is not needed. gen_r3_opus is the teammate's Nov 14 version now in the folder.

## GATE 1

Verdict: **PASS** on the rule as written (20 seeds), for all three designs and both timer breaks. The timer is the
weak spot: its seed noise is wide, and at 100 seeds the stricter gap-larger-than-spread reading no longer holds for
it, although the distributions still do not overlap and the planned hidden-seed score keeps a clear target window.

### (a) Determinism

Same seed, 3 runs: report JSON byte-identical, raw (no path normalization needed), seeds 1 and 7, golden and broken,
all designs and both timer breaks. Also identical across separate runs at different times and parallel load
(golden seeds 1 and 7 from the 20-seed run equal the determinism run's). Synthesized netlists are identical
across separate synthesis runs as long as the input file paths are the same (the grader copies files to fixed
paths for this reason).

### (b) Golden over 20 seeds (100 MHz constraint)

| Design | Median | Min | Max | Spread (max-min)/median | PnR per seed (8 parallel) |
|---|---|---|---|---|---|
| gen_r4_opus CAN | 58.97 | 57.63 | 60.16 | 4.29% | 9.4 to 15.5 s |
| gen_r2_opus SPI flash | 71.61 | 68.40 | 76.05 | 10.68% | 1.7 to 3.6 s |
| gen_r3_opus timer | 47.44 | 42.87 | 49.37 | 13.69% | 5.0 to 6.4 s |

### (c) Hand-broken, one realistic injected path per design

Breaks were made by agents (one per design, plus backups for the slow CAN and timer), then checked here:
diffcheck against the golden (all runs, default stimulus) and again with 4x the runs and a new salt; 20 seeds;
same-seed determinism; where the worst path runs. Files: `runs/gate1/<design>/broken_final*/`.

| Break | Idiom | Diff | diffcheck | 4x stress |
|---|---|---|---|---|
| CAN (can_btl) | per-quantum prescaler replaced by a bit-relative cycle counter; quantum end found every cycle as (qi+1)*(brp+1) == cyc+1, with TSEG1 length recomputed from BTR | +28 -16 | 6/6 | 24 runs pass |
| SPI (spf_engine) | deselect and poll-interval down-counters replaced by one CS-high up-counter compared every cycle with max((CSD+1)*(DIV+1), INTERVAL) | +18 -15 | 8/8 | 32 runs pass |
| Timer A (gtm_timebase) | prescaler terminal count taken from the incremented value; tick-gated 33-bit next-count adds with the limit compares on them; repetition counter borrow | +19 -12 | 6/6 | 24 runs pass |
| Timer B (gtm_timebase) | same family, deeper: cen&ckp into the prescaler adder, one shared up/down 33-bit adder feeding the limit compares | +20 -11 | 6/6 | 24 runs pass |

Two agent-added `(* keep *)` attributes (SPI registers, timer B wires) were removed before measuring; behavior is
from simulation only (no formal equivalence), and three breaks rely on reachable-state invariants (for example
the prescaler count never exceeds the active prescaler, BTR is constant while the CAN controller runs).

| Break | Broken median [min, max] | Golden min | Gap | Seed spread | Gap > spread | Broken/golden median | Worst path through changed logic |
|---|---|---|---|---|---|---|---|
| CAN | 39.76 [37.14, 41.16] | 57.63 | 16.47 MHz (27.9%) | 4.02 MHz (6.8%) | yes | 0.67 | 20/20 |
| SPI | 44.82 [42.19, 46.91] | 68.40 | 21.49 MHz (30.0%) | 7.65 MHz (10.7%) | yes | 0.63 | 19/20 |
| Timer A | 33.59 [31.43, 35.26] | 42.87 | 7.62 MHz (16.1%) | 6.50 MHz (13.7%) | yes, thin | 0.71 | 20/20 |
| Timer B | 30.15 [28.94, 31.25] | 42.87 | 11.63 MHz (24.5%) | 6.50 MHz (13.7%) | yes | 0.64 | 20/20 |

Gap = golden min minus broken max; seed spread = the larger of the two max-min ranges; percentages are of the
golden median.

Where the worst path runs. Cell names do not show it (Yosys renames almost every cell after a top-level net, so
an `inj_` name rarely survives), so `experiments/gate1.py` maps each seed's critical path to RTL source lines:
the start and end flops' `src` attributes, and the `src` of every routed net and its aliases, compared with the
lines the break changed.
- SPI: 19 of 20 seeds start in the r_div/r_csd capture registers (the product's operands), and 82% of the path
  delay (median) lies between the first and last changed-line net: product, max, 16-bit compare, cs_fall fan-out.
  Seed 3 starts at an APB address register and has no net traceable to the changed lines (its end flop carries
  only a techmap source), so it is not counted.
- CAN: no seed starts at an APB register. 19 of 20 start at the BTR register block (the multiply's operands;
  the other at the bit-timing state registers in can_btl), pass
  the changed t1len/qi nets, then about 13 ns of adder, multiplier and compare carry logic whose nets carry
  Yosys techmap sources instead of RTL lines (so the share measure, 11%, undercounts here), then the tick fan-out
  into the frame logic. The path is 25 ns long; the golden's longest path at its slowest seed is 17.4 ns.
- Timer A and B: every path crosses the injected carry chains, but 13 (A) and 12 (B) of 20 seeds start at an APB
  input register (APB write decode feeds step, then the injected chain, then the update-event fan-out); the rest
  start at the capture input filter registers (gtm_infilt). The break
  lengthens the existing worst path rather than creating a separate one: 43% (A) and 51% (B) of the delay lies in
  the injected stretch.

### Beyond the rule: 100 seeds and the hidden-seed score

Seeds 1 to 100 for golden and broken (80 more than the rule asks), to see the tails the hidden seeds will hit.

| Design | Golden 100 seeds [min, median, max] | Broken 100 seeds [min, median, max] | Overlap | Gap vs range |
|---|---|---|---|---|
| CAN | [55.89, 59.00, 62.39] | [36.19, 39.65, 42.41] | no | 13.48 > 6.50 |
| SPI | [67.85, 71.48, 76.90] | [42.17, 44.51, 47.54] | no | 20.31 > 9.05 |
| Timer A | [40.69, 46.94, 52.86] | [30.55, 33.15, 35.83] | no | 4.86 < 12.17 |
| Timer B | [40.69, 46.94, 52.86] | [28.45, 29.95, 31.49] | no | 9.20 < 12.17 |

The timer's golden range grows to 26% of its median over 100 seeds, so a rule built on min and max does not
hold there. The planned score uses the median of K hidden seeds plus a worst-seed floor (pass if median >= T and
worst >= (1 - m) T), which is far less sensitive to tails. `experiments/seed_sets.py` finds, per design, the
targets at which golden passes at least 95% of random K-seed sets and the broken design's best K seeds still fail:

| Design | K = 5, m = 0.05 | K = 5, m = 0.10 | K = 5, m = 0.15 |
|---|---|---|---|
| CAN | 41.13 < T <= 57.89 (16.76 MHz) | same | same |
| SPI | 46.86 < T <= 69.63 (22.77 MHz) | same | same |
| Timer A | 35.21 < T <= 42.83 (7.63 MHz) | 35.21 < T <= 44.52 (9.32 MHz) | same as 0.10 |
| Timer B | 31.28 < T <= 43.11 (11.83 MHz) | 31.28 < T <= 44.52 (13.24 MHz) | same as 0.10 |

K = 3 and K = 7 give windows within about 1 MHz of these (`runs/gate1/seed_sets.txt`). The broken side is
taken at its best K of 100 seeds, which is conservative.

So the suite is viable on these three designs, with two cautions for calibration (step 7): the timer's window is
7.6 to 9.3 MHz with break A and 11.8 to 13.2 MHz with break B, so timer tasks need deep breaks and a carefully
placed target; and a fix that only partly undoes a timer break could land inside that window.

### Notes

- PnR times above for golden are from runs with nothing else on the machine. The broken runs shared the CPUs
  with other jobs (CAN broken took 20 to 47 s per seed), so their times are not reference numbers. Fmax does not
  depend on load (same-seed reports are byte-identical across runs).
- All numbers are linux-arm64 on this Mac. Calibration targets need the same runs on linux-x64.
- The 4x stress check is scripts/diffcheck.py with a copy of the design's diff.json where `runs` is multiplied
  by 4 and `"salt": "gate1-stress"` is added (new stimulus; diffcheck passes the salt to diff_test.py).
- Scripts: `experiments/gate1.py` (table, determinism, path locator: `--where <run> <broken.v> <golden.v>`),
  `experiments/gate1_broken.sh` (diffcheck, 20 seeds, determinism for one break),
  `experiments/seed_sets.py` (hidden-seed windows). Results: `runs/gate1/gate1.json`, `gate1_table.txt`,
  `seed_sets.json`, `seed_sets.txt`, per-run `summary.json`.
