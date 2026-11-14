# AI-generated designs, cross-solved (smoke test)

Started 2026-11-09 22:46:29, report written 2026-11-09 23:57:40. Run in progress or not finished.

Scores are strict / partial % caught of 40 hidden bugs, mean over the suites (n). All results are unaudited: a low score is not trusted until its failures are checked.

| design | made by | lines | gate retries | regenerations (disputes, too easy) | caught bugs (bug tasks) | probe strict % by version | Opus | Fable | Terra |
|---|---|---|---|---|---|---|---|---|---|
| gen_smoke | opus | 803 | 0 | 0, 0 | 195 (120) | v1: 90.0 | 0.0 / 100.0 (n=1) | 0.0 / 100.0 (n=1) | 92.5 / 92.5 (n=1) |

## Own design vs the other model's design

- Opus as solver: own designs 0.0% strict over 1 design(s), the other model's designs n/a% over 0.
  - gen_smoke (own): 0.0% strict, 100.0% partial, suites [0.0]
- Fable as solver: own designs n/a% strict over 0 design(s), the other model's designs 0.0% over 1.
  - gen_smoke (other): 0.0% strict, 100.0% partial, suites [0.0]

## Hard designs (Terra final strict mean under 50%)

none so far

## Likely spec errors (unaudited)

Checks that failed on the golden design for 2 or more solvers on the same behavior (grouped by an Opus call over the failing checks; verify before trusting any of it).

## Dropped designs

none

## Terra spend

$0.16 counted against the $15 cap, at $2/$10 per 1M tokens in/out (twice the list price): answered requests $0.16; failed requests charged at their worst case $0.00 (0 rows); asks killed before finishing $0.00 (granted, not recorded).

Per run: results/gen/smoke/final/gen_smoke/terra/testgen_openai-gpt-6.1-terra_20261110-0733 $0.087; results/gen/smoke/probe/gen_smoke/v1_p0/testgen_openai-gpt-6.1-terra_20261110-0732 $0.076

## Claude usage

Generator calls:

| design | call | model | minutes | input tokens (incl. cache) | output tokens | turns | ok |
|---|---|---|---|---|---|---|---|
| gen_smoke | 001_gen_initial | claude-opus-5-5 | 32.31 | 2,539,275 | 90,252 | 49 | yes |

Solver calls (each row is one design and model; every call is in calls.jsonl):

| design | model | calls | failed | minutes mean / max | input tokens mean | output tokens mean |
|---|---|---|---|---|---|---|
| gen_smoke | claude-fable-5-2 | 1 | 0 | 16.2 / 16.2 | 10,300 | 100,476 |
| gen_smoke | claude-opus-5-5 | 1 | 0 | 10.7 / 10.7 | 10,311 | 71,744 |

Other calls (failure grouping): 1, 0.1 minutes.

Plan usage-limit waits: 0 of 8.

## Exact flags

Generator (cwd = the sandbox, prompt on stdin):

```
caffeinate -i /Users/swarchisk./.local/bin/claude -p --model <claude-opus-5-5|claude-fable-5-2> --effort medium --restricted --tools Read,Write,Edit,Bash --allowedTools 'Bash(./check.sh),Read,Write,Edit' --disallowedTools 'Write(/<sandbox>/check.sh),Edit(/<sandbox>/check.sh),Write(/<sandbox>/TASK.md),Edit(/<sandbox>/TASK.md)' --settings '{"autoMemoryEnabled": false}' --permission-mode dontAsk --strict-mcp-config --disable-slash-commands --no-session-persistence --output-format json
```

Solver (cwd = an empty folder, prompt from run_testgen.build_prompt on stdin):

```
caffeinate -i /Users/swarchisk./.local/bin/claude -p --model <model> --effort medium --restricted --tools '' --system-prompt 'You are an expert digital design and verification engineer.' --settings '{"autoMemoryEnabled": false}' --permission-mode dontAsk --strict-mcp-config --disable-slash-commands --no-session-persistence --output-format json
```

Both run with a clean environment: HOME, USER, LOGNAME, TMPDIR, LANG, SHELL, PATH, CLAUDE_CODE_DISABLE_AUTO_MEMORY=1, CLAUDE_CODE_NO_MODEL_FALLBACK=1, CLAUDE_CODE_DISABLE_REFUSAL_FALLBACK=1; generators also BASH_DEFAULT_TIMEOUT_MS=BASH_MAX_TIMEOUT_MS=1500000 and CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1. Generator check.sh runs use 6 parallel simulations, the runner's gates 8.

Changes from RUN_OVERNIGHT.md, all found in the smoke test or before it:
- `--model fable` resolves to claude-fable-5-1 in this Claude Code version (2.1.301); `--model claude-fable-5-2` reaches Fable 5.2, so it is used, and every call's modelUsage is checked (the run stops on a mismatch).
- Sandboxes are in /Users/Shared/rtl-env-gen/sandboxes (experiments/gen_designs/sandboxes links there): Claude Code always asks before writing under /Users/swarchisk./ (trailing dot), and in -p mode that is a denial, so a generator in the repo could not write files.
- `--allowedTools` also lists Read,Write,Edit (dontAsk otherwise denies every write); `--restricted` keeps them inside the sandbox. check.sh and TASK.md are denied to Write/Edit and carry the macOS uchg flag.
- The installed RTL is designs/<seed>/<top>.v (build_tasks.py reads <top>.v), copied from <seed>.v.
- A probe is repeated after a SPEC DISPUTES retry, so the too-easy decision uses the current design.
- Solver calls time out after 40 minutes, not 20 (the same deadline Terra's requests get in llm.py): the smoke test's Fable suite took 16.3 minutes at medium effort (100k output tokens), so 20 would have cut many Fable suites on larger designs. A solver call that times out gets one more try.
- Each sandbox's examples/ also has diff_format.md, a reference of every diff.json field the checker reads (TASK.md asks for phases, rules and timeouts, which examples/diff.json does not show; the smoke-test generator could not find the phases format).
- The gate's self-check also fails when a compared output is X or Z (TASK.md bans behavior that depends on undefined values).
- Solvers see, besides SYSTEM and the prompt: Claude Code's one-line SDK identity before SYSTEM, the account email, and a short environment block (cwd, platform, date).
