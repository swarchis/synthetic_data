# hard_ab GATE 3: bug sets (step 6)

From `experiments/hard_ab/gate3_report.py` over `results/hard_ab/step6/`. Tiers by kill_runs of 200 runs: easy 21 or more, medium 2 to 20, hard 0 or 1. Quotas 13 easy, 13 medium, 14 hard; a short tier is not filled from another.

## Per design

| Design | Arm | Product | Candidates | Queue easy/med/hard | Hard kill_runs 0 | Screened | Equivalent | Audited (kept) easy/med/hard | Certificates passed/tried med/hard | Kept easy/med/hard |
|---|---|---|---|---|---|---|---|---|---|---|
| gen_r10_opus | A | LIN responder | - | -/-/- | - | - | - | - | - | - |
| gen_r11_opus | B | LIN responder | - | -/-/- | - | - | - | - | - | - |
| gen_r12_fable | A | windowed watchdog | 95 | 78/2/6 | 6 | 6 | 6 | - | - | - |
| gen_r13_fable | B | windowed watchdog | 90 | 66/5/5 | 4 | 4 | 0 | - | - | - |
| gen_r12_opus | A | windowed watchdog | 98 | 64/2/12 | 12 | 12 | 6 | - | - | - |
| gen_r13_opus | B | windowed watchdog | 164 | 146/1/11 | 11 | 11 | 6 | - | - | - |
| gen_r10_fable | A | LIN responder | - | -/-/- | - | - | - | - | - | - |
| gen_r11_fable | B | LIN responder | - | -/-/- | - | - | - | - | - | - |
| gen_r8_fable | A | SPI target | - | -/-/- | - | - | - | - | - | - |
| gen_r9_fable | B | SPI target | - | -/-/- | - | - | - | - | - | - |
| gen_r14_opus | A | general-purpose timer | - | -/-/- | - | - | - | - | - | - |
| gen_r15_opus | B | general-purpose timer | - | -/-/- | - | - | - | - | - | - |
| gen_r8_opus | A | SPI target | - | -/-/- | - | - | - | - | - | - |
| gen_r9_opus | B | SPI target | - | -/-/- | - | - | - | - | - | - |
| gen_r14_fable | A | general-purpose timer | - | -/-/- | - | - | - | - | - | - |
| gen_r15_fable | B | general-purpose timer | - | -/-/- | - | - | - | - | - | - |

## By arm

| Arm | Designs done | Candidates | Queue easy/med/hard | Kept easy/med/hard | Designs with a full tiered set (40) |
|---|---|---|---|---|---|
| A | 0 of 8 | 193 | 142/4/18 | 0/0/0 | 0 |
| B | 0 of 8 | 254 | 212/6/16 | 0/0/0 | 0 |

## Current set by tier (same kill-rate procedure)

| Design | Arm | easy | medium | hard | not measured |
|---|---|---|---|---|---|
| gen_r10_opus | A | - | - | - | - |
| gen_r11_opus | B | - | - | - | - |
| gen_r12_fable | A | - | - | - | - |
| gen_r13_fable | B | - | - | - | - |
| gen_r12_opus | A | - | - | - | - |
| gen_r13_opus | B | - | - | - | - |
| gen_r10_fable | A | - | - | - | - |
| gen_r11_fable | B | - | - | - | - |
| gen_r8_fable | A | - | - | - | - |
| gen_r9_fable | B | - | - | - | - |
| gen_r14_opus | A | - | - | - | - |
| gen_r15_opus | B | - | - | - | - |
| gen_r8_opus | A | - | - | - | - |
| gen_r9_opus | B | - | - | - | - |
| gen_r14_fable | A | - | - | - | - |
| gen_r15_fable | B | - | - | - | - |

## Spend so far (guard dollars, 2x list)

- Certifier dry run (GATE 1): $1.3385.
- Step 6 certificates: $0.0000 of the $7.28 certificate allocation (shared with step 7's cross-family survivor certificates; DEVIATIONS entry 9).
- Total: $1.3385 of the $30 cap. Step 7's Terra suites and step 8 have $21.38 set aside.

