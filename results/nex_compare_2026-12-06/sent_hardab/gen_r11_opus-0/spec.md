# gen_lin: LIN responder node controller with APB interface

gen_lin is a responder (slave) node controller for a single-wire LIN bus. On the shared line it detects the break that starts every frame, measures the sync field to learn the commander's bit time, receives and checks the protected identifier, and then, as an 8-entry response table says, transmits a response from its transmit buffer, receives a response into its receive buffer, or ignores the frame. It computes and checks classic and enhanced checksums, detects bit errors while it transmits, ends stalled headers and responses with timeouts, obeys the go-to-sleep command, detects and sends wake-up pulses, and reports events and errors through flags, an error capture register and an interrupt. Software controls it through an APB3 slave port.

The file `gen_r11_opus.v` contains the modules `gen_lin` (top: APB registers, flags, interrupt), `lin_line_mon` (synchronizer and glitch filter), `lin_tbl_match` (response table lookup) and `lin_engine` (protocol engine). Tests use only the top-level ports.

## Ports (gen_lin)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Every register changes only on PCLK rising edges. |
| PRESETn | in | 1 | Reset, active low, asynchronous: every register takes its reset value as soon as PRESETn falls and holds it while PRESETn is 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [11:2] are decoded. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data, combinational (see "APB access"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt, active high, combinational (see "Flags and interrupt"). |
| lin_rx_i | in | 1 | Level of the LIN line as driven by the other nodes: 1 recessive, 0 dominant. |
| lin_tx_o | out | 1 | The block's own drive: 0 drives the line dominant, 1 releases it. It is a register (reset 1). |

## Conventions

- An *edge* is a PCLK rising edge. Edge X + n is the edge n PCLK cycles after edge X. Edge 1 is the first edge after PRESETn rises.
- A register that *changes on edge X* holds its new value from just after edge X. A rule that uses a value *at edge X* uses the value held just before edge X, so a change made on edge X is used by rules from edge X + 1 on.
- *Edge W* of a register write is the edge on which its APB access phase completes. "Immediate" in the register table means that the field changes on edge W and rules use the new value from edge W + 1. A value that a rule *takes on* a named edge is the value held at that edge; later writes do not change the operation that took it.
- A field that changes on edge X is returned by every read whose access phase completes on edge X + 1 or later. A read returns the stored value of a field even while an operation still uses a value it took earlier.
- The *line level* is lin_rx_i AND lin_tx_o.
- Numbers written 0x.. are hexadecimal; all others are decimal. `>>` is a right shift (division by a power of 2, rounded down).

## APB access

- Every transfer completes in its access phase (PREADY = 1). There is no error response.
- A write takes place on an edge with PSEL = PENABLE = PWRITE = 1. PADDR[11:2] select the register; PADDR[31:12] and PADDR[1:0] are ignored, so each register also answers at every address that differs from its offset only in those bits. Only the bits of defined fields are stored.
- PRDATA is combinational: in every cycle, whatever PSEL, PENABLE and PWRITE are, it shows the register selected by PADDR[11:2], zero-extended. Reserved bits, unmapped offsets and the write-only CMD register read as 0.
- A read has a side effect only at ERRCAP, on the edge of its access phase (PSEL = PENABLE = 1, PWRITE = 0).
- Writes to read-only registers, to reserved bits and to unmapped offsets are ignored and change nothing.
- A write to TXCTL, TXD0 or TXD1 on an edge W at which PHASE is RSPACE or TX is rejected: it changes no register and has no other effect.

## Register map

| Offset | Register | Field | Bits | Access | Reset | Write timing | Meaning and side effects |
|---|---|---|---|---|---|---|---|
| 0x000 | CTRL | EN | 0 | RW | 0 | Immediate. | Block enable. While EN = 0, rule 1 of "Engine phases" applies on every edge, the low run length is held at 0 and command strobes have no effect. Reset 0: the block does nothing until software writes 1. Flags, captures, buffers and configuration keep their values when EN is 0. |
| 0x000 | CTRL | TOL | 1 | RW | 0 | Taken at each fifth sync falling edge F5. | Accepted-window width select (see "Sync measurement"). Reset 0: the wider window. |
| 0x000 | CTRL | FLEN | 7:4 | RW | 3 | Immediate, also while a filter run is in progress. | Glitch filter length, 0 to 15 (see "Glitch filter"). |
| 0x000 | CTRL | RSPDLY | 10:8 | RW | 1 | Taken at each header end HE. | Response space in bit times, 0 to 7 (see "Published response"). |
| 0x000 | CTRL | — | 3:2, 31:11 | — | 0 | Ignored. | Reserved, read 0. |
| 0x004 | NOMBT | NOMBT | 11:0 | RW | 833 | Immediate for break detection and the sync limit; taken at each break edge B by the header timer and at each F5 by the accepted window. | Nominal bit time in PCLK cycles; legal range 24 to 4095. A write of a value below 24 stores 24. Bits 31:12 are reserved and read 0. |
| 0x008 | HTOCFG | HTO | 7:0 | RW | 48 | Taken at each break edge B. | Header timeout in nominal bit times; 0 disables the header timer (see "Header timer"). Bits 31:8 are reserved and read 0. |
| 0x00C | WAKECFG | WUPTH | 15:0 | RW | 2400 | Immediate. | Wake-up detection threshold in PCLK cycles (see "Sleep and wake-up"). |
| 0x00C | WAKECFG | WUPTX | 31:16 | RW | 4096 | Taken at each edge T0 that starts an own wake-up pulse. | Length of the own wake-up pulse in PCLK cycles; legal range 32 to 65535. A write of a value below 32 stores 32. |
| 0x010 | CMD | SLEEP | 0 | WO | 0 | Strobe on W + 1. | Writing 1 makes a SLEEP strobe on edge W + 1 (enter sleep). Writing 0 does nothing. |
| 0x010 | CMD | WAKE | 1 | WO | 0 | Strobe on W + 1. | Writing 1 makes a WAKE strobe on edge W + 1 (send a wake-up pulse). Writing 0 does nothing. |
| 0x010 | CMD | ABORT | 2 | WO | 0 | Strobe on W + 1. | Writing 1 makes an ABORT strobe on edge W + 1 (drop the current frame). Writing 0 does nothing. CMD reads as 0; bits 31:3 are ignored. |
| 0x014 | STATUS | PHASE | 2:0 | RO | 0 | Writes ignored. | Engine phase (see "Engine phases"). Reset 0 (IDLE). |
| 0x014 | STATUS | WKTX | 3 | RO | 0 | Writes ignored. | 1 while the own wake-up pulse is in progress (see "Sleep and wake-up"). |
| 0x014 | STATUS | LINE | 4 | RO | 1 | Writes ignored. | The filtered level (see "Glitch filter"). Bits 31:5 read 0. |
| 0x018 | FLAGS | BRK, HDR, RXDONE, TXDONE, SLEEP, WAKE, RXOVR | 6:0 | W1C | 0 | Clears on W. | Event flags (see "Flags and interrupt"). Writing 1 to a bit clears it on edge W (acknowledges the event); writing 0 leaves it. |
| 0x018 | FLAGS | PAR, SYN, FRM, CKS, BIT, HTO, RTO, ABRT | 15:8 | W1C | 0 | Clears on W. | Error flags, same write rule as bits 6:0. Bits 7 and 31:16 are reserved: they read 0 and writes to them are ignored. |
| 0x01C | IEN | IEN | 6:0, 15:8 | RW | 0 | Immediate. | Interrupt enable, bit i for FLAGS bit i. Reset 0: IRQ stays 0. Bits 7 and 31:16 are reserved and read 0. |
| 0x020 | BTMEAS | BT | 12:0 | RO | 0 | Writes ignored. | Bit time from the last accepted sync field, in PCLK cycles (see "Sync measurement"). |
| 0x020 | BTMEAS | SPAN | 31:16 | RO | 0 | Writes ignored. | SPAN of the last sync measurement that reached F5, accepted or not. Bits 15:13 read 0. |
| 0x024 | LASTHDR | PID | 7:0 | RO | 0 | Writes ignored. | Protected identifier of the last valid header. |
| 0x024 | LASTHDR | ENT | 10:8 | RO | 0 | Writes ignored. | Table entry used for the last valid header (see "Response table"). |
| 0x024 | LASTHDR | ACT | 13:12 | RO | 0 | Writes ignored. | Action taken for the last valid header: 0 none, 1 publish, 2 subscribe, 3 publish entry not armed. |
| 0x024 | LASTHDR | DIAG | 14 | RO | 0 | Writes ignored. | 1 when the last valid header had ID 0x3C. Bits 11 and 31:15 read 0. |
| 0x028 | ERRCAP | CODE | 3:0 | RC | 0 | Writes ignored. | Code of the captured error (see "Error capture"). |
| 0x028 | ERRCAP | BYTE | 7:4 | RC | 0 | Writes ignored. | Byte position of the captured error. |
| 0x028 | ERRCAP | VALID | 16 | RC | 0 | Writes ignored. | 1 when CODE and BYTE hold a captured error. |
| 0x028 | ERRCAP | MULT | 17 | RC | 0 | Writes ignored. | 1 when a further error was reported while VALID was 1. A read of ERRCAP acknowledges the capture: on the edge of its access phase CODE, BYTE, VALID and MULT change as "Error capture" says. Bits 15:8 and 31:18 read 0. |
| 0x02C | TXCTL | ARM | 0 | RW | 0 | Immediate; rejected while PHASE is RSPACE or TX. | 1: the transmit buffer holds a response for entry ENT. The block clears it on the edge that completes a published response (the response was consumed). |
| 0x02C | TXCTL | ENT | 6:4 | RW | 0 | Immediate; rejected while PHASE is RSPACE or TX. | Table entry the transmit buffer belongs to. Bits 3:1 and 31:7 are reserved and read 0. |
| 0x030 | TXD0 | TXD0 | 31:0 | RW | 0 | Immediate; rejected while PHASE is RSPACE or TX. | Transmit data bytes 0 (bits 7:0) to 3 (bits 31:24). |
| 0x034 | TXD1 | TXD1 | 31:0 | RW | 0 | Immediate; rejected while PHASE is RSPACE or TX. | Transmit data bytes 4 (bits 7:0) to 7 (bits 31:24). |
| 0x038 | RXD0 | RXD0 | 31:0 | RO | 0 | Writes ignored. | Received data bytes 0 (bits 7:0) to 3 (bits 31:24) of the last committed response. |
| 0x03C | RXD1 | RXD1 | 31:0 | RO | 0 | Writes ignored. | Received data bytes 4 (bits 7:0) to 7 (bits 31:24) of the last committed response. |
| 0x040 | RXINFO | PID | 7:0 | RO | 0 | Writes ignored. | Protected identifier of the last committed response. |
| 0x040 | RXINFO | LEN | 11:8 | RO | 0 | Writes ignored. | Number of data bytes N (1 to 8) of the last committed response. Bits 31:12 read 0. |
| 0x080 + 4i | TBLi (i = 0 to 7) | ID | 5:0 | RW | 0 | Taken at each header end HE. | Frame identifier of entry i. |
| 0x080 + 4i | TBLi | MODE | 9:8 | RW | 0 | Taken at each header end HE. | 00 off (reset), 01 publish, 10 subscribe, 11 off. |
| 0x080 + 4i | TBLi | LEN | 14:12 | RW | 0 | Taken at each header end HE. | Data length code (see "Response table"). Reset 0: 1 byte. |
| 0x080 + 4i | TBLi | CKS | 15 | RW | 0 | Taken at each header end HE. | 0 (reset) classic checksum, 1 enhanced checksum (see "Response table"). Bits 7:6, 11:10 and 31:16 are reserved and read 0. |

All other offsets are unmapped.

No register access has any effect other than those listed in the register table.

## Line monitor

### Synchronizer

Two stages, both reset 1. On every edge the first stage takes the line level and the second stage takes the first stage. The second stage is the *synchronized level*. A change of lin_tx_o on edge T is first present in the line level at edge T + 1.

### Glitch filter

The filter holds the *filtered level* (reset 1, readable as STATUS.LINE) and a run count (reset 0). On every edge it compares the synchronized level with the filtered level, using FLEN as held at that edge:

- equal: the run count becomes 0;
- different and run count ≥ FLEN: the filtered level takes the synchronized level and the run count becomes 0;
- different and run count < FLEN: the run count increases by 1.

A *filtered falling edge* is an edge on which the filtered level changes from 1 to 0; a *filtered rising edge* is an edge on which it changes from 0 to 1. The block acts on both.

### Input timing

lin_rx_i is sampled on every edge through the two synchronizer stages. It must hold each level for at least 2 consecutive edges (minimum high time 2 PCLK cycles, minimum low time 2 PCLK cycles); faster input is illegal. With FLEN unchanged, a line level first present at sampling edge E and present at every edge from E to E + FLEN becomes the filtered level on edge E + 2 + FLEN, so STATUS.LINE shows it to reads completing on edge E + 3 + FLEN or later. Every other effect of the line acts through the filtered level, as the sections below state. When the line stops toggling, no rule that waits for a filtered edge proceeds: the header timer, the sync limit and the response timer end a header or a response that stalls this way, a line held dominant leads to a break outside SLEEP, and in SLEEP the block waits without a limit.

### Low run length

The low run length is a count (reset 0). On every edge it becomes 0 if EN = 0 or the filtered level at that edge is 1; otherwise it increases by 1, stopping at 65535.

## Bit time

NOMBT is the nominal bit time. *BT* is BTMEAS.BT, the bit time taken from the last accepted sync field, and *H* = BT >> 1. Receive sampling, transmitted bit lengths, the response space and the response timer use BT and H.

## Engine phases

| PHASE | Name | Meaning |
|---|---|---|
| 0 | IDLE | Waiting for a break. |
| 1 | BREAK | Break detected, waiting for the break delimiter. |
| 2 | SYNC | Measuring the sync field. |
| 3 | PID | Receiving the protected identifier. |
| 4 | RSPACE | Waiting for the response space of a published response. |
| 5 | TX | Transmitting a published response. |
| 6 | RX | Receiving a subscribed response. |
| 7 | SLEEP | Sleep mode. |

A *frame* is the sequence from a break through the end of its response. A SLEEP, WAKE or ABORT *strobe* is present on edge W + 1 of a CMD write with that bit 1. On every edge the engine applies the first rule of this list that matches, using PHASE at that edge:

1. EN = 0: PHASE becomes IDLE, lin_tx_o becomes 1 and WKTX becomes 0.
2. PHASE is SLEEP: only the rules of "Sleep and wake-up" apply.
3. A SLEEP strobe: PHASE becomes SLEEP, lin_tx_o becomes 1 and FLAGS.SLEEP sets.
4. An ABORT strobe: PHASE becomes IDLE and lin_tx_o becomes 1.
5. A break is detected (see "Break detection").
6. The rules of the current phase, in the sections below. In IDLE nothing happens.

When rule 1, 3 or 4 ends a frame, no error is reported and no flag other than the FLAGS.SLEEP of rule 3 sets; TXCTL, the buffers and the captures keep their values.

## Break detection

Rule 5 matches on edge B when the low run length becomes exactly 11 × NOMBT on edge B (NOMBT as held at edge B). On edge B:

- FLAGS.BRK sets;
- if PHASE at edge B is TX or RX, an ABRT error is reported (see "Error capture");
- lin_tx_o becomes 1;
- PHASE becomes BREAK;
- the header timer starts.

In BREAK, PHASE becomes SYNC on the first filtered rising edge after edge B.

## Header timer

On edge B, if HTO ≠ 0, the header timer starts and expires on edge B + HTO × NOMBT (HTO and NOMBT taken on edge B). If HTO = 0 it does not run. It stops on the edge on which PHASE leaves BREAK, SYNC or PID for any phase other than these three. On its expiry edge:

- in BREAK or SYNC: an HTO error is reported and PHASE becomes IDLE; no other rule of these phases applies on that edge;
- in PID: if the identifier's stop bit is sampled on that edge, the rules of "Identifier" apply and no HTO error is reported; otherwise an HTO error is reported and PHASE becomes IDLE.

## Sync measurement

The sync field is the byte 0x55 sent by the commander: on the line it has five falling edges, the first at the start of its start bit and the fifth at the start of its bit 7, eight bit times later.

In SYNC the engine counts filtered falling edges. F1 is the first filtered falling edge after the edge on which SYNC began; F2 to F5 are the next four. On edge F5:

- SPAN = F5 − F1, the number of PCLK cycles from F1 to F5;
- the measured bit time is M = (SPAN + 4) >> 3, that is SPAN / 8 rounded to the nearest integer with halves rounded up;
- BTMEAS.SPAN takes SPAN;
- the accepted window is NOMBT − D to NOMBT + D inclusive, with D = NOMBT >> 3 when TOL = 0 and D = NOMBT >> 4 when TOL = 1 (NOMBT and TOL taken on edge F5);
- if M is in the window, BTMEAS.BT takes M and PHASE becomes PID;
- otherwise a SYN error is reported, BTMEAS.BT keeps its value and PHASE becomes IDLE.

Example: SPAN = 197 gives M = (197 + 4) >> 3 = 201 >> 3 = 25; with NOMBT = 24 and TOL = 0, D = 3, the window is 21 to 27 and 25 is accepted.

Sync limit: on an edge X after F1 that is not edge F5, if X − F1 ≥ 16 × NOMBT (NOMBT as held at edge X), a SYN error is reported, BTMEAS keeps both fields and PHASE becomes IDLE.

## Byte reception

The protected identifier and every received response byte use one byte receiver. It runs on the edges at which PHASE is PID or RX. On the first edge at which PHASE is PID, and on the first edge at which PHASE is RX, the receiver is not in a byte. A byte on the line is a start bit (0), 8 data bits least significant bit first, and a stop bit (1), each one bit time long.

A filtered falling edge F on which the receiver runs starts a byte if the receiver is not in a byte at edge F. The receiver samples the filtered level at edges F + H + k × BT for k = 0 to 9: k = 0 the start bit, k = 1 to 8 data bits 0 to 7, k = 9 the stop bit. If the start bit sample is 1, the byte is dropped. The receiver is *in a byte* at every edge after F up to and including the edge on which it samples the stop bit or drops the byte. The edge on which it samples the stop bit is the *byte end*.

## Identifier

In PID the byte receiver receives the protected identifier (PID). Its bits 5:0 are the frame identifier ID and bits 7:6 are parity bits:

- bit 6 = P0 = ID0 XOR ID1 XOR ID2 XOR ID4;
- bit 7 = P1 = NOT (ID1 XOR ID3 XOR ID4 XOR ID5).

Example: ID = 0x22 (ID1 = ID5 = 1, others 0) gives P0 = 1 and P1 = NOT 0 = 1, so the PID is 0xE2.

On the identifier's byte end (edge HE, the *header end*):

- stop bit sample 0: an FRM error is reported and PHASE becomes IDLE;
- otherwise, bit 6 ≠ P0 or bit 7 ≠ P1: a PAR error is reported and PHASE becomes IDLE;
- otherwise the header is valid: FLAGS.HDR sets, LASTHDR is written and the frame is set up as "Response table" says.

## Response table

Identifier classes:

| ID | Handling | Checksum |
|---|---|---|
| 0x00 to 0x3B | Table lookup. | As the entry's CKS. |
| 0x3C | No table lookup: received as a subscribed frame of 8 data bytes. | Classic. |
| 0x3D | Table lookup. | Classic, whatever the entry's CKS. |
| 0x3E, 0x3F | Table lookup. | As the entry's CKS. |

Table lookup takes on edge HE the table, TXCTL and RSPDLY. An entry *matches* when its ID equals the received ID and its MODE is 01 or 10; MODE 00 and 11 entries never match. If several entries match, the lowest-numbered one is used. The data length N of the frame is given by the used entry's LEN:

| LEN | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|---|
| N (data bytes) | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |

On edge HE of a valid header, LASTHDR takes PID, DIAG (1 for ID 0x3C, else 0), and ENT and ACT as follows, and PHASE changes:

| Case | ENT | ACT | PHASE |
|---|---|---|---|
| ID 0x3C | 0 | 2 | RX, N = 8 |
| Used entry e is publish, TXCTL.ARM = 1 and TXCTL.ENT = e | e | 1 | RSPACE |
| Used entry e is publish, otherwise | e | 3 | IDLE |
| Used entry e is subscribe | e | 2 | RX |
| No matching entry | 0 | 0 | IDLE |

## Checksum

The checksum byte follows the N data bytes. A sum starts at the PID (enhanced checksum) or at 0 (classic checksum). For each data byte in order: sum = sum + byte, and if the result is above 255, sum = sum − 255. The checksum byte is NOT sum (255 − sum).

Example: enhanced checksum, PID 0xE2, data 0x12 0x34: 0xE2 + 0x12 = 0xF4; 0xF4 + 0x34 = 0x128, above 255, so the sum is 0x128 − 0xFF = 0x29; the checksum byte is NOT 0x29 = 0xD6.

## Published response

In RSPACE, lin_tx_o becomes 0 and PHASE becomes TX on edge TS = HE + (BT − H) + RSPDLY × BT. The block then sends N data bytes and the checksum byte back to back. Response byte j (j = 0 to N − 1: data byte j; j = N: the checksum byte) has the byte format of "Byte reception", and its bit k (k = 0 start, 1 to 8 data bits 0 to 7, 9 stop) is on lin_tx_o from edge TS + (10 × j + k) × BT for BT cycles. Data byte j is taken from TXD0 and TXD1 on edge TS + 10 × j × BT.

Each transmitted bit is checked on the edge on which it ends, BT cycles after it began: if the bit is 1 and the filtered level at that edge is 0, a bit error is detected. On that edge a BIT error is reported, lin_tx_o stays 1, no further bit is sent, PHASE becomes IDLE and TXCTL.ARM keeps its value.

The edge TS + 10 × (N + 1) × BT, on which the checksum byte's stop bit ends, completes the response unless a bit error is detected on it: FLAGS.TXDONE sets, TXCTL.ARM becomes 0 and PHASE becomes IDLE.

TXCTL.ARM same-edge cases:

| Same edge | Result |
|---|---|
| Completion and a TXCTL write | The write is rejected (PHASE is TX at edge W); ARM becomes 0. |
| TXCTL write, PHASE at edge W not RSPACE or TX | ARM takes PWDATA[0]. |

## Subscribed response

On edge HE the response timer starts; it expires on edge HE + 14 × (N + 1) × BT. In RX the byte receiver receives response bytes 0 to N − 1, the data bytes, and then byte N, the checksum byte.

On the byte end of data byte j: a stop bit sample of 0 reports an FRM error and PHASE becomes IDLE; otherwise the byte is kept as data byte j.

On the byte end of the checksum byte (edge RE):

- stop bit sample 0: an FRM error is reported and PHASE becomes IDLE;
- otherwise, a received checksum byte that differs from the checksum of the kept data bytes: a CKS error is reported and PHASE becomes IDLE;
- otherwise the response is committed: RXD0 and RXD1 take data bytes 0 to N − 1 with bytes N to 7 set to 0x00, RXINFO takes PID and N, FLAGS.RXDONE sets, and FLAGS.RXOVR sets if FLAGS.RXDONE was 1 at edge RE. If ID is 0x3C and data byte 0 is 0x00 (the go-to-sleep command), PHASE becomes SLEEP and FLAGS.SLEEP sets; otherwise PHASE becomes IDLE.

If PHASE is RX on the expiry edge of the response timer: if the checksum byte's byte end is on that edge, the rules above apply and no RTO error is reported; otherwise an RTO error is reported, PHASE becomes IDLE and no data-byte rule applies on that edge.

RXD0, RXD1 and RXINFO change only on a commit.

## Sleep and wake-up

PHASE becomes SLEEP through rule 3 or through the go-to-sleep command. In SLEEP, break detection does not run, lin_tx_o is 1 except during the block's own wake-up pulse, and SLEEP and ABORT strobes have no effect. The *own pulse* is in progress while WKTX is 1. On every edge on which PHASE is SLEEP (and EN = 1):

- No own pulse in progress and a WAKE strobe: the own pulse starts on that edge T0.
- No own pulse in progress, no WAKE strobe, and a filtered rising edge R on which the low run length becomes WUPTH or more: a wake-up is detected: FLAGS.WAKE sets and PHASE becomes IDLE.
- Own pulse: lin_tx_o becomes 0 on edge T0 and 1 on edge T0 + WUPTX (WUPTX taken on edge T0); WKTX is 1 from edge T0 until the block leaves SLEEP. The block leaves SLEEP on the first filtered rising edge after edge T0 + WUPTX: PHASE becomes IDLE and WKTX becomes 0. No wake-up is detected while the own pulse is in progress.

A WAKE strobe on an edge on which PHASE is not SLEEP has no effect.

## Flags and interrupt

| FLAGS bit | Name | Sets on |
|---|---|---|
| 0 | BRK | Every break edge B. |
| 1 | HDR | Every header end HE of a valid header. |
| 2 | RXDONE | Every commit edge RE. |
| 3 | TXDONE | Every edge that completes a published response. |
| 4 | SLEEP | Every edge on which PHASE becomes SLEEP. |
| 5 | WAKE | Every wake-up detected on the line. |
| 6 | RXOVR | Every commit edge at which RXDONE was already 1. |
| 8 | PAR | Every PAR error. |
| 9 | SYN | Every SYN error. |
| 10 | FRM | Every FRM error. |
| 11 | CKS | Every CKS error. |
| 12 | BIT | Every BIT error. |
| 13 | HTO | Every HTO error. |
| 14 | RTO | Every RTO error. |
| 15 | ABRT | Every ABRT error. |

A flag sets on the edge of its event and stays 1 until software clears it; EN = 0, the engine rules and the command strobes never clear a flag. Same-edge collisions for every FLAGS bit:

| Same edge | Result |
|---|---|
| Event and a FLAGS write with 1 in that bit | The bit is 1 (the event wins). |
| FLAGS write with 1 in that bit, no event | The bit becomes 0. |
| Commit and a FLAGS write with 1 in RXDONE, RXDONE 1 at that edge | RXDONE is 1 and RXOVR sets. |

IRQ = 1 whenever any FLAGS bit and the same IEN bit are both 1. A flag whose IEN bit is 0 still sets, is still readable, and does not affect IRQ. Writing 1 to the IEN bit of a flag that is 1 makes IRQ 1 just after edge W; clearing the flag or its IEN bit makes IRQ 0 just after that edge unless another enabled flag is 1.

## Error capture

At most one error is reported on any edge. Each error sets its FLAGS bit and is offered to ERRCAP with this code and byte position:

| Error | CODE | BYTE |
|---|---|---|
| PAR | 1 | 15 |
| SYN | 2 | 15 |
| FRM in the identifier | 3 | 15 |
| FRM in a response byte | 3 | Response position |
| CKS | 4 | Response position (N) |
| BIT | 5 | Response position |
| HTO | 6 | 15 |
| RTO | 7 | Response position |
| ABRT | 8 | Response position |

The *response position* at an error edge is: in TX, j for the response byte whose bit is on lin_tx_o at that edge; in RX, the number of data bytes kept before that edge.

ERRCAP same-edge rules:

| Same edge | Result |
|---|---|
| Error, VALID = 0, no ERRCAP read | CODE and BYTE take the error, VALID becomes 1, MULT stays 0. |
| Error, VALID = 1, no ERRCAP read | CODE, BYTE and VALID keep their values, MULT becomes 1. |
| ERRCAP read, no error | CODE, BYTE, VALID and MULT become 0. |
| Error and ERRCAP read | The read returns the old contents; CODE and BYTE take the new error, VALID becomes 1, MULT becomes 0. |

## Reset

While PRESETn is 0: lin_tx_o = 1, IRQ = 0, PREADY = 1, PRDATA shows the reset value of the selected register, the synchronizer stages and the filtered level are 1, the run count and the low run length are 0, PHASE is IDLE, and every register has the reset value in the register table. After PRESETn rises: the synchronizer first takes the line level on edge 1, so the filtered level and STATUS.LINE can first change on edge 3 + FLEN (with FLEN unchanged since edge 1); configuration registers first change on the edge of a write; lin_tx_o first changes on the first edge TS or T0; IRQ first becomes 1 just after the first edge on which a FLAGS bit and its IEN bit are both 1; every other field first changes on the edge its rule names.
