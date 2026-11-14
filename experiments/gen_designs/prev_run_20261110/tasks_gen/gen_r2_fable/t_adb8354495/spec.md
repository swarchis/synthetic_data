# gen_spiflash: SPI NOR flash controller with APB interface

A single-chip-select SPI master for serial NOR flash. Software describes one flash command in registers (opcode, 0, 3 or 4 address bytes, 0 to 15 dummy clocks, a data length and a direction) and starts it by writing the command register. Data bytes pass through an 8-entry TX FIFO and an 8-entry RX FIFO; the controller pauses the serial clock, with chip select still low, when it needs the next byte to send and the TX FIFO is empty, or when it has received a byte and the RX FIFO is full (or, if so configured, gives up the operation instead); "FIFO stalls" gives the exact rule. A command can be preceded by an automatic write-enable frame and followed by automatic status polling: the controller repeats a status-read frame at a programmable interval until a chosen status bit reads 0, or until a timeout expires. The serial clock is PCLK divided by a programmable ratio, in SPI mode 0 or 3, with a programmable receive sample point and programmable chip-select setup, hold and minimum deselect times. There are done, error, timeout, abort and FIFO-level interrupts, and a running operation can be aborted.

The file `gen_r2_fable.v` contains these modules: `gen_spiflash` (top: APB registers, error flags, interrupts), `spif_seq` (operation sequencer and status polling), `spif_engine` (frame engine and serial pins), `spif_fifo` (byte FIFO, used twice) and `spif_sync` (input synchronizer). Tests use only the top-level ports.

## Conventions

- An **edge** is a rising edge of PCLK. A **cycle** is the time between two consecutive edges. Apart from the asynchronous reset, state changes only on edges.
- Every rule of the form "on an edge where *condition*, X becomes V" evaluates the condition, and every value used to compute V, with the register values, FIFO levels and input pin values that exist **just before** that edge. X has its new value after the edge. In particular, a register written by an APB write on an edge is still seen with its old value by everything else that happens on that same edge.
- When rules are given "in this order", only the first one whose condition holds is applied.
- "Edge E - n" is the n-th edge before edge E.
- Bit 0 is the least significant bit. Serial data is sent and received most significant bit first.

## Ports

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: every register takes its reset value as soon as PRESETn falls and holds it while PRESETn is 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [11:2] are decoded; bits [31:12] and [1:0] are ignored. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt request (see "Interrupts"). Reset value 0. |
| sck_o | out | 1 | Serial clock. Reset value 0. |
| cs_n_o | out | 1 | Chip select, active low. Reset value 1. |
| mosi_o | out | 1 | Serial data out. Reset value 0. |
| miso_i | in | 1 | Serial data in. |

`sck_o`, `cs_n_o` and `mosi_o` are functions of registers only, so they change only just after an edge (or at reset). `miso_i` affects nothing except through the sampling described in "Receive path".

## APB writes and reads

- **Writes.** A write happens on an edge where PSEL = 1, PENABLE = 1 and PWRITE = 1. The register selected by PADDR[11:2] takes the fields listed for it from PWDATA. Writes to unmapped offsets, to read-only registers and to reserved bits do nothing. There is no error response.
- **Reads.** PRDATA is combinational: in every cycle (not only during a transfer, and whatever PSEL, PENABLE and PWRITE are) it shows the current value of the register selected by PADDR[11:2]. Reserved bits read 0. Unmapped offsets and the write-only register TXDATA read `0x00000000`.
- **Read side effect.** The only read with a side effect is RXDATA: on an edge where PSEL = 1, PENABLE = 1, PWRITE = 0 and PADDR[11:2] selects RXDATA, the RX FIFO is popped (see "FIFOs"). No other read changes anything.
- PREADY is always 1, so every transfer completes in its access cycle.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | CTRL | 11 | RW | 0x00000000 | Enable, clock polarity, stall mode, and the abort and flush command bits. |
| 0x04 | STATUS | 28 | R | 0x05000000 | Live status. |
| 0x08 | CLKDIV | 10 | RW | 0x00000003 | [7:0] DIV: serial clock divider. [9:8] SDLY: receive sample delay. |
| 0x0C | CSTIME | 24 | RW | 0x00030101 | [3:0] SETUP, [11:8] HOLD, [23:16] DESEL: chip-select times. |
| 0x10 | CMD | 17 | RW | 0x00000000 | Command description. Writing it starts an operation. |
| 0x14 | ADDR | 32 | RW | 0x00000000 | Flash address for the next command. |
| 0x18 | LEN | 16 | RW | 0x00000000 | Number of data bytes for the next command (0 = no data). |
| 0x1C | REMAIN | 16 | R | 0x00000000 | Data bytes of the current frame not yet transferred. |
| 0x20 | TXDATA | 8 | W | (reads 0) | A write pushes PWDATA[7:0] into the TX FIFO. |
| 0x24 | RXDATA | 8 | R | 0x00000000 | Oldest RX FIFO byte; 0x00 when the RX FIFO is empty. A read transfer pops it. |
| 0x28 | FIFOCTL | 20 | RW | 0x00000000 | [3:0] TXTHR, [11:8] RXTHR: FIFO interrupt thresholds. [19:16] TXSTART: TX FIFO level needed to start a frame that sends data (see "Frame engine"). |
| 0x2C | ERRSTAT | 6 | R, write 1 to clear | 0x00000000 | Error flags. |
| 0x30 | POLLCFG | 24 | RW | 0x00100005 | [7:0] OPCODE, [10:8] BIT, [23:16] INTERVAL: status polling. |
| 0x34 | POLLTIME | 32 | RW | 0x0000000F | [7:0] PRESC, [8] TOSEL, [31:16] TIMEOUT: poll time base and timeout. |
| 0x38 | POLLSTAT | 32 | R | 0x00000000 | [7:0] STATUS, [15:8] COUNT, [31:16] TOCNT: polling results. |
| 0x3C | WRENOP | 8 | RW | 0x00000006 | [7:0] OPCODE: opcode of the write-enable frame. |
| 0x40 | IE | 6 | RW | 0x00000000 | Interrupt enables, same bit order as RIS. |
| 0x44 | RIS | 6 | R, write 1 to clear | 0x00000010 | Raw interrupt status. |
| 0x48 | MIS | 6 | R | 0x00000000 | RIS AND IE. |

Every other offset (0x4C to 0xFFC) is unmapped. Bits of a register that are not listed are reserved. RW fields read back the value last written, except CMD (see "Starting an operation") and the CTRL command bits.

### CTRL (0x00)

| Bits | Name | Meaning |
|---|---|---|
| 0 | EN | Controller enable. A CMD write is accepted only while EN = 1 (see "Starting an operation"), and the poll time base runs only while EN = 1 (see "Poll time base"). EN is used nowhere else: clearing it does not abort or reset an operation that is already running. |
| 1 | CPOL | Clock polarity: 0 = SPI mode 0 (`sck_o` idles low), 1 = SPI mode 3 (`sck_o` idles high). See "Serial clock". |
| 2 | NOSTALL | 0 = a FIFO stall (a byte fetch that finds the TX FIFO empty, or a byte store that finds the RX FIFO full) makes the frame wait. 1 = a FIFO stall is an error and aborts the operation. See "FIFO stalls". |
| 8 | ABORT | Write 1 to request an abort (see "Abort"). Reads 0. |
| 9 | TXFLUSH | Write 1 to empty the TX FIFO on the write edge. Reads 0. |
| 10 | RXFLUSH | Write 1 to empty the RX FIFO on the write edge. Reads 0. |

Every write to CTRL stores PWDATA[0] in EN, PWDATA[1] in CPOL and PWDATA[2] in NOSTALL, whatever bits 8 to 10 are. Bits 8 to 10 are not stored; each acts on its own, on the write edge.

### STATUS (0x04, read only)

| Bits | Name | Meaning |
|---|---|---|
| 0 | BUSY | An operation is in progress: SEQ is not 0. |
| 1 | CSACT | NOT `cs_n_o`. |
| 2 | DESEL | The deselect counter is not 0. |
| 3 | ABORTP | An abort is pending. |
| 6:4 | SEQ | Sequencer state: 0 IDLE, 1 WREN, 2 CMD, 3 PWAIT, 4 POLL (see "Operation sequencer"). |
| 7 | TEXP | The poll timeout has expired (see "Status polling"). |
| 10:8 | STATE | Frame engine state: 0 IDLE, 1 SETUP, 2 LOW, 3 HIGH, 4 TXWAIT, 5 RXWAIT, 6 HOLD (see "Frame engine"). |
| 13:12 | PHASE | Field of the frame: 0 opcode, 1 address, 2 dummy, 3 data. It becomes 0 when a frame starts, changes only as described in "Frame engine", and keeps its last value after the frame. |
| 19:16 | TXLVL | TX FIFO level, 0 to 8. |
| 23:20 | RXLVL | RX FIFO level, 0 to 8. |
| 24 | TXEMPTY | TX FIFO level is 0. |
| 25 | TXFULL | TX FIFO level is 8. |
| 26 | RXEMPTY | RX FIFO level is 0. |
| 27 | RXFULL | RX FIFO level is 8. |

### CMD (0x10)

| Bits | Name | Meaning |
|---|---|---|
| 7:0 | OPCODE | First byte of the command frame. |
| 9:8 | ADDRLEN | 0 = no address, 1 = 3 address bytes (ADDR[23:0]), 2 = 4 address bytes (ADDR[31:0]), 3 = reserved, behaves as 0 (no address). |
| 13:10 | DUMMY | Number of dummy clocks after the address, 0 to 15. |
| 14 | DIR | Direction of the data bytes: 0 = read (flash to RX FIFO), 1 = write (TX FIFO to flash). |
| 15 | POLL | 1 = run status polling after the command frame. |
| 16 | WREN | 1 = send a write-enable frame before the command frame. |

## FIFOs

The TX FIFO and the RX FIFO each hold up to 8 bytes, first in first out, and each has a level (0 to 8, reset 0). On every edge, with the level as it is before the edge:

- a push is accepted only if the level is below 8; a pop is accepted only if the level is above 0;
- an accepted push without an accepted pop adds 1 to the level, an accepted pop without an accepted push subtracts 1, and both together leave it unchanged (the oldest byte leaves, the new byte becomes the newest);
- a flush sets the level to 0 and discards every byte, including a byte pushed on that same edge.

**TX FIFO.** A write to TXDATA is a push of PWDATA[7:0]. If it is not accepted (level 8 before the edge) the byte is dropped and ERRSTAT.TXOVF is set, even if the frame engine pops a byte on that same edge. The pop is the frame engine's byte fetch (see "Frame engine"); the engine fetches only when the level is above 0. The flush is a CTRL write with PWDATA[9] = 1. A fetch on the same edge as a flush still obtains the byte that was the oldest before the edge.

**RX FIFO.** The push is the frame engine storing a received byte; the engine stores only when the level is below 8. A read transfer of RXDATA is a pop. If it is not accepted (level 0 before the edge) nothing is popped and ERRSTAT.RXUNF is set, even if the engine stores a byte on that same edge. The flush is a CTRL write with PWDATA[10] = 1; a byte the engine stores on that same edge is lost, and the engine continues as if it had been stored. RXDATA shows the oldest byte, or 0x00 while the level is 0.

Neither FIFO is changed by the start, the end or the abort of an operation: bytes left in them stay there.

## Operation sequencer

An **operation** is an optional write-enable frame, then one command frame, optionally followed by status polling. A **frame** is one period with `cs_n_o` low; the **frame-end edge** is the edge on which `cs_n_o` goes from 0 to 1. The sequencer state SEQ (STATUS[6:4], reset 0) is IDLE (0), WREN (1), CMD (2), PWAIT (3) or POLL (4). BUSY is 1 whenever SEQ is not 0. While SEQ is 1, 2 or 4, a frame is *requested* from the frame engine.

### Starting an operation

A write to CMD is **accepted** if EN = 1 and BUSY = 0. On that edge:

- CMD takes PWDATA[16:0];
- the *command address* takes the value of ADDR and the *command length* takes the value of LEN (later writes to ADDR and LEN do not affect the running operation);
- POLLSTAT.COUNT becomes 0;
- SEQ becomes 1 if PWDATA[16] (WREN) is 1, otherwise 2.

A CMD write that is not accepted changes none of these. It sets ERRSTAT.CMDBUSY if BUSY = 1 and ERRSTAT.CMDDIS if EN = 0 (both, if both hold). CMD therefore reads back the last accepted command.

### Sequencer rules

An operation **ends** in one of three ways: DONE, TIMEOUT or ABORTED. On the edge where it ends, SEQ becomes 0 and ABORTP becomes 0. On the edge after that one, RIS.DONE, RIS.TIMEOUT or RIS.ABORTED respectively is set (see "Interrupts"). On every edge:

| SEQ | Rules, in this order |
|---|---|
| 0 IDLE | An accepted CMD write makes SEQ 1 or 2. |
| 1 WREN | On the frame-end edge: if ABORTP = 1 the operation ends ABORTED; otherwise SEQ becomes 2. On any other edge: if ABORTP = 1 and STATE = 0 (IDLE), the operation ends ABORTED. |
| 2 CMD | On the frame-end edge: if ABORTP = 1 the operation ends ABORTED; otherwise if CMD.POLL = 1 the poll sequence starts (SEQ becomes 3, see "Status polling"); otherwise the operation ends DONE. On any other edge: if ABORTP = 1 and STATE = 0 (IDLE), the operation ends ABORTED. |
| 3 PWAIT | If ABORTP = 1 the operation ends ABORTED. Otherwise if TEXP = 1 it ends TIMEOUT. Otherwise if the interval counter is 0, SEQ becomes 4. |
| 4 POLL | On the frame-end edge: if ABORTP = 1 the operation ends ABORTED; otherwise the poll is evaluated (see "Status polling"). On any other edge: if ABORTP = 1 and STATE = 0 (IDLE), the operation ends ABORTED. |

When an operation ends ABORTED on an edge that is not a frame-end edge, the frame that was requested never happens.

### Abort

ABORTP (STATUS[3], reset 0) becomes 1 on an edge with a CTRL write that has PWDATA[8] = 1 while BUSY = 1, unless the operation ends on that same edge (then ABORTP is 0 after the edge, and the operation ends the way it would have without the write). With BUSY = 0 the ABORT bit does nothing. ABORTP also becomes 1 on a FIFO stall while CTRL.NOSTALL = 1 (see "FIFO stalls"). ABORTP returns to 0 only when the operation ends. Its effects are the ones listed in the sequencer rules above and in the frame engine rules below, whichever way it was set.

## Frame engine

### Frame contents

A frame sends an opcode byte, then optionally an address, then optionally dummy clocks, then optionally data bytes.

| | Write-enable frame (SEQ = 1) | Command frame (SEQ = 2) | Poll frame (SEQ = 4) |
|---|---|---|---|
| Opcode | WRENOP.OPCODE, taken on the edge where `cs_n_o` falls | CMD.OPCODE | POLLCFG.OPCODE, taken on the edge where `cs_n_o` falls |
| Address | none | per CMD.ADDRLEN, from the command address | none |
| Dummy clocks | 0 | CMD.DUMMY | 0 |
| Data length | 0 | the command length | 1 |
| Direction | (no data) | CMD.DIR | read; the byte is not stored in the RX FIFO |

### State and timing

The engine state is STATUS.STATE (reset 0, IDLE). The engine also has an 8-bit **phase timer**, a **bit counter**, the PHASE field, REMAIN, and an 8-bit **deselect counter**; all reset to 0.

Three actions are used in the table:

- **start a bit:** STATE becomes LOW and the phase timer takes CLKDIV.DIV;
- **enter HOLD:** STATE becomes HOLD and the phase timer takes CSTIME.HOLD;
- **end of field:** see "End of a field".

On every edge:

| STATE | Rules, in this order |
|---|---|
| 0 IDLE | If a frame is requested, ABORTP = 0, the deselect counter is 0 and the start level is met (see below), the frame starts: `cs_n_o` becomes 0, STATE becomes SETUP, the phase timer takes CSTIME.SETUP, PHASE becomes 0, the bit counter becomes 7, and REMAIN takes the frame's data length. Otherwise STATE stays IDLE and none of these change. |
| 1 SETUP | If ABORTP = 1, enter HOLD. Otherwise if the phase timer is 0, start a bit. Otherwise the phase timer decrements. |
| 2 LOW | If the phase timer is 0: STATE becomes HIGH and the phase timer takes CLKDIV.DIV. Otherwise the phase timer decrements. ABORTP is not looked at in this state. |
| 3 HIGH | If the phase timer is not 0, it decrements. Otherwise the bit ends: if ABORTP = 1, enter HOLD; otherwise if the bit counter is not 0, it decrements and a bit starts (the next bit of the same field); otherwise the field ends. |
| 4 TXWAIT | If ABORTP = 1, enter HOLD. Otherwise fetch a byte (see below). |
| 5 RXWAIT | If ABORTP = 1, enter HOLD. Otherwise store the byte (see below). |
| 6 HOLD | If the phase timer is 0: `cs_n_o` becomes 1, STATE becomes IDLE and the deselect counter takes CSTIME.DESEL (this is the frame-end edge). Otherwise the phase timer decrements. ABORTP is not looked at in this state. |

CLKDIV.DIV, CSTIME.SETUP and CSTIME.HOLD are read only on the edges named above, and CSTIME.DESEL only on the frame-end edge. The value 0 is not a special case for any of them: a state that loads the phase timer with N lasts N + 1 cycles (one cycle for N = 0), except that SETUP ends on the first edge that finds ABORTP = 1.

**Deselect counter.** On the frame-end edge it takes CSTIME.DESEL. On every other edge it decrements if it is not 0. Nothing else changes it (in particular, an operation that ends without a frame does not).

**Start level.** A command frame in the write direction whose command length is not 0 can start only on an edge where the TX FIFO level is at least FIFOCTL.TXSTART. For every other frame (write-enable frames, poll frames, and command frames in the read direction or with command length 0) the start level is always met.

### End of a field

When the last bit of a field ends (STATE = HIGH, phase timer 0, ABORTP = 0, bit counter 0), on that edge:

- **PHASE = 0 (opcode):** the address follows if this is a command frame and CMD.ADDRLEN is 1 or 2; otherwise dummy follows if the frame has dummy clocks; otherwise data follows if REMAIN is not 0; otherwise enter HOLD.
- **PHASE = 1 (address):** dummy follows if the frame has dummy clocks; otherwise data follows if REMAIN is not 0; otherwise enter HOLD.
- **PHASE = 2 (dummy):** data follows if REMAIN is not 0; otherwise enter HOLD.
- **PHASE = 3 (data), write direction:** REMAIN decrements. If REMAIN was 1, enter HOLD; otherwise fetch a byte.
- **PHASE = 3 (data), read direction or poll frame:** store the byte.

What "follows" means, on the same edge:

- **address:** PHASE becomes 1, the bit counter becomes 23 (ADDRLEN = 1) or 31 (ADDRLEN = 2), and a bit starts;
- **dummy:** PHASE becomes 2, the bit counter becomes DUMMY - 1, and a bit starts;
- **data:** PHASE becomes 3; in the write direction fetch a byte; in the read direction (and in a poll frame) the bit counter becomes 7 and a bit starts.

**Fetch a byte** (write direction). If the TX FIFO is not empty: it is popped, the popped byte becomes the byte to send, the bit counter becomes 7, and a bit starts. Otherwise STATE becomes TXWAIT (or stays TXWAIT).

**Store the byte** (read direction and poll frames).
- Poll frame: REMAIN decrements (from 1 to 0) and the engine enters HOLD. Nothing is pushed.
- Command frame: if the RX FIFO is not full, the receive shift register (see "Receive path") is pushed, REMAIN decrements, and then, if REMAIN was 1, the engine enters HOLD, otherwise the bit counter becomes 7 and a bit starts. If the RX FIFO is full, STATE becomes RXWAIT (or stays RXWAIT), and nothing else changes.

A field has (initial bit counter + 1) bits: 8 for the opcode, 24 or 32 for the address, DUMMY for the dummy field, 8 for each data byte. REMAIN changes only as stated here and at the start of a frame; it keeps its value after the frame, including after an abort.

### FIFO stalls

A **TX stall** happens on every edge on which a byte fetch finds the TX FIFO empty, that is, on the edge where STATE becomes TXWAIT and on every later edge where the fetch is tried again and fails. An **RX stall** happens on every edge on which the byte store of a command frame finds the RX FIFO full (STATE becomes or stays RXWAIT).

With CTRL.NOSTALL = 0 a stall has no other effect: the engine waits as described above. With CTRL.NOSTALL = 1, on the edge of a TX stall ERRSTAT.TXUNDR is set and ABORTP becomes 1, and on the edge of an RX stall ERRSTAT.RXOVR is set and ABORTP becomes 1. NOSTALL is looked at on the edge of each stall.

### Serial clock

The **active polarity** is a 1-bit register (reset 0). On every edge where `cs_n_o` is 1 it takes CTRL.CPOL; while `cs_n_o` is 0 it holds.

`sck_o` is 1 while STATE = HIGH, 0 while STATE = LOW, and equal to the active polarity in every other state.

### Serial data out

`mosi_o` is 0 except while STATE is LOW or HIGH in one of these fields, where it carries the current bit for the whole bit (both states):

- opcode: bit i of the field (i = 0 first) is bit 7 - i of the frame's opcode;
- address: with ADDRLEN = 1, bit i is command address bit 23 - i; with ADDRLEN = 2 it is command address bit 31 - i;
- data in the write direction: bit i of a byte is bit 7 - i of the fetched byte.

`mosi_o` is 0 during dummy clocks, during data in the read direction, and in SETUP, TXWAIT, RXWAIT, HOLD and IDLE.

### Receive path

`miso_i` is sampled on every edge into a two-stage synchronizer (both stages reset to 0).

The **receive shift register** is 8 bits wide (reset 0). On an edge E, with k = CLKDIV.SDLY: if STATE went from LOW to HIGH on edge E - k (on edge E itself when k = 0), the register shifts left by one on edge E, and its bit 0 takes the value of `miso_i` that was sampled on edge E - 2. On every other edge it holds.

It shifts in this way for every bit of every field of every frame (opcode, address, dummy and data alike), and nothing clears it between bytes or frames. The byte pushed into the RX FIFO, and the byte evaluated by a poll, is the value of this register just before the edge of the push or of the evaluation.

## Status polling

### Poll time base

An 8-bit down counter (reset 0). On every edge: if EN = 0 or the counter is 0, it takes POLLTIME.PRESC; otherwise it decrements. A **poll tick** happens on every edge where EN = 1 and the counter is 0. The time base runs whenever EN = 1, whether or not an operation is in progress. PRESC = 0 is not a special case: the counter then reloads with 0, so once it is 0 every edge with EN = 1 is a poll tick.

### Poll sequence

The poll sequence starts on the frame-end edge of a command frame with CMD.POLL = 1 and ABORTP = 0. On that edge SEQ becomes 3, the interval counter takes POLLCFG.INTERVAL, the timeout counter (POLLSTAT.TOCNT) takes POLLTIME.TIMEOUT, and the timeout becomes *armed* if that TIMEOUT value is not 0, and *not armed* if it is 0.

- **Interval counter** (8 bits, reset 0): takes POLLCFG.INTERVAL on every edge on which SEQ becomes 3. On a poll tick with SEQ = 3 it decrements if it is not 0.
- **Timeout counter** (TOCNT, 16 bits, reset 0): with POLLTIME.TOSEL = 0, it decrements, if it is not 0, on every poll tick with SEQ = 3 or 4. With TOSEL = 1 it decrements, if it is not 0, on every edge on which a poll is evaluated, and poll ticks do not change it. It keeps its value when the operation ends.
- **TEXP** (STATUS[7]) is 1 when the timeout is armed and TOCNT is 0. It is a level, so it stays 1 after the operation ends, until the next poll sequence starts. The armed flag resets to 0.

In PWAIT the sequencer applies the rules of the table in "Sequencer rules". In POLL it requests a poll frame. On the frame-end edge of a poll frame with ABORTP = 0 the poll is **evaluated**:

- POLLSTAT.STATUS takes the received byte (the receive shift register), and POLLSTAT.COUNT increments unless it is 255;
- then, in this order: if bit POLLCFG.BIT of the received byte is 0, the operation ends DONE; otherwise if TEXP = 1, it ends TIMEOUT; otherwise SEQ becomes 3 and the interval counter takes POLLCFG.INTERVAL.

A poll frame that ends with ABORTP = 1 is not evaluated: POLLSTAT.STATUS, POLLSTAT.COUNT and (with TOSEL = 1) TOCNT do not change. POLLSTAT.STATUS changes only at an evaluation; POLLSTAT.COUNT only at an evaluation and at an accepted CMD write.

## Errors

ERRSTAT bits (reset 0):

| Bit | Name | Set on an edge with |
|---|---|---|
| 0 | CMDBUSY | a CMD write while BUSY = 1 |
| 1 | CMDDIS | a CMD write while EN = 0 |
| 2 | TXOVF | a TXDATA write while the TX FIFO level is 8 |
| 3 | RXUNF | a read transfer of RXDATA while the RX FIFO level is 0 |
| 4 | TXUNDR | a TX stall while CTRL.NOSTALL = 1 |
| 5 | RXOVR | an RX stall while CTRL.NOSTALL = 1 |

A write to ERRSTAT clears each of bits 5:0 whose PWDATA bit is 1. If a bit's set condition occurs on the same edge as a write that clears it, the bit is 1 after the edge.

## Interrupts

| RIS bit | Name | Type | Meaning |
|---|---|---|---|
| 0 | DONE | sticky | An operation ended DONE. |
| 1 | ERR | level | OR of ERRSTAT[5:0]. |
| 2 | TIMEOUT | sticky | An operation ended TIMEOUT. |
| 3 | ABORTED | sticky | An operation ended ABORTED. |
| 4 | TXLVL | level | TX FIFO level <= FIFOCTL.TXTHR. |
| 5 | RXLVL | level | RX FIFO level > FIFOCTL.RXTHR. |

A sticky bit (reset 0) is set on the edge after the edge on which the operation ends (so one cycle after BUSY goes to 0), and stays 1 until cleared. A write to RIS clears each of bits 0, 2 and 3 whose PWDATA bit is 1; if the write lands on the edge on which the bit is set, the bit is 1 after the edge. Level bits follow their condition combinationally and are not changed by writes to RIS.

MIS = RIS AND IE. `IRQ` is a register (reset 0): on every edge it takes the OR of the six MIS bits.
