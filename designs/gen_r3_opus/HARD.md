# HARD DESIGN

`gen_r3_opus` is one of two hard designs kept from the gen_designs run (2026-11-10 to 2026-11-13).
The other is `gen_r2_fable`. Index: `designs/HARD_DESIGNS.md`.

- What it is: 32-bit general-purpose timer with prescaler, up/down and center-aligned counting, repetition counter, one-pulse mode, slave mode controller, capture input and PWM output (top module `gen_timer`, 1350 lines).
- Made by: Opus (claude-opus-5-5), round 3 brief, final version v4.
- Why it counts as hard: Terra's final test suites caught 32.2% of the 40 hidden bugs (strict mean over 8 suites), under the 50% cutoff.

Final strict / partial % of 40 hidden bugs caught (8 suites per solver):

| Solver | Strict | Partial | Suites failing on golden |
|---|---|---|---|
| Opus | 86.9 | 99.4 | 1/8 |
| Fable | 87.5 | 100.0 | 1/8 |
| Terra | 32.2 | 69.4 | 4/8 |

Caveat (unaudited): 4 of Terra's 8 suites had a check that failed on the golden design, which zeroes the strict score.
Some of the low strict score may come from spec errors or bad checks rather than missed bugs.
Audit those failures before treating this design as hard.

Tasks: `tasks_gen/gen_r3_opus/` (135 tasks). Results: `results/gen/final/gen_r3_opus/`. Full report: `experiments/gen_designs/REPORT.md`.
