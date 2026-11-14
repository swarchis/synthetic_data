# Fresh run notes (started 2026-11-10)

This run was rebuilt from scratch from RUN_OVERNIGHT.md and generate_prompt.md. It does not use the earlier
attempt's code or results. Those files were moved, not deleted, to `prev_attempt_20261110_1452/` (runner, check
scripts, smoke state, calls); `prev_run_20261110/` was already there and was not touched.

Files of this run:

- `runner.py`: the resumable runner (`full`, `smoke`, `report`).
- `gate/gate_inner.py`: the gates, run inside the container by each sandbox's `check.sh` and by the runner.
- `gate/inner_tools.py`: builds solver prompts with `run_testgen.build_prompt` and reruns golden-failing suites to
  get each failing check's message and expected/actual values (container, `--network none`).
- `gate/diff_format.md`: diff.json field reference, copied into each sandbox's `examples/`.
- `state.json`, `log.txt`, `calls.jsonl`, `calls/<seed>/` (prompts, raw JSON output, tool-use traces, gate outputs),
  `snapshots/<seed>/` (design files after every generator call), `staging/` (latest gate build), `REPORT.md`.
- Smoke test: the same layout under `smoke/`, results in `results/gen/smoke_fresh/`.

No shared script was changed, so check_grader.py and check_testgen.py did not need rerunning.

## DEVIATIONS from RUN_OVERNIGHT.md

All found while building or in the smoke test.

1. **Sandboxes live outside the git repo**: in `/Users/Shared/rtl-gen-fresh/sandboxes`, with
   `experiments/gen_designs/sandboxes` a symlink to it. In dontAsk mode Claude Code auto-allows read-only git
   commands, and inside the repo `git show HEAD:<path>` would let a generator read any committed file (reference
   RTL, earlier runs' generated designs). Outside the repo git has nothing to read, and `Bash(git:*)` is denied as
   well.
2. **`--allowedTools` also lists `Read,Write,Edit`**: with only `Bash(./check.sh)`, dontAsk mode denied every
   Write, even inside the sandbox. `--restricted` still confines the file tools to the sandbox (tested: writes to
   `..`, `/tmp` and absolute repo paths refused, Read of a sibling sandbox refused).
3. **`--disallowedTools "Bash(git:*),Write(./check.sh),Edit(./check.sh),Write(./TASK.md),Edit(./TASK.md)"`**, and
   check.sh and TASK.md carry the macOS `uchg` (immutable) flag.
4. **Prompt on stdin, not as an argument** (`claude -p` reads it from stdin; same text). This keeps it out of `ps`
   output, which read-only Bash can see.
5. **Generators use `--output-format stream-json --verbose`**: the final result event is the same JSON as
   `--output-format json`, and the stream also gives the init record (model, tools, plugins, MCP servers,
   apiKeySource) and a tool-use trace (how often check.sh was run). Solvers use `--output-format json`.
6. **Clean environment for every claude call**: only HOME, USER, LOGNAME, TMPDIR, LANG, SHELL, PATH; generators also
   get `BASH_DEFAULT_TIMEOUT_MS=BASH_MAX_TIMEOUT_MS=1500000` (Bash's default 2-minute and maximum 10-minute command
   limits are shorter than check.sh's 20 minutes) and `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`.
7. **The installed RTL is `designs/<seed>/<top>.v`** (a copy of `<seed>.v`): build_tasks.py reads
   `designs/<seed>/<top>.v`.
8. **tasks_gen/<seed>/ is the build_tasks.py output of the runner's own gate run** on exactly the installed files
   (byte-compared before install), not a second identical build.
9. **Gate additions** (all are TASK.md requirements, checked so a design that breaks them cannot pass): a rules step
   (files present, meta/diff `top`, APB and pin ports and widths, 600 to 2,000 lines, at least 3 modules, no
   `initial`, `#` delays, `$random`, `` `ifdef ``, `inout`, `z` values or SystemVerilog keywords); Verilator
   LATCH warnings and Yosys latch or tristate cells fail; the golden-vs-golden check also fails when a compared
   output is X or Z after the first reset (TASK.md bans X-dependent behavior; the plain check skips X outputs).
10. **"Caught bugs" pass rule**: at least 40 caught single injected bugs and at least 40 bug tasks (bugfix plus
    multibug, the pool the 40 hidden bugs are drawn from).
11. **examples/ also has diff_format.md**: TASK.md asks for `phases` and other diff.json features that
    examples/diff.json does not show, and the generator cannot read scripts/.
12. **A regeneration (SPEC DISPUTES or TOO EASY) that still fails gates after 3 retries** keeps the last installed
    version (sandbox restored to it) and goes to the final solve, instead of dropping a design that already passed.
13. **The probe is repeated after a SPEC DISPUTES retry**, so the too-easy decision is made on the current design.
14. **Likely spec errors are grouped by one Opus call** (no tools) per design over all final golden-failing checks.
15. **Smoke test: no regeneration loops** (disputes and too-easy retries marked used), per the smoke steps listed.
