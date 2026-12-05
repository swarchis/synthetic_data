# hard_ab step 4: generation summary

- Written 2026-12-04T20:16:16-08:00 from `experiments/gen_designs/state.json`.
- Run `hard_ab` started 2026-12-04 14:44:07; plan-limit waits used 0; stopped: None.

| Seed | Arm | Product | Stage | Generator calls (min) | GATES retries | Lines | Caught | Pool | Survived | Hours to install |
|---|---|---|---|---|---|---|---|---|---|---|
| `gen_r8_opus` | A | spi_tgt | held | 46 | 0 | 827 | 173 | 110 | 14 | 1.1 |
| `gen_r8_fable` | A | spi_tgt | held | 62 | 0 | 1234 | 172 | 108 | 10 | 1.4 |
| `gen_r9_opus` | B | spi_tgt | held | 87 | 0 | 828 | 177 | 110 | 9 | 1.6 |
| `gen_r9_fable` | B | spi_tgt | held | 80 | 0 | 1091 | 175 | 110 | 9 | 1.7 |
| `gen_r10_opus` | A | lin | held | 120 timeout failed | 0 | 904 | 172 | 110 | 25 | 2.1 |
| `gen_r10_fable` | A | lin | held | 120 timeout failed | 0 | 1460 | 193 | 110 | 7 | 2.5 |
| `gen_r11_opus` | B | lin | held | 88 | 0 | 1225 | 133 | 110 | 11 | 1.7 |
| `gen_r11_fable` | B | lin | held | 120 timeout failed | 0 | 1390 | 182 | 110 | 13 | 2.4 |
| `gen_r12_opus` | A | wdt | held | 24 | 0 | 694 | 159 | 104 | 21 | 0.5 |
| `gen_r12_fable` | A | wdt | held | 45 | 0 | 896 | 163 | 103 | 10 | 0.9 |
| `gen_r13_opus` | B | wdt | held | 43 | 0 | 1075 | 166 | 102 | 5 | 1.2 |
| `gen_r13_fable` | B | wdt | held | 45 | 0 | 1138 | 176 | 104 | 3 | 0.8 |
| `gen_r14_opus` | A | timer | held | 23 | 0 | 896 | 176 | 108 | 7 | 0.6 |
| `gen_r14_fable` | A | timer | held | 88 | 0 | 881 | 174 | 107 | 6 | 2.2 |
| `gen_r15_opus` | B | timer | held | 33 | 0 | 917 | 176 | 104 | 2 | 0.6 |
| `gen_r15_fable` | B | timer | held | 45 | 0 | 1155 | 177 | 107 | 4 | 0.9 |

## Stages per arm

- Arm A, held: 8
- Arm B, held: 8
