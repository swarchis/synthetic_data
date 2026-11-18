# gen_onewire: 1-Wire bus master with APB interface

A 1-Wire bus master. Software sets the tick divisors, the input filter and the stuck-low timeout, then issues
commands through an APB3 slave port: a bus reset with presence and short detect, a single bit, a write byte, a
read byte, a search triplet, and a block transfer that moves a programmed number of bytes through a 4-entry TX
FIFO and a 4-entry RX FIFO. The master supports standard and overdrive speed, each with its own divisor, an active
pullup, and a strong pullup that is armed by a configuration bit and clears itself. It reads the wire through a
two-flop synchronizer and a programmable glitch filter, waits for the wire to be high before every time slot,
accumulates a Dallas CRC-8, and reports busy, presence, short, timeout, rejected-write and FIFO conditions through
status bits and write-1-to-clear interrupt flags.

The file `gen_r7_opus.v` contains `gen_onewire` (top), `gow_inpath` (wire model, synchronizer and filter),
`gow_timebase` (tick prescaler), `gow_fifo4` (the TX and RX FIFOs), `gow_engine` (command sequencer and slot
engine) and `gow_regs` (APB registers and interrupt). Tests use only the top-level ports.

## Ports

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Every register changes on its rising edge. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: every register takes its reset value as soon as PRESETn is 0 and holds it while PRESETn is 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | APB address (see "APB access"). |
| PWDATA | in | 32 | APB write data. |
| PRDATA | out | 32 | APB read data, combinational (see "APB access"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt request, a register (see "Interrupts"). Reset 0. |
| ow_o | out | 1 | Output value toward the 1-Wire pin, a register. Reset 0. |
| ow_oe | out | 1 | Output enable toward the 1-Wire pin, a register. Reset 0. |
| ow_i | in | 1 | Level driven onto the wire by every other device: 1 = released, 0 = some other device pulls the wire low. |
| spu_o | out | 1 | 1 while the strong pullup is on, a register. Reset 0. |

## Conventions

- An **edge** is a rising edge of PCLK. A register that **changes on edge X** shows its new value (on its pin, in
  STATUS, in PRDATA) in the cycle that begins with X.
- A rule that looks at a value **at edge X** (a register, a FIFO level, the bus, the filtered level, a written
  setting) uses the value it has in the cycle that ends with X, before X changes anything.
- The **access edge** of an APB transfer is the edge that ends its access phase (the cycle with PSEL = 1 and
  PENABLE = 1). "While busy" for a write means that STATUS.BUSY is 1 in the access-phase cycle.
- "The k-th tick edge after edge X" counts only tick edges later than X (see "Timebase and divisors").
- Inputs (`ow_i`, the APB inputs) change between edges. A change of `ow_i` made between edges t and t + 1 is first
  seen at edge t + 1.

## APB access

- **Decode.** PADDR[31:16] and PADDR[1:0] are ignored. A register is selected when PADDR[15:6] = 0; PADDR[5:2] is
  the word number (offset / 4). Word numbers 13 to 15 (offsets 0x34 to 0x3C) and every address with
  PADDR[15:6] != 0 are unmapped.
- **Writes** take effect on the access edge of a transfer with PWRITE = 1, using PADDR and PWDATA of the access
  phase. Writes to unmapped addresses and to read-only registers have no effect. There is no error response and no
  wait state.
- **Reads.** PRDATA is combinational: in every cycle, whatever PSEL, PENABLE and PWRITE are, it shows the value of
  the register selected by PADDR, with reserved bits 0. Unmapped addresses and the write-only registers TXDATA and
  CTRL read 0.
- **Read side effect.** The only one is the RX FIFO pop of a read transfer to RXDATA (PWRITE = 0), on its access
  edge. A cycle with PSEL = 0, or a setup-phase cycle, has no side effect.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | CMD | 16 | RW | 0x0000 | Write: start a command. Read: the last accepted command. |
| 0x04 | CFG | 4 | RW | 0x0 | Configuration: [0] OD, [1] SPU, [2] APU, [3] STALL. Complement-checked write. |
| 0x08 | DIV | 16 | RW | 0x1863 | [7:0] DIV_STD (reset 99), [15:8] DIV_OD (reset 24). |
| 0x0C | LINE | 16 | RW | 0x4003 | [3:0] FILT (reset 3), [7:4] reserved, [15:8] TMO (reset 64). |
| 0x10 | STATUS | 18 | R | 0x00040 | Live state and results (see below). |
| 0x14 | INTF | 12 | R/W1C | 0x000 | Interrupt flags (see "Interrupts"). |
| 0x18 | INTE | 12 | RW | 0x000 | Interrupt enables, same bit layout as INTF. |
| 0x1C | TXDATA | 8 | W | - | Write: push PWDATA[7:0] into the TX FIFO. Reads 0. |
| 0x20 | RXDATA | 8 | R | 0x00 | Oldest RX FIFO byte (0 when empty); a read transfer pops it. |
| 0x24 | BCNT | 8 | RW | 0x00 | Block transfer byte count; counts down while a block transfer runs. |
| 0x28 | CRC | 8 | RW | 0x00 | CRC-8 accumulator. |
| 0x2C | RDATA | 8 | R | 0x00 | Byte shift register of the byte commands and the block transfer. |
| 0x30 | CTRL | 3 | W | - | [0] ABORT, [1] TXFLUSH, [2] RXFLUSH. Reads 0. |

Bits not listed for a register are reserved: they read 0 and writes to them are ignored.

### CMD (0x00)

| Bits | Name | Meaning |
|---|---|---|
| 3:0 | OP | 1 RESET, 2 BIT, 3 WRITE, 4 READ, 5 TRIPLET, 6 BLOCK. Every other value is invalid. |
| 15:8 | DATA | WRITE: the byte to send. BIT: DATA[0] is the bit value (DATA[7:1] ignored). TRIPLET: DATA[0] is the direction input (DATA[7:1] ignored). Ignored by RESET, READ and BLOCK. DATA is stored for every accepted command. |

A write to CMD is **accepted** when, in its access-phase cycle, BUSY = 0, OP is valid, and not (OP = 6 and
BCNT = 0). An accepted write stores OP and DATA in CMD on its access edge and starts the command (see "Command start
and end"). A write that is not accepted changes nothing except that the REJ flag sets on its access edge. A read of
CMD returns {16'b0, DATA, 4'b0, OP} of the last accepted command; bits [7:4] and [31:16] read 0.

### CFG (0x04)

| Bit | Name | Meaning |
|---|---|---|
| 0 | OD | 1 = overdrive speed, 0 = standard speed. |
| 1 | SPU | Strong pullup arm (see "Strong pullup and active pullup"). |
| 2 | APU | 1 = active pullup enabled. |
| 3 | STALL | Block transfer FIFO policy: 1 = wait, 0 = end with an error flag (see "Block transfer and FIFOs"). |

A write to CFG is **accepted** when BUSY = 0 in its access-phase cycle and PWDATA[7:4] is the ones' complement of
PWDATA[3:0]. An accepted write sets CFG[3:0] = PWDATA[3:0] on its access edge (PWDATA[31:8] are ignored). A write
that is not accepted leaves CFG unchanged and sets the REJ flag on its access edge. Reads return {28'b0, CFG[3:0]}:
bits 7 to 4 read 0.

CFG.SPU also clears, with no CFG write, on: the access edge of an accepted CMD write when STATUS.SPUON = 1 in that
cycle or OP = 1 (RESET); the access edge of a CTRL write with ABORT = 1. No other bit of CFG ever changes except
through an accepted CFG write.

### DIV (0x08) and LINE (0x0C)

DIV: [7:0] DIV_STD, [15:8] DIV_OD. LINE: [3:0] FILT, [15:8] TMO. Both registers are written on every write, busy or
not; the new values are used from the cycle after the access edge (see "Timebase and divisors", "Input synchronizer
and filter", "Recovery wait and timeout"). Reads return {16'b0, DIV_OD, DIV_STD} and {16'b0, TMO, 4'b0, FILT}.

### STATUS (0x10), read only

| Bit | Name | Meaning |
|---|---|---|
| 0 | BUSY | 1 while a command runs: it changes to 1 on the access edge of the accepted CMD write and to 0 on the command's end edge or on an abort's access edge. |
| 1 | PRES | Presence result: 1 = a device answered the last bus reset (see "Bus reset"). |
| 2 | SHORT | Short result: 1 = the last bus reset found the wire low at the short check. |
| 3 | SBR | Single-bit result and first triplet bit. |
| 4 | TSB | Second triplet bit. |
| 5 | DIR | Triplet direction (the bit the triplet writes). |
| 6 | LINE | The filtered bus level. Reset 1. |
| 7 | SPUON | 1 while the strong pullup is on (equal to `spu_o`). |
| 10:8 | TXLVL | TX FIFO level, 0 to 4. |
| 14:12 | RXLVL | RX FIFO level, 0 to 4. |
| 16 | RWAIT | 1 while a recovery wait is in progress (see "Recovery wait and timeout"). |
| 17 | FSTALL | 1 while a block transfer waits for TX data or RX space. |

All other bits read 0. PRES, SHORT, SBR, TSB, DIR reset to 0. Each bit changes on the edges stated in its section.

### TXDATA (0x1C), RXDATA (0x20)

- A write to TXDATA (busy or not) pushes PWDATA[7:0] into the TX FIFO on its access edge if TXLVL < 4 at that
  edge. If TXLVL = 4, the byte is dropped and the TXOVF flag sets on the access edge.
- RXDATA reads as {24'b0, oldest RX FIFO byte} when RXLVL > 0, and 0 when RXLVL = 0. A read transfer to RXDATA
  pops the oldest byte on its access edge if RXLVL > 0 at that edge; if RXLVL = 0, nothing is popped and the RXUF
  flag sets on the access edge. Writes to RXDATA have no effect.

### BCNT (0x24)

A write while BUSY = 0 sets BCNT = PWDATA[7:0] on its access edge. A write while busy is ignored (no flag). A
block transfer decrements BCNT as it stores bytes (see "Block transfer and FIFOs"); nothing else changes it.

### CRC (0x28) and RDATA (0x2C)

A write to CRC (busy or not) sets CRC = PWDATA[7:0] on its access edge. If the CRC would also be updated by a slot
on that edge, the written value wins and that update is lost. RDATA is read only. See "CRC" and "Bit and byte
commands".

### CTRL (0x30), write only

A write acts on its access edge: ABORT = 1 aborts (see "Abort", which also empties the TX FIFO); TXFLUSH = 1 empties
the TX FIFO; RXFLUSH = 1 empties the RX FIFO. Several bits may be 1 together. A write with all three bits 0 does
nothing. Reads return 0.

### Writes while a command runs

| Register | Write while BUSY = 1 |
|---|---|
| CMD | Rejected, REJ sets. This includes a write whose access edge is the end edge of the running command. |
| CFG | Rejected, REJ sets (speed, pullup and STALL settings cannot change during a command). |
| DIV | Written; the new divisors are used from the cycle after the access edge, mid-slot included. |
| LINE | Written; the new FILT and TMO are used from the cycle after the access edge. |
| INTF, INTE | Written as usual. |
| TXDATA | Pushes as usual. |
| BCNT | Ignored, no flag. |
| CRC | Written; wins over a CRC update on the same edge. |
| CTRL | Acts as usual. |

## 1-Wire background

The wire is open drain and idles high. Any device may pull it low; nobody drives it high except this master's
active and strong pullups. The master starts every time slot by pulling the wire low. In a write-1 or read slot it
releases the wire after a short low pulse; a device that answers 0 in a read slot keeps the wire low past the
master's sample point. In a write-0 slot the master holds the wire low for most of the slot. A bus reset is a long
low pulse; devices answer it with a presence pulse (they pull the wire low for a while after the master releases
it). Bytes travel least significant bit first in both directions.

The block uses these times, in ticks (one tick = DIV_STD + 1 PCLK cycles at standard speed, DIV_OD + 1 at
overdrive):

| Parameter | Standard | Overdrive | Use |
|---|---|---|---|
| A | 6 | 4 | Low pulse of a write-1 or read slot. |
| B | 64 | 30 | Rest of a write-1 slot after the release. |
| C | 60 | 30 | Low pulse of a write-0 slot. |
| D | 10 | 10 | Rest of a write-0 slot after the release. |
| E | 9 | 4 | Release to sample in a read slot. |
| F | 55 | 28 | Sample to end of a read slot. |
| G | 0 | 10 | Wait before the reset pulse. |
| H | 480 | 280 | Reset low pulse. |
| SI | 8 | 3 | Release of the reset pulse to the short check. |
| I | 70 | 34 | Release of the reset pulse to the presence sample. |
| J | 410 | 160 | Presence sample to the end of the reset. |

A sample is taken at the end of the stated tick from the filtered bus level. A sample of 1 reads as bit 1. A real
time base needs DIV_STD + 1 = 4 x (DIV_OD + 1); the block does not enforce it.

## Timebase and divisors

The **active divisor** is DIV_OD when CFG.OD = 1 and DIV_STD when CFG.OD = 0. A prescaler count (8 bits, reset 0)
produces the ticks:

- On every edge at which BUSY = 0, the count becomes 0. So it is 0 in the cycle after the access edge of an
  accepted command.
- On every edge at which BUSY = 1: if the count is **greater than or equal to** the active divisor at that edge,
  the edge is a **tick edge** and the count becomes 0; otherwise the count increases by 1.
- On the access edge of a CTRL write with ABORT = 1, the count becomes 0 and that edge is not a tick edge for any
  purpose.

The count runs freely from the access edge of a command to its end: slot starts, recovery waits and FIFO stalls do
not restart it. There are no tick edges while BUSY = 0. With an active divisor of 0 every edge while BUSY = 1 is a
tick edge; with 255 a tick is 256 cycles.

A DIV write is seen by the compare from the cycle after its access edge; the compare at the access edge itself uses
the old value. If the new active divisor is below the current count, the next edge is a tick edge (the compare is
>=). Writing the divisor of the speed that is not selected has no effect on a running command.

## Input synchronizer and filter

**Wire model.** The block computes the wire level itself: bus = `ow_i` AND NOT (`ow_oe` AND NOT `ow_o`). It always
sees its own pulldown, whether or not the testbench also feeds it back into `ow_i`. Because `ow_oe` and `ow_o` are
registers, a pulldown that starts or stops on edge X is first seen in the bus at edge X + 1.

**Synchronizer.** Two flops, both reset to 1. On every edge the first takes the bus and the second takes the first.

**Filter.** A filtered level (reset 1) and a filter count (4 bits, reset 0). On every edge, with FILT at that edge:

- if the second synchronizer flop equals the filtered level, the count becomes 0;
- otherwise, if the count is >= FILT, the filtered level takes the second flop's value and the count becomes 0;
- otherwise the count increases by 1.

**Delay.** Suppose the bus equals the filtered level at edge n - 1 and has the other level at edges n, n + 1, ...,
n + FILT (FILT unchanged meanwhile). Then the filtered level changes on edge n + FILT + 2. A level that the bus
holds at fewer than FILT + 1 consecutive edges never reaches the filtered level. In terms of `ow_i`: if the bus
equals the filtered level at edge t, and `ow_i` changes between edges t and t + 1 to the other level and stays
there (with the master not pulling low), the filtered level changes on edge t + FILT + 3, so STATUS.LINE shows
the new level FILT + 3 cycles after the cycle in which `ow_i` changed. With FILT = 0 every bus level reaches the
filtered level 2 edges after it is first seen. FILT ranges from 0 to 15.

A FILT write is used from the cycle after its access edge. If the new FILT is below the current filter count, the
filtered level takes the second flop's value on the next edge at which the two differ.

Every decision of the block uses the filtered level at an edge: the presence sample, the short check, every slot
sample, the recovery wait and the timeout. STATUS.LINE shows the filtered level.

## Pin outputs

The master's drive is always one of four states:

| Drive | `ow_oe` | `ow_o` | `spu_o` |
|---|---|---|---|
| released | 0 | 0 | 0 |
| pulldown | 1 | 0 | 0 |
| active pullup | 1 | 1 | 0 |
| strong pullup | 1 | 1 | 1 |

The drive is a set of registers and changes only on the edges named in the sections below. It is released after
reset, while no command runs (unless the strong pullup is on), during the lead-in of a command, during recovery
waits and FIFO stalls, and in every part of a slot or reset that the sections below do not name. `PREADY` is always
1. `IRQ` is described in "Interrupts".

## Command start and end

- An accepted CMD write sets BUSY on its access edge. If the strong pullup is on at that edge, it ends on that
  edge (drive released, SPUON 0, CFG.SPU 0). For OP = RESET, PRES and SHORT become 0 on that edge.
- The **command start edge** is the first tick edge after the access edge. Nothing happens on the bus between the
  access edge and the command start edge (the lead-in). OP and DATA are fixed for the whole command, and so are the
  CFG bits from the access edge on, since CFG writes are rejected while busy (CFG.SPU clears only on the access
  edge itself or on an abort, which ends the command).
- A command **ends on an edge**: BUSY becomes 0 on that edge. Each section names the end edge. The DONE flag sets
  on the edge after the end edge for every end except an abort (see "Interrupts").

## Slot timing

A slot starts on a tick edge, its **start edge**, which is **tick 0** of the slot; **tick k** of the slot is the
k-th tick edge after its start edge. On the start edge the drive becomes pulldown. On the release tick the master
ends its pulldown: the drive becomes strong pullup, active pullup or released, as "Strong pullup and active pullup"
states. At the sample tick the slot samples the filtered level at that edge. The slot ends on its end tick.

| Slot type | Release tick | Sample tick | End tick |
|---|---|---|---|
| write-1 | A (6 / 4) | A + E (15 / 8) | A + B (70 / 34) |
| read | A (6 / 4) | A + E (15 / 8) | A + E + F (70 / 36) |
| write-0 | C (60 / 30) | A + E (15 / 8) | C + D (70 / 40) |

(standard / overdrive). Every slot samples, including write-0 slots, whose sample tick lies inside the master's own
pulldown. The slot types the commands use:

| Command | Bit 1 | Bit 0 |
|---|---|---|
| BIT | read | write-0 |
| WRITE | write-1 | write-0 |
| READ | read | (none) |
| TRIPLET, first two slots | read | (none) |
| TRIPLET, third slot | write-1 | write-0 |
| BLOCK | read | write-0 |

## Recovery wait and timeout

Before every slot of BIT, WRITE, READ, TRIPLET and BLOCK the master waits for the filtered level to be 1. A slot
becomes **due** on an edge: the first slot of BIT, WRITE, READ and TRIPLET on the command start edge; the first slot
of each BLOCK byte on the edge its byte is taken from the TX FIFO; every other slot on the end edge of the slot
before it.

Call the due edge **check 0** and the k-th tick edge after it **check k**. At each check k, using the filtered level
and TMO at that edge:

1. If the filtered level is 1, the slot starts on that edge (it is the slot's start edge).
2. Otherwise, if k >= TMO, the command ends on that edge with a timeout: the TOUT flag sets with DONE on the
   following edge, and the slot and every later slot of the command do not happen.
3. Otherwise the master waits for the next check.

STATUS.RWAIT is 1 from the due edge, when check 0 neither starts the slot nor times out, until the edge on which
the slot starts or the command times out (it changes to 1 on the due edge and to 0 on that edge). The drive is
released during the wait. TMO = 0 times out at check 0 whenever the filtered level is 0 there; TMO = 255 allows
checks up to check 255. A TMO write is used by every check after its access edge (a check on the access edge itself
uses the old TMO), with the >= compare, so a TMO written below the current k times out at the next check if the
filtered level is still 0 there.

The last slot of a command does not wait afterwards: the command ends on the end edge of its last slot whatever the
bus level. The bus reset has no recovery wait and no timeout.

## Bus reset

OP = 1. Ticks are counted from the command start edge (tick 0); tick k is the k-th tick edge after it.

| Tick (standard / overdrive) | Action |
|---|---|
| G (0 / 10) | The drive becomes pulldown. At standard speed this is the command start edge. |
| G + H (480 / 290) | The master ends the reset pulse: the drive becomes active pullup if CFG.APU = 1, else released. |
| G + H + 2 (482 / 292) | The drive becomes released (it already is when CFG.APU = 0). |
| G + H + SI (488 / 293) | Short check: SHORT takes NOT (filtered level). If the filtered level is 0, the reset ends on this edge and the SDET flag sets with DONE on the following edge. |
| G + H + I (550 / 324) | Presence sample (only when no short was found): PRES takes NOT (filtered level). If PRES becomes 1, the PDET flag sets on the following edge. |
| G + H + I + J (960 / 484) | The reset ends. |

PRES and SHORT are changed only by RESET commands: both become 0 on the access edge of the RESET, then take the
results above. After a short, PRES stays 0. The RESET command also clears CFG.SPU on its access edge.

## Bit and byte commands

- **BIT** (OP = 2): one slot, read type if DATA[0] = 1 and write-0 type if DATA[0] = 0. At its sample tick SBR takes
  the sample. TSB, DIR, RDATA and CRC do not change. The command ends on the slot's end tick.
- **WRITE** (OP = 3): eight slots sending DATA bit 0 first, write-1 type for a 1 and write-0 type for a 0.
- **READ** (OP = 4): eight read slots.

In WRITE and READ, at the sample tick of every slot RDATA shifts right by one and the sample enters RDATA[7], and
the CRC is updated (see "CRC"). RDATA is not cleared when a command starts; after eight slots RDATA[0] holds the
first sample. The command ends on the end tick of the eighth slot. SBR, TSB and DIR do not change.

## Triplet

OP = 5. Three slots: a read slot (the id bit), a read slot (the complement bit), then a write slot.

- At the sample tick of the first slot, SBR takes the sample (id).
- At the sample tick of the second slot, TSB takes the sample (cmp), and on the same edge DIR takes the direction
  from id (the value of SBR), cmp and the direction input DATA[0]:

| id | cmp | DIR |
|---|---|---|
| 0 | 0 | DATA[0] |
| 0 | 1 | 0 |
| 1 | 0 | 1 |
| 1 | 1 | 1 |

- The third slot writes DIR: write-1 type if DIR = 1, write-0 type if DIR = 0. Its sample is not used.
- The command ends on the end tick of the third slot. RDATA and CRC do not change.

SBR, TSB and DIR are not cleared when a triplet starts; each keeps its value until the edge stated above. A BIT
command changes SBR only; it does not change TSB or DIR.

## Block transfer and FIFOs

**FIFOs.** The TX and RX FIFOs hold 4 bytes each and reset empty. Every push and pop is judged against the level
at its edge: a push is taken when the level is below 4, a pop when the level is above 0. A push and a pop on the
same edge are both taken when each is allowed, so the level changes by the sum. A flush (CTRL TXFLUSH or RXFLUSH,
or an abort for the TX FIFO) empties that FIFO on its edge, overriding any push or pop on the same edge; a byte the
block transfer takes from the TX FIFO on a flush edge is still sent, and a byte it stores into the RX FIFO on a
flush edge is lost but counts as stored.

**Sequence.** BLOCK (OP = 6) sends BCNT bytes taken from the TX FIFO and stores the byte read back in each into the
RX FIFO. A BLOCK write with BCNT = 0 is rejected. All FIFO decisions below use the levels at the edge.

- **Take** (on the command start edge, and on the edge each byte is stored unless that store ends the command): if
  TXLVL = 0, then with CFG.STALL = 1 the block waits and tries again on every following tick edge (FSTALL = 1),
  and with CFG.STALL = 0 the command ends on this edge and the TXUR flag sets with DONE on the following edge.
  Otherwise the oldest TX byte is popped on this edge and its first slot becomes due on this edge.
- **Bits.** The byte is sent bit 0 first: read type for a 1, write-0 type for a 0, each with its recovery wait. At
  the sample tick of every slot RDATA shifts right by one with the sample entering RDATA[7], and the CRC is updated
  with the sample.
- **Store** (on the end tick of the eighth slot of a byte): if RXLVL = 4, then with CFG.STALL = 1 the block waits
  and tries again on every following tick edge (FSTALL = 1), and with CFG.STALL = 0 the command ends on this edge,
  the byte is discarded, BCNT does not change, and the RXOR flag sets with DONE on the following edge. Otherwise
  RDATA is pushed into the RX FIFO and BCNT decreases by 1 on this edge; if BCNT was 1, the command ends on this
  edge, else the next take happens on this same edge.

STATUS.FSTALL is 1 while a take or a store is waiting: it changes to 1 on the edge where a take or store finds its
FIFO not ready (with CFG.STALL = 1), and to 0 on the edge where the waiting take or store succeeds, unless a store
that succeeds is followed on the same edge by a take that must wait, in which case it stays 1. An APB push to
TXDATA or pop of RXDATA on the same edge as a take or store does not change what the block sees on that edge. The
timeout does not apply to FIFO waits, and the drive is released during them.

## Strong pullup and active pullup

**Strong pullup.** CFG.SPU arms it. It applies to BIT and WRITE: on the release tick of the last slot of the
command (the BIT's only slot, the eighth slot of WRITE), if CFG.SPU = 1 at that edge, the drive becomes strong
pullup instead of active pullup or released. It stays on for the rest of that slot and after the command ends, and
STATUS.SPUON and CFG.SPU read 1 while it is on. It ends, with the drive becoming released and SPUON becoming 0, on
the first of:

- the access edge of the next accepted CMD write (any OP); CFG.SPU becomes 0 on that edge;
- the access edge of an accepted CFG write with PWDATA[1] (SPU) = 0;
- the access edge of a CTRL write with ABORT = 1; CFG.SPU becomes 0 on that edge;
- PRESETn.

An accepted CFG write with SPU = 1 while the strong pullup is on leaves it on. When CFG.SPU = 1 and the strong
pullup is not on, an accepted READ, TRIPLET or BLOCK leaves CFG.SPU at 1 and never turns the strong pullup on (it
stays armed for a later BIT or WRITE), and an accepted RESET clears CFG.SPU on its access edge. A BIT or WRITE that
ends by timeout before its last slot starts never turns the strong pullup on, and CFG.SPU stays 1. Rejected CMD
writes do not affect the strong pullup or CFG.SPU. While it is on, the master never pulls the wire low.

**Active pullup.** With CFG.APU = 1, every time the master itself ends a pulldown (the release tick of a slot, tick
G + H of a reset) and the strong pullup is not starting on that edge, the drive becomes active pullup for 2 ticks:
it becomes released again on the 2nd tick edge after the release (slot tick release + 2, reset tick G + H + 2).
With CFG.APU = 0 the drive becomes released at the release tick. The master never drives active pullup at any
other time: not at the end of a presence pulse, not when a short or another device's low ends, and not during a
recovery wait.

## Speed selection

CFG.OD selects the parameter column (standard or overdrive) and the active divisor. Because CFG writes are rejected
while busy, a speed change made between commands applies from the next command's access edge on, including its
lead-in. The two divisors are independent registers; changing the speed does not change them.

## CRC

CRC is an 8-bit register (reset 0) holding the Dallas CRC-8 (polynomial x^8 + x^5 + x^4 + 1) computed bit-serially,
least significant bit first. One update with bit b: f = CRC[0] XOR b; CRC = (CRC shifted right by one, with 0 into
bit 7) XOR (0x8C if f = 1, else 0x00).

The CRC is updated on the sample tick of every slot of WRITE (b = the bit written in that slot), READ (b = the
sample) and BLOCK (b = the sample). RESET, BIT and TRIPLET never change it. Software clears or seeds it by writing
the CRC register; a write wins over an update on the same edge.

## Abort

A CTRL write with ABORT = 1 acts on its access edge X:

- If BUSY = 1 in the access-phase cycle, the command stops on X: BUSY becomes 0, the drive becomes released whatever
  it was (pulldown, active pullup or strong pullup), and nothing the command would have done on X happens (no
  sample, no result, no CRC or RDATA update, no FIFO pop or push, no BCNT change, no flag from the command). The
  ABRT flag sets on X. No DONE flag sets for the aborted command.
- Busy or not: the strong pullup ends (drive released, SPUON 0), CFG.SPU becomes 0, the TX FIFO is emptied, and
  the prescaler count becomes 0, all on X.
- Apart from the effects listed above, an abort changes nothing: the RX FIFO, RDATA, CRC, BCNT, PRES, SHORT, SBR,
  TSB, DIR and the other CFG bits keep their values.
- A flag whose set edge is X because of an event on the edge before X still sets on X.

## Interrupts

INTF holds 12 flags. INTE has the same layout; INTE bits enable flags onto IRQ.

| Bit | Name | Sets on |
|---|---|---|
| 0 | DONE | The edge after a command's end edge, for every end other than an abort. |
| 1 | PDET | The edge after a presence sample at which PRES became 1. |
| 2 | SDET | The edge after a short check that found the filtered level 0. |
| 3 | TOUT | The edge after a command ended by a recovery-wait timeout. |
| 4 | TXUR | The edge after a block transfer ended because the TX FIFO was empty (CFG.STALL = 0). |
| 5 | RXOR | The edge after a block transfer ended because the RX FIFO was full (CFG.STALL = 0). |
| 6 | ABRT | The access edge of a CTRL write with ABORT = 1 while BUSY = 1. |
| 7 | REJ | The access edge of a rejected CMD write or a rejected CFG write. |
| 8 | TXOVF | The access edge of a TXDATA write while TXLVL = 4. |
| 9 | RXUF | The access edge of an RXDATA read transfer while RXLVL = 0. |
| 10 | RXNE | Every edge at which RXLVL > 0. |
| 11 | TXE | Every edge at which TXLVL = 0. |

- A flag stays 1 until software clears it: a write to INTF clears, on its access edge, every flag whose PWDATA bit
  is 1, except a flag whose set condition holds on that same edge (setting wins). Bits written 0 are unchanged.
- RXNE and TXE are levels: they set again on every edge while their condition holds, so clearing them only works
  once the condition is gone. After reset, TXE sets on the first edge (the TX FIFO is empty).
- IRQ is a register: on every edge it takes the OR over all bits of (INTF AND INTE) at that edge. So IRQ follows a
  change of INTF or INTE one edge later.

## Limits

- DIV_STD, DIV_OD: 0 to 255 (tick = 1 to 256 cycles).
- FILT: 0 to 15. TMO: 0 to 255 ticks.
- BCNT: 1 to 255 bytes per BLOCK; 0 rejects BLOCK.
- FIFOs: 4 bytes; TX push when full drops the byte (TXOVF); RX read when empty returns 0 and pops nothing (RXUF).
- OP values 0 and 7 to 15 are rejected (REJ) and do not change CMD.
