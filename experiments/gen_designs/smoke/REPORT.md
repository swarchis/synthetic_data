# AI-generated designs, cross-solved (smoke test)

Started 2026-11-10 15:16:59, report written 2026-11-10 18:59:34. Run finished.

Scores are strict / partial % of 40 hidden bugs caught, mean over n suites; FG = suites with a check that failed on the golden design (strict 0). All results are unaudited: a low score is not trusted until its failures are checked.

| design | made by | stage | lines | gate retries | caught bugs | probe strict % by version | Opus | Fable | Terra |
|---|---|---|---|---|---|---|---|---|---|
| gen_smoke | opus | done | 819 | 0 | 154 (119 bug tasks) | v1: 90.0 [0.9] (+1 disputes, 2 too easy) | 0.0 / 100.0 (n=1, FG 1) | 100.0 / 100.0 (n=1, FG 0) | 0.0 / 90.0 (n=1, FG 1) |

## Own design vs the other model's design

- Opus as solver: own designs 0.0% strict over 1 design(s); the other model's designs n/a% over 0.
- Fable as solver: own designs n/a% strict over 0 design(s); the other model's designs 100.0% over 1.


## Hard designs (Terra final strict mean under 50%)

- gen_smoke: Terra 0.0%

## Likely spec errors (unaudited)

Checks that failed on the golden design in final suites, for 2 or more solvers on the same behavior (grouped by an Opus call; verify before trusting).

none found so far

## Dropped designs

none

## Terra spend

$0.16 recorded in answers.jsonl files (cap $15, prices $2/$10 per 1M tokens in/out; failed requests are charged at their worst case).

## Claude usage

Generator calls:

| design | call | model | minutes | input tokens (incl. cache) | output tokens | turns | check.sh runs | ok |
|---|---|---|---|---|---|---|---|---|
| gen_smoke | 001_gen_initial | claude-opus-5-5 | 202.86 | 2523490 | 83922 | 56 | 9 | yes |

Solver calls (one row per design and model; every call is in calls.jsonl):

| design | model | calls | failed | minutes mean / max | input tokens mean | output tokens mean |
|---|---|---|---|---|---|---|
| gen_smoke | claude-opus-5-5 | 1 | 0 | 8.7 / 8.7 | 11180 | 57877 |
| gen_smoke | claude-fable-5-2 | 1 | 0 | 10.8 / 10.8 | 11180 | 66495 |

Plan usage-limit waits: 0 of 8.

## Exact flags

Generator (cwd = the sandbox, prompt on stdin):

```
caffeinate -i claude -p --model <opus|fable> --effort medium --restricted --tools Read,Write,Edit,Bash --allowedTools 'Bash(./check.sh),Read,Write,Edit' --disallowedTools 'Bash(git:*),Write(./check.sh),Edit(./check.sh),Write(./TASK.md),Edit(./TASK.md)' --permission-mode dontAsk --strict-mcp-config --disable-slash-commands --no-session-persistence --output-format stream-json --verbose
```

Solver (cwd = an empty folder, prompt from run_testgen.build_prompt on stdin):

```
caffeinate -i claude -p --model <opus|fable> --effort medium --restricted --tools '' --system-prompt 'You are an expert digital design and verification engineer.' --permission-mode dontAsk --strict-mcp-config --disable-slash-commands --no-session-persistence --output-format json
```

Both run with a clean environment (HOME, USER, LOGNAME, TMPDIR, LANG, SHELL, PATH); generators also get BASH_DEFAULT_TIMEOUT_MS=BASH_MAX_TIMEOUT_MS=1500000 (check.sh can take 20 minutes) and CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1. `--model opus` resolved to claude-opus-5-5 and `--model fable` to claude-fable-5-2 (checked on every call from modelUsage; a mismatch stops the run).

Changes from RUN_OVERNIGHT.md: see DEVIATIONS in experiments/gen_designs/NOTES.md.
