# gen_spiflash: SPI NOR flash controller with APB interface

A controller for a serial NOR flash on a single-bit SPI bus (`sck_o`, `cs_n_o`, `mosi_o`, `miso_i`). Software writes a command descriptor (opcode, 0 / 3 / 4 address bytes, 0 to 15 dummy clocks, data direction), an address and a data byte count, and the controller generates the whole frame: chip select with programmable setup, hold and minimum deselect times, SCK from a programmable divider in SPI mode 0 or mode 3, and data bytes taken from an 8-entry TX FIFO or delivered into an 8-entry RX FIFO. When a FIFO cannot keep up, the controller stalls SCK instead of losing data, and resumes once the FIFO has passed its programmable watermark. An operation can begin with a separate write-enable frame and can end with automatic status polling: a status-read frame is repeated at a programmable interval until a chosen status bit shows "ready", or until a timeout expires. There are done, error, timeout and abort interrupts, two FIFO watermark interrupts, and an abort request.

The file contains these modules: `gen_spiflash` (top: APB registers, FIFOs, error flags, interrupts), `spiflash_tick` (SCK divider), `spiflash_sync` (MISO synchronizer), `spiflash_fifo` (8-entry FIFO, two instances), `spiflash_seq` (operation sequencer: stages, polling, timeout, abort) and `spiflash_engine` (frame engine: chip-select timing and bit shifting). Tests use only the top-level ports.

## Ports (gen_spiflash)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Everything is clocked by its rising edge. |
| PRESETn | in | 1 | Reset, active low, **asynchronous** (see "Reset"). |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [7:2] are decoded. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt request (a register, see "Interrupts"). |
| sck_o | out | 1 | SPI clock. A register. |
| cs_n_o | out | 1 | Chip select, active low. A register. |
| mosi_o | out | 1 | Serial data to the flash. A register. |
| miso_i | in | 1 | Serial data from the flash. |

## Conventions

- An **edge** is a rising edge of PCLK. Every register in the block, including `sck_o`, `cs_n_o`, `mosi_o` and `IRQ`, changes only on an edge (or by reset).
- A rule of the form "on an edge where X: Y" is evaluated with the values that all registers and all inputs have **just before** that edge. What the rule changes is visible after that edge. A condition written with a register or field name (BUSY, EN, STAGE, REMAIN, a FIFO level, a counter, ...) always means its value before the edge.
- Where several rules could change the same register on the same edge, the text gives the priority. Rules for different registers apply independently on the same edge.
- Bits not listed in a register's field table are **reserved**: they ignore writes and always read as 0, whatever was written to them. This holds for the bits above a register's highest field and equally for gaps between fields (CTRL[3:2] and [7:6], CMD[11:10], STATUS[7:6] and [11], WMARK[7:4], POLLCFG[3] and [15:5]). The "Read mask" column of the register map gives, for every register, exactly the bits that are not reserved.

## Reset

While PRESETn = 0 every register holds its reset value; it takes it as soon as PRESETn falls, without waiting for a clock. Writes during reset are lost. The reset state is: all registers as in the register map; both FIFOs empty with read and write positions 0 and all eight entries 0x00; no operation (STAGE = 0, PHASE = 0, abort-pending flag 0); every counter described below 0; the timeout-armed flag 0; both MISO synchronizer flip-flops 1; `sck_o` = 0, `cs_n_o` = 1, `mosi_o` = 0, `IRQ` = 0.

## APB writes and reads

- **Write transfer:** an edge with PSEL = 1, PENABLE = 1 and PWRITE = 1. It addresses the register selected by PADDR[7:2] (the offset divided by 4) and uses PWDATA at that edge. PADDR[31:8] and PADDR[1:0] are ignored, so every register is also reached at any address with the same bits [7:2]. A write to a read-only register or to an unmapped offset does nothing. There is no error response and PREADY is always 1.
- **Read data:** PRDATA is combinational. In every cycle (whatever PSEL, PENABLE and PWRITE are) it shows the current value of the register selected by PADDR[7:2], with every reserved and write-only bit 0 (see the "Read mask" column of the register map). Offsets 0x50 to 0xFC (no register) and the write-only register TXDATA read as 0x00000000.
- **Read transfer:** an edge with PSEL = 1, PENABLE = 1 and PWRITE = 0. The only read with a side effect is a read transfer at RXDATA, which pops the RX FIFO on that edge (see "FIFOs"). No other register changes when it is read.

## Register map

| Offset | Name | Width | Access | Reset | Read mask | Meaning |
|---|---|---|---|---|---|---|
| 0x00 | CTRL | 9 | RW / W | 0x00000000 | 0x00000003 | Enable, SPI mode; write-only FIFO flush and abort bits. |
| 0x04 | CLKDIV | 8 | RW | 0x00000001 | 0x000000FF | DIV: SCK divider (see "Ticks"). |
| 0x08 | CSTIME | 16 | RW | 0x00000211 | 0x0000FFFF | Chip-select setup, hold and deselect times. |
| 0x0C | CMD | 19 | RW | 0x00000000 | 0x0007F3FF | Command descriptor. A write starts an operation or is rejected (see "Operations"). |
| 0x10 | ADDR | 32 | RW | 0x00000000 | 0xFFFFFFFF | Address sent in the address bytes of the command frame. |
| 0x14 | LEN | 16 | RW | 0x00000000 | 0x0000FFFF | Number of data bytes of the next operation. |
| 0x18 | REMAIN | 16 | R | 0x00000000 | 0x0000FFFF | Data bytes still to transfer in the current (or last) operation. |
| 0x1C | TXDATA | 8 | W | reads 0 | 0x00000000 | A write pushes PWDATA[7:0] into the TX FIFO. |
| 0x20 | RXDATA | 8 | R | 0x00000000 | 0x000000FF | The RX FIFO entry at the read position; a read transfer pops it. |
| 0x24 | STATUS | 24 | R | 0x00005020 | 0x00FFF73F | Controller and FIFO status. |
| 0x28 | WMARK | 12 | RW | 0x00000000 | 0x00000F0F | FIFO watermarks, used by the TXLOW and RXHIGH interrupts and by the stall resume test. |
| 0x2C | AUXOP | 16 | RW | 0x00000605 | 0x0000FFFF | Opcodes of the status-read and write-enable frames. |
| 0x30 | POLLCFG | 32 | RW | 0x00100000 | 0xFFFF0017 | Status polling: bit number, ready polarity, interval. |
| 0x34 | POLLTMO | 24 | RW | 0x00001000 | 0x00FFFFFF | TIMEOUT: status polling timeout in PCLK cycles; 0 = no timeout. |
| 0x38 | POLLSTAT | 12 | R | 0x00000000 | 0x00000FFF | Last status byte and number of status reads. |
| 0x3C | POLLTMR | 24 | R | 0x00000000 | 0x00FFFFFF | The polling timeout counter. |
| 0x40 | ERRSTAT | 3 | R / W1C | 0x00000000 | 0x00000007 | Error cause flags. |
| 0x44 | RIS | 6 | R / W1C | 0x00000010 | 0x0000003F | Raw interrupt status. |
| 0x48 | IE | 6 | RW | 0x00000000 | 0x0000003F | Interrupt enable. |
| 0x4C | MIS | 6 | R | 0x00000000 | 0x0000003F | Masked interrupt status: RIS AND IE. |

**Width** is the position of the register's highest defined bit plus one. It is not a count of implemented bits: CTRL, CMD, STATUS, WMARK and POLLCFG have reserved bits below their highest field.

**Read mask** lists the bits of PRDATA that can read as 1 at that offset. Every PRDATA bit outside the read mask (reserved bits, the write-only CTRL bits, all of TXDATA) reads 0 at all times. For CTRL, CLKDIV, CSTIME, ADDR, LEN, WMARK, AUXOP, POLLCFG, POLLTMO and IE the read mask is also exactly the set of bits that a write transfer stores, and for CMD the set of bits that an accepted write stores. PWDATA bits outside the read mask are never stored.

Plain RW registers and fields (CLKDIV, CSTIME, ADDR, LEN, WMARK, AUXOP, POLLCFG, POLLTMO, IE, and CTRL.EN / CTRL.MODE3) take the PWDATA bits of their fields on every write transfer, whatever the controller is doing, and each field reads back what was last written to it. So a read after a write of value V returns V AND the read mask: after a write of 0xFFFFFFFF, WMARK reads 0x00000F0F and POLLCFG reads 0xFFFF0017. When and how the controller uses each value is stated in the sections below.

### CTRL (0x00)

| Bits | Name | Access | Meaning |
|---|---|---|---|
| 0 | EN | RW | Block enable (see "Ticks" and "Disabling the block"). |
| 1 | MODE3 | RW | 0: SPI mode 0, SCK rests low. 1: SPI mode 3, SCK rests high. |
| 3:2 | - | - | Reserved: ignore writes, read 0. |
| 4 | TXFLUSH | W | Writing 1 flushes the TX FIFO on the edge of the write. Reads 0. |
| 5 | RXFLUSH | W | Writing 1 flushes the RX FIFO on the edge of the write. Reads 0. |
| 7:6 | - | - | Reserved: ignore writes, read 0. |
| 8 | ABORT | W | Writing 1 requests an abort (see "Abort"). Reads 0. |

Every write to CTRL updates EN and MODE3 from PWDATA[0] and PWDATA[1], including writes meant only to flush or abort.

### CSTIME (0x08)

| Bits | Name | Meaning |
|---|---|---|
| 3:0 | SETUP | Loaded into the setup counter when a frame starts. |
| 7:4 | HOLD | Loaded into the hold counter after the last unit of a frame. |
| 15:8 | DESEL | Loaded into the deselect counter when a frame end or an abort raises chip select. |

### CMD (0x0C)

| Bits | Name | Meaning |
|---|---|---|
| 7:0 | OPCODE | Opcode byte of the command frame. |
| 9:8 | ABYTES | Address bytes: 00 none, 01 three (ADDR[23:0]), 10 or 11 four (ADDR[31:0]). |
| 11:10 | - | Reserved: ignore writes, read 0. |
| 15:12 | DUMMY | Number of dummy bit slots (SCK cycles) after the address, 0 to 15. |
| 16 | DIR | Direction of the data bytes: 0 receive into the RX FIFO, 1 transmit from the TX FIFO. |
| 17 | POLL | 1: after the command frame, poll the flash status (see "Status polling"). |
| 18 | WREN | 1: send a write-enable frame before the command frame. |

CMD reads back the fields of the last accepted write.

### STATUS (0x24)

| Bits | Name | Meaning |
|---|---|---|
| 0 | BUSY | 1 while an operation is in progress: STAGE is not 0. |
| 2:1 | STAGE | 0 idle, 1 write-enable frame, 2 command frame, 3 status polling (see "Operations"). |
| 3 | ABORTP | The abort-pending flag (see "Abort"). |
| 4 | CSACT | NOT `cs_n_o`. |
| 5 | MISO | The second MISO synchronizer flip-flop (see "MISO sampling"). |
| 7:6 | - | Reserved: read 0. |
| 10:8 | PHASE | Position inside a frame: 0 no frame (`cs_n_o` = 1), 1 setup, 2 opcode, 3 address, 4 dummy, 5 data, 6 hold, 7 stalled (see "Frames"). |
| 11 | - | Reserved: reads 0. |
| 12 | TXEMPTY | TX FIFO level is 0. |
| 13 | TXFULL | TX FIFO level is 8. |
| 14 | RXEMPTY | RX FIFO level is 0. |
| 15 | RXFULL | RX FIFO level is 8. |
| 19:16 | TXLVL | TX FIFO level, 0 to 8. |
| 23:20 | RXLVL | RX FIFO level, 0 to 8. |

### WMARK (0x28), AUXOP (0x2C), POLLCFG (0x30), POLLSTAT (0x38)

| Register | Bits | Name | Meaning |
|---|---|---|---|
| WMARK | 3:0 | TXWM | TX watermark: RIS.TXLOW is 1 while the TX FIFO level <= TXWM. Used by the TXLOW interrupt and by the resume test of a stalled transmit (see "Frames"). |
| WMARK | 7:4 | - | Reserved: ignore writes, read 0. |
| WMARK | 11:8 | RXWM | RX watermark: RIS.RXHIGH is 1 while the RX FIFO level > RXWM. Used by the RXHIGH interrupt and by the resume test of a stalled receive (see "Frames"). |
| AUXOP | 7:0 | RDSR | Opcode of a status-read frame (reset 0x05). |
| AUXOP | 15:8 | WREN | Opcode of the write-enable frame (reset 0x06). |
| POLLCFG | 2:0 | BIT | Which bit of the status byte is tested. |
| POLLCFG | 3 | - | Reserved: ignores writes, reads 0. |
| POLLCFG | 4 | POL | The value of that bit that means "ready". |
| POLLCFG | 15:5 | - | Reserved: ignore writes, read 0. |
| POLLCFG | 31:16 | INTERVAL | Loaded into the poll interval counter, in PCLK cycles (reset 16). |
| POLLSTAT | 7:0 | SR | The last status byte received by a status-read frame. |
| POLLSTAT | 11:8 | COUNT | Status bytes received since polling last started; stops at 15. |

### ERRSTAT (0x40), RIS (0x44), IE (0x48), MIS (0x4C)

See "Errors" and "Interrupts".

## Ticks

All serial activity is timed by **tick edges**. An 8-bit divider counter (reset 0) changes on every edge:

- if EN = 0 it becomes 0;
- otherwise, if it is 0 it loads CLKDIV.DIV;
- otherwise it decrements by 1.

A **tick edge** is an edge at which EN = 1 and the divider counter is 0. The counter runs whenever EN = 1, whether or not an operation is in progress, and takes a new DIV value only when it reloads. With a constant DIV, tick edges are DIV + 1 cycles apart: every edge for DIV = 0, every second edge for DIV = 1. One SCK period inside a unit of a frame is two tick periods, so SCK runs at the PCLK frequency divided by 2 x (DIV + 1).

## FIFOs

There are two FIFOs, TX and RX. Each has eight one-byte entries, a write position and a read position (0 to 7, wrapping from 7 to 0) and a level (0 to 8). It is empty when the level is 0 and full when the level is 8. On each edge:

- **With a flush:** the positions and the level become 0. The entries keep their contents. A push or a pop requested on the same edge is ignored (a pushed byte is not stored).
- **Without a flush:** a requested push is *accepted* if the FIFO is not full: the byte is stored in the entry at the write position and the write position advances by 1. A push while full is dropped: nothing is stored. Independently, a requested pop is *accepted* if the FIFO is not empty: the read position advances by 1. A pop while empty does nothing. The level goes up by 1 on an accepted push without an accepted pop, down by 1 on an accepted pop without an accepted push, and is unchanged when both or neither are accepted.

Full and empty are judged before the edge, so a push onto a full FIFO is dropped even if a pop is accepted on the same edge, and a pop from an empty FIFO is ignored even if a push is accepted on the same edge.

**TX FIFO.** Push: a write transfer to TXDATA, with PWDATA[7:0]. Pop: by the controller, on the edge where a transmitted data byte starts (see "Frames"). Flush: a write transfer to CTRL with PWDATA[4] = 1. A push requested while the TX FIFO is full sets ERRSTAT.TXOVF.

**RX FIFO.** Push: by the controller, when a received data byte completes (see "Frames"). Pop: a read transfer at RXDATA. Flush: a write transfer to CTRL with PWDATA[5] = 1. RXDATA always shows the entry at the read position, also when the FIFO is empty: it then shows whatever that entry last stored (0x00 if it was never written since reset). A read transfer at RXDATA while the RX FIFO is empty sets ERRSTAT.RXUNF.

The FIFOs do not depend on EN, and nothing except a flush or reset empties them: bytes left in a FIFO when an operation ends, is aborted or is cut off stay there for the next operation.

## Operations

An operation is a sequence of up to three stages, shown in STATUS.STAGE (reset 0): 1 = write-enable frame, 2 = command frame, 3 = status polling. STAGE = 0 means no operation. STATUS.BUSY is 1 exactly when STAGE is not 0.

**Starting.** A write transfer to CMD is **accepted** if EN = 1 and BUSY = 0. On that edge CMD takes PWDATA (bits 7:0, 9:8, 15:12, 16, 17, 18), REMAIN takes the value of LEN, and STAGE becomes 1 if PWDATA[18] (WREN) is 1, else 2. A write transfer to CMD with EN = 0 or BUSY = 1 is **rejected**: CMD, REMAIN and STAGE do not change, and ERRSTAT.CMDREJ is set.

**Frame requests.** The controller requests a frame while STAGE = 1, while STAGE = 2, and while STAGE = 3 with the poll interval counter equal to 0. A requested frame starts as described in "Frames". The kind of frame is given by STAGE: a write-enable frame, the command frame, or a status-read frame.

**Frame end.** A frame *ends* on the edge where its hold time finishes and `cs_n_o` rises (see "Frames"; an abort or EN = 0 also raises `cs_n_o`, but that is not a frame end). On a frame end:

- STAGE = 1: STAGE becomes 2.
- STAGE = 2 and CMD.POLL = 0: the operation is complete. STAGE becomes 0 and RIS.DONE is set.
- STAGE = 2 and CMD.POLL = 1: STAGE becomes 3, the poll interval counter loads POLLCFG.INTERVAL, the timeout counter (POLLTMR) loads POLLTMO.TIMEOUT, the timeout-armed flag becomes 1 if POLLTMO.TIMEOUT is not 0 and 0 if it is 0, and POLLSTAT.COUNT becomes 0.
- STAGE = 3: the status byte is evaluated (see "Status polling").

**REMAIN** (reset 0) changes only when a CMD write is accepted (it loads LEN) and when a data byte of a command frame completes (it decrements by 1). It keeps its value when the operation ends, is aborted or is cut off. Writing LEN during an operation does not change REMAIN.

## Frames

A frame is everything between `cs_n_o` falling and `cs_n_o` rising. The three kinds of frame (write-enable, command, status-read) follow the same rules and differ only where STAGE is named below. Frame start, setup, slot starts, slot midpoints, unit boundaries, stall tests, hold and frame end happen on tick edges and only on tick edges; the complete per-edge rules for the `sck_o` and `mosi_o` registers are given at the end of this section. On a tick edge where an abort is carried out, none of these steps happens (see "Abort").

**Frame start.** On a tick edge where `cs_n_o` = 1, a frame is requested and the deselect counter is 0: `cs_n_o` becomes 0, PHASE becomes 1 and the 4-bit setup counter loads CSTIME.SETUP.

**Setup.** On each later tick edge with PHASE = 1: if the setup counter is 0, the opcode unit starts on this edge; otherwise the setup counter decrements by 1.

**Units.** The frame's content is a sequence of *units*. A unit is a run of consecutive *bit slots*:

| Unit | Bit slots | Bits driven on `mosi_o`, first slot first | PHASE |
|---|---|---|---|
| opcode | 8 | The opcode byte, bit 7 first: AUXOP.WREN if STAGE = 1, CMD.OPCODE if STAGE = 2, AUXOP.RDSR if STAGE = 3. | 2 |
| address byte | 8 | One byte of ADDR, bit 7 first. | 3 |
| dummy | CMD.DUMMY | All 0. | 4 |
| data byte | 8 | If STAGE = 2 and CMD.DIR = 1: the byte at the TX FIFO read position, bit 7 first. Otherwise all 0. | 5 |

The byte of a unit is read on the edge where the unit starts (the start of its first bit slot), from the values AUXOP, CMD, ADDR or the TX FIFO have before that edge; later changes do not affect the unit. Each address byte is a separate unit and reads ADDR at its own start. When a data byte with STAGE = 2 and CMD.DIR = 1 starts, the TX FIFO is popped on that edge. PHASE takes the unit's value on the edge where the unit starts.

**Bit slots.** A bit slot takes two tick periods and has three tick edges:

- **Slot start:** `sck_o` becomes 0 and `mosi_o` takes the slot's bit.
- **Slot midpoint** (the next tick edge): `sck_o` becomes 1 and the synchronized MISO value is sampled (see "MISO sampling").
- **Slot end** (the tick edge after the midpoint): if the unit has more slots, the next slot starts on this same edge. If this was the unit's last slot, this edge is a **unit boundary**.

**Unit boundary.** On a unit boundary the controller picks what follows, and it begins on the same edge. The first matching line applies:

| The unit that ended | What follows |
|---|---|
| opcode, STAGE = 1 | hold |
| opcode, STAGE = 3 | a data byte (the status byte) |
| opcode, STAGE = 2 | if CMD.ABYTES is not 00: the first address byte, ADDR[31:24] if ABYTES is 10 or 11, ADDR[23:16] if ABYTES is 01; else if CMD.DUMMY is not 0: the dummy unit; else if REMAIN is not 0: a data byte; else hold |
| address byte | if it was not ADDR[7:0]: the next lower byte of ADDR; else if CMD.DUMMY is not 0: the dummy unit; else if REMAIN is not 0: a data byte; else hold |
| dummy | if REMAIN is not 0: a data byte; else hold |
| data byte, STAGE = 2 | if REMAIN is not 0: another data byte; else hold |
| data byte, STAGE = 3 | hold |

A data byte that follows with STAGE = 2 is subject to the stall rule.

**Stall (FIFO backpressure).** On a unit boundary, a data byte with STAGE = 2 starts only if it passes the **start test**: CMD.DIR = 1 and the TX FIFO is not empty, or CMD.DIR = 0 and the RX FIFO is not full. If the start test fails, the byte does not start: PHASE becomes 7 (stalled) and `sck_o` takes MODE3. On every following tick edge with PHASE = 7 the **resume test** is made instead, and the data byte starts on the first tick edge where the resume test passes:

- CMD.DIR = 1: RIS.TXLOW is 0, that is, the TX FIFO level > WMARK.TXWM;
- CMD.DIR = 0: RIS.RXHIGH is 0 and the RX FIFO is not full, that is, the RX FIFO level <= WMARK.RXWM and the level is not 8.

Both tests use the FIFO levels and WMARK as they are before the edge. The start test is the only test made on a unit boundary, and the resume test is the only test made while stalled. The status byte of a status-read frame (STAGE = 3) is never stalled and uses neither FIFO.

**Data byte completion.** A data byte completes on the midpoint edge of its eighth bit slot. The received byte consists of the eight MISO samples taken at the midpoints of the byte's eight slots, the first sample in bit 7 and the last in bit 0. On the completion edge:

- STAGE = 2: REMAIN decrements by 1, and if CMD.DIR = 0 the received byte is pushed into the RX FIFO. With CMD.DIR = 1 the received byte is discarded.
- STAGE = 3: POLLSTAT.SR takes the received byte, and POLLSTAT.COUNT increments by 1 unless it is 15.

**Hold.** When a unit boundary is followed by hold: PHASE becomes 6, `sck_o` takes MODE3 and the 4-bit hold counter loads CSTIME.HOLD. On each later tick edge with PHASE = 6: if the hold counter is 0 the frame ends on this edge: `cs_n_o` becomes 1, PHASE becomes 0, and the deselect counter loads CSTIME.DESEL (see "Operations" for what else a frame end does); otherwise the hold counter decrements by 1.

**Deselect counter** (8 bits, reset 0). It loads CSTIME.DESEL on the edge where a frame ends and on the edge where an abort raises `cs_n_o`. On every other tick edge it decrements by 1 if it is not 0. A frame can start only when it is 0.

**`sck_o`** is a register (reset 0). While EN = 1, on every edge:

- a bit slot starts on this edge: it becomes 0;
- this edge is a slot midpoint: it becomes 1;
- otherwise, if this is not a tick edge and a bit slot is in progress (its start has passed and its end has not): it holds;
- otherwise it takes CTRL.MODE3.

So outside bit slots `sck_o` follows MODE3 one cycle later, including while `cs_n_o` is 0 (setup, stall, hold).

**`mosi_o`** is a register (reset 0). It changes only at a slot start, and becomes 0 on an edge with EN = 0. It keeps its last value at all other times, also after the frame has ended.

**Counting.** The setup, hold and deselect counters count tick edges. When the setup counter was loaded with s, the opcode unit starts on tick edge number s + 1 after the frame-start edge. When the hold counter was loaded with h, the frame ends on tick edge number h + 1 after the unit boundary that loaded it. When the deselect counter was loaded with d, the next frame can start on tick edge number d + 1 after the load edge at the earliest. With CMD.DUMMY = 0 there is no dummy unit, and when REMAIN is 0 no data byte follows.

**Example.** After reset, CLKDIV = 0 and CSTIME = 0 are written, then CTRL = 1 (LEN and MODE3 keep their reset value 0). Every edge after the CTRL write is then a tick edge. A write transfer of 0x0000009F to CMD is accepted on edge A. Numbering the following edges A+1, A+2, ..., and giving values as seen after the named edge: BUSY = 1 and STAGE = 2 after A; `cs_n_o` = 0 and PHASE = 1 after A+1; the opcode's first slot starts on A+2 (`mosi_o` = 1, PHASE = 2), its midpoint is A+3 (`sck_o` = 1), the second slot starts on A+4 (`sck_o` = 0, `mosi_o` = 0), and so on: slot k (k = 0 to 7) starts on A+2+2k. The last midpoint is A+17. A+18 is the unit boundary (PHASE = 6, `sck_o` = 0). The frame ends on A+19: `cs_n_o` = 1, PHASE = 0, STAGE = 0, BUSY = 0 and RIS.DONE = 1 after A+19.

## MISO sampling

`miso_i` passes through two flip-flops (both reset to 1). On every edge the first takes `miso_i` and the second takes the first; they run all the time, whatever EN is. STATUS.MISO shows the second flip-flop. The *synchronized MISO value* sampled at a slot midpoint is the value of the second flip-flop before that edge. So the bit sampled on a midpoint edge m is the level `miso_i` had at edge m - 2. A sample is taken at the midpoint of every bit slot, but only the samples of data bytes are used.

## Status polling

Status polling is stage 3 of an operation started with CMD.POLL = 1. It uses these registers:

- the **poll interval counter** (16 bits, reset 0): it loads POLLCFG.INTERVAL on the edge where STAGE becomes 3 and on every "poll again" (below); on every other edge where STAGE = 3 and it is not 0, it decrements by 1;
- the **timeout counter** (24 bits, reset 0, readable as POLLTMR) and the **timeout-armed flag**: both are loaded on the edge where STAGE becomes 3 (see "Operations"); on every other edge where STAGE = 3 and the counter is not 0, the counter decrements by 1. Outside stage 3 the counter and the flag hold their values;
- POLLSTAT.SR and POLLSTAT.COUNT (see "Frames", data byte completion, and "Operations", frame end). They change only as described there and keep their values after the operation.

While STAGE = 3 a status-read frame is requested whenever the poll interval counter is 0. A status-read frame is the opcode AUXOP.RDSR followed by one data byte, the status byte, during which `mosi_o` is 0. It does not use the FIFOs or REMAIN.

**Evaluation.** On the frame end of a status-read frame, using POLLSTAT.SR, POLLCFG.BIT, POLLCFG.POL, the timeout counter and the timeout-armed flag as they are before that edge, the first matching rule applies:

1. **Ready:** bit POLLCFG.BIT of POLLSTAT.SR equals POLLCFG.POL. The operation is complete: STAGE becomes 0 and RIS.DONE is set.
2. **Timeout:** the timeout-armed flag is 1 and the timeout counter is 0. STAGE becomes 0 and RIS.TMO is set (RIS.DONE is not).
3. **Poll again:** STAGE stays 3 and the poll interval counter loads POLLCFG.INTERVAL.

The timeout is tested only in this evaluation. It never cuts a frame short and never ends the wait between frames.

## Abort

The **abort-pending flag** (reset 0, shown as STATUS.ABORTP) changes on every edge, first matching rule:

1. EN = 0: it becomes 0.
2. A write transfer to CTRL with PWDATA[8] = 1 while BUSY = 1: it becomes 1.
3. A tick edge: it becomes 0.
4. Otherwise it holds.

A write of CTRL.ABORT = 1 while BUSY = 0 does not set the flag.

The abort is **carried out** on a tick edge where the abort-pending flag is 1 and BUSY = 1. On that edge nothing described in "Frames" for a tick edge happens (no frame start, slot start, midpoint, sample, byte completion, controller FIFO push or pop, setup or hold counting, stall test, frame end), and no frame-end rule of "Operations" or "Status polling" applies. Instead:

- STAGE becomes 0 and RIS.ABT is set (RIS.DONE and RIS.TMO are not);
- `cs_n_o` becomes 1 and PHASE becomes 0;
- `sck_o` takes MODE3; `mosi_o` holds;
- if `cs_n_o` was 0, the deselect counter loads CSTIME.DESEL; if `cs_n_o` was 1, the deselect counter follows its normal rule for a tick edge.

An abort does not flush the FIFOs and does not reset REMAIN, POLLSTAT, the poll interval counter or the timeout counter; each of them keeps following its own rule on the abort edge and afterwards. A tick edge with the abort-pending flag 1 and BUSY = 0 only clears the flag (rule 3).

## Disabling the block

On every edge where EN = 0: the divider counter and the deselect counter become 0, STAGE becomes 0, the abort-pending flag becomes 0, `cs_n_o` becomes 1, PHASE becomes 0, `sck_o` takes MODE3 and `mosi_o` becomes 0. This has priority over every other rule for these registers. No interrupt is raised for an operation cut off this way.

EN = 0 does not reset anything else: the configuration registers, CMD, REMAIN, the FIFOs, POLLSTAT, ERRSTAT, RIS and IE keep their values and stay writable, TXDATA pushes, RXDATA pops and flushes work as usual, the MISO flip-flops keep running, and the poll interval and timeout counters follow their own rules. Because no edge is a tick edge while EN = 0, no frame activity takes place, and CMD writes are rejected.

## Errors

ERRSTAT has three flags (reset 0). Each is set on the edge of its event:

| Bit | Name | Event |
|---|---|---|
| 0 | CMDREJ | A write transfer to CMD is rejected (EN = 0 or BUSY = 1). |
| 1 | TXOVF | A write transfer to TXDATA while the TX FIFO is full (the byte is dropped). |
| 2 | RXUNF | A read transfer at RXDATA while the RX FIFO is empty (nothing is popped). |

A write transfer to ERRSTAT clears every flag whose PWDATA bit is 1 and leaves the others unchanged. A flag stays 1 until it is cleared this way or by reset.

## Interrupts

RIS has six bits:

| Bit | Name | Kind | Set when |
|---|---|---|---|
| 0 | DONE | event | An operation completes (see "Operations" and "Status polling"). |
| 1 | ERR | event | Any of the three error events occurs, whether or not its ERRSTAT flag was already 1. |
| 2 | TMO | event | Status polling ends by timeout. |
| 3 | ABT | event | An abort is carried out. |
| 4 | TXLOW | level | TX FIFO level <= WMARK.TXWM. |
| 5 | RXHIGH | level | RX FIFO level > WMARK.RXWM. |

- **Event bits** (3:0, reset 0) are registers. On every edge each bit becomes 1 if its event occurs on that edge; otherwise 0 if this edge is a write transfer to RIS with the same PWDATA bit = 1; otherwise it holds. Setting wins over clearing. Clearing ERRSTAT does not clear RIS.ERR, and clearing RIS.ERR does not clear ERRSTAT.
- **Level bits** (5:4) are not registers: they show the comparison of the current FIFO level with the current watermark at all times, and writes to RIS do not affect them. After reset TXLOW = 1 and RXHIGH = 0. The resume test of a stalled data byte uses these same two conditions, whatever IE is.
- **IE** (reset 0) is a plain 6-bit RW register. **MIS** = RIS AND IE, bit by bit, combinational.
- **IRQ** is a register (reset 0). On every edge it takes 1 if MIS is not 0 and 0 if MIS is 0. So IRQ shows the MIS of the previous cycle.
