# gen_spiflash: SPI NOR flash controller with APB interface

A single-lane SPI master for serial NOR flash devices. Software describes one flash command in a command register (an 8-bit opcode, then 0, 3 or 4 address bytes, 0 to 15 dummy clocks, and an optional read or write data phase of 1 to 4096 bytes); writing the command register starts it. Write data comes from an 8-entry TX FIFO and read data goes to an 8-entry RX FIFO; when the TX FIFO runs dry or the RX FIFO fills up, the controller pauses the SPI clock with chip select still asserted (backpressure) instead of losing data. The SPI clock divider, SPI mode (0 or 3), MISO sample point, and the chip-select setup, hold and minimum deselect times are programmable. A command can be followed by automatic status polling: the controller repeatedly reads a status byte at a programmable interval until a chosen bit reaches a chosen value, with a limit on the number of reads. Done, error and timeout events, plus two FIFO watermarks, drive one interrupt output. Software can abort a command at any time.

The file `gen_r2_opus.v` contains `gen_spiflash` (top: APB registers, errors, interrupts), `spif_engine` (SPI sequencer) and `spif_fifo` (8-entry FIFO, used once for TX and once for RX). Tests use only the top-level ports.

## Ports (gen_spiflash)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Every register in the block changes only on the rising edge of PCLK (except on reset). |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: every register takes its reset value as soon as PRESETn is 0 and holds it while PRESETn is 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | APB address. Only bits [11:2] are decoded. |
| PWDATA | in | 32 | APB write data. |
| PRDATA | out | 32 | APB read data, combinational (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| sck_o | out | 1 | SPI serial clock. |
| cs_n_o | out | 1 | SPI chip select, active low. |
| mosi_o | out | 1 | SPI serial data to the flash. |
| miso_i | in | 1 | SPI serial data from the flash. |
| IRQ | out | 1 | Interrupt request, active high (see "Interrupts"). |

`sck_o`, `cs_n_o`, `mosi_o` and `IRQ` are register outputs: they change only on rising edges of PCLK (or on reset). After reset: `cs_n_o` = 1, `sck_o` = 0, `mosi_o` = 0, `IRQ` = 0.

## Conventions

- An **edge** is a rising edge of PCLK. "Edge E + n" is the n-th edge after edge E.
- The **cycle before edge E** is the clock period that ends at E. A rule of the form "on edge E, X takes V" means V is computed from values present in the cycle before E, and X shows the new value from edge E on (in the cycle after E). "The value before E" of a register or field means its value in the cycle before E.
- A **transaction** is one chip-select low period on the SPI pins: it starts on the edge on which `cs_n_o` falls and ends on the edge on which `cs_n_o` rises.
- A **command** is what one accepted CMD write starts: its **main transaction**, followed, if CMD.POLL = 1, by zero or more **status reads** (transactions issued by the controller itself, see "Status polling").

## APB writes and reads

- PREADY is always 1, so every transfer completes in its access cycle (the cycle with PSEL = 1 and PENABLE = 1).
- **Writes:** a write happens on the edge that ends a cycle with PSEL = 1, PENABLE = 1 and PWRITE = 1 (the **write edge**). The register selected by PADDR[11:2] takes the fields described in the register map from PWDATA. There is no error response.
- **Reads:** PRDATA is combinational. In every cycle (whatever PSEL, PENABLE and PWRITE are) it shows the register selected by PADDR[11:2], with its current contents. A **read access** is a cycle with PSEL = 1, PENABLE = 1 and PWRITE = 0; the edge that ends it is the **read edge**. Only RXDATA has a read side effect (a pop, see "FIFOs"); reading any other register has no effect.
- PADDR[31:12] and PADDR[1:0] are ignored: every offset in the map is also reached with any value in those bits.
- Offsets 0x040 to 0xFFC are unmapped: they read as 0 and writes to them do nothing.
- Reserved bits read as 0; the values written to them are ignored.
- Writes to the read-only registers (STATUS, RXDATA, POLLSTAT, ID) do nothing, and have no side effect.
- TXDATA is write-only: it reads as 0 and reading it has no side effect.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | CTRL | 3 stored + 3 action | RW | 0x0000_0000 | [0] MODE3, [1] SMPL, [2] AINC; action bits (write 1, read 0): [4] TXCLR, [5] RXCLR, [6] ABORT. |
| 0x04 | DIV | 8 | RW | 0x0000_0003 | [7:0] SCK half-period length minus 1. |
| 0x08 | CSTIM | 16 | RW | 0x0003_0101 | [3:0] CSS (setup), [11:8] CSH (hold), [23:16] CSD (minimum deselect). |
| 0x0C | ADDR | 32 | RW | 0x0000_0000 | Flash address for the next command (see "Address auto-increment"). |
| 0x10 | CMD | 29 | RW | 0x0000_0000 | Command descriptor; a write may start a command (see "Commands"). |
| 0x14 | STATUS | 11 | R | 0x0000_0000 | [0] BUSY, [1] POLLING, [2] STALL, [11:8] TXLVL, [19:16] RXLVL. |
| 0x18 | TXDATA | 8 | W | - | Write pushes PWDATA[7:0] into the TX FIFO. Reads 0. |
| 0x1C | RXDATA | 8 | R | 0x0000_0000 | [7:0] the oldest RX FIFO entry, or 0x00 when the RX FIFO is empty; a read access pops it. |
| 0x20 | FIFOCFG | 8 | RW | 0x0000_0100 | [3:0] TXWM, [11:8] RXWM (watermarks). |
| 0x24 | POLLCFG | 20 | RW | 0x0000_0005 | [7:0] POP (status opcode), [10:8] PBIT, [11] PVAL, [23:16] PMAX. |
| 0x28 | POLLINT | 16 | RW | 0x0000_0010 | [15:0] PINT, poll interval. |
| 0x2C | POLLSTAT | 16 | R | 0x0000_0000 | [7:0] SR (last status byte), [15:8] CNT (status reads in this poll). |
| 0x30 | INTEN | 5 | RW | 0x0000_0000 | Interrupt enables, one per INTSTAT bit. |
| 0x34 | INTSTAT | 5 | R/W1C | 0x0000_0008 | [0] DONE (W1C), [1] ERR (R), [2] TMO (W1C), [3] TXWM (R), [4] RXWM (R). |
| 0x38 | ERRSRC | 5 | R/W1C | 0x0000_0000 | [0] BUSYERR, [1] TXOVF, [2] RXUNF, [3] BADCMD, [4] ABORT. |
| 0x3C | ID | 32 | R | 0x5346_0201 | Constant identification value. |

All bits not listed are reserved. The INTSTAT reset value 0x0000_0008 is TXWM = 1 (TX FIFO empty, TXWM field 0), all other bits 0.

### CTRL (0x00)

| Bits | Name | Meaning |
|---|---|---|
| 0 | MODE3 | SPI mode: 0 = mode 0 (SCK idles low), 1 = mode 3 (SCK idles high). Inside a bit the two modes behave the same (see "Bit timing"); they differ only in the SCK level outside bits (see "Chip select and SCK level outside bits"). |
| 1 | SMPL | MISO sample point: 0 = at the end of each bit's low half-period, 1 = at the end of each bit's high half-period (see "Bit timing"). |
| 2 | AINC | Address auto-increment enable (see "Address auto-increment"). |
| 4 | TXCLR | Write 1: empty the TX FIFO on the write edge. Not stored; reads 0. |
| 5 | RXCLR | Write 1: empty the RX FIFO on the write edge. Not stored; reads 0. |
| 6 | ABORT | Write 1: abort the current command (see "Abort"). Not stored; reads 0. |

Every CTRL write sets MODE3, SMPL and AINC from PWDATA[2:0], also when it carries action bits. Several action bits may be set in one write; each has its own effect. MODE3 and SMPL are captured at the start of every transaction (see "Transaction timing"); later changes do not affect a transaction in progress.

### CMD (0x10)

| Bits | Name | Meaning |
|---|---|---|
| 7:0 | OPCODE | Opcode sent first in the main transaction. |
| 9:8 | AMODE | Address phase: 0 = none, 1 = 3 bytes (address bits 23:0), 2 = 4 bytes (address bits 31:0), 3 = reserved. |
| 13:10 | DUMMY | Number of dummy bits (dummy SCK cycles) after the address, 0 to 15. |
| 15:14 | DIR | Data phase: 0 = none, 1 = read (flash to RX FIFO), 2 = write (TX FIFO to flash), 3 = reserved. |
| 27:16 | LEN | Number of data bytes minus 1 (1 to 4096 bytes). Ignored when DIR = 0. |
| 28 | POLL | 1 = run status polling after the main transaction. |

CMD reads back the last value it stored (bits 28:0). See "Commands" for when a write is stored and when it starts a command.

### STATUS (0x14, read-only)

| Bits | Name | Meaning |
|---|---|---|
| 0 | BUSY | 1 from the edge on which a command is accepted to the edge on which that command ends. |
| 1 | POLLING | 1 while the command is in its polling phase (see "Status polling"). |
| 2 | STALL | 1 while the data phase is paused by backpressure (see "Data phase and backpressure"). |
| 11:8 | TXLVL | Number of entries in the TX FIFO, 0 to 8. |
| 19:16 | RXLVL | Number of entries in the RX FIFO, 0 to 8. |

## Transaction format

The bits of a **main transaction** are, in this order:

1. **Opcode:** the 8 bits of CMD.OPCODE, bit 7 first.
2. **Address:** if AMODE = 1, bits 23 down to 0 of the command address (24 bits); if AMODE = 2, bits 31 down to 0 (32 bits); if AMODE = 0, nothing. The command address is the value ADDR had in the cycle before the edge on which the command was accepted.
3. **Dummy:** DUMMY dummy bits (none if DUMMY = 0).
4. **Data:** if DIR = 1 or DIR = 2, LEN + 1 data bytes, each sent or received bit 7 first. If DIR = 0, nothing.

The bits of a **status read** are the 8 bits of POLLCFG.POP (bit 7 first; the POP value before the edge on which `cs_n_o` falls for that status read), followed by one received byte, the **status byte**. A status read has no address and no dummy bits, whatever CMD says.

The value `mosi_o` takes for each bit: opcode and address bits: that bit; dummy bits: 0; write data bits: that bit of the data byte; bits of read data bytes and of the status byte: 0.

## Transaction timing

### Bit timing

Every bit has a **start edge** S. On S, `sck_o` becomes 0 and `mosi_o` takes the bit's value. The bit then has two half-periods:

- the **low half-period** lasts D1 + 1 cycles, where D1 is DIV before S. It ends on edge S + D1 + 1, call it T. On T, `sck_o` becomes 1;
- the **high half-period** starts on T and lasts D2 + 1 cycles, where D2 is DIV before T. It ends on edge T + D2 + 1, the bit's **end edge**.

So each half-period's length is fixed by the DIV value in the cycle before the edge that starts it; a DIV write takes effect with the next half-period that starts after the write edge. DIV = 0 gives half-periods of 1 cycle (SCK at PCLK/2); DIV = 255 gives 256 cycles.

The end edge of a bit is the start edge of the next bit of the transaction, with two exceptions: before the first bit of a data byte the controller may stall (see "Data phase and backpressure"), and the end edge of the last bit starts the hold period. An abort can cut a bit short (see "Abort"). `mosi_o` keeps its value from one start edge to the next; it changes only on a bit's start edge, on the edge that starts the hold period (it becomes 0), and on reset.

**MISO sampling.** For each bit of a read data byte or of the status byte, `miso_i` is sampled once: with SMPL = 0 on that bit's edge T, with SMPL = 1 on that bit's end edge. The sampled value is the level of `miso_i` in the cycle before that edge. The first bit sampled for a byte is its bit 7, the eighth is its bit 0. `miso_i` is not used at any other time. SMPL here is the value captured when the transaction started.

### Chip select and SCK level outside bits

- **Start of a transaction.** On the edge F on which `cs_n_o` falls, the transaction captures MODE3 and SMPL (their values before F); the captured values apply until `cs_n_o` rises.
- **Setup.** The first bit's start edge is F + CSS + 1, where CSS is the value before F. `mosi_o` keeps its previous value (0) during setup.
- **Hold.** The hold period starts on edge H, which is the end edge of the transaction's last bit, or an abort edge (see "Abort"). On H, `sck_o` takes the captured MODE3 value and `mosi_o` becomes 0. `cs_n_o` rises on edge H + CSH + 1, where CSH is the value before H.
- **SCK level.** While `cs_n_o` is 0, `sck_o` is: during setup and hold, the captured MODE3 value; inside a bit, as in "Bit timing"; while stalled, 0. While `cs_n_o` is 1: on every edge whose preceding cycle has `cs_n_o` = 1, `sck_o` takes the value CTRL.MODE3 had in that cycle (this includes the edge on which `cs_n_o` falls). On the edge on which `cs_n_o` rises, `sck_o` keeps its value.

### Deselect time and the start of a transaction

- A **deselect counter** (reset 0) takes CSD (the value before the edge) on every edge on which `cs_n_o` rises, and on every other edge decrements by 1 if it is not 0.
- An **interval counter** (reset 0) is used by status polling: it takes 0 on the edge on which a command is accepted, takes PINT on the edges given in "Ending a command" and "Status polling", and on every other edge decrements by 1 if it is not 0.
- A command is **waiting** for a transaction in every cycle with BUSY = 1 and `cs_n_o` = 1. On every edge E whose preceding cycle is such a cycle, `cs_n_o` falls if both counters were 0 in that cycle (unless E is an abort edge, see "Abort"); otherwise the command keeps waiting. A command accepted on edge W is waiting from W on, so the earliest edge on which its main transaction can start is W + 1.

## Commands

### Starting a command

A CMD write on write edge W is handled as follows (BUSY means its value before W):

- **BUSY = 1:** CMD does not change and nothing else happens, except that ERRSRC.BUSYERR sets on W.
- **BUSY = 0, reserved encoding** (PWDATA[9:8] = 3 or PWDATA[15:14] = 3): CMD takes PWDATA[28:0] on W, ERRSRC.BADCMD sets on W, and no command starts (BUSY stays 0).
- **BUSY = 0, otherwise:** CMD takes PWDATA[28:0] and the command is **accepted** on W: BUSY becomes 1, the command address is captured from ADDR, the interval counter takes 0, and if PWDATA[28] (POLL) = 1, POLLSTAT.CNT takes 0. The command waits for its main transaction as described above.

CMD cannot change while BUSY = 1, so the command's fields stay fixed until it ends.

### Ending a command

On the edge R on which the main transaction's `cs_n_o` rises (when the command was not aborted):

- if POLL = 0, the command **completes**: BUSY becomes 0 and INTSTAT.DONE sets;
- if POLL = 1, the command enters its **polling phase**: POLLING becomes 1, BUSY stays 1, the interval counter takes PINT (the POLLINT value before R), and the command waits for its first status read.

In both cases the address auto-increment rule applies on R. The end of a polling phase is described in "Status polling", the end of an aborted command in "Abort". A command whose main transaction or polling phase is still running cannot be replaced; a new command can be accepted from the first write edge whose preceding cycle has BUSY = 0.

## Data phase and backpressure

Status reads never stall and never use the FIFOs; this section applies to the data bytes of main transactions.

The first bit of each data byte would start on the end edge of the bit before it (the last opcode, address, dummy or previous data bit). On that edge the controller checks:

- **write (DIR = 2):** TXLVL before the edge is at least 1;
- **read (DIR = 1):** RXLVL before the edge is at most 7 - p, where p = 1 if a read data byte is pushed into the RX FIFO on that same edge (the byte that just ended, see below) and p = 0 otherwise.

If the check passes, the byte's first bit starts on that edge. For a write, the byte is popped from the TX FIFO on that edge (it is the oldest entry) and its bit 7 appears on `mosi_o`.

If the check fails, the controller **stalls** on that edge: `sck_o` becomes 0, `mosi_o` keeps its value, `cs_n_o` stays 0, and STATUS.STALL becomes 1. The controller then repeats the check on every following edge (with p = 0), and the byte's first bit starts on the first edge where it passes; STALL becomes 0 on that edge. A write's pop happens on that edge.

When the last (eighth) bit of a read data byte ends, the byte (the eight sampled bits) is pushed into the RX FIFO on that bit's end edge.

Pushes by APB into the TX FIFO, pops by APB from the RX FIFO, and flushes, on the edge being checked, do not affect that edge's check (it uses the levels before the edge).

## FIFOs

There are two FIFOs, TX and RX, each holding up to 8 bytes in order. Their levels are STATUS.TXLVL and STATUS.RXLVL (0 to 8). Both are empty after reset.

On every edge without a flush of that FIFO, its level changes by +1 for an accepted push and -1 for an accepted pop (so an accepted push and an accepted pop on the same edge leave it unchanged). A push is accepted only if the level before the edge is below 8; a pop is accepted only if the level before the edge is above 0. A pop on the same edge does not make room for a push, and a push on the same edge does not make a pop possible. A flush overrides everything else on its edge: after it the FIFO is empty.

- **TX push:** a TXDATA write pushes PWDATA[7:0]. If it is not accepted (TXLVL = 8 before the write edge), the byte is dropped and ERRSRC.TXOVF sets on the write edge.
- **TX pop:** only the controller pops the TX FIFO, at the start of each write data byte.
- **RX push:** only the controller pushes the RX FIFO, at the end of each read data byte.
- **RX pop:** a read access to RXDATA pops the RX FIFO on its read edge. During the access PRDATA shows the entry being popped. If the pop is not accepted (RXLVL = 0 before the read edge), nothing is popped, the access reads 0, and ERRSRC.RXUNF sets on the read edge.
- **RXDATA value:** in every cycle, RXDATA[7:0] is the oldest RX FIFO entry if RXLVL is at least 1, and 0x00 if RXLVL = 0.
- **Flush:** a CTRL write with TXCLR = 1 empties the TX FIFO on its write edge (TXLVL becomes 0). If the controller pops the TX FIFO on that same edge, it still receives the oldest entry as it was before the edge. A CTRL write with RXCLR = 1 empties the RX FIFO on its write edge (RXLVL becomes 0); a byte the controller pushes on that same edge is lost.

FIFO contents are not changed by commands ending, by aborts, or by any register write other than TXDATA and the flush bits.

## Status polling

The polling phase starts when the main transaction of a command with POLL = 1 ends (see "Ending a command"). It consists of status reads (see "Transaction format"); each one starts as described in "Deselect time and the start of a transaction", using the interval counter and the deselect counter.

- On the end edge of the status byte's last bit, POLLSTAT.SR takes the status byte and POLLSTAT.CNT increments by 1 (from 255 it wraps to 0).
- On the edge R on which a status read's `cs_n_o` rises (when the command was not aborted), using PBIT, PVAL and PMAX as they were before R, and SR and CNT as they were before R:
  1. if bit PBIT of SR equals PVAL, the command **completes**: BUSY and POLLING become 0 and INTSTAT.DONE sets;
  2. otherwise, if PMAX is not 0 and CNT equals PMAX, the command **times out**: BUSY and POLLING become 0 and INTSTAT.TMO sets;
  3. otherwise the polling phase continues: the interval counter takes PINT (the POLLINT value before R) and the command waits for the next status read.

PMAX = 0 means no limit on the number of status reads. POLLSTAT.SR is changed only by status reads and by reset. POLLSTAT.CNT is cleared only when a command with POLL = 1 is accepted (and by reset).

## Abort

A CTRL write with ABORT = 1 on write edge X has no effect if BUSY was 0 before X. If BUSY was 1, ERRSRC.ABORT sets on X, and what happens depends on the controller's situation in the cycle before X:

1. **Waiting for a transaction** (`cs_n_o` = 1; this includes the interval between status reads): the command ends on X: BUSY and POLLING become 0, and `cs_n_o` stays 1 (also if it would have fallen on X).
2. **In setup, inside a bit, or stalled** (`cs_n_o` = 0 and the hold period has not started): the hold period starts on X (as in "Chip select and SCK level outside bits": `sck_o` takes the captured MODE3, `mosi_o` becomes 0, and `cs_n_o` rises on X + CSH + 1 with CSH as it was before X). Nothing else the controller would have done on X happens: no bit starts or ends, `sck_o` does not take any other level, `miso_i` is not sampled, the TX FIFO is not popped, the RX FIFO is not pushed, POLLSTAT does not change, and STALL becomes 0.
3. **In the hold period:** the hold period continues unchanged.

In cases 2 and 3 the command ends, as an aborted command, on the edge on which `cs_n_o` rises: BUSY and POLLING become 0. An aborted command never sets DONE or TMO, never applies the address auto-increment, and starts no further status reads. Aborts do not change the FIFOs, POLLSTAT (except as stated in case 2), or the deselect counter, which still starts from CSD when `cs_n_o` rises.

## Address auto-increment

On the edge R on which a command's main transaction ends without abort, if the command's DIR is 1 or 2 and CTRL.AINC was 1 before R, ADDR takes (command address + LEN + 1) modulo 2^32, where the command address is the one captured when the command was accepted. If an APB write to ADDR happens on R, the APB write wins and the increment is lost. Status reads never change ADDR.

## Errors

ERRSRC holds five sticky error flags. Each sets on the edge of its event:

| Bit | Name | Event |
|---|---|---|
| 0 | BUSYERR | A CMD write while BUSY = 1 (before its write edge). |
| 1 | TXOVF | A TXDATA write while TXLVL = 8 (before its write edge). |
| 2 | RXUNF | A read access to RXDATA while RXLVL = 0 (before its read edge). |
| 3 | BADCMD | A CMD write while BUSY = 0 with PWDATA[9:8] = 3 or PWDATA[15:14] = 3. |
| 4 | ABORT | A CTRL write with ABORT = 1 while BUSY = 1 (before its write edge). |

An ERRSRC write clears, on its write edge, each bit that is 1 in PWDATA[4:0]. If a bit's event happens on the same edge as its clear, the bit is 1 after the edge.

## Interrupts

| INTSTAT bit | Name | Type | Value |
|---|---|---|---|
| 0 | DONE | sticky, W1C | Sets on the edge on which a command completes (see "Ending a command" and "Status polling"). |
| 1 | ERR | read-only | OR of ERRSRC[4:0], in the same cycle. |
| 2 | TMO | sticky, W1C | Sets on the edge on which a command times out. |
| 3 | TXWM | read-only | 1 while TXLVL is less than or equal to FIFOCFG.TXWM. |
| 4 | RXWM | read-only | 1 while RXLVL is greater than or equal to FIFOCFG.RXWM. |

An INTSTAT write clears DONE on its write edge if PWDATA[0] = 1, and TMO if PWDATA[2] = 1. If DONE (or TMO) sets on the same edge as its clear, it is 1 after the edge. Writing INTSTAT has no effect on ERR, TXWM and RXWM; ERR clears only through ERRSRC. TXWM and RXWM follow the current FIFO levels and watermark fields with no delay; with TXWM = 8 or more, INTSTAT.TXWM is always 1; with RXWM = 0 INTSTAT.RXWM is always 1, and with RXWM = 9 or more it is always 0.

`IRQ` is a register (reset 0). On every edge it takes the OR, over the five bits, of (INTSTAT bit AND INTEN bit), using the values in the cycle before the edge. So `IRQ` follows the masked status one cycle late.

## Reset

While PRESETn = 0: every register holds its reset value from the register map; both FIFOs are empty; there is no command (BUSY = 0, POLLING = 0, STALL = 0); the deselect and interval counters are 0; POLLSTAT is 0; `cs_n_o` = 1, `sck_o` = 0, `mosi_o` = 0, `IRQ` = 0. A reset during a transaction ends it as soon as PRESETn is 0: `cs_n_o` becomes 1 without any hold time, and no DONE, TMO or ERRSRC flag is set by it.
