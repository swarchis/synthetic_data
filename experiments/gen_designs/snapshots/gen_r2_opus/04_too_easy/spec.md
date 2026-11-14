# gen_spiflash: SPI NOR flash controller with APB interface

A single-lane SPI master for serial NOR flash devices. Software describes one flash command in a command register: an 8-bit opcode, then 0, 3 or 4 address bytes, 0 to 15 dummy clocks, and an optional read or write data phase of 1 to 4096 bytes. A command can be preceded by an automatic one-byte write-enable transaction and followed by automatic status polling. Writing the command register starts the command, or queues it if a command is already running; one command can wait in the queue. Write data comes from an 8-entry TX FIFO and read data goes to an 8-entry RX FIFO; the main transaction of a write command can be held back until the TX FIFO holds a programmable start level. In stall mode the controller pauses the SPI clock with chip select still asserted when the TX FIFO runs dry or the RX FIFO fills up (backpressure), and a watchdog closes the transaction if a stall lasts too long. In drop mode it keeps clocking, sends 0xFF for missing write data, discards read data that has no room, and reports both as errors. The SPI clock divider, the SPI mode (0 or 3), the MISO sample point and sample delay, and the chip-select setup, hold and minimum deselect times are programmable. Status polling repeatedly reads a status byte, at an interval counted in ticks of a free-running timebase, until a chosen bit reaches a chosen value, with a limit on the number of reads and an error mask checked on the final status byte. Done, error and timeout events, plus two FIFO watermarks, drive one interrupt output; the error register also records which error flag set first. Software can abort a command at any time.

The file `gen_r2_opus.v` contains `gen_spiflash` (top: APB registers, command queue, errors, interrupts), `spif_engine` (SPI sequencer), `spif_rxcap` (MISO sample delay and byte assembly), `spif_tbase` (timebase) and `spif_fifo` (8-entry FIFO, used once for TX and once for RX). Tests use only the top-level ports.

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
- A **command** is described by the 30 bits written to CMD. A started command is the **active** command. It performs, in this order: a **write-enable transaction** if its WEN bit is 1; its **main transaction**; and, if its POLL bit is 1, zero or more **status reads** (see "Status polling"). The write-enable transaction and the status reads are issued by the controller itself. At most one command is active and at most one is **pending** (queued, waiting to become active).

## APB writes and reads

- PREADY is always 1, so every transfer completes in its access cycle (the cycle with PSEL = 1 and PENABLE = 1).
- **Writes:** a write happens on the edge that ends a cycle with PSEL = 1, PENABLE = 1 and PWRITE = 1 (the **write edge**). The register selected by PADDR[11:2] takes the fields described in the register map from PWDATA. There is no error response.
- **Reads:** PRDATA is combinational. In every cycle (whatever PSEL, PENABLE and PWRITE are) it shows the register selected by PADDR[11:2], with its current contents. A **read access** is a cycle with PSEL = 1, PENABLE = 1 and PWRITE = 0; the edge that ends it is the **read edge**. Only RXDATA has a read side effect (a pop, see "FIFOs"); reading any other register has no effect.
- PADDR[31:12] and PADDR[1:0] are ignored: every offset in the map is also reached with any value in those bits.
- Offsets 0x044 to 0xFFC are unmapped: they read as 0 and writes to them do nothing.
- Reserved bits read as 0; the values written to them are ignored.
- Writes to the read-only registers (STATUS, RXDATA, POLLSTAT, ID) do nothing, and have no side effect.
- TXDATA is write-only: it reads as 0 and reading it has no side effect.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | CTRL | 6 stored + 3 action | RW | 0x0000_0000 | [0] MODE3, [1] SMPL, [2] AINC, [3] DROP, [9:8] RSD; action bits (write 1, read 0): [4] TXCLR, [5] RXCLR, [6] ABORT. |
| 0x04 | DIV | 8 | RW | 0x0000_0003 | [7:0] SCK half-period length minus 1. |
| 0x08 | CSTIM | 16 | RW | 0x0003_0101 | [3:0] CSS (setup), [11:8] CSH (hold), [23:16] CSD (minimum deselect). |
| 0x0C | ADDR | 32 | RW | 0x0000_0000 | Flash address for the next command to start (see "Address auto-increment"). |
| 0x10 | CMD | 30 | RW | 0x0000_0000 | Command descriptor; a write may start or queue a command (see "Commands"). |
| 0x14 | STATUS | 12 | R | 0x0000_0000 | [0] BUSY, [1] POLLING, [2] STALL, [3] PEND, [11:8] TXLVL, [19:16] RXLVL. |
| 0x18 | TXDATA | 8 | W | - | Write pushes PWDATA[7:0] into the TX FIFO. Reads 0. |
| 0x1C | RXDATA | 8 | R | 0x0000_0000 | [7:0] the oldest RX FIFO entry, or 0x00 when the RX FIFO is empty; a read access pops it. |
| 0x20 | FIFOCFG | 12 | RW | 0x0000_0100 | [3:0] TXWM, [11:8] RXWM (watermarks), [19:16] TXST (transfer start level). |
| 0x24 | POLLCFG | 28 | RW | 0x0000_0005 | [7:0] POP (status opcode), [10:8] PBIT, [11] PVAL, [23:16] PMAX, [31:24] EMASK. |
| 0x28 | POLLINT | 24 | RW | 0x0000_0010 | [15:0] PINT (poll interval), [23:16] TBDIV (timebase divider). |
| 0x2C | POLLSTAT | 16 | R | 0x0000_0000 | [7:0] SR (last status byte), [15:8] CNT (status byte count); see "Status polling" for when each changes. |
| 0x30 | INTEN | 5 | RW | 0x0000_0000 | Interrupt enables, one per INTSTAT bit. |
| 0x34 | INTSTAT | 5 | R/W1C | 0x0000_0008 | [0] DONE (W1C), [1] ERR (R), [2] TMO (W1C), [3] TXWM (R), [4] RXWM (R). |
| 0x38 | ERRSRC | 13 | R/W1C | 0x0000_0000 | Flags (W1C): [0] BUSYERR, [1] TXOVF, [2] RXUNF, [3] BADCMD, [4] ABORT, [5] TXUNF, [6] RXOVF, [7] PFAIL, [8] STALLTO; [15:12] FIRST (R). |
| 0x3C | ID | 32 | R | 0x5346_0302 | Constant identification value. |
| 0x40 | SEQCFG | 16 | RW | 0x0000_0006 | [7:0] WROP (write-enable opcode), [15:8] STO (stall timeout). |

All bits not listed are reserved. The INTSTAT reset value 0x0000_0008 is TXWM = 1 (TX FIFO empty, TXWM field 0), all other bits 0.

### CTRL (0x00)

| Bits | Name | Meaning |
|---|---|---|
| 0 | MODE3 | SPI mode: 0 = mode 0 (SCK idles low), 1 = mode 3 (SCK idles high). Inside a bit the two modes behave the same (see "Bit timing"); they differ only in the SCK level outside bits (see "Chip select and SCK level outside bits"). |
| 1 | SMPL | MISO nominal sample point: 0 = at the end of each bit's low half-period, 1 = at the end of each bit's high half-period (see "MISO sampling"). |
| 2 | AINC | Address auto-increment enable (see "Address auto-increment"). |
| 3 | DROP | Data-phase mode: 0 = stall mode, 1 = drop mode (see "Data phase"). |
| 4 | TXCLR | Write 1: empty the TX FIFO on the write edge. Not stored; reads 0. |
| 5 | RXCLR | Write 1: empty the RX FIFO on the write edge. Not stored; reads 0. |
| 6 | ABORT | Write 1: abort the active command and discard the pending one (see "Abort"). Not stored; reads 0. |
| 9:8 | RSD | MISO sample delay, 0 to 3 cycles after the nominal sample point (see "MISO sampling"). |

Every CTRL write sets MODE3, SMPL, AINC, DROP and RSD from PWDATA[3:0] and PWDATA[9:8], also when it carries action bits. Several action bits may be set in one write; each has its own effect. MODE3, SMPL, DROP and RSD are captured at the start of every transaction (see "Chip select and SCK level outside bits"); later changes do not affect a transaction in progress, nor the samples it still has to take after it ends. AINC is not captured: its value before the edge on which a main transaction ends is used (see "Address auto-increment").

### CMD (0x10)

| Bits | Name | Meaning |
|---|---|---|
| 7:0 | OPCODE | Opcode sent first in the main transaction. |
| 9:8 | AMODE | Address phase: 0 = none, 1 = 3 bytes (address bits 23:0), 2 = 4 bytes (address bits 31:0), 3 = reserved. |
| 13:10 | DUMMY | Number of dummy bits (dummy SCK cycles) after the address, 0 to 15. |
| 15:14 | DIR | Data phase: 0 = none, 1 = read (flash to RX FIFO), 2 = write (TX FIFO to flash), 3 = reserved. |
| 27:16 | LEN | Number of data bytes minus 1 (1 to 4096 bytes). Ignored when DIR = 0. |
| 28 | POLL | 1 = run status polling after the main transaction. |
| 29 | WEN | 1 = perform a write-enable transaction before the main transaction. |

CMD reads back the last value it took (bits 29:0); see "Writing CMD" for when it takes a value. Each command uses the fields of the CMD write that started or queued it (PWDATA[29:0] of that write) for its whole life; later CMD writes, and the value CMD reads back, do not affect an active or pending command.

### STATUS (0x14, read-only)

| Bits | Name | Meaning |
|---|---|---|
| 0 | BUSY | 1 from the edge on which a command starts to the edge on which it ends. |
| 1 | POLLING | 1 from the edge on which the active command enters its polling phase to the edge on which that command ends (see "Ending a command" and "Status polling"). |
| 2 | STALL | 1 from the edge on which the controller stalls to the edge on which the stalled byte's first bit starts, or the abort edge or watchdog edge that starts the hold period (see "Data phase" and "Abort"). |
| 3 | PEND | 1 from the edge on which a command is queued to the edge on which it starts or is discarded. |
| 11:8 | TXLVL | Number of entries in the TX FIFO, 0 to 8. |
| 19:16 | RXLVL | Number of entries in the RX FIFO, 0 to 8. |

### FIFOCFG (0x20)

| Bits | Name | Meaning |
|---|---|---|
| 3:0 | TXWM | TX watermark (see "Interrupts"). |
| 11:8 | RXWM | RX watermark (see "Interrupts"). |
| 19:16 | TXST | Transfer start level for the main transaction of a write command (see "Deselect time, timebase and the start of a transaction"); 0 = no condition. |

All three fields are used with their current values: a FIFOCFG write takes effect from its write edge on (in the cycle after it).

### POLLCFG (0x24) and POLLINT (0x28)

| Register | Bits | Name | Meaning |
|---|---|---|---|
| POLLCFG | 7:0 | POP | Opcode of every status read. |
| POLLCFG | 10:8 | PBIT | Bit of the status byte that is tested. |
| POLLCFG | 11 | PVAL | Value of bit PBIT that ends the polling phase. |
| POLLCFG | 23:16 | PMAX | Status byte count (POLLSTAT.CNT) at which polling times out; 0 = no limit. |
| POLLCFG | 31:24 | EMASK | Error mask applied to the final status byte. |
| POLLINT | 15:0 | PINT | Interval before each status read, in timebase ticks. |
| POLLINT | 23:16 | TBDIV | Timebase divider: tick cycles are TBDIV + 1 cycles apart. |

Each field is used at its own time, and a write to it affects only uses after the write edge:

- POP: its value before the edge on which `cs_n_o` falls for each status read.
- PBIT, PVAL, PMAX and EMASK: **captured** on the edge on which the polling phase starts (their values before that edge) and used for every status read of that polling phase. Writes during the polling phase do not affect it.
- PINT: its value before each edge on which the interval counter takes PINT.
- TBDIV: its value before each timebase reload.

POLLCFG and POLLINT always read back the values last written to them, never captured values. How each field is used is given in "Deselect time, timebase and the start of a transaction" and "Status polling".

### SEQCFG (0x40)

| Bits | Name | Meaning |
|---|---|---|
| 7:0 | WROP | Opcode of the write-enable transaction: its value before the edge on which `cs_n_o` falls for that transaction is used. |
| 15:8 | STO | Stall timeout in timebase ticks; 0 = watchdog off. Its value before each edge on which the watchdog is evaluated is used (see "Data phase"). |

## Transaction format

There are three kinds of transactions.

The bits of a **write-enable transaction** are the 8 bits of SEQCFG.WROP, bit 7 first (the WROP value before the edge on which `cs_n_o` falls for it). It has no address, dummy or data bits, whatever the command's fields are.

The bits of a **main transaction** are, in this order:

1. **Opcode:** the 8 bits of the command's OPCODE, bit 7 first.
2. **Address:** if AMODE = 1, bits 23 down to 0 of the command address (24 bits); if AMODE = 2, bits 31 down to 0 (32 bits); if AMODE = 0, nothing. The command address is defined in "Starting a command".
3. **Dummy:** DUMMY dummy bits (none if DUMMY = 0).
4. **Data:** if DIR = 1 or DIR = 2, LEN + 1 data bytes, each sent or received bit 7 first. If DIR = 0, nothing.

The bits of a **status read** are the 8 bits of POLLCFG.POP (bit 7 first; the POP value before the edge on which `cs_n_o` falls for that status read), followed by one received byte, the **status byte**. A status read has no address and no dummy bits, whatever the command's fields are.

The value `mosi_o` takes for each bit: opcode bits (of all three kinds of transaction) and address bits: that bit; dummy bits: 0; write data bits: that bit of the byte sent (see "Data phase"); bits of read data bytes and of the status byte: 0.

## Transaction timing

### Bit timing

Every bit has a **start edge** S. On S, `sck_o` becomes 0 and `mosi_o` takes the bit's value. The bit then has two half-periods:

- the **low half-period** lasts D1 + 1 cycles, where D1 is DIV before S. It ends on edge S + D1 + 1, call it T. On T, `sck_o` becomes 1;
- the **high half-period** starts on T and lasts D2 + 1 cycles, where D2 is DIV before T. It ends on edge T + D2 + 1, the bit's **end edge**.

So each half-period's length is fixed by the DIV value in the cycle before the edge that starts it; a DIV write takes effect with the next half-period that starts after the write edge. DIV = 0 gives half-periods of 1 cycle (SCK at PCLK/2); DIV = 255 gives 256 cycles.

The end edge of a bit is the start edge of the next bit of the transaction, with two exceptions: before the first bit of a data byte the controller may stall (see "Data phase"), and the end edge of the last bit starts the hold period. An abort can cut a bit short (see "Abort"), and the stall watchdog can start the hold period during a stall (see "Data phase"). `mosi_o` keeps its value from one start edge to the next; it changes only on a bit's start edge, on the edge that starts the hold period (it becomes 0), and on reset.

### MISO sampling

Each bit of a read data byte or of a status byte is sampled once:

- Its **nominal sample edge** N is its edge T if SMPL = 0, and its end edge if SMPL = 1.
- Its **sampling edge** is N + RSD. The sampled value is the level of `miso_i` in the cycle before the sampling edge.
- SMPL and RSD are the values captured when the transaction started. With RSD = 0 the sampling edge is N itself.

The sampling edge can come after the bit's end edge, and after the edge on which the transaction's `cs_n_o` rises; the bit is still sampled then, with the same rule. The first bit sampled for a byte is its bit 7, the eighth is its bit 0. The sampling edge of bit 0 is the byte's **completion edge**: a read data byte is pushed into the RX FIFO on it (see "Data phase"), and a status byte is loaded into POLLSTAT on it (see "Status polling"). `miso_i` is not used at any other time. Only an abort cancels samples (see "Abort").

### Chip select and SCK level outside bits

- **Start of a transaction.** On the edge F on which `cs_n_o` falls, the transaction captures MODE3, SMPL, DROP and RSD (their values before F); the captured values apply to that transaction (for SMPL and RSD, to all of its samples).
- **Setup.** The first bit's start edge is F + CSS + 1, where CSS is the value before F. `mosi_o` keeps its previous value (0) during setup.
- **Hold.** The hold period starts on edge H, which is the end edge of the transaction's last bit, an abort edge (see "Abort"), or an edge on which the stall watchdog fires (see "Data phase"). On H, `sck_o` takes the captured MODE3 value and `mosi_o` becomes 0. `cs_n_o` rises on edge H + CSH + 1, where CSH is the value before H.
- **SCK level.** While `cs_n_o` is 0, `sck_o` is: during setup and hold, the captured MODE3 value; inside a bit, as in "Bit timing"; while stalled, 0. While `cs_n_o` is 1: on every edge whose preceding cycle has `cs_n_o` = 1, `sck_o` takes the value CTRL.MODE3 had in that cycle (this includes the edge on which `cs_n_o` falls). On the edge on which `cs_n_o` rises, `sck_o` keeps its value.

### Deselect time, timebase and the start of a transaction

- A **deselect counter** (8 bits, reset 0) takes CSD (the value before the edge) on every edge on which `cs_n_o` rises, and on every other edge decrements by 1 if it is not 0.
- A **timebase counter** (8 bits, reset 0) runs at all times, whatever the controller is doing: on every edge, if it is 0 in the cycle before the edge it **reloads**: it takes TBDIV (the value before the edge); otherwise it decrements by 1. A **tick cycle** is a cycle in which the timebase counter is 0. A TBDIV write does not change the timebase counter; the written value is first used by the first reload after the write edge (a reload on the write edge itself uses the old value). Tick cycles are used by the interval counter and by the stall watchdog.
- An **interval counter** (16 bits, reset 0) is used by status polling: it takes 0 on the edge on which a command starts, takes PINT on the edges given in "Ending a command" and "Status polling", and on every other edge decrements by 1 if it is not 0 and the cycle before the edge is a tick cycle (otherwise it keeps its value).
- The active command is **waiting** for a transaction in every cycle with BUSY = 1 and `cs_n_o` = 1. On every edge E whose preceding cycle is such a cycle, `cs_n_o` falls if all of these hold in that cycle: the deselect counter is 0; the interval counter is 0; and, if the command is waiting for the main transaction of a write command (DIR = 2), TXLVL is at least the command's **start level**. This does not happen if E is an abort edge (see "Abort"). Otherwise the command keeps waiting. A command that starts on edge S is waiting from S on, so the earliest edge on which its first transaction can start is S + 1.
- The **start level** is the smaller of FIFOCFG.TXST (its value in that cycle, a value above 8 counting as 8) and the command's LEN + 1. With TXST = 0 the start level is 0 and the TXLVL condition always holds. The TXLVL condition does not apply to write-enable transactions, to status reads, or to the main transactions of commands with DIR = 0 or DIR = 1.

## Commands

### Writing CMD

A CMD write on write edge W is handled as follows (BUSY and PEND mean their values before W):

1. **PEND = 1:** the write does not change CMD and does not start or queue a command; ERRSRC.BUSYERR sets on W. The write has no effect on the active or the pending command.
2. **PEND = 0, reserved encoding** (PWDATA[9:8] = 3 or PWDATA[15:14] = 3): CMD takes PWDATA[29:0] on W and ERRSRC.BADCMD sets on W. No command starts or is queued.
3. **PEND = 0, BUSY = 0, otherwise:** CMD takes PWDATA[29:0] and the command **starts** on W (see "Starting a command").
4. **PEND = 0, BUSY = 1, otherwise:** CMD takes PWDATA[29:0] and the command is **queued** on W: PEND becomes 1. The active command is not affected.

### Starting a pending command

On every edge E whose preceding cycle has BUSY = 0 and PEND = 1, the pending command starts on E and PEND becomes 0, unless E is the write edge of a CTRL write with ABORT = 1 (see "Abort").

### Starting a command

On the edge S on which a command starts (by rule 3 of "Writing CMD", or as a pending command):

- BUSY becomes 1;
- the **command address** is captured: it is the value ADDR had in the cycle before S, and it is used for the address phase and for "Address auto-increment";
- the interval counter takes 0;
- if the command's POLL = 1, POLLSTAT.CNT takes 0 (see "Status polling" for a status byte completing on S).

The command then waits for its first transaction (see "Deselect time, timebase and the start of a transaction"): the write-enable transaction if its WEN = 1, otherwise its main transaction.

### Ending a command

An active command ends in one of four ways: it **completes** (INTSTAT.DONE sets), **times out** (INTSTAT.TMO sets), **fails** (ERRSRC.PFAIL sets), or is **aborted**. BUSY becomes 0 on the edge on which it ends.

On the edge R on which the write-enable transaction's `cs_n_o` rises (when the command was not aborted), the command waits for its main transaction. Apart from the rules that apply on every edge on which `cs_n_o` rises (the deselect counter takes CSD, `sck_o` keeps its value), nothing changes on R: BUSY stays 1, no flag sets, and the interval counter keeps its value.

On the edge R on which the main transaction's `cs_n_o` rises (when the command was not aborted):

- if the stall watchdog fired during the main transaction (see "Data phase"), the command **times out**: BUSY becomes 0 and INTSTAT.TMO sets. There is no polling phase (also if POLL = 1) and no address auto-increment;
- otherwise, if POLL = 0, the command **completes**: BUSY becomes 0 and INTSTAT.DONE sets;
- otherwise (POLL = 1), the command enters its **polling phase**: POLLING becomes 1, BUSY stays 1, the interval counter takes PINT (the POLLINT value before R), PBIT, PVAL, PMAX and EMASK are captured (their values before R), and the command waits for its first status read.

In the last two cases the address auto-increment rule applies on R. The end of a polling phase (complete, time out or fail) is described in "Status polling", the end of an aborted command in "Abort".

### Discarding the pending command

The command that is pending before an edge is **discarded** on that edge (PEND becomes 0 and that command never starts) if, on that edge, the active command times out (in its polling phase or after the stall watchdog fired) or fails, or a CTRL write with ABORT = 1 happens (see "Abort"). A command queued by a CMD write on the edge on which the active command times out or fails is not discarded: PEND is 1 after that edge. A command that completes does not discard the pending command, and neither does the end of an aborted command.

## Data phase

Status reads never stall and never use the FIFOs, and write-enable transactions have no data bits; this section applies to the data bytes of main transactions. The mode is the DROP value captured when the transaction started.

The first bit of each data byte would start on the end edge of the bit before it (the last opcode, address, dummy or previous data bit). Call this the byte's **start check edge**.

**Stall mode (DROP = 0).** On the start check edge the controller checks:

- **write (DIR = 2):** TXLVL before the edge is at least 1;
- **read (DIR = 1):** RXLVL before the edge is at most 7 - p, where p = 1 if the previous read data byte of the same transaction has its completion edge (see "MISO sampling") on that edge or on a later edge, and p = 0 otherwise (in particular, p = 0 for the first data byte of the transaction).

If the check passes, the byte's first bit starts on that edge. For a write, the byte is popped from the TX FIFO on that edge (it is the oldest entry), it is the byte sent, and its bit 7 appears on `mosi_o`.

If the check fails, the controller **stalls** on that edge: `sck_o` becomes 0, `mosi_o` keeps its value, `cs_n_o` stays 0, and STATUS.STALL becomes 1. The controller then repeats the check on every following edge (for a read, with p determined for that edge by the same rule), and the byte's first bit starts on the first edge where it passes; STALL becomes 0 on that edge. A write's pop happens on that edge.

**Stall watchdog (stall mode only).** The **stall count** (8 bits) takes 0 on the edge on which the controller stalls. On every edge whose preceding cycle has STALL = 1 and is a tick cycle, it increments by 1, except that it stays at 255 once it is 255. The watchdog **fires** on an edge E if all of these hold:

- the cycle before E has STALL = 1, and the check fails on E;
- the cycle before E is a tick cycle;
- STO (the value before E) is not 0, and the stall count before E, plus 1, is at least STO;
- E is not the write edge of a CTRL write with ABORT = 1 (an abort takes precedence; see "Abort").

If the check passes on E, the byte starts and the watchdog does not fire. When the watchdog fires on E: ERRSRC.STALLTO sets on E, STALL becomes 0, and the hold period starts on E (see "Chip select and SCK level outside bits": `sck_o` takes the captured MODE3, `mosi_o` becomes 0, and `cs_n_o` rises on E + CSH + 1 with CSH as it was before E). No data byte starts and nothing is popped from the TX FIFO. The watchdog does not cancel samples. On the edge on which `cs_n_o` rises, the command times out (see "Ending a command"), unless it was aborted in the meantime.

**Drop mode (DROP = 1).** The byte's first bit always starts on its start check edge; the controller never stalls, and the stall watchdog never fires. For a write byte, if TXLVL before that edge is at least 1, the oldest entry is popped from the TX FIFO on that edge and is the byte sent; if TXLVL before that edge is 0, nothing is popped, the byte sent is 0xFF, and ERRSRC.TXUNF sets on that edge.

**Read data bytes (both modes).** Each read data byte (its eight sampled bits) is pushed into the RX FIFO on its completion edge, also if the transaction or the command has ended by then (unless an abort cancelled the sample, see "Abort"). If RXLVL before that edge is 8, the push is not accepted (see "FIFOs"): the byte is lost and ERRSRC.RXOVF sets on that edge.

Pushes by APB into the TX FIFO, pops by APB from the RX FIFO, and flushes, on a start check edge (or on an edge on which a stalled check is repeated), do not affect that edge's check or the underrun decision: they use the levels before the edge.

## FIFOs

There are two FIFOs, TX and RX, each holding up to 8 bytes in order. Their levels are STATUS.TXLVL and STATUS.RXLVL (0 to 8). Both are empty after reset.

On every edge without a flush of that FIFO, its level changes by +1 for an accepted push and -1 for an accepted pop (so an accepted push and an accepted pop on the same edge leave it unchanged). A push is accepted only if the level before the edge is below 8; a pop is accepted only if the level before the edge is above 0. A pop on the same edge does not make room for a push, and a push on the same edge does not make a pop possible. A flush overrides everything else on its edge: after it the FIFO is empty.

- **TX push:** a TXDATA write pushes PWDATA[7:0]. If it is not accepted (TXLVL = 8 before the write edge), the byte is dropped and ERRSRC.TXOVF sets on the write edge.
- **TX pop:** only the controller pops the TX FIFO, at the start of a write data byte (see "Data phase").
- **RX push:** only the controller pushes the RX FIFO, on the completion edge of each read data byte (see "Data phase").
- **RX pop:** a read access to RXDATA pops the RX FIFO on its read edge. During the access PRDATA shows the entry being popped. If the pop is not accepted (RXLVL = 0 before the read edge), nothing is popped, the access reads 0, and ERRSRC.RXUNF sets on the read edge.
- **RXDATA value:** in every cycle, RXDATA[7:0] is the oldest RX FIFO entry if RXLVL is at least 1, and 0x00 if RXLVL = 0.
- **Flush:** a CTRL write with TXCLR = 1 empties the TX FIFO on its write edge (TXLVL becomes 0). If the controller pops the TX FIFO on that same edge, it still receives the oldest entry as it was before the edge. A CTRL write with RXCLR = 1 empties the RX FIFO on its write edge (RXLVL becomes 0); a byte the controller pushes on that same edge is lost.

FIFO contents are not changed by commands starting or ending, by aborts, or by any register write other than TXDATA and the flush bits.

## Status polling

The polling phase starts when the main transaction of a command with POLL = 1 ends (see "Ending a command"). It consists of status reads (see "Transaction format"); each one starts as described in "Deselect time, timebase and the start of a transaction", using the interval counter and the deselect counter.

- On the completion edge of a status byte (see "MISO sampling"), POLLSTAT.SR takes the status byte and POLLSTAT.CNT increments by 1 (from 255 it wraps to 0). If a command with POLL = 1 starts on that same edge, CNT takes 0 instead (SR still takes the status byte). These rules apply also when the completion edge comes after the status read's `cs_n_o` has risen or after the command has ended.
- On the edge R on which a status read's `cs_n_o` rises (when the command was not aborted), using the PBIT, PVAL, PMAX and EMASK values captured when the polling phase started, and SR and CNT as they were before R:
  1. if bit PBIT of SR equals PVAL:
     - if SR AND EMASK is not 0, the command **fails**: BUSY and POLLING become 0 and ERRSRC.PFAIL sets;
     - otherwise the command **completes**: BUSY and POLLING become 0 and INTSTAT.DONE sets;
  2. otherwise, if PMAX is not 0 and CNT equals PMAX, the command **times out**: BUSY and POLLING become 0 and INTSTAT.TMO sets;
  3. otherwise the polling phase continues: the interval counter takes PINT (the POLLINT value before R) and the command waits for the next status read.

PMAX = 0 means no limit on the number of status reads. POLLSTAT.SR is changed only on completion edges of status bytes and by reset. POLLSTAT.CNT is changed only on completion edges of status bytes, when a command with POLL = 1 starts, and by reset.

## Abort

A CTRL write with ABORT = 1 on write edge X has no effect if BUSY and PEND were both 0 before X. Otherwise ERRSRC.ABORT sets on X, and:

- if PEND was 1 before X, the pending command is discarded on X: PEND becomes 0, and the command does not start on X (also when BUSY was 0);
- if BUSY was 1 before X, the active command is aborted. Every sample (see "MISO sampling") whose sampling edge is X or a later edge is **cancelled**: that bit is never sampled, and its byte never completes (it is not pushed into the RX FIFO and does not change POLLSTAT). This includes samples of a transaction whose `cs_n_o` has already risen. Then, depending on the controller's situation in the cycle before X:
  1. **Waiting for a transaction** (`cs_n_o` = 1; this includes the time between the write-enable transaction and the main transaction, and between status reads): the command ends on X: BUSY and POLLING become 0, and `cs_n_o` stays 1 (also if it would have fallen on X).
  2. **In setup, inside a bit, or stalled** (`cs_n_o` = 0 and the hold period has not started): the hold period starts on X (as in "Chip select and SCK level outside bits": `sck_o` takes the captured MODE3, `mosi_o` becomes 0, and `cs_n_o` rises on X + CSH + 1 with CSH as it was before X). Nothing else the controller would have done on X happens: no bit starts or ends, `sck_o` does not take any other level, the TX FIFO is not popped, the stall watchdog does not fire, no ERRSRC flag other than ABORT is set by the controller, and STALL becomes 0.
  3. **In the hold period** (including a hold period started by the stall watchdog): the hold period continues unchanged.

If BUSY was 0 before X, no sample is cancelled. In cases 2 and 3 the command ends, as an aborted command, on the edge on which `cs_n_o` rises: BUSY and POLLING become 0. An aborted command never sets DONE, TMO or PFAIL (also if the stall watchdog fired before X), never applies the address auto-increment, and starts no further transactions. Apart from cancelling samples, an abort never changes the FIFOs or POLLSTAT (TXCLR or RXCLR set in the same CTRL write still flush, as in "FIFOs"), and it does not change the deselect counter, which still takes CSD on the edge on which `cs_n_o` rises. A command queued after X (while the aborted command is still in its hold period) is kept, and starts as described in "Starting a pending command".

## Address auto-increment

On the edge R on which a command's main transaction ends without abort and without a stall watchdog firing, if the command's DIR is 1 or 2 and CTRL.AINC was 1 before R, ADDR takes (command address + LEN + 1) modulo 2^32, where the command address is the one captured when the command started. If an APB write to ADDR happens on R, the APB write wins and the increment is lost. Write-enable transactions and status reads never change ADDR.

## Errors

ERRSRC holds nine sticky error flags (bits 8:0) and the read-only FIRST field (bits 15:12). Each flag sets on the edge of its event:

| Bit | Name | Event |
|---|---|---|
| 0 | BUSYERR | A CMD write while PEND = 1 (before its write edge). |
| 1 | TXOVF | A TXDATA write while TXLVL = 8 (before its write edge). |
| 2 | RXUNF | A read access to RXDATA while RXLVL = 0 (before its read edge). |
| 3 | BADCMD | A CMD write while PEND = 0 with PWDATA[9:8] = 3 or PWDATA[15:14] = 3. |
| 4 | ABORT | A CTRL write with ABORT = 1 while BUSY = 1 or PEND = 1 (before its write edge). |
| 5 | TXUNF | A write data byte starts in drop mode while TXLVL = 0 (before the edge on which it starts; see "Data phase"). |
| 6 | RXOVF | The controller pushes a read data byte while RXLVL = 8 (before the push edge; see "Data phase"). |
| 7 | PFAIL | A command fails (see "Status polling"). |
| 8 | STALLTO | The stall watchdog fires (see "Data phase"). |

An ERRSRC write clears, on its write edge, each flag whose bit is 1 in PWDATA[8:0]. If a flag's event happens on the same edge as its clear, the flag is 1 after the edge. PWDATA[15:12] of an ERRSRC write is ignored.

**FIRST** (ERRSRC[15:12], reset 0) records which flag set first. On every edge, let K be the set of flags that are 1 before the edge and are not cleared by an ERRSRC write on that edge, and N the set of flags whose event happens on that edge:

- if K and N are both empty, FIRST takes 0 (so FIRST is 0 whenever all flags are 0);
- if K is empty and N is not, FIRST takes 1 + the lowest bit number in N (1 for BUSYERR, 2 for TXOVF, and so on up to 9 for STALLTO);
- if K is not empty, FIRST keeps its value.

## Interrupts

| INTSTAT bit | Name | Type | Value |
|---|---|---|---|
| 0 | DONE | sticky, W1C | Sets on the edge on which a command completes (see "Ending a command" and "Status polling"). |
| 1 | ERR | read-only | OR of ERRSRC[8:0], in the same cycle. |
| 2 | TMO | sticky, W1C | Sets on the edge on which a command times out (see "Ending a command" and "Status polling"). |
| 3 | TXWM | read-only | 1 while TXLVL is less than or equal to FIFOCFG.TXWM. |
| 4 | RXWM | read-only | 1 while RXLVL is greater than or equal to FIFOCFG.RXWM. |

An INTSTAT write clears DONE on its write edge if PWDATA[0] = 1, and TMO if PWDATA[2] = 1. If DONE (or TMO) sets on the same edge as its clear, it is 1 after the edge. Writing INTSTAT has no effect on ERR, TXWM and RXWM; ERR clears only through ERRSRC. TXWM and RXWM follow the current FIFO levels and watermark fields with no delay; with TXWM = 8 or more, INTSTAT.TXWM is always 1; with RXWM = 0 INTSTAT.RXWM is always 1, and with RXWM = 9 or more it is always 0.

`IRQ` is a register (reset 0). On every edge it takes the OR, over the five bits, of (INTSTAT bit AND INTEN bit), using the values in the cycle before the edge. So `IRQ` follows the masked status one cycle late.

## Reset

While PRESETn = 0: every register holds its reset value from the register map; both FIFOs are empty; there is no active and no pending command (BUSY = 0, PEND = 0, POLLING = 0, STALL = 0); the deselect, timebase, interval and stall counters are 0; no sample is outstanding (samples not yet taken when reset is applied are never taken); POLLSTAT is 0; `cs_n_o` = 1, `sck_o` = 0, `mosi_o` = 0, `IRQ` = 0. A reset during a transaction ends it as soon as PRESETn is 0: `cs_n_o` becomes 1 without any hold time, and no DONE, TMO or ERRSRC flag is set by it.
