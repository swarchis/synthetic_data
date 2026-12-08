# Spec-only test suites: results for NEX (GPT-6.1 Terra)

NEX (GPT-6.1 Terra) wrote 10 cocotb test suites for 10 designs, given only each design's specification and port list, never its implementation. We ran every suite on the correct design and on hidden buggy versions of it (40 per design: wrong operators, constants, conditions, timing and similar).

- **Strict score**: the share of buggy versions a suite catches (at least one test fails), and 0 if any test fails on the correct design. A suite that flags correct behavior would waste an engineer's time, so this is the main number.
- **Partial score**: the same share, counting only the tests that pass on the correct design. It shows how much the suite checks once its wrong checks are set aside.

## Overall

| | Value |
|---|---|
| Suites | 10 (10 designs) |
| Strict score, mean over suites | **65.2%** |
| Partial score, mean over suites | 78.2% |
| Suites that pass on the correct design | 8 of 10 |
| Bugs caught by those suites, mean | 81.6% |

## By design, next to our baselines

Baselines are our earlier runs of the same task on the same designs, graded with the same grader on the same hidden bugs (number of suites in brackets). They answered in a single reply with no tools, using the instructions and specs current at the time: cells marked * include runs made with an earlier revision of the instructions, and some specs have been corrected since.

| Design | Suites | Strict | Partial | Pass on correct design | GPT-6.1 Terra strict | GPT-6 Luna strict | GPT-6 Astra strict | Claude Opus 5.5 (one reply) strict | Claude Fable 5.2 (one reply) strict |
|---|---|---|---|---|---|---|---|---|---|
| ef_psram | 1 | 87.5% | 87.5% | 1 of 1 | 75.6% (13) | 27.7% (13) | - | - | - |
| gen_r1_fable | 1 | 87.5% | 87.5% | 1 of 1 | 22.2% (8) | - | - | 99.7% (8) | 100.0% (8) |
| gen_r1_opus | 1 | 87.5% | 87.5% | 1 of 1 | 84.1% (8) | - | - | 35.6% (8) | 36.2% (8) |
| gen_r2_fable | 1 | 95.0% | 95.0% | 1 of 1 | 61.3% (8) | - | - | 87.5% (8) | 87.5% (8) |
| gen_r2_opus | 1 | 0.0% | 67.5% | 0 of 1 | 57.5% (8) | - | - | 60.6% (8) | 60.3% (8) |
| gen_r3_fable | 1 | 67.5% | 67.5% | 1 of 1 | 9.1% (8) | - | - | 86.9% (8) | 100.0% (8) |
| gen_r3_opus | 1 | 80.0% | 80.0% | 1 of 1 | 87.2% (8) | - | - | 99.7% (8) | 87.5% (8) |
| oc_ac97 | 1 | 0.0% | 62.5% | 0 of 1 | 11.5% (13) | 1.9% (13) | 0.0% (3) | - | - |
| oc_fpu | 1 | 57.5% | 57.5% | 1 of 1 | 86.5% (13) | 0.0% (13) | - | - | - |
| oc_i2c | 1 | 90.0% | 90.0% | 1 of 1 | 40.0% (13) | 15.8% (13) | 53.5% (5) | - | - |
| **Average over these designs** |  | **65.2%** | 78.2% |  | 53.5% | 11.3% (4 of 10 designs) | 26.7% (2 of 10 designs) | 78.3% (6 of 10 designs) | 78.6% (6 of 10 designs) |

The averages weight each design equally. Scores of 0 to 100% per suite are coarse; with few suites per design, a difference of 20 points or less between two agents is not reliable.

## Why suites scored 0

| What went wrong | Suites |
|---|---|
| Failed on the correct design (other) | 1 |
| A check expected the wrong value | 1 |

### Failed on the correct design (other) (1)

Failed on the correct design for another reason.

- `gen_r2_opus#0`, test `registers_errors_and_fifo`: fails on the correct design: registers_errors_and_fifo

### A check expected the wrong value (1)

A test's own expectation disagreed with the correct design: a wrong expected value, wrong timing, or a behavior the spec does not promise.

- `oc_ac97#0`, test `audio_frames_and_fifos, packed_16bit_and_18bit_fifo_samples`: fails on the correct design: audio_frames_and_fifos, packed_16bit_and_18bit_fifo_samples, slot_request_gating_all_channels; AssertionError: missing sample for slot 3

## Which hidden bugs were missed

Over the suites that passed on the correct design, how often each kind of hidden bug was caught. Each hidden bug counts once per passing suite, so the numbers are suite and bug pairs.

| Kind of bug | Caught (suite and bug pairs) |
|---|---|
| constant changed | 18 of 31 (58%) |
| comparison flipped (< vs <=, == vs !=) | 22 of 30 (73%) |
| wrong signal used | 21 of 28 (75%) |
| arithmetic operator swapped (+/-) | 25 of 33 (76%) |
| logic operator swapped (AND vs OR) | 21 of 27 (78%) |
| statement deleted | 24 of 30 (80%) |
| a NOT dropped | 30 of 36 (83%) |
| condition inverted | 22 of 24 (92%) |
| two bugs at once | 27 of 29 (93%) |
| four bugs at once | 23 of 24 (96%) |
| three bugs at once | 23 of 23 (100%) |
| state machine transition swapped | 5 of 5 (100%) |

## Time and cost

- Not reported with the answers.

## What this means

- 8 of 10 suites passed on the correct design, and those caught 81.6% of the hidden bugs on average.
- 2 suites ran but failed on the correct design (a wrong check, an error or a timeout), which sets the strict score to 0. Their passing tests still caught 65.0% of the hidden bugs on average (partial score).
- The most common reason for a 0 was "failed on the correct design (other)" (1 suites).
- The passing suites missed most often: constant changed (caught in 18 of 31 suite and bug pairs).
- On these designs, NEX (GPT-6.1 Terra) and GPT-6.1 Terra are within 20 points (65.2% against 53.5%, average over designs): too close to call with this many suites.

### Where to improve

- Check only what the spec states, at the cycle it states it, and leave alone any value or timing the spec leaves open: one wrong check sets a suite's strict score to 0. (The causes of the wrong checks above have not been analysed in this report.)
- Add checks aimed at the bug kinds missed most often (table above), especially at corner cases such as counter wrap, full and empty, and reset in the middle of an operation.

_Few suites per design (1 to 1): per-design numbers are rough._
