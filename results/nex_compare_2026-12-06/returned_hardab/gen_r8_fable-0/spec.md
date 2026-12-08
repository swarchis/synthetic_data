# gen_spi_tgt: SPI target controller with FIFOs and APB interface

An SPI target (slave) controller. An external SPI controller drives `sck_i`, `cs_n_i` and `mosi_i`; the block drives `miso_o` and its output enable `miso_oe`. Nothing is clocked by SCK: the three inputs are sampled on PCLK through two-flop synchronizers, and the block reacts to the changes it sees. It supports the four SPI clock modes, words of 8, 16 or 32 bits, MSB-first or LSB-first order, a 4-entry transmit FIFO and a 4-entry receive FIFO, a transmit-arm bit that is captured when CS falls, a programmable underrun word, overflow, underrun and CS-abort flags, a CS-inactive timeout, and eight interrupt sources. Software controls it through an APB3 slave port.

The file contains these modules: `gen_spi_tgt` (top: APB registers and read mux), `gen_spi_tgt_sync` (two-flop synchronizer), `gen_spi_tgt_pins` (the three synchronizers and edge history), `gen_spi_tgt_fifo` (4-entry FIFO), `gen_spi_tgt_frame` (frame tracking, SCK edges, shifters), `gen_spi_tgt_idle` (CS-inactive timeout) and `gen_spi_tgt_irq` (flags and interrupt). Tests use only the top-level ports.

## Ports (gen_spi_tgt)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Every register changes on its rising edge. |
| PRESETn | in | 1 | Reset, active low, **asynchronous** (see "Reset"). |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | APB address. Only bits [11:2] are decoded. |
| PWDATA | in | 32 | APB write data. |
| PRDATA | out | 32 | APB read data, combinational (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt request, active high (a register, see "Interrupts"). |
| sck_i | in | 1 | SPI clock from the controller. |
| cs_n_i | in | 1 | SPI chip select from the controller, active low. |
| mosi_i | in | 1 | SPI data from the controller. |
| miso_o | out | 1 | SPI data to the controller. |
| miso_oe | out | 1 | Output enable for `miso_o` (1 = the block drives the line). |

`miso_o` and `miso_oe` are combinational functions of registers only, so they change just after rising edges of PCLK. There is no path from any input pin to an output within the same cycle, except from PSEL, PWRITE and PADDR to PRDATA.

**Operating condition.** SCK must be no faster than PCLK/8: `sck_i` stays at each level for at least 4 PCLK cycles. The rules in this document are per PCLK cycle and say what the block does for any input waveform.

## Conventions

- An **edge** is a rising edge of PCLK with PRESETn = 1. A **cycle** is the time from one edge to the next.
- A rule "at an edge where X: Y" tests X with the values that registers, flags, FIFO levels and synchronized inputs have **just before** that edge (during the cycle that the edge ends), and Y is in effect just after the edge. An APB write changes its register only at the write edge, so every other rule evaluated at that same edge still sees the old register value.
- **N** is the word size in bits of the current frame (8, 16 or 32).
- Register fields are written REGISTER.FIELD. "Set" means becomes 1, "clear" means becomes 0.

## Reset

While PRESETn = 0, every register in the block holds its reset value; this takes effect as soon as PRESETn falls, without a clock. Rising edges of PCLK while PRESETn = 0 do nothing (the synchronizers do not sample). The first rising edge with PRESETn = 1 is a normal edge.

Reset state: all registers as in the register map; both FIFOs empty; the synchronizers as in "Input synchronizers"; LASTTX = 0 (see "Transmit path"); IRQ = 0; `miso_o` = 0; `miso_oe` = 0; PREADY = 1. PRDATA follows its normal rule during reset, using the reset values.

## APB writes and reads

- PADDR[11:2] selects the register; PADDR[1:0] and PADDR[31:12] are ignored. The register at offset 0x04, for example, is selected by every address with PADDR[11:2] = 1.
- **Writes** happen at an edge where PSEL = 1, PENABLE = 1 and PWRITE = 1. Each read/write field of the selected register takes its PWDATA bits. Three writes act differently and are described with their registers: a write to TXDATA pushes into the TX FIFO, bits 8 and 9 of a write to FIFOCTL are flush commands, and a write to RIS clears flags. Writes to read-only registers, to reserved bits and to unmapped addresses do nothing.
- **Reads.** PRDATA is combinational: in any cycle with PSEL = 1 and PWRITE = 0 (PENABLE does not matter) it shows the current value of the register selected by PADDR[11:2]; in every other cycle it is 0x00000000. Reserved bits, write-only fields, the write-only register TXDATA and unmapped addresses read as 0.
- **Read side effect.** An edge where PSEL = 1, PENABLE = 1, PWRITE = 0 and PADDR[11:2] selects RXDATA pops the RX FIFO (see "FIFOs"). No other read has a side effect.
- PREADY is always 1 and there is no error response. The block does not check that an access cycle is preceded by a setup cycle: every edge that meets a condition above counts.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | CTRL | 6 | RW | 0x00000000 | Enables and operating controls. |
| 0x04 | CFG | 6 | RW | 0x00000000 | Frame configuration, used only at frame start. |
| 0x08 | STATUS | 30 | R | 0x00000504 | Live status. |
| 0x0C | TXDATA | 32 | W | (reads 0) | A write pushes PWDATA[31:0] into the TX FIFO. |
| 0x10 | RXDATA | 32 | R | 0x00000000 | Oldest RX FIFO entry; reading pops it. Reads 0 while the RX FIFO is empty. |
| 0x14 | UDRPAT | 32 | RW | 0xFFFFFFFF | Underrun pattern. |
| 0x18 | FIFOCTL | 10 | RW | 0x00000000 | FIFO thresholds and flush commands. |
| 0x1C | TMOCFG | 24 | RW | 0x00000000 | Timeout value and prescaler. |
| 0x20 | TMOCNT | 24 | R | 0x00000000 | Timeout counters. |
| 0x24 | FSTAT | 23 | R | 0x00000000 | Frame status: active configuration and counts. |
| 0x28 | IE | 8 | RW | 0x00000000 | Interrupt enable. |
| 0x2C | RIS | 8 | R / W1C | 0x00000001 | Raw interrupt status. |
| 0x30 | MIS | 8 | R | 0x00000000 | Masked interrupt status: RIS AND IE. |

Every other offset is unmapped. Width is the number of low bits the register occupies; all bits above it, and any bit inside it that the tables below do not list, are reserved (read 0, writes ignored).

**CTRL (0x00)**

| Bits | Name | Meaning |
|---|---|---|
| 0 | EN | Block enable (see "Frames"). |
| 1 | TXARM | Transmit arm. Captured at frame start. Hardware clears it at a frame start when ONESHOT = 1. |
| 2 | ONESHOT | 1: each frame start clears TXARM. |
| 3 | RXDIS | 1: completed received words are discarded (see "Receive path"). |
| 4 | TMOEN | CS-inactive timeout enable. |
| 5 | TMORX | 1: the timeout counts only while the RX FIFO is not empty. |

**CFG (0x04)**

| Bits | Name | Meaning |
|---|---|---|
| 0 | CPHA | Clock phase. |
| 1 | CPOL | Clock polarity: the idle level of SCK. CFG[1:0] is the SPI mode number 0 to 3. |
| 3:2 | WSIZE | Word size: 0 = 8 bits, 1 = 16 bits, 2 = 32 bits, 3 = 32 bits. |
| 4 | LSBF | 0: most significant bit first. 1: least significant bit first. |
| 5 | UDRREP | Underrun word: 0 = UDRPAT, 1 = LASTTX (the last word taken from the TX FIFO). |

CFG has no effect of its own. At every frame start it is copied into the *active configuration* (FSTAT bits 22:17), and the frame uses only the active configuration.

**STATUS (0x08)**, read only

| Bits | Name | Meaning |
|---|---|---|
| 0 | BUSY | A frame is in progress. |
| 1 | TMORUN | The CS-inactive timer is running. |
| 2 | CSS | Synchronized `cs_n_i`. |
| 3 | SCKS | Synchronized `sck_i`. |
| 4 | MOSIS | Synchronized `mosi_i`. |
| 8 | TXE | TX FIFO level is 0. |
| 9 | TXF | TX FIFO level is 4. |
| 10 | RXE | RX FIFO level is 0. |
| 11 | RXF | RX FIFO level is 4. |
| 14:12 | TXLVL | TX FIFO level, 0 to 4. |
| 18:16 | RXLVL | RX FIFO level, 0 to 4. |
| 29:24 | BITCNT | Number of bits sampled so far in the current word, 0 to N - 1. |

**FIFOCTL (0x18)**

| Bits | Name | Meaning |
|---|---|---|
| 2:0 | TXTH | TX threshold for RIS.TXLOW. Read/write. |
| 6:4 | RXTH | RX threshold for RIS.RXRDY. Read/write. |
| 8 | TXFLUSH | Write 1: empty the TX FIFO at the write edge. Not stored; reads 0. |
| 9 | RXFLUSH | Write 1: empty the RX FIFO at the write edge. Not stored; reads 0. |

One write to FIFOCTL updates both thresholds and performs the flushes its bits 8 and 9 ask for.

**TMOCFG (0x1C)**

| Bits | Name | Meaning |
|---|---|---|
| 15:0 | TMOVAL | Timeout value (see "CS-inactive timeout"). |
| 23:16 | PSC | Timeout prescaler. |

**TMOCNT (0x20)**, read only

| Bits | Name | Meaning |
|---|---|---|
| 15:0 | CNT | Timeout counter. |
| 23:16 | PCNT | Prescaler counter. |

**FSTAT (0x24)**, read only

| Bits | Name | Meaning |
|---|---|---|
| 7:0 | WCNT | Words completed in the current frame, or in the last one when no frame is in progress. |
| 13:8 | ABITS | BITCNT as it was when the last frame ended (0 if that frame ended on a word boundary). |
| 16 | ARMED | CTRL.TXARM as captured at the last frame start. |
| 17 | ACPHA | CFG.CPHA as captured at the last frame start. |
| 18 | ACPOL | CFG.CPOL as captured at the last frame start. |
| 20:19 | AWSIZE | CFG.WSIZE as captured at the last frame start. It gives N: 0 = 8, 1 = 16, 2 or 3 = 32. |
| 21 | ALSBF | CFG.LSBF as captured at the last frame start. |
| 22 | AUDRREP | CFG.UDRREP as captured at the last frame start. |

**RIS (0x2C), IE (0x28), MIS (0x30)**: see "Interrupts".

## Input synchronizers

Each of `cs_n_i`, `sck_i` and `mosi_i` passes through two registers in series. At every edge the first register takes the pin and the second register takes the first. The second register is the **synchronized** input: CSS, SCKS and MOSIS, readable in STATUS. A pin level sampled at edge t is therefore the synchronized value in the cycle that starts at edge t+1.

For CS and SCK the block also keeps the **previous** synchronized value: a register that takes CSS (or SCKS) at every edge. In a given cycle:

- **CSS fell** means CSS = 0 and previous CSS = 1;
- **SCKS changed** means SCKS differs from previous SCKS.

Each lasts one cycle per change. If a pin's new level is first sampled at edge t, the cycle in which "CSS fell" or "SCKS changed" is true is the one that ends at edge t+2, so every event defined below from these conditions takes place at edge t+2.

Reset values: the two synchronizer registers and the previous-value register are 1 for CS and 0 for SCK; the two synchronizer registers are 0 for MOSI. The synchronizers run at every edge, whatever CTRL.EN is.

## Frames

A frame is the time during which STATUS.BUSY = 1.

**Frame start** is an edge where CTRL.EN = 1 and CSS fell. At that edge:

1. BUSY sets.
2. The active configuration is captured: FSTAT.ARMED takes CTRL.TXARM, and ACPHA, ACPOL, AWSIZE, ALSBF, AUDRREP take the CFG fields. They keep these values until the next frame start.
3. STATUS.BITCNT and FSTAT.WCNT clear, and SCK edge numbering restarts (see "SCK edges and clock modes").
4. The transmitter loads its first word if CTRL.TXARM = 1 and CFG.CPHA = 0; otherwise its output bit becomes 0 (see "Transmit path").
5. RIS.FSTART sets.
6. If CTRL.ONESHOT = 1, CTRL.TXARM clears. If an APB write to CTRL lands on this same edge, the write wins and CTRL takes the written value. Either way the frame uses the ARMED value captured in step 2.
7. The CS-inactive timer stops (see "CS-inactive timeout").

**Frame end** is an edge where CTRL.EN = 1, BUSY = 1 and CSS = 1. At that edge:

1. BUSY clears.
2. FSTAT.ABITS takes the value of BITCNT, and BITCNT clears. The bits of an incomplete word are discarded.
3. RIS.FEND sets. RIS.CSABT also sets if BITCNT was not 0.
4. The CS-inactive timer starts if CTRL.TMOEN = 1.

**Disable.** At every edge where CTRL.EN = 0: BUSY clears, BITCNT clears, STATUS.TMORUN clears, and no frame start, frame end, SCK edge or timeout takes place at that edge (none of their effects happen). Nothing else changes: the active configuration, WCNT, ABITS, the FIFOs, LASTTX, RIS, IE and TMOCNT keep their values, and APB accesses (including TXDATA pushes, RXDATA pops and flushes) work as usual.

## SCK edges and clock modes

An **SCK edge** is an edge where CTRL.EN = 1, BUSY = 1, CSS = 0 and SCKS changed. (An SCKS change seen in the cycle that ends at the frame-start edge, or in the cycle that ends at the frame-end edge, is therefore not an SCK edge.)

SCK edges are numbered within a frame, starting at 0:

- **Edge 0** is the first SCK edge of the frame at which the new SCKS level differs from ACPOL (SCK leaves its idle level).
- An SCK edge that comes before edge 0 (its new SCKS level equals ACPOL) is discarded: it has no number and no effect.
- Every SCK edge after edge 0 takes the next number.

The clock mode says what each edge number does:

| CFG[1:0] (mode) | CPOL | CPHA | Edge 0 and every even edge | Every odd edge |
|---|---|---|---|---|
| 0 | 0 | 0 | SCKS goes 0 to 1: **sample edge** | SCKS goes 1 to 0: **drive edge** |
| 1 | 0 | 1 | SCKS goes 0 to 1: **drive edge** | SCKS goes 1 to 0: **sample edge** |
| 2 | 1 | 0 | SCKS goes 1 to 0: **sample edge** | SCKS goes 0 to 1: **drive edge** |
| 3 | 1 | 1 | SCKS goes 1 to 0: **drive edge** | SCKS goes 0 to 1: **sample edge** |

The mode used is the active one (ACPOL, ACPHA), not the current CFG.

## Receive path

Bits of a word are numbered in the order they travel: bit number 0 is the first. With ALSBF = 0, bit number k is word bit N - 1 - k; with ALSBF = 1, bit number k is word bit k.

At every sample edge (in armed and unarmed frames alike):

- the value of MOSIS just before the edge is taken as bit number BITCNT of the word being received. This is the level of `mosi_i` sampled at the same PCLK edge that first sampled the new SCK level;
- if BITCNT = N - 1 the word is complete: BITCNT clears and the completion steps below happen at this same edge. Otherwise BITCNT increments.

When a word completes:

1. FSTAT.WCNT increments (modulo 256), whatever happens to the word.
2. If CTRL.RXDIS = 1 the word is discarded and nothing else happens.
3. Otherwise, if RIS.RXOVF = 0 and the RX FIFO is not full, the word is pushed into the RX FIFO, zero-extended to 32 bits.
4. Otherwise, that is with RXDIS = 0 and (RIS.RXOVF = 1 or the RX FIFO is full), the word is discarded and RIS.RXOVF sets.

So once RIS.RXOVF is set, no received word is stored until software clears it.

## Transmit path

Only **armed** frames (FSTAT.ARMED = 1) transmit:

- `miso_oe` = BUSY AND ARMED;
- `miso_o` = BUSY AND ARMED AND (output bit).

The transmitter holds a **current word** of N bits, a mark saying whether that word is **FIFO-sourced**, and the **output bit**. Three things can happen to it. "Armed" below means FSTAT.ARMED = 1, except at a frame-start edge, where it means CTRL.TXARM = 1; in an unarmed frame none of them happens and the TX FIFO is not touched.

**Load.** A load happens at

- a frame-start edge where CTRL.TXARM = 1 and CFG.CPHA = 0, and
- every drive edge in an armed frame where BITCNT = 0.

The source of the word is chosen at that edge:

- if the TX FIFO is not empty and RIS.TXUDR = 0: the oldest TX FIFO entry. The entry **stays in the FIFO**, and the word is FIFO-sourced;
- otherwise the **underrun word**: UDRPAT if UDRREP = 0, LASTTX if UDRREP = 1. The word is not FIFO-sourced.

The current word becomes the low N bits of the source, and the output bit becomes bit number 0 of the current word. A load on a drive edge uses the active configuration (AWSIZE, ALSBF, AUDRREP). A load at frame start uses the configuration that is captured at that same edge (the CFG fields).

**Shift.** At every drive edge in an armed frame where BITCNT = k is not 0, the output bit becomes bit number k of the current word.

**Commit.** At every sample edge in an armed frame where BITCNT = 0 (the first sample edge of a word):

- if the current word is FIFO-sourced: the TX FIFO is popped (this removes whatever entry is oldest at that edge; if the FIFO is empty nothing is removed), and LASTTX takes the current word, zero-extended to 32 bits;
- if it is not FIFO-sourced: RIS.TXUDR sets, and LASTTX does not change.

At a frame-start edge without a load, the output bit becomes 0, and it stays 0 until the first load of the frame.

**LASTTX** is a 32-bit register with reset value 0. Only a commit changes it. It is not in the register map; it is visible only when it is transmitted as the underrun word.

So once RIS.TXUDR is set, every load takes the underrun word until software clears it.

## FIFOs

Each FIFO holds up to four 32-bit words, first in, first out, and has a level from 0 to 4. At every edge:

- a **push** is accepted if the level is below 4 just before the edge; otherwise it is ignored and its word is lost;
- a **pop** is accepted if the level is above 0 just before the edge; otherwise it is ignored;
- an accepted push adds 1 to the level and an accepted pop subtracts 1. When both are accepted at the same edge, the oldest word leaves, the new word joins behind the others, and the level does not change;
- a **flush** at the same edge overrides both: after the edge the FIFO is empty (level 0), and a word pushed at that edge is not stored.

| | TX FIFO | RX FIFO |
|---|---|---|
| Push | APB write to TXDATA (PWDATA[31:0]) | a received word that is stored ("Receive path", step 3) |
| Pop | commit of a FIFO-sourced word ("Transmit path") | APB read of RXDATA ("Read side effect") |
| Flush | APB write to FIFOCTL with PWDATA[8] = 1 | APB write to FIFOCTL with PWDATA[9] = 1 |

RXDATA reads as the oldest RX FIFO entry while the RX FIFO level is above 0, and as 0x00000000 while it is 0. A flush changes nothing but the FIFO's level and contents: the sticky RIS flags, LASTTX, and the transmitter's current word, FIFO-sourced mark and output bit keep their values.

## CS-inactive timeout

The timer has a run flag (STATUS.TMORUN), a 16-bit counter CNT and an 8-bit prescaler counter PCNT (both in TMOCNT). At every edge the **first** rule below whose condition holds is applied, and only that one:

1. CTRL.EN = 0 or CTRL.TMOEN = 0: TMORUN clears. CNT and PCNT keep their values.
2. Frame start: TMORUN clears. CNT and PCNT keep their values.
3. Frame end: TMORUN sets, PCNT takes TMOCFG.PSC and CNT takes TMOCFG.TMOVAL.
4. TMORUN = 1 and (CTRL.TMORX = 0 or the RX FIFO is not empty):
   - if PCNT is not 0, PCNT decrements;
   - if PCNT is 0 (a **tick**), PCNT takes TMOCFG.PSC, and: if CNT is not 0, CNT decrements; if CNT is 0, the timeout **fires**: RIS.TMO sets and TMORUN clears (CNT stays 0).
5. Otherwise nothing changes.

TMOVAL is used only by rule 3, and PSC only when PCNT is loaded.

## Interrupts

| RIS bit | Name | Kind | Condition |
|---|---|---|---|
| 0 | TXLOW | level | TXLVL <= FIFOCTL.TXTH |
| 1 | RXRDY | level | RXLVL > FIFOCTL.RXTH |
| 2 | RXOVF | sticky | a completed received word was discarded by step 4 of "Receive path" |
| 3 | TXUDR | sticky | a word that is not FIFO-sourced was committed ("Transmit path") |
| 4 | CSABT | sticky | a frame ended with BITCNT not 0 |
| 5 | TMO | sticky | the CS-inactive timeout fired |
| 6 | FEND | sticky | frame end |
| 7 | FSTART | sticky | frame start |

- **Level bits** (1:0) are combinational: in every cycle they show the comparison above with the current FIFO level and threshold (both are 3-bit unsigned values). Writes to them do nothing.
- **Sticky bits** (7:2): at every edge, a bit whose condition occurs at that edge sets; otherwise, a bit clears if that edge is an APB write to RIS with PWDATA = 1 in the same bit position; otherwise it keeps its value. A set and a clear at the same edge leave the bit set.
- RIS.RXOVF and RIS.TXUDR also act on the data paths while they are 1 (see "Receive path" and "Transmit path").
- MIS = RIS AND IE, bit by bit (combinational).
- **IRQ** is a register with reset value 0. At every edge it takes the OR of the eight MIS bits as they are just before that edge.

## Same-edge summary

All conditions use the values just before the edge (see "Conventions"). Where two rules act on the same thing at the same edge:

- APB write to CTRL and the ONESHOT clear of TXARM: the write wins.
- A sticky flag's set condition and a write of 1 to it: the flag ends up set.
- FIFO flush with a push or a pop: the flush wins.
- The timer rules are applied in the order listed, first match only.
- An edge where CTRL.EN = 0 has no frame start, frame end, SCK edge or timeout.
