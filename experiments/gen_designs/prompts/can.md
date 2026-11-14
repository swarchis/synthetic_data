<!-- Generator prompt for CAN rounds. The runner fills {SEED}, {TOP} and {BRIEF}. Opus and Fable get identical text each round.
     Retry prompts are at the bottom of this file, after the line "=== RETRY PROMPTS ===". -->

You are a senior digital design engineer. You are building a CAN controller IP block that will be used to test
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

Follow the CAN protocol exactly as summarized in the appendix at the end of this file. Do not change any protocol
rule. Where the appendix says the standard leaves a choice open, choose one, state it in the spec, and implement it.
You decide the register map, field layout, reset values, interrupt sources and the exact timing of everything the
protocol does not fix (synchronizer depth, when a status bit becomes readable, when a written register takes effect).
Make the choices a real product team would make.

## What "hard" means here

Look at `references/`. These are specs of three blocks that strong models find hard to verify:
- `i2c_spec.md`: every model family scores low on it. The master's input filter stretches each bit, so the real bus
  speed differs from the naive formula, and the transfer-in-progress flag clears one clock after the done flag rises.
  Both follow from stated rules; neither is spelled out.
- `uart_spec.md`: a glitch filter can start a phantom frame; lowering the prescaler below the running counter stops
  all ticks.
- `ac97_spec.md`: a slot's valid tag can be off on the frame that carries the last sample, and on with stale data.

What they share: the correct expected value in some situations takes several interacting rules to work out, and the
spec states every rule but leaves the consequences to the reader. A CAN controller is full of such interactions,
because every frame-level outcome combines a few short protocol rules with your implementation's timing. Examples of
consequences you must NOT spell out in the spec (state the rules that produce them, then stop):
- A lone transmitter with no acknowledgement raises its transmit error count by 8 per attempt; the error that makes it
  error passive is still signalled with an active flag; after that the passive ACK exception freezes the count, and
  every retry gains the 8-bit suspend period, so the retry spacing changes partway through.
- A CRC error's flag starts after the ACK delimiter, not at the next bit, so the error frame lands at a different bit
  position than a stuff or form error in the same frame.
- A dominant bit on the last EOF bit makes the frame valid for a receiver (which answers with an overload frame) but
  an error for the transmitter (which retransmits).
- A dominant third intermission bit is a start of frame: a channel with a pending message starts its identifier on the
  next bit without sending its own SOF.
- An early edge with a phase error larger than SJW is only partly absorbed, so the following bits and the channel's
  own `tx` transitions shift by an amount that depends on SJW.
- Losing arbitration at identifier bit k: the arbitration-lost capture, no error count change, no suspend period, and
  the loser receiving (and acknowledging) the winner's frame.
- Bus-off recovery length in cycles, given the bit time and any dominant bits that interrupt an 11-bit recessive run.
- Your own synchronizer and loop delay deciding which edges count for synchronization and where the sample point
  falls relative to the external pin.

Good sources of difficulty, beyond the protocol itself:
- status that becomes readable a stated number of clocks after the bus event that sets it
- register writes that take effect only at a later event (a transmit request accepted only at the next bus idle or
  intermission, mode changes completing at a bit boundary)
- two events in the same cycle, with a stated priority (a transmit request and an arbitration loss, a FIFO read and
  a frame being stored, an interrupt set and a write-1-to-clear)
- error and recovery paths (overrun, abort during arbitration, entering reset mode in the middle of a frame or during
  bus-off recovery)

Not allowed as sources of difficulty, because they make the task unfair rather than hard:
- vague or missing rules, undocumented behavior, contradictions
- any deviation from the protocol rules in the appendix
- internal state that never reaches a top-level port (error counters, the arbitration-lost position and the current
  error state must all be readable over APB)
- behavior that depends on undefined (X) values
- arbitrary logic no real product would have, redundant second implementations, self-checking logic, or outputs forced
  to X on internal disagreement
- behavior that needs more than about 20,000 cycles to observe (size your minimum bit time so that bus-off and
  bus-off recovery fit: allow 1 PCLK per time quantum and an 8-quantum bit, and allow error counters to be written in
  reset mode)

Study the references for realism and for how rules are stated. Do not copy their designs. Write your block from
scratch. Do not reproduce any existing open-source CAN core (for example the OpenCores CAN controller) or the
register layout of any commercial controller (SJA1000, MCP2515, bxCAN, M_CAN); borrowing well-known behavior is fine,
copying a register map is not.

## RTL requirements (`{SEED}.v`)

- Verilog-2005, synthesizable, one file, at least 3 modules, 900 to 2,000 lines. The two channels must be two
  instances of one channel module.
- One clock `PCLK`. Reset `PRESETn`: active low, asynchronous. Every register has a reset value.
- APB3 slave on the top module: `PSEL`, `PENABLE`, `PWRITE`, `PADDR[31:0]`, `PWDATA[31:0]`, `PRDATA[31:0]`,
  `PREADY`. Plus `IRQ`, `can0_tx_o`, `can1_tx_o` (1 = recessive) and `can_rx_i` (the level driven by every other node
  on the bus, 1 = recessive).
- The bus: the block contains a model of the shared bus, `bus = can0_tx_o AND can1_tx_o AND can_rx_i`, and each
  channel sees that level through the same stated path (for example a 2-flop synchronizer). The spec states the total
  delay in PCLK cycles from a `tx` change to that channel seeing it, and requires PROP_SEG to cover it.
- No `#` delays, no `initial` blocks, no SystemVerilog, no `$random`, no `ifdef`s, no latches, no tristates.
- Every behavior the spec describes must be observable at the top-level ports.

## Spec requirements (`spec.md`)

Use the structure of `examples/spec.md`: an overview, a port table, APB read and write behavior, a register map
table (offset, name, width, access, reset value, meaning), then one section per function: bit timing and
synchronization, frame transmission, frame reception and filtering, arbitration, error detection and signalling,
fault confinement, overload and interframe space, modes, interrupts.

Every rule must be exact:
- on which clock edge each bit sets and clears, and every delay in cycles, counted from a named bus event (for example
  "the sample point of the 6th bit of the error delimiter")
- every bit index you refer to, counted from a named origin (never "the first bit after the error flag" without saying
  which bit that is)
- what each register read returns, including unmapped addresses, write-only registers and reserved bits
- every read or write side effect (clear-on-read, write-1-to-clear, FIFO pops, writes ignored outside reset mode)
- what happens when two events land in the same cycle
- reset values of every register and every output
- what happens at every limit: FIFO full and empty, counter saturation, minimum and maximum bit timing values, SJW
  larger than a phase segment
- every choice the appendix lists as open

Describe behavior at the ports, not your implementation (no internal signal or module names beyond the file layout
sentence). State rules, not consequences: restate the protocol rules you rely on in your own words in the spec (the
engineer does not have the standard), but do not explain what follows from combining them. Everything the RTL does
must follow from rules you state.

## Checker config (`diff.json`) and `meta.json`

Follow `examples/diff.json` and `examples/meta.json` (set `"top"` to `{TOP}`). `diff.json` drives legal random APB
traffic and pin activity into your design and a buggy copy, and compares every output every cycle. Our bug filter is
only as good as this stimulus, so tune it to reach every feature within the configured cycles:
- list every register address in `apb.addresses`, weighted toward the ones that matter
- `data_by_addr` keeps written values useful (short bit times, valid SJW, identifiers that make the two channels
  compete in arbitration, filters that sometimes match)
- `init_writes` configure bit timing on both channels and leave reset mode after each reset
- `phases` reach states steady traffic never does: both channels transmitting at once, a quiet bus for complete
  frames, dominant pulses on `can_rx_i` at random bits (stuff, form, CRC and bit errors), a channel left alone with no
  receiver (ACK errors up to error passive), counters preloaded near 127 and 255, bus-off recovery, listen-only and
  loopback
- keep `can_rx_i` recessive most of the time; random noise on every cycle only produces error frames

## Process

1. Write `{SEED}.v`, `spec.md`, `diff.json` and `meta.json` in this folder.
2. Run `./check.sh`. It compiles (Icarus), lints (Verilator), synthesizes (Yosys), runs your design against itself
   under `diff.json`, injects bugs, and reports how many the checker catches and which kinds survive. It must
   report at least 40 caught bugs. Many survivors in one area mean the stimulus never reaches it: fix `diff.json`.
   Fix everything it reports and rerun until it passes.
3. Reread `spec.md` sentence by sentence against the RTL and against the appendix. Fix every mismatch, every vague
   timing word, every bit index without an origin, and every behavior the spec does not cover. Then run `./check.sh`
   once more.

## Your final message

For our records only (the engineer never sees it):
1. What the block does, in three sentences.
2. The value you chose for every open choice in the appendix.
3. The five interactions you expect to be hardest to get right from the spec, each with its spec section.

## Appendix: CAN 2.0B protocol rules (from Bosch CAN Specification 2.0 Part B, 1991, and the Bosch 1997 implementation addendum)

Bit timing and synchronization
- A bit is SYNC_SEG (1 time quantum) + PROP_SEG (1 to 8) + PHASE_SEG1 (1 to 8) + PHASE_SEG2. PHASE_SEG2 is at least
  PHASE_SEG1 and at least the information processing time, which is at most 2 quanta. The bus is sampled once, at the
  end of PHASE_SEG1. The resynchronization jump width SJW is 1 to min(4, PHASE_SEG1).
- Phase error of an edge, in quanta: 0 inside SYNC_SEG, positive before the sample point, negative after the previous
  bit's sample point. If its magnitude is at most SJW, resynchronization restarts the bit like a hard
  synchronization. Otherwise PHASE_SEG1 is lengthened by SJW (positive error) or PHASE_SEG2 is shortened by SJW
  (negative error).
- Only one synchronization per bit time. An edge counts only if the value at the previous sample point differs from
  the bus value right after the edge. Only recessive-to-dominant edges are used. Hard synchronization happens on such
  an edge during bus idle, during suspend transmission and at the end of intermission, and is disabled once the node
  samples a recessive-to-dominant edge or starts sending SOF. A node transmitting a dominant bit does not
  resynchronize on a recessive-to-dominant edge with positive phase error.

Frames and coding
- Data and remote frames: SOF, arbitration field (standard: 11-bit identifier, RTR; extended: 11-bit base
  identifier, SRR, IDE, 18-bit extension, RTR), control field (IDE or r1, r0, 4-bit DLC), data field (0 to 8 bytes, MSB
  first; none in remote frames), CRC field (15-bit CRC sequence, recessive CRC delimiter), ACK field (ACK slot,
  recessive ACK delimiter), EOF (7 recessive). RTR dominant means data frame. Reserved bits are sent dominant and
  accepted at any value. A dominant SRR is treated like a reserved bit (still counts for stuffing and arbitration);
  only IDE decides the format. A received DLC above 8 means 8 data bytes.
- Bit stuffing applies from SOF to the end of the CRC sequence: after 5 equal bits the transmitter inserts one
  complementary bit. CRC delimiter, ACK field, EOF, error frames and overload frames are fixed form, not stuffed.
- The CRC is computed over the destuffed bits from SOF to the end of the data field, with generator
  x^15 + x^14 + x^10 + x^8 + x^7 + x^4 + x^3 + 1 (shift-register form: register starts at 0; for each bit,
  next = bit XOR reg[14]; shift left; if next, XOR with 0x4599). Stuff bits are not part of the CRC.
- Receivers that received a matching CRC send a dominant bit in the ACK slot.
- Message validity: for receivers, no error until the last but one EOF bit (a dominant last EOF bit is not an error
  for a receiver; it answers with an overload frame); for the transmitter, no error until the end of EOF. A corrupted
  message is retransmitted automatically as soon as the bus allows.
- A node stays transmitter until the bus is idle or it loses arbitration. When sending a recessive bit in the
  arbitration field and monitoring dominant, it has lost arbitration and becomes receiver.

Errors
- Bit error: monitored value differs from the sent value, except recessive sent in the stuffed arbitration field or
  the ACK slot, and except dominant seen while sending a passive error flag. Stuff error: at the 6th consecutive equal
  bit in a stuffed field. CRC error: computed and received CRC differ. Form error: an illegal bit in a fixed-form field
  (but see the last EOF bit rule). ACK error: the transmitter does not see dominant in the ACK slot.
- An error flag starts at the next bit for bit, stuff, form and ACK errors. For a CRC error it starts at the bit after
  the ACK delimiter, unless another error flag already started.
- Active error flag: 6 dominant bits. Passive error flag: 6 recessive bits; it is complete when the node has seen 6
  consecutive equal bits counted from the start of the flag. After its flag a node sends recessive bits until it sees
  a recessive bit, then 7 more recessive bits (error delimiter, 8 recessive in total).
- Overload frame (overload flag of 6 dominant bits, then the same delimiter form) on: a dominant bit at the 1st or 2nd
  intermission bit (starts one bit later); a dominant bit at the 8th (last) bit of an error or overload delimiter
  (starts one bit later, error counters unchanged); an internal not-ready condition (only at the first bit of an
  expected intermission). At most two overload frames in a row.
- Interframe space: intermission of 3 recessive bits, then bus idle. A dominant bit at the 3rd intermission bit is
  SOF: a node with a pending message starts with its first identifier bit on the next bit, without sending SOF and
  without becoming receiver. An error-passive node that was transmitter of the previous message sends 8 recessive
  bits (suspend transmission) after intermission before transmitting again or treating the bus as idle; if another
  node starts meanwhile, it becomes receiver.

Fault confinement (transmit error count TEC, receive error count REC)
1. A receiver detecting an error: REC + 1, except a bit error while sending an active error flag or an overload flag.
2. A receiver seeing dominant as the first bit after sending its error flag: REC + 8.
3. A transmitter sending an error flag: TEC + 8, except (a) an error-passive transmitter with an ACK error that sees no
   dominant bit while sending its passive error flag, and (b) a stuff error during arbitration on a stuff bit that
   should be recessive, was sent recessive and was monitored dominant. In (a) and (b) TEC is unchanged.
4. A transmitter detecting a bit error while sending an active error flag or overload flag: TEC + 8.
5. A receiver detecting a bit error while sending an active error flag or overload flag: REC + 8.
6. Up to 7 consecutive dominant bits are tolerated after an active error flag, passive error flag or overload flag.
   After the 14th consecutive dominant bit (after an active error flag or overload flag) or the 8th (after a passive
   error flag), and after each further 8 consecutive dominant bits, every transmitter adds 8 to TEC and every receiver
   adds 8 to REC.
7. Successful transmission (ACK received, no error until the end of EOF): TEC - 1 unless already 0.
8. Successful reception (no error up to the ACK slot and the ACK bit sent): REC - 1 if it was 1 to 127; stays 0 if 0;
   if above 127 it is set to a value from 119 to 127.
9. Error passive when TEC >= 128 or REC >= 128. The error that makes a node error passive is still signalled with an
   active error flag.
10. Bus off when TEC >= 256. A bus-off node does not drive the bus.
11. Back to error active when TEC <= 127 and REC <= 127.
12. A bus-off node may return to error active, with both counters set to 0, after it has monitored 128 occurrences of
    11 consecutive recessive bits.
- REC need not count above 128. An error-warning condition around 96 is a recommended indication, not a protocol
  state.

Open choices you must make and state (the standard does not decide them)
- The REC value set on a successful reception when REC is above 127 (one value from 119 to 127).
- Whether a dominant bit during bus-off recovery restarts only the current 11-bit run or the whole count.
- The exact bit, counted from the node's own error flag, that rule 2 looks at.
- Whether REC saturates at 128 or counts higher, and the TEC value and readback while bus off.
- The error-warning threshold and compare (for example TEC or REC >= 96).
- Listen-only mode (never drives dominant, including ACK and error flags; state what happens to REC), loopback mode
  (what the channel drives on its own pin, and whether it acknowledges its own frames), when error counters may be
  written, what entering reset mode does mid-frame and mid-recovery, and when a transmit request or abort takes effect.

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
