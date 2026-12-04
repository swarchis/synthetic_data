# Overnight run: AI-generated designs, cross-solved

Paste this into a fresh Claude Code session opened in the rtl-env repo (or say: "Read
experiments/gen_designs/RUN_OVERNIGHT.md and do it"). Work autonomously until the run is launched and verified. Do
not stop to ask unless a hard rule below says to stop.

## Goal

Generate 6 hard, realistic, exactly specified APB peripherals: 3 rounds, each round one by Claude Opus 5.5 and one
by Claude Fable 5.2 from the same brief. Then measure how well Opus, Fable and GPT-6.1 Terra write spec-only test
suites for each. Questions: can these models make designs that are hard for strong models? Is a model's own design
easier for it?

## Hard rules

- Never commit, push, or touch git state.
- Never read, print or copy `.env` or any key. Pass it only as `docker run --env-file .env` to `run_testgen.py ask`.
- Paid spend is Terra only, through `scripts/run_testgen.py ask` with `--budget`. Total Terra cap for the whole night:
  **$15**. Prices: `--price-in 2 --price-out 10`. Expected spend about $8.
- Claude calls go through `claude -p` on the subscription (no API key in the environment, never `--bare`).
- Do not modify or delete existing `designs/`, `tasks/`, `tasks_hard/`, `tasks_variants/`, or earlier `results/`.
  New files go in `experiments/gen_designs/`, `designs/gen_*/`, `tasks_gen/` and `results/gen/`. If you must change a
  shared script, change it additively and confirm `python3 scripts/check_grader.py` and `scripts/check_testgen.py`
  still pass in the container.
- Never retry anything in a tight loop. Every retry has a cap and a wait.
- If Docker is not running, or the smoke test fails in a way you cannot fix, stop and write
  `experiments/gen_designs/REPORT.md` saying why.

## Existing pieces (read them before building)

- `experiments/gen_designs/generate_prompt.md`: the generator prompt and its three retry prompts. Use it verbatim.
- `scripts/run_testgen.py`: suite mode (`--mode suite --samples N --seeds S --tasks DIR --results-dir DIR`), the
  `ask` and `grade` steps, `build_prompt`, `SYSTEM`, `extract`, the answers.jsonl format. Grade always runs in the
  container with `--network none`, as its docstring shows.
- `scripts/build_tasks.py <seed> --out DIR`: builds bug tasks from `designs/<seed>/` (DIR is wiped first, so one DIR
  per seed). `scripts/diffcheck.py`, `scripts/diff_test.py`, `scripts/drivers.py`: the differential checker.
- Docker image `rtl-env` has Icarus, Verilator, Yosys and cocotb. The host has none of them.

## Rounds and briefs

| Round | Seeds | Top module | Brief |
|---|---|---|---|
| 1 | `gen_r1_opus`, `gen_r1_fable` | `gen_uart` | A UART in the style of a 16550: 16-entry TX and RX FIFOs; 16-bit baud divisor with 16x oversampling; 5 to 8 data bits, none/even/odd/stick parity, 1 or 2 stop bits; majority-vote sampling and a glitch filter on the receive pin; per-character parity, framing and break flags stored with the data; receiver timeout based on character time; programmable RX FIFO trigger level; overrun; interrupt identification with fixed priorities; internal loopback. Pins: `rxd_i`, `txd_o`, `IRQ`. |
| 2 | `gen_r2_opus`, `gen_r2_fable` | `gen_spiflash` | A SPI NOR flash controller: software command register (opcode, 0/3/4 address bytes, 0 to 15 dummy cycles, data length, direction); SCK divider; SPI modes 0 and 3; programmable chip-select setup, hold and minimum deselect times; 8-entry TX and RX data FIFOs with backpressure; automatic status polling (repeat a status read at a programmable interval until a chosen bit clears, with a timeout); done, error and timeout interrupts; abort. Pins: `sck_o`, `cs_n_o`, `mosi_o`, `miso_i`, `IRQ`. |
| 3 | `gen_r3_opus`, `gen_r3_fable` | `gen_timer` | A general-purpose timer in the style of a microcontroller timer: 32-bit counter, 16-bit prescaler; up, down and center-aligned modes; 4 channels, each capture or compare/PWM; capture input filter (programmable sample count) and edge select; preload (shadow) registers applied at the update event; software update event; one-pulse mode; per-channel flags, write-1-to-clear, with overcapture flags; interrupt enables. Pins: `cap_i[3:0]`, `pwm_o[3:0]`, `IRQ`. |
| 4 | `gen_r4_opus`, `gen_r4_fable` | `gen_can` | A dual-channel classical CAN 2.0B controller (no CAN FD). Each channel: standard and extended identifiers, data and remote frames, one transmit buffer with abort, a 4-entry receive FIFO with overrun, one acceptance code/mask filter, bit timing registers (prescaler, PROP_SEG, PHASE_SEG1, PHASE_SEG2, SJW), transmit and receive error counters readable always and writable only in reset mode, error-warning, error-passive and bus-off status, arbitration-lost bit position capture, and reset, normal, listen-only and loopback modes. Both channels and the external pin share one modeled wired-AND bus with a fixed, stated loop delay. |
| 5 | `gen_r5_opus`, `gen_r5_fable` | `gen_i2s` | A serial audio port in slave mode, I2S and TDM: the bit clock `bclk_i` and frame sync `fs_i` come from an external master. Transmit and receive on one data pin each (`sd_o` with `sd_oe`, `sd_i`); I2S (two-slot, WS-style frame sync) and TDM (2 to 8 slots, pulse frame sync) formats; programmable frame length, slot width, data width (data width at most slot width), data delay of 0 or 1 bit after the frame sync, frame-sync polarity and pulse/level shape, MSB-first or LSB-first; per-slot transmit and receive enable masks; 8-entry TX and RX FIFOs that cross between the bit-clock domain and PCLK; slot-aligned transmit underrun with mute value, receive overrun; early, late and missing frame-sync detection; bit-clock-loss detection timed in PCLK; soft reset and FIFO flush; FIFO level thresholds and interrupts. |
| 6 | `gen_r6_opus`, `gen_r6_fable` | `gen_rtc` | A real-time clock with smooth digital calibration, in the style of a microcontroller RTC, on a single clock: an internal tick divider (RTCDIV) stands in for the 32.768 kHz oscillator. Asynchronous and synchronous prescalers with a down-counting subsecond counter; BCD time and date (24-hour format, weekday, leap years for years 00 to 99); smooth calibration over a 4,096-tick window (9-bit mask count, plus-insertion bit, window select of 4,096, 2,048 or 1,024 ticks) with an update-pending flag; shadow copies of time, date and subseconds with a synchronized flag, a read lock and a bypass mode; an initialization mode with an entry flag, in which time, date and prescalers are written; a two-key write-protection unlock; one alarm on time, date or weekday and subseconds with per-field masks and a write-allowed flag; a 16-bit auto-reload wakeup timer with clock select and a write-allowed flag; a shift register that adds a fraction of a second or one second, with a shift-pending flag; add-one-hour and subtract-one-hour commands; alarm and wakeup flags with interrupt enables. Pins: `apre_o` and `spre_o` (one-PCLK pulses at each prescaler output), `alarm_o`, `wkup_o`, `IRQ`. |
| 7 | `gen_r7_opus`, `gen_r7_fable` | `gen_onewire` | A 1-Wire bus master with an APB interface, following the semantics of Maxim's DS1WM and DS2482 with its own register layout. Standard and overdrive speed, each with its own clock divisor; bus reset with presence detect and short detect; single-bit, write-byte and read-byte commands; a block-transfer command that moves a programmed number of bytes through 4-entry TX and RX FIFOs; a search Triplet command (two read slots and one direction write slot, with the direction result reported); a 2-flop synchronizer and a programmable glitch filter on the bus input, with every sample taken from the filtered level; a recovery wait for the bus to be high before each slot, with a programmable stuck-low timeout; strong pullup output armed by a configuration bit that clears itself; active pullup on the bus output; a configuration register that accepts a write only when its upper nibble is the complement of its lower nibble; a Dallas CRC-8 accumulator over transferred bytes; abort; busy, presence, short, timeout, command-rejected and FIFO status with write-1-to-clear flags and interrupt enables. Pins: `ow_o`, `ow_oe`, `ow_i`, `spu_o`, `IRQ`. The block contains a model of the open-drain wire: it sees the AND of `ow_i` and its own pulldown. |
| 8 | `gen_r8_opus`, `gen_r8_fable` | `gen_spi_tgt` | An SPI target (slave) controller. The external controller drives `sck_i`, `cs_n_i` and `mosi_i`, and the block drives `miso_o` with `miso_oe`. All three inputs are sampled on PCLK through a 2-stage synchronizer, and SCK is at most PCLK/8. Four clock modes defined by edge index, word sizes of 8, 16 and 32 bits, MSB or LSB first, 4-entry TX and RX FIFOs, a transmit-arm bit sampled when CS falls, an underrun pattern register, overflow, underrun and CS-abort flags, a CS-inactive timeout, and interrupts. |
| 9 | `gen_r9_opus`, `gen_r9_fable` | `gen_spi_tgt` | An SPI target (slave) controller. The external controller drives `sck_i`, `cs_n_i` and `mosi_i`, and the block drives `miso_o` with `miso_oe`. All three inputs are sampled on PCLK through a 2-stage synchronizer, and SCK is at most PCLK/8. Four clock modes defined by edge index, word sizes of 8, 16 and 32 bits, MSB or LSB first, 4-entry TX and RX FIFOs, a transmit-arm bit sampled when CS falls, an underrun pattern register, overflow, underrun and CS-abort flags, a CS-inactive timeout, and interrupts. Mechanisms: (A) an external clock sampled with PCLK, (F) FIFO push and pop on the same edge, (C) reconfiguration while a transaction runs. Interaction points: a TX FIFO write completes on the PCLK edge where the synchronized SCK edge loads the next word; CS rises in the middle of a word while the RX FIFO is full; the underrun pattern register is written while the pattern is being shifted out; an APB read pops the RX FIFO on the edge a completed word is pushed. |
| 10 | `gen_r10_opus`, `gen_r10_fable` | `gen_lin` | A LIN responder (slave) node controller on one shared line. `lin_rx_i` is the bus level and `lin_tx_o` drives it dominant (0), and the block judges the AND of the bus and its own drive. A break detector and an auto-baud measurement of the sync field, both timed in PCLK through a 2-stage synchronizer and a programmable glitch filter; header reception with an identifier parity check; a response table of 8 identifiers, each set to publish, subscribe or ignore with a data length of 1 to 8 bytes; classic and enhanced checksums; bit-error detection while transmitting; header and response timeouts; a sleep command and wake-up pulse detection; error flags and interrupts. |
| 11 | `gen_r11_opus`, `gen_r11_fable` | `gen_lin` | A LIN responder (slave) node controller on one shared line. `lin_rx_i` is the bus level and `lin_tx_o` drives it dominant (0), and the block judges the AND of the bus and its own drive. A break detector and an auto-baud measurement of the sync field, both timed in PCLK through a 2-stage synchronizer and a programmable glitch filter; header reception with an identifier parity check; a response table of 8 identifiers, each set to publish, subscribe or ignore with a data length of 1 to 8 bytes; classic and enhanced checksums; bit-error detection while transmitting; header and response timeouts; a sleep command and wake-up pulse detection; error flags and interrupts. Mechanisms: (B) an input judged against the block's own timebase through a synchronizer and a filter, (D) a second agent sharing the line, (E) a multi-step protocol with abort and error recovery. Interaction points: the filter length is changed while the sync field is being measured; a bit error is detected on the last data byte of a published response; a new break arrives while a response is being transmitted; the measured bit time from a sync field falls outside the accepted range while a response is pending. |
| 12 | `gen_r12_opus`, `gen_r12_fable` | `gen_wdt` | A windowed watchdog with a key-protected register interface. A 12-bit down-counter clocked by a prescaled tick derived from PCLK; start, unlock, refresh and relock key values; prescaler, reload, window and early-warning registers that update through busy flags and take effect at stated later events; stated outcomes for a refresh outside the window and for a refresh while a previous refresh is pending; an early-warning interrupt; a reset-request output held until a stated clear; a sticky reset-cause register; a debug freeze input. Pins: `rst_req_o`, `freeze_i`, `IRQ`. |
| 13 | `gen_r13_opus`, `gen_r13_fable` | `gen_wdt` | A windowed watchdog with a key-protected register interface. A 12-bit down-counter clocked by a prescaled tick derived from PCLK; start, unlock, refresh and relock key values; prescaler, reload, window and early-warning registers that update through busy flags and take effect at stated later events; stated outcomes for a refresh outside the window and for a refresh while a previous refresh is pending; an early-warning interrupt; a reset-request output held until a stated clear; a sticky reset-cause register; a debug freeze input. Pins: `rst_req_o`, `freeze_i`, `IRQ`. Mechanisms: (C) reconfiguration while the counter runs, (G) shadow registers that load at a later event, (F) a counter where reload and count can land on the same edge. Interaction points: a prescaler write completes in the middle of a division; a window write lands on the edge the counter reaches the window value; a refresh is issued on the edge a reload update completes; the freeze input rises while a busy flag is set. |
| 14 | `gen_r14_opus`, `gen_r14_fable` | `gen_timer` | A general-purpose timer in the style of a microcontroller timer: 32-bit counter, 16-bit prescaler; up, down and center-aligned modes; 4 channels, each capture or compare/PWM; capture input filter (programmable sample count) and edge select; preload (shadow) registers applied at the update event; software update event; one-pulse mode; per-channel flags, write-1-to-clear, with overcapture flags; interrupt enables. Pins: `cap_i[3:0]`, `pwm_o[3:0]`, `IRQ`. |
| 15 | `gen_r15_opus`, `gen_r15_fable` | `gen_timer` | A general-purpose timer in the style of a microcontroller timer: 32-bit counter, 16-bit prescaler; up, down and center-aligned modes; 4 channels, each capture or compare/PWM; capture input filter (programmable sample count) and edge select; preload (shadow) registers applied at the update event; software update event; one-pulse mode; per-channel flags, write-1-to-clear, with overcapture flags; interrupt enables. Pins: `cap_i[3:0]`, `pwm_o[3:0]`, `IRQ`. Mechanisms: (G) shadow registers that load at the update event, (C) reconfiguration while counting, (B) capture inputs judged through a synchronizer and a filter. Interaction points: a preload write lands on the update-event edge; the direction changes at a center-aligned turnaround on the same edge as a compare match; a capture edge arrives on the edge the filter length is changed; a software update event and an overflow land on the same edge. |

Rounds 4 and 5 (run of 2026-11-14) use their own generator prompts, `prompts/can.md` and `prompts/i2s_tdm.md`, and selection instead of the TOO EASY retry (see `reports/Runner selection fixes.md`). Both rounds run at the same time; that run's Terra cap is $8, counted over `results/gen/run2` only.

Rounds 6 and 7 (run3 of 2026-11-15) use `prompts/rtc.md` and `prompts/onewire.md`, with the same selection rules as rounds 4 and 5. Both rounds run at the same time; run3's Terra cap is $14, counted over `results/gen/run3` only.

Rounds 8 to 15 (hard_ab A/B test, 2026-12-04; `experiments/hard_ab/PREREG.md`) are 4 products x 2 prompt arms. Even rounds are arm A (`generate_prompt.md`, product paragraph only), odd rounds arm B (`prompts/hard_v2.md`, full brief). They run with `--stop-after install` and `"hold": True`, so each seed stops at stage `held` after install: no probes, no selection, no final solve, no Terra spend from the runner.

## Generator sandbox (one folder per seed: `experiments/gen_designs/sandboxes/<seed>/`)

- `TASK.md`: the generator prompt with `{SEED}`, `{TOP}`, `{BRIEF}` filled in.
- `examples/`: copies of `designs/ef_gpio8/spec.md`, `diff.json`, `meta.json` (no RTL).
- `references/`: `uart_spec.md`, `i2c_spec.md`, `ac97_spec.md` copied from `designs/ef_uart`, `designs/oc_i2c`,
  `designs/oc_ac97` (specs only, no RTL).
- `check.sh`: runs in the container with the sandbox mounted read-only as `designs/<seed>` and `scripts/` read-only,
  writing to a temp dir inside the container. It reports, in this order, stopping at the first failure: Icarus
  compile, Verilator lint (errors fail; warnings listed), Yosys synthesis of `{TOP}`, golden-vs-golden differential
  check under `diff.json`, then `build_tasks.py` with a caught-bug count and survivors grouped by bug type and line.
  Pass = all steps clean and at least 40 caught bugs. Exit code 0 only on pass. Keep its output under 150 lines.
  Timeout 20 minutes.

Run the generator as:

```
cd <sandbox> && caffeinate -i claude -p "$(cat TASK.md)" --model <opus|fable> --effort xhigh \
  --restricted --tools "Read,Write,Edit,Bash" --allowedTools "Bash(./check.sh)" \
  --permission-mode dontAsk --strict-mcp-config --disable-slash-commands \
  --no-session-persistence --output-format json
```

Check in the smoke test that these flags do what they should (file tools confined to the sandbox, Bash limited to
`./check.sh`, no hooks, plugins, memory or CLAUDE.md loaded, subscription auth). Adjust flags if needed and record
what you used. Timeout 90 minutes per generator call. Record model id, duration and usage from the JSON output.
Abort the run if `--model fable` does not resolve to Fable 5.2.

## Per-design pipeline

1. **Generate**: first call with `TASK.md`.
2. **Gates**: run `check.sh` yourself (not trusting the generator's claim). On failure, call again with
   RETRY: GATES and the output. At most 3 gate retries; still failing = design dropped, logged.
3. **Install**: copy `{SEED}.v`, `spec.md`, `diff.json`, `meta.json` to `designs/<seed>/`; build tasks to
   `tasks_gen/<seed>/`.
4. **Probe** (Terra, 4 suites, results in `results/gen/probe/`): ask + grade.
   - If any probe checks failed on the golden design, call RETRY: SPEC DISPUTES with each failing check's assertion
     message, expected and actual value (from the grade output), then re-gate and re-install. At most 1 per design.
   - If the mean strict score is 75% or higher, call RETRY: TOO EASY with the mean caught percentage, then re-gate,
     re-install and re-probe. At most 2 per design.
   - Log every probe score. Probe suites are never used in the final scores.
5. **Final solve** (fresh, 8 suites per solver, results in `results/gen/final/`):
   - Terra: `run_testgen.py ask --mode suite --samples 8`.
   - Opus and Fable: `claude -p` with `--restricted --tools ""`, `--system-prompt` set to `run_testgen.SYSTEM`, the
     user prompt from `run_testgen.build_prompt` exactly as Terra gets it, `--effort medium` (Terra runs at medium),
     no session persistence, JSON output. Write their answers in `run_testgen.py`'s answers.jsonl and config.json
     format in a run dir of their own, so `run_testgen.py grade` grades them unchanged. Timeout 20 minutes per call.
   - Grade all three with 40 hidden bugs.

Order: finish round 1 completely (both designs through step 5) before round 2, so a partial night still gives
complete results. Run at most 3 Claude calls at once.

## Limits and failures

- Plan usage limit hit (error in `claude -p` JSON or exit status): wait 30 minutes, retry, at most 8 waits per
  night. Then stop and report.
- Any single step failing 3 times: drop that design, log why, continue with the next.
- All state in `experiments/gen_designs/state.json` so the runner resumes where it stopped. Append to
  `experiments/gen_designs/log.txt` with timestamps.

## How to run it

1. Build `experiments/gen_designs/runner.py` (and `check.sh` template, prompt filling, Claude call wrapper) as one
   resumable script that chains every step.
2. **Smoke test** on one throwaway seed (`gen_smoke`, round 1 brief, Opus, `--effort medium`): generate, gate, install,
   1 Terra probe suite, 1 suite per solver, grade. Confirm every check in the generator section and that Claude
   answers grade unchanged. Note durations and usage. Delete `designs/gen_smoke` and `tasks_gen/gen_smoke` after.
3. Launch the full run detached with `nohup caffeinate -i python3 experiments/gen_designs/runner.py ... &` so it
   survives this session ending. Confirm the first generator call started, then monitor until done if you can.

## Morning report (`experiments/gen_designs/REPORT.md`, written by the runner, short, no em dashes)

- One table: design x (lines, gate retries, caught bugs, probe scores, final strict and partial for Opus, Fable,
  Terra).
- Own design vs other model's design, for Opus and Fable.
- Hard designs: those where Terra's final strict mean is under 50%.
- Likely spec errors: checks that failed on the golden design for 2 or more solvers on the same behavior, listed
  with the assertion messages. These are unaudited; a low score is not trusted until audited.
- Dropped designs and why. Terra spend. Claude usage per call (tokens, minutes). Exact flags used.
