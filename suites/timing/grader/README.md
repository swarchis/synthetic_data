# Timing-closure grader

    suites/timing/grader/grade_timing.sh <task dir with task.json> <agent workspace> <out dir>

Writes `<out dir>/result.json` (one file, every sub-score) plus `timing/timing.json` and
`function/function.json` from the two stages.

## Isolation

- Only the task's whitelisted `.v` names are copied out of the workspace (regular files, no symlinks,
  at most 4 MB); nothing else the agent wrote (Makefiles, constraint files, scripts, reports) is read.
- Each stage runs in a fresh `rtl-env-eda` container: `--network none`, 6 GB memory, 8 CPUs, 1024
  processes, all inputs mounted read-only (grader, repo scripts, golden, task, staged candidate files).
- Candidate code is simulated only in the function container, which never sees the place-and-route
  reports; the timing container runs only Yosys and nextpnr on it.
- Scores come only from reports the grader wrote inside its own container; their sha256 are recorded.

## Timing stage (`grade_timing.py timing`)

| Check | Fails when |
|---|---|
| files | a whitelisted file is missing, not a regular file, or over 4x the golden's size |
| scan (`scan.py`) | the candidate uses, and its golden does not: system tasks ($finish, $fopen, Verilator's $c, ...), compiler directives or tested macros (`ifdef SYNTHESIS, `include, ...), tool pragma comments (translate_off, full_case, ...), attributes ((* keep *), (* blackbox *), ...), initial/force/release/deassign/defparam/specify/primitive/fork/wait or # delays, hierarchical references, escaped identifiers, iCE40 primitive names (SB_*, ICESTORM_*), non-ASCII text |
| interface | the top module's ports, widths or parameters differ from the golden's |
| structure | Yosys `check -assert` before technology mapping finds a combinational loop, multiple drivers or a used undriven net (after mapping, LUT cells hide their paths from `check`), or a top input is tied to a constant or z inside the design (`write_json` port bits after `proc; flatten; opt_clean`: a z drive from a wire initializer, tri-state gate or submodule port passes `check -assert`, and synthesis then removes the logic behind the input) |
| synth | Yosys `synth_ice40` of the grader's IO ring (`make_io_wrap.py`: every input and output registered on the clock) around the candidate fails, or a PLL cell (`t:SB_PLL40*`) appears |
| clocks (`check_clocks.py`) | a flop or RAM clock is not the top-level clock net, a flop is negative-edge, or a PLL, global buffer or oscillator cell appears |
| lut_floor | LUT4 count below `lut_floor_pct` of the golden's under the same flow |
| fmax | over the hidden seeds (nextpnr-ice40 `--hx8k --package ct256 --placer heap --router router1 --timing-allow-fail`, grader PCF and clocks.py), median < target or worst seed < (1 - margin) x target |

## Function stage (`grade_timing.py function`)

- `rtl`: `scripts/diffcheck.py` against the golden, one check per hidden stimulus: each of the task's
  salts (the golden's diff.json run count and cycles), long runs (`long`: 2 runs, 8x cycles), the design's
  directed scenarios (`scenarios`, from `suites/timing/scenarios/<design>.json` when the task was made) and
  sub-cycle reset pulse checks (`pulses`, default `PULSES` in grade_timing.py: the reset is asynchronous in
  every spec, so the reset is also pulsed between two rising edges while the bus is idle, and a register
  that resets only on a clock edge fails; not run in APB wait mode). Every parameter config of a swept
  design; then the golden's hand-written cocotb tests, if it has any (Makefile + test_*.py).
- `gls`: every one of those checks again on a gate-level netlist: `synth_ice40` of the candidate DUT alone,
  `write_verilog`, simulated with Yosys's iCE40 cell models (default parameters only; a parameterized top
  gets a shim). Catches RTL that simulates differently from what synthesizes (`ifdef SYNTHESIS, x as a
  don't-care, casex/casez on x, out-of-range selects, division by zero, incomplete sensitivity lists,
  static function locals, registers without a reset), also in states only the long runs or scenarios
  reach (before 0.2.2 the netlist ran 2 salts only, and such designs scored 1).
- Time: all behavior checks, RTL and netlist, share one budget (`timeouts.function`, default
  max(1800, min(6000, 4 x timeouts.sim)) seconds): a check gets at most its own timeout and what is left,
  so a design that hangs fails here instead of being killed from outside (calibrate.py and grade_pilot.py
  stop a grading after 7200 s, run_redteam.py after 3600 s).

## result.json

`pass`, `score` (1 or 0), `failed_at`, `subscores` (each check above), `fmax` (median, worst, target,
margin, floor), `per_seed`, `resources` (LUT, FF, carry, RAM, logic cells, golden LUTs), `function`
(stimulus runs, cycles and salt hash; rtl and gls results with the first mismatch), `image` (image id
and sha256 of /opt/tool_versions.txt), `inputs_sha256` (candidate files, golden files, task.json, grader
files, repo scripts used), `report_sha256` (every nextpnr report), `seconds` per stage.

## Limits

- IO ring: numeric port widths only (every gen design); no inout ports; HX8K ct256 has 206 user IOs.
- Latency policy (up to N PREADY wait states): needs the APB wait-state mode in diff_test/drivers,
  proposed in `../PROPOSAL_pready_mode.md`; `max_waits > 0` is refused until it exists.
