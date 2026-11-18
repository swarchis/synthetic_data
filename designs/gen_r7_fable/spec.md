# gen_onewire: 1-Wire bus master with APB interface

A 1-Wire bus master. Software controls it through an APB slave port: it programs a tick divisor for standard and for overdrive speed, an input filter length and a stuck-low timeout, then issues commands (bus reset, single bit, write byte, read byte, search triplet, block transfer) and polls a status register or takes an interrupt. The master drives an open-drain wire through `ow_o` / `ow_oe`, reads the other devices through `ow_i`, and controls an external strong pullup with `spu_o`. Block transfers move bytes through a 4-entry TX FIFO and a 4-entry RX FIFO. A Dallas CRC-8 accumulates over the bits of byte transfers.

The file contains: `gen_onewire` (top), `ow_regs` (APB registers, interrupt flags), `ow_cmd` (command sequencer), `ow_slot` (slot engine), `ow_input` (synchronizer and filter), `ow_fifo` (FIFO, used twice) and `ow_crc8` (CRC step). Tests use only the top-level ports.

## Conventions

- An **edge** is a rising edge of PCLK. Every register changes only at edges (or while PRESETn is low).
- "X changes (sets, clears, takes a value) **at edge n**" means X has the new value in the cycle that follows edge n: output pins and PRDATA show it immediately after edge n.
- A condition is **judged at edge n** when it is evaluated with the values that registers and inputs hold just before edge n (the values a read in the cycle before edge n returns). Every condition in this document that decides what happens at an edge is judged at that edge.
- Inputs (`ow_i` and the APB signals) are taken at edges, with the value they hold just before the edge.
- Bit 0 is the least significant bit. "Standard / overdrive" pairs are written `std / od`.

## Ports

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [7:2] are decoded. |
| PWDATA | in | 32 | Write data. Only bits [15:0] are used. |
| PRDATA | out | 32 | Read data (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt request (see "Interrupts"). |
| ow_o | out | 1 | Wire output value. |
| ow_oe | out | 1 | Wire output enable. |
| ow_i | in | 1 | Level driven by every other device on the wire, 1 = released. |
| spu_o | out | 1 | 1 while the strong pullup is on. Always equal to STATUS.SPUON. |

**Wire outputs.** In every cycle exactly one of three states applies:

| State | ow_oe | ow_o |
|---|---|---|
| Pulldown on | 1 | 0 |
| Active pullup tick (see "Strong pullup, active pullup and forced low") | 1 | 1 |
| Otherwise (released) | 0 | 1 |

The pulldown is on during the low phase of a slot or of a bus reset (from the edge that turns it on to the edge that turns it off, as stated in the sections below), and while the forced-low rule holds (CFG.FOW). The two never overlap with an active pullup tick.

**Reset.** While PRESETn = 0 every register holds its reset value, immediately when PRESETn falls: `ow_oe` = 0, `ow_o` = 1, `spu_o` = 0, `IRQ` = 0, no command is running, both FIFOs are empty, and APB writes and read side effects do nothing. The first edge with PRESETn = 1 behaves normally.

## APB writes and reads

- Every cycle with PSEL = 1 and PENABLE = 1 is an **access**; the edge that ends it is its **write edge** (PWRITE = 1) or **read edge** (PWRITE = 0). There are no wait states and no error response. Cycles with PSEL = 0 or PENABLE = 0 do nothing, whatever the other APB inputs are.
- **Address:** PADDR[7:2] selects the register; PADDR[31:8] and PADDR[1:0] are ignored. Offsets 0x40 to 0xFC (PADDR[7:6] not 00) are unmapped: they read 0 and ignore writes.
- **Writes:** at the write edge the selected register takes the PWDATA bits listed for it; all other PWDATA bits are ignored. Writes to read-only registers do nothing.
- **Reads:** PRDATA is combinational. In every cycle (not only during a read access) it shows the register selected by PADDR[7:2] with its current contents, zero in every bit not listed. It does not depend on PSEL, PENABLE or PWRITE.
- **Side effects:** a read access at RXDATA pops the RX FIFO at its read edge; a write access at TXDATA pushes the TX FIFO, at CRC clears the CRC, at CMD issues a command, at IFLAG clears flags. No other access has a side effect.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | CMD | 16 | RW | 0x0000 | Write: issue a command. Read: the last accepted command. See "Commands". |
| 0x04 | STATUS | 23 | R | 0x000010 | Live status bits (table below). |
| 0x08 | CFG | 4 | RW | 0x0 | Configuration nibble, written as a byte with a complement check (below). |
| 0x0C | IFLAG | 13 | R / W1C | 0x0000 | Interrupt flags. Writing 1 to a bit clears it. See "Interrupts". |
| 0x10 | IEN | 13 | RW | 0x0000 | Interrupt enables, same bit positions as IFLAG. |
| 0x14 | DIVSTD | 8 | RW | 0x03 | Tick divisor at standard speed. |
| 0x18 | DIVOD | 8 | RW | 0x00 | Tick divisor at overdrive speed. |
| 0x1C | FILT | 4 | RW | 0x0 | Input filter length. |
| 0x20 | TMO | 8 | RW | 0xFF | Stuck-low timeout, in ticks. |
| 0x24 | BLEN | 5 | RW | 0x00 | Block transfer byte count; counts down during a block transfer. |
| 0x28 | FCTRL | 10 | RW | 0x000 | FIFO thresholds and flush (below). |
| 0x2C | TXDATA | 8 | W | - | Write: push PWDATA[7:0] into the TX FIFO. Reads return 0. |
| 0x30 | RXDATA | 8 | R | 0x00 | The oldest RX FIFO byte, or 0 when the RX FIFO is empty. A read access pops it. Writes do nothing. |
| 0x34 | RSR | 8 | R | 0x00 | Receive shift register (see "Slot timing"). Writes do nothing. |
| 0x38 | CRC | 8 | R / W | 0x00 | CRC accumulator. Any write clears it to 0. |
| 0x3C | ID | 32 | R | 0x4F574D31 | Constant. Writes do nothing. |

IEN, DIVSTD, DIVOD, FILT, TMO and BLEN take PWDATA[12:0], [7:0], [7:0], [3:0], [7:0] and [4:0].

**STATUS** (read only; every bit is live)

| Bit | Name | Meaning |
|---|---|---|
| 0 | BUSY | A command is running. |
| 1 | RCV | A recovery wait is in progress (see "Recovery wait and timeout"). |
| 2 | STALL | A block transfer is waiting for a TX FIFO byte. |
| 3 | SPUON | The strong pullup is on. |
| 4 | LINE | The filtered wire level F (see "Input synchronizer and filter"). Reset value 1. |
| 5 | PRES | Presence result of the last bus reset: 1 = a device answered. |
| 6 | SHORT | Short result of the last bus reset: 1 = the wire was low at the short check. |
| 7 | SBR | Single-bit result: the sample of the last BIT command, or the first read of the last TRIPLET. |
| 8 | TSB | Triplet second bit: the second read of the last TRIPLET. |
| 9 | DIR | Triplet direction: the bit written by the last TRIPLET. |
| 11:10 | - | 0. |
| 14:12 | TXLVL | Number of bytes in the TX FIFO, 0 to 4. |
| 15 | - | 0. |
| 18:16 | RXLVL | Number of bytes in the RX FIFO, 0 to 4. |
| 19 | - | 0. |
| 22:20 | BITN | Slot counter: set to 0 when a bus command is accepted, incremented (7 wraps to 0) at every slot end edge, unchanged otherwise. |
| 31:23 | - | 0. |

**CFG**

| Bit | Name | Meaning |
|---|---|---|
| 0 | OD | Speed: 0 = standard, 1 = overdrive. |
| 1 | APU | Active pullup enable. |
| 2 | SPU | Strong pullup: 1 = armed or on. Clears itself when the strong pullup ends. |
| 3 | FOW | Force the wire low while no command is running. |

A CFG write is **accepted** only if BUSY = 0 and PWDATA[7:4] is the bitwise complement of PWDATA[3:0] (both judged at the write edge); then CFG takes PWDATA[3:0] at the write edge. Otherwise the write is **rejected**: CFG does not change and IFLAG.CFGREJ sets. PWDATA[31:8] is ignored. CFG reads back its four bits in [3:0] and 0 in [31:4].

**FCTRL**

| Bit | Name | Meaning |
|---|---|---|
| 2:0 | TXTH | TX threshold, 0 to 7. Stored, read back. |
| 3 | - | Reads 0, ignored on write. |
| 6:4 | RXTH | RX threshold, 0 to 7. Stored, read back. |
| 7 | - | Reads 0, ignored on write. |
| 8 | TXFLUSH | Write 1: empty the TX FIFO at the write edge. Reads 0. |
| 9 | RXFLUSH | Write 1: empty the RX FIFO at the write edge. Reads 0. |

Every FCTRL write stores TXTH and RXTH, whatever bits 8 and 9 are.

## Commands

A command is issued by a write to CMD: PWDATA[3:0] is the opcode OP, PWDATA[15:8] is the argument ARG, the other bits are ignored.

| OP | Name | ARG | Action |
|---|---|---|---|
| 0x1 | RESET | ignored | Bus reset with short and presence detect. |
| 0x2 | BIT | ARG[0] = bit value | One slot. |
| 0x3 | WBYTE | the byte | Eight write slots. |
| 0x4 | RBYTE | ignored | Eight read slots; the byte goes to the RX FIFO. |
| 0x5 | TRIPLET | ARG[0] = direction | Two read slots and one write slot. |
| 0x6 | BLOCK | ARG[0] = NOTX, ARG[1] = NORX | Transfer BLEN bytes. |
| 0xA | ABORT | ignored | End the running command and the strong pullup. |

Opcodes 0x1 to 0x6 are **bus commands**. A command write is judged at its write edge e:

- OP = ABORT is always accepted (see "Abort").
- A bus command is **accepted** if BUSY = 0 and, for BLOCK, BLEN is not 0.
- Every other command write is **rejected**: any OP of 0x0, 0x7, 0x8, 0x9, 0xB to 0xF; a bus command while BUSY = 1; BLOCK while BLEN = 0. A rejected write has no effect except that IFLAG.CMDREJ sets at edge e + 1.

When a bus command is accepted, at edge e: BUSY sets, BITN becomes 0, the strong pullup ends if it is on (see "Strong pullup"), and the command starts. The command **ends** at an edge defined in the sections below (its normal end, a timeout or an abort); BUSY clears at that edge. A bus command whose write edge is the end edge of the running command is rejected, because BUSY is still 1 just before that edge.

CMD reads return OP in bits [3:0] and ARG (all eight written bits, whatever the opcode) in bits [15:8] of the most recent accepted command write, ABORT included; bits [7:4] and [31:16] read 0. The readback changes at the write edge of an accepted command write. Rejected writes do not change it.

## Timebase and divisors

All wire timing is counted in **ticks**. The divisor in use is D = DIVOD when CFG.OD = 1 and D = DIVSTD when CFG.OD = 0, taken from the registers at every edge.

The **prescaler** is an 8-bit counter. It counts only while a slot, a recovery wait or a bus reset is in progress; there are no tick ends at any other time. It becomes 0 at the start edge of every slot, at the edge at which a recovery wait begins, and at the acceptance edge of a RESET. At every later edge of that slot, wait or reset:

- if the prescaler equals D (an equality compare of all 8 bits), the edge is a **tick end** and the prescaler becomes 0;
- otherwise the prescaler increments by 1, and 255 wraps to 0.

Within a slot, a recovery wait or a bus reset, ticks are numbered from 0. Tick 0 begins at the start edge of the slot, the edge at which the wait begins, or the acceptance edge of the RESET; tick k ends at the (k + 1)-th tick end after that edge. With D constant, a tick lasts D + 1 PCLK cycles.

A write to DIVSTD or DIVOD takes effect at its write edge: the compare at the write edge still uses the old value, every later compare uses the new one. The write does not change the prescaler count. D = 0 makes every edge a tick end; D = 255 gives 256 cycles per tick.

## Input synchronizer and filter

The block contains a model of the open-drain wire. The **bus level** is combinational:

`bus = ow_i AND NOT (ow_oe AND NOT ow_o)`

so the master sees its own pulldown whether or not the testbench feeds it back into `ow_i`. An active pullup tick does not change the bus level.

The bus level passes through a two-stage synchronizer and a filter, both clocked on every edge, whether or not a command is running:

- **Synchronizer:** at every edge S1 takes the bus level and S2 takes the value S1 had before the edge. Both reset to 1.
- **Filter:** the filtered level F (reset 1) and a 4-bit run counter R (reset 0). At every edge:
  - if S2 = F, R becomes 0;
  - otherwise, if R >= FILT, F takes the value of S2 and R becomes 0;
  - otherwise R increments by 1.

So when F, S2 and S1 all equal the bus level, and the bus then changes to a level that is first present just before edge t and stays, F changes at edge t + 2 + FILT (FILT constant). A FILT write takes effect at its write edge (the compare at the write edge uses the old value) and does not change R. FILT = 0 is the shortest filter (F follows S2 by one edge), FILT = 15 the longest.

**Every decision the master makes about the wire uses F**: the slot samples, the short and presence samples of a bus reset, the recovery wait and its timeout, the active pullup, and STATUS.LINE (which is F).

## Slot timing

A 1-Wire bit is transferred in a **slot**: the master pulls the wire low for a short time to send a 1 or to read, and for a long time to send a 0; when reading, a device that wants to send 0 keeps the wire low past the master's sample point. Timing parameters, in ticks:

| | A | B | C | D | E | F | G | H | I | J | SI |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Standard | 6 | 64 | 60 | 10 | 9 | 55 | 0 | 480 | 70 | 410 | 8 |
| Overdrive | 4 | 30 | 30 | 10 | 4 | 28 | 10 | 280 | 34 | 160 | 3 |

There are three slot types:

| Type | Used to | Low time L (ticks) | Slot length N (ticks) |
|---|---|---|---|
| W0 | write 0 | C = 60 / 30 | C + D = 70 / 40 |
| W1 | write 1 | A = 6 / 4 | A + B = 70 / 34 |
| RD | read (or write 1 and read back) | A = 6 / 4 | A + E + F = 70 / 36 |

A slot has a **start edge**, decided by the recovery wait (see "Recovery wait and timeout"). Ticks of the slot are numbered from 0 at the start edge, as defined in "Timebase and divisors".

- **Low phase:** the pulldown turns on at the start edge and turns off at the edge that ends tick L - 1 (the **release edge**).
- **Sample:** at the edge that ends tick A + E - 1 (tick 14 / 7), in every slot of every type, the master takes F as the slot's **sample** (the **sample edge**). A sample of 1 is bit value 1.
- **End:** the slot ends at the edge that ends tick N - 1 (the **slot end edge**).

At every sample edge RSR shifts right by one and takes the sample in bit 7: `RSR = {sample, RSR[7:1]}`. So after eight slots RSR bit 0 holds the first sample. RSR changes at no other time; a new command does not clear it. What else a sample does depends on the command.

Bytes go least significant bit first: slot i of a byte (i = 0 is the first slot on the wire) carries bit i.

## Bus reset with presence and short detect

A RESET pulls the wire low for H ticks; a device answers by pulling the wire low after the release (a presence pulse). A wire that is still low shortly after the release is reported as a short.

A RESET has no recovery wait. Let a be its acceptance edge; ticks are numbered from 0 at edge a.

| Event | Standard | Overdrive |
|---|---|---|
| Pulldown turns on | at edge a | at the edge that ends tick 9 (after G ticks) |
| Pulldown turns off (release edge) | at the edge that ends tick 479 | tick 289 |
| Short sample (SI ticks after the release edge) | at the edge that ends tick 487 | tick 292 |
| Presence sample (I ticks after the release edge) | at the edge that ends tick 549 | tick 323 |
| End of the reset (I + J ticks after the release edge) | at the edge that ends tick 959 | tick 483 |

- **Short sample edge:** STATUS.SHORT takes NOT F. If F = 0 (a short): STATUS.PRES becomes 0 at this edge, and **the reset ends at this edge**; there is no presence sample. If F = 1, PRES does not change at this edge and the reset continues.
- **Presence sample edge:** STATUS.PRES takes NOT F (a low sample means a device is present).
- SHORT and PRES change only at these edges; they keep the result of the previous reset until then.

A RESET ends normally at the short sample edge when it finds a short, and otherwise at its end edge. No active pullup is applied during a RESET. A RESET has no slots: RSR, SBR, TSB, DIR and the CRC do not change, and BITN stays at the 0 it took at acceptance.

## Bit and byte commands

The first slot of a command is **requested** at the acceptance edge; every following slot is requested at the slot end edge of the slot before it. The recovery wait turns each request into a start edge. A command ends normally at the slot end edge of its last slot.

- **BIT:** one slot, RD if ARG[0] = 1, W0 if ARG[0] = 0. At the sample edge STATUS.SBR takes the sample. TSB and DIR do not change.
- **WBYTE:** eight slots; slot i is W1 if ARG[i] = 1 and W0 if ARG[i] = 0. Nothing is stored in a FIFO.
- **RBYTE:** eight RD slots. At the slot end edge of slot 7 the value of RSR (the eight samples of this command, first sample in bit 0) is pushed into the RX FIFO.

In WBYTE and RBYTE every sample also updates the CRC (see "CRC"). BIT does not change the CRC. SBR, TSB and DIR change only at the sample edges named here and in "Triplet"; WBYTE, RBYTE and BLOCK do not change them.

## Block transfer and FIFOs

**FIFOs.** Each FIFO holds up to 4 bytes, first in first out; its level (0 to 4) is STATUS.TXLVL / RXLVL. At every edge, with the level judged at that edge:

- a push is performed if the level is below 4, and dropped if it is 4, even when a pop is performed at the same edge;
- a pop is performed if the level is above 0, and does nothing if it is 0, even when a push is performed at the same edge;
- a push and a pop performed at the same edge leave the level unchanged;
- a flush (FCTRL write with TXFLUSH or RXFLUSH = 1) makes the FIFO empty at its write edge and wins over a push or pop at the same edge: the FIFO is empty after the edge, a byte pushed at that edge is lost, and a byte popped at that edge is still delivered to whoever popped it.

TX FIFO: pushed by a TXDATA write (PWDATA[7:0]); a TXDATA write while TXLVL = 4 is dropped and IFLAG.TXOVF sets. Popped by a block transfer.

RX FIFO: pushed by RBYTE and block transfers; a push while RXLVL = 4 discards the byte and IFLAG.RXOVF sets (the transfer continues). Popped by a read access at RXDATA at its read edge; a read access while RXLVL = 0 pops nothing and IFLAG.RXUNF sets. RXDATA shows the oldest byte while RXLVL > 0, and 0 while RXLVL = 0.

**BLOCK** transfers bytes one after another until BLEN runs out. ARG[0] = NOTX: every byte sent is 0xFF and the TX FIFO is not used. ARG[1] = NORX: received bytes are not stored.

A **byte boundary** is the acceptance edge (for the first byte) and each byte end edge after which another byte follows. At a byte boundary edge b:

- NOTX = 1: the byte to send is 0xFF. Slot 0 of the byte is requested at edge b.
- NOTX = 0 and TXLVL > 0: the oldest TX FIFO byte is popped at edge b and is the byte to send. Slot 0 is requested at edge b.
- NOTX = 0 and TXLVL = 0: the transfer **stalls**. STATUS.STALL sets at edge b and BUSY stays 1. At the first later edge p at which TXLVL > 0, the oldest TX FIFO byte is popped at edge p and is the byte to send, STALL clears at edge p, and slot 0 is requested at edge p. A stall has no timeout.

Each byte is eight slots: slot i is RD if bit i of the byte to send is 1 and W0 if it is 0; slots 1 to 7 are requested at the slot end edge of the slot before. Every sample updates the CRC.

The slot end edge of slot 7 is the **byte end edge**. At a byte end edge:

- unless NORX = 1, the value of RSR (the eight samples of this byte) is pushed into the RX FIFO;
- if BLEN <= 1 the transfer ends normally at this edge; otherwise this edge is the byte boundary of the next byte;
- BLEN decrements by 1, unless it is 0 (then it stays 0);
- if the same edge is the write edge of an APB write to BLEN, BLEN takes the written value instead of decrementing; whether the transfer ends is still decided by the value BLEN had just before the edge.

A write to BLEN at any other time simply sets it at its write edge, also while a block transfer is running. BLEN is changed by nothing else.

## Triplet

TRIPLET is the search step: two read slots, then one write slot whose value depends on the two reads.

- Slot 0 is RD. At its sample edge STATUS.SBR takes the sample.
- Slot 1 is RD. At its sample edge STATUS.TSB takes the sample, and STATUS.DIR takes: 1 if SBR = 1; otherwise 0 if this sample is 1; otherwise ARG[0].
- Slot 2 is W1 if DIR = 1 and W0 if DIR = 0. Its sample changes only RSR.

So for (first read, second read): (0, 0) writes ARG[0], (0, 1) writes 0, (1, 0) and (1, 1) write 1, and DIR is the bit written. TRIPLET ends normally at the slot end edge of slot 2. It does not change the CRC and uses no FIFO.

## Recovery wait and timeout

Before every slot the master waits until the filtered wire level is high. Let q be the edge at which a slot is requested:

- If F = 1 at edge q, the slot's start edge is q.
- If F = 0 at edge q, a **recovery wait** begins at edge q: STATUS.RCV sets and the prescaler becomes 0 at edge q, and wait ticks are numbered from 0 with tick 0 beginning at edge q. Then at each later edge w, in order:
  1. if F = 1, the slot's start edge is w and RCV clears at w;
  2. otherwise, if w is a tick end, let j be the number of the wait tick that ends at w: if j >= TMO, the wait **times out** at w; if j < TMO, the wait continues.

TMO is the register value judged at edge w; a TMO write takes effect at its write edge (the compare at the write edge uses the old value) and does not change the wait tick numbering. With TMO = 0 a wait times out at the end of wait tick 0; with TMO = 255, at the end of wait tick 255.

**Timeout.** At the timeout edge the command ends: BUSY and RCV clear, and IFLAG.TIMEOUT sets one edge later. The slot that was waited for and every later slot of the command are not generated. At the timeout edge nothing is pushed into the RX FIFO, nothing is popped from the TX FIFO (a byte popped earlier at its byte boundary is not put back), BLEN, BITN, RSR and the CRC keep their values, IFLAG.DONE does not set, and the strong pullup does not turn on (CFG.SPU keeps its value).

There is no recovery wait before a RESET, and none after the last slot of a command: a command ends at the slot end edge of its last slot whatever the wire level is.

## Strong pullup, active pullup and forced low

**Strong pullup.** `spu_o` = STATUS.SPUON. While the strong pullup is on, `ow_oe` = 0 and `ow_o` = 1: the master does not pull the wire low.

- CFG.SPU = 1 arms the strong pullup. It applies to BIT and WBYTE only: when a BIT or WBYTE command ends normally (at the slot end edge of its last slot) and CFG.SPU = 1 at that edge, SPUON sets at that edge.
- The strong pullup **ends**, with SPUON and CFG.SPU both clearing at the same edge, at:
  - the acceptance edge of any bus command (RESET, BIT, WBYTE, RBYTE, TRIPLET, BLOCK) accepted while SPUON = 1;
  - the write edge of an accepted CFG write with PWDATA[2] = 0 (CFG takes the written value);
  - the write edge of an ABORT.
- While CFG.SPU = 1 and SPUON = 0 (armed, not on), accepting a RESET, RBYTE, TRIPLET or BLOCK command leaves CFG.SPU unchanged, and so does a command that ends by timeout. An ABORT write clears CFG.SPU whether the strong pullup is on or only armed.
- An accepted CFG write with PWDATA[2] = 1 while SPUON = 1 leaves the strong pullup on.

**Active pullup.** With CFG.APU = 1 each slot (W0, W1 or RD) can have one **active pullup tick**, during which `ow_oe` = 1 and `ow_o` = 1. At each tick end of the slot after its release edge and before its slot end edge (the edges that end ticks L to N - 2): if F = 1 and the slot has not had its active pullup tick yet, the tick that begins at this edge is the active pullup tick; it lasts until the next tick end. There is no active pullup during a RESET (so none on the rising edge of a presence pulse or after a short), during a recovery wait, during a stall, or while no command is running.

**Forced low.** In every cycle in which CFG.FOW = 1, BUSY = 0 and SPUON = 0, the pulldown is on (`ow_oe` = 1, `ow_o` = 0). This follows the three bits combinationally: it stops immediately after an edge at which BUSY or SPUON sets, and resumes immediately after an edge at which both are 0 again.

## Speed selection

CFG.OD selects the divisor D and the standard or overdrive column of every tick count. CFG can change only while BUSY = 0, so a command runs at one speed from its acceptance to its end; a new OD value applies from the next accepted command on. The block does not check the relation between DIVSTD and DIVOD.

## CRC

The CRC register is the Dallas CRC-8 (polynomial x^8 + x^5 + x^4 + 1), bit-serial, starting from 0. At the sample edge of every slot of a WBYTE, RBYTE or BLOCK command it takes one step with the slot's sample b:

`m = CRC[0] XOR b;  CRC = (CRC >> 1) XOR (m ? 0x8C : 0x00)`

Samples of BIT and TRIPLET slots do not change it, and neither does a RESET. It is not cleared by a new command. Any APB write to CRC (whatever the data) sets it to 0 at the write edge; if the write edge is also a sample edge, the result is 0.

## Abort

A CMD write with OP = ABORT is accepted at any time. At its write edge e:

- CMD readback takes the written OP and ARG.
- SPUON and CFG.SPU clear.
- If BUSY = 1: the command ends at edge e. BUSY, RCV and STALL clear; the slot or reset pulldown and an active pullup tick turn off at edge e (the wire is released from edge e on, unless the forced-low rule applies); IFLAG.ABORTED sets at edge e + 1. Nothing else that the command would have done at edge e happens: no sample is taken (RSR, SBR, TSB, DIR, PRES, SHORT and the CRC keep their values), nothing is pushed or popped, BLEN and BITN do not change, and no DONE, TIMEOUT, PRESENCE, SHORT, RXOVF or TXSTL event occurs at edge e.
- If BUSY = 0: nothing else happens; IFLAG.ABORTED does not set.

An abort does not change the FIFOs, RSR, the CRC, BLEN, BITN or the result bits. Bits of a partly transferred byte stay in RSR and in the CRC; the byte is not pushed into the RX FIFO.

## Interrupts

IFLAG holds 13 sticky flags. IEN has one enable bit per flag. IRQ is a register: at every edge it takes the OR of (IFLAG AND IEN), judged at that edge. IRQ resets to 0.

| Bit | Name | Sets at |
|---|---|---|
| 0 | DONE | the edge after the end edge of a command that ends normally: a RESET (at its end, or at a short sample with F = 0), or the last slot of BIT, WBYTE, RBYTE, TRIPLET or BLOCK. Not after a timeout or an abort. |
| 1 | PRESENCE | the edge after a presence sample edge at which F = 0. |
| 2 | SHORT | the edge after a short sample edge at which F = 0. |
| 3 | TIMEOUT | the edge after a timeout edge. |
| 4 | ABORTED | the edge after the write edge of an ABORT written while BUSY = 1. |
| 5 | CMDREJ | the edge after the write edge of a rejected command write. |
| 6 | CFGREJ | the write edge of a rejected CFG write. |
| 7 | TXOVF | the write edge of a TXDATA write while TXLVL = 4. |
| 8 | RXOVF | the edge after an edge at which a byte was to be pushed into the RX FIFO while RXLVL = 4. |
| 9 | RXUNF | the read edge of a read access at RXDATA while RXLVL = 0. |
| 10 | TXLOW | every edge at which TXLVL < TXTH. |
| 11 | RXRDY | every edge at which RXLVL > RXTH. |
| 12 | TXSTL | the edge after an edge at which a block transfer stall begins. |

The FIFO levels and thresholds in rows 7 to 11 are judged at the edge named (for RXOVF: at the push edge, even if the RX FIFO is flushed or popped at that edge). The threshold compares are strict as written: TXTH = 0 never sets TXLOW, TXTH >= 5 sets it at every edge; RXTH >= 4 never sets RXRDY.

A flag stays 1 until it is cleared. A write to IFLAG clears, at its write edge, every flag whose PWDATA bit is 1, **except** a flag that sets at that same edge: set wins. A write to IEN takes effect at its write edge.

## Writes while a command is running

| Register | Write while BUSY = 1 |
|---|---|
| CMD | A bus command or an invalid opcode is rejected (CMDREJ). ABORT is accepted. |
| CFG | Rejected (CFGREJ), whatever the data. |
| IFLAG, IEN | Applied as when idle. |
| DIVSTD, DIVOD | Applied at the write edge; the prescaler compare uses the new value from the next edge on. |
| FILT | Applied at the write edge. |
| TMO | Applied at the write edge. |
| BLEN | Applied at the write edge (see "Block transfer and FIFOs"). |
| FCTRL | Applied at the write edge, flush included. |
| TXDATA | Pushes the TX FIFO as when idle. |
| CRC | Clears the CRC. |
| STATUS, RXDATA, RSR, ID, unmapped | No effect. |

## Limits

- **FIFOs:** full and empty behavior is given in "Block transfer and FIFOs".
- **BLEN:** 0 makes a BLOCK command write rejected; the largest count is 31. A byte end edge that finds BLEN = 0 (written during the transfer) ends the transfer like BLEN = 1 does.
- **Divisors:** 0 to 255, see "Timebase and divisors".
- **FILT:** 0 to 15, see "Input synchronizer and filter".
- **TMO:** 0 to 255, see "Recovery wait and timeout".
