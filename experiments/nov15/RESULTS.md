# nov15 results

The two hard designs got harder copies, and hidden bugs were rebuilt by kill-rate tier: SPI flash `gen_r2_fable` and timer `gen_r3_opus`. Three models each wrote 8 spec-only test suites per design. Same prompt, mode and grading for all three; grading ran with no network.

- **Designs:** `designs_nov15/<seed>/`
- **Bugs:** `experiments/nov15/bugs/<seed>/`. Frozen before any model call (`FROZEN.md`, hashes re-verified after grading).
- **Analysis plan:** `PREREG.md`
- **Raw numbers:** `numbers.md` (final) and `numbers_prefix.md` (pre-fix, identical)

## Headline

| Model | Strict (95% CI) | Lenient: catch rate on golden-passing suites (95% CI) | Partial | Suites failing golden | Cut off |
|---|---|---|---|---|---|
| GPT-6.1 Terra | **32.5%** (19–45) | 52.0% (48–56), 10 suites | 41.9% | 6/16 | 0/16 |
| Claude Opus 5.5 | **32.7%** (16–49) | 65.4% (60–71), 8 suites | 69.7% | 8/16 | 1/16, none lost |
| Claude Fable 5.2 | **82.6%** (69–92) | 88.1% (82–94), 15 suites | 85.6% | 1/16 | 0/16 |

- **Strict:** a suite scores 0 if any test fails on golden.
- **Lenient:** only suites that pass golden.
- **Partial:** tests that fail on golden are dropped.
- **CIs:** bootstrap over suites, 10,000 resamples, seed 0.

## Per tier (golden-passing suites, share of that tier's bugs caught)

| Model | Design | Easy | Medium | Hard |
|---|---|---|---|---|
| Terra | SPI flash | 100% | 65% | 10% |
| Terra | timer | 90% | 21% | 11% |
| Opus | SPI flash | n/a (0 suites pass golden) | n/a | n/a |
| Opus | timer | 91% | 64% | 29% |
| Fable | SPI flash | 100% | 100% | 97% |
| Fable | timer | 100% | 78% | 37% |

Bugs per tier: SPI flash 13/13/14; timer 13/13/9. The timer's hard pool ran out: 67 of 76 hard candidates are equivalent at the ports.

The tiers separate as intended. For every model, catch rate falls monotonically from easy to hard. The one exception is Fable on SPI flash, which catches almost everything.

## Per design (hardest first)

| Design | Model | Strict | 95% CI | Lenient | Partial | Fail golden |
|---|---|---|---|---|---|---|
| timer (gen_r3_opus) | Terra | 22.1% | 6–38 | 44.3% | 41.1% | 4/8 |
| | Opus | 65.4% | 60–71 | 65.4% | 65.4% | 0/8 |
| | Fable | 66.1% | 47–77 | 75.5% | 72.1% | 1/8 |
| SPI flash (gen_r2_fable) | Terra | 42.8% | 22–58 | 57.1% | 42.8% | 2/8 |
| | Opus | 0.0% | 0–0 | n/a | 74.1% | 8/8 |
| | Fable | 99.1% | 98–100 | 99.1% | 99.1% | 0/8 |

The order is by mean strict score. The timer is harder on lenient and partial for every model.

## Side by side with the original designs (strict / lenient)

| Design | Model | Orig. final | Orig. rerun 11-14 | Orig. rerun 11-15 | **nov15** |
|---|---|---|---|---|---|
| SPI flash | Terra | 34.4 / 91.7 | not run | 56.2 / 90.0 | **42.8 / 57.1** |
| SPI flash | Opus | 98.4 / 98.4 | 74.4 / 99.2 | 62.2 / 99.5 | **0.0 / n/a** (partial 74.1) |
| SPI flash | Fable | 100 / 100 | 100 / 100 | 75.0 / 100 | **99.1 / 99.1** |
| timer | Terra | 32.2 / 85.8 | not run | 76.9 / 87.9 | **22.1 / 44.3** |
| timer | Opus | 86.9 / 99.3 | 87.5 / 100 | 87.5 / 100 | **65.4 / 65.4** |
| timer | Fable | 87.5 / 100 | 75.0 / 100 | 100 / 100 | **66.1 / 75.5** |

Pooled strict, original runs vs nov15:

| Model | Original runs | nov15 |
|---|---|---|
| Terra | 49.9% (34–65) | 32.5% (19–45) |
| Opus | 82.8% (72–93) | 32.7% (16–49) |
| Fable | 89.6% (81–98) | 82.6% (69–92) |

## Golden-failure audit (step 5)

All 15 golden-failing suites were audited test by test: 44 failing tests in all. Every one is a model error. There were no spec gaps and no golden bugs, so the spec was not changed, no suite was rerun, and the pre-fix and final numbers are identical (`SPEC_CHANGES.md`, `audit_spi_opus.md`, `audit_timer.md`). Each model-error verdict quotes the spec sentence that fixes golden's behaviour. Each harness verdict was confirmed by patching the harness in a scratch copy: the test then passes on golden.

| Root cause | Where |
|---|---|
| Register sweep does a real read of RXDATA while the RX FIFO is empty, which sets ERRSTAT.RXUNF; the test then expects ERRSTAT = 0 | Opus SPI flash, 4 suites (#0, #3, #5, #6) |
| Sticky flags or leftover FIFO state not cleared between sub-cases | Opus SPI flash #0, #1, #2, #5; Fable timer #6 |
| First poll assumed immediate; the spec loads POLLIVL first | Opus SPI flash #0, #1 |
| cocotb misuse: write during ReadOnly, clock started 3 times, or the trace starts one edge late | Opus SPI flash #4, #7; Fable timer #6 |
| APB write driven in the same timestep as the clock edge, so the design sees no writes | Terra SPI flash #0, #5 |
| MOE lock judged on BKM after the write, not before | Terra timer #2, #4 |
| CCnP assumed preloaded by CCPC | Terra timer #0 |
| SR overcapture bit-position slips | Terra timer #5; Fable timer #6 |

**Opus's 0% on SPI flash comes from one or two avoidable harness or flag mistakes per suite, not from missing bugs.** Its partial score (bugs caught by the tests that do pass golden) is 74%. Under strict scoring that is still 0, by design.

## Cut-off answers (step 1)

- **Claude runs:** stream-json output with continuation turns and `CLAUDE_CODE_MAX_OUTPUT_TOKENS=128000`.
- **One cut-off out of 48 answers:** an Opus timer answer of 137k tokens needed 2 turns, and its stitched code parsed. No answer lost code to a cut-off.
- **Mean output per answer:**
  - Opus: 111k tokens (SPI flash), 59k (timer)
  - Fable: 87k / 65k
  - Terra: about 7k, so its 24k limit was never reached
- **Terra spend:** $1.59 of the $10 cap.

## Caveats

- **One run per model, 8 suites per design.** The CIs are wide: strict swings by 20–40 points between runs of the same model, as the original reruns show.
- **Two things changed at once:** the designs and the bug distribution (subtle, kill-rate-tiered bugs instead of the original set). The tier table is the cleanest view of what the new bugs contribute.
- **The timer's hard tier has only 9 bugs, not 14,** because the candidates ran out.
- **The easy tier leans on reset_missing bugs,** whose witnesses read X after reset. Some medium and hard blocking-assign bugs depend on Icarus scheduling. A few bugs share a witness pattern.
- **Fable on SPI flash is nearly saturated (99%),** so that design does not separate Fable from a ceiling. The timer is the discriminating design: no model passes 76% lenient there.
