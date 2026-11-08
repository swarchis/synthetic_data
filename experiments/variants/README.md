# Area-focused test-writing variants (I2C, UART, AC'97), 2026-11-07

Goal: more hard tasks from the three hardest chips. Each chip is split into 6 feature areas, and each area is one
variant of the usual spec-only test-writing task (the model sees the spec and the module header and writes a
cocotb suite that must pass on the correct RTL and catch hidden buggy versions). In a variant, every hidden bug lies
in that one area, and the prompt names the area. 3 chips x 6 areas = 18 variants, 40 hidden bugs each.

## How a variant is built

- `designs/<seed>/variants.json`: per area an id, a title, a focus text, and the RTL line ranges that implement
  the area (ranges of different areas may not overlap).
- `scripts/build_variants.py <seed>` (run in the rtl-env container): the candidates are every single-edit mutant
  (`scripts/inject.py`) whose edited line lies in the area's ranges. They are tried in an order that cycles through
  the bug types, and each is simulated against the seed's hidden checks exactly as `build_tasks.py` does. A mutant
  the checks catch is kept (40 per area, spread over bug types); one they miss is logged in `survivors.txt`.
  Output: `tasks_variants/<seed>/<area>/` (gitignored; the build is deterministic, so it can be rebuilt).
- The focus texts name features only, never behavior, so the spec stays the only source of truth. (The first
  drafts, written by agents, leaked consequences, e.g. that the SCL high phase gets longer; they were replaced.)
- The prompt is the usual suite prompt plus a "Focus" block (`FOCUS` in `scripts/run_testgen.py`): the suite is
  about one part of the design, every hidden bug is in the logic of that part, and checks of other behavior are
  allowed but must also pass on the correct design.

| Chip | Area | Candidates | Simulated | Caught | Missed |
|---|---|---|---|---|---|
| oc_i2c | bit_commands | 1,406 | 48 | 41 | 7 |
| | bit_timing | 1,016 | 48 | 41 | 7 |
| | bus_state_arbitration | 693 | 64 | 49 | 15 |
| | byte_sequencer | 1,164 | 48 | 44 | 4 |
| | host_interface | 1,393 | 48 | 47 | 1 |
| | target | 705 | 48 | 46 | 2 |
| ef_uart | apb_regs | 759 | 42 | 41 | 1 |
| | baud_tx | 580 | 48 | 45 | 2 |
| | fifos | 1,085 | 42 | 41 | 1 |
| | interrupts | 688 | 48 | 42 | 5 |
| | rx_events | 532 | 48 | 43 | 2 |
| | rx_path | 803 | 48 | 44 | 3 |
| oc_ac97 | codec_regs | 2,016 | 48 | 46 | 2 |
| | irq_dma | 6,595 | 48 | 47 | 1 |
| | link_ctrl | 1,210 | 48 | 46 | 2 |
| | playback | 5,534 | 48 | 46 | 2 |
| | record | 2,265 | 48 | 47 | 1 |
| | wb_regs | 1,421 | 48 | 46 | 2 |

(UART: 6 more simulations ended in a timeout or error and were not used.)

## Runs

    docker run --rm --env-file .env -v "$(pwd)":/work -w /work rtl-env python3 scripts/run_testgen.py ask \
        --model openai:gpt-6.1-terra --price-in 2 --price-out 10 --budget 2.20 --mode suite --samples 4 \
        --seeds oc_i2c --variants --yes
    docker run --rm --network none -v "$(pwd)/scripts":/work/scripts:ro -v "$(pwd)/tasks":/work/tasks:ro \
        -v "$(pwd)/tasks_variants":/work/tasks_variants:ro -v "$(pwd)/results":/work/results rtl-env \
        python3 scripts/run_testgen.py grade results/<run>

4 suites per area per model, so 24 per chip per model. Run directories:

| Chip | Terra | Luna |
|---|---|---|
| oc_i2c | results/testgen_openai-gpt-6.1-terra_20261108-0221 | results/testgen_openai-gpt-6-luna_20261108-0221 |
| ef_uart | results/testgen_openai-gpt-6.1-terra_20261108-0234 | results/testgen_openai-gpt-6-luna_20261108-0234 |
| oc_ac97 | results/testgen_openai-gpt-6.1-terra_20261108-0355 | results/testgen_openai-gpt-6-luna_20261108-0355 |

Cost: $6.22 counted at 2x list prices (about $3.11 at list): I2C $1.87 + $0.21, UART $1.75 + $0.17,
AC'97 $1.92 + $0.30 (Terra + Luna).

## Results

Strict score = share of the 40 hidden bugs caught, 0 if any test fails on the correct design. In brackets: suites
that pass on the correct design, of 24.

| | I2C | UART | AC'97 |
|---|---|---|---|
| Terra, variants | 52.3% (14) | 73.1% (19) | 58.5% (15) |
| Terra, whole chip | 40.0% | 12.1% (older prompt) | 11.5% |
| Luna, variants | 10.1% (3); **17.3% with the spec error below corrected** | 16.1% (6) | 14.3% (6) |
| Luna, whole chip | 15.8% | 11.5% (older prompt) | 1.9% |

Whole-chip runs: 13 suites per model on the same prompt version (ts2), except UART, whose only Terra/Luna runs used
the previous version (ts1; its only change since is the list of allowed names). Partial scores (failing tests
dropped): Terra 78.4 / 88.1 / 66.9, Luna 34.4 / 35.6 / 18.3.

Per area (strict %, 4 suites each, so each number is rough; passing suites in brackets):

| I2C | Terra | Luna | UART | Terra | Luna | AC'97 | Terra | Luna |
|---|---|---|---|---|---|---|---|---|
| bit_commands | 68 (3) | 0 (0) | apb_regs | 91 (4) | 18 (1) | codec_regs | 71 (3) | 4 (1) |
| bit_timing | 46 (2) | 0 (0) | baud_tx | 50 (2) | 0 (0) | irq_dma | 46 (2) | 0 (0) |
| bus_state_arbitration | 63 (3) | 18 (1) | fifos | 93 (4) | 19 (1) | link_ctrl | 68 (3) | 51 (3) |
| byte_sequencer | 42 (2) | 21 (1) | interrupts | 48 (2) | 14 (1) | playback | 24 (1) | 16 (1) |
| host_interface | 47 (2) | 0 (0) | rx_events | 72 (3) | 18 (1) | record | 70 (3) | 14 (1) |
| target | 48 (2) | 21 (1) | rx_path | 84 (4) | 29 (2) | wb_regs | 73 (3) | 0 (0) |

What this shows:

- The variants stay hard for Luna (10 to 17% strict), but not for Terra (52 to 73%, against 12 to 40% on the
  whole chips). Pointing the strong model at one area makes the task easier: its suites check less, so it writes
  fewer wrong checks, and the hidden bugs sit where it was told to look.
- For RL data this is a useful middle band: Terra-class models pass some suites and fail others on the same task.
- Per-area differences rest on 4 suites each and are not reliable.

## Audit of every failing suite

79 suites failed on the correct design (Terra 23, Luna 56; 118 failing tests); 2 more were rejected by the static
check (Terra used `self._pending`, and the rules ban attributes that start with `_`; Luna's suite has a Python
syntax error). Method, as in earlier audits: the exact prompts were rebuilt and checked (the task spec equals
`designs/<seed>/spec.md`, the golden equals the design, the `variants.json` hash matches the run's config); every
failing test was traced to the spec and focus text; Terra suites were patched with `scripts/patch_rerun.py` and
rerun to the end; Luna suites were checked at their first mistake (and patched to the end where the first failure
was not the model's). A second agent tried to refute every Terra verdict, every verdict that was not a plain
model error, and the last two UART rx_events suites (audited in a second pass): 31 challenged, all upheld.
Evidence: session scratch `variant_audit/`.

Final tally of the 79: 72 fail on the models' own mistakes alone, 5 fail on the models' mistakes and also touched
the I2C spec error below, and 2 failed only because of that error.

- **Focus texts: no defects.** No failure came from what a focus block said.
- **One spec error, in I2C.** The spec said "without clock stretching SCL runs at clk / (5 x (PRER + 1))". That is
  false: each time the master releases SCL, the filtered input is still low for a few clocks, so `slave_wait`
  holds the step counter (the spec's own detailed rules say so). Measured on the correct RTL (WRITE byte, no
  stretching): 19, 32, 57 and 176 clocks per SCL period at PRER = 2, 4, 9 and 31, against 15, 25, 50 and 160.
  It touched 7 suites: 2 Luna suites failed only because of it, and 5 (1 Terra, 4 Luna) also fail on the model's
  own mistakes. Fixed in `designs/oc_i2c/spec.md` (old text in results/_spec_fixes_20261107/) and in all I2C task
  copies. The 2 Luna suites, patched to the golden timing, pass and catch 35 and 34 of 40 bugs
  (results/testgen_openai-gpt-6-luna_20261108-0221_specfix), which lifts Luna's I2C variant score from 10.1% to
  17.3%.
- **The reported whole-chip I2C scores are not affected.** Every patch in their audits
  (`golden_failure_patches.json` of the Terra, Luna and Astra I2C runs) is about TIP and BUSY lags, register
  addresses, target pointer steps, ACK bits or testbench mechanics; none touches the SCL period.
- **Everything else is the models' own mistakes**: wrong derived latencies (TIP/IF overlap and BUSY after STOP on
  I2C again; TXDATA-to-tx latency on UART), own bookkeeping, cocotb coding errors (`int()` of unknown values,
  writes during ReadOnly), and unstated assumptions. Repeated patterns: 3 of Terra's 4 AC'97 playback suites
  derived the same wrong slot-valid tag for the frame that carries a FIFO's last sample, and all 4 of Luna's UART
  baud_tx suites assumed the start bit is aligned to a baud tick (the spec's baud counter is free-running).
- Luna's plain model-error verdicts were not challenged (same policy as earlier audits), except the two rx_events
  suites above.
- A wording note, not a defect: the UART spec's break bullet says the history shifts "(not at the start bit
  check)". The receiver never re-checks the input at mid-start; the check meant is the idle check that a 0 starts a
  frame. Both agents who examined it found it did not decide any value, so the UART spec is unchanged.
