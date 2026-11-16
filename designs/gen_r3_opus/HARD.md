# HARD DESIGN

`gen_r3_opus` is one of two hard designs kept from the gen_designs run (2026-11-10 to 2026-11-13).
The other is `gen_r2_fable`. Index: `designs/HARD_DESIGNS.md`.

- What it is: 32-bit general-purpose timer with prescaler, up/down and center-aligned counting, repetition counter, one-pulse mode, slave mode controller, capture input and PWM output (top module `gen_timer`). The Nov 14 version adds encoder modes, complementary outputs with dead time, a break input and commutation events.
- Made by: Opus (claude-opus-5-5), round 3 brief.
- Why it counts as hard: on the Nov 10 version, Terra's final test suites caught 32.2% of the 40 hidden bugs (strict mean over 8 suites), under the 50% cutoff.

## Versions

| Version | Git tag | RTL |
|---|---|---|
| Nov 10 (generated, v1) | `designs-2026-11-10` | 810 lines |
| Nov 14 (Noel's rewrite, in this folder) | `designs-2026-11-14-harder` | 1350 lines |

## Scores

Strict / partial % of 40 hidden bugs caught, 8 suites per solver, with suites failing on golden.

| Version | Run | Opus | Fable | Terra |
|---|---|---|---|---|
| Nov 10 | `results/gen/final/gen_r3_opus/` | 86.9 / 99.4, 1/8 | 87.5 / 100.0, 1/8 | 32.2 / 69.4, 4/8 |
| Nov 14 | `results/gen/rerun_20261114/gen_r3_opus/` | 87.5 / 99.1, 1/8 | 75.0 / 100.0, 2/8 | not run |
| Nov 14 | `results/gen/rerun_20261115/gen_r3_opus/` | 87.5 / 100.0, 1/8 | 100.0 / 100.0, 0/8 | 76.9 / 86.2, 1/8 |

Caveat (unaudited): a check that fails on the golden design zeroes a suite's strict score, so some of each low strict
score may come from spec errors or bad checks rather than missed bugs.

Tasks: `tasks_gen/gen_r3_opus/` (135 tasks, built from the Nov 14 version). Full report on the Nov 10 run: `experiments/gen_designs/REPORT.md`.
