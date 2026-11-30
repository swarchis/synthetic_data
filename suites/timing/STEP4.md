# Step 4: timing grader and APB wait-state mode

## Grader (suites/timing/grader/)

`grade_timing.sh <task dir> <workspace> <out>` copies only the task's whitelisted `.v` files (regular files, no
symlinks), then runs two stages, each in a fresh `rtl-env-eda` container with `--network none`, 6 GB memory,
8 CPUs, 1024 processes and every input read-only, and merges them into one `result.json`. Details and limits:
`grader/README.md`.

| Stage | Checks, in order |
|---|---|
| timing | files; hostile-input scan against the golden (`scan.py`); interface; structure (Yosys `check -assert` before mapping); synthesis in the grader's IO ring with the PLL ban and stat JSON; clock structure (`check_clocks.py`: one rising-edge clock, no PLL/global buffer/oscillator, no clock as data); LUT floor (80% of the golden); nextpnr-ice40 on the hidden seeds with the grader's PCF, clocks.py and fixed flags; score: median >= target and worst seed >= (1 - margin) x target |
| function | hidden-salt differential check against the golden on the RTL, then on a gate-level netlist (synth_ice40 of the DUT, iCE40 cell models); the golden's hand-written cocotb tests too, if it has any |

`result.json` holds every sub-score, Fmax per hidden seed, resources, the function results with the first
mismatch, the image id, the sha256 of every input (candidate, golden, task, grader, repo scripts) and of every
place-and-route report, and per-stage times.

Measured on the dev tasks (targets CAN 50, SPI 58, timer 40 MHz; 5 hidden seeds): every golden passes all 10
sub-scores; every GATE 1 break fails only at Fmax with both function checks passing. Grading time: SPI
22-24 s, timer 23-25 s, CAN 96-109 s (function stage 79-88 s).

Problems found while building it, all fixed: the scan regex from the report flags 5 goldens (now golden-relative:
37/37 golden files pass, 22/22 hostile edits flagged); Yosys output depends on input paths (fixed paths);
`check -assert` after technology mapping misses combinational loops (now runs before mapping); a
parameterized top cannot be simulated at gate level without a shim (added); a swept design's netlist only
exists at default parameters (GLS runs those only).

## APB wait-state mode (scripts/diffcheck.py, drivers.py, diff_test.py; +148 / -7 lines)

Method A from `PROPOSAL_pready_mode.md` v2, chosen after a four-agent review of seven methods, with the user's
two choices: the same wait count for every access to an address and direction, and read data equal to the
register's value in the completing cycle.

- Default mode unchanged: `diff_top.v` byte-identical on 33/33 designs; old (HEAD) vs new scripts on 128 jobs
  (75 gen bug tasks, 20 AHB/Wishbone bug tasks, 33 goldens): identical status, run lists and first mismatch.
- Wait mode (N = 2) on CAN, SPI and timer: golden and a correct waiting shim pass at RTL and gate level; a
  shim with random waits, N+1 waits, an early commit, a duplicate access, stale read data, state-dependent
  waits, or X on PREADY each fails with the intended message.
- Per-design qualification (`qualify/qualify_waits.py`): Yosys proof that the golden depends on PSEL and
  PENABLE only through PSEL & PENABLE (SPI 1063, timer 2301, CAN 3862 equivalences; negative controls fail),
  plus the shim matrix. All three designs pass. The grader refuses `max_waits > 0` unless the task carries a
  qualification record matching the golden's hashes.
- Detection power (`qualify/detection_parity.py`, 40 bug tasks per design): at 1x runs wait mode catches
  37-39 of 40 against 40 for default mode; misses are late single-run detections and PRDATA-in-setup-cycle
  detections that wait mode does not compare. The 2x-runs rerun is below; until a design meets the bar its
  tasks use max_waits = 0.

## x64 reference numbers

`rtl-env-eda-x64` (same suite date, linux-x64, ubuntu:24.04 amd64, built offline): Yosys netlists identical to
arm64 except the creator string; nextpnr reports byte-identical on SPI, timer and CAN seeds tested. Numbers
measured on this Mac are the x64 reference numbers.
