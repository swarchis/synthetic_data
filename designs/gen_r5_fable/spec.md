# gen_i2s: serial audio port (I2S / TDM slave) with APB interface

A serial audio port that works as a clock slave: the bit clock `bclk_i` and the frame sync `fs_i` come from an external master. The port transmits on `sd_o` (with output enable `sd_oe`) and receives on `sd_i`. It supports the Philips I2S format (two slots, word-select style frame sync) and a TDM format (1 to 8 slots, frame starts at one edge of a frame-sync pulse), with programmable frame length, slot width, data width, data delay, frame-sync polarity and bit order. Each slot has a transmit enable and a receive enable. Transmit and receive words pass through two 8-entry FIFOs that cross between the bit-clock domain and the APB clock domain. The port detects transmit underrun (it then sends a programmable mute word and resumes slot-aligned), receive overrun, early, late and missing frame syncs, and a stopped bit clock, and it has FIFO flushes, a soft reset, FIFO level thresholds and 11 interrupt sources.

The file `gen_r5_fable.v` contains these modules: `gen_i2s` (top: APB registers, interrupts, soft reset), `gen_i2s_frame` (frame-sync tracking and slot sequencing), `gen_i2s_txpath`, `gen_i2s_rxpath`, `gen_i2s_maskreg` (slot masks in the bit-clock domain), `gen_i2s_txfifo`, `gen_i2s_rxfifo`, `gen_i2s_clkdet` (bit-clock-loss detector), and the crossing cells `gen_i2s_sync`, `gen_i2s_evsync`, `gen_i2s_hsk`, `gen_i2s_rstsync`. Tests use only the top-level ports.

## Ports (gen_i2s)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | APB clock. Registers, interrupts, FIFO levels and the clock-loss detector use its rising edges. |
| PRESETn | in | 1 | Reset, active low, asynchronous, for both clock domains (see "Reset"). |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [11:2] are decoded. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (combinational, see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt: OR of the masked interrupt status bits (combinational). |
| bclk_i | in | 1 | Bit clock from the external master. |
| fs_i | in | 1 | Frame sync from the external master, sampled on rising edges of `bclk_i`. |
| sd_i | in | 1 | Serial data in, sampled on rising edges of `bclk_i`. |
| sd_o | out | 1 | Serial data out. Changes only on falling edges of `bclk_i` (and when the bit-clock domain is reset). |
| sd_oe | out | 1 | Output enable for `sd_o` (1 = the port drives the line). Changes only on falling edges of `bclk_i` (and when the bit-clock domain is reset). When `sd_oe` = 0, `sd_o` = 0. |

There is no loopback inside the block: `sd_i` never depends on `sd_o`.

## Conventions

- "PCLK edge" means a rising edge of PCLK. "bclk edge" means a rising edge of `bclk_i`; falling edges are always called "falling bclk edge".
- Every rule of the form "at an edge, if X then Y" uses the values that registers had just before that edge; Y is in effect after the edge.
- "The n-th edge after an event" counts edges strictly later than the event.
- An APB write *happens at* the PCLK edge that ends its access cycle (PSEL = PENABLE = PWRITE = 1 at that edge). An APB read *happens at* the PCLK edge with PSEL = PENABLE = 1 and PWRITE = 0.
- Field values are unsigned. "FLEN", "SLOTW", "DW", "NSLOTS" always mean the real quantities (register field + 1).

## Clock requirements

- While `bclk_i` runs, each of its levels must last at least 2 PCLK periods (so its period is at least 4 PCLK periods). Behavior with a faster bit clock is unspecified.
- `bclk_i` may stop at either level for any length of time (see "Bit clock stop and clock-loss detection").
- No edge of `bclk_i` may coincide with a rising edge of PCLK, and `PRESETn` must not rise at the same time as a rising edge of PCLK or of `bclk_i`; otherwise the order of the two events is not defined by this document. (If a test bench changes `bclk_i` or `PRESETn` in reaction to a PCLK rising edge, in the same simulation time step but after the clock edge has been processed, the change counts as later than that PCLK edge: registers clocked by that PCLK edge used the old input value, and a bclk edge produced this way sees the PCLK-domain values from after the PCLK edge.)
- `fs_i` and `sd_i` must not change at the same time as a rising edge of `bclk_i`. A master normally changes them on falling edges.

## APB writes and reads

- **Address decoding.** PADDR[11:2] selects the register; PADDR[1:0] and PADDR[31:12] are ignored. So register offset 0x18 is also reached at 0x19, 0x1A, 0x1B, 0x1018, and so on.
- **Writes** happen as defined above and take PWDATA at that edge. Writes to read-only registers, to reserved bits and to unmapped addresses do nothing. There is no error response and PREADY is always 1.
- **Reads.** PRDATA is combinational: in every cycle (whatever PSEL, PENABLE and PWRITE are) it shows the current value of the register selected by PADDR[11:2]. Write-only registers (TXDATA, IC, SRST), reserved bits and unmapped addresses (offsets 0x044 to 0xFFC) read as 0.
- **Side effects.** Only one read has a side effect: an APB read of RXDATA removes the oldest entry of the RX FIFO at the PCLK edge at which the read happens (see "FIFOs and flush"). PRDATA itself never changes anything.

## Register map

| Offset | Name | Bits | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | CTRL | 3 | RW | 0x0000_0000 | Port enable, clock-loss detector enable, automatic soft reset. |
| 0x04 | FMT | 4 | RW, locked | 0x0000_0004 | Frame format. |
| 0x08 | FRAME | 27 | RW, locked | 0x010F_1F3F | Frame length, slot width, data width, number of slots. |
| 0x0C | TXMASK | 8 | RW, handshake | 0x0000_0003 | Transmit slot enables (requested value). |
| 0x10 | RXMASK | 8 | RW, handshake | 0x0000_0003 | Receive slot enables (requested value). |
| 0x14 | MUTE | 32 | RW | 0x0000_0000 | Word transmitted in place of FIFO data after an underrun. |
| 0x18 | TXDATA | 32 | W | reads 0 | Push one word into the TX FIFO. |
| 0x1C | RXDATA | 32 | R | 0x0000_0000 | Oldest RX FIFO word; an APB read pops it. |
| 0x20 | FIFOCTL | 18 | RW / W1 | 0x0000_0100 | FIFO thresholds and flush commands. |
| 0x24 | FIFOSTAT | 19 | R | 0x0000_2020 | FIFO levels and flags. |
| 0x28 | STATUS | 32 | R | 0x0303_0080 | State of the bit-clock domain and of the crossings. |
| 0x2C | CLKDET | 8 | RW | 0x0000_0020 | Clock-loss timeout. |
| 0x30 | IM | 11 | RW | 0x0000_0000 | Interrupt mask. |
| 0x34 | RIS | 11 | R | 0x0000_0000 | Raw interrupt status. |
| 0x38 | MIS | 11 | R | 0x0000_0000 | RIS AND IM. |
| 0x3C | IC | 11 | W | reads 0 | Interrupt clear (write 1 to clear). |
| 0x40 | SRST | 8 | W | reads 0 | Soft reset command. |

Reset values are the values after `PRESETn`. One PCLK edge after reset is released RIS bit 0 sets (see "Interrupts"), because the TX FIFO is empty. All bits not listed below are reserved: they read 0 and ignore writes.

**CTRL (0x00)**

| Bit | Name | Meaning |
|---|---|---|
| 0 | EN | Port enable. Crosses into the bit-clock domain, where it is called ACT (see "Enable"). Cleared by a soft reset. |
| 1 | CDEN | Clock-loss detector enable. Not changed by a soft reset. |
| 2 | AUTORST | 1: a clock-loss detection also starts a soft reset. Not changed by a soft reset. |

**FMT (0x04)** and **FRAME (0x08)** are *locked*: a write to either one is ignored unless CTRL.EN = 0 and STATUS.ACT = 0 just before the write edge. A soft reset does not change them. The bit-clock logic reads them (and MUTE) directly: the value a register holds at a bclk edge is the value used at that edge.

| FMT bit | Name | Meaning |
|---|---|---|
| 0 | TDM | 0: I2S format. 1: TDM format. |
| 1 | FSPOL | TDM only. 0: a frame starts where `fs_i` goes from 0 to 1. 1: where it goes from 1 to 0. |
| 2 | DELAY | TDM only. Data delay D in bit clocks between the frame start and the first data bit: 0 or 1. Reset value 1. |
| 3 | LSBF | TDM only. 0: most significant bit first. 1: least significant bit first. |

In I2S format FSPOL, DELAY and LSBF are stored and read back but have no effect: the frame-sync polarity, the one-bit delay and the MSB-first order of the I2S bus specification always apply.

| FRAME bits | Name | Meaning |
|---|---|---|
| 7:0 | FLEN - 1 | Frame length FLEN in bit clocks, 1 to 256. Reset: 64. |
| 12:8 | SLOTW - 1 | TDM slot width SLOTW in bit clocks, 1 to 32. Reset: 32. No effect in I2S format. |
| 20:16 | DW - 1 | Data width DW in bits, 1 to 32. Reset: 16. |
| 26:24 | NSLOTS - 1 | TDM number of slots NSLOTS, 1 to 8. Reset: 2. No effect in I2S format (always two slots). |

**TXMASK (0x0C), RXMASK (0x10).** Bit k is the enable of slot k (slot 0 is the first slot of a frame). A read returns the last accepted write (the *requested* mask). The masks actually in use are in the bit-clock domain and are shown in STATUS; see "Slot masks". A soft reset returns both registers to 0x03.

**MUTE (0x14).** 32 bits, read/write, not changed by a soft reset.

**TXDATA (0x18).** A write pushes PWDATA[31:0] into the TX FIFO (see "FIFOs and flush").

**RXDATA (0x1C).** Reads the oldest RX FIFO word, or 0 when FIFOSTAT.RXLVL = 0.

**FIFOCTL (0x20)**

| Bits | Name | Meaning |
|---|---|---|
| 3:0 | TXTHR | TX threshold: the TXLOW interrupt condition is TXLVL <= TXTHR. Reset 0. |
| 11:8 | RXTHR | RX threshold: the RXHIGH interrupt condition is RXLVL >= RXTHR. Reset 1. |
| 16 | TXFLUSH | Write 1: request a TX FIFO flush. Reads 0. |
| 17 | RXFLUSH | Write 1: flush the RX FIFO. Reads 0. |

Every write to FIFOCTL stores TXTHR and RXTHR, whatever bits 16 and 17 are. A soft reset does not change the thresholds.

**FIFOSTAT (0x24)**, read only

| Bits | Name | Meaning |
|---|---|---|
| 3:0 | TXLVL | Number of entries in the TX FIFO as seen from PCLK, 0 to 8. |
| 4 | TXFULL | TXLVL = 8. |
| 5 | TXEMPTY | TXLVL = 0. |
| 11:8 | RXLVL | Number of entries in the RX FIFO as seen from PCLK, 0 to 8. |
| 12 | RXFULL | RXLVL = 8. |
| 13 | RXEMPTY | RXLVL = 0. |
| 18:16 | RXSLOT | Slot number in which the oldest RX FIFO word (the one RXDATA shows) was received; 0 when RXLVL = 0. |

**STATUS (0x28)**, read only

| Bits | Name | Source | Meaning |
|---|---|---|---|
| 0 | ACT | bit-clock domain | The port enable as seen by the bit-clock logic. |
| 2:1 | SYNC | bit-clock domain | Frame-sync state: 0 SEARCH, 1 LOCKED, 2 LATE (3 never occurs). |
| 3 | HOLD | bit-clock domain | Transmitter is holding after an underrun. |
| 6:4 | HOLDSLOT | bit-clock domain | Slot of the last underrun. Keeps its value when HOLD clears. |
| 7 | BRST | bit-clock domain | 1: the bit-clock domain is held in reset. |
| 8 | TXMBUSY | PCLK | A TXMASK write is on its way to the bit-clock domain. |
| 9 | RXMBUSY | PCLK | A RXMASK write is on its way to the bit-clock domain. |
| 10 | TXMPEND | bit-clock domain | A new transmit mask waits for a frame boundary. |
| 11 | RXMPEND | bit-clock domain | A new receive mask waits for a frame boundary. |
| 12 | TXFLP | PCLK | A TX FIFO flush has been requested and has not been executed yet. |
| 13 | CLKLOST | PCLK | The clock-loss detector currently considers the bit clock lost. |
| 23:16 | TXMACT | bit-clock domain | Transmit mask in use. |
| 31:24 | RXMACT | bit-clock domain | Receive mask in use. |

Fields with source "bit-clock domain" are copies that lag the real value (see "Clock domains and crossings"); each bit crosses on its own. Fields with source "PCLK" are exact.

**CLKDET (0x2C).** Bits 7:0 TIMEOUT, read/write, reset 32, not changed by a soft reset.

**IM, RIS, MIS, IC (0x30 to 0x3C).** See "Interrupts".

**SRST (0x40).** A write with PWDATA[7:0] = 0xA5 starts a soft reset; any other value does nothing. PWDATA[31:8] is ignored.

## Clock domains and crossings

There are two clock domains.

- The **PCLK domain** holds all registers of the register map, the interrupt logic, the PCLK-side FIFO pointers and levels, the clock-loss detector and the soft-reset generator.
- The **bit-clock domain** holds the frame-sync sampler, the frame-sync state (SYNC) and frame position counter, the slot sequencing, the transmit and receive shift logic, the masks in use, the hold state (HOLD, HOLDSLOT) and the bit-clock-side FIFO pointers. All of it changes on rising edges of `bclk_i`, except the two output registers `sd_o` and `sd_oe`, which change on falling edges.

An *operating* bclk edge is a bclk edge at which the bit-clock domain is not held in reset (see "Reset"). Wherever this document counts bclk edges, only operating bclk edges count.

Every crossing is one of the following, and each has a fixed delay.

**Into the bit-clock domain (two-stage synchronizer).** If a PCLK-domain value changes at PCLK edge P, the bit-clock logic still works with the old value at the first and second bclk edges after P and works with the new value at the third bclk edge after P and at all later ones. This applies to:

| PCLK-domain event at P | Effect in the bit-clock domain |
|---|---|
| CTRL.EN changes | ACT takes the new value at the second bclk edge after P, so the rules of the third bclk edge are the first to be evaluated with the new ACT. |
| A word is pushed into the TX FIFO | The entry is *visible* to the transmitter at the third bclk edge after P and at later ones. |
| An RX FIFO entry is popped or flushed | The freed space is *visible* to the receiver at the third bclk edge after P and at later ones. |
| A TXMASK or RXMASK write is accepted | The mask is *captured* at the third bclk edge after P (see "Slot masks"). |
| A TX flush request is accepted | The flush is *executed* at the third bclk edge after P (see "FIFOs and flush"). |

FMT, FRAME and MUTE do not go through a synchronizer: the bit-clock logic uses the value they hold at each bclk edge.

**Out of the bit-clock domain.** If something happens in the bit-clock domain at bclk edge B (only operating edges change anything there):

| Bit-clock-domain event at B | Effect in the PCLK domain |
|---|---|
| A STATUS field with source "bit-clock domain" changes | PRDATA shows the new value from the second PCLK edge after B on. |
| A TX FIFO entry is popped, or entries are discarded by a flush | FIFOSTAT.TXLVL decreases at the second PCLK edge after B. |
| A received word is stored in the RX FIFO | FIFOSTAT.RXLVL increases at the second PCLK edge after B; from that edge on the word can be read. |
| An event: transmit underrun, receive overrun, FSEARLY, FSLATE, FSMISS, SOF | The matching RIS bit sets at the third PCLK edge after B. |
| A mask is captured, or a TX flush is executed | STATUS.TXMBUSY / RXMBUSY / TXFLP clears at the second PCLK edge after B. |

"The second PCLK edge after B" is the second rising edge of PCLK strictly later than B. The level interrupts TXLOW and RXHIGH are evaluated from FIFOSTAT at every PCLK edge (see "Interrupts"), so they follow a level change one PCLK edge later.

Two events of the same kind are never closer than one bit-clock period, so with the clock requirement above no event is lost in a crossing.

**Reset of the bit-clock domain** is the only asynchronous crossing; see the next section.

## Reset

**PRESETn = 0** resets both domains asynchronously, at once and without any clock: every register of the register map takes its reset value, both FIFOs are empty, `IRQ` = 0, `sd_o` = 0, `sd_oe` = 0. The bit-clock domain reset values are: ACT = 0, SYNC = SEARCH, frame position counter 0, previous `fs_i` sample 0, HOLD = 0, HOLDSLOT = 0, masks in use 0x03 (transmit and receive), no mask pending, no flush in progress, no word in transmission or reception. The clock-loss detector's reset state is given in its own section.

**Release.** The PCLK domain leaves reset when `PRESETn` rises. The bit-clock domain is held in reset longer: it is still in reset at the first and second bclk edges after the release, and the third bclk edge after the release is its first operating edge. Falling bclk edges before the second bclk edge after the release do nothing; later falling edges update `sd_o` and `sd_oe` normally. If `bclk_i` is stopped, the bit-clock domain stays in reset until the clock has produced those edges.

The same applies after a soft reset (see "Soft reset"), which asserts the bit-clock domain reset asynchronously and releases it in the same synchronized way.

STATUS.BRST shows this: it reads 1 from reset; its bit-clock-side source becomes 0 at the second bclk edge after the release, and STATUS.BRST reads 0 from the second PCLK edge after that bclk edge on.

While the bit-clock domain is held in reset it does nothing at all: it does not sample `fs_i`, and it does not see EN, mask writes, flush requests or FIFO pushes. These are levels or pointers that stay as written, so they cross after the release, with the usual delay counted in operating bclk edges.

## Enable

ACT is the bit-clock domain's copy of CTRL.EN (crossing delay above). At every operating bclk edge with ACT = 0:

- SYNC becomes SEARCH and the frame position counter becomes 0;
- nothing is transmitted: the transmitter prepares "not driven" (see "Transmit path"), so `sd_oe` and `sd_o` are 0 from the next falling bclk edge on;
- nothing is received, and a word in reception is discarded;
- HOLD becomes 0 (HOLDSLOT keeps its value);
- a pending mask comes into use (see "Slot masks").

The FIFOs are not touched by EN: their contents stay, and pushes, pops and flushes work as usual.

## Frame-sync tracking

**Sampling.** At every operating bclk edge the port samples `fs_i` and keeps the sample as the *previous sample* for the next operating bclk edge. This runs whatever ACT is. After a reset of the bit-clock domain the previous sample is 0.

At a bclk edge, with "now" the value sampled at this edge:

| Format | *Start edge* | *Second-slot edge* |
|---|---|---|
| I2S | now = 0 and previous sample = 1 (word select goes low: left channel, slot 0) | now = 1 and previous sample = 0 (word select goes high: right channel, slot 1) |
| TDM, FSPOL = 0 | now = 1 and previous sample = 0 | does not exist |
| TDM, FSPOL = 1 | now = 0 and previous sample = 1 | does not exist |

In TDM the other edge of the frame-sync pulse is ignored, so the pulse may have any width from 1 to FLEN - 1 bit clocks (a one-bit pulse, a slot-wide pulse and a 50 % level all work).

**State.** The tracker has the state SYNC (SEARCH, LOCKED or LATE) and a 9-bit position counter POS, which is not readable. At every operating bclk edge exactly one of these rules applies:

1. ACT = 0: SYNC becomes SEARCH, POS becomes 0. No event.
2. ACT = 1 and the edge is a start edge: the start edge is *accepted*. Event **SOF**. If SYNC = LOCKED and POS = FLEN the start is *on time*. If SYNC = LOCKED and POS is not FLEN the start is *early*: event **FSEARLY** (in addition to SOF). If SYNC is SEARCH or LATE the start is a *re-lock* (no further event). In all three cases SYNC becomes LOCKED and POS becomes 1.
3. ACT = 1, not a start edge, SYNC = LOCKED: if POS = FLEN this is the *late edge*: event **FSLATE**, SYNC becomes LATE, POS becomes 1. Otherwise POS increments.
4. ACT = 1, not a start edge, SYNC = LATE: if POS = FLEN: event **FSMISS**, SYNC becomes SEARCH, POS becomes 0. Otherwise POS increments.
5. ACT = 1, not a start edge, SYNC = SEARCH: nothing changes.

So a frame sync is on time when its start edge is sampled exactly FLEN bclk edges after the previous accepted start edge.

**Frame index.** An accepted start edge begins a *frame* and has *index 0* in it. A later bclk edge at which ACT = 1 and SYNC = LOCKED and which is not an accepted start edge belongs to the same frame and has index POS (1 to FLEN). The frame ends at the next accepted start edge, at its late edge (index FLEN without a start edge), or at an edge with ACT = 0, which has no frame index. An on-time or early start edge is at once the last edge of the old frame (index POS in it) and index 0 of the new one.

## Frame format and slots

A data bit is *due* at the bclk edge at which the receiving side samples it. The transmitter of that bit puts it on the line at the falling bclk edge before its due edge. Slots are numbered from 0, in the order they appear in a frame; *slot bit* j is the j-th bit of a slot on the wire, counted from 0.

The **effective data width** E is DW in I2S format and the smaller of DW and SLOTW in TDM format. A slot carries one word in its slot bits 0 to E - 1; the remaining slot bits are padding.

**TDM format.** The data bits of a frame are numbered n = 0, 1, 2, ... Data bit n is slot bit (n mod SLOTW) of slot (n div SLOTW). With D = FMT.DELAY, data bit n is due at the bclk edge with frame index n + D: with D = 1 the first data bit is due one bclk edge after the start edge, with D = 0 it is due at the start edge itself. A frame has the data bits 0 to min(NSLOTS x SLOTW, FLEN) - 1: slots beyond NSLOTS do not exist, and when the slots need more bit clocks than FLEN, the bits from number FLEN on do not exist (the last slot that starts is cut short, later slots are absent). When NSLOTS x SLOTW is smaller than FLEN the rest of the frame is idle.

**I2S format.** There are two slots and the delay is always one bit clock. Slot 0 (left) begins at the accepted start edge. Slot 1 (right) begins at an *accepted second-slot edge*: a second-slot edge at a bclk edge that has a frame index and is not the late edge. Slot bit j of a slot is due at the (j + 1)-th bclk edge after the edge that begins the slot. A slot lasts until the next slot begins or the frame ends, so its last due edge is the edge that begins the next slot (for slot 1: the on-time start edge of the next frame) or the late edge; it is not limited to SLOTW or to 32 bits. The two slots need not have the same length. A frame in which no second-slot edge is accepted has only slot 0.

In both formats an early start edge cuts the old frame: what happens to the bit due at that edge is stated in the transmit and receive sections.

## Transmit path

**Preparation and output.** At every operating bclk edge the transmitter *prepares* a pair (oe, d). At every falling bclk edge at which the bit-clock domain is not held in reset, `sd_oe` takes oe and `sd_o` takes d as prepared at the preceding bclk edge. So a data bit that is due at the edge with frame index i is prepared at the edge with index i - 1 and is on `sd_o` from the falling edge between the two until the next falling edge.

**Which bit an edge prepares.**

- *TDM, DELAY = 1.* An accepted start edge (on time, early or re-lock) prepares data bit 0 of the frame it begins. An edge with frame index i that is neither an accepted start edge nor the late edge prepares data bit i, if that bit exists. Every other edge prepares nothing.
- *TDM, DELAY = 0.* Data bit 0 has to be on the pin before its start edge is seen, so it is prepared from the position counter. An edge with ACT = 1, SYNC = LOCKED and POS = FLEN - 1 that is not a start edge is a *predicted boundary*: it prepares data bit 0 of the next frame. A frame is a *transmitting frame* only if its start edge is on time; an on-time start edge prepares data bit 1 of the frame it begins, if that bit exists. In a transmitting frame, an edge with frame index i that is not a start edge, not the late edge and not a predicted boundary prepares data bit i + 1, if that bit exists. A start edge that is not on time (early or re-lock) prepares nothing, and no edge of the frame it begins prepares a bit of that frame. Every other edge prepares nothing.
- *I2S.* An accepted start edge prepares slot bit 0 of slot 0. An accepted second-slot edge prepares slot bit 0 of slot 1. Any other edge that has a frame index and is not a start edge and not the late edge prepares the next slot bit of the current slot (slot bit j + 1 if the edge before it prepared slot bit j). Every other edge prepares nothing.

With DELAY = 1 and in I2S every frame transmits.

**What is prepared.**

- An edge that prepares nothing prepares (0, 0).
- The edge that prepares slot bit 0 of slot k is the *load edge* of slot k. The bit k of the transmit mask that applies at this edge (see "Slot masks") decides. If it is 0 the slot is *disabled*: (0, 0) is prepared for this and for every later bit of the slot, and nothing else happens. If it is 1 the slot is *enabled*: a word W is selected as described below and (1, s0) is prepared.
- An edge that prepares slot bit j >= 1 of an enabled slot prepares (1, sj).
- The serial bits of W are: for j < E, sj = W[E - 1 - j] when the order is MSB first and sj = W[j] when it is LSB first (TDM with LSBF = 1); for j >= E, sj = 0. Bits E and up of W are never sent.

So an enabled TDM slot is driven for all its slot bits, data first and then zeros; an enabled I2S slot is driven, with zeros after the last data bit, until the next slot is loaded or an edge prepares nothing. Outside enabled slots the line is not driven.

**Word selection** at the load edge of an enabled slot k. HOLD and HOLDSLOT are the values just before the edge, except that a transmit mask that comes into use at this same edge clears HOLD first (see "Slot masks").

1. If HOLD = 1 and k is not HOLDSLOT: W = MUTE. No FIFO entry is taken, there is no event, HOLD stays.
2. Otherwise, if the TX FIFO has an entry that is visible at this edge and no TX flush is executed at this edge: W = the oldest entry, which is popped at this edge, and HOLD becomes 0.
3. Otherwise: W = MUTE, event **TXUNDER**, HOLD becomes 1 and HOLDSLOT becomes k.

MUTE is the register value at the load edge. A disabled slot, and an edge that prepares nothing, never take a FIFO entry and never cause TXUNDER. A popped entry leaves the FIFO at its load edge, whatever happens to the slot afterwards.

Besides rule 2, HOLD becomes 0 at every operating bclk edge with ACT = 0 and when a new transmit mask comes into use. A TX flush changes neither HOLD nor HOLDSLOT.

## Receive path

**Which bit is due at an edge.**

- *TDM, DELAY = 1.* At an edge with frame index i >= 1, data bit i - 1 is due if it exists. This includes the on-time start edge of the next frame and the late edge (both have index FLEN). It excludes an early start edge: no bit is due there. No bit is due at a re-lock start edge.
- *TDM, DELAY = 0.* At every accepted start edge (on time, early or re-lock), data bit 0 of the frame it begins is due. At an edge with frame index i that is not a start edge and not the late edge, data bit i is due if it exists. No bit is due at the late edge.
- *I2S.* At an edge with frame index i >= 1 the next slot bit of the current slot is due, as defined in "Frame format and slots" (an accepted second-slot edge still carries a bit of slot 0, an on-time start edge and the late edge still carry a bit of the last slot). An early start edge is excluded: no bit is due there. No bit is due at a re-lock start edge.

At all other edges (ACT = 0, SYNC not LOCKED) no bit is due.

**Word assembly.**

- At the due edge of slot bit 0 of slot k, bit k of the receive mask that applies at this edge (see "Slot masks") decides. If it is 0 the slot is not received. If it is 1 a new word R = 0 is started.
- At the due edge of slot bit j of a slot that is being received, with j < E, the value of `sd_i` at this edge is stored in R[E - 1 - j] when the order is MSB first, or in R[j] when it is LSB first (TDM with LSBF = 1).
- The word is *committed* at the due edge of slot bit E - 1 (its last data bit), not at the next frame-sync change: the pair (k, R) is handed to the RX FIFO at that edge (see "FIFOs and flush"). The slot bits after it are ignored.
- I2S only: if the `fs_i` value sampled at the due edge of slot bit j differs from the previous sample (the slot ends at this edge), the slot is being received and j < E - 1, the word is committed at this edge as it is: it contains the bits sampled so far, including the one of this edge, and the bits it never received (the low ones) are 0. An early start edge is not a due edge, so this does not apply there.
- A word that is being received continues only if, at the next operating bclk edge, the next slot bit of the same slot is due. Otherwise it is discarded without any event.

R is 32 bits wide; its bits E and up are always 0 (the received sample is not sign-extended).

## Slot masks

TXMASK and RXMASK work in the same way and independently of each other; each has its own BUSY bit (STATUS.TXMBUSY, RXMBUSY), PEND bit (TXMPEND, RXMPEND) and *mask in use* (TXMACT, RXMACT). Bits of slots that do not exist in the current format are stored and have no effect.

- **Write.** A write to the mask register at PCLK edge P is *accepted* if its BUSY bit is 0 just before P (and P is not the second edge of a soft reset, see "Soft reset"). An accepted write stores PWDATA[7:0] in the register and sets BUSY at P. A write that is not accepted changes nothing.
- **Capture.** At the third bclk edge after P (call it C) the bit-clock domain copies the register into its *pending mask* and sets PEND. BUSY clears at the second PCLK edge after C.
- **Activation.** At an operating bclk edge that is a *boundary edge* and at which PEND = 1 (just before the edge, so the earliest is the bclk edge after C), the pending mask becomes the mask in use and PEND becomes 0. If a capture happens at that same edge, the old pending mask comes into use, the newly captured one becomes pending and PEND stays 1.
- **Boundary edges** are: (a) every operating bclk edge with ACT = 0; (b) in I2S and in TDM with DELAY = 1, every accepted start edge; (c) in TDM with DELAY = 0, every predicted boundary and every accepted start edge that is not on time.
- **Which value a slot uses.** A transmit slot uses the transmit mask in use just before its load edge, with one exception: when slot 0 is loaded at a boundary edge and TXMPEND = 1 just before that edge, it uses the pending mask (the one that comes into use at that edge). A receive slot uses the receive mask in use just before the due edge of its slot bit 0, with one exception: in TDM with DELAY = 0, when a frame begins with a start edge that is not on time and RXMPEND = 1 just before that edge, slot 0 of that frame (whose slot bit 0 is due at that very edge) uses the pending mask.
- **Hold.** When a transmit mask comes into use at a boundary edge of kind (b) or (c), HOLD becomes 0 at that edge; a slot 0 loaded at the same edge is selected with HOLD = 0.

After `PRESETn` and after a soft reset the registers, the pending masks and the masks in use are all 0x03.

## FIFOs and flush

Both FIFOs hold 8 entries. Each has one side in each clock domain, and each side learns about the other side's activity with the crossing delays of "Clock domains and crossings". FIFOSTAT shows the PCLK side's view.

**TX FIFO** (entries of 32 bits; pushed from APB, popped by the transmitter).

- *Push.* A write to TXDATA at PCLK edge P, with TXLVL < 8 just before P, stores PWDATA and increments TXLVL at P. With TXLVL = 8 the word is dropped and the event **TXOVF** occurs at P.
- *Visibility.* The pushed entry is visible to the transmitter at the third bclk edge after P and at later ones. Entries are taken in the order they were pushed.
- *Pop.* The transmitter pops the oldest entry at a load edge B (word selection rule 2). TXLVL decrements at the second PCLK edge after B.
- A push and the arrival of a pop at the same PCLK edge both take effect (TXLVL is unchanged). Whether the push is accepted is decided with TXLVL just before the edge.
- *Flush.* A write to FIFOCTL with bit 16 = 1 at PCLK edge P is accepted if STATUS.TXFLP = 0 just before P (and P is not the second edge of a soft reset); it sets TXFLP at P. If TXFLP = 1 the request is ignored (the thresholds are still written). The flush is *executed* at the third bclk edge after P, call it X: every entry that is visible to the transmitter at X is discarded at X; entries pushed too late to be visible at X stay in the FIFO. A slot load at X gets no FIFO word (word selection rule 2 excludes this edge). TXLVL decreases by the number of discarded entries at the second PCLK edge after X, and TXFLP clears at that same PCLK edge. The flush works whatever ACT is.

**RX FIFO** (entries of 35 bits: slot number and 32-bit word; written by the receiver, popped from APB).

- *Store.* When the receiver commits a word at bclk edge B, the word is stored if the receiver sees fewer than 8 entries; RXLVL increments at the second PCLK edge after B, and from that edge on the word can be read. If the receiver sees 8 entries the word is dropped and the event **RXOVER** occurs at B.
- *What the receiver sees.* An entry counts for the receiver from the edge that stores it until the space it frees becomes visible: at the third bclk edge after the PCLK edge at which it was popped or flushed, and at later ones, it no longer counts.
- *Read and pop.* RXDATA shows the 32-bit word of the oldest entry and FIFOSTAT.RXSLOT its slot number; both are 0 when RXLVL = 0. An APB read of RXDATA at PCLK edge P, with RXLVL > 0 just before P, removes the oldest entry and decrements RXLVL at P. With RXLVL = 0 nothing is removed and the event **RXUDF** occurs at P.
- A pop and the arrival of a stored word at the same PCLK edge both take effect (RXLVL is unchanged).
- *Flush.* A write to FIFOCTL with bit 17 = 1 at PCLK edge P removes, at P, every entry that was counted in RXLVL just before P. An entry that arrives at P itself (its second PCLK edge after the storing bclk edge is P) is kept. The freed space becomes visible to the receiver as for pops. The flush needs no bit clock and works whatever ACT is.

Words are stored in the order they are committed. A word is stored with the slot number of the slot it was received in.

## Bit clock stop and clock-loss detection

**While `bclk_i` is stopped** (at either level) there are no bclk edges, so:

- The whole bit-clock domain keeps its state. `sd_o` and `sd_oe` keep their last values: a slot that was being driven stays driven. ACT, SYNC, HOLD, HOLDSLOT, the masks in use and the PEND bits do not change.
- Nothing crosses into the bit-clock domain: a change of CTRL.EN does not reach ACT, a mask write stays BUSY (and further writes to that mask are ignored), a TX flush request stays pending (TXFLP = 1), pushed TX words do not become visible and freed RX space is not seen. All of this is processed, with the usual edge counts, when edges return.
- No bit-clock event can occur: SOF, FSEARLY, FSLATE, FSMISS, TXUNDER and RXOVER are produced only at bclk edges. In particular a late or missing frame sync is counted in bclk edges, not in time, and is not reported while the clock is stopped.
- Transmission and reception are frozen in the middle of whatever they were doing and continue at the next bclk edge according to their rules.
- Events and changes that happened at bclk edges before the stop finish their crossing into the PCLK domain normally, because that needs only PCLK.
- FMT and FRAME stay locked for as long as STATUS.ACT reads 1.

Only the clock-loss detector, which runs on PCLK, notices the stop. The state stranded in the bit-clock domain is recovered either by the clock returning or by a soft reset.

**Clock-loss detector.** At every PCLK edge the detector samples `bclk_i`. At a PCLK edge, *activity* means: the sample taken two PCLK edges before this one differs from the sample taken three PCLK edges before this one. (Samples that would have been taken before the end of `PRESETn` count as 0.) The sampling never stops and is not affected by CDEN or by a soft reset.

The detector has an 8-bit counter CNT and the flag LOST, shown as STATUS.CLKLOST; both are 0 after `PRESETn`. At every PCLK edge the first matching rule applies:

1. CTRL.CDEN = 0: CNT becomes 0 and LOST becomes 0.
2. Activity: CNT becomes 0 and LOST becomes 0.
3. LOST = 0 and CNT = CLKDET.TIMEOUT: LOST becomes 1 and the event **CLKLOST** occurs at this edge. If CTRL.AUTORST = 1 a soft reset starts at this edge.
4. LOST = 0: CNT increments.
5. Otherwise nothing changes.

The detector only reports. Without AUTORST it changes nothing else in the port.

## Soft reset

A soft reset *starts* at a PCLK edge P0 at which SRST is written with PWDATA[7:0] = 0xA5, or at which the clock-loss detector reports CLKLOST with CTRL.AUTORST = 1. Let P1 be the next PCLK edge.

- **Bit-clock domain, asserted asynchronously.** Immediately after P0, without any bclk edge, the bit-clock domain takes the reset values listed in "Reset" (in particular `sd_o` = 0 and `sd_oe` = 0, ACT = 0, SYNC = SEARCH, HOLD = 0, HOLDSLOT = 0, masks in use 0x03) and is held in reset. Its side of both FIFOs is emptied.
- **PCLK domain, at P1.** CTRL.EN becomes 0. TXMASK and RXMASK become 0x03. Both FIFOs are empty: TXLVL = RXLVL = 0. TXMBUSY, RXMBUSY and TXFLP become 0 (a mask write or flush request that was still on its way is cancelled). The STATUS fields with source "bit-clock domain" take their reset values (ACT 0, SYNC 0, HOLD 0, HOLDSLOT 0, BRST 1, TXMPEND 0, RXMPEND 0, TXMACT 0x03, RXMACT 0x03). A bit-clock event that has not set its RIS bit by P1 is dropped; an event whose third PCLK edge is P1 still sets its bit at P1. None of these PCLK-side effects happens at P0: in the cycle between P0 and P1 the registers (and PRDATA) are not yet affected by the soft reset, although the bit-clock domain already is.
- **Release, synchronized.** The reset of the bit-clock domain is released at P1. As after `PRESETn`, the domain is still in reset at the first and second bclk edges after P1, and the third bclk edge after P1 is its first operating edge. If `bclk_i` is stopped, the domain stays in reset (STATUS.BRST = 1, outputs 0) until the clock produces these edges.
- **Not changed** by a soft reset: FMT, FRAME, MUTE, the thresholds in FIFOCTL, CLKDET, IM, RIS (its bits keep their values and keep following their set conditions), CTRL.CDEN, CTRL.AUTORST and the clock-loss detector (samples, CNT, LOST).
- **APB access at P1.** A legal APB master cannot have an access at P1 when the reset was started by its own SRST write, but it can when the reset was started by the clock-loss detector. At P1: a CTRL write stores CDEN and AUTORST while EN becomes 0; writes to TXMASK and RXMASK are not accepted; a TXDATA write stores nothing (TXOVF occurs if TXLVL was 8 just before P1); a FIFOCTL write stores the thresholds and its flush bits are ignored; an RXDATA read removes nothing (RXUDF occurs if RXLVL was 0 just before P1). All other accesses work as usual.
- If a soft reset starts at P1 as well, everything above repeats with P1 in the place of P0; the bit-clock domain stays in reset throughout.

## Interrupts

RIS has 11 bits. Each bit has a *set condition*:

| Bit | Name | Set at a PCLK edge when |
|---|---|---|
| 0 | TXLOW | TXLVL <= FIFOCTL.TXTHR just before the edge (a level) |
| 1 | RXHIGH | RXLVL >= FIFOCTL.RXTHR just before the edge (a level) |
| 2 | TXUNDER | it is the third PCLK edge after a bclk edge with a TXUNDER event |
| 3 | RXOVER | it is the third PCLK edge after a bclk edge with an RXOVER event |
| 4 | TXOVF | a TXOVF event occurs at this edge (TXDATA written with TXLVL = 8) |
| 5 | RXUDF | an RXUDF event occurs at this edge (RXDATA read with RXLVL = 0) |
| 6 | FSEARLY | it is the third PCLK edge after a bclk edge with an FSEARLY event |
| 7 | FSLATE | it is the third PCLK edge after a bclk edge with an FSLATE event |
| 8 | FSMISS | it is the third PCLK edge after a bclk edge with an FSMISS event |
| 9 | SOF | it is the third PCLK edge after a bclk edge with an SOF event (an accepted start edge) |
| 10 | CLKLOST | the clock-loss detector sets LOST at this edge |

At every PCLK edge, RIS becomes (RIS AND NOT clear) OR set, where *set* has a 1 for every bit whose set condition holds at this edge, and *clear* is PWDATA[10:0] if IC is written at this edge and 0 otherwise. So bits are sticky, a write of 1 to an IC bit clears the RIS bit, and setting wins when both happen at the same edge: a bit whose level condition still holds stays set. RIS is reset only by `PRESETn`.

IM is a plain read/write register. MIS = RIS AND IM. `IRQ` is the OR of the 11 MIS bits, combinational.

## Limits and special cases

These follow from the rules above; they are listed so that none is left open.

- **TX FIFO empty at a load:** word selection rule 3 (mute, TXUNDER, hold). **TX FIFO full at a push:** the word is dropped, TXOVF.
- **RX FIFO full at a commit:** the word is dropped, RXOVER; the entries already stored are kept. **RX FIFO empty at a read:** RXDATA reads 0, nothing is popped, RXUDF.
- **DW equal to SLOTW:** no padding bits. **DW larger than SLOTW (TDM):** E = SLOTW; only the low SLOTW bits of a word are sent, and received words have SLOTW bits.
- **I2S slot shorter than DW:** the transmitter sends the first bits of the word (the high ones) until the slot ends; the receiver commits the truncated word as described in "Receive path". **I2S slot longer than DW:** zeros are sent after the last data bit and the receiver ignores the extra bits.
- **One enabled slot / all slots disabled:** a disabled slot is never driven, takes no TX FIFO word, causes no TXUNDER, and stores no RX word. With TXMACT = 0 `sd_oe` stays 0 and the TX FIFO is never popped. Frame-sync tracking and its events do not depend on the masks.
- **Frame shorter than its slots (NSLOTS x SLOTW > FLEN, TDM):** only data bits 0 to FLEN - 1 exist. A slot that is cut by the end of the frame is transmitted up to the cut; its received word is committed only if its data bit E - 1 was sampled before the cut.
- **FLEN = 1** and other degenerate values are legal register contents; the rules above apply as written.

