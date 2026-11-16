## nov15 numbers (stage: pre_fix)

### Per model, both designs pooled (95% bootstrap CI over suites)

| Model | Suites | Strict | 95% CI | Lenient (golden-passing suites) | 95% CI | Partial | Golden-fail rate | Cut-off rate | Cut-off lost |
|---|---|---|---|---|---|---|---|---|---|
| GPT-6.1 Terra | 16 | 32.5% | 19–45 | 52.0% (10 suites) | 48–56 | 41.9% | 6/16 | 0/16 | 0 |
| Claude Opus 5.5 | 16 | 32.7% | 16–49 | 65.4% (8 suites) | 60–71 | 69.7% | 8/16 | 1/16 | 0 |
| Claude Fable 5.2 | 16 | 82.6% | 69–92 | 88.1% (15 suites) | 82–94 | 85.6% | 1/16 | 0/16 | 0 |

### Catch rate per tier (golden-passing suites; share of that tier's bugs caught)

| Model | Design | Easy | Medium | Hard |
|---|---|---|---|---|
| GPT-6.1 Terra | gen_r2_fable | 100.0% | 65.4% | 9.5% |
| GPT-6.1 Terra | gen_r3_opus | 90.4% | 21.2% | 11.1% |
| GPT-6.1 Terra | both | 96.2% | 47.7% | 10.0% |
| Claude Opus 5.5 | gen_r2_fable | n/a | n/a | n/a |
| Claude Opus 5.5 | gen_r3_opus | 91.3% | 64.4% | 29.2% |
| Claude Opus 5.5 | both | 91.3% | 64.4% | 29.2% |
| Claude Fable 5.2 | gen_r2_fable | 100.0% | 100.0% | 97.3% |
| Claude Fable 5.2 | gen_r3_opus | 100.0% | 78.0% | 36.5% |
| Claude Fable 5.2 | both | 100.0% | 89.7% | 75.4% |

gen_r2_fable: bugs per tier {'easy': 13, 'medium': 13, 'hard': 14}
gen_r3_opus: bugs per tier {'easy': 13, 'medium': 13, 'hard': 9}

### Per design (hardest first by mean strict over models)

| Design | Model | Strict | 95% CI | Lenient | Partial | Fails golden | Cut off |
|---|---|---|---|---|---|---|---|
| gen_r2_fable | GPT-6.1 Terra | 42.8% | 22–58 | 57.1% | 42.8% | 2/8 | 0/8 |
| gen_r2_fable | Claude Opus 5.5 | 0.0% | 0–0 | n/a | 74.1% | 8/8 | 0/8 |
| gen_r2_fable | Claude Fable 5.2 | 99.1% | 98–100 | 99.1% | 99.1% | 0/8 | 0/8 |
| gen_r3_opus | GPT-6.1 Terra | 22.1% | 6–38 | 44.3% | 41.1% | 4/8 | 0/8 |
| gen_r3_opus | Claude Opus 5.5 | 65.4% | 60–71 | 65.4% | 65.4% | 0/8 | 1/8 |
| gen_r3_opus | Claude Fable 5.2 | 66.1% | 47–77 | 75.5% | 72.1% | 1/8 | 0/8 |

### Side by side: original designs vs nov15 (strict / lenient)

| Design | Model | Original final run | Original rerun 11-14 | Original rerun 11-15 | nov15 |
|---|---|---|---|---|---|
| gen_r2_fable | GPT-6.1 Terra | 34.4% / 91.7% | not run | 56.2% / 90.0% | 42.8% / 57.1% |
| gen_r2_fable | Claude Opus 5.5 | 98.4% / 98.4% | 74.4% / 99.2% | 62.2% / 99.5% | 0.0% / n/a |
| gen_r2_fable | Claude Fable 5.2 | 100.0% / 100.0% | 100.0% / 100.0% | 75.0% / 100.0% | 99.1% / 99.1% |
| gen_r3_opus | GPT-6.1 Terra | 32.2% / 85.8% | not run | 76.9% / 87.9% | 22.1% / 44.3% |
| gen_r3_opus | Claude Opus 5.5 | 86.9% / 99.3% | 87.5% / 100.0% | 87.5% / 100.0% | 65.4% / 65.4% |
| gen_r3_opus | Claude Fable 5.2 | 87.5% / 100.0% | 75.0% / 100.0% | 100.0% / 100.0% | 66.1% / 75.5% |

Pooled per model (both designs):

| Model | Original (all original runs pooled) strict | 95% CI | nov15 strict | 95% CI |
|---|---|---|---|---|
| GPT-6.1 Terra | 49.9% (32 suites) | 34–65 | 32.5% | 19–45 |
| Claude Opus 5.5 | 82.8% (48 suites) | 72–93 | 32.7% | 16–49 |
| Claude Fable 5.2 | 89.6% (48 suites) | 81–98 | 82.6% | 69–92 |
