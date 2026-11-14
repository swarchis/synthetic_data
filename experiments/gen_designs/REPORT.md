# AI-generated designs, cross-solved

Started 2026-11-10 19:00:15, report written 2026-11-13 00:17:51. Run finished.

Scores are strict / partial % of 40 hidden bugs caught, mean over n suites; FG = suites with a check that failed on the golden design (strict 0). All results are unaudited: a low score is not trusted until its failures are checked.

| design | made by | stage | lines | gate retries | caught bugs | probe strict % by version | Opus | Fable | Terra |
|---|---|---|---|---|---|---|---|---|---|
| gen_r1_opus | opus | done | 1120 | 0 | 178 (110 bug tasks) | v1: 43.8 [0.9, 0.85, 0.0, 0.0], v2: 90.0 [0.9, 0.925, 0.9, 0.875], v3: 22.5 [0.0, 0.9, 0.0, 0.0] (+1 disputes, 1 too easy) | 59.7 / 94.7 (n=8, FG 3) | 85.9 / 97.8 (n=8, FG 1) | 66.2 / 87.2 (n=8, FG 2) |
| gen_r1_fable | fable | done | 958 | 0 | 184 (110 bug tasks) | v1: 65.6 [0.875, 0.0, 0.9, 0.85], v2: 64.4 [0.0, 0.825, 0.85, 0.9] (+1 disputes, 0 too easy) | 86.9 / 98.4 (n=8, FG 1) | 99.4 / 99.4 (n=8, FG 0) | 64.7 / 75.0 (n=8, FG 2) |
| gen_r2_opus | opus | done | 1191 | 0 | 180 (110 bug tasks) | v1: 48.8 [0.0, 0.975, 0.0, 0.975], v2: 75.0 [1.0, 0.0, 1.0, 1.0], v3: 88.8 [0.875, 0.875, 0.925, 0.875], v4: 44.4 [0.925, 0.85, 0.0, 0.0] (+1 disputes, 2 too easy) | 24.4 / 73.1 (n=8, FG 5) | 61.9 / 74.4 (n=8, FG 1) | 77.5 / 88.8 (n=8, FG 1) |
| gen_r2_fable | fable | done | 1597 | 0 | 184 (110 bug tasks) | v1: 47.5 [0.0, 1.0, 0.0, 0.9], v2: 96.2 [1.0, 0.9, 0.975, 0.975], v3: 67.5 [0.925, 0.9, 0.875, 0.0] (+1 disputes, 1 too easy) | 98.4 / 98.4 (n=8, FG 0) | 100.0 / 100.0 (n=8, FG 0) | 34.4 / 86.9 (n=8, FG 5) |
| gen_r3_opus | opus | done | 1350 | 0 | 182 (110 bug tasks) | v1: 100.0 [1.0, 1.0, 1.0, 1.0], v2: 74.4 [1.0, 0.0, 1.0, 0.975], v3: 98.8 [1.0, 0.975, 1.0, 0.975], v4: 88.8 [0.875, 0.925, 0.95, 0.8] (+1 disputes, 2 too easy) | 86.9 / 99.4 (n=8, FG 1) | 87.5 / 100.0 (n=8, FG 1) | 32.2 / 69.4 (n=8, FG 4) |
| gen_r3_fable | fable | done | 1744 | 0 | 182 (110 bug tasks) | v1: 99.4 [1.0, 0.975, 1.0, 1.0], v2: 74.4 [1.0, 0.0, 1.0, 0.975], v3: 98.8 [1.0, 1.0, 0.975, 0.975], v4: 40.6 [0.8, 0.0, 0.825, 0.0] (+1 disputes, 2 too easy) | 87.5 / 99.7 (n=8, FG 1) | 100.0 / 100.0 (n=8, FG 0) | 64.4 / 82.5 (n=8, FG 2) |

## Own design vs the other model's design

- Opus as solver: own designs 57.0% strict over 3 design(s); the other model's designs 90.9% over 3.
- Fable as solver: own designs 99.8% strict over 3 design(s); the other model's designs 78.4% over 3.

- Round 1: opus on opus's 59.7, opus on fable's 86.9, fable on opus's 85.9, fable on fable's 99.4
- Round 2: opus on opus's 24.4, opus on fable's 98.4, fable on opus's 61.9, fable on fable's 100.0
- Round 3: opus on opus's 86.9, opus on fable's 87.5, fable on opus's 87.5, fable on fable's 100.0

## Hard designs (Terra final strict mean under 50%)

- gen_r2_fable: Terra 34.4%
- gen_r3_opus: Terra 32.2%

## Likely spec errors (unaudited)

Checks that failed on the golden design in final suites, for 2 or more solvers on the same behavior (grouped by an Opus call; verify before trusting).

- gen_r1_opus: THRE interrupt identification in IIR (when THR-empty interrupt is reported vs no interrupt pending) (fable, opus; 2 checks)
    - fable t23_irq_rda: : reg 0x08 = 0xc2, expected 0xc1
assert 194 == 193
    - opus test_thre_interrupt: read 0x008: got 0xc1 expected 0xc2 
assert 193 == 194
- gen_r1_fable: Receiver bit sampling: majority vote / glitch filter determines the received data byte (opus, terra; 3 checks)
    - terra receiver_formats_and_majority: (0, 214)
assert 0 == 22
    - opus test_rx_majority_and_abandon: read 0x0: got 0xf expected 0x86 (edge 344)
assert 15 == 134
    - opus test_rx_glitch_filter: read 0x0: got 0xc6 expected 0x39 (edge 579)
assert 198 == 57
- gen_r2_opus: INTSTAT bit 4 (0x10) unexpectedly set after an abort (fable, opus; 4 checks)
    - fable t18_abort_samples: reg 0x34: got 0x1a exp 0xa
assert 26 == 10
    - fable t19_abort_late_sample: reg 0x34: got 0x19 exp 0x9
assert 25 == 9
    - fable t20_abort_hold_pending_misc: reg 0x34: got 0x1a exp 0xa
assert 26 == 10
    - opus t19d_abort_cancel_sample: assert (65536 == 65536 and 26 == 10)

## Dropped designs

none

## Terra spend

$11.58 recorded in answers.jsonl files (cap $15, prices $2/$10 per 1M tokens in/out; failed requests are charged at their worst case).

## Claude usage

Generator calls:

| design | call | model | minutes | input tokens (incl. cache) | output tokens | turns | check.sh runs | ok |
|---|---|---|---|---|---|---|---|---|
| gen_r1_opus | 001_gen_initial | claude-opus-5-5 | 38.0 | 3696136 | 168841 | 47 | 5 | yes |
| gen_r1_opus | 002_gen_disputes | claude-opus-5-5 | 10.61 | 245744 | 44354 | 9 | 1 | yes |
| gen_r1_fable | 001_gen_initial | claude-fable-5-2 | 56.78 | 3572076 | 156431 | 54 | 4 | yes |
| gen_r1_fable | 002_gen_disputes | claude-fable-5-2 | 13.31 | 275478 | 26607 | 9 | 1 | yes |
| gen_r1_opus | 003_gen_too_easy | claude-opus-5-5 | 38.64 | 2748916 | 104544 | 45 | 5 | yes |
| gen_r2_opus | 001_gen_initial | claude-opus-5-5 | 28.85 | 2802926 | 154377 | 36 | 3 | yes |
| gen_r2_opus | 002_gen_disputes | claude-opus-5-5 | 17.78 | 421439 | 96545 | 12 | 1 | yes |
| gen_r2_opus | 003_gen_too_easy | claude-opus-5-5 | 24.28 | 2795747 | 115762 | 42 | 3 | yes |
| gen_r2_fable | 001_gen_initial | claude-fable-5-2 | 79.47 | 9836590 | 241172 | 79 | 6 | yes |
| gen_r2_fable | 002_gen_disputes | claude-fable-5-2 | 7.63 | 333511 | 18906 | 18 | 1 | yes |
| gen_r2_opus | 004_gen_too_easy | claude-opus-5-5 | 34.98 | 3980627 | 159440 | 66 | 4 | yes |
| gen_r2_fable | 003_gen_too_easy | claude-fable-5-2 | 64.69 | 9225181 | 215147 | 133 | 6 | yes |
| gen_r3_opus | 001_gen_initial | claude-opus-5-5 | 24.35 | 2187610 | 137758 | 28 | 2 | yes |
| gen_r3_opus | 002_gen_too_easy | claude-opus-5-5 | 24.64 | 3192523 | 117457 | 40 | 3 | yes |
| gen_r3_opus | 003_gen_disputes | claude-opus-5-5 | 5.78 | 369279 | 21206 | 13 | 1 | yes |
| gen_r3_fable | 001_gen_initial | claude-fable-5-2 | 80.17 | 9769492 | 252681 | 136 | 15 | yes |
| gen_r3_opus | 004_gen_too_easy | claude-opus-5-5 | 19.46 | 2773459 | 100120 | 41 | 2 | yes |
| gen_r3_fable | 002_gen_too_easy | claude-fable-5-2 | 44.97 | 5978691 | 179526 | 99 | 6 | yes |
| gen_r3_fable | 003_gen_disputes | claude-fable-5-2 | 17.86 | 649578 | 83323 | 15 | 1 | yes |
| gen_r3_fable | 004_gen_too_easy | claude-fable-5-2 | 44.02 | 5232234 | 175310 | 47 | 4 | yes |

Solver calls (one row per design and model; every call is in calls.jsonl):

| design | model | calls | failed | minutes mean / max | input tokens mean | output tokens mean |
|---|---|---|---|---|---|---|
| gen_r1_fable | claude-opus-5-5 | 9 | 1 | 12.3 / 30.9 | 10271 | 59452 |
| gen_r1_fable | claude-fable-5-2 | 10 | 2 | 14.1 / 30.9 | 9244 | 50205 |
| gen_r1_opus | claude-opus-5-5 | 10 | 2 | 16.7 / 20.0 | 10159 | 84396 |
| gen_r1_opus | claude-fable-5-2 | 8 | 0 | 16.3 / 18.0 | 12699 | 102993 |
| gen_r2_opus | claude-fable-5-2 | 8 | 0 | 16.2 / 19.0 | 45808 | 101656 |
| gen_r2_opus | claude-opus-5-5 | 10 | 2 | 17.5 / 20.0 | 29109 | 92020 |
| gen_r2_fable | claude-fable-5-2 | 8 | 0 | 11.5 / 12.9 | 18039 | 74510 |
| gen_r2_fable | claude-opus-5-5 | 8 | 0 | 9.6 / 12.4 | 18039 | 66209 |
| gen_r3_opus | claude-opus-5-5 | 8 | 0 | 7.6 / 10.0 | 18546 | 53863 |
| gen_r3_opus | claude-fable-5-2 | 8 | 0 | 8.9 / 10.9 | 18546 | 58810 |
| gen_r3_fable | claude-opus-5-5 | 8 | 0 | 7.7 / 9.0 | 16662 | 55384 |
| gen_r3_fable | claude-fable-5-2 | 8 | 0 | 9.3 / 11.3 | 16662 | 62765 |

Plan usage-limit waits: 0 of 8.

## Exact flags

Generator (cwd = the sandbox, prompt on stdin):

```
caffeinate -i claude -p --model <opus|fable> --effort xhigh --restricted --tools Read,Write,Edit,Bash --allowedTools 'Bash(./check.sh),Read,Write,Edit' --disallowedTools 'Bash(git:*),Write(./check.sh),Edit(./check.sh),Write(./TASK.md),Edit(./TASK.md)' --permission-mode dontAsk --strict-mcp-config --disable-slash-commands --no-session-persistence --output-format stream-json --verbose
```

Solver (cwd = an empty folder, prompt from run_testgen.build_prompt on stdin):

```
caffeinate -i claude -p --model <opus|fable> --effort medium --restricted --tools '' --system-prompt 'You are an expert digital design and verification engineer.' --permission-mode dontAsk --strict-mcp-config --disable-slash-commands --no-session-persistence --output-format json
```

Both run with a clean environment (HOME, USER, LOGNAME, TMPDIR, LANG, SHELL, PATH); generators also get BASH_DEFAULT_TIMEOUT_MS=BASH_MAX_TIMEOUT_MS=1500000 (check.sh can take 20 minutes) and CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1. `--model opus` resolved to claude-opus-5-5 and `--model fable` to claude-fable-5-2 (checked on every call from modelUsage; a mismatch stops the run). Call minutes are wall-clock time and include any time the Mac was asleep.

Changes from RUN_OVERNIGHT.md: see DEVIATIONS in experiments/gen_designs/NOTES.md.
