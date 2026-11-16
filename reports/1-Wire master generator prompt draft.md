# 1-Wire master generator prompt (draft)

Draft for the gen_designs runner. Not tested: no generator has run it, and nothing here has been simulated. Every tick count below is arithmetic on the sources, not a measurement.

## How to use it

- Part 1 is the round's **brief** (goes in RUN_OVERNIGHT.md, which the runner checks against, and fills `{BRIEF}`).
- Part 2 is the file to save as **`experiments/gen_designs/prompts/onewire.md`**: everything from the `<!--` comment line through the end of the TOO EASY retry prompt. It keeps the runner's placeholders (`{SEED}`, `{TOP}`, `{BRIEF}`) and the three retry prompts word for word from `prompts/can.md`, so the runner's prompt checks pass. Only "What to build", "What hard means", the RTL, spec and checker requirements, and the appendix are 1-Wire specific.
- The proposed ROUNDS entry is at the very end, after Part 2. Do not copy it into `onewire.md`: text after the TOO EASY header would become part of that retry prompt.
- Rule sources: `research_notes/Hard peripheral design lineup/onewire_verified.md` (AN126 via a mirror, DS2482-100 datasheet, AN120). The DS1WM datasheet was not read.

Choices in this draft that are mine, not from the sources. Change them before running if you disagree:
1. **The bus model is inside the block** (as in the CAN round). `ow_i` is the level driven by everything else on the wire, and the block ANDs in its own pulldown: `bus = ow_i AND NOT(ow_oe AND NOT ow_o)`. This makes the design behave the same whether the testbench feeds back its own drive (`ow_i = !(ow_oe & !ow_o) & slave_release`, as the lineup report proposes) or not, and it lets the diff checker drive `ow_i` as a free slave-only input.
2. **Two divisors, one per speed.** Tick = (DIV_STD + 1) PCLK at standard speed and (DIV_OD + 1) PCLK at overdrive. The standard table is AN126's microseconds as ticks (1 tick = 1 us), the overdrive table is AN126's overdrive microseconds x 4 (1 tick = 0.25 us, as in AN126's own code). Real timing needs DIV_STD + 1 = 4 x (DIV_OD + 1); tests can set both to 0 to save cycles. This is physically honest and adds a "which divisor applies when" rule.
3. **Overdrive A and E from Table 2** (1.0 us each, 4 ticks), not AN126's code (1.5 and 0.75). Short check at DS2482's tSI (8 us standard, 0.75 us = 3 ticks overdrive).
4. **Recovery wait for filtered high before every slot, with a stuck-low timeout.** Not a DS2482 rule (DS2482 is self-timed). It is our design choice and the main M2 source: at small divisors the sync plus filter delay exceeds D, so it stretches write-0 slots even with no slave holding the line.
5. **Features added for size**: 4-entry TX and RX byte FIFOs with a block-transfer byte count, a Dallas CRC-8 accumulator, active pullup on `ow_o`, an abort command, a command-rejected flag. Triplet is kept; the DS1WM search-accelerator packing is dropped.
6. **ow_i stimulus kind**: `steady` with `values` (mostly 1) plus phases (see the checker section). Random noise every cycle would only produce timeouts.

---

## Part 1: brief

A 1-Wire bus master with an APB interface, following the semantics of Maxim's DS1WM and DS2482 with its own register layout. Standard and overdrive speed, each with its own clock divisor; bus reset with presence detect and short detect; single-bit, write-byte and read-byte commands; a block-transfer command that moves a programmed number of bytes through 4-entry TX and RX FIFOs; a search Triplet command (two read slots and one direction write slot, with the direction result reported); a 2-flop synchronizer and a programmable glitch filter on the bus input, with every sample taken from the filtered level; a recovery wait for the bus to be high before each slot, with a programmable stuck-low timeout; strong pullup output armed by a configuration bit that clears itself; active pullup on the bus output; a configuration register that accepts a write only when its upper nibble is the complement of its lower nibble; a Dallas CRC-8 accumulator over transferred bytes; abort; busy, presence, short, timeout, command-rejected and FIFO status with write-1-to-clear flags and interrupt enables. Pins: `ow_o`, `ow_oe`, `ow_i`, `spu_o`, `IRQ`. The block contains a model of the open-drain wire: it sees the AND of `ow_i` and its own pulldown.

---

## Part 2: generator prompt

<!-- Generator prompt for 1-Wire master rounds. The runner fills {SEED}, {TOP} and {BRIEF}. Opus and Fable get identical text each round.
     Retry prompts are at the bottom of this file, after the line "=== RETRY PROMPTS ===". -->

You are a senior digital design engineer. You are building a 1-Wire bus master IP block that will be used to test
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

Follow the 1-Wire rules exactly as summarized in the appendix at the end of this file. Do not change any protocol
rule or tick count in the appendix. Where the appendix says a choice is open, choose one, state it in the spec, and
implement it. You decide the register map, field layout, reset values, interrupt sources, command encoding and the
exact timing of everything the appendix does not fix (when a status bit becomes readable, when a written register
takes effect, what a write while busy does). Make the choices a real product team would make.

## What "hard" means here

Look at `references/`. These are specs of three blocks that strong models find hard to verify:
- `i2c_spec.md`: every model family scores low on it. The master's input filter stretches each bit, so the real bus
  speed differs from the naive formula, and the transfer-in-progress flag clears one clock after the done flag rises.
  Both follow from stated rules; neither is spelled out.
- `uart_spec.md`: a glitch filter can start a phantom frame; lowering the prescaler below the running counter stops
  all ticks.
- `ac97_spec.md`: a slot's valid tag can be off on the frame that carries the last sample, and on with stale data.

What they share: the correct expected value in some situations takes several interacting rules to work out, and the
spec states every rule but leaves the consequences to the reader. The 1-Wire protocol itself has few rules, so in
this block the interactions live in the master's sampling machinery: every decision is made on a bus level that has
passed through a synchronizer and a filter, counted against the block's own tick, and gated by a recovery wait.
Examples of consequences you must NOT spell out in the spec (state the rules that produce them, then stop):
- A presence pulse that ends a few PCLK cycles before the nominal presence sample tick can still read as present,
  because the sample is taken from the filtered level, which lags the pin.
- At small divisors the synchronizer and filter delay is longer than the write-0 recovery time, so the recovery wait
  stretches every write-0 slot; a byte's length depends on its bit values and on the filter setting, not 8 x slot.
- A slave that holds the line low after a slot delays the next slot, and every later status edge and the IRQ shift
  with it; past the timeout the command ends with a different set of flags.
- A short at the short-check point gives a short flag and no presence, and decides how long the reset stays busy.
- Strong pullup armed before a write byte rises at a cycle set by the last slot and the recovery rule, and falls on
  the next command; armed before a command it does not apply to, it stays armed or clears, per your rule.
- Lowering a divisor below the running prescaler count in the middle of a slot either ends the tick early or stalls
  it until the counter wraps, depending on whether the compare is equality or >=.
- A triplet on a line held low reads 0 and 0, so the direction input decides the written bit and DIR.
- A speed or divisor write that lands while a command runs is ignored, deferred, or applied mid-slot, per your rule,
  and the remaining slots follow from that.
- A block transfer that finds the TX FIFO empty, or the RX FIFO full, at a byte boundary.

Good sources of difficulty, beyond the protocol itself:
- status that becomes readable a stated number of clocks after the bus event that sets it
- register writes that take effect only at a later event (a speed change at the next command, strong pullup arming
  at the last slot of the next eligible command, a divisor change at the next tick)
- two events in the same cycle, with a stated priority (a command write and the end of the previous command, a FIFO
  read and a byte being stored, a flag set and its write-1-to-clear, an abort and a slot boundary)
- error and recovery paths (stuck-low timeout, short, FIFO overrun and underrun, abort mid-slot, abort during strong
  pullup, a rejected configuration write)

Not allowed as sources of difficulty, because they make the task unfair rather than hard:
- vague or missing rules, undocumented behavior, contradictions
- any deviation from the 1-Wire rules and tick counts in the appendix
- internal state that never reaches a top-level port (the busy state, the presence and short results, the triplet
  bits, the CRC accumulator, FIFO levels and the filtered bus level must all be readable over APB)
- behavior that depends on undefined (X) values
- arbitrary logic no real product would have, redundant second implementations, self-checking logic, or outputs forced
  to X on internal disagreement
- behavior that needs more than about 20,000 cycles to observe (at divisor 0, a bus reset plus one byte must take
  under 2,000 PCLK, and a reset plus a search ROM command plus 64 triplets at overdrive must fit in 20,000 PCLK; the
  appendix gives the tick counts)

Study the references for realism and for how rules are stated. Do not copy their designs. Write your block from
scratch. Do not reproduce any existing open-source 1-Wire core (for example sockit_owm or the OpenCores 1-Wire
masters) or the register layout of any commercial master (DS1WM, DS2482, DS2480B); borrowing well-known behavior is
fine, copying a register map is not.

## RTL requirements (`{SEED}.v`)

- Verilog-2005, synthesizable, one file, at least 3 modules, 900 to 2,000 lines. Separate at least the input path
  (synchronizer and filter), the slot engine, and the APB register block.
- One clock `PCLK`. Reset `PRESETn`: active low, asynchronous. Every register has a reset value.
- APB3 slave on the top module: `PSEL`, `PENABLE`, `PWRITE`, `PADDR[31:0]`, `PWDATA[31:0]`, `PRDATA[31:0]`,
  `PREADY`. Plus `IRQ`, `ow_o`, `ow_oe`, `ow_i` and `spu_o`.
- Pins: the master pulls the wire low with `ow_oe = 1, ow_o = 0`; it releases with `ow_oe = 0`; it may drive high only
  for active pullup, with `ow_oe = 1, ow_o = 1`. `ow_i` is the level driven by every other device on the wire,
  1 = released. `spu_o` is 1 while the strong pullup is on. The spec states every output value in every state.
- The bus: the block contains a model of the open-drain wire, `bus = ow_i AND NOT (ow_oe AND NOT ow_o)`, so it always
  sees its own pulldown, whether or not the testbench also feeds it back into `ow_i`. The bus passes through a 2-flop
  synchronizer and then a filter with a programmable length, both clocked by PCLK. Every decision (presence, short,
  read samples, the recovery wait, the timeout, the readable bus level) uses the filtered value. The spec states the
  exact filter rule and the delay in PCLK cycles from a change on `ow_i` to the filtered value changing.
- The tick: tick = (DIV + 1) PCLK, with DIV_STD used at standard speed and DIV_OD at overdrive. All slot timing is
  counted in ticks. The spec states which compare ends the prescaler count (equality or >=) and what a divisor
  write does while the count is running.
- No `#` delays, no `initial` blocks, no SystemVerilog, no `$random`, no `ifdef`s, no latches, no tristates.
- Every behavior the spec describes must be observable at the top-level ports.

## Spec requirements (`spec.md`)

Use the structure of `examples/spec.md`: an overview, a port table, APB read and write behavior, a register map
table (offset, name, width, access, reset value, meaning), then one section per function: timebase and divisors,
input synchronizer and filter, slot timing, bus reset with presence and short detect, bit and byte commands, block
transfer and FIFOs, triplet, recovery wait and timeout, strong and active pullup, speed selection, CRC, abort,
interrupts.

Every rule must be exact:
- on which PCLK edge each bit sets and clears, and every delay in cycles, counted from a named event (for example
  "the PCLK edge on which the prescaler reaches its terminal count for tick I of the reset" or "the APB access phase
  of the command write")
- every tick and bit index you refer to, counted from a named origin (tick 0 of a slot is which edge; bit 0 of a byte
  is the first on the wire)
- which compares are equality and which are >= (prescaler, timeout, FIFO thresholds, byte count)
- what each register read returns, including unmapped addresses, write-only registers and reserved bits
- every read or write side effect (clear-on-read, write-1-to-clear, FIFO pops, writes ignored while busy, a rejected
  configuration write)
- what every write does while a command is running, register by register
- what happens when two events land in the same cycle
- reset values of every register and every output
- what happens at every limit: FIFO full and empty, byte count 0, divisor 0 and maximum, filter 0 and maximum,
  timeout 0 and maximum
- every choice the appendix lists as open

Describe behavior at the ports, not your implementation (no internal signal or module names beyond the file layout
sentence). State rules, not consequences: restate the 1-Wire rules you rely on in your own words in the spec (the
engineer does not have the application notes), but do not explain what follows from combining them, and do not give
worked timelines, waveforms with cycle numbers for combined cases, or byte-length formulas. Everything the RTL does
must follow from rules you state.

## Checker config (`diff.json`) and `meta.json`

Follow `examples/diff.json` and `examples/meta.json` (set `"top"` to `{TOP}`). `diff.json` drives legal random APB
traffic and pin activity into your design and a buggy copy, and compares every output every cycle. Our bug filter is
only as good as this stimulus, so tune it to reach every feature within the configured cycles:
- list every register address in `apb.addresses`, weighted toward the ones that matter
- `data_by_addr` keeps written values useful (divisors 0 to 3, filter lengths across the range, short timeouts, valid
  command codes, configuration bytes with correct complement nibbles most of the time and wrong ones sometimes)
- `init_writes` set small divisors, a filter length and a timeout after each reset
- `ow_i`: use `{"kind": "steady", "init": 1, "p_change": 0.01, "values": [1, 1, 1, 0]}` or similar, so the line is high most of
  the time and low in runs long enough to act as presence pulses, held slots and read zeros
- `phases` reach states steady traffic never does: `ow_i` constant 1 (no slaves), constant 0 (a short and stuck-low
  timeouts), random with `p1` near 0.9 (single-cycle glitches for the filter), command-heavy traffic with few
  register writes so commands complete, and bursts of writes while busy
- random low noise on every cycle only produces timeouts; keep it to one phase

## Process

1. Write `{SEED}.v`, `spec.md`, `diff.json` and `meta.json` in this folder.
2. Run `./check.sh`. It compiles (Icarus), lints (Verilator), synthesizes (Yosys), runs your design against itself
   under `diff.json`, injects bugs, and reports how many the checker catches and which kinds survive. It must
   report at least 40 caught bugs. Many survivors in one area mean the stimulus never reaches it: fix `diff.json`.
   Fix everything it reports and rerun until it passes.
3. Reread `spec.md` sentence by sentence against the RTL and against the appendix. Fix every mismatch, every vague
   timing word, every tick or bit index without an origin, and every behavior the spec does not cover. Then run
   `./check.sh` once more.

## Your final message

For our records only (the engineer never sees it):
1. What the block does, in three sentences.
2. The value you chose for every open choice in the appendix.
3. The five interactions you expect to be hardest to get right from the spec, each with its spec section.

## Appendix: 1-Wire rules (from Maxim/Analog Devices AN126 "1-Wire Communication Through Software" and the DS2482-100 datasheet)

Timebase
- One tick is (DIV_STD + 1) PCLK at standard speed and (DIV_OD + 1) PCLK at overdrive. Standard values below are AN126
  microseconds at 1 tick = 1 us. Overdrive values are AN126 overdrive microseconds x 4 (1 tick = 0.25 us).
- Speed is chosen by a configuration bit. Real-time operation needs DIV_STD + 1 = 4 x (DIV_OD + 1), but the block
  does not enforce it.

Timing parameters, in ticks (standard / overdrive)
- A 6 / 4, B 64 / 30, C 60 / 30, D 10 / 10, E 9 / 4, F 55 / 28, G 0 / 10, H 480 / 280, I 70 / 34, J 410 / 160.
- Short check point SI: 8 / 3 ticks after the master releases the reset pulse.

Primitives (the master's drive, then the next phase starts when the stated ticks have elapsed)
- Write 1: drive low for A, release, wait B. Slot length 70 / 34.
- Write 0: drive low for C, release, wait D. Slot length 70 / 40.
- Read: drive low for A, release, wait E, sample the bus, wait F. Slot length 70 / 36. A sample of 1 reads as bit 1.
  A read slot is a write-1 slot with a sample; a write-1 slot sent while reading is the same waveform.
- Reset: wait G, drive low for H, release, wait SI and sample for a short, wait until I ticks after release and
  sample for presence, then wait until I + J ticks after release. Reset length 960 / 484. A low presence sample means
  a device is present.
- Bytes go least significant bit first, for writes and reads. A read byte is eight read slots; the first bit read is
  bit 0.
- Sample points are the end of the stated tick, judged on the filtered bus level.

Short detect (DS2482)
- A low bus at the short check point sets the short result. When the short result is 1, the presence result is 0.
  Both results are updated on every reset and only on a reset.

Triplet (DS2482 1-Wire Triplet)
- Two read slots, then one write slot. Call the reads id and cmp. (0,0): write the direction input bit. (0,1): write
  0. (1,0): write 1. (1,1): write 1 (no device answered). The reported direction is the bit written. The first read
  result is reported after the first read slot's sample; the second read result and the direction after the second.

Strong pullup (DS2482)
- A configuration bit arms it. It applies to the write-byte and single-bit commands. It turns on at the end of the
  last slot of that command (when the master releases the bus for the last time) and stays on until the next command
  that generates 1-Wire activity, until software clears the bit, or until reset. The bit reads 0 once the strong
  pullup has ended. While it is on, the master does not drive the bus low.
- Active pullup does not apply to the rising edge of a presence pulse or to recovery after a short.

Configuration writes (DS2482)
- The configuration value occupies the low nibble. A write is accepted only if bits 7 to 4 are the ones' complement
  of bits 3 to 0; otherwise it is ignored. Reads return 0 in bits 7 to 4.
- In the DS2482, commands and configuration writes that arrive while a 1-Wire command is running are ignored.

Search ROM (for the stimulus only, the block does not implement the command): the host sends a reset, the byte 0xF0,
then runs 64 triplets. Standard: 960 + 560 + 64 x 210 = 14,960 ticks before stretching. Overdrive: 484 + 296 +
64 x (36 + 36 + 34 to 40) = about 7,700 ticks before stretching.

Open choices you must make and state (the sources do not decide them)
- The filter rule (for example: the filtered level changes when the synchronized level has held a new value for
  FILT + 1 consecutive PCLK cycles), its range, and its reset value.
- The recovery wait: before each slot, the master waits until the filtered bus is high; state whether the next slot
  then starts at once or at the next tick boundary, whether the prescaler runs free or restarts at each slot, and the
  timeout (in ticks, counted from which event, compared with = or >=) after which the command ends with a timeout flag.
- Whether the last slot of a command also waits for the bus high before busy clears.
- Prescaler terminal compare (equality or >=) and when a divisor write takes effect.
- When a speed change takes effect, and what every write does while a command is running (ignored with a rejected
  flag, deferred, or applied).
- Strong pullup armed before a read byte, reset, triplet or block transfer: whether it stays armed, clears, or applies.
  What the strong pullup and active pullup drive on `ow_o`, `ow_oe` and `spu_o`, and for how many ticks active
  pullup lasts.
- Polarity of your presence status bit, and the reset's busy length when a short is found (full reset length or
  ended early).
- Whether the direction result changes on a single-bit command (the DS2482 datasheet contradicts itself on this).
- Block transfer: what happens when the TX FIFO is empty or the RX FIFO is full at a byte boundary (stall, or end
  with an underrun or overrun flag).
- CRC-8 (Dallas, x^8 + x^5 + x^4 + 1, bit-serial, LSB first, register starts at 0): which bytes it covers, and how
  software clears it.
- Abort: at which PCLK the bus is released, what happens to the FIFOs, the strong pullup and the status bits.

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

---

## Proposed ROUNDS entry (not part of `prompts/onewire.md`)

```python
    {"round": 7, "top": "gen_onewire", "pins": "ow_o:out:1,ow_oe:out:1,ow_i:in:1,spu_o:out:1",
     "prompt": "prompts/onewire.md",
     "brief": "<Part 1 paragraph, verbatim>"},
```

Notes: the pins string follows the CAN and I2S entries, which list only non-APB pins (no `IRQ`). Recommended
`ow_i` InputGen kind: `steady` with `values` weighted to 1 (for example `[1, 1, 1, 0]`, `p_change` 0.01), with phases
switching to `const` 1, `const` 0 and `random` with `p1` 0.9. Unverified: whether the runner's prompt checks accept
this file (the structure and retry text match `prompts/can.md`, but no dry run was made), and whether a generator can
reach 900 lines without padding.
