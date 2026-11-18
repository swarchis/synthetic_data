# gen_can: dual-channel CAN 2.0B controller with APB interface

Two independent classical CAN 2.0B controllers (channel 0 and channel 1; no CAN FD) behind one APB3 slave port. Each channel sends and receives standard (11-bit identifier) and extended (29-bit identifier) data and remote frames, has one transmit buffer with abort, a 4-entry receive FIFO, one acceptance code/mask filter, programmable bit timing, transmit and receive error counters with error-warning, error-passive and bus-off states, arbitration-lost capture, and reset, normal, listen-only and loopback modes. Both channels and the external pin `can_rx_i` are connected inside the block to one modeled wired-AND bus.

The file `gen_r4_fable.v` contains `gen_can` (top: APB decode, the bus, IRQ), `gen_can_chan` (one channel; instantiated twice), `gen_can_sync` (input synchronizer), `gen_can_btl` (bit timing), `gen_can_bsp` (frame handling and fault confinement) and `gen_can_fifo` (receive FIFO). Tests use only the top-level ports.

## Conventions

- An **edge** is a rising edge of PCLK. "X changes at edge E" means X has its new value in the cycle that follows E. Edges are written E, E+1, E+2, ...
- Levels: 1 = **recessive**, 0 = **dominant**.
- The two channels are identical. Everything below describes one channel; `canN_tx_o` is that channel's pin.
- Bits and fields inside a frame are counted from 1 unless a different origin is stated ("the 6th EOF bit" is the 6th of the 7 EOF bits).

## Ports (gen_can)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock for everything. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: every register takes its reset value as soon as PRESETn falls and holds it while PRESETn = 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [11:2] are decoded; bits [31:12] and [1:0] are ignored. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt request (see "Interrupts"). Reset value 0. |
| can0_tx_o | out | 1 | Channel 0 transmit pin, 1 = recessive. Reset value 1. |
| can1_tx_o | out | 1 | Channel 1 transmit pin, 1 = recessive. Reset value 1. |
| can_rx_i | in | 1 | The level driven by every other node on the bus, 1 = recessive. |

## APB writes and reads

- **Write:** a write happens at the edge that ends a cycle with PSEL = 1, PENABLE = 1 and PWRITE = 1. The register selected by PADDR[11:2] takes PWDATA according to its access rules. Writes to unmapped addresses, to read-only registers and to reserved bits do nothing. There is no error response.
- **Read data:** PRDATA is combinational and depends only on PADDR[11:2] and the current register values, in every cycle (whether or not a transfer is in progress). Unmapped addresses, write-only registers and reserved bits read as 0.
- **Read transfer:** a cycle with PSEL = 1, PENABLE = 1 and PWRITE = 0. Only the ALC register has a read side effect; it happens at the edge that ends that cycle.

## Register map

PADDR[11:8] selects the block: 0 = channel 0, 1 = channel 1, 2 = global registers, 3 to 15 = unmapped. A channel register is at `0x100 × channel + offset`.

| Offset | Name | Access | Reset value | Meaning |
|---|---|---|---|---|
| 0x00 | MODE | RW | 0x00000001 | Mode control. |
| 0x04 | CMD | W | (reads 0) | Commands. |
| 0x08 | STATUS | R | 0x00000080 | Status. |
| 0x0C | BTR | RW, writable only in reset mode | 0x00011300 | Bit timing. |
| 0x10 | ERRCNT | R, writable only in reset mode | 0x00000000 | Error counters. |
| 0x14 | ALC | R, read clears VALID | 0x00000000 | Arbitration-lost capture. |
| 0x18 | INTF | R, write 1 to clear | 0x00000000 | Interrupt flags. |
| 0x1C | INTE | RW | 0x00000000 | Interrupt enables. |
| 0x20 | ACODE | RW | 0x00000000 | Acceptance code. |
| 0x24 | AMASK | RW | 0x00000000 | Acceptance mask. |
| 0x28 | TXID | RW, writable only while TXPEND = 0 | 0x00000000 | Transmit identifier and frame type. |
| 0x2C | TXDLC | RW, writable only while TXPEND = 0 | 0x00000000 | Transmit data length code. |
| 0x30 | TXD0 | RW, writable only while TXPEND = 0 | 0x00000000 | Transmit data bytes 0 to 3. |
| 0x34 | TXD1 | RW, writable only while TXPEND = 0 | 0x00000000 | Transmit data bytes 4 to 7. |
| 0x38 | RXID | R | 0x00000000 | Oldest FIFO entry: identifier and frame type. |
| 0x3C | RXDLC | R | 0x00000000 | Oldest FIFO entry: data length code. |
| 0x40 | RXD0 | R | 0x00000000 | Oldest FIFO entry: data bytes 0 to 3. |
| 0x44 | RXD1 | R | 0x00000000 | Oldest FIFO entry: data bytes 4 to 7. |
| 0x48 | ERRCAP | R | 0x00000000 | Last error. |

Offsets 0x4C to 0xFC of a channel are unmapped.

Global registers:

| Address | Name | Access | Reset value | Meaning |
|---|---|---|---|---|
| 0x200 | GINT | R | 0x00000000 | Bit 0: channel 0 has an enabled interrupt flag set (OR of INTF AND INTE of channel 0). Bit 1: the same for channel 1. Combinational from the current INTF and INTE. |
| 0x204 | VERSION | R | 0x43414E32 | Constant. |

Addresses 0x208 to 0x2FC are unmapped.

"Writable only in reset mode" means: the write takes effect only if MODE.RM was 1 before the write edge; otherwise it is ignored. "Writable only while TXPEND = 0" means: the write is ignored if STATUS.TXPEND was 1 before the write edge.

### MODE (0x00)

| Bits | Name | Meaning |
|---|---|---|
| 0 | RM | Reset mode. Every write sets RM to PWDATA[0]. Reset value 1. |
| 1 | LOM | Listen-only mode. |
| 2 | LBM | Loopback mode. |
| 3 | OVLEN | Request overload frames while the receive FIFO is full (see "Overload frames"). |
| 31:4 | | Reserved. |

LOM, LBM and OVLEN take PWDATA[3:1] only if RM was 1 before the write edge (the same write may clear RM); otherwise they keep their values. See "Modes".

### CMD (0x04, write only)

| Bits | Name | Meaning |
|---|---|---|
| 0 | TXREQ | Request transmission of the transmit buffer (see "Transmit request and abort"). |
| 1 | ABORT | Abort the pending transmit request. |
| 2 | RXREL | Release (remove) the oldest receive FIFO entry. Ignored when the FIFO is empty. |
| 31:3 | | Ignored. |

Several bits may be written at once; each acts on the state before the write edge.

### STATUS (0x08, read only)

| Bits | Name | Meaning |
|---|---|---|
| 0 | RXNE | Receive FIFO not empty (RXLVL != 0). |
| 1 | RXFULL | Receive FIFO full (RXLVL = 4). |
| 2 | TXPEND | A transmit request is pending. |
| 3 | ABTPEND | An abort was requested during a transmission attempt and is waiting for the attempt to end. |
| 4 | TXACT | A transmission attempt is in progress. |
| 5 | TXROLE | The channel is transmitter (see "Transmitter and receiver"). |
| 6 | IDLE | FSTATE = IDLE. |
| 7 | RXIN | The channel's synchronized input level: in the cycle that ends at edge E it shows L(E) (see "The bus and the input path"). Reset value 1. |
| 8 | EWARN | Error warning: TEC >= 96 or REC >= 96. |
| 9 | EPASS | Error passive: TEC >= 128 or REC >= 128. |
| 10 | BOFF | Bus off: TEC >= 256. |
| 11 | | Reserved. |
| 14:12 | RXLVL | Number of entries in the receive FIFO, 0 to 4. |
| 15 | | Reserved. |
| 19:16 | FSTATE | Frame state (see "Frame states"). |
| 31:20 | | Reserved. |

EWARN, EPASS and BOFF are plain comparisons of the current counter values, in every mode.

### BTR (0x0C)

| Bits | Name | Meaning |
|---|---|---|
| 7:0 | BRP | A time quantum is BRP + 1 PCLK cycles (1 to 256). |
| 10:8 | PROP | PROP_SEG = PROP + 1 quanta (1 to 8). |
| 11 | | Reserved. |
| 14:12 | PS1 | PHASE_SEG1 = PS1 + 1 quanta (1 to 8). |
| 15 | | Reserved. |
| 18:16 | PS2 | PHASE_SEG2 = PS2 + 1 quanta (1 to 8). |
| 19 | | Reserved. |
| 21:20 | SJW | SJW = SJW + 1 quanta (1 to 4). |
| 31:22 | | Reserved. |

Reset value 0x00011300: BRP = 0, PROP_SEG = 4, PHASE_SEG1 = 2, PHASE_SEG2 = 2, SJW = 1 (a 9-cycle bit).

### ERRCNT (0x10)

| Bits | Name | Meaning |
|---|---|---|
| 8:0 | TEC | Transmit error counter, 0 to 511. |
| 15:9 | | Reserved. |
| 23:16 | REC | Receive error counter, 0 to 255. |
| 30:24 | RCVCNT | Bus-off recovery progress (see "Bus off and recovery"). Read only. |
| 31 | | Reserved. |

A write in reset mode sets TEC = PWDATA[8:0] and REC = PWDATA[23:16]. Any 9-bit TEC value may be written, including values of 256 and above.

### ALC (0x14)

| Bits | Name | Meaning |
|---|---|---|
| 4:0 | POS | Position of the most recent arbitration loss (see "Arbitration"). |
| 6:5 | | Reserved. |
| 7 | VALID | Set at every arbitration loss. Cleared at the edge that ends a read transfer of ALC. If an arbitration loss happens at that same edge, VALID is 1 after it and POS is the new position. |
| 31:8 | | Reserved. |

POS keeps its value when VALID is cleared.

### INTF (0x18) and INTE (0x1C)

Ten flags, bits 9:0 (see "Interrupts"). Bits 31:10 are reserved.

### ACODE (0x20), AMASK (0x24), TXID (0x28), RXID (0x38)

All four use the same 31-bit layout:

| Bits | Name | Meaning |
|---|---|---|
| 28:0 | ID | Identifier. An extended identifier uses all 29 bits (bit 28 is sent first). A standard identifier is in bits 28:18 (bit 28 is sent first); bits 17:0 are not sent, and are 0 in RXID. |
| 29 | RTR | 1 = remote frame, 0 = data frame. |
| 30 | IDE | 1 = extended frame, 0 = standard frame. |
| 31 | | Reserved. |

### TXDLC (0x2C), RXDLC (0x3C)

Bits 3:0: the 4-bit data length code, sent and stored as it is (0 to 15). Bits 31:4 are reserved.

### TXD0, TXD1 (0x30, 0x34), RXD0, RXD1 (0x40, 0x44)

Data byte k (k = 0 is the first byte on the bus) is bits [8k+7 : 8k] of the 64-bit value {D1, D0}: byte 0 is D0[7:0], byte 3 is D0[31:24], byte 4 is D1[7:0], byte 7 is D1[31:24].

RXID, RXDLC, RXD0 and RXD1 show the oldest FIFO entry. They all read 0 while the FIFO is empty.

### ERRCAP (0x48)

| Bits | Name | Meaning |
|---|---|---|
| 2:0 | TYPE | Type of the most recent error: 0 = none since reset, 1 = bit, 2 = stuff, 3 = form, 4 = ACK, 5 = CRC. |
| 3 | TX | Value of STATUS.TXROLE just before the edge at which that error was detected. |
| 31:4 | | Reserved. |

Only PRESETn clears ERRCAP.

## The bus and the input path

- Each channel has a **transmit level** TXL (1 = recessive). Its pin is `canN_tx_o` = TXL when LBM = 0, and constant 1 when LBM = 1. TXL changes only at edges, so the pins change only just after edges.
- The **bus level** is combinational: `bus = can0_tx_o AND can1_tx_o AND can_rx_i`.
- Each channel reads its input through two registers in series (both reset to 1). At every edge the first register takes the bus level (LBM = 0) or the channel's own TXL (LBM = 1), and the second register takes the first.
- **L(E)**, the input level a channel uses at edge E, is the value of its second register just before E. So L(E) is the value its input had just before edge E−2: a level present on `can_rx_i` at edge E−2 is used at edge E, and a change of a pin made at edge B (visible on the pin after B) is first used, by both channels, at edge B+3.

The loop delay must be covered by the propagation segment: PROP_SEG × (BRP + 1) >= 4 PCLK cycles is required for the two channels to exchange frames correctly. The block does not check this; every configuration behaves exactly as the rules below say.

## Bit timing and synchronization

**Quanta.** A time quantum is BRP + 1 PCLK cycles. The quantum counter runs only outside reset mode and is never restarted by a synchronization: if W is the edge at which reset mode ends (the MODE write that clears RM), the **quantum ticks** are the edges W + k × (BRP + 1), k = 1, 2, 3, ... Everything in this section happens at quantum ticks. The quantum that ends at a tick T is "the quantum of T".

**Bit time.** A bit is SYNC_SEG (1 quantum), then TSEG1 = PROP_SEG + PHASE_SEG1 quanta, then PHASE_SEG2 quanta. The **sample point** is the tick that ends the last quantum of TSEG1; the bit value is L(S) at that edge S. The **bit boundary** is the tick that ends the last quantum of PHASE_SEG2; the next quantum is the SYNC_SEG of the next bit. The quantum that follows W is the SYNC_SEG of a bit.

**Transmit timing.** The channel decides at each sample point which level it sends in the next bit. TXL takes that level at the following bit boundary B (so the pin shows it in the cycle after B) and keeps it until the next bit boundary. Two events change TXL at other times: entering reset mode and becoming bus off both set TXL to 1 at once (see "Modes" and "Bus off and recovery").

**Edge detection.** At a tick T an edge is detected when all of these hold:
- L(T) = 0;
- L was 1 at the previous tick (taken as 1 if there was no tick since reset mode ended);
- the bit value at the most recent sample point was 1 (taken as 1 if there was no sample point since reset mode ended);
- no synchronization was performed since the most recent sample point (or since reset mode ended).

The edge is taken to lie in the quantum of T. Its **phase error** e, in quanta, is:
- e = 0 if the quantum of T is SYNC_SEG;
- e = +k if it is the k-th quantum of TSEG1 (k = 1 for the quantum right after SYNC_SEG);
- e = −(r + 1) if it is a quantum of PHASE_SEG2 and r more quanta of PHASE_SEG2 would follow it (r = 0 for the last quantum of the bit).

**Ignored edges.** If e > 0 and the channel's TXL is 0 at T, the edge is ignored: nothing changes, and it does not count as a synchronization.

**Synchronization.** Any other detected edge performs a synchronization (it counts as the one synchronization allowed before the next sample point even when e = 0). Whether it is a hard synchronization or a resynchronization depends on the frame state at T:
- **Hard synchronization** when FSTATE is INTEG, IDLE or SUSP; when FSTATE is INTER and two intermission bits have already been sampled; and when FSTATE is SOF and TXL is still 1 (the channel has decided to send a start of frame but has not reached the bit boundary where it starts).
- **Resynchronization** in every other case.

Effect:
- Hard synchronization, or resynchronization with |e| <= SJW: the bit restarts with the quantum of T as its SYNC_SEG. The quantum after T is the first quantum of TSEG1. If e < 0, T is the bit boundary. If e > 0 there is no bit boundary at T; the sample point of the current bit moves e quanta later. If e = 0 nothing moves.
- Resynchronization with e > SJW: TSEG1 of this bit is SJW quanta longer (the sample point moves SJW quanta later).
- Resynchronization with e < −SJW: PHASE_SEG2 of this bit is SJW quanta shorter: r − SJW quanta of PHASE_SEG2 follow T instead of r. If that number is 0, T is the bit boundary.

If the quantum of T is the last quantum of TSEG1 and a synchronization with e > 0 is performed at T, T is not a sample point (the sample point has moved later).

**Limits.** All field values are accepted and used as written; nothing is clamped or checked. SJW may be larger than PHASE_SEG1 or PHASE_SEG2; the rules above still apply literally. The shortest bit is 4 quanta of 1 cycle (BRP = 0, PROP = PS1 = PS2 = 0), the longest 25 quanta of 256 cycles. The information processing time is 0.

## Frame format and coding

Bits are sent in this order. "D" = dominant, "R" = recessive.

| Field | Standard frame | Extended frame |
|---|---|---|
| Start of frame (SOF) | 1 bit, D | 1 bit, D |
| Arbitration field | ID[28:18] (11 bits, bit 28 first), RTR | ID[28:18], SRR (sent R), IDE (R), ID[17:0] (18 bits, bit 17 first), RTR |
| Control field | IDE (D), r0 (sent D), DLC[3:0] (bit 3 first) | r1 (sent D), r0 (sent D), DLC[3:0] |
| Data field | 0 to 8 bytes, byte 0 first, each byte bit 7 first | the same |
| CRC sequence | 15 bits, bit 14 first | the same |
| CRC delimiter | 1 bit, R | the same |
| ACK slot | 1 bit: the transmitter sends R | the same |
| ACK delimiter | 1 bit, R | the same |
| End of frame (EOF) | 7 bits, R | the same |

- RTR = D is a data frame, RTR = R a remote frame. A data frame carries min(DLC, 8) data bytes; a remote frame carries none, whatever its DLC.
- **Bit stuffing** covers the bits from SOF through the last bit of the CRC sequence (the "stuffed part"). Whenever five consecutive bits of equal value have been sent in the stuffed part (stuff bits count, SOF counts), the transmitter inserts one bit of the opposite value. This also applies when the fifth equal bit is the last bit of the CRC sequence: the stuff bit is then sent between the CRC sequence and the CRC delimiter. A stuff bit belongs to the same field as the bit before it. The CRC delimiter, ACK slot, ACK delimiter, EOF, error and overload frames and the interframe space are not stuffed.
- **CRC:** a 15-bit register starts at 0 at SOF. For every bit from SOF through the last data-field bit (the last DLC bit if there is no data), stuff bits excluded: `next = bit XOR crc[14]`; the register shifts left by one (bit 0 becomes 0); if `next` = 1 it is XORed with 0x4599. The CRC sequence is the register value after the last of those bits.
- **Receiving:** r1 and r0 are accepted at any value. SRR is accepted at any value (it is still a stuffed bit and takes part in arbitration). Only the IDE bit decides the format: IDE = D means standard (the bit before it was RTR), IDE = R means extended. A received DLC above 8 means 8 data bytes.

## Frame states

STATUS.FSTATE names the field to which the bit sampled at the **next** sample point belongs. It changes only at sample points, when reset mode is entered, and at PRESETn.

| FSTATE | Name | The next sampled bit is |
|---|---|---|
| 0 | INTEG | a bit while the channel waits to join the bus: after reset mode and during bus-off recovery. Also the value in reset mode. |
| 1 | IDLE | a bus-idle bit. |
| 2 | SOF | the channel's own start-of-frame bit. |
| 3 | FRAME | a bit of the stuffed part after SOF (first identifier bit through the CRC sequence, stuff bits included). |
| 4 | CRCD | the CRC delimiter. |
| 5 | ACK | the ACK slot. |
| 6 | ACKD | the ACK delimiter. |
| 7 | EOF | one of the 7 EOF bits. |
| 8 | INTER | one of the 3 intermission bits. |
| 9 | SUSP | one of the 8 suspend-transmission bits. |
| 10 | EFLAG | a bit of the channel's error flag. |
| 11 | OFLAG | a bit of the channel's overload flag. |
| 12 | EWAIT | a bit after the channel's error or overload flag, while it waits for a recessive bit. |
| 13 | EDELIM | one of bits 2 to 8 of an error or overload delimiter. |

Unless a rule says otherwise, the channel sends recessive.

**Integration.** In INTEG with BOFF = 0 the channel counts consecutive recessive sampled bits; a dominant bit sets the count to 0. At the sample point of the 11th consecutive recessive bit FSTATE becomes IDLE. (With BOFF = 1 see "Bus off and recovery".)

**Start of frame.** A dominant bit sampled in one of the following situations is a start of frame. FSTATE becomes FRAME and the next bit is the first identifier bit:

| Situation | The channel is |
|---|---|
| FSTATE = SOF (its own SOF) | transmitter. |
| FSTATE = IDLE | transmitter if a request is ready (defined in "Transmit request and abort"), otherwise receiver. |
| FSTATE = INTER, 3rd intermission bit | transmitter if a request is ready and the channel does not owe a suspend period (see "Interframe space"), otherwise receiver. |
| FSTATE = SUSP (any of the 8 bits) | receiver. |

A channel that becomes transmitter this way without having sent SOF sends its first identifier bit in the next bit, like every other transmitter.

**Start decision.** At a sample point where the channel samples recessive in IDLE, at the 3rd intermission bit when it does not owe a suspend period, or at the 8th suspend bit: if a request is ready, FSTATE becomes SOF, the channel becomes transmitter and sends dominant in the next bit; otherwise FSTATE becomes IDLE. At the sample point of its own SOF bit the channel must sample dominant (otherwise see "Error detection").

## Transmitter and receiver

STATUS.TXROLE shows the channel's role. It becomes 1 at a start decision and at a start of frame in which the channel is transmitter. It becomes 0:
- at a start of frame in which the channel is receiver;
- at the sample point where the channel loses arbitration;
- at the sample point of a recessive 3rd intermission bit, unless a start decision is taken at that same sample point;
- when the channel becomes bus off, and when reset mode is entered.

Between those events TXROLE keeps its value, through error frames, overload frames and the first intermission bits. "Transmitter" and "receiver" in the rules below mean TXROLE = 1 and TXROLE = 0 just before the sample point in question.

STATUS.TXACT marks a **transmission attempt**. It becomes 1 together with TXROLE (start decision, or start of frame as transmitter). It becomes 0 at the first of: the sample point of the 7th EOF bit sampled recessive (success); the sample point where arbitration is lost; a sample point where the channel detects an error; bus off; entering reset mode.

## Frame transmission

A transmitter sends the frame built from its transmit buffer: TXID.IDE selects the format, TXID.ID and TXID.RTR fill the arbitration field, TXDLC is the DLC, and the data field is the first min(TXDLC, 8) bytes of {TXD1, TXD0} for a data frame and empty for a remote frame. The buffer cannot change during an attempt (see below).

- After the last bit of the stuffed part the transmitter sends a recessive CRC delimiter, a recessive ACK slot (dominant in loopback mode, see "Modes"), a recessive ACK delimiter and 7 recessive EOF bits.
- **Success:** the transmission is successful at the sample point S of the 7th EOF bit if that bit is recessive and no error was detected before. At S: TXACT = 0, TXPEND = 0, ABTPEND = 0, INTF.TXI is set, and TEC decrements (see "Fault confinement").
- **Failure:** an attempt fails at the sample point where the channel loses arbitration or detects an error. Unless an abort is in effect (below), TXPEND stays 1 and the same buffer is sent again: the request is ready again at every later start decision and start of frame, without limit.

### Transmit request and abort

**TXREQ.** A CMD write with TXREQ = 1 at edge E sets TXPEND at E if, before E, TXPEND = 0, STATUS.BOFF = 0 and MODE.RM = 0. Otherwise it is ignored. It is also ignored if the channel becomes bus off at E.

**Ready.** A request is **ready** at a sample point S when TXPEND was 1 before S, no CMD write with ABORT = 1 happens at S, and LOM = 0. A request written at S itself is not ready at S. Requests are only looked at in the situations listed under "Start of frame" and "Start decision".

**ABORT.** A CMD write with ABORT = 1 at edge E does nothing if TXPEND was 0 before E. Otherwise:
- If TXACT was 0 before E: TXPEND becomes 0 at E and INTF.ABTI is set at E.
- If TXACT was 1 before E and the attempt does not end at E: ABTPEND becomes 1 at E.
- If TXACT was 1 before E and the attempt fails at E: TXPEND = 0 at E and INTF.ABTI is set at E.
- If TXACT was 1 before E and the attempt succeeds at E: the success rules apply; ABTI is not set.

**End of an attempt with ABTPEND = 1.** If it succeeds, the success rules apply (ABTPEND = 0, ABTI not set). If it fails, at that sample point TXPEND = 0, ABTPEND = 0 and INTF.ABTI is set; the frame is not sent again.

**Bus off and reset mode.** When the channel becomes bus off, and when reset mode is entered, TXPEND and ABTPEND become 0 at that edge and neither TXI nor ABTI is set, even if an ABORT is written or an attempt fails at that same edge.

**TXREQ and ABORT in one write.** With TXPEND = 0 before the write the request is set and the abort does nothing. With TXPEND = 1 the request is ignored and the abort acts.

**Buffer lock.** Writes to TXID, TXDLC, TXD0 and TXD1 are ignored if TXPEND was 1 before the write edge.

## Frame reception and filtering

Every channel that is receiver of a frame decodes it; so does a transmitter in loopback mode (its own frame).

- **CRC check.** The receiver computes the CRC over the received bits (same rule as the transmitter) and compares it with the received CRC sequence. The result is known at the sample point of the last CRC bit.
- **Acknowledge.** At the sample point of a recessive CRC delimiter, a receiver whose CRC check passed and whose LOM is 0 decides to send a dominant ACK slot. It sends it whether or not the frame passes its acceptance filter. A receiver whose CRC check failed sends a recessive ACK slot.
- **Validity.** The frame is valid for a receiver at the sample point S of the 6th EOF bit, if that bit is recessive and the receiver detected no error before. (In loopback mode the transmitter's own frame is valid at the sample point S of the 7th EOF bit, when the transmission is successful.)
- **Acceptance filter.** At S the frame is described by the 31-bit word {IDE, RTR, ID[28:0]} in the layout of ACODE (for a standard frame ID[17:0] = 0; RTR is the frame's RTR bit, never SRR). It is accepted when `(word XOR ACODE) AND AMASK` is 0 in all 31 bits, with the ACODE and AMASK values from before S. AMASK = 0 accepts every frame. A frame that is not accepted is dropped silently.
- **Store.** An accepted frame is stored at S as the newest FIFO entry if RXLVL was below 4 before S; INTF.RXI is set at S. The entry holds ID, RTR, IDE, the DLC as received, and the data bytes; data bytes the frame did not carry are 0.
- **Overrun.** If RXLVL was 4 before S, the accepted frame is lost and INTF.OVRI is set at S. This is so even when an RXREL is written at S (the release still removes the oldest entry).
- **Release.** A CMD write with RXREL = 1 at edge E removes the oldest entry if RXLVL was above 0 before E. If a frame is stored at the same edge, both happen and RXLVL does not change. With RXLVL = 0 before E the release is ignored (a frame stored at E stays).
- The FIFO is emptied only by PRESETn. Entering reset mode keeps its contents.

## Arbitration

The arbitration field is the identifier and RTR bit of a standard frame, and the identifier, SRR, IDE and RTR bits of an extended frame.

A transmitter that sent a recessive bit which is not a stuff bit in the arbitration field of its frame, and samples dominant at the sample point S of that bit, has lost arbitration. At S:
- TXROLE = 0 and TXACT = 0 (the attempt fails; see "Frame transmission");
- INTF.ALI is set, ALC.VALID = 1 and ALC.POS is the number of arbitration-field bits, stuff bits not counted, that came before the lost bit: ID[28] is 0, ID[18] is 10, RTR of a standard frame and SRR of an extended frame are 11, IDE is 12, ID[17] is 13, ID[0] is 30, RTR of an extended frame is 31;
- no error counter changes and no error is signalled.

From the next bit on the channel sends recessive and is a receiver of the frame in progress, with everything that follows from being a receiver; the bits up to and including the lost one count as received.

## Error detection and signalling

At a sample point S the channel compares the sampled bit with what the frame state allows. "Sent" is the channel's TXL during that bit. These are all the checks; a situation not listed is not an error.

| # | Situation at S | Result |
|---|---|---|
| 1 | The channel sent dominant and samples recessive (own SOF, a transmitter's frame bit, an ACK slot it drives, an active error flag, an overload flag) | bit error |
| 2 | Transmitter, FSTATE = FRAME, sent recessive, samples dominant, the bit is not a stuff bit and lies in the arbitration field | arbitration lost (not an error) |
| 3 | Transmitter, FSTATE = FRAME, sent a recessive stuff bit that belongs to the arbitration field, samples dominant | stuff error |
| 4 | Transmitter, FSTATE = FRAME, sent recessive, samples dominant, outside the arbitration field (stuff bit or not) | bit error |
| 5 | Receiver, FSTATE = FRAME: the bit is the 6th consecutive bit of equal value in the stuffed part | stuff error |
| 6 | CRC delimiter sampled dominant | transmitter: bit error; receiver: form error |
| 7 | ACK slot: a transmitter that sent recessive samples recessive | ACK error |
| 8 | ACK delimiter sampled dominant | transmitter: bit error; receiver: form error |
| 9 | ACK delimiter sampled recessive, receiver whose CRC check failed | CRC error |
| 10 | EOF bit sampled dominant | transmitter (any of the 7 bits): bit error; receiver, bits 1 to 6: form error; receiver, bit 7: no error (see "Overload frames") |
| 11 | FSTATE = EDELIM, one of delimiter bits 2 to 7 sampled dominant | form error |

A stuff bit in the arbitration field is a stuff bit that follows an arbitration-field bit (the stuff bit after the last RTR bit included).

**At the sample point S of an error:**
- INTF.ERRI is set and ERRCAP takes the error type and the role (TXROLE before S);
- the error counters change as "Fault confinement" says;
- TXACT = 0 (a transmission attempt fails);
- FSTATE = EFLAG, and the channel's error flag starts with the next bit. The flag is **passive** if STATUS.EPASS was 1 before S or LOM = 1; otherwise it is **active**.

The last item does not apply if the channel becomes bus off at S.

**Active error flag.** The channel sends 6 dominant bits. A recessive sample in one of them is a bit error (row 1): the rules above apply again and a new flag starts with the next bit.

**Passive error flag.** The channel sends recessive bits and counts consecutive sampled bits of equal value, starting with 1 at the flag's first bit; a bit that differs from the one before it restarts the count at 1. The flag is complete at the sample point where the count reaches 6. Nothing sampled during a passive flag is an error.

**After the flag.** At the sample point of the flag's last bit FSTATE becomes EWAIT. The channel sends recessive. Each dominant bit sampled in EWAIT keeps it there. The first recessive bit sampled in EWAIT is bit 1 of the **error delimiter**; FSTATE becomes EDELIM and the channel expects 7 more recessive bits (delimiter bits 2 to 8). A dominant bit 2 to 7 is a form error (row 11). A dominant bit 8 starts an overload frame. A recessive bit 8 is followed by intermission.

## Fault confinement

TEC is 9 bits, REC is 8 bits. They change at the sample points S named below, by the role (TXROLE) and values from before S. With LOM = 1 none of rules 1 to 8 changes a counter.

1. A receiver detects an error while FSTATE is not EFLAG or OFLAG: REC + 1.
2. A receiver samples dominant in the first bit after its error flag (the first bit sampled with FSTATE = EWAIT; for an active flag the 7th bit counted from the flag's first bit). REC + 8. This does not apply after an overload flag.
3. A transmitter detects an error: TEC + 8. Exceptions, in which TEC does not change at S:
   - (a) an ACK error with STATUS.EPASS = 1 before S. Instead, TEC + 8 at the sample point of the first dominant bit sampled during the passive error flag that follows, if there is one;
   - (b) a stuff error (row 3 of the table above).
4. A transmitter detects a bit error while FSTATE is EFLAG or OFLAG: TEC + 8 (this is rule 3).
5. A receiver detects a bit error while FSTATE is EFLAG or OFLAG: REC + 8 (rule 1 does not apply).
6. While FSTATE = EWAIT, counting the dominant bits sampled since the flag ended (the flag's own bits are not counted): at the 8th, 16th, 24th, ... of them, a transmitter's TEC + 8 and a receiver's REC + 8.
7. A transmission succeeds: TEC − 1 if TEC was above 0.
8. A receiver that sent a dominant ACK slot samples it dominant, at the sample point of the ACK slot: REC − 1 if REC was 1 to 127; REC stays 0 if it was 0; REC becomes 119 if it was 128 or more.

REC saturates at 255: REC + 1 leaves 255 unchanged, and REC + 8 gives 255 when REC was above 247.

**Error states.** EWARN, EPASS and BOFF are the comparisons given under STATUS. The error flag type is taken from EPASS before the sample point of the error, so the error that raises a counter to 128 is still signalled with an active flag.

### Bus off and recovery

When a TEC + 8 raises TEC to 256 or more at a sample point S, the channel is bus off. At S:
- TXL = 1 (the pin is recessive from the cycle after S, in the middle of the bit); no error flag is sent;
- FSTATE = INTEG, TXROLE = 0, TXACT = 0, TXPEND = 0, ABTPEND = 0, RCVCNT = 0;
- ERRI and ERRCAP are still updated for the error that caused it.

TEC keeps the value it reached (256 to 263) and reads back as that value. No rule above changes a counter while BOFF = 1.

**Recovery.** While FSTATE = INTEG and BOFF = 1 the channel counts consecutive recessive sampled bits; a dominant bit sets that count to 0 and leaves RCVCNT unchanged. At the sample point of the 11th consecutive recessive bit the count returns to 0 and RCVCNT increments. When this happens with RCVCNT = 127, instead: TEC = 0, REC = 0, RCVCNT = 0 and FSTATE = IDLE, all at that sample point.

A channel that leaves reset mode with TEC >= 256 (written through ERRCNT) recovers the same way, starting from RCVCNT = 0. Entering reset mode during recovery sets RCVCNT and the bit count to 0 and leaves TEC and REC unchanged.

## Overload frames and interframe space

**Reactive overload.** These conditions start an overload frame. No error counter changes, the role does not change, INTF.OVLI is set at the sample point S of the condition, FSTATE becomes OFLAG and the overload flag starts with the next bit:
- a receiver samples the 7th EOF bit dominant;
- the 1st or 2nd intermission bit is sampled dominant;
- delimiter bit 8 of an error or overload delimiter is sampled dominant.

The number of reactive overload frames in a row is not limited.

**Requested overload.** At the sample point S of a recessive 7th EOF bit, or of a recessive delimiter bit 8, the channel starts an overload frame of its own (INTF.OVLI set at S, FSTATE = OFLAG, flag starting with the next bit, which is where the 1st intermission bit would have been) when all of these hold before S: MODE.OVLEN = 1, RXLVL = 4, the channel is receiver, LOM = 0, and it has requested fewer than 2 overload frames since the last start of frame. The count of requested overload frames returns to 0 at every start of frame (see "Frame states") and when reset mode is entered. This is the only internal overload condition.

**Overload flag.** With LOM = 0 the channel sends 6 dominant bits; a recessive sample in one of them is a bit error (row 1 of the error table) and an error flag follows. With LOM = 1 it sends recessive for 6 bits and their sampled values are not checked. At the sample point of the 6th bit FSTATE becomes EWAIT, and the overload delimiter follows exactly like an error delimiter.

**Intermission.** After a recessive 7th EOF bit or a recessive delimiter bit 8 (and no requested overload), FSTATE = INTER for 3 bits:
- 1st or 2nd bit dominant: reactive overload;
- 3rd bit dominant: start of frame (see "Frame states");
- 3rd bit recessive: if the channel owes a suspend period, FSTATE = SUSP and TXROLE = 0; otherwise a start decision is taken.

The channel **owes a suspend period** at the sample point S of the 3rd intermission bit if TXROLE = 1 and STATUS.EPASS = 1 before S.

**Suspend transmission.** In SUSP the channel sends 8 recessive bits. A dominant sample in any of them is a start of frame with the channel as receiver. At the sample point of the 8th bit, if recessive, a start decision is taken.

**Bus idle.** In IDLE a start decision is taken at every sample point with a recessive bit, and a dominant bit is a start of frame.

## Modes

### Reset mode

Reset mode is **in force at an edge E** if MODE.RM was 1 before E, or if a MODE write at E has PWDATA[0] = 1. At every edge at which it is in force:
- TXL = 1 (when reset mode is entered by a write at E, the pin is recessive from the cycle after E, wherever in a bit or frame the channel was);
- FSTATE = INTEG, TXROLE = 0, TXACT = 0, TXPEND = 0, ABTPEND = 0, RCVCNT = 0;
- the integration and recovery bit count and the count of requested overload frames are 0;
- there are no quantum ticks, sample points or bit boundaries.

Entering reset mode sets no interrupt flag and changes nothing else: TEC, REC, the receive FIFO, INTF, INTE, ALC, ERRCAP, the filter, the transmit buffer and all MODE and BTR fields keep their values. A frame being sent or received is abandoned.

In reset mode BTR and ERRCNT can be written, and LOM, LBM and OVLEN take the values written to MODE. TXREQ is ignored. RXREL, INTF, INTE, ACODE, AMASK and the transmit buffer work as in every mode.

Reset mode ends at the edge W of a MODE write with PWDATA[0] = 0. After W the channel runs with FSTATE = INTEG: it integrates (BOFF = 0) or recovers from bus off (BOFF = 1), with bit timing as described under "Bit timing and synchronization". PRESETn leaves the channel in reset mode.

### Normal mode

RM = 0, LOM = 0, LBM = 0: everything as described above.

### Listen-only mode (LOM = 1)

The channel never sends a dominant bit:
- a request is never ready, so the channel never becomes transmitter (TXREQ still sets TXPEND, and ABORT still clears it);
- it sends no dominant ACK slot;
- every error flag it sends is passive;
- its overload flags are recessive and unchecked, and it requests no overload frames;
- rules 1 to 8 of "Fault confinement" do not change its counters. Bus-off recovery still runs and still clears the counters.

Reception, filtering, the FIFO, error detection, ERRI and ERRCAP work as in normal mode.

### Loopback mode (LBM = 1)

- The pin `canN_tx_o` stays 1, and the channel's input is its own TXL instead of the bus (see "The bus and the input path"). The channel neither drives nor sees the shared bus.
- At the sample point of the CRC delimiter of a frame it transmits, the channel decides to send a dominant ACK slot itself.
- A frame it transmits successfully is received by the channel itself (see "Frame reception and filtering").
- Everything else, including the error counters, works as in normal mode.

With LOM = 1 and LBM = 1 both sets of rules apply.

## Interrupts

INTF holds ten sticky flags; INTE has one enable bit per flag in the same position.

| Bit | Name | Set at |
|---|---|---|
| 0 | RXI | the sample point at which a frame is stored in the FIFO. |
| 1 | TXI | the sample point at which a transmission succeeds. |
| 2 | ERRI | the sample point at which the channel detects an error (any row of the error table that is an error). |
| 3 | OVRI | the sample point at which an accepted frame is lost because the FIFO is full. |
| 4 | ALI | the sample point at which the channel loses arbitration. |
| 5 | EWI | edge E+1, for every edge E at which STATUS.EWARN changes value (in either direction, for any reason, including ERRCNT writes and recovery). |
| 6 | EPI | the same for STATUS.EPASS. |
| 7 | BOI | the same for STATUS.BOFF. |
| 8 | ABTI | the edge at which an abort cancels a request (see "Transmit request and abort"). |
| 9 | OVLI | the sample point at which the channel starts an overload frame (reactive or requested). |

- **Clearing:** a write to INTF at edge E clears every flag whose PWDATA bit is 1 and leaves the others unchanged. A flag that is set at the same edge E stays 1 (setting wins).
- **INTE** is a plain 10-bit read/write register.
- **GINT** bit n is the OR of (INTF AND INTE) of channel n, combinational.
- **IRQ** is a register: at every edge it takes the OR of both GINT bits as they were just before that edge. So a flag that is set at edge E and enabled raises IRQ at E+1.

## Reset values

While PRESETn = 0 and until written or changed by the rules above: both pins are 1, IRQ is 0, both input registers of each channel are 1, every register has the reset value in the register map (MODE.RM = 1, so both channels are in reset mode), the receive FIFOs are empty, and TEC, REC and RCVCNT are 0.
