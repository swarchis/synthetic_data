# gen_spiflash: SPI NOR flash controller with APB3 interface

A single-lane SPI controller (one data line each way) for serial NOR flash. Software describes one flash command in registers: an opcode, 0, 3 or 4 address bytes, 0 to 15 dummy cycles, a number of data bytes and their direction. One register write starts it. The controller drives chip select, the serial clock and MOSI, samples MISO, and moves data bytes through an 8-entry TX FIFO and an 8-entry RX FIFO. When a FIFO cannot keep up, it pauses the serial clock between data bytes. A command can instead poll a flash status register automatically: the controller repeats a one-byte status read at a programmable interval until a chosen bit has a chosen value, or stops after a programmable number of reads (timeout). Command completion, errors and poll timeouts raise an interrupt. A running command can be aborted.

The file `gen_r2_opus.v` contains these modules: `gen_spiflash` (top: APB registers, error flags, interrupt), `spf_engine` (frame sequencer: chip-select timing, serial clock, shift registers, status polling), `spf_fifo` (8-entry FIFO, used for TX and for RX) and `spf_sync` (two-flop synchronizer for MISO). Tests use only the top-level ports.

## Ports (gen_spiflash)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Every register in the block changes only on rising edges of PCLK (or at reset). The only combinational output is PRDATA. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: every register takes its reset value as soon as PRESETn falls and holds it while PRESETn = 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [11:2] are decoded. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (see "APB reads and writes"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt request, active high. A register (see "Interrupts"). |
| sck_o | out | 1 | SPI serial clock. A register. |
| cs_n_o | out | 1 | SPI chip select, active low. A register. |
| mosi_o | out | 1 | SPI data to the flash. A register. |
| miso_i | in | 1 | SPI data from the flash. |

There is no PSLVERR. Reset values of the outputs: sck_o = 0, cs_n_o = 1, mosi_o = 0, IRQ = 0, PREADY = 1.

## Conventions

- An **edge** is a rising edge of PCLK. A register "becomes" a value at an edge. "Before edge E" means in the cycle that ends with E; "after E" means in the cycle that starts with E.
- Every decision the block makes at an edge uses the values before that edge, unless a rule says otherwise.
- An APB write **takes effect at edge E** when E ends a cycle with PSEL = PENABLE = PWRITE = 1. The written register holds the new value after E.
- **T** is the length of one SCK half-period in PCLK cycles, T = DIV + 1, where DIV is the value captured by the current frame (see "Frames").

## APB reads and writes

- **PREADY** is always 1, so every transfer completes in its access cycle (the cycle with PSEL = PENABLE = 1).
- **Decoding:** the register is selected by PADDR[11:2]. PADDR[31:12] and PADDR[1:0] are ignored, so the register map repeats every 0x1000 bytes and an unaligned address selects the word that contains it.
- **Writes** take effect at the edge that ends a cycle with PSEL = PENABLE = PWRITE = 1. Only the fields listed for a register are stored; other bits of PWDATA are ignored. Writes to read-only registers (RXDATA, STATUS, POLLSTAT, ID) and to unmapped offsets have no effect at all.
- **Reads:** PRDATA is combinational. In every cycle, whether or not a transfer is in progress and whatever PSEL, PENABLE and PWRITE are, it shows the register selected by PADDR[11:2], with reserved bits as 0. Unmapped offsets (0x03C to 0xFFC) and the write-only register TXDATA read as 0.
- **Read side effect:** the only one is on RXDATA. A cycle with PSEL = PENABLE = 1, PWRITE = 0 and PADDR selecting RXDATA is a read transfer of RXDATA; at the edge that ends it, the oldest RX FIFO byte is removed, or, if the RX FIFO is empty, ERRSRC.RXUNF sets instead (see "FIFOs"). Reading INTSTAT or ERRSRC does not clear anything.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | CTRL | 11 | RW, W | 0x00000000 | [0] EN, [1] MODE, [2] LATE (read/write); [8] TXCLR, [9] RXCLR, [10] ABORT (write-only actions, read as 0). |
| 0x04 | CLKDIV | 8 | RW | 0x00000004 | [7:0] DIV: an SCK half-period lasts DIV + 1 PCLK cycles. |
| 0x08 | CSTIME | 20 | RW | 0x00030101 | [3:0] CSS (setup), [11:8] CSH (hold), [19:16] CSD (minimum deselect). |
| 0x0C | CMD | 32 | RW, W | 0x00000000 | [7:0] OPCODE, [9:8] AMODE, [15:12] DUMMY, [16] DIR, [17] POLL (read/write); [31] GO (write-only, reads as 0). |
| 0x10 | ADDR | 32 | RW | 0x00000000 | Flash address. |
| 0x14 | LEN | 16 | RW | 0x00000000 | [15:0] number of data bytes. |
| 0x18 | TXDATA | 8 | W | n/a | A write pushes PWDATA[7:0] into the TX FIFO. Reads as 0. |
| 0x1C | RXDATA | 8 | R | 0x00000000 | [7:0] oldest RX FIFO byte, or 0 when the RX FIFO is empty. A read transfer removes it. |
| 0x20 | STATUS | 32 | R | 0x00000028 | Busy, pause, FIFO flags and levels, data byte count. |
| 0x24 | POLLCFG | 32 | RW | 0x01000000 | [2:0] BIT, [3] POL, [15:8] MAXPOLL, [31:16] INTERVAL. |
| 0x28 | POLLSTAT | 16 | R | 0x00000000 | [7:0] LAST (last status byte), [15:8] COUNT (status bytes received). |
| 0x2C | INTEN | 3 | RW | 0x00000000 | Interrupt enables: [0] DONE, [1] ERR, [2] TIMEOUT. |
| 0x30 | INTSTAT | 3 | W1C, R | 0x00000000 | [0] DONE (write 1 to clear), [1] ERR (read-only), [2] TIMEOUT (write 1 to clear). |
| 0x34 | ERRSRC | 5 | W1C | 0x00000000 | [0] TXOVF, [1] RXUNF, [2] CMDBUSY, [3] BADCMD, [4] ABORTED (each write 1 to clear). |
| 0x38 | ID | 32 | R | 0x53460102 | Constant identification value. |

### CTRL (0x00)

| Bit | Name | Meaning |
|---|---|---|
| 0 | EN | Enable. Checked only when a start is requested (see "Starting a command"); changing it has no effect on a command that has already started. |
| 1 | MODE | 0: SPI mode 0, SCK idle level 0. 1: SPI mode 3, SCK idle level 1. |
| 2 | LATE | MISO sample point. 0: in the middle of each cell (where sck_o rises). 1: at the end of each cell. See "MISO sampling". |
| 8 | TXCLR | Writing 1 empties the TX FIFO at the write edge. |
| 9 | RXCLR | Writing 1 empties the RX FIFO at the write edge. |
| 10 | ABORT | Writing 1 empties both FIFOs at the write edge and aborts the command in progress, if any (see "Abort"). |

Every CTRL write stores PWDATA[2:0] into EN, MODE and LATE, including a write that also has bit 8, 9 or 10 set. Bits 8 to 10 are not stored and read as 0. Writing 0 to them does nothing.

### CLKDIV (0x04) and CSTIME (0x08)

- DIV (CLKDIV[7:0]): a frame captured with DIV has T = DIV + 1, so SCK runs at PCLK / (2 × (DIV + 1)). DIV = 0 gives T = 1, DIV = 1 gives T = 2, DIV = 255 gives T = 256.
- CSS (CSTIME[3:0]): the setup part of a frame lasts CSS + 1 half-periods.
- CSH (CSTIME[11:8]): the hold part of a frame lasts CSH + 1 half-periods.
- CSD (CSTIME[19:16]): after cs_n_o rises at the end of a frame, it stays 1 for at least D = (CSD + 1) × T cycles, using CSD and T captured by the frame that just ended.

A frame uses the values these registers hold just before the edge at which its cs_n_o falls (see "Frames"). A write to them affects only frames whose cs_n_o falls at a later edge than the write.

### CMD (0x0C)

| Bits | Name | Meaning |
|---|---|---|
| 7:0 | OPCODE | Command opcode, always sent first. |
| 9:8 | AMODE | Address bytes: 0 = none, 1 = 3 bytes (ADDR[23:0]), 2 = 4 bytes (ADDR[31:0]), 3 = invalid (a start request is rejected). |
| 15:12 | DUMMY | Number of dummy cells, 0 to 15. |
| 16 | DIR | Data direction: 0 = read (flash to RX FIFO), 1 = write (TX FIFO to flash). Ignored when POLL = 1. |
| 17 | POLL | 1 = status polling command (see "Status polling"). |
| 31 | GO | Writing 1 requests a start. Not stored; reads as 0. |

Every write to CMD stores bits 7:0, 9:8, 15:12, 16 and 17, whatever GO, BUSY and EN are, even if the start request is rejected. Bits 11:10 and 30:18 are reserved: ignored on write, read as 0.

### STATUS (0x20, read-only)

| Bits | Name | Meaning |
|---|---|---|
| 0 | BUSY | Becomes 1 at the edge at which a command starts and 0 at the edge at which it ends (see "Starting a command" and "Ending a command"). |
| 1 | STALL | 1 while a frame is paused before a data byte (see "Data bytes and FIFO backpressure"). |
| 2 | TXFULL | TX FIFO level = 8. |
| 3 | TXEMPTY | TX FIFO level = 0. |
| 4 | RXFULL | RX FIFO level = 8. |
| 5 | RXEMPTY | RX FIFO level = 0. |
| 7:6 | | 0. |
| 11:8 | TXLVL | TX FIFO level, 0 to 8. |
| 15:12 | RXLVL | RX FIFO level, 0 to 8. |
| 31:16 | DCOUNT | Data bytes completed by the current or most recent command. It becomes 0 at the edge at which a command starts. It increments at the end of every data byte, including the status byte of each status read, and wraps from 0xFFFF to 0. |

### POLLCFG (0x24) and POLLSTAT (0x28)

| Register | Bits | Name | Meaning |
|---|---|---|---|
| POLLCFG | 2:0 | BIT | Index of the status bit to test. |
| POLLCFG | 3 | POL | The value of that bit that ends polling. |
| POLLCFG | 15:8 | MAXPOLL | Maximum number of status reads. 0 = no limit. |
| POLLCFG | 31:16 | INTERVAL | Minimum number of cycles from cs_n_o rising after a status read to cs_n_o falling for the next one. |
| POLLSTAT | 7:0 | LAST | The most recent status byte received by a polling command. Not changed when a command starts. |
| POLLSTAT | 15:8 | COUNT | Status bytes received by the current or most recent command. It becomes 0 at the edge at which any command starts, increments at the end of each status byte, and wraps from 0xFF to 0. |

POLLCFG bits 7:4 are reserved (ignored on write, read as 0).

### INTEN (0x2C), INTSTAT (0x30), ERRSRC (0x34)

See "Interrupts and errors".

## FIFOs

There are two FIFOs, TX and RX, each 8 entries of 8 bits, with a level from 0 to 8. Both are empty after reset.

- **TX FIFO:** written by TXDATA writes (PWDATA[7:0]); read by the controller when a write command starts a data byte.
- **RX FIFO:** written by the controller when a read command completes a data byte; read by RXDATA read transfers. RXDATA shows the oldest byte (zero-extended) while the FIFO is not empty, and 0 while it is empty.

At each edge:

- A write when the FIFO is full (level 8 before the edge) is ignored; the byte is lost. For the TX FIFO this sets ERRSRC.TXOVF.
- A read when the FIFO is empty (level 0 before the edge) is ignored. For the RX FIFO this sets ERRSRC.RXUNF, and the read returns 0.
- A write and a read at the same edge both happen when the FIFO is neither full nor empty before the edge, and the level does not change. If it is full before the edge, only the read happens; if it is empty before the edge, only the write happens.
- A flush (TXCLR or ABORT for TX, RXCLR or ABORT for RX) makes the FIFO empty after the edge, overriding any write at the same edge (the written byte is lost). When the controller takes a byte from the TX FIFO at the same edge as a TX flush, it still sends that byte.

## Starting a command

A write to CMD with PWDATA[31] = 1 is a **start request**. At its write edge L:

1. If BUSY = 1, the command does not start and ERRSRC.CMDBUSY sets.
2. Otherwise, if EN = 0 or PWDATA[9:8] = 3, the command does not start and ERRSRC.BADCMD sets.
3. Otherwise the command starts at L: BUSY becomes 1, and DCOUNT and POLLSTAT.COUNT become 0.

A started command uses OPCODE, AMODE, DUMMY, DIR and POLL from the PWDATA of this write, and ADDR, LEN and POLLCFG as they are when it starts. Writes to CMD, ADDR, LEN or POLLCFG after L do not change a started command; they apply to the next one.

After the start the command is **waiting** (BUSY = 1, cs_n_o = 1). Unless it is aborted first, its first frame begins (cs_n_o falls) at edge max(L + 1, R + D), where R is the edge at which cs_n_o last rose and D is the minimum deselect time of the frame that ended at R (see CSTIME). If no frame has ended since reset, the first frame begins at L + 1.

## Frames

A **frame** is the time cs_n_o is 0. At the edge F at which cs_n_o falls, the frame captures DIV, CSS, CSH, CSD, MODE and LATE, using the values before F; a register write that takes effect at F itself is not captured and applies to the next frame. All the timing below uses the captured values, and T = DIV + 1.

**Ticks.** From F on, a tick happens every T cycles: at edges F + T, F + 2T, F + 3T, and so on, until cs_n_o rises. An abort restarts this sequence (see "Abort"). At the edges after F, up to and including the edge at which cs_n_o rises, every change the controller itself makes to sck_o, cs_n_o, mosi_o, STATUS, POLLSTAT, the FIFOs, INTSTAT and ERRSRC happens at a tick, except the changes an abort makes at its own write edge. (Changes caused directly by APB accesses, such as a TXDATA write, happen at their write edge as usual.)

**Parts of a frame**, in order, each made of whole half-periods (T cycles, from one tick to the next):

1. **Setup:** CSS + 1 half-periods.
2. **Cells:** one cell per bit, each two half-periods long. In order: 8 opcode cells; 24 address cells if AMODE = 1, 32 if AMODE = 2, none if AMODE = 0; DUMMY dummy cells; then 8 data cells for each data byte. A read or write command has LEN data bytes (none if LEN = 0); a polling command has exactly one.
3. **Pauses:** only before a data byte, see "Data bytes and FIFO backpressure".
4. **Hold:** CSH + 1 half-periods, after the last cell.

cs_n_o rises at the tick that ends the hold. Without pauses and abort, the first cell starts at F + (CSS + 1) × T, cell k (k = 0, 1, 2, ...) starts at F + (CSS + 1 + 2k) × T, the hold starts at F + (CSS + 1 + 2N) × T, and cs_n_o rises at F + (CSS + 2N + CSH + 2) × T, where N is the number of cells.

### sck_o

- **Outside frames:** at every edge E before which cs_n_o = 1, and at the edge at which cs_n_o rises, sck_o becomes the value CTRL.MODE has before E. So while cs_n_o is 1, sck_o follows MODE one cycle late.
- **Inside a frame:** the frame's idle level is its captured MODE. sck_o keeps the idle level during the setup. For a cell starting at edge C, sck_o becomes 0 at C, becomes 1 at C + T, and at C + 2T becomes 0 again if another cell starts there, or the idle level if a pause or the hold starts there. It keeps the idle level during pauses and the hold.

### mosi_o

- mosi_o changes only at the start of a cell, and at the edge at which cs_n_o rises, where it becomes 0. Otherwise it keeps its value (so it is 0 during the setup, and keeps the last bit sent during pauses and the hold).
- At the start of each cell it becomes that cell's bit: OPCODE bits 7 down to 0; ADDR bits 23 down to 0 (AMODE = 1) or 31 down to 0 (AMODE = 2); 0 for dummy cells; for the data cells of a write command (DIR = 1, POLL = 0), the data byte's bits 7 down to 0; 0 for the data cells of read and polling commands.

### MISO sampling

- miso_i passes through two flip-flops. The value the controller uses at edge E is the value miso_i had in the cycle that ended with edge E − 2.
- The controller takes one sample per cell. With LATE = 0 it samples at the edge in the middle of the cell (C + T, where sck_o rises); with LATE = 1 at the edge that ends the cell (C + 2T). There are no samples during the setup, pauses or the hold.
- A data byte's value is the samples of its 8 cells, the first sample as bit 7. Samples taken in opcode, address and dummy cells are not used.

### End of a data byte

At the edge that ends the 8th cell of a data byte (C + 2T of that cell), DCOUNT increments and:

- read command (DIR = 0, POLL = 0): the byte is written into the RX FIFO;
- polling command: POLLSTAT.LAST becomes the byte and POLLSTAT.COUNT increments;
- write command: nothing else.

## Data bytes and FIFO backpressure

Each data byte has a **decision edge**: the edge at which its first cell would start, which is the end of the cell before it (the last opcode, address or dummy cell, or the last cell of the previous data byte). At that edge the byte starts only if:

- **write command:** the TX FIFO is not empty before the edge. The controller takes the byte from the TX FIFO at that edge (TXLVL decreases at that edge). A TXDATA write that takes effect at the same edge does not count.
- **read command:** the RX FIFO level after that edge will be less than 8. This counts everything that happens to the RX FIFO at that edge: the previous data byte written into it, a byte removed by an RXDATA read transfer, and an RXCLR flush.
- **polling command:** always.

If the byte does not start, the frame **pauses** at that edge: sck_o becomes the idle level, mosi_o keeps its value, cs_n_o stays 0, and STATUS.STALL becomes 1. The ticks continue, and at every following tick the same check is made again with the same rules. At the first tick at which it passes, the byte's first cell starts and STALL becomes 0. A pause has no time limit; only an abort or reset ends it.

## Ending a command

At the edge R at which a frame's cs_n_o rises:

- If the command was aborted (see "Abort"), it ends at R with ERRSRC.ABORTED.
- Otherwise a read or write command ends at R and INTSTAT.DONE sets at R.
- Otherwise a polling command applies "Status polling".

BUSY becomes 0 at the edge at which the command ends.

## Status polling

A command with POLL = 1 reads a status byte in each frame: opcode, address (by AMODE), DUMMY dummy cells, then one data byte, then the hold. LEN and DIR are ignored, the TX and RX FIFOs are not used, and the frame never pauses.

The status byte **matches** if its bit number BIT equals POL. At the edge R at which a status read's cs_n_o rises (and the command was not aborted):

1. If the byte matched, the command ends at R and INTSTAT.DONE sets.
2. Otherwise, if MAXPOLL is not 0 and POLLSTAT.COUNT = MAXPOLL, the command ends at R and INTSTAT.TIMEOUT sets.
3. Otherwise the command stays busy and waits; the next status read's cs_n_o falls at edge R + max(D, INTERVAL), where D is the minimum deselect time of the frame that ended at R.

BIT, POL, MAXPOLL and INTERVAL are those captured when the command started. Each status read is a new frame and captures DIV, CSS, CSH, CSD, MODE and LATE again when its cs_n_o falls.

## Abort

A CTRL write with bit 10 = 1 at edge X:

- empties both FIFOs at X, whether or not a command is in progress;
- if BUSY = 0, does nothing else;
- if the command is waiting (BUSY = 1, cs_n_o = 1): the command ends at X and ERRSRC.ABORTED sets at X. cs_n_o stays 1, even if it would have fallen at X;
- if the frame is in its setup, its cells or a pause: the frame goes to its hold at X. sck_o becomes the idle level at X, mosi_o keeps its value, and the ticks restart from X (X + T, X + 2T, ...), so cs_n_o rises at X + (CSH + 1) × T. Nothing else that the controller would have done at X happens: no cell starts, no MISO sample, no FIFO read or write by the controller, no DCOUNT or POLLSTAT change;
- if the frame is in its hold: the hold continues unchanged.

In the last two cases the command is **aborted**: it ends at the edge at which cs_n_o rises, ERRSRC.ABORTED sets at that edge, DONE and TIMEOUT do not set, and a polling command does not read again. This includes an ABORT write that takes effect at the very edge at which cs_n_o rises. The minimum deselect time applies after an aborted frame like after any other.

## Interrupts and errors

**INTSTAT:**

| Bit | Name | Sets at |
|---|---|---|
| 0 | DONE | The edge at which a command ends normally: a read or write command at the end of its frame, or a polling command whose status byte matched. |
| 1 | ERR | Not a flag of its own: it reads as the OR of ERRSRC bits 4:0 in every cycle. Writing it has no effect. |
| 2 | TIMEOUT | The edge at which a polling command ends because COUNT reached MAXPOLL. |

**ERRSRC:**

| Bit | Name | Sets at the edge of |
|---|---|---|
| 0 | TXOVF | A TXDATA write while the TX FIFO is full before the write edge. The byte is discarded, even if the controller takes a byte from the TX FIFO at the same edge. |
| 1 | RXUNF | An RXDATA read transfer while the RX FIFO is empty before its edge. Nothing is removed, even if the controller writes a byte into the RX FIFO at the same edge (that byte stays). |
| 2 | CMDBUSY | A start request while BUSY = 1. |
| 3 | BADCMD | A start request with BUSY = 0 and either EN = 0 or AMODE = 3. |
| 4 | ABORTED | A command ending because of ABORT. |

DONE, TIMEOUT and every ERRSRC bit stay 1 until cleared. Writing 1 to the bit (in INTSTAT for DONE and TIMEOUT, in ERRSRC for the others) clears it at the write edge; writing 0 has no effect. If the bit's event happens at the same edge as the clearing write, the bit stays 1.

**IRQ** is a register (reset 0). At every edge it becomes 1 if, before that edge, (INTSTAT[0] AND INTEN[0]) OR (INTSTAT[1] AND INTEN[1]) OR (INTSTAT[2] AND INTEN[2]) is 1, and 0 otherwise. So IRQ changes one cycle after INTSTAT or INTEN changes.
