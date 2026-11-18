# gen_i2s: I2S / TDM serial audio port (clock slave) with APB interface

A serial audio port that works as a clock slave: an external master drives the bit clock `bclk_i` and the frame sync `fs_i`. The port transmits on `sd_o` (with output enable `sd_oe`) and receives on `sd_i`, either in I2S format (two channels, word-select frame sync) or in a TDM format (1 to 8 slots, programmable frame length, slot width, data width, data delay, frame-sync polarity and shape, and bit order). Software writes transmit words into an 8-entry TX FIFO and reads received words from an 8-entry RX FIFO through an APB3 slave port. Both FIFOs cross between the APB clock `PCLK` and the bit clock. The port qualifies the frame sync before it transfers data, checks it for early, late and missing frame syncs, recovers from transmit underrun and receive overrun at the slot where they began, detects a stopped bit clock using `PCLK`, and raises interrupts.

The file `gen_r5_opus.v` contains these modules: `gen_i2s` (top: APB registers, interrupts, clock-loss detector, PCLK side of every crossing), `gen_i2s_engine` (bit-clock logic), `gen_i2s_afifo` (dual-clock FIFO), `gen_i2s_rstsync` (reset bridge into the bit-clock domain) and `gen_i2s_sync` (two-register synchronizer). Tests use only the top-level ports of `gen_i2s`.

## Ports

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | APB clock. Registers, the PCLK side of both FIFOs, interrupts and the clock-loss detector change on its rising edges. |
| PRESETn | in | 1 | Reset, active low, asynchronous, for both clock domains (see "Reset"). |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [11:2] are decoded (see "APB writes and reads"). |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt: OR of the MIS bits. |
| bclk_i | in | 1 | Bit clock from the external master. |
| fs_i | in | 1 | Frame sync from the external master (in I2S format: the word select WS). Sampled at rising edges of `bclk_i`. |
| sd_i | in | 1 | Serial data in. Sampled at rising edges of `bclk_i`. |
| sd_o | out | 1 | Serial data out. Changes only at falling edges of `bclk_i`, except that it becomes 0 at once when the bit-clock logic is reset (see "Reset", "Soft reset", "Clock-loss detection"). |
| sd_oe | out | 1 | Output enable for `sd_o` (1 = the port drives the data line). Same timing as `sd_o`. |

## Timing conventions

- `PCLK` has period T. The bit clock must stay high for at least 2T and low for at least 2T in every period, and no edge of `bclk_i` may occur at the same instant as a rising edge of `PCLK`. `fs_i` and `sd_i` must be stable at every rising edge of `bclk_i` (an I2S or TDM master changes them at falling edges). Behavior outside these conditions is unspecified. The bit clock may stop (at either level) for any time and restart. A `bclk_i` change applied in the same simulation time step as a PCLK rising edge but after that edge's register updates (for example, written by a test right after it awaits the PCLK edge) counts as an edge later than that PCLK edge.
- "The k-th rising edge of `bclk_i` after" a PCLK rising edge P counts the rising edges of `bclk_i` that occur later than P: the first one is k = 1. "The k-th PCLK rising edge after" a `bclk_i` edge E is defined the same way. "Before an edge" and "after an edge" refer to register values just before and just after that edge. A value "readable from" PCLK rising edge Q is seen by a read in the cycle that starts at Q and later.
- A **two-register synchronizer** clocked by `bclk_i` presents, to the logic evaluated at rising edge Bk of `bclk_i`, the value its input had at rising edge B(k-2). A value written at PCLK rising edge P is therefore first used at the third rising edge of `bclk_i` after P. A two-register synchronizer clocked by `PCLK` likewise presents, during the cycle after PCLK rising edge Qk, the value its input had at Q(k-1): a value that changes at a `bclk_i` edge E is first readable after the second PCLK rising edge after E.
- A **bridged reset** of bit-clock logic is asserted asynchronously: it takes effect as soon as its request rises, without any `bclk_i` edge. It is released synchronously: the logic is still held at the second rising edge of `bclk_i` after the request falls and operates normally from the third. While held, registers keep their reset values; a two-register synchronizer that is held presents 0, and it presents 0 at the first two rising edges after the hold too (both of its registers restart from 0).

## APB writes and reads

- Every transfer completes in its access cycle (PREADY = 1). There is no error response.
- **Address decode:** the register is selected by PADDR[11:2]. PADDR[31:12] and PADDR[1:0] are ignored, so an address with bits [1:0] not zero accesses the word that contains it.
- **Writes** happen at the PCLK rising edge that ends a cycle with PSEL = PENABLE = PWRITE = 1 (the access cycle). The selected register takes the bits of PWDATA listed for it; other bits are ignored. Writes to unmapped offsets and to read-only registers do nothing.
- **Reads:** PRDATA is combinational. While PSEL = 1 (setup and access cycles) it shows the register selected by PADDR, with reserved bits 0; while PSEL = 0 it is 0. Unmapped offsets (0x3C to 0xFFC) and the write-only registers CMD and TXDATA read as 0.
- **Read side effect:** a read access cycle (PSEL = PENABLE = 1, PWRITE = 0) at RXDATA pops one word from the RX FIFO at the PCLK rising edge that ends it, if RXLVL is not 0 in that cycle. No other read has a side effect.
- "In the access cycle" below means the register value during the cycle that the write's or read's PCLK rising edge ends.

## Register map

| Offset | Name | Width | Access | Reset value | Meaning |
|---|---|---|---|---|---|
| 0x00 | CTRL | 16 | RW | 0x0000_2000 | [0] EN port enable, [1] LOSSRST hold the bit-clock logic while the bit clock is lost, [15:8] CLKTO clock-loss timeout. |
| 0x04 | CMD | 3 | W | (reads 0) | Write 1 to act: [0] TXFLUSH, [1] RXFLUSH, [2] SRST. Bits written as 0 do nothing. |
| 0x08 | FMT | 29 | RW, see text | 0x0F0F_0102 | Frame format (table below). Writes are ignored while CTRL.EN = 1 in the access cycle. |
| 0x0C | FRAME | 8 | RW, see text | 0x0000_001F | [7:0] FLEN: frame length L = max(FLEN, 7) + 1 bits. Writes are ignored while CTRL.EN = 1 in the access cycle. |
| 0x10 | SLOTEN | 16 | RW, see text | 0x0000_0303 | [7:0] TXSLOT: bit s enables transmit slot s. [15:8] RXSLOT: bit 8+s enables receive slot s. Writes are ignored while STATUS.PEND = 1 in the access cycle; an accepted write starts a slot-mask update. |
| 0x14 | MUTE | 32 | RW, see text | 0x0000_0000 | Word sent in muted slots (see "Transmit path"). Writes are ignored while CTRL.EN = 1 in the access cycle. |
| 0x18 | WMARK | 12 | RW | 0x0000_0404 | [3:0] TXWM, [11:8] RXWM: FIFO watermarks (see "Interrupts"). |
| 0x1C | STATUS | 14 | R | 0x0000_0000 | Port status (table below). |
| 0x20 | LEVEL | 12 | R | 0x0000_0000 | [3:0] TXLVL, [11:8] RXLVL: FIFO levels, 0 to 8 (see "FIFOs and flush"). |
| 0x24 | TXDATA | 32 | W | (reads 0) | Writing pushes PWDATA[31:0] into the TX FIFO. |
| 0x28 | RXDATA | 32 | R | 0x0000_0000 | The oldest word in the RX FIFO, or 0 when RXLVL = 0. Reading pops it. Writes are ignored. |
| 0x2C | RIS | 10 | R, W1C | 0x0000_0001 | Raw interrupt status (see "Interrupts"). |
| 0x30 | IE | 10 | RW | 0x0000_0000 | Interrupt enables, one per RIS bit. |
| 0x34 | MIS | 10 | R | 0x0000_0000 | RIS AND IE. |
| 0x38 | ID | 32 | R | 0x4932_5331 | Constant identification value. |

The reset values of RIS and of the read-only registers are the values they read right after reset. All reserved bits read 0 and ignore writes.

**FMT fields** (all written together; stored and read back as written, in both formats):

| Bits | Field | Reset | Meaning |
|---|---|---|---|
| 0 | TDM | 0 | 0 = I2S format, 1 = TDM format. |
| 1 | DLY | 1 | TDM data delay D: 0 or 1 bit (see "Frame format and slots"). In I2S format D = 1 whatever DLY is. |
| 2 | FSPOL | 0 | TDM frame-sync polarity: 0 = active level 1, 1 = active level 0. Ignored in I2S format. |
| 3 | FSLVL | 0 | TDM frame-sync shape: 0 = pulse, 1 = level (see "Frame-sync events"). Ignored in I2S format. |
| 4 | LSBF | 0 | TDM bit order: 0 = MSB first, 1 = LSB first. Ignored in I2S format (always MSB first). |
| 5 | SEXT | 0 | 1 = sign-extend received words (both formats). |
| 6 | MSKZ | 0 | Drive in masked slots and idle bits of transferred frames: 0 = not driven (`sd_oe` = 0), 1 = driven 0 (`sd_oe` = 1, `sd_o` = 0). Both formats. |
| 10:8 | NSLOT | 1 | TDM: N = NSLOT + 1 slots (1 to 8). Ignored in I2S format (N = 2). |
| 20:16 | SLOTW | 15 | TDM: slot width W = SLOTW + 1 bits (1 to 32). Ignored in I2S format. |
| 28:24 | DATAW | 15 | Data width. I2S: DW = DATAW + 1. TDM: DW = min(DATAW, SLOTW) + 1, so DW is at most W. |

**STATUS bits:**

| Bits | Name | Meaning |
|---|---|---|
| 1:0 | STATE | Port state: 0 OFF, 1 HUNT, 2 LOCK, 3 RUN (see "Frame-sync checking and recovery"). |
| 2 | XFER | 1 while frames are transferred (see "Frame format and slots"). |
| 3 | FLY | 1 while the port runs on after one missing frame sync (flywheel). |
| 4 | URACT | Transmit underrun recovery active. |
| 7:5 | URSLOT | Slot at which the most recent underrun began. |
| 8 | ORACT | Receive overrun recovery active. |
| 11:9 | ORSLOT | Slot at which the most recent overrun began. |
| 12 | PEND | A slot-mask update is pending (see "Slot masks"). |
| 13 | CLKLOST | The bit clock is considered lost (see "Clock-loss detection"). |

STATUS[11:0] are bit-clock values seen through a two-register synchronizer clocked by `PCLK`: a change at a rising edge E of `bclk_i` is readable from the second PCLK rising edge after E. PEND and CLKLOST are PCLK registers.

## Clocking and domain crossings

The port has two clock domains. The **PCLK domain** holds all registers above, the PCLK side of both FIFOs, the interrupt logic and the clock-loss detector. The **bit-clock domain** holds the port state, the frame position, the slot words, the underrun and overrun recovery state, the bit-clock side of both FIFOs, and the `sd_o` / `sd_oe` output registers. Everything in the bit-clock domain changes at rising edges of `bclk_i`, except `sd_o` and `sd_oe`, which change at falling edges.

The bit-clock domain has four bridged resets (see "Timing conventions"):

| Hold | Requested by | Resets |
|---|---|---|
| core hold | PRESETn = 0, SRST | the EN and slot-mask synchronizers, the slot-mask acknowledge, event reporting, the format copy (to the reset values of FMT, FRAME and MUTE) and the active slot masks (to the reset value of SLOTEN) |
| engine hold | PRESETn = 0, SRST, clock loss with LOSSRST = 1 | port state (OFF), FLY, XFER, frame position, the transmit slot word, the word being received, URACT, URSLOT, ORACT, ORSLOT, the previous `fs_i` sample, `sd_o` = `sd_oe` = 0 |
| TX FIFO hold | PRESETn = 0, SRST, TXFLUSH | the bit-clock side of the TX FIFO and its synchronizer |
| RX FIFO hold | PRESETn = 0, SRST, RXFLUSH | the bit-clock side of the RX FIFO and its synchronizer |

Every crossing, PCLK to bit clock:

| What | How | First use |
|---|---|---|
| CTRL.EN | two-register synchronizer | the value written at P is used from the third rising edge of `bclk_i` after P |
| slot-mask update request | two-register synchronizer | seen from the third rising edge after the accepted SLOTEN write; applied as in "Slot masks" |
| TX FIFO words | the bit-clock side sees the number of written words through a two-register synchronizer | a word written at P can be loaded from the third rising edge after P |
| RX FIFO pops | the bit-clock side sees the number of popped words through a two-register synchronizer | a pop at P frees space for a commit from the third rising edge after P |
| FMT, FRAME, MUTE | read directly while the port is OFF (format copy) | the values at the rising edge at which the port leaves OFF |
| SLOTEN contents | read directly while the port is OFF and when an update is applied | see "Slot masks" |
| SRST, TXFLUSH, RXFLUSH, LOSSRST hold, PRESETn | bridged resets | assert at once, release at the second rising edge after the request falls |

Every crossing, bit clock to PCLK:

| What | How | Readable |
|---|---|---|
| STATUS[11:0] | two-register synchronizer | from the second PCLK rising edge after the `bclk_i` edge that changes them |
| TXLVL after a word is taken, RXLVL after a word is stored | the PCLK side sees the bit-clock side's count through a two-register synchronizer | from the second PCLK rising edge after the `bclk_i` rising edge that takes or stores the word |
| events TXUR, RXOR, FSEARLY, FSLATE, FSMISS, FSACQ | each event flips a bit-clock register; the PCLK side detects the change after a two-register synchronizer and one more register | the RIS bit sets at the third PCLK rising edge after the `bclk_i` rising edge of the event |
| slot-mask acknowledge | two-register synchronizer | PEND reads 0 from the second PCLK rising edge after the `bclk_i` rising edge that applies the update |

No other value crosses. The minimum bit-clock half period is 2T so that every bit-clock change is sampled by `PCLK`; every event of a given kind that occurs at a separate `bclk_i` rising edge produces its own set of the RIS bit.

**When the bit clock stops**, the bit-clock domain freezes: the port state, frame position, FLY, XFER, the slot word being sent, a partly received word and the recovery state keep their values, and `sd_o` / `sd_oe` keep their last values. A word whose slot has not ended is not committed. Nothing in the bit-clock domain can change, so TXUR, RXOR, FSEARLY, FSLATE, FSMISS and FSACQ cannot be set, no word is taken from the TX FIFO, a pending slot-mask update stays pending, and a disable is not completed. Words that were stored in the RX FIFO, words that were taken from the TX FIFO, and events that occurred before the clock stopped still reach RXLVL, TXLVL and RIS with the latencies above, because those use only `PCLK`. STATUS keeps showing the frozen values. The PCLK-domain clock-loss detector sets CLKLOST; with CTRL.LOSSRST = 1 it then holds the bit-clock engine (see "Clock-loss detection"), and SRST always resets the whole bit-clock domain without needing `bclk_i` (see "Soft reset"). A hold requested while the clock is stopped stays asserted until the clock has given two rising edges after the request fell.

## Reset

PRESETn = 0 sets every PCLK register to its reset value at once and holds it there, and asserts all four bridged resets of the bit-clock domain at once: `sd_o` = `sd_oe` = 0, port state OFF. After PRESETn rises, PCLK logic operates from the next PCLK rising edge, and the bit-clock domain is released at the second rising edge of `bclk_i` after PRESETn rises and operates from the third. Reset values of the outputs: `sd_o` = 0, `sd_oe` = 0, IRQ = 0, PREADY = 1, PRDATA = 0 while PSEL = 0.

## Frame format and slots

### Bits and frames

A bit occupies one `bclk_i` period. The port drives a bit on `sd_o` from a falling edge of `bclk_i`, and samples a bit from `sd_i` at a rising edge. Each rising edge of `bclk_i` samples one bit and decides the next bit; the port drives that next bit from the falling edge that follows (see "Transmit path").

Format parameters, taken from the format copy (see "Format copy"): frame length L = max(FLEN, 7) + 1 (8 to 256 bits); data delay D (TDM: FMT.DLY; I2S: 1); number of slots N (TDM: NSLOT + 1; I2S: 2); slot width W (TDM only); data width DW.

### Frame-sync events

`fs_i` is sampled at every rising edge of `bclk_i` at which the engine is not held. Its **active level** is 1 in TDM format with FSPOL = 0, 0 in TDM format with FSPOL = 1, and 0 in I2S format (WS low selects the left channel, which starts the frame). A **frame-sync event** happens at a rising edge at which:

- TDM, FSLVL = 0 (pulse): `fs_i` is sampled at its active level. Every bit sampled at the active level is an event, so a frame sync that stays active for k bits gives k consecutive events.
- TDM, FSLVL = 1 (level), and I2S: `fs_i` is sampled at its active level and was sampled at its inactive level at the previous rising edge (an inactive-to-active change). In I2S format this is a falling edge of WS.

In I2S format a **WS rise** happens at a rising edge at which `fs_i` is sampled 1 and was sampled 0 at the previous rising edge. In TDM format the inactive-going change of `fs_i` has no effect. "The previous rising edge" is the previous rising edge at which `fs_i` was sampled; frame-sync events and WS rises are only looked at in HUNT, LOCK and RUN, which the port reaches at least one sampled edge after any engine hold.

### Frame position

In LOCK and RUN the port keeps a **frame position** p: the index, 0 to L - 1, of the frame bit that the next rising edge samples (equivalently, the bit the next falling edge drives). At every rising edge p advances by 1, from L - 1 back to 0, except at a **realigning** event (listed in "Frame-sync checking and recovery"), after which p = 0 if D = 1 and p = 1 if D = 0. So with D = 1 the event edge samples the last bit before frame bit 0 (the frame sync comes one bit before bit 0, the I2S convention), and with D = 0 the event edge samples frame bit 0 itself.

- A **frame-end edge** is a rising edge at which p = L - 1 before the edge: it samples the last bit of a frame and decides bit 0 of the next frame.
- The **expected sync edge** is the rising edge at which p = L - 1 before the edge when D = 1 (the frame-end edge itself), or p = 0 before the edge when D = 0 (the rising edge after the frame-end edge).

### Transferred frames (XFER)

STATUS.XFER is 1 while frames are transferred. At a rising edge of `bclk_i` after which the port is in RUN, XFER becomes 1 if the edge is a frame-end edge and otherwise keeps its value; at a rising edge after which the port is not in RUN, XFER becomes 0. A bit is part of a transferred frame when XFER is 1 from the rising edge that decides it to the rising edge that samples it. Everything in "Transmit path" and "Receive path" applies only to bits of transferred frames.

### Slots (TDM)

Slot s (0 to N - 1) is frame bits s * W to s * W + W - 1. Only frame bits below L exist: a slot that starts at or after bit L does not occur, and a slot that starts below L but would end at or after L is cut short and ends with frame bit L - 1. Frame bits from N * W to L - 1 (when N * W < L) are **idle bits**, outside every slot. The slot bit index j counts from 0 at the first bit of the slot.

### Slots (I2S)

Slot 0 (left) starts at frame bit 0. Slot 1 (right) starts with the bit decided at a WS-rise edge, if that edge is not a frame-end edge; at a frame-end edge the next bit is always frame bit 0, slot 0, whatever WS does. Slot 0 ends with the bit sampled at the WS-rise edge (that is, the bit sampled together with the WS change), or with frame bit L - 1 if no WS rise starts slot 1 in that frame. Slot 1 ends with frame bit L - 1. So slot boundaries follow WS, and WS need not be symmetrical; SLOTW and NSLOT are not used. The slot bit index j counts from 0 at the first bit of the slot.

### Data bits in a slot

In both formats the first DW bits of a slot (j < DW) carry data and the remaining bits (j >= DW) are padding. With MSB first (I2S, or TDM with LSBF = 0), slot bit j carries word bit DW - 1 - j; with LSB first (TDM, LSBF = 1), slot bit j carries word bit j. When DW = W every bit of a TDM slot carries data. A slot that is cut short (TDM at the frame end, I2S at a WS change) loses its later bits.

### Limits

Every value of every field is allowed. N = 1 gives one slot. A slot mask with no bit set is allowed: with no TX-enabled slot nothing is loaded from the TX FIFO, and with no RX-enabled slot nothing is received. Mask bits for slots that do not exist (s >= N in TDM, s >= 2 in I2S) have no effect. W = 1 makes every slot one bit long. FLEN values 0 to 7 all give L = 8.

### Format copy

At every rising edge of `bclk_i` at which the port is OFF before the edge (including edges during an engine hold, but not during a core hold), the bit-clock domain copies FMT, FRAME and MUTE as they are at that instant. In the other states it uses the copy, so the format, frame length and mute word in use are those present at the rising edge at which the port left OFF. Since FMT, FRAME and MUTE ignore writes while CTRL.EN = 1, a change written while EN = 0 takes effect when the port next leaves OFF.

## Frame-sync checking and recovery

### Port states

The port has four states, readable as STATUS.STATE. They change only at rising edges of `bclk_i` (the engine hold sets OFF at once). ENb is CTRL.EN as presented by its two-register synchronizer (the value CTRL.EN had two rising edges earlier; 0 during a core hold and at the first two rising edges after it). At each rising edge, from the state before the edge:

- **OFF**: if ENb = 1, go to HUNT. Frame-sync events at this edge are not looked at.
- **HUNT**: if ENb = 0, go to OFF. Otherwise, at a frame-sync event, go to LOCK; this event realigns the frame position.
- **LOCK**: if ENb = 0, go to OFF. Otherwise: a frame-sync event at the expected sync edge qualifies the frame sync: go to RUN (FSACQ event). A frame-sync event at any other edge realigns the frame position and stays in LOCK. An expected sync edge without a frame-sync event goes to HUNT. In LOCK no error is reported.
- **RUN**: the checks below are made at every rising edge at which the state before the edge is RUN, and their events are reported whatever the next state is:
  - **FSEARLY**: a frame-sync event at an edge that is not the expected sync edge, while FLY = 0.
  - **FSLATE**: a frame-sync event at an edge that is not the expected sync edge, while FLY = 1.
  - **FSMISS**: an expected sync edge without a frame-sync event.
  
  Next state, in this priority: if ENb = 0 and the edge is a frame-end edge, go to OFF; otherwise, after FSEARLY or FSLATE, go to LOCK, and that event realigns the frame position; otherwise, after FSMISS with FLY = 1, go to HUNT; otherwise stay in RUN.

**FLY** (STATUS.FLY) is 0 whenever the port is not in RUN. In RUN, at an expected sync edge, FLY becomes 0 if a frame-sync event is there and 1 if not; at other edges it keeps its value. So after one missing frame sync the port runs on with the frame position it had (flywheel); an event at the expected position ends the flywheel; a second consecutive missing frame sync, or any event elsewhere, ends RUN.

**Disable.** While the port is in HUNT or LOCK, ENb = 0 takes it to OFF at that edge. In RUN the port goes to OFF only at a frame-end edge at which ENb = 0, so the frame in progress is completed. There is no stored disable request: each edge uses ENb as it is at that edge.

**Errors at an edge.** At an edge that reports FSEARLY or FSLATE, or FSMISS with FLY = 1, no received word is committed (see "Receive path") and no transmit word is loaded, because the port leaves RUN.

## Transmit path

### Slot words

Each TX-enabled slot of a transferred frame has a slot word. A slot s is **TX-enabled** if it exists (TDM: s < N) and bit s of the active TX mask is 1 (see "Slot masks"); in I2S format only TXSLOT bits 0 and 1 are used. The slot word is **loaded** at the rising edge that decides the slot's first bit, using the active TX mask as it is after that edge:

- slot 0: the frame-end edge that ends the previous frame;
- TDM slot s >= 1: the rising edge that samples frame bit s * W - 1;
- I2S slot 1: the WS-rise edge that starts it.

At that edge the slot is decided as follows (URACT and URSLOT as seen by this edge; see "Slot masks" for an update applied at the same edge):

1. If URACT = 1 and s is not URSLOT, the slot is **muted** and the TX FIFO is not touched.
2. Otherwise, if the bit-clock side of the TX FIFO is not empty, the oldest word is taken from it (popped) and becomes the slot word, and URACT becomes 0.
3. Otherwise the slot is muted; if URACT was 0, URACT becomes 1, URSLOT becomes s and a **TXUR** event is reported. If URACT was already 1 (s = URSLOT), nothing else changes.

A muted slot's word is the MUTE value from the format copy. A word is never returned to the FIFO: a slot word that is not fully sent because the port left RUN is lost.

### Recovery state

URACT and URSLOT change only as above, and also: URACT becomes 0 at a rising edge after which the port is OFF, and both are cleared by the engine hold. Leaving RUN for LOCK or HUNT, and TXFLUSH, do not change them. URSLOT keeps its value when URACT becomes 0. A slot-mask update clears URACT (see "Slot masks").

### Driving sd_o and sd_oe

At each falling edge of `bclk_i`, `sd_o` and `sd_oe` take the values for the bit decided at the previous rising edge:

| The bit is | `sd_oe` | `sd_o` |
|---|---|---|
| not part of a transferred frame | 0 | 0 |
| in a TX-enabled slot, j < DW | 1 | the slot word's bit (see "Data bits in a slot") |
| in a TX-enabled slot, j >= DW (padding) | 1 | 0 |
| in a slot that is not TX-enabled, or an idle bit | MSKZ | 0 |

The values taken at a falling edge depend only on the state after the preceding rising edge (XFER, the slot and slot bit index of the decided bit, the active TX mask, the slot word, MSKZ). With D = 1 frame bit 0 is driven from the falling edge after the rising edge that samples the frame sync; with D = 0 it is driven from the falling edge before it. An engine hold sets both outputs to 0 at once, and falling edges during the hold do not change them.

## Receive path

For each rising edge of `bclk_i` that samples a bit of a transferred frame (XFER = 1 before the edge) in an **RX-enabled** slot s (the slot exists, and bit s of the active RX mask, as it is before that edge, is 1; in I2S format only bits 0 and 1 are used):

- At slot bit j = 0 the received word is first cleared to 0.
- If j < DW, the sampled `sd_i` value is stored in word bit DW - 1 - j (MSB first) or bit j (LSB first). Bits j >= DW are ignored.
- The word **commits** at the rising edge that samples the slot's last bit: TDM, slot bit W - 1 or frame bit L - 1, whichever comes first; I2S slot 0, the WS-rise edge that starts slot 1, or the frame-end edge if no WS rise did; I2S slot 1, the frame-end edge. In I2S format the commit is therefore at the next WS change, as in the reference receiver (the right word commits at the expected WS fall, which under flywheel is the frame-end edge even without a WS change). The port does not commit at the LSB. Word bits that were not received (slot cut short before DW bits) are 0.
- No word commits at an edge that reports FSEARLY or FSLATE, or FSMISS with FLY = 1. A slot that does not reach its last bit (the port leaves RUN, the bit clock stops) never commits.
- When SEXT = 1, a committed word has bits 31 down to DW set to a copy of bit DW - 1; when SEXT = 0 they are 0. With DW = 32 nothing changes.

At commit, for slot s (ORACT and ORSLOT as seen by this edge):

1. If ORACT = 1 and s is not ORSLOT, the word is discarded.
2. Otherwise, if the bit-clock side of the RX FIFO is not full, the word is stored (pushed) and ORACT becomes 0.
3. Otherwise the word is discarded; if ORACT was 0, ORACT becomes 1, ORSLOT becomes s and an **RXOR** event is reported. If ORACT was already 1, nothing else changes.

ORACT is 0 after every rising edge after which the port is OFF, even if rule 3 applied at that edge (ORSLOT and the RXOR event still follow rule 3), and ORACT and ORSLOT are cleared by the engine hold. Leaving RUN for LOCK or HUNT, and RXFLUSH, do not change them. ORSLOT keeps its value when ORACT becomes 0. A slot-mask update clears ORACT.

## Slot masks

The bit-clock domain uses an **active TX mask** and an **active RX mask**, 8 bits each. They change as follows:

- At every rising edge of `bclk_i` at which the port is OFF before the edge (including edges during an engine hold, not during a core hold), they take SLOTEN[7:0] and SLOTEN[15:8].
- An accepted SLOTEN write (STATUS.PEND = 0 in its access cycle) stores PWDATA[15:0] and sets PEND at its PCLK rising edge P. The bit-clock domain sees the update request from the third rising edge of `bclk_i` after P (two-register synchronizer). It **applies** the update at the first rising edge, from that third edge on, at which the port is not in RUN before the edge, or which is a frame-end edge. Applying: the active masks take SLOTEN as it is at that instant, URACT and ORACT are cleared (rule evaluation at this edge already sees them as 0), and an acknowledge is returned. PEND reads 0 from the second PCLK rising edge after the applying edge.
- At an applying frame-end edge, the received bit sampled at that edge (the end of the old frame) uses the old RX mask, and the slot-0 load at that edge and every later decision use the new masks.

SLOTEN writes are ignored while PEND = 1 in the access cycle. SRST clears PEND (see "Soft reset"); the active masks then follow SLOTEN again while the port is OFF.

## FIFOs and flush

Both FIFOs hold 8 words of 32 bits. Each has a PCLK side and a bit-clock side; each side sees the other side's activity through a two-register synchronizer, with the latencies in "Clocking and domain crossings".

**TX FIFO.** A TXDATA write is accepted if TXLVL < 8 in its access cycle: the word is stored and TXLVL increases at the write's PCLK rising edge. If TXLVL = 8 the word is discarded and RIS.TXOVF is set at that edge. TXLVL is the number of accepted words minus the number of words the PCLK side has seen taken; it decreases from the second PCLK rising edge after the `bclk_i` rising edge that takes a word. If an accepted write and a newly seen take fall on the same PCLK edge, both happen (TXLVL changes by +1 - 1); acceptance is decided by TXLVL before that edge. The bit-clock side considers the FIFO empty when every word it has seen written has been taken; it sees a word written at PCLK edge P from the third rising edge of `bclk_i` after P.

**RX FIFO.** The bit-clock side considers the FIFO full when it holds 8 words that it has not seen popped; it sees a pop at PCLK edge P from the third rising edge of `bclk_i` after P. RXLVL is the number of stored words the PCLK side has seen minus the number of pops; a word stored at a `bclk_i` rising edge E counts from the second PCLK rising edge after E. A read of RXDATA with RXLVL > 0 in its access cycle returns the oldest word and pops it (RXLVL decreases at that edge); with RXLVL = 0 it returns 0 and pops nothing. If a stored word becomes visible at the same PCLK edge as a pop, both happen (RXLVL changes by +1 - 1).

**TXFLUSH** (CMD bit 0 = 1, or SRST): at the CMD write's PCLK rising edge P, every word in the TX FIFO is discarded and TXLVL becomes 0. The TX FIFO hold is requested from P to the next PCLK rising edge: the bit-clock side is reset at once and released at the second rising edge of `bclk_i` after that next PCLK edge. While it is held, and at the first two rising edges after it (its synchronizer restarts from 0), the bit-clock side sees the TX FIFO as empty, so slot loads in that time mute or underrun as in "Transmit path". A slot word already loaded is not affected. Words written after P are kept and become visible to the bit-clock side once its synchronizer presents them.

**RXFLUSH** (CMD bit 1 = 1, or SRST): at P every word in the RX FIFO is discarded and RXLVL becomes 0, and the RX FIFO hold is requested the same way. While it is held, the bit-clock side sees the RX FIFO as empty: a word that commits is handled by the rules in "Receive path" as if the FIFO had room (it is "stored", and that ends an overrun recovery of its slot), but it is not kept and never reaches RXLVL.

TXFLUSH and RXFLUSH may be written together. Neither changes the port state, the slot masks, or the underrun and overrun recovery state.

## Clock-loss detection

The detector runs on `PCLK`. It samples `bclk_i` at every PCLK rising edge; samples "taken" while PRESETn = 0 count as 0. A **transition is seen** at PCLK rising edge Qk when the samples taken at Q(k-3) and Q(k-2) differ; a change of `bclk_i` between two PCLK edges is thus seen at the third PCLK rising edge after it. If `bclk_i` is 1 at the first PCLK rising edge after PRESETn rises, a transition is seen at the third PCLK rising edge after PRESETn rises.

At every PCLK rising edge, STATUS.CLKLOST becomes 0 if a transition is seen at that edge. Otherwise it becomes 1 if CLKTO (as it is before the edge) is not 0 and at least CLKTO PCLK rising edges lie strictly between this edge and the last edge at which a transition was seen (reset counts as a transition seen at the last PCLK rising edge before PRESETn rose); otherwise it becomes 0. So with CLKTO = 0 the detector is off and CLKLOST becomes 0 at the next edge; a new CLKTO value applies from the edge after the CTRL write. So, with no further transitions, CLKLOST becomes 1 at the (CLKTO + 4)-th PCLK rising edge after the last change of `bclk_i`, and becomes 0 at the third PCLK rising edge after the next change. RIS.CLKLOSS is set at the edge at which CLKLOST becomes 1.

**LOSSRST.** A PCLK register takes (CTRL.LOSSRST AND STATUS.CLKLOST), as they are before the edge, at every PCLK rising edge; while it is 1 it requests the engine hold. So the hold begins right after the PCLK rising edge that follows the one at which CLKLOST became 1 (with LOSSRST = 1), and the request falls at the PCLK rising edge after CLKLOST becomes 0 or LOSSRST is cleared. The engine hold sets `sd_o` = `sd_oe` = 0 and the port state to OFF at once; STATUS shows the reset values (STATE = OFF, XFER = FLY = URACT = ORACT = 0, URSLOT = ORSLOT = 0) from the second PCLK rising edge after the hold begins. The engine is released at the second rising edge of `bclk_i` after the request falls and runs from the third, starting in OFF; the core (EN synchronizer, slot masks, event reporting) is not affected, so with CTRL.EN = 1 the port goes to HUNT at its first running edge. CTRL.EN is not changed by clock loss.

## Soft reset

Writing CMD with bit 2 = 1 (SRST) at PCLK rising edge P:

- at P, in the PCLK domain: CTRL.EN becomes 0 (CTRL's other fields keep their values); both FIFOs are flushed as for TXFLUSH and RXFLUSH; STATUS[12:0] becomes 0 (PEND = 0, and the synchronized bit-clock fields restart from 0); all sticky RIS bits (2 to 9) become 0, also any that would be set at P; events from the bit-clock domain that were on their way to RIS are discarded. FMT, FRAME, SLOTEN, MUTE, WMARK, IE, CTRL.LOSSRST, CTRL.CLKTO and the clock-loss detector keep their values.
- in the bit-clock domain: all four holds are requested from P to the next PCLK rising edge. They take effect at once, even with `bclk_i` stopped: `sd_o` = `sd_oe` = 0, port state OFF, recovery state cleared, the EN and slot-mask synchronizers and the slot-mask acknowledge cleared. They are released at the second rising edge of `bclk_i` after the PCLK rising edge that follows P, and the bit-clock domain runs from the third.

After SRST the port stays OFF until CTRL.EN is written to 1 again.

## Interrupts

| RIS bit | Name | Kind | Set when |
|---|---|---|---|
| 0 | TXREQ | live | TXLVL <= TXWM |
| 1 | RXREQ | live | RXLVL >= RXWM |
| 2 | TXUR | sticky | transmit underrun begins (see "Transmit path") |
| 3 | RXOR | sticky | receive overrun begins (see "Receive path") |
| 4 | FSEARLY | sticky | early frame sync in RUN |
| 5 | FSLATE | sticky | late frame sync in RUN |
| 6 | FSMISS | sticky | missing frame sync in RUN |
| 7 | FSACQ | sticky | the port went from LOCK to RUN |
| 8 | CLKLOSS | sticky | CLKLOST became 1 |
| 9 | TXOVF | sticky | a TXDATA write found the TX FIFO full |

- **Live bits** (0 and 1) show their condition in every cycle, computed from the current TXLVL, RXLVL and WMARK; writing them has no effect. TXWM and RXWM are 4 bits: TXWM >= 8 makes TXREQ always 1; RXWM = 0 makes RXREQ always 1 and RXWM > 8 makes it always 0.
- **Sticky bits** (2 to 9) are set at a PCLK rising edge: TXUR to FSACQ at the third PCLK rising edge after the `bclk_i` rising edge of the event; CLKLOSS at the edge at which CLKLOST becomes 1; TXOVF at the rejected write's edge. They stay 1 until cleared: writing RIS with a 1 in a sticky bit clears that bit at the write's edge. If a bit is set and cleared at the same edge it stays 1. SRST clears them and wins over setting.
- MIS = RIS AND IE. IRQ = OR of the 10 MIS bits; it is combinational from registers, so it changes only after PCLK rising edges.
