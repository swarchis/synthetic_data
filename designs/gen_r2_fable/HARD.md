# HARD DESIGN

`gen_r2_fable` is one of two hard designs kept from the gen_designs run (2026-11-10 to 2026-11-13).
The other is `gen_r3_opus`. Index: `designs/HARD_DESIGNS.md`.

- What it is: SPI NOR flash controller with an APB3 interface (top module `gen_spiflash`, 1597 lines).
- Made by: Fable (claude-fable-5-2), round 2 brief, final version v3.
- Why it counts as hard: Terra's final test suites caught 34.4% of the 40 hidden bugs (strict mean over 8 suites), under the 50% cutoff.

Final strict / partial % of 40 hidden bugs caught (8 suites per solver):

| Solver | Strict | Partial | Suites failing on golden |
|---|---|---|---|
| Opus | 98.4 | 98.4 | 0/8 |
| Fable | 100.0 | 100.0 | 0/8 |
| Terra | 34.4 | 86.9 | 5/8 |

Caveat (unaudited): 5 of Terra's 8 suites had a check that failed on the golden design, which zeroes the strict score.
Terra's partial score is 86.9%, so some of the low strict score may come from spec errors or bad checks rather than missed bugs.
Audit those failures before treating this design as hard.

Tasks: `tasks_gen/gen_r2_fable/` (135 tasks). Results: `results/gen/final/gen_r2_fable/`. Full report: `experiments/gen_designs/REPORT.md`.
