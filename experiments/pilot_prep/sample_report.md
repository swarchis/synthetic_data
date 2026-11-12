# Spec-only test suites: results for Claude Opus 5.5 (agent stand-in)

Claude Opus 5.5 (agent stand-in) wrote 6 cocotb test suites for 3 designs, given only each design's specification and port list, never its implementation. We ran every suite on the correct design and on hidden buggy versions of it (40 per design: wrong operators, constants, conditions, timing and similar).

- **Strict score**: the share of buggy versions a suite catches (at least one test fails), and 0 if any test fails on the correct design. A suite that flags correct behavior would waste an engineer's time, so this is the main number.
- **Partial score**: the same share, counting only the tests that pass on the correct design. It shows how much the suite checks once its wrong checks are set aside.

## Overall

| | Value |
|---|---|
| Suites | 6 (3 designs) |
| Strict score, mean over suites | **59.6%** |
| Partial score, mean over suites | 90.4% |
| Suites that pass on the correct design | 4 of 6 |
| Bugs caught by those suites, mean | 89.4% |

## By design, next to our baselines

Baselines are our earlier runs of the same task on the same designs, graded with the same grader on the same hidden bugs (number of suites in brackets). They answered in a single reply with no tools, using the instructions and specs current at the time: cells marked * include runs made with an earlier revision of the instructions, and some specs have been corrected since.

| Design | Suites | Strict | Partial | Pass on correct design | GPT-6.1 Terra strict | GPT-6 Luna strict | GPT-6 Astra strict |
|---|---|---|---|---|---|---|---|
| ef_uart | 2 | 87.5% | 87.5% | 2 of 2 | 12.1% (13)* | 11.5% (13)* | 70.0% (5) |
| oc_ac97 | 2 | 47.5% | 91.2% | 1 of 2 | 11.5% (13) | 1.9% (13) | 0.0% (3) |
| oc_i2c | 2 | 43.8% | 92.5% | 1 of 2 | 40.0% (13) | 15.8% (13) | 53.5% (5) |
| **Average over these designs** |  | **59.6%** | 90.4% |  | 21.2% | 9.7% | 41.2% |

The averages weight each design equally. Scores of 0 to 100% per suite are coarse; with few suites per design, a difference of 20 points or less between two agents is not reliable.

## Why suites scored 0

| What went wrong | Suites |
|---|---|
| A check expected the wrong value | 2 |

### A check expected the wrong value (2)

A test's own expectation disagreed with the correct design: a wrong expected value, wrong timing, or a behavior the spec does not promise.

- `oc_ac97#0`, test `test_codec_register_access`: AssertionError: frame 1 slot2 X exp 0x12340 | assert None == 74560 (line: `assert fr[2] == s2, tag + "slot2 " + hx(fr[2]) + " exp " + hex(s2)`)
- `oc_i2c#1`, test `test_combined_model`: AssertionError: assert 127 == 255 (line: `assert await env.wb_read(3) == 0xFF`)

## Which hidden bugs were missed

Over the suites that passed on the correct design, how often each kind of hidden bug was caught. Each hidden bug counts once per passing suite, so the numbers are suite and bug pairs.

| Kind of bug | Caught (suite and bug pairs) |
|---|---|
| arithmetic operator swapped (+/-) | 10 of 16 (62%) |
| constant changed | 12 of 16 (75%) |
| statement deleted | 5 of 6 (83%) |
| a NOT dropped | 12 of 14 (86%) |
| condition inverted | 18 of 20 (90%) |
| comparison flipped (< vs <=, == vs !=) | 17 of 18 (94%) |
| wrong signal used | 19 of 20 (95%) |
| three bugs at once | 12 of 12 (100%) |
| state machine transition swapped | 6 of 6 (100%) |
| logic operator swapped (AND vs OR) | 12 of 12 (100%) |
| four bugs at once | 15 of 15 (100%) |
| two bugs at once | 5 of 5 (100%) |

## Time and cost

- Time per suite: 17.4 minutes on average, 20.8 at most (105 minutes in all, 6 suites).
- API-equivalent cost estimated by the agent's client: $19.01 in all ($3.17 per suite).
- Agent: Claude Code 2.1.301 (claude -p, subscription), tools Read,Write,Edit,Glob,Grep, no shell.

## What this means

- 4 of 6 suites passed on the correct design, and those caught 89.4% of the hidden bugs on average.
- 2 suites ran but failed on the correct design (a wrong check, an error or a timeout), which sets the strict score to 0. Their passing tests still caught 92.5% of the hidden bugs on average (partial score).
- The most common reason for a 0 was "a check expected the wrong value" (2 suites).
- The passing suites missed most often: arithmetic operator swapped (+/-) (caught in 10 of 16 suite and bug pairs).
- On these designs, Claude Opus 5.5 (agent stand-in) scored above GPT-6.1 Terra (59.6% against 21.2%, average over designs).
- On these designs, Claude Opus 5.5 (agent stand-in) scored above GPT-6 Luna (59.6% against 9.7%, average over designs).
- On these designs, Claude Opus 5.5 (agent stand-in) and GPT-6 Astra are within 20 points (59.6% against 41.2%, average over designs): too close to call with this many suites.

### Where to improve

- Check only what the spec states, at the cycle it states it, and leave alone any value or timing the spec leaves open: one wrong check sets a suite's strict score to 0. (The causes of the wrong checks above have not been analysed in this report.)
- Add checks aimed at the bug kinds missed most often (table above), especially at corner cases such as counter wrap, full and empty, and reset in the middle of an operation.

_Few suites per design (2 to 2): per-design numbers are rough._
