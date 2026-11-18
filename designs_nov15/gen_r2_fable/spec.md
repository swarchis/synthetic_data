# gen_spiflash: SPI NOR flash controller with APB interface

A controller for a serial NOR flash on a single-bit SPI bus (`sck_o`, `cs_n_o`, `mosi_o`, `miso_i`). Software writes a command descriptor (opcode, 0 / 3 / 4 address bytes, 0 to 15 dummy clocks, data direction), an address and a data byte count, and the controller generates the whole frame: chip select with programmable setup, hold and minimum deselect times, SCK from a programmable divider in SPI mode 0 or mode 3, and data bytes taken from an 8-entry TX FIFO (through a one-byte holding register) or delivered into an 8-entry RX FIFO. MISO can be sampled up to three PCLK cycles after the SCK rising edge. When a FIFO cannot keep up, the controller stalls SCK and resumes at a programmable watermark; a stall can be given a time limit, after which the frame is cut short. An operation can begin with a wait for the flash to report ready and with a write-enable frame, optionally followed by a check of the flash's write-enable latch, and can end with automatic status polling. The ready wait and the status polling repeat a status-read frame at a programmable interval until the status byte matches a mask / match pair, or until a timeout expires. The address register can advance automatically with every data byte, optionally wrapping inside a 256-byte, 4-KiB or 64-KiB block. There are done, error, timeout, abort and stall interrupts, two FIFO watermark interrupts, and an abort request. An extended control register adds command chaining, a soft abort that waits for the end of the current frame, a divider that is locked for the duration of a frame, clear-on-read error flags, an overwrite-oldest mode for the RX FIFO, and a limit on the number of status bytes of a ready wait or of polling; an extended status register holds a sticky address-wrap flag and a saturating count of lost bytes.

The file contains these modules: `gen_spiflash` (top: APB registers, FIFOs, error flags, interrupts), `spiflash_tick` (SCK divider), `spiflash_sync` (MISO synchronizer), `spiflash_fifo` (8-entry FIFO, two instances), `spiflash_txhold` (TX holding register), `spiflash_rxpipe` (MISO sample timing and receive shifter), `spiflash_seq` (operation sequencer: stages, ready wait, write-enable check, polling, timeout, abort) and `spiflash_engine` (frame engine: chip-select timing and bit shifting). Tests use only the top-level ports.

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
- A rule of the form "on an edge where X: Y" is evaluated with the values that all registers and all inputs have **just before** that edge. What the rule changes is visible after that edge. A condition written with a register or field name (BUSY, EN, STAGE, REMAIN, TXHOLD, a FIFO level, a counter, ...) always means its value before the edge, and so does a value that a rule copies ("X takes Y").
- Where several rules could change the same register on the same edge, the text gives the priority. Rules for different registers apply independently on the same edge.
- Bits not listed in a register's field table are **reserved**: they ignore writes and always read as 0, whatever was written to them. This holds for the bits above a register's highest field and equally for gaps between fields (CTRL[3] and [7:6], CMD[11:10], WMARK[7:4], XCTRL[7], XSTAT[7:1]). The "Read mask" column of the register map gives, for every register, exactly the bits that are not reserved.
- **Sticky flags** (the ERRSTAT flags, the RIS event bits and XSTAT.AWRAPF) are set by an event and cleared only by software (a write-1-to-clear write, or a clear-on-read read where this spec says so) or by reset. When an event sets a flag on the same edge on which software clears it, the flag is 1 after the edge: the set always wins. This applies to every sticky flag.

## Reset

While PRESETn = 0 every register holds its reset value; it takes it as soon as PRESETn falls, without waiting for a clock. Writes during reset are lost. The reset state is: all registers as in the register map; both FIFOs empty with read and write positions 0 and all eight entries 0x00; the TX holding register empty with byte 0x00; no operation (STAGE = 0, PHASE = 0, FAIL = 0, abort-pending flag 0); every counter described below 0; the timeout-armed flag 0; the stall-limit flag 0; the active mode 0; the frame sample delay 0; no sample scheduled; the frame divider 0x01; both MISO synchronizer flip-flops 1; `sck_o` = 0, `cs_n_o` = 1, `mosi_o` = 0, `IRQ` = 0.

## APB writes and reads

- **Write transfer:** an edge with PSEL = 1, PENABLE = 1 and PWRITE = 1. It addresses the register selected by PADDR[7:2] (the offset divided by 4) and uses PWDATA at that edge. PADDR[31:8] and PADDR[1:0] are ignored, so every register is also reached at any address with the same bits [7:2]. A write to a read-only register or to an unmapped offset does nothing. There is no error response and PREADY is always 1.
- **Read data:** PRDATA is combinational. In every cycle (whatever PSEL, PENABLE and PWRITE are) it shows the current value of the register selected by PADDR[7:2], with every reserved and write-only bit 0 (see the "Read mask" column of the register map). Offsets 0x5C to 0xFC (no register) and the write-only register TXDATA read as 0x00000000.
- **Read transfer:** an edge with PSEL = 1, PENABLE = 1 and PWRITE = 0. Only two reads have a side effect: a read transfer at RXDATA pops the RX FIFO on that edge (see "FIFOs"), and a read transfer at ERRSTAT clears the error flags on that edge when XCTRL.ERRCOR = 1 (see "Errors"). In both cases PRDATA during the transfer shows the value before the edge. No other register changes when it is read.

## Register map

| Offset | Name | Width | Access | Reset | Read mask | Meaning |
|---|---|---|---|---|---|---|
| 0x00 | CTRL | 9 | RW / W | 0x00000000 | 0x00000007 | Enable, SPI mode, address auto-increment; write-only FIFO flush and abort bits. |
| 0x04 | CLKDIV | 10 | RW | 0x00000001 | 0x000003FF | SCK divider and MISO sample delay. |
| 0x08 | CSTIME | 24 | RW | 0x00000211 | 0x00FFFFFF | Chip-select setup, hold and deselect times, and the stall limit. |
| 0x0C | CMD | 21 | RW | 0x00000000 | 0x001FF3FF | Command descriptor. A write starts an operation or is rejected (see "Operations"). |
| 0x10 | ADDR | 32 | RW | 0x00000000 | 0xFFFFFFFF | Address sent in the address bytes of the command frame (see "Operations" for auto-increment). |
| 0x14 | LEN | 16 | RW | 0x00000000 | 0x0000FFFF | Number of data bytes of the next operation. |
| 0x18 | REMAIN | 16 | R | 0x00000000 | 0x0000FFFF | Data bytes of the current (or last) operation that have not started yet. |
| 0x1C | TXDATA | 8 | W | reads 0 | 0x00000000 | A write pushes PWDATA[7:0] into the TX FIFO. |
| 0x20 | RXDATA | 8 | R | 0x00000000 | 0x000000FF | The RX FIFO entry at the read position; a read transfer pops it. |
| 0x24 | STATUS | 25 | R | 0x00005040 | 0x01FFFFFF | Controller and FIFO status. |
| 0x28 | WMARK | 12 | RW | 0x00000000 | 0x00000F0F | FIFO watermarks, used by the TXLOW and RXHIGH interrupts and by the stall resume test. |
| 0x2C | AUXOP | 16 | RW | 0x00000605 | 0x0000FFFF | Opcodes of the status-read and write-enable frames. |
| 0x30 | POLLCFG | 17 | RW | 0x00000001 | 0x0001FFFF | Ready test of the ready wait and of status polling: mask, match value, match mode. |
| 0x34 | POLLIVL | 16 | RW | 0x00000010 | 0x0000FFFF | INTERVAL: loaded into the poll interval counter, in PCLK cycles. |
| 0x38 | POLLTMO | 24 | RW | 0x00001000 | 0x00FFFFFF | TIMEOUT: timeout of the ready wait and of status polling, in PCLK cycles; 0 = no timeout. |
| 0x3C | POLLSTAT | 13 | R | 0x00000000 | 0x00001FFF | Last status byte, number of status bytes, timeout-armed flag. |
| 0x40 | POLLTMR | 24 | R | 0x00000000 | 0x00FFFFFF | The polling timeout counter. |
| 0x44 | ERRSTAT | 6 | R / W1C | 0x00000000 | 0x0000003F | Error cause flags. |
| 0x48 | RIS | 7 | R / W1C | 0x00000020 | 0x0000007F | Raw interrupt status. |
| 0x4C | IE | 7 | RW | 0x00000000 | 0x0000007F | Interrupt enable. |
| 0x50 | MIS | 7 | R | 0x00000000 | 0x0000007F | Masked interrupt status: RIS AND IE. |
| 0x54 | XCTRL | 12 | RW | 0x00000000 | 0x00000F7F | Extended control. Every field resets to 0, which leaves the controller as described without it. |
| 0x58 | XSTAT | 16 | R / W1C | 0x00000000 | 0x0000FF01 | Extended status: address-wrap flag, lost-byte counter. |

**Width** is the position of the register's highest defined bit plus one. It is not a count of implemented bits: CTRL, CMD, WMARK, XCTRL and XSTAT have reserved bits below their highest field.

**Read mask** lists the bits of PRDATA that can read as 1 at that offset. Every PRDATA bit outside the read mask (reserved bits, the write-only CTRL bits, all of TXDATA) reads 0 at all times. For CTRL, CLKDIV, CSTIME, ADDR, LEN, WMARK, AUXOP, POLLCFG, POLLIVL, POLLTMO, IE and XCTRL the read mask is also exactly the set of bits that a write transfer stores, and for CMD the set of bits that an accepted write stores. PWDATA bits outside the read mask are never stored.

Plain RW registers and fields (CLKDIV, CSTIME, LEN, WMARK, AUXOP, POLLCFG, POLLIVL, POLLTMO, IE, XCTRL, and CTRL.EN / CTRL.MODE3 / CTRL.AINC) take the PWDATA bits of their fields on every write transfer, whatever the controller is doing, and each field reads back what was last written to it. ADDR does the same and can in addition be incremented by the controller (see "Operations"). When and how the controller uses each value is stated in the sections below.

### CTRL (0x00)

| Bits | Name | Access | Meaning |
|---|---|---|---|
| 0 | EN | RW | Block enable (see "Ticks" and "Disabling the block"). |
| 1 | MODE3 | RW | Requested SPI mode. 0: mode 0, SCK rests low. 1: mode 3, SCK rests high. It becomes the active mode as described in "Frames". |
| 2 | AINC | RW | Address auto-increment (see "Operations"). |
| 3 | - | - | Reserved: ignores writes, reads 0. |
| 4 | TXFLUSH | W | Writing 1 flushes the TX FIFO and empties the TX holding register on the edge of the write. Reads 0. |
| 5 | RXFLUSH | W | Writing 1 flushes the RX FIFO on the edge of the write. Reads 0. |
| 7:6 | - | - | Reserved: ignore writes, read 0. |
| 8 | ABORT | W | Writing 1 requests an abort (see "Abort"). Reads 0. |

Every write to CTRL updates EN, MODE3 and AINC from PWDATA[0], PWDATA[1] and PWDATA[2], including writes meant only to flush or abort.

### CLKDIV (0x04)

| Bits | Name | Meaning |
|---|---|---|
| 7:0 | DIV | SCK divider (see "Ticks"). Reset 1. |
| 9:8 | RXDLY | MISO sample delay in PCLK cycles, 0 to 3 (see "Frames" and "MISO sampling"). Reset 0. |

### CSTIME (0x08)

| Bits | Name | Meaning |
|---|---|---|
| 3:0 | SETUP | Loaded into the setup counter when a frame starts. |
| 7:4 | HOLD | Loaded into the hold counter after the last unit of a frame. |
| 15:8 | DESEL | Loaded into the deselect counter when a frame end or an abort raises chip select. |
| 23:16 | STALLMAX | Loaded into the stall counter when a stall begins; 0 = no stall limit (see "Frames"). Reset 0. |

### CMD (0x0C)

| Bits | Name | Meaning |
|---|---|---|
| 7:0 | OPCODE | Opcode byte of the command frame. |
| 9:8 | ABYTES | Address bytes: 00 none, 01 three (ADDR[23:0]), 10 or 11 four (ADDR[31:0]). |
| 11:10 | - | Reserved: ignore writes, read 0. |
| 15:12 | DUMMY | Number of dummy bit slots (SCK cycles) after the address, 0 to 15. |
| 16 | DIR | Direction of the data bytes: 0 receive into the RX FIFO, 1 transmit from the TX holding register. |
| 17 | POLL | 1: after the command frame, poll the flash status until it is ready (see "Status reads"). |
| 18 | WREN | 1: send a write-enable frame before the command frame. |
| 19 | WCHK | 1: after the write-enable frame, check the write-enable latch (see "Status reads"). Has no effect when WREN = 0. |
| 20 | WAIT | 1: begin the operation with a ready wait (see "Status reads"). |

CMD reads back the fields of the last accepted write.

### STATUS (0x24)

| Bits | Name | Meaning |
|---|---|---|
| 0 | BUSY | 1 while an operation is in progress: STAGE is not 0. |
| 3:1 | STAGE | 0 idle, 1 write-enable frame, 2 write-enable check, 3 command frame, 4 status polling, 5 ready wait (see "Operations"). |
| 4 | ABORTP | The abort-pending flag (see "Abort"). |
| 5 | CSACT | NOT `cs_n_o`. |
| 6 | MISO | The second MISO synchronizer flip-flop (see "MISO sampling"). |
| 7 | MODE3A | The active SPI mode (see "Frames"). |
| 10:8 | PHASE | Position inside a frame: 0 no frame (`cs_n_o` = 1), 1 setup, 2 opcode, 3 address, 4 dummy, 5 data, 6 hold, 7 stalled (see "Frames"). |
| 11 | TXHOLD | 1 while the TX holding register is full (see "TX holding register"). |
| 12 | TXEMPTY | TX FIFO level is 0. |
| 13 | TXFULL | TX FIFO level is 8. |
| 14 | RXEMPTY | RX FIFO level is 0. |
| 15 | RXFULL | RX FIFO level is 8. |
| 19:16 | TXLVL | TX FIFO level, 0 to 8. |
| 23:20 | RXLVL | RX FIFO level, 0 to 8. |
| 24 | FAIL | The failed-frame flag (see "Operations"). |

### WMARK (0x28), AUXOP (0x2C), POLLCFG (0x30), POLLSTAT (0x3C)

| Register | Bits | Name | Meaning |
|---|---|---|---|
| WMARK | 3:0 | TXWM | TX watermark, used by RIS.TXLOW and by the resume test of a stalled transmit byte (see "Frames"). |
| WMARK | 7:4 | - | Reserved: ignore writes, read 0. |
| WMARK | 11:8 | RXWM | RX watermark, used by RIS.RXHIGH and by the resume test of a stalled receive byte (see "Frames"). |
| AUXOP | 7:0 | RDSR | Opcode of a status-read frame (reset 0x05). |
| AUXOP | 15:8 | WREN | Opcode of the write-enable frame (reset 0x06). |
| POLLCFG | 7:0 | MASK | Which bits of the status byte are tested (reset 0x01). |
| POLLCFG | 15:8 | MATCH | The values of those bits that mean "ready" (reset 0x00). |
| POLLCFG | 16 | ANY | 0: all tested bits must match. 1: one matching bit is enough (see "Status reads"). |
| POLLSTAT | 7:0 | SR | The last status byte that completed. |
| POLLSTAT | 11:8 | COUNT | Status byte counter; stops at 15. |
| POLLSTAT | 12 | TMOARM | The timeout-armed flag. |

### ERRSTAT (0x44), RIS (0x48), IE (0x4C), MIS (0x50)

See "Errors" and "Interrupts".

### XCTRL (0x54)

| Bits | Name | Meaning |
|---|---|---|
| 0 | CHAIN | 1: a CMD write on the edge where the current operation completes is accepted (see "Operations"). |
| 1 | SOFTABT | 1: an abort requested during a frame waits for the end of that frame (see "Abort"). |
| 2 | DIVLOCK | 1: while `cs_n_o` = 0 the divider counter reloads from the frame divider instead of CLKDIV.DIV (see "Ticks"). |
| 3 | ERRCOR | 1: a read transfer at ERRSTAT clears all error flags (see "Errors"). |
| 4 | RXOVW | 1: a receive byte that completes while the RX FIFO is full replaces the oldest entry (see "FIFOs"). |
| 6:5 | AWRAP | Size of the counted part of ADDR for auto-increment: 00 all 32 bits, 01 ADDR[7:0], 10 ADDR[11:0], 11 ADDR[15:0] (see "Operations"). |
| 7 | - | Reserved: ignores writes, reads 0. |
| 11:8 | PMAX | Status byte limit of the ready wait and of status polling; 0 = no limit (see "Status reads"). |

XCTRL is a plain RW register: it can be written at any time, also during an operation, and every rule that names an XCTRL field uses its value before the edge in question.

### XSTAT (0x58)

| Bits | Name | Access | Meaning |
|---|---|---|---|
| 0 | AWRAPF | R / W1C | Sticky address-wrap flag (see "Operations"). A write transfer to XSTAT with PWDATA[0] = 1 clears it. |
| 7:1 | - | - | Reserved: ignore writes, read 0. |
| 15:8 | DROPCNT | R | Lost-byte counter, 0 to 255 (see "Errors"). A write transfer to XSTAT with PWDATA[8] = 1 restarts it from 0. |

PWDATA bits other than 0 and 8 of a write to XSTAT have no effect.

## Ticks

The frame engine is timed by **tick edges**. An 8-bit divider counter (reset 0) changes on every edge:

- if EN = 0 it becomes 0;
- otherwise, if it is 0 it loads the **reload value**: the frame divider if XCTRL.DIVLOCK = 1 and `cs_n_o` = 0, otherwise CLKDIV.DIV;
- otherwise it decrements by 1.

A **tick edge** is an edge at which EN = 1 and the divider counter is 0. The counter runs whenever EN = 1, whether or not an operation is in progress. A new CLKDIV.DIV value (or a change of DIVLOCK) is therefore used only from the next reload on.

The **frame divider** (8 bits, reset 0x01, not readable) takes CLKDIV.DIV on every edge where `cs_n_o` = 1 and holds on every edge where `cs_n_o` = 0. During a frame it therefore holds the value CLKDIV.DIV had just before the frame-start edge.

## FIFOs

There are two FIFOs, TX and RX. Each has eight one-byte entries, a write position and a read position (0 to 7, wrapping from 7 to 0) and a level (0 to 8). It is empty when the level is 0 and full when the level is 8. On each edge:

- **With a flush:** the positions and the level become 0. The entries keep their contents. A push or a pop requested on the same edge is ignored (a pushed byte is not stored).
- **Without a flush:** a requested push is *accepted* if the FIFO is not full, or if the FIFO is in **overwrite mode** (only the RX FIFO, while XCTRL.RXOVW = 1): the byte is stored in the entry at the write position and the write position advances by 1. A push that is not accepted is dropped: nothing is stored. A pop is *accepted* if the FIFO is not empty and either a pop is requested or a push is accepted while the FIFO is full (the *overwrite pop*, which discards the oldest entry); an accepted pop advances the read position by 1, and there is never more than one pop per edge. A pop request while empty does nothing. The level goes up by 1 on an accepted push without an accepted pop, down by 1 on an accepted pop without an accepted push, and is unchanged when both or neither are accepted.

Full and empty are judged before the edge, so outside overwrite mode a push onto a full FIFO is dropped even if a pop is accepted on the same edge, and a pop from an empty FIFO is ignored even if a push is accepted on the same edge.

**TX FIFO.** Push: a write transfer to TXDATA, with PWDATA[7:0]. Pop: by the TX holding register (next section). Flush: a write transfer to CTRL with PWDATA[4] = 1. A write transfer to TXDATA while the TX FIFO is full sets ERRSTAT.TXOVF.

**RX FIFO.** Push: when a receive byte completes (see "MISO sampling"), with the received byte. Pop: a read transfer at RXDATA. Flush: a write transfer to CTRL with PWDATA[5] = 1. RXDATA always shows the entry at the read position, also when the FIFO is empty: it then shows whatever that entry last stored (0x00 if it was never written since reset). A read transfer at RXDATA while the RX FIFO is empty sets ERRSTAT.RXUNF. A receive byte that completes while the RX FIFO is full sets ERRSTAT.RXOVF, in overwrite mode as well (there the byte is stored and the oldest entry is lost instead).

The FIFOs do not depend on EN. The end of an operation, an abort and EN = 0 do not flush them.

## TX holding register

Bytes leave the TX FIFO through a one-byte **holding register** with a full flag, shown as STATUS.TXHOLD (reset: empty, byte 0x00). On every edge the first matching rule applies:

1. This edge is a TX flush (a write transfer to CTRL with PWDATA[4] = 1): the holding register becomes empty.
2. A transmit byte starts on this edge (see "Frames"): the holding register becomes empty.
3. The holding register is empty and the TX FIFO is not empty: the TX FIFO is popped, and the holding register takes the popped byte (the entry at the TX FIFO read position) and becomes full.
4. Otherwise nothing changes.

Rule 3 is the only pop of the TX FIFO. The holding register does not depend on EN, BUSY or CMD.DIR, and the end of an operation, an abort and EN = 0 do not empty it.

## Operations

An operation is a sequence of up to five stages, shown in STATUS.STAGE (reset 0). In the order in which they run: 5 = ready wait, 1 = write-enable frame, 2 = write-enable check, 3 = command frame, 4 = status polling. STAGE = 0 means no operation. STATUS.BUSY is 1 exactly when STAGE is not 0.

**Starting.** A write transfer to CMD is **accepted** if EN = 1 and either BUSY = 0, or XCTRL.CHAIN = 1 and the current operation *completes* on this edge (an edge on which the operation sets RIS.DONE; see "Frame end" and "Status reads"). An operation that ends any other way (timeout, failed write-enable check, failed frame, abort, EN = 0) does not complete. Every CMD write transfer that is not accepted is **rejected**: CMD, REMAIN and STAGE do not change by it, and ERRSTAT.CMDREJ is set.

On the edge of an acceptance CMD takes PWDATA (bits 7:0, 9:8, 15:12 and 20:16), REMAIN takes the value of LEN, and STAGE becomes 5 if PWDATA[20] (WAIT) is 1, else 1 if PWDATA[18] (WREN) is 1, else 3. If STAGE becomes 5, then on the same edge the poll interval counter becomes 0, the timeout counter (POLLTMR) loads POLLTMO.TIMEOUT, the timeout-armed flag becomes 1 if POLLTMO.TIMEOUT is not 0 and 0 if it is 0, and POLLSTAT.COUNT becomes 0. On a **chained** acceptance (BUSY = 1 before the edge) the completion of the old operation still has all its effects (RIS.DONE is set), except that STAGE takes the first stage of the new operation instead of becoming 0; every other register follows its own rule with the values before the edge.

**Frame requests.** The controller requests a frame while STAGE is 1, 2 or 3, and while STAGE is 4 or 5 with the poll interval counter equal to 0. A requested frame starts as described in "Frames". The kind of frame is given by STAGE: the write-enable frame (STAGE = 1), a status-read frame (STAGE = 2, 4 or 5) or the command frame (STAGE = 3).

**Frame end.** A frame *ends* on the edge where its hold time finishes and `cs_n_o` rises (see "Frames"; an immediate abort or EN = 0 also raises `cs_n_o`, but that is not a frame end). On a frame end that is not taken by a soft abort (see "Abort"):

- STAGE = 5: the status byte is evaluated (see "Status reads").
- STAGE = 1: STAGE becomes 2 if CMD.WCHK = 1, else 3.
- STAGE = 2: the write-enable check is made (see "Status reads").
- STAGE = 3 and FAIL = 1: the operation ends. STAGE becomes 0; RIS.DONE is not set and polling does not start, whatever CMD.POLL is.
- STAGE = 3, FAIL = 0 and CMD.POLL = 0: the operation is complete. STAGE becomes 0 and RIS.DONE is set.
- STAGE = 3, FAIL = 0 and CMD.POLL = 1: STAGE becomes 4, the poll interval counter loads POLLIVL.INTERVAL, the timeout counter (POLLTMR) loads POLLTMO.TIMEOUT, the timeout-armed flag becomes 1 if POLLTMO.TIMEOUT is not 0 and 0 if it is 0, and POLLSTAT.COUNT becomes 0.
- STAGE = 4: the status byte is evaluated (see "Status reads").

**Failed-frame flag.** STATUS.FAIL (reset 0) becomes 1 on the edge where a stall is given up (see "Frames") and 0 on the edge where a CMD write is accepted. It changes at no other time.

**REMAIN** (reset 0) changes only when a CMD write is accepted (it loads LEN) and on the edge where a transmit or receive byte starts (it decrements by 1; see "Frames"). It keeps its value when the operation ends, is aborted or is cut off. Writing LEN during an operation does not change REMAIN.

**Address auto-increment.** On an edge where a transmit or receive byte starts and CTRL.AINC = 1, the **counted part** of ADDR increments by 1, whatever CMD.ABYTES is. The counted part is selected by XCTRL.AWRAP: ADDR[31:0] for 00, ADDR[7:0] for 01, ADDR[11:0] for 10, ADDR[15:0] for 11. It wraps from all ones to all zeros; the bits of ADDR above it never change by an increment. If the same edge is a write transfer to ADDR, ADDR takes PWDATA instead.

**Address-wrap flag.** XSTAT.AWRAPF (sticky, reset 0) is set on every edge where a transmit or receive byte starts, CTRL.AINC = 1 and the counted part of ADDR is all ones; this also holds when a write transfer to ADDR on that edge takes precedence over the increment. A write transfer to XSTAT with PWDATA[0] = 1 clears it (see "Conventions" for a set and a clear on one edge).

## Frames

A frame is everything between `cs_n_o` falling and `cs_n_o` rising. The three kinds of frame (write-enable, status-read, command) follow the same rules and differ only where STAGE is named below. Frame start, setup, slot starts, slot midpoints, unit boundaries, stall tests, hold and frame end happen on tick edges and only on tick edges. On a tick edge where an abort is carried out immediately, none of these steps happens (see "Abort"); a soft abort carried out at a frame end does not change the frame steps.

**Frame start.** On a tick edge where `cs_n_o` = 1, a frame is requested and the deselect counter is 0: `cs_n_o` becomes 0, PHASE becomes 1, the 4-bit setup counter loads CSTIME.SETUP, and the **frame sample delay** (2 bits, reset 0) takes CLKDIV.RXDLY. The frame sample delay changes at no other time.

**Setup.** On each later tick edge with PHASE = 1: if the setup counter is 0, the opcode unit starts on this edge; otherwise the setup counter decrements by 1.

**Units.** The frame's content is a sequence of *units*. A unit is a run of consecutive *bit slots*:

| Unit | Bit slots | Bits driven on `mosi_o`, first slot first | PHASE |
|---|---|---|---|
| opcode | 8 | The opcode byte, bit 7 first: AUXOP.WREN if STAGE = 1, AUXOP.RDSR if STAGE = 2, 4 or 5, CMD.OPCODE if STAGE = 3. | 2 |
| address byte | 8 | One byte of ADDR, bit 7 first. | 3 |
| dummy | CMD.DUMMY | All 0. | 4 |
| data byte | 8 | A transmit byte: the byte in the TX holding register, bit 7 first. A receive byte or a status byte: all 0. | 5 |

A data byte of the command frame (STAGE = 3) is a **transmit byte** if CMD.DIR = 1 and a **receive byte** if CMD.DIR = 0. The data byte of a status-read frame (STAGE = 2, 4 or 5) is a **status byte**.

The byte of a unit is read on the edge where the unit starts (the start of its first bit slot), from the values AUXOP, CMD, ADDR or the TX holding register have before that edge; later changes do not affect the unit. Each address byte is a separate unit and reads ADDR at its own start. PHASE takes the unit's value on the edge where the unit starts.

On the edge where a transmit or receive byte starts, REMAIN decrements by 1 and ADDR may increment (see "Operations"). On the edge where a transmit byte starts, the TX holding register becomes empty (see "TX holding register").

**Bit slots.** A bit slot takes two tick periods and has three tick edges:

- **Slot start:** `sck_o` becomes 0 and `mosi_o` takes the slot's bit.
- **Slot midpoint** (the next tick edge): `sck_o` becomes 1 and one MISO sample is scheduled (see "MISO sampling").
- **Slot end** (the tick edge after the midpoint): if the unit has more slots, the next slot starts on this same edge. If this was the unit's last slot, this edge is a **unit boundary**.

**Unit boundary.** On a unit boundary the controller picks what follows, and it begins on the same edge. The first matching line applies:

| The unit that ended | What follows |
|---|---|
| opcode, STAGE = 1 | hold |
| opcode, STAGE = 2, 4 or 5 | the status byte |
| opcode, STAGE = 3 | if CMD.ABYTES is not 00: the first address byte, ADDR[31:24] if ABYTES is 10 or 11, ADDR[23:16] if ABYTES is 01; else if CMD.DUMMY is not 0: the dummy unit; else if REMAIN is not 0: a data byte; else hold |
| address byte | if it was not ADDR[7:0]: the next lower byte of ADDR; else if CMD.DUMMY is not 0: the dummy unit; else if REMAIN is not 0: a data byte; else hold |
| dummy | if REMAIN is not 0: a data byte; else hold |
| data byte, STAGE = 3 | if REMAIN is not 0: another data byte; else hold |
| status byte | hold |

A transmit or receive byte that follows is subject to the stall rule. A status byte is not: it always starts on the unit boundary.

**Stall (FIFO backpressure).** On a unit boundary, a transmit or receive byte starts only if it passes the **start test**:

- transmit byte: the TX holding register is full;
- receive byte: the RX FIFO is not full.

If the start test fails, the byte does not start and a stall begins: PHASE becomes 7 (stalled), `sck_o` takes MODE3A, RIS.STALL is set, the 8-bit **stall counter** (reset 0) loads CSTIME.STALLMAX, and the **stall-limit flag** (reset 0) becomes 1 if CSTIME.STALLMAX is not 0 and 0 if it is 0. The stall counter and the stall-limit flag change only as stated in this paragraph and the next.

On every following tick edge with PHASE = 7 the **resume test** is made instead of the start test:

- transmit byte: the TX holding register is full and the TX FIFO level >= WMARK.TXWM;
- receive byte: the RX FIFO level <= WMARK.RXWM and the RX FIFO is not full;

and the first matching rule applies:

1. The resume test passes: the byte starts on this edge.
2. The stall-limit flag is 1 and the stall counter is 0: the stall is **given up**. Hold begins on this edge as it does after a unit boundary (see "Hold"), ERRSTAT.STALLTO is set and STATUS.FAIL becomes 1.
3. Otherwise the frame stays stalled, and the stall counter decrements by 1 if it is not 0.

The start test is the only test made on a unit boundary, and the resume test is the only test made while stalled.

**Hold.** When a unit boundary is followed by hold, or a stall is given up: PHASE becomes 6, `sck_o` takes MODE3A and the 4-bit hold counter loads CSTIME.HOLD. On each later tick edge with PHASE = 6: if the hold counter is 0 the frame ends on this edge: `cs_n_o` becomes 1, PHASE becomes 0, and the deselect counter loads CSTIME.DESEL (see "Operations" for what else a frame end does); otherwise the hold counter decrements by 1.

**Deselect counter** (8 bits, reset 0). It loads CSTIME.DESEL on the edge where a frame ends and on the edge where an abort raises `cs_n_o`. On every other tick edge it decrements by 1 if it is not 0. A frame can start only when it is 0.

**Active mode.** STATUS.MODE3A (reset 0) is the SPI mode in use. On every edge where `cs_n_o` = 1 it takes CTRL.MODE3; on an edge where `cs_n_o` = 0 it holds.

**`sck_o`** is a register (reset 0). On every edge the first matching rule applies:

1. EN = 0: it takes MODE3A.
2. A bit slot starts on this edge: it becomes 0.
3. This edge is a slot midpoint: it becomes 1.
4. This is not a tick edge and PHASE is 2, 3, 4 or 5: it holds.
5. Otherwise it takes MODE3A.

**`mosi_o`** is a register (reset 0). On an edge with EN = 0 it becomes 0. Otherwise it changes only at a slot start, where it takes the slot's bit; at all other times it keeps its last value, also after the frame has ended.

## MISO sampling

`miso_i` passes through two flip-flops (both reset to 1). On every edge the first takes `miso_i` and the second takes the first; they run all the time, whatever EN is. STATUS.MISO shows the second flip-flop.

Every slot midpoint schedules one **sample**. If the midpoint is edge m and the frame sample delay of the slot's frame is D, the sample is taken on edge m + D (for D = 0, on the midpoint edge itself). The value sampled is the value of the second flip-flop before the sample edge.

Once scheduled, a sample is always taken on its sample edge, whatever happens after the midpoint (unit boundary, frame end, end of the operation, abort, EN = 0, a new operation).

**Byte completion.** A data byte *completes* on the edge where the sample of its eighth bit slot is taken. The received byte consists of the samples of the byte's eight slots, the first slot in bit 7 and the eighth in bit 0. On the completion edge:

- a receive byte is pushed into the RX FIFO (see "FIFOs");
- a status byte is stored: POLLSTAT.SR takes the received byte, and POLLSTAT.COUNT increments by 1 unless it is 15;
- a transmit byte has no effect.

The samples of opcode, address and dummy slots have no effect.

## Status reads

A status-read frame is the opcode AUXOP.RDSR followed by one status byte, during which `mosi_o` is 0. It does not use the FIFOs, the TX holding register, REMAIN or ADDR. Status-read frames are used by the ready wait (STAGE = 5, repeated frames), by the write-enable check (STAGE = 2, one frame) and by status polling (STAGE = 4, repeated frames).

POLLSTAT.SR and POLLSTAT.COUNT (both reset 0) change only as stated here: SR and COUNT on the completion of a status byte of any of these stages (see "MISO sampling"), and COUNT also on the edge where STAGE becomes 4 or 5 (it becomes 0; if a status byte completes on the same edge, COUNT still becomes 0). They keep their values between operations.

**Write-enable check.** On the frame end of the status-read frame with STAGE = 2 (unless a soft abort takes that frame end), using POLLSTAT.SR as it is before that edge: if bit 1 of POLLSTAT.SR is 1, STAGE becomes 3; otherwise the operation ends without a command frame: STAGE becomes 0 and ERRSTAT.WELERR is set (RIS.DONE is not set).

**Ready wait and status polling.** The ready wait is stage 5 of an operation started with CMD.WAIT = 1; status polling is stage 4 of an operation started with CMD.POLL = 1. Both use the same registers:

- the **poll interval counter** (16 bits, reset 0): it becomes 0 on the edge where STAGE becomes 5; it loads POLLIVL.INTERVAL on the edge where STAGE becomes 4 and on every "poll again" (below); on every other edge where STAGE is 4 or 5 and it is not 0, it decrements by 1; while STAGE is not 4 or 5 it holds;
- the **timeout counter** (24 bits, reset 0, readable as POLLTMR) and the **timeout-armed flag** (POLLSTAT.TMOARM, reset 0): both are loaded on the edge where STAGE becomes 4 or 5 (see "Operations"); on every other edge where STAGE is 4 or 5 and the counter is not 0, the counter decrements by 1. While STAGE is not 4 or 5 the counter and the flag hold their values.

While STAGE is 4 or 5 a status-read frame is requested whenever the poll interval counter is 0.

**Evaluation.** On the frame end of a status-read frame with STAGE = 4 or 5 (unless a soft abort takes that frame end, see "Abort"), using POLLSTAT.SR, POLLSTAT.COUNT, POLLCFG, XCTRL.PMAX, the timeout counter and the timeout-armed flag as they are before that edge, the first matching rule applies:

1. **Ready.** With POLLCFG.ANY = 0: every bit position i with MASK[i] = 1 has SR[i] = MATCH[i] (this holds when MASK is 0x00). With POLLCFG.ANY = 1: at least one bit position i with MASK[i] = 1 has SR[i] = MATCH[i] (this never holds when MASK is 0x00). With STAGE = 4 the operation is complete: STAGE becomes 0 and RIS.DONE is set. With STAGE = 5 the operation goes on: STAGE becomes 1 if CMD.WREN = 1, else 3, and no interrupt is raised.
2. **Timeout:** the timeout-armed flag is 1 and the timeout counter is 0, or XCTRL.PMAX is not 0 and POLLSTAT.COUNT >= PMAX. STAGE becomes 0 and RIS.TMO is set (RIS.DONE is not).
3. **Poll again:** STAGE does not change and the poll interval counter loads POLLIVL.INTERVAL.

The timeout and the status byte limit are tested only in this evaluation.

## Abort

The **abort-pending flag** (reset 0, shown as STATUS.ABORTP) changes on every edge, first matching rule:

1. EN = 0: it becomes 0.
2. A write transfer to CTRL with PWDATA[8] = 1 while BUSY = 1: it becomes 1.
3. A tick edge on which XCTRL.SOFTABT = 0, or `cs_n_o` = 1, or a frame ends: it becomes 0.
4. Otherwise it holds.

A pending abort is **carried out** in one of two ways. Both set RIS.ABT and end the operation.

**Immediate abort.** On a tick edge where the abort-pending flag is 1, BUSY = 1, and either XCTRL.SOFTABT = 0 or `cs_n_o` = 1. On that edge nothing described in "Frames" for a tick edge happens (no frame start, setup or hold counting, slot start, slot midpoint, unit boundary, start or resume test, stall counting, give-up, byte start, frame end), and no frame-end rule of "Operations" or "Status reads" applies. Instead:

- STAGE becomes 0 and RIS.ABT is set (RIS.DONE and RIS.TMO are not);
- `cs_n_o` becomes 1 and PHASE becomes 0;
- `sck_o` takes MODE3A; `mosi_o` holds;
- if `cs_n_o` was 0, the deselect counter loads CSTIME.DESEL; if `cs_n_o` was 1, the deselect counter follows its normal rule for a tick edge.

**Soft abort.** On an edge where the abort-pending flag is 1, XCTRL.SOFTABT = 1 and a frame ends (BUSY is always 1 while a frame is in progress). With SOFTABT = 1, a pending abort is therefore not carried out while `cs_n_o` = 0: the frame continues by the rules of "Frames" (including stalls, give-up and hold) until it ends. On the frame-end edge the frame ends exactly as it would without the abort (`cs_n_o` rises, PHASE becomes 0, the deselect counter loads CSTIME.DESEL), but none of the frame-end rules of "Operations" and "Status reads" applies (no stage advance, write-enable check, evaluation, RIS.DONE, RIS.TMO or ERRSTAT.WELERR; the operation does not complete, so a chained CMD write on that edge is rejected). Instead STAGE becomes 0 and RIS.ABT is set.

SOFTABT is examined on every edge with its value before that edge, so a change of SOFTABT while an abort is pending takes effect at the next tick edge.

An abort does not flush the FIFOs, does not empty the TX holding register, does not discard scheduled samples, and does not reset REMAIN, ADDR, FAIL, POLLSTAT, the poll interval counter or the timeout counter; each of them keeps following its own rule on the abort edge and afterwards.

## Disabling the block

On every edge where EN = 0: the divider counter and the deselect counter become 0, STAGE becomes 0, the abort-pending flag becomes 0, `cs_n_o` becomes 1, PHASE becomes 0, `sck_o` takes MODE3A and `mosi_o` becomes 0. This has priority over every other rule for these registers. No interrupt is raised for an operation cut off this way.

EN = 0 does not reset anything else: the configuration registers (XCTRL included), CMD, REMAIN, ADDR, FAIL, the FIFOs, the TX holding register, POLLSTAT, ERRSTAT, RIS, IE and XSTAT keep their values and stay writable; TXDATA pushes, RXDATA pops, flushes and the TX holding register work as usual; the MISO flip-flops keep running; scheduled samples are still taken and their bytes still complete; and MODE3A, the frame divider, the frame sample delay, the poll interval counter and the timeout counter follow their own rules. No edge is a tick edge while EN = 0, and CMD writes are rejected.

## Errors

ERRSTAT has six sticky flags (reset 0). Each is set on the edge of its event:

| Bit | Name | Event |
|---|---|---|
| 0 | CMDREJ | A write transfer to CMD is rejected (see "Operations"). |
| 1 | TXOVF | A write transfer to TXDATA while the TX FIFO is full (the byte is dropped). |
| 2 | RXUNF | A read transfer at RXDATA while the RX FIFO is empty (nothing is popped). |
| 3 | RXOVF | A receive byte completes while the RX FIFO is full (the byte is dropped; in overwrite mode the oldest entry is lost instead). |
| 4 | WELERR | The write-enable check fails (see "Status reads"). |
| 5 | STALLTO | A stall is given up (see "Frames"). |

"Full" and "empty" are the FIFO states before the edge, whatever else happens to the FIFO on that edge. A write transfer to ERRSTAT clears every flag whose PWDATA bit is 1 and leaves the others unchanged. While XCTRL.ERRCOR = 1, a read transfer at ERRSTAT clears all six flags (PRDATA shows them as they were before the edge). In both cases a flag whose event occurs on the same edge stays (or becomes) 1. A flag stays 1 until it is cleared one of these ways or by reset.

**Lost-byte counter.** XSTAT.DROPCNT (8 bits, reset 0) counts bytes lost to overflow. On every edge let N be the number of *lost-byte events* on that edge, 0, 1 or 2: a TXOVF event (a write transfer to TXDATA while the TX FIFO is full) counts 1 and an RXOVF event (a receive byte completes while the RX FIFO is full, whether the new byte is dropped or, in overwrite mode, the oldest entry is lost) counts 1. Let B be 0 if the edge is a write transfer to XSTAT with PWDATA[8] = 1, and DROPCNT otherwise. DROPCNT becomes B + N, or 255 if B + N is greater than 255; it stays at 255 until it is restarted or reset.

## Interrupts

RIS has seven bits:

| Bit | Name | Kind | Set when |
|---|---|---|---|
| 0 | DONE | event | An operation completes (see "Operations" and "Status reads"). |
| 1 | ERR | event | Any of the six error events occurs, whether or not its ERRSTAT flag was already 1. |
| 2 | TMO | event | A ready wait or status polling ends by evaluation rule 2 (timeout counter or status byte limit, see "Status reads"). |
| 3 | ABT | event | An abort is carried out (immediately or at a frame end, see "Abort"). |
| 4 | STALL | event | A start test fails (see "Frames"). |
| 5 | TXLOW | level | TX FIFO level <= WMARK.TXWM. |
| 6 | RXHIGH | level | RX FIFO level > WMARK.RXWM. |

- **Event bits** (4:0, reset 0) are registers. On every edge each bit becomes 1 if its event occurs on that edge; otherwise 0 if this edge is a write transfer to RIS with the same PWDATA bit = 1; otherwise it holds. Clearing ERRSTAT does not clear RIS.ERR, and clearing RIS.ERR does not clear ERRSTAT.
- **Level bits** (6:5) are not registers: they show the comparison of the current FIFO level with the current watermark at all times, and writes to RIS do not affect them.
- **IE** (reset 0) is a plain 7-bit RW register. **MIS** = RIS AND IE, bit by bit, combinational.
- **IRQ** is a register (reset 0). On every edge it takes 1 if MIS is not 0 and 0 if MIS is 0.
