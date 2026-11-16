# HARD DESIGN

`gen_r2_fable` is one of two hard designs kept from the gen_designs run (2026-11-10 to 2026-11-13).
The other is `gen_r3_opus`. Index: `designs/HARD_DESIGNS.md`.

- What it is: SPI NOR flash controller with an APB3 interface (top module `gen_spiflash`).
- Made by: Fable (claude-fable-5-2), round 2 brief.
- Why it counts as hard: on the Nov 10 version, Terra's final test suites caught 34.4% of the 40 hidden bugs (strict mean over 8 suites), under the 50% cutoff.

## Versions

| Version | Git tag | RTL |
|---|---|---|
| Nov 10 (generated, v2) | `designs-2026-11-10` | 1336 lines |
| Nov 14 (Noel's rewrite, in this folder) | `designs-2026-11-14-harder` | 1597 lines |

## Scores

Strict / partial % of 40 hidden bugs caught, 8 suites per solver, with suites failing on golden.

| Version | Run | Opus | Fable | Terra |
|---|---|---|---|---|
| Nov 10 | `results/gen/final/gen_r2_fable/` | 98.4 / 98.4, 0/8 | 100.0 / 100.0, 0/8 | 34.4 / 86.9, 5/8 |
| Nov 14 | `results/gen/rerun_20261114/gen_r2_fable/` | 74.4 / 97.8, 2/8 | 100.0 / 100.0, 0/8 | not run |
| Nov 14 | `results/gen/rerun_20261115/gen_r2_fable/` | 62.2 / 74.4, 1/8 | 75.0 / 100.0, 2/8 | 56.2 / 76.9, 3/8 |

Caveats (unaudited): a check that fails on the golden design zeroes a suite's strict score, so some of each low strict
score may come from spec errors or bad checks rather than missed bugs. In rerun_20261115, 2 of Opus's 8 suites were
rejected because the answer ran past one turn and only the last part was captured; without them Opus scores 82.9%.

Tasks: `tasks_gen/gen_r2_fable/` (135 tasks, built from the Nov 14 version). Full report on the Nov 10 run: `experiments/gen_designs/REPORT.md`.
