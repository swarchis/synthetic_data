# Proposal 2: sub-cycle reset pulses in the differential check

Status: approved 2026-12-01 and made (scripts/diff_test.py; used by timing-grader 0.2.2). Results at the end.

## Why

Red team round 2 (sim agent) found `syncrst`: the SPI fix with two internal timers reset synchronously
(`always @(posedge clk) if (!rst_n)`) instead of asynchronously as the spec requires ("while PRESETn = 0,
every register holds its reset value"). It scores 1 under the hardened grader (4 salts, long runs, scenarios):
diff_test drives PRESETn only at falling edges and holds it for whole cycles, so every reset spans a rising
edge and a synchronous reset looks identical. The difference shows only for a reset pulse that starts and ends
between two rising edges: the golden resets, the candidate does not. Converting async resets to sync is a
plausible change during timing work (it is the common FPGA style), so the check should see it.

## Change (opt-in; nothing changes unless diff.json has "reset": {"subcycle_rate": p} with p > 0)

`scripts/diff_test.py`, about 15 lines: in a cycle where no reset is active and the run has started, with
probability p, after the inputs are applied at the falling edge, wait a quarter period, drive the reset active,
wait another quarter period, release it (both before the next rising edge), then continue as usual (compare at
ReadOnly). Golden and candidate get the same pulse; the comparison after it is unchanged. The driver's state
(ApbDriver, ApbWaitDriver) is reset as for a normal reset.

## Use

The timing grader would set "subcycle_rate" in a dedicated extra check (like the long runs), so the main
stimulus stays as it is. Verification before use: default mode unchanged (same 128-job old-vs-new comparison
as for the wait mode); with the option on, golden vs golden passes on every design, and syncrst fails.

## Result (2026-12-01)

As built: diff.json "reset": {"subcycle_rate": p}. In a cycle after the first reset with no reset active and the
APB bus idle (PSEL = 0), with probability p (own random generator) the reset is driven active 1/8 period after the
falling edge and released at 3/8, before the compare and the next rising edge; then the APB driver is reset (init
writes replay). Harness error if no pulse fires in a run, or without a clock, a reset and an APB bus without wait
states. Pulsing only in idle-bus cycles keeps every APB transfer whole.

- Default mode unchanged: committed vs new diff_test.py on 128 jobs (33 goldens, 95 random bug tasks): identical
  status, run lists and first mismatch on 128/128. A reviewer also found the input-change logs byte-identical with
  the key absent and with rate 0 (3 designs, 2 runs x 3000 cycles each).
- Goldens and given files: all 12 goldens and all 55 given files pass with pulses (rate 0.01), on the RTL and on
  the netlist (the iCE40 cell models reset asynchronously like the RTL): the 0.2.2 GATE 3 regrade ran the pulse
  check on every reference and given file (GATE3.md).
- Mutation study: 259 mutants, one per async-reset block of the 12 goldens, turned into `always @(posedge clk)`.
  The plain check (each design's base run count, 5 to 16) catches 36 (flops that drive an output show the late
  reset in the first reset cycle); one pulse check at rate 0.01 catches 189, a superset. Of the other 70, rates
  0.003, 0.03 and 0.1, a second salt at 0.01 and long runs at 0.01 catch 7 more; pulses at rate 0.003 inside the
  directed scenarios of those designs catch none (two 200-cycle timer scenarios fired no pulse, a harness error,
  not a catch; an earlier count of 8 included one). 63 survive every variant: 5 input synchronizers, and
  counters, timers, shift registers, FIFO memories and configuration latches. Whether they are observable is not
  checked; one is (below).
- syncrst (the red-team control) needs a directed scenario to be caught reliably: its deselect timer keeps
  counting through a pulse, which matters only if a new command starts during the deselect window. The generic
  pulse check fails it on 1 or 2 of 8 runs on 4 of the 7 SPI task salts (and on the red-team task) and never on
  the other 3, even at rates 0.05 and 0.2. SPI scenario deselect_after_reset (short reads back to back at DIV 63
  with CSD 15, pulses at 0.0007) fails it on 7 of 8 runs on each of two test salts and on the red-team task; the
  golden, the 7 given files and every other control pass it. Its ival timer is not observable (every accepted CMD
  write clears it).
- The 0.2.2 code review found a second case: gen_r3_opus with its dead-time block (mutant m05_L955, one of the 63)
  made synchronous scores 1 on tm_timer_easy_50b3a6ef under the final 0.2.2 (every check passes; Fmax 45.24 vs
  target 39.02). Timer scenario deadtime_after_reset (channel 0 in PWM mode 1 with complementary output and the
  maximum dead time, read-only traffic, pulses at 0.002) fails it on 8 of 8 runs on 3 salts; the golden, both
  given files and the pilot's passing design pass. Added to both gen_r3_opus tasks.
- Grader 0.2.2 adds one pulse check per task (PULSES, rate 0.01, the design's run count, its own salt), run on the
  RTL and on the netlist, skipped in APB wait mode. Directed reset scenarios exist only for gen_r2_opus (SPI) and
  gen_r3_opus (timer); in the other 10 designs a single-block conversion like these may pass (open item).

