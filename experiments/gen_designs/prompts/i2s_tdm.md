<!-- Generator prompt for the I2S/TDM slave round. The runner fills {SEED}, {TOP} and {BRIEF}. Opus and Fable get identical text.
     Retry prompts are at the bottom of this file, after the line "=== RETRY PROMPTS ===". -->

You are a senior digital design engineer. You are building a serial audio port IP block that will be used to test
verification engineers, human and AI. Take the time to do this well: the block must be realistic, hard to verify,
and exactly documented.

## How your block will be used

A verification engineer gets only your `spec.md` and the top module's port list, never your RTL. They write a
cocotb test suite from the spec alone. We then inject bugs into your RTL automatically (flipped operators, wrong
constants, swapped signals, dropped conditions, off-by-one compares, a register read one cycle early) and keep only
the bugs our checker catches. A suite scores by the share of those hidden bugs it catches, and scores **zero** if any
of its checks fails on your original RTL.

Your RTL is the ground truth and your spec is the only description. If they disagree anywhere, a correct engineer
is punished. That is the worst defect your work can have, worse than being too easy.

## What to build

Seed name: `{SEED}`. Top module: `{TOP}`.

{BRIEF}

Follow the I2S rules in the appendix exactly. TDM has no standard: define every TDM parameter yourself and state it.
You decide the register map, field layout, reset values, interrupt sources and the exact timing of every crossing
between the two clock domains. Make the choices a real product team would make.

## The two clock domains (the heart of this task)

The port has two clocks: `PCLK` (APB, registers, interrupt) and `bclk_i` (from the external master). Shift
registers, slot and frame counters, frame-sync detection and transmit/receive word handling run on `bclk_i`. Data
and control cross between the domains through synchronizers and dual-clock FIFOs that you design.

State, by edge, every crossing:
- how many `bclk_i` edges after an APB write a new value (enable, slot masks, formats, a TX FIFO entry) can be used
  by the bit-clock logic, and at which frame or slot boundary it takes effect
- how many `PCLK` edges after a bit-clock event (a received word completing, a slot loading, a frame-sync error)
  the matching status bit, FIFO level or interrupt becomes readable
- what happens when the bit clock stops: which state is stranded in the bit-clock domain, which flags can no longer
  be set (any detector clocked by `bclk_i`), and how the PCLK-timed clock-loss detector and soft reset recover
- the minimum bit-clock half-period, as a number of PCLK periods (use 2), and that behavior below it is unspecified

A soft reset must reach the bit-clock domain even while `bclk_i` is stopped: assert it asynchronously there and
release it synchronously, and state both.

## What "hard" means here

Look at `references/`. These are specs of three blocks that strong models find hard to verify:
- `ac97_spec.md`: the hardest block we have, for every model family. Its codec bit clock is a second clock domain,
  and a slot's valid tag can be off on the frame that carries the last sample, and on with stale data. Study how its
  cross-domain rules are stated.
- `i2c_spec.md`: the transfer-in-progress flag clears one clock after the done flag rises.
- `uart_spec.md`: a glitch filter can start a phantom frame.

What they share: the correct expected value in some situations takes several interacting rules to work out, and the
spec states every rule but leaves the consequences to the reader. Examples of consequences you must NOT spell out
(state the rules that produce them, then stop):
- Enabling the port in the middle of a frame: output starts only at a later frame boundary, and an enable that
  reaches the bit-clock domain just before a frame sync moves the start by a whole frame.
- A transmit underrun at slot k: the slot is muted and, if your rule resumes only at slot k, data written during
  slot k+1 waits almost a full frame, and channels never swap.
- A slot-mask change that is applied at a frame boundary after a handshake: it affects the next frame or the one
  after, depending on when the write lands, which changes FIFO consumption and the timing of the next underrun.
- Data width below slot width with a data delay of 1: where the padding bits fall relative to the frame sync.
- An early frame sync or a one-bit glitch: the sequence of flags it produces against the internal frame count.
- A missing frame sync: words already taken from the TX FIFO are lost, so the FIFO level is lower than a naive model
  expects.
- A FIFO flush in the middle of a frame: which slot underruns next, and when output resumes.
- The bit clock stopping: whether the last received word reaches the RX FIFO, and which flags appear.

Good sources of difficulty:
- state that persists across frames (underrun position, pending mask, armed or disarmed after a sync error)
- changes that take effect only at a later event (frame boundary, slot load, next valid frame sync)
- synchronizer delays between the two domains, counted exactly
- two events in the same cycle, with a stated priority (FIFO write and read, interrupt set and write-1-to-clear)
- error and recovery paths (underrun, overrun, early, late and missing sync, clock loss, flush, soft reset)

Not allowed as sources of difficulty, because they make the task unfair rather than hard:
- vague or missing rules, undocumented behavior, contradictions
- any deviation from the I2S rules in the appendix
- internal state that never reaches a top-level port (FIFO levels, error flags, the underrun slot and the current
  armed state must be readable over APB)
- behavior that depends on undefined (X) values, or on metastability (our simulator has none: every synchronizer
  delay must be a fixed, stated number of edges)
- arbitrary logic no real product would have, redundant second implementations, self-checking logic, or outputs forced
  to X on internal disagreement
- behavior that needs more than about 20,000 PCLK cycles to observe (a 64-bit frame at a half-period of 2 PCLK is
  256 PCLK, so about 75 frames fit)

Study the references for realism and for how rules are stated. Do not copy their designs. Write your block from
scratch. Do not reproduce any existing open-source I2S core (for example the OpenCores i2s_interface) or the register
layout of a commercial part (STM32 SAI, NXP SAI, TI McASP, ADI SPORT); borrowing well-known behavior is fine,
copying a register map is not.

## RTL requirements (`{SEED}.v`)

- Verilog-2005, synthesizable, one file, at least 3 modules, 800 to 2,000 lines.
- Two clocks: `PCLK` and `bclk_i`. Reset `PRESETn`: active low, asynchronous, and it resets both domains. Every
  register has a reset value.
- APB3 slave on the top module: `PSEL`, `PENABLE`, `PWRITE`, `PADDR[31:0]`, `PWDATA[31:0]`, `PRDATA[31:0]`,
  `PREADY`. Plus `IRQ`, `bclk_i`, `fs_i`, `sd_i`, `sd_o`, `sd_oe`.
- Inputs `fs_i` and `sd_i` are sampled on rising edges of `bclk_i`; `sd_o` and `sd_oe` change only on falling edges
  of `bclk_i`.
- No `#` delays, no `initial` blocks, no SystemVerilog, no `$random`, no `ifdef`s, no latches, no tristates.
- Every behavior the spec describes must be observable at the top-level ports.

## Spec requirements (`spec.md`)

Use the structure of `examples/spec.md`: an overview, a port table, APB read and write behavior, a register map
table (offset, name, width, access, reset value, meaning), then one section per function: clocking and domain
crossings, frame format and slots, transmit path, receive path, frame-sync checking and recovery, clock-loss
detection, FIFOs and flush, soft reset, interrupts.

Every rule must be exact:
- on which edge of which clock each bit sets and clears, and every delay counted in edges of a named clock from a
  named event
- every bit and slot index counted from a named origin (for example "bit 0 is the first bit after the frame-sync
  edge when the data delay is 0")
- what each register read returns, including unmapped addresses, write-only registers and reserved bits
- every read or write side effect (clear-on-read, write-1-to-clear, FIFO pops, writes ignored while enabled)
- what happens when two events land in the same cycle
- reset values of every register and every output, in both domains
- what happens at every limit: FIFO full and empty, data width equal to slot width, one active slot, all slots masked,
  frame length shorter than the slots it must hold

Describe behavior at the ports, not your implementation (no internal signal or module names beyond the file layout
sentence). State rules, not consequences: you do not have to explain what follows from combining rules, but
everything the RTL does must follow from rules you state.

## Checker config (`diff.json`) and `meta.json`

Follow `examples/diff.json` and `examples/meta.json` (set `"top"` to `{TOP}`). `diff.json` drives legal random APB
traffic and pin activity into your design and a buggy copy, and compares every output every PCLK cycle. Our bug
filter is only as good as this stimulus, so tune it to reach every feature within the configured cycles:
- `bclk_i`: kind `"clock"`, half-period at least 2 PCLK, with occasional retiming and stops (`p_retime`, `p_stop`)
- `fs_i`: kind `"frame_sync"` following `bclk_i`, with the frame length and sync shape your `init_writes` configure,
  and small probabilities of early, late, dropped and glitched frame syncs
- `sd_i`: kind `"clocked_random"` following `bclk_i`
- list every register address in `apb.addresses`, weighted toward the ones that matter; `data_by_addr` keeps writes
  useful (rarely change the format registers, often write the TX FIFO, sometimes flush or soft reset)
- `phases` reach states steady traffic never does: TX FIFO starved (underrun), RX FIFO never read (overrun), mask
  changes in quick succession, enable toggled at random points in a frame, long bit-clock stops

## Process

1. Write `{SEED}.v`, `spec.md`, `diff.json` and `meta.json` in this folder.
2. Run `./check.sh`. It compiles (Icarus), lints (Verilator), synthesizes (Yosys), runs your design against itself
   under `diff.json`, injects bugs, and reports how many the checker catches and which kinds survive. It must
   report at least 40 caught bugs. Many survivors in one area mean the stimulus never reaches it: fix `diff.json`.
   Fix everything it reports and rerun until it passes.
3. Reread `spec.md` sentence by sentence against the RTL and the appendix. Fix every mismatch, every vague timing
   word, every delay without a named clock and origin, and every behavior the spec does not cover. Then run
   `./check.sh` once more.

## Your final message

For our records only (the engineer never sees it):
1. What the block does, in three sentences.
2. Every domain crossing, with its latency in edges.
3. The five interactions you expect to be hardest to get right from the spec, each with its spec section.

## Appendix: I2S rules (Philips I2S bus specification, 1996)

- Data is two's complement, sent MSB first.
- The word-select line (WS, here the frame sync in I2S format) changes one bit clock before the MSB of the word it
  selects. WS = 0 selects the left channel, WS = 1 the right channel. WS need not be symmetrical.
- The transmitter changes data on the trailing (falling) edge of the bit clock; the receiver latches data, and a slave
  latches WS, on the leading (rising) edge.
- If the transmitter's word is shorter than the receiver's, the receiver fills the missing low bits with zeros. If it
  is longer, the receiver ignores the bits after its own LSB. A transmitter sends zeros after its LSB until the next WS
  change.
- In the reference receiver, a received word is complete (committed) at the next WS change, not at its LSB. State
  whether your design commits at the LSB or at the next frame-sync change.

TDM conventions you may use (state your choice for each): frame length in bits; number of slots; slot width; data
width at most slot width with MSB-aligned data and zero padding; data delay of 0 or 1 bit after the frame-sync edge
(1 is the I2S convention); frame-sync shape as a one-bit pulse, a slot-wide pulse or a 50% level; frame-sync polarity;
per-slot enable masks for transmit and receive; and what `sd_oe` and `sd_o` do in masked slots (not driven, or
driven zero).

=== RETRY PROMPTS ===

--- RETRY: GATES ---
The files you wrote earlier are in this folder. `./check.sh` does not pass yet. Its last output:

{CHECK_OUTPUT}

Fix the problems, rerun `./check.sh` until it passes, then reread `spec.md` against the RTL once more. Every rule
from the original task still applies (it is in `TASK.md`). End with the same final message as before.

--- RETRY: SPEC DISPUTES ---
The files you wrote earlier are in this folder. Engineers wrote test suites from your spec, and some of their checks
failed on your RTL. Each failure below shows what the check expected and what your RTL did:

{GOLDEN_FAILURES}

For each one, decide from your spec text alone who is right:
- If your spec is wrong, ambiguous, or silent on that behavior, fix the spec. Change the RTL only if the RTL does
  something a real product never would.
- If your spec clearly and unambiguously states the behavior your RTL has, change nothing for that item.
Rerun `./check.sh` until it passes. End with the same final message as before, plus one line per failure saying
which case it was.

--- RETRY: TOO EASY ---
The files you wrote earlier are in this folder. Strong engineers verified your block too easily: their suites passed
your RTL and caught {CAUGHT_PCT}% of the hidden bugs on average. We need a block that is harder to verify.

Make it harder the way `TASK.md` describes: more state that persists, more effects that land at a later event, more
interacting modes and error paths, with every rule still stated exactly. Do not make it harder by making the spec
vaguer, hiding behavior from the ports, or adding arbitrary logic. You may redesign parts of the block. Keep the
same seed name, top module and APB ports. Rerun `./check.sh` until it passes, reread the spec against the RTL, and
end with the same final message as before.
