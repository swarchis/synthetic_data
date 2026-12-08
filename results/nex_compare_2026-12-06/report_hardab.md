# Spec-only test suites: results for NEX (GPT-6.1 Terra)

NEX (GPT-6.1 Terra) wrote 16 cocotb test suites for 16 designs, given only each design's specification and port list, never its implementation. We ran every suite on the correct design and on hidden buggy versions of it (40 per design: wrong operators, constants, conditions, timing and similar).

- **Strict score**: the share of buggy versions a suite catches (at least one test fails), and 0 if any test fails on the correct design. A suite that flags correct behavior would waste an engineer's time, so this is the main number.
- **Partial score**: the same share, counting only the tests that pass on the correct design. It shows how much the suite checks once its wrong checks are set aside.

## Overall

| | Value |
|---|---|
| Suites | 16 (16 designs) |
| Strict score, mean over suites | **93.9%** |
| Partial score, mean over suites | 93.9% |
| Suites that pass on the correct design | 16 of 16 |
| Bugs caught by those suites, mean | 93.9% |

## By design, next to our baselines

Baselines are our earlier runs of the same task on the same designs, graded with the same grader on the same hidden bugs (number of suites in brackets). They answered in a single reply with no tools, using the instructions and specs current at the time: cells marked * include runs made with an earlier revision of the instructions, and some specs have been corrected since.

| Design | Suites | Strict | Partial | Pass on correct design | GPT-6.1 Terra strict |
|---|---|---|---|---|---|
| gen_r10_fable | 1 | 82.5% | 82.5% | 1 of 1 | 44.4% (4) |
| gen_r10_opus | 1 | 90.0% | 90.0% | 1 of 1 | 71.2% (4) |
| gen_r11_fable | 1 | 95.0% | 95.0% | 1 of 1 | 73.1% (4) |
| gen_r11_opus | 1 | 90.0% | 90.0% | 1 of 1 | 47.5% (4) |
| gen_r12_fable | 1 | 100.0% | 100.0% | 1 of 1 | 50.0% (4) |
| gen_r12_opus | 1 | 97.5% | 97.5% | 1 of 1 | 75.0% (4) |
| gen_r13_fable | 1 | 100.0% | 100.0% | 1 of 1 | 75.0% (4) |
| gen_r13_opus | 1 | 97.5% | 97.5% | 1 of 1 | 100.0% (4) |
| gen_r14_fable | 1 | 100.0% | 100.0% | 1 of 1 | 100.0% (4) |
| gen_r14_opus | 1 | 100.0% | 100.0% | 1 of 1 | 75.0% (4) |
| gen_r15_fable | 1 | 95.0% | 95.0% | 1 of 1 | 75.0% (4) |
| gen_r15_opus | 1 | 92.5% | 92.5% | 1 of 1 | 97.5% (4) |
| gen_r8_fable | 1 | 97.5% | 97.5% | 1 of 1 | 95.0% (4) |
| gen_r8_opus | 1 | 90.0% | 90.0% | 1 of 1 | 95.0% (4) |
| gen_r9_fable | 1 | 95.0% | 95.0% | 1 of 1 | 49.4% (4) |
| gen_r9_opus | 1 | 80.0% | 80.0% | 1 of 1 | 68.1% (4) |
| **Average over these designs** |  | **93.9%** | 93.9% |  | 74.5% |

The averages weight each design equally. Scores of 0 to 100% per suite are coarse; with few suites per design, a difference of 20 points or less between two agents is not reliable.

## Why suites scored 0

Every suite passed on the correct design.

## Which hidden bugs were missed

Over the suites that passed on the correct design, how often each kind of hidden bug was caught. Each hidden bug counts once per passing suite, so the numbers are suite and bug pairs.

| Kind of bug | Caught (suite and bug pairs) |
|---|---|
| constant changed | 55 of 64 (86%) |
| wrong signal used | 49 of 57 (86%) |
| statement deleted | 54 of 61 (89%) |
| arithmetic operator swapped (+/-) | 33 of 37 (89%) |
| condition inverted | 55 of 59 (93%) |
| logic operator swapped (AND vs OR) | 51 of 54 (94%) |
| comparison flipped (< vs <=, == vs !=) | 58 of 60 (97%) |
| two bugs at once | 60 of 61 (98%) |
| a NOT dropped | 67 of 68 (99%) |
| four bugs at once | 62 of 62 (100%) |
| three bugs at once | 57 of 57 (100%) |

## Time and cost

- Not reported with the answers.

## What this means

- 16 of 16 suites passed on the correct design, and those caught 93.9% of the hidden bugs on average.
- The passing suites missed most often: constant changed (caught in 55 of 64 suite and bug pairs).
- On these designs, NEX (GPT-6.1 Terra) and GPT-6.1 Terra are within 20 points (93.9% against 74.5%, average over designs): too close to call with this many suites.

### Where to improve

- Add checks aimed at the bug kinds missed most often (table above), especially at corner cases such as counter wrap, full and empty, and reset in the middle of an operation.

_Few suites per design (1 to 1): per-design numbers are rough._
