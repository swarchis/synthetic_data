# Hard designs (noel's experiment)

AI-generated designs from the gen_designs run (2026-11-10 to 2026-11-13) where Terra's final strict score was under 50%.
Only these two were kept. The other four generated designs from that run (gen_r1_opus, gen_r1_fable, gen_r2_opus,
gen_r3_fable) were removed from `tasks_gen/`, but their folders are still in `designs/`. Their results and logs are
under `results/gen/` and `experiments/gen_designs/`.

## Design versions

Each kept design exists in two versions. The folders in `designs/` hold the Nov 14 version. Get the Nov 10 version from
its git tag, for example `git show designs-2026-11-10:designs/gen_r3_opus/gen_timer.v`.

| Git tag | Commit | What it is |
|---|---|---|
| `designs-2026-11-10` | `dfd6478` | The six designs as generated and scored in the Nov 10 run (committed by Swarchis) |
| `designs-2026-11-14-harder` | `c1bf5c9` | Noel's rewritten gen_r2_fable and gen_r3_opus (RTL and spec); the other four are unchanged |

| Design | Made by | What it is | Nov 10 version | Nov 14 version |
|---|---|---|---|---|
| [gen_r2_fable](gen_r2_fable/HARD.md) | Fable | SPI NOR flash controller, APB3 (`gen_spiflash`) | v2, 1336 lines | 1597 lines |
| [gen_r3_opus](gen_r3_opus/HARD.md) | Opus | 32-bit general-purpose timer (`gen_timer`) | v1, 810 lines | 1350 lines |

## Scores

Strict % of 40 hidden bugs caught, mean over 8 suites per solver. The Nov 10 version made Terra score under 50% (the
reason these two were kept). On the Nov 14 versions, Terra scores higher.

| Design | Version | Run | Terra | Opus | Fable |
|---|---|---|---|---|---|
| gen_r2_fable | Nov 10 | `results/gen/final/` | 34.4% | 98.4% | 100.0% |
| gen_r2_fable | Nov 14 | `results/gen/rerun_20261114/` | not run | 74.4% | 100.0% |
| gen_r2_fable | Nov 14 | `results/gen/rerun_20261115/` | 56.2% | 62.2% | 75.0% |
| gen_r3_opus | Nov 10 | `results/gen/final/` | 32.2% | 86.9% | 87.5% |
| gen_r3_opus | Nov 14 | `results/gen/rerun_20261114/` | not run | 87.5% | 75.0% |
| gen_r3_opus | Nov 14 | `results/gen/rerun_20261115/` | 76.9% | 87.5% | 100.0% |

All scores are unaudited: some suites in every run fail on the golden design, which zeroes their strict score. Opus's
62.2% on gen_r2_fable (rerun_20261115) includes 2 suites whose answers ran past one turn and were captured cut off (the
harness keeps only the last turn's text); without them it is 82.9%. See each design's HARD.md for partial scores.
