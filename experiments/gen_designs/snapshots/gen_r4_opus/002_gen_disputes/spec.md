# gen_can: dual-channel CAN 2.0B controller with APB interface

`gen_can` contains two identical classical CAN 2.0B protocol controllers (channel 0 and channel 1; no CAN FD) and a model of the CAN bus they share with the outside world. Each channel sends and receives standard (11-bit identifier) and extended (29-bit identifier) data and remote frames. Each channel has one transmit buffer with a transmit request and an abort command, a 4-entry receive FIFO with overrun detection, one acceptance code/mask filter, programmable bit timing (prescaler, PROP_SEG, PHASE_SEG1, PHASE_SEG2, SJW), transmit and receive error counters with error-warning, error-passive and bus-off status, an arbitration-lost position capture, an error code capture, and reset, normal, listen-only and loopback modes. Software controls both channels through one APB3 slave port. The two channels and the external pin `can_rx_i` drive one wired-AND bus.

The file `gen_r4_opus.v` contains the modules `gen_can` (top level), `can_chan` (one channel; instantiated twice), `can_btl` (bit timing), `can_rxfifo` (receive FIFO) and `can_sync2` (two-flop synchronizer). Tests use only the top-level ports.

Throughout this document, 1 on a CAN signal is **recessive** and 0 is **dominant**.

## Ports

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock for everything. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: every register takes its reset value as soon as PRESETn is 0 and holds it while PRESETn is 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [15:2] are decoded (see "APB interface"). |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data. Combinational (see "APB interface"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt request: OR of both channels' masked interrupt status bits. Combinational from registers; 0 after reset. |
| can0_tx_o | out | 1 | Channel 0 transmit pin (1 = recessive). A register output; 1 after reset. |
| can1_tx_o | out | 1 | Channel 1 transmit pin (1 = recessive). A register output; 1 after reset. |
| can_rx_i | in | 1 | The level driven onto the bus by every other node (1 = recessive). |

## Conventions for timing

- **Edge n** is a rising edge of PCLK. **Cycle n** is the clock period that starts at edge n and ends at edge n+1. All registers change only at rising edges (or when PRESETn falls), so every output and every register value is constant during a cycle.
- "At edge n, X happens" means the register concerned has its new value in cycle n. A condition "evaluated at edge n" uses the values present in cycle n−1, the cycle that ends at edge n. In particular, a register that is written at edge n still has its old value in every condition evaluated at edge n.
- A **write at edge n** is an APB write whose access cycle (PSEL = 1, PENABLE = 1, PWRITE = 1) is cycle n−1, so that it takes effect at edge n.

## APB interface

- **Writes.** A write takes effect at the rising edge that ends a cycle with PSEL = 1, PENABLE = 1 and PWRITE = 1, using PADDR and PWDATA of that cycle. PREADY is always 1, so every transfer completes in its access cycle. There is no error response.
- **Reads.** PRDATA is combinational: in every cycle (not only during a read transfer) it shows the register selected by PADDR in that cycle. Reads have no side effects.
- **Decoding.** PADDR[31:16] and PADDR[1:0] are ignored. PADDR[15:8] selects a block: 0x00 is channel 0, 0x01 is channel 1, 0x02 is the global block; any other value selects nothing. PADDR[7:2] selects the register inside the block (offsets below are byte offsets within the block).
- Reading an address that selects nothing, an offset that is not listed for its block, or a write-only register returns 0. Writing such an address does nothing. Writing a read-only register does nothing.
- Reserved bits (bits not listed for a register) read as 0 and ignore written values.

## Register map

Channel registers exist once per channel: channel 0 at 0x000 + offset, channel 1 at 0x100 + offset. The global registers are at 0x200 + offset.

| Offset | Name | Width | Access | Reset value | Meaning |
|---|---|---|---|---|---|
| 0x00 | MODE | 3 | RW | 0x00000001 | Operating mode: [0] RESET, [1] LISTEN, [2] LOOPBACK. See "Modes". |
| 0x04 | CMD | 3 | W | (reads 0) | Commands: [0] TXREQ, [1] ABORT, [2] RXPOP. Writing 1 to a bit issues the command; writing 0 does nothing. |
| 0x08 | STATUS | 15 | R | 0x00000000 | Channel status (fields below). |
| 0x0C | BTR | 18 | RW (writes only in reset mode) | 0x00002281 | Bit timing: [5:0] BRP, [8:6] PROP, [11:9] PS1, [14:12] PS2, [17:16] SJW. Bit 15 is reserved. |
| 0x10 | ERRCNT | 24 | RW (writes only in reset mode) | 0x00000000 | [8:0] TEC (transmit error count), [23:16] REC (receive error count). Bits [15:9] are reserved. |
| 0x14 | ECC | 4 | R | 0x00000000 | Error code capture: [2:0] TYPE, [3] TX. See "Error detection and signalling". |
| 0x18 | ALC | 5 | R | 0x00000000 | Arbitration-lost capture: [4:0] position. See "Arbitration". |
| 0x1C | RECOV | 15 | R | 0x00000000 | [3:0] RUN, [14:8] RUNS. Bits [7:4] are reserved. See "Fault confinement". |
| 0x20 | IRQST | 10 | R/W1C | 0x00000000 | Interrupt status. Writing 1 to a bit clears it. See "Interrupts". |
| 0x24 | IRQEN | 10 | RW | 0x00000000 | Interrupt enable, same bit layout as IRQST. |
| 0x28 | ACODE | 32 | RW | 0x00000000 | Acceptance code. |
| 0x2C | AMASK | 32 | RW | 0x00000000 | Acceptance mask (1 = don't care). |
| 0x30 | TXID | 31 | RW (writes ignored while TXREQ = 1) | 0x00000000 | Transmit identifier word: [28:0] identifier, [29] RTR, [30] IDE. |
| 0x34 | TXDLC | 4 | RW (writes ignored while TXREQ = 1) | 0x00000000 | Transmit data length code. |
| 0x38 | TXDATA0 | 32 | RW (writes ignored while TXREQ = 1) | 0x00000000 | Transmit data bytes 0 to 3: byte 0 in [7:0], byte 1 in [15:8], byte 2 in [23:16], byte 3 in [31:24]. |
| 0x3C | TXDATA1 | 32 | RW (writes ignored while TXREQ = 1) | 0x00000000 | Transmit data bytes 4 to 7, same layout (byte 4 in [7:0]). |
| 0x40 | RXID | 31 | R | 0x00000000 | Identifier word of the oldest frame in the receive FIFO (TXID layout); 0 while the FIFO is empty. |
| 0x44 | RXDLC | 4 | R | 0x00000000 | DLC of the oldest frame in the receive FIFO; 0 while the FIFO is empty. |
| 0x48 | RXDATA0 | 32 | R | 0x00000000 | Data bytes 0 to 3 of the oldest frame (TXDATA0 layout); 0 while the FIFO is empty. |
| 0x4C | RXDATA1 | 32 | R | 0x00000000 | Data bytes 4 to 7 of the oldest frame; 0 while the FIFO is empty. |

| Address | Name | Width | Access | Reset value | Meaning |
|---|---|---|---|---|---|
| 0x200 | VERSION | 32 | R | 0x43414E02 | Constant. |
| 0x204 | IRQSUM | 2 | R | 0x00000000 | [0] channel 0 interrupt request, [1] channel 1 interrupt request (each is the OR of that channel's IRQST AND IRQEN). |

### STATUS fields

| Bits | Name | Meaning |
|---|---|---|
| 0 | TXREQ | A transmit request is pending (see "Frame transmission"). |
| 1 | TXBUSY | The channel is taking part in the bus with its pending message (see "Frame transmission"). |
| 2 | ABORTP | An abort has been requested and not yet carried out. |
| 3 | TXROLE | The channel is the transmitter of the current frame (see "Frame transmission"). |
| 4 | EW | Error warning: TEC ≥ 96 or REC ≥ 96. Combinational from ERRCNT. |
| 5 | EP | Error passive: (TEC ≥ 128 or REC ≥ 128) and TEC < 256. Combinational from ERRCNT. |
| 6 | BO | Bus off: TEC ≥ 256. Combinational from ERRCNT. |
| 7 | | Reserved, 0. |
| 11:8 | STATE | The channel's position in the bus protocol (codes below). |
| 14:12 | RXCNT | Number of frames in the receive FIFO (0 to 4). |

STATE codes: 0 reset mode; 1 bus integration; 2 bus idle; 3 suspend transmission; 4 start of frame (the channel has decided to send a start-of-frame bit or is sending it); 5 frame (from the first identifier bit to the last end-of-frame bit); 6 intermission; 7 error frame (error flag, wait for recessive, error delimiter); 8 overload frame (overload flag, wait for recessive, overload delimiter); 9 bus off. STATE changes only at sample points and at the edges that enter or leave reset mode, as described in the sections below. Codes 10 to 15 do not occur.

### Error state

A channel is **error active** when EP = 0 and BO = 0, **error passive** when EP = 1, and **bus off** when BO = 1. These three states are functions of TEC and REC only; there is no other state.

## Bus model

The bus level in a cycle is `can0_tx_o AND can1_tx_o AND can_rx_i` in that cycle.

Both channels look at the bus through one shared two-flop synchronizer whose flops reset to 1. The **bus view** of a channel in cycle n is the bus level of cycle n−2 (both flops are 1 while PRESETn is 0). A channel in loopback mode does not use the shared bus view; see "Modes".

Each channel has a **transmit bit** T: the value the channel is currently sending. T is a register; it is 1 after reset and in reset mode. In normal and listen-only modes `canN_tx_o` = T. In loopback mode `canN_tx_o` is 1 and T is used only inside the channel.

**Loop delay.** A change of T at edge n is in the bus level from cycle n and in the bus view from cycle n+2. The earliest edge whose condition can use it is edge n+3: a total loop delay of 3 PCLK cycles. For correct operation on the shared bus, PROP_SEG × (BRP + 1) must be at least 3 (PROP_SEG and BRP are defined in "Bit timing and synchronization"). The block does not check this; with smaller values it still follows every rule of this document.

## Bit timing and synchronization

### Parameters

From BTR (writable only in reset mode, so these values never change while the channel is out of reset mode):

| Value | Definition | Range |
|---|---|---|
| Q (PCLK cycles per time quantum) | BRP + 1 | 1 to 64 |
| PROP_SEG | PROP + 1 | 1 to 8 quanta |
| PHASE_SEG1 | PS1 + 1 | 1 to 8 quanta |
| PHASE_SEG2 | PS2 + 1 if PS2 ≥ 1; 2 if PS2 = 0 | 2 to 8 quanta |
| SJW | BTR[17:16] + 1 | 1 to 4 quanta |
| TSEG1 | PROP_SEG + PHASE_SEG1 | 2 to 16 quanta |

A nominal bit is 1 + TSEG1 + PHASE_SEG2 quanta. BTR reads back exactly as written (a PS2 field of 0 reads as 0). The block uses these values as programmed: it does not require PHASE_SEG2 ≥ PHASE_SEG1 or SJW ≤ PHASE_SEG1, and an SJW larger than a phase segment is applied exactly as the rules below say.

### Time quanta

Each channel has a prescaler counter. In reset mode it is 0, and it is 0 in the cycle that follows the edge that leaves reset mode. At every later edge it becomes 0 if it equals BRP and otherwise increments by 1. A cycle in which it equals BRP is the last cycle of a **time quantum**, and the edge that ends that cycle is a **quantum edge**. If edge L leaves reset mode, the first quantum is cycles L to L + Q − 1 and the quantum edges are L + Q, L + 2Q, L + 3Q, and so on. Synchronization never changes the prescaler.

The **value of a quantum** is the channel's bus view in the last cycle of that quantum.

### Positions inside a bit

Every quantum has a position: SYNC_SEG, TSEG1 quantum k (k = 1, 2, ...) or TSEG2 quantum k. Each bit has a current TSEG1 length L1 and TSEG2 length L2; at the start of every bit L1 = TSEG1 and L2 = PHASE_SEG2, and only resynchronization changes them. The first quantum after leaving reset mode is the SYNC_SEG of a bit.

At each quantum edge the channel first looks for a synchronization edge (next subsection). If it performs no synchronization, the position advances normally:

- after SYNC_SEG, the next quantum is TSEG1 quantum 1;
- after TSEG1 quantum k with k < L1, the next quantum is TSEG1 quantum k + 1;
- after TSEG1 quantum L1, this edge is a **sample point**: the channel takes the value of the quantum that just ended as the value of the bit (the **sampled bit**), and the next quantum is TSEG2 quantum 1;
- after TSEG2 quantum k with k < L2, the next quantum is TSEG2 quantum k + 1;
- after TSEG2 quantum L2, this edge is a **bit start**: the next quantum is the SYNC_SEG of a new bit.

Everything the protocol does with a sampled bit happens at its sample point. At every bit start, T takes the value of the bit the channel sends in the bit that begins there; that value depends only on the channel's state after its most recent sample point (sections "Frame transmission" to "Modes"; in every situation those sections do not list, the channel sends 1). T changes at no other edge, except that entering reset mode sets it to 1. After leaving reset mode T stays 1 until the first bit start.

### Synchronization

At a quantum edge the channel sees a **synchronization edge** when all four conditions hold:

1. the value of the previous quantum is 1 (for the first quantum after leaving reset mode, the previous value counts as 1);
2. the value of the quantum that just ended is 0;
3. the most recent sampled bit is 1 (before the first sample point after leaving reset mode it counts as 1);
4. the channel has not synchronized since its most recent sample point (or, if it has had no sample point since leaving reset mode, since leaving reset mode).

The **phase error** e of a synchronization edge is given by the position of the quantum that just ended: 0 for SYNC_SEG; +k for TSEG1 quantum k; −(PHASE_SEG2 − k + 1) for TSEG2 quantum k (always using the programmed PHASE_SEG2, not L2).

**Hard synchronization** is used when, in the cycle before the quantum edge, STATE is 1, 2, 3 or 9; or STATE is 6 and the channel has sampled the 2nd intermission bit but not yet the 3rd; or STATE is 4 and T = 1. In every other case the channel uses **resynchronization**, except that it ignores the edge (no synchronization at all) when e > 0 and T = 0 in the cycle before the quantum edge (the channel is sending a dominant bit).

Effects (k is the quantum index from the phase error definition):

| Case | Effect |
|---|---|
| hard synchronization, e = 0 | No change; the position advances normally. |
| hard synchronization, edge in TSEG1 | The current bit restarts: the quantum that just ended counts as its SYNC_SEG, the next quantum is TSEG1 quantum 1, and L1 = TSEG1. This edge is not a sample point and not a bit start. |
| hard synchronization, edge in TSEG2 | This edge is a bit start. The quantum that just ended counts as the SYNC_SEG of the new bit, the next quantum is TSEG1 quantum 1, L1 = TSEG1 and L2 = PHASE_SEG2. |
| resynchronization, e = 0 | No change; the position advances normally. |
| resynchronization, 0 < e ≤ SJW | As hard synchronization with the edge in TSEG1. |
| resynchronization, e > SJW | L1 = TSEG1 + SJW and the next quantum is TSEG1 quantum k + 1. This edge is not a sample point. |
| resynchronization, −SJW ≤ e < 0 | As hard synchronization with the edge in TSEG2. |
| resynchronization, e < −SJW | L2 = PHASE_SEG2 − SJW. If k = PHASE_SEG2 − SJW, this edge is a bit start and the next quantum is the SYNC_SEG of a new bit; otherwise the next quantum is TSEG2 quantum k + 1. |

Every hard synchronization and every resynchronization, including those with e = 0, counts as a synchronization for condition 4. An ignored edge does not.

## Frame format

A data or remote frame is, in this order:

| Field | Standard frame (IDE = 0) | Extended frame (IDE = 1) |
|---|---|---|
| Start of frame (SOF) | 1 dominant bit | 1 dominant bit |
| Arbitration field | base identifier (11 bits), RTR | base identifier (11 bits), SRR (sent recessive), IDE, identifier extension (18 bits), RTR |
| Control field | IDE (dominant), r0, DLC (4 bits) | r1, r0, DLC (4 bits) |
| Data field | N bytes | N bytes |
| CRC field | CRC sequence (15 bits), CRC delimiter (recessive) | same |
| ACK field | ACK slot, ACK delimiter (recessive) | same |
| End of frame (EOF) | 7 recessive bits | same |

- RTR = 0 is a data frame, RTR = 1 a remote frame. N = 0 for a remote frame; for a data frame N = DLC if DLC ≤ 8, and N = 8 if DLC is 9 to 15. Data bytes are sent byte 0 first, each byte most significant bit first. The DLC is sent most significant bit first.
- The bit that follows the 11 base identifier bits is called **bit 12** below. It is the RTR bit of a standard frame or the SRR bit of an extended frame; a receiver decides which by the IDE bit that follows it. Only IDE decides the format: a dominant SRR is accepted like a reserved bit.
- Reserved bits (r1, r0) are sent dominant and accepted with any value. The SRR bit is accepted with any value.

### Bit stuffing

Stuffing covers the bits from SOF to the last CRC sequence bit. Every channel (transmitter and receivers) follows the stuffing rule on the **sampled** bits: it counts consecutive equal sampled bits, starting with the SOF as the first bit of a run. When 5 consecutive equal bits have been sampled, the next bit is a **stuff bit**: the transmitter sends the complement of the previous bit, and every channel checks it (see "Error detection and signalling"). A correct stuff bit is the first bit of a new run, so it counts toward the next stuff bit. Stuff bits are not part of any field: they do not advance the field and bit positions described below. A stuff bit is also inserted after the last CRC sequence bit when that bit completes a run of 5; the CRC delimiter then follows the stuff bit. The CRC delimiter, ACK field, EOF, error frames and overload frames are not stuffed.

### CRC

The CRC is computed over the sampled non-stuff bits from SOF to the last data bit (to the last DLC bit if N = 0) with this shift register: it starts at 0 at the SOF; for each bit, `next = bit XOR reg[14]`, then `reg` shifts left by one (bit 0 becomes 0), then if `next` = 1, `reg = reg XOR 0x4599`. The CRC sequence is the 15-bit result, sent bit 14 first.

## Frame transmission

### Transmit buffer and request

The transmit buffer is TXID, TXDLC, TXDATA0 and TXDATA1. TXID[28:18] is the base identifier (TXID[28] is sent first), TXID[17:0] the identifier extension (TXID[17] sent first; not sent in a standard frame), TXID[29] the RTR bit and TXID[30] the IDE bit. A write to any of these four registers is ignored when TXREQ = 1 (value before the edge).

- **CMD.TXREQ** written as 1 at an edge sets TXREQ at that edge if, before the edge, TXREQ = 0, MODE.RESET = 0, and the channel is not in listen-only mode. Otherwise it is ignored.
- The **start condition** holds at a sample point when TXREQ = 1 and ABORTP = 0 before that sample point's edge.
- **TXBUSY** = 1 means the channel is in the bus with its pending message. It is set when the channel decides to transmit (below) and cleared at the sample point where the channel loses arbitration, at the sample point of any error it detects, at the sample point of a successful transmission, when it becomes bus off, and when it enters reset mode.
- **TXROLE** = 1 means the channel is the transmitter of the current frame. It is set together with TXBUSY when the channel decides to transmit. It is cleared when the channel loses arbitration, becomes bus off, or enters reset mode, and at the sample point of the 3rd intermission bit (unless the channel decides to transmit at that same sample point). It stays 1 through error frames, overload frames and intermission after the channel's own message.

### Deciding to transmit

**Entering bus idle.** At each of the following sample points the channel enters bus idle: (a) STATE 1, the sample point that completes bus integration; (b) STATE 2, a sampled 1; (c) STATE 3, a sampled 1 as the 8th suspend bit; (d) STATE 6, a sampled 1 as the 3rd intermission bit, when the channel does not enter suspend transmission; (e) STATE 9, the sample point that completes bus-off recovery. If the start condition holds there, STATE becomes 4 and TXBUSY and TXROLE become 1: the channel sends SOF (0) from the next bit start. Otherwise STATE becomes 2 and TXROLE becomes 0.

**Frame start.** At each of the following sample points the sampled bit is the SOF of a frame: (a) STATE 2, a sampled 0; (b) STATE 3, a sampled 0; (c) STATE 6, a sampled 0 as the 3rd intermission bit; (d) STATE 4, a sampled 0. STATE becomes 5, the next bit is the first base identifier bit, the stuffing run starts with this SOF, and the CRC register starts at 0. TXROLE and TXBUSY become:
- (a): 1 if the start condition holds, else 0. A channel that becomes transmitter here did not send the SOF; it sends its first identifier bit from the next bit start.
- (b): 0. The channel receives the frame.
- (c): 1 if the start condition holds and not (TXROLE = 1 and EP = 1 before the edge), else 0. As in (a), the channel sends its first identifier bit from the next bit start.
- (d): they stay 1.

In STATE 4 a sampled 1 is a bit error (see "Error detection and signalling").

### Bits sent by the transmitter

While TXROLE = 1, at each bit start T takes the value below for the bit that begins. "Bit i" counts non-stuff bits of a field from 0.

| Next bit | T |
|---|---|
| SOF (STATE 4) | 0 |
| a stuff bit | complement of the most recent sampled bit |
| base identifier bit i (0 to 10) | TXID[28 − i] |
| bit 12 | TXID[29] if TXID[30] = 0; 1 (SRR) if TXID[30] = 1 |
| IDE | TXID[30] |
| identifier extension bit i (0 to 17) | TXID[17 − i] |
| RTR of an extended frame | TXID[29] |
| r1, r0 | 0 |
| DLC bit i (0 to 3) | TXDLC[3 − i] |
| data bit i (0 to 8N − 1) | bit 8·⌊i/8⌋ + 7 − (i mod 8) of the 64-bit value {TXDATA1, TXDATA0} |
| CRC sequence bit i (0 to 14) | bit 14 − i of the computed CRC |
| CRC delimiter, ACK delimiter, EOF bits | 1 |
| ACK slot | 1 (0 in loopback mode) |

Error flags and overload flags are sent as described in their sections. The field the channel is in, and N, follow from the sampled bits, exactly as for a receiver.

### Success and abort

- **Success.** At the sample point of the 7th EOF bit, if TXROLE = 1 and the sampled bit is 1, the transmission has succeeded: TXREQ, ABORTP and TXBUSY become 0, IRQST.TXI sets, and TEC decrements by 1 unless it is 0 (see "Fault confinement"). STATE becomes 6.
- **Retransmission.** After an error or a lost arbitration TXREQ stays 1, so the channel tries again at the next sample point where it enters bus idle or sees a frame start with the start condition.
- **CMD.ABORT** written as 1 at an edge sets ABORTP at that edge if TXREQ = 1 before the edge; otherwise it is ignored.
- At **every** edge at which ABORTP = 1 and TXBUSY = 0 before the edge, TXREQ and ABORTP become 0 and IRQST.ABI sets.

## Frame reception and filtering

A channel follows every frame whose SOF it samples as a frame start (see "Deciding to transmit"), whether or not it transmits; in STATE 0, 1 and 9 it follows no frames. A channel with TXROLE = 0 is a **receiver**. A receiver keeps T = 1 except in its ACK slot (below), its error flags and its overload flags.

At each sample point inside a frame (STATE 5) the channel processes the sampled bit (or checks it as a stuff bit) and moves to the next bit. It records the base identifier, bit 12, IDE, identifier extension, RTR, DLC and data bytes from the sampled bits. The frame's RTR value is bit 12 if IDE = 0, and the RTR bit if IDE = 1. N follows from the received DLC and RTR value.

- **CRC check.** For each of the 15 CRC sequence bits, a receiver compares the sampled bit with the corresponding bit of its computed CRC. Any mismatch is a CRC mismatch, which is signalled as a CRC error at the ACK delimiter (see "Error detection and signalling").
- **ACK.** In the ACK slot a receiver sends 0 if it found no CRC mismatch and it is not in listen-only mode; otherwise it sends 1.
- **Validity and storing.** A receiver that reaches the sample point of the 6th EOF bit with that bit sampled as 1 has received a valid frame. At that sample point, the frame is offered to the acceptance filter. In loopback mode the transmitter does the same with its own frame at the same sample point. A valid frame stays valid whatever happens at the 7th EOF bit.

### Acceptance filter

The frame's identifier word is: bits [28:18] the base identifier (first received bit in bit 28); bits [17:0] the identifier extension (first received bit in bit 17) for an extended frame and 0 for a standard frame; bit 29 the frame's RTR value; bit 30 IDE; bit 31 is 0. The frame is accepted when `((identifier word XOR ACODE) AND NOT AMASK) = 0`, using ACODE and AMASK as they are before the edge of the 6th EOF bit's sample point. ACODE and AMASK may be written at any time. A rejected frame is dropped without any status change.

### Receive FIFO

An accepted frame is pushed into the receive FIFO at that same edge: its identifier word, its received DLC (4 bits, as received, even when above 8) and its data bytes (byte 0 in RXDATA0[7:0], and so on; bytes beyond N are 0). IRQST.RXI sets.

- RXID, RXDLC, RXDATA0 and RXDATA1 show the oldest frame in the FIFO; they read 0 while the FIFO is empty. STATUS.RXCNT is the number of frames held (0 to 4).
- **CMD.RXPOP** written as 1 removes the oldest frame at that edge. It does nothing when the FIFO is empty.
- **Overrun.** If an accepted frame arrives when the FIFO holds 4 frames, it is discarded (the FIFO keeps its 4 frames) and IRQST.DOI sets; RXI does not set.
- If a push and a pop happen at the same edge, both take effect: with 4 frames held the new frame is stored (no overrun) and the count stays 4; with 0 frames held the pop does nothing and the count becomes 1.
- Entering reset mode does not change the FIFO.

## Arbitration

The **arbitration field** of the transmitter's own frame is: for TXID[30] = 0, the 11 base identifier bits and bit 12; for TXID[30] = 1, the 11 base identifier bits, bit 12 (SRR), IDE, the 18 extension bits and the RTR bit.

At the sample point of a non-stuff bit of its arbitration field, a transmitter that is sending 1 (T = 1) and samples 0 has **lost arbitration**. At that edge TXROLE and TXBUSY become 0, ALC takes the position of the bit, and IRQST.ALI sets. This is not an error: no error counter changes and no error flag is sent. The channel continues the same frame as a receiver from that bit on (the sampled 0 is the received value of that bit). TXREQ stays 1.

ALC positions: base identifier bit i → i (0 to 10); bit 12 → 11; IDE → 12; extension bit i → 13 + i (13 to 30); RTR of an extended frame → 31. ALC is overwritten at every arbitration loss and is not cleared by reading.

A stuff bit is never an arbitration bit: a recessive stuff bit sampled as dominant is a stuff error (see the next section).

## Error detection and signalling

### Error types

Errors are detected only at sample points. ECC.TYPE codes: 1 bit error, 2 stuff error, 3 form error, 4 ACK error, 5 CRC error. "T" below is the channel's transmit bit in the bit being sampled, and TXROLE is its value before the sample point's edge.

| Type | Detected at the sample point of | Condition |
|---|---|---|
| Stuff (2) | a stuff bit (any channel, including the stuff bit after the last CRC bit) | the sampled bit equals the previous sampled bit |
| Bit (1) | the SOF in STATE 4 (TXROLE = 1) | sampled 1 |
| Bit (1) | a non-stuff bit from the first base identifier bit to the last CRC sequence bit, TXROLE = 1 | sampled bit ≠ T, except T = 1 with sampled 0 in an arbitration field bit (that is a lost arbitration, see "Arbitration") |
| Bit (1) | the ACK slot, TXROLE = 0, T = 0 | sampled 1 |
| Bit (1) | an active error flag bit or an overload flag bit with T = 0 | sampled 1 |
| Form (3) | the CRC delimiter, the ACK delimiter, EOF bits 1 to 6, EOF bit 7 when TXROLE = 1, error delimiter bits 2 to 7, overload delimiter bits 2 to 7 | sampled 0 |
| ACK (4) | the ACK slot, TXROLE = 1 | sampled 1 |
| CRC (5) | the ACK delimiter, TXROLE = 0, after a CRC mismatch | sampled 1 |

No other bit causes an error. In particular a dominant EOF bit 7 is not an error for a receiver (see "Overload frames and interframe space"), and a passive error flag and the wait for a recessive bit never cause an error.

### Error signalling

At the sample point where a channel detects an error:

- ECC takes {TX = TXROLE, TYPE} and IRQST.BEI sets. ECC is overwritten at every error and is not cleared by reading.
- The error counters change as described in "Fault confinement".
- TXBUSY becomes 0.
- Unless the channel becomes bus off at this edge, STATE becomes 7 and an **error flag** begins with the next bit. The flag is **active** if EP = 0 before this edge and the channel is not in listen-only mode; otherwise it is **passive**.

An error detected in an error flag, an overload flag or a delimiter starts a new error flag in the same way.

**Active error flag:** 6 bits with T = 0. A sampled 1 in any of them is a bit error. After the sample point of the 6th flag bit the channel waits for a recessive bit.

**Passive error flag:** T = 1. Starting with the flag's first bit, the channel counts consecutive equal sampled bits (a sampled value different from the previous one restarts the count at 1). The flag ends at the sample point at which the count reaches 6; the channel then waits for a recessive bit.

**Wait for a recessive bit and error delimiter:** T = 1. At each sample point a sampled 0 keeps the channel waiting; the first sampled 1 is bit 1 of the error delimiter. Delimiter bits 2 to 8 follow with T = 1: a sampled 0 at bits 2 to 7 is a form error; a sampled 0 at bit 8 starts an overload frame (see "Overload frames and interframe space"); a sampled 1 at bit 8 ends the error frame and STATE becomes 6 (the next bit is intermission bit 1).

## Fault confinement

TEC is 9 bits (0 to 511) and REC 8 bits (0 to 255). Apart from ERRCNT writes in reset mode and PRESETn, they change only at sample points, by these rules. "Transmitter" means TXROLE = 1 before the edge and "receiver" TXROLE = 0.

1. A receiver that detects an error: REC + 1, except for a bit error in an active error flag or overload flag: REC + 8.
2. A receiver that samples 0 as the first bit after its own error flag: REC + 8. That bit is the first bit of the wait for a recessive bit: after an active flag, the 7th bit counting the flag's first bit as bit 1; after a passive flag, the bit after the one at whose sample point the flag ended. This rule does not apply after overload flags.
3. A transmitter that detects an error: TEC + 8 (this includes bit errors in active error flags and overload flags), with two exceptions:
   - (a) an ACK error while EP = 1 before the edge: no change at that edge. Instead, TEC + 8 at the first sample point inside the following passive error flag (from its first bit to the bit at which it ends, inclusive) at which the channel samples 0. If it samples no 0 during the flag, TEC does not change.
   - (b) a stuff error at a stuff bit that follows a bit of the transmitter's arbitration field (the 5th bit of the run is an arbitration field bit), with T = 1 and sampled 0: no change.
4. While waiting for a recessive bit after an error flag or an overload flag, the channel counts the consecutive sampled 0 bits, starting with the first bit of the wait. At the 8th, 16th, 24th, ... of them: TEC + 8 for a transmitter, REC + 8 for a receiver.
5. A successful transmission (see "Success and abort"): TEC − 1, unless TEC is 0.
6. A receiver that sent 0 in the ACK slot and sampled 0 there: at that sample point, REC stays 0 if it is 0, decrements by 1 if it is 1 to 127, and becomes 120 if it is 128 or more.
7. REC saturates: an increment that would exceed 255 gives 255.
8. In listen-only mode rules 1 to 6 change nothing (errors are still detected and signalled).

**Error-warning and error-passive** are the STATUS bits EW (TEC ≥ 96 or REC ≥ 96) and EP (TEC ≥ 128 or REC ≥ 128, and TEC < 256). The error flag type uses EP as it is before the edge of the detecting sample point (the protocol requires the error that makes a channel error passive to be signalled with an active flag).

**Bus off.** When an increment at a sample point makes TEC ≥ 256, at that edge the channel becomes bus off: STATE becomes 9, TXROLE and TXBUSY become 0, RECOV.RUN and RECOV.RUNS become 0, and no error flag is sent. T becomes 1 at the next bit start (the bit in progress keeps its value until then) and stays 1. TEC keeps the value it reached (256 to 263) and does not change while bus off. TXREQ and ABORTP are not changed by becoming bus off.

**Bus-off recovery.** At each sample point in STATE 9:
- a sampled 1 increments RUN; when RUN would become 11 it becomes 0 instead and RUNS increments; when RUNS would become 128, recovery completes at that sample point: TEC = 0, REC = 0, RUN = 0, RUNS = 0, and the channel enters bus idle (see "Deciding to transmit");
- a sampled 0 sets RUN to 0 and leaves RUNS unchanged (only the current run of 11 restarts).

Recovery also completes in listen-only mode. RECOV.RUN also counts bus integration (see "Modes"); RUN and RUNS are 0 in every other state.

**Counter writes.** A write to ERRCNT at an edge where MODE.RESET = 1 before the edge loads TEC from PWDATA[8:0] and REC from PWDATA[23:16]. At other edges it is ignored. Any value may be written; the error state follows from the written values.

## Overload frames and interframe space

**Intermission** (STATE 6) is 3 bits with T = 1. It follows the 7th EOF bit when that bit is sampled 1, and the 8th bit of an error or overload delimiter when that bit is sampled 1. At its sample points:
- intermission bit 1 or 2 sampled 0: overload condition (below);
- intermission bit 3 sampled 0: frame start (see "Deciding to transmit", case (c));
- intermission bit 3 sampled 1: if TXROLE = 1 and EP = 1 before the edge, the channel enters **suspend transmission**: STATE becomes 3 and TXROLE becomes 0. Otherwise it enters bus idle (case (d)).

**Suspend transmission** (STATE 3) is 8 bits with T = 1, counted from the bit after intermission bit 3. A sampled 0 at any of them is a frame start in which the channel is a receiver (case (b)). A sampled 1 at the 8th enters bus idle (case (c)).

**Bus idle** (STATE 2): T = 1 until the channel decides to transmit.

**Overload conditions.** At these sample points the channel starts an overload frame:
- intermission bit 1 or 2 sampled 0;
- EOF bit 7 sampled 0 by a receiver (TXROLE = 0) (this does not undo what happened at EOF bit 6);
- bit 8 of an error delimiter or of an overload delimiter sampled 0.

At that edge STATE becomes 8 and IRQST.OVI sets; no error counter changes and nothing is captured in ECC. The **overload flag** begins with the next bit: 6 bits with T = 0 (T = 1 in listen-only mode). While T = 0, a sampled 1 in a flag bit is a bit error. After the sample point of the 6th flag bit the channel waits for a recessive bit and then sends an **overload delimiter**, exactly like the wait and error delimiter after an error flag: delimiter bits 2 to 7 sampled 0 are form errors, bit 8 sampled 0 starts another overload frame, bit 8 sampled 1 leads to intermission. Fault confinement rule 4 applies to the wait; rule 2 does not.

The channel never requests an overload frame for an internal reason (its receive FIFO never delays the bus). The protocol limit of two consecutive overload frames applies only to such internally requested frames, so the overload frames above are started every time their condition occurs.

## Modes

MODE bits: [0] RESET, [1] LISTEN, [2] LOOPBACK. A write to MODE always loads RESET from PWDATA[0]. It loads LISTEN and LOOPBACK from PWDATA[1] and PWDATA[2] only at an edge where RESET = 1 before the edge; at other edges they keep their values.

| RESET | LOOPBACK | LISTEN | Mode |
|---|---|---|---|
| 1 | x | x | reset mode |
| 0 | 0 | 0 | normal |
| 0 | 0 | 1 | listen-only |
| 0 | 1 | x | loopback (LISTEN has no effect) |

### Reset mode

The channel is in reset mode after PRESETn. Writing RESET = 1 while RESET = 0 **enters** reset mode at that edge:
- STATE becomes 0, T becomes 1, and TXREQ, ABORTP, TXBUSY, TXROLE, RECOV.RUN and RECOV.RUNS become 0;
- the prescaler stops at 0;
- that edge is not a quantum edge, even if the prescaler would have made it one: nothing that this document attributes to quantum edges, sample points or bit starts happens at it (no counter change, no ECC or ALC capture, no FIFO push, and none of RXI, TXI, DOI, ALI, BEI, OVI sets); any frame in progress is abandoned, and bus-off recovery progress is discarded. The abort rule and the EWI, EPI, BOI rules (see "Interrupts") still apply at that edge;
- the receive FIFO, TEC, REC, ECC, ALC, IRQST, IRQEN, ACODE, AMASK, BTR and the transmit buffer keep their values.

In reset mode only BTR, ERRCNT, LISTEN and LOOPBACK can be changed in addition to the registers that are writable at any time. CMD.TXREQ is ignored; CMD.ABORT and CMD.RXPOP follow their normal rules.

Writing RESET = 0 while RESET = 1 **leaves** reset mode at that edge (edge L): the first time quantum starts in cycle L as the SYNC_SEG of a bit (see "Bit timing and synchronization"). If BO = 1, STATE becomes 9 and bus-off recovery starts from RUN = 0, RUNS = 0. Otherwise STATE becomes 1 (bus integration) with RUN = 0.

Writing RESET = 1 while in reset mode, or RESET = 0 while out of reset mode, changes nothing but the bits described above.

### Bus integration

In STATE 1, T = 1. At each sample point a sampled 1 increments RECOV.RUN and a sampled 0 sets it to 0. At the sample point of the 11th consecutive sampled 1 (RUN was 10), RUN becomes 0 and the channel enters bus idle (case (a)).

### Listen-only mode

- T is always 1: the channel never sends a dominant bit (no SOF, no ACK, no active error flag, no overload flag bits).
- CMD.TXREQ is ignored.
- Every error flag it starts is passive. Its overload flags have T = 1 and are never checked for bit errors.
- Fault confinement rules 1 to 6 change nothing.
- It follows and checks frames, and stores valid accepted frames in its FIFO, as in normal mode (but sends 1 in the ACK slot).

### Loopback mode

- `canN_tx_o` is 1; the channel does not drive the shared bus.
- The channel's bus view in cycle n is its own T in cycle n − 2 (two flops that are 1 after reset), instead of the shared bus view. It does not see the shared bus, `can_rx_i` or the other channel.
- As transmitter it sends 0 in its own ACK slot.
- At the sample point of the 6th EOF bit of its own frame (sampled 1) it offers that frame to its acceptance filter and FIFO like a receiver.
- The error counters work as in normal mode.

## Interrupts

IRQST bits (all reset to 0):

| Bit | Name | Sets at the edge at which |
|---|---|---|
| 0 | RXI | a frame is pushed into the receive FIFO |
| 1 | TXI | a transmission succeeds |
| 2 | ABI | a transmit request is cancelled by an abort |
| 3 | DOI | an accepted frame is discarded because the FIFO is full (overrun) |
| 4 | ALI | the channel loses arbitration |
| 5 | BEI | the channel detects an error |
| 6 | EWI | see below (STATUS.EW changed) |
| 7 | EPI | see below (STATUS.EP changed) |
| 8 | BOI | see below (STATUS.BO changed) |
| 9 | OVI | the channel detects an overload condition |

For EWI, EPI and BOI the channel keeps a copy of EW, EP and BO (reset value 0) that takes the current status value at every edge. At every edge at which a status bit differs from its copy (both as they are before the edge), the corresponding interrupt bit sets. A status change caused by an ERRCNT write sets these bits too.

An IRQST bit stays 1 until software writes 1 to it. If a bit's set condition and a write of 1 to that bit occur at the same edge, the bit is 1 after the edge. Writing 0 to a bit has no effect.

IRQSUM bit c = OR over the 10 bits of (IRQST AND IRQEN) of channel c. IRQ = IRQSUM[0] OR IRQSUM[1]. Both are combinational from the registers.

## Simultaneous events

The rules above already decide every combination; for reference, these are the cases where two of them meet at one edge:

- A CMD.TXREQ or a transmit buffer write at an edge at which TXREQ clears (success or abort) is ignored, because TXREQ = 1 before the edge.
- A CMD.ABORT at an edge at which ABORTP is cleared (success or abort) has no effect: ABORTP is 0 after the edge.
- One CMD write with TXREQ = 1 and ABORT = 1 while TXREQ = 0 sets TXREQ and ignores ABORT. One CMD write may combine RXPOP with either command; each acts independently.
- A FIFO push and a CMD.RXPOP at the same edge: see "Receive FIFO".
- An IRQST set condition and a write of 1 to that bit at the same edge: the bit is 1.
- ACODE or AMASK written at the edge of a 6th EOF bit sample point: the filter uses the old values.
- Entering reset mode at an edge that would be a quantum edge: see "Reset mode" (the quantum edge does not happen). The abort rule is not part of the bus logic: if ABORTP = 1 and TXBUSY = 0 before an edge that enters reset mode, ABI still sets at that edge.
