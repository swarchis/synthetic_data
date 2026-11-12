# Practice / held-out split (proposed, not yet confirmed)

Machine-readable version: `split.json` (also records where each design's tasks live: `tasks/` or
`tasks_gen/<design>/`).

**Rule: split by design, never by task.** Every task of a design shares one golden file, so a design is entirely
practice (the customer gets everything: spec, RTL, our tests, all task files) or entirely held-out (the customer
gets only the spec and the module header, inside a suite request).

All 28 designs in `designs/` are covered exactly once (checked by script): 15 practice, 13 held-out.

## Scores behind the split

Strict = share of the design's hidden buggy versions a suite catches (40 per design, except counter 8 and
priority_encoder 30), 0 if any check fails on the correct design; mean over suites (number of suites in brackets). Terra = GPT-6.1 Terra, Luna = GPT-6 Luna, from
`results/reported_runs.json` (13 suites per model per design) unless noted.

### Practice (15)

| Design | What it is | Source | Terra | Luna |
|---|---|---|---|---|
| alu | small, combinational | in-house | no run | 33.3% (3)* |
| counter | small | in-house | no run | 66.7% (3)* |
| edge_detector | small | in-house | no run | 100.0% (3)* |
| fifo | small | in-house | no run | 66.7% (3)* |
| priority_encoder | small, combinational | in-house | no run | 100.0% (3)* |
| pwm | small | in-house | no run | 100.0% (3)* |
| rr_arbiter | small | in-house | no run | 100.0% (3)* |
| shift_reg | small | in-house | no run | 66.7% (3)* |
| traffic_light | small | in-house | no run | 66.7% (3)* |
| uart_tx | small | in-house | no run | 99.2% (3)* |
| ef_gpio8 | GPIO block, APB | Efabless (Apache-2.0) | 100.0% (13) | 23.7% (13) |
| oc_spi | SPI master, Wishbone | OpenCores | 100.0% (13) | 6.9% (13) |
| oc_aes | AES-128 core | OpenCores + in-house top | 84.6% (13) | 46.2% (13) |
| ef_i2s | I2S receiver, APB | Efabless (Apache-2.0) | 92.7% (13) | 14.6% (13) |
| oc_sasc | serial port + loopback top | OpenCores + in-house top | 91.0% (13) | 60.6% (13) |

\* Small designs: the only suite-mode runs are Luna's from 5 November (3 suites each, the previous prompt
revision). There is no Terra suite run on them.

Realistic practice designs, mean strict: Terra 93.7%, Luna 30.4%.

### Held-out (13)

| Design | What it is | Source | Terra | Luna | Other |
|---|---|---|---|---|---|
| ef_uart | UART, APB | Efabless (Apache-2.0) | 12.1% (13) | 11.5% (13) | Astra 70.0% (5) |
| oc_i2c | I2C master + target, Wishbone | OpenCores + in-house target/top | 40.0% (13) | 15.8% (13) | Astra 53.5% (5) |
| oc_ac97 | AC'97 controller, two clocks | OpenCores | 11.5% (13) | 1.9% (13) | Astra 0.0% (3) |
| apb_intc | interrupt controller, APB | in-house | 91.7% (13) | 0.0% (13) | |
| ef_tmr32 | timer / PWM, APB | Efabless (Apache-2.0) | 77.7% (13) | 5.0% (13) | |
| oc_fpu | single-precision FPU | OpenCores | 86.5% (13) | 0.0% (13) | |
| ef_psram | PSRAM controller, AHB-Lite | Efabless (Apache-2.0) | 75.6% (13) | 27.7% (13) | |
| gen_r1_fable | UART, APB | AI-written (Fable 5.2) | 22.2% (8) | no run | Opus 99.7% (8), Fable 100.0% (8) |
| gen_r1_opus | UART, APB | AI-written (Opus 5.5) | 84.1% (8) | no run | Opus 35.6% (8), Fable 36.2% (8) |
| gen_r2_fable | SPI flash controller | AI-written (Fable 5.2) | 61.3% (8) | no run | Opus 87.5% (8), Fable 87.5% (8) |
| gen_r2_opus | SPI flash controller | AI-written (Opus 5.5) | 57.5% (8) | no run | Opus 60.6% (8), Fable 60.3% (8) |
| gen_r3_fable | timer | AI-written (Fable 5.2) | 9.1% (8) | no run | Opus 86.9% (8), Fable 100.0% (8) |
| gen_r3_opus | timer | AI-written (Opus 5.5) | 87.2% (8) | no run | Opus 99.7% (8), Fable 87.5% (8) |

Astra = GPT-6 Astra (`results/testgen_openai-gpt-6-astra_20261106-0708`, `..._20261107-0852`). AI-written
designs: `results/gen/final/<design>/{terra,opus,fable}/` (8 suites each; every failing check audited as a
solver error, `experiments/gen_designs/AUDIT.md`).

Realistic held-out designs, mean strict: Terra 56.4%, Luna 8.8%. AI-written: Terra 53.6%.

Baselines were made with the instructions and specs current at the time. The Terra and Luna runs for ef_uart,
apb_intc and ef_tmr32 used the previous prompt revision (ts1: the same task, a shorter list of allowed names). The
oc_i2c runs predate two spec corrections (PRER of at least 3 with stretching, and the SCL-rate sentence), and the
apb_intc and ef_tmr32 specs were corrected after their runs (2026-11-07). The ef_psram runs probably used an older
test skeleton. None of this was rerun; scripts/report.py marks the older-prompt baselines with *.

## Why this split works

- Practice gets the designs strong models already handle (Terra 85 to 100%) plus the small ones. That is enough
  for ChipNexus to learn our harness: the rules, the static check, cocotb 2.1 on Icarus, our APB and Wishbone
  conventions, and how strict and partial scores behave.
- Held-out keeps every design where strong models still fail (UART, AC'97 and I2C at 12 to 40% for Terra), the
  medium ones (76 to 92%), and the 6 AI-written designs no outside model has seen.

## Needs your decision

0. **Is the GitHub repository private?** Every held-out design's RTL and hidden checks are committed and pushed to
   github.com/swarchis/synthetic_data, including apb_intc and the six AI-written designs (the "private" ones
   below). A note from 2026-11-09 says the repository was public then, with a recommendation to make it private.
   I could not check its current visibility from here. If it is still public, the whole held-out set is public.
1. **Six held-out designs have public originals.** ef_uart, ef_tmr32 and ef_psram come from Efabless GitHub
   repositories; oc_i2c, oc_ac97 and oc_fpu from OpenCores (mirrored on GitHub). Our copies keep the original
   logic (oc_i2c adds our own target and top module). An agent with web access could fetch that RTL, simulate it,
   and tune its suite to the real behavior instead of the spec. Options: ask ChipNexus to run NEX without internet
   access for the pilot, and/or report the 7 private held-out designs (apb_intc and the 6 AI-written ones)
   separately as the clean measure. Their specs also name the public origin (for example "based on Efabless's
   open-source EF_UART IP"). Since 2026-11-12 every request's INSTRUCTIONS.md says to work from the folder's files
   only and not to look for any implementation online; ChipNexus should still confirm how NEX runs.
2. **Practice shares conventions with held-out.** The APB peripherals (ef_gpio8, ef_i2s) use the same bus
   conventions as ef_uart, ef_tmr32 and apb_intc, and oc_sasc is a serial port like ef_uart. That is what practice
   is for, but it means held-out scores are "after tuning on similar chips". Worth saying in the pilot report.
3. **Held-out ef_uart and ef_tmr32 share library code with practice designs.** Their Efabless utility modules
   (ef_util_sync, ef_util_fifo, ef_util_ped, ef_util_gating_cell) ship verbatim in the practice designs ef_gpio8
   and ef_i2s. Of the 40 hidden bugs, 9 (ef_uart) and 13 (ef_tmr32) are in those modules, and 4 and 7 of them are
   the exact same edits as buggy versions in the practice package (counted by script against the reported runs'
   hidden-bug lists, using only the modules that are identical in both designs).
   Options: score these two designs only on bugs outside the shared modules (the baselines can be rescored from
   their stored lists without new runs), move ef_gpio8 and ef_i2s to held-out, or accept and say so.
4. **gen_r3_fable is unusual.** Its RTL holds a hidden second implementation that turns outputs to X wherever
   the two disagree, and 16 of its 40 hidden bugs are only in that second copy, so they show only as X outputs.
   Decide whether it belongs in the pilot.
5. **Optional extra held-out tasks:** the 18 single-area tasks in `tasks_variants/` (6 feature areas each of
   ef_uart, oc_i2c, oc_ac97) are on held-out designs, so they could be added to the pilot without any leak.
6. **Thin practice baselines:** the small designs have no Terra suite runs (Luna only, 3 suites each, older
   prompt). That matters only if the practice report needs baselines.
