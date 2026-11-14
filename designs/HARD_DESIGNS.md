# Hard designs (noel's experiment)

AI-generated designs from the gen_designs run (2026-11-10 to 2026-11-13) where Terra's final strict score was under 50%.
Only these two were kept. The other four generated designs from that run (gen_r1_opus, gen_r1_fable, gen_r2_opus,
gen_r3_fable) were removed from `designs/` and `tasks_gen/` on 2026-11-13. Their results and logs are still under
`results/gen/` and `experiments/gen_designs/`.

| Design | Made by | What it is | Terra strict | Opus strict | Fable strict | Tasks |
|---|---|---|---|---|---|---|
| [gen_r2_fable](gen_r2_fable/HARD.md) | Fable | SPI NOR flash controller, APB3 (`gen_spiflash`) | 34.4% | 98.4% | 100.0% | `tasks_gen/gen_r2_fable/` |
| [gen_r3_opus](gen_r3_opus/HARD.md) | Opus | 32-bit general-purpose timer (`gen_timer`) | 32.2% | 86.9% | 87.5% | `tasks_gen/gen_r3_opus/` |

Scores are % of 40 hidden bugs caught, strict mean over 8 suites per solver. All scores are unaudited: Terra's suites
had golden-design failures (5/8 and 4/8), so check them before relying on "hard". See each design's HARD.md.
