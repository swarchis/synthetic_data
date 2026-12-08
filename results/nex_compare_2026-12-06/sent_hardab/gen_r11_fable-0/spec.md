# gen_lin: LIN responder node controller with APB interface

A responder (slave) node controller for a LIN bus. It watches one shared line through a two-stage synchronizer and a programmable glitch filter, detects the break that starts a frame, measures the bit time from the sync field, receives the identifier field and checks its parity, and looks the identifier up in a table of 8 entries. For a matching entry it either receives the response and checks its checksum (subscribe) or transmits a response from a data buffer while reading every bit back from the line (publish). It supports classic and enhanced checksums, header and response timeouts, the go-to-sleep command and wake-up pulse detection, a first-error capture register, an error counter and 18 interrupt sources. Software controls it through an APB3 slave port.

The file `gen_r11_fable.v` contains `gen_lin` (top: APB registers, flags, interrupt), `gen_lin_infilter`, `gen_lin_domdet`, `gen_lin_bittimer`, `gen_lin_byterx`, `gen_lin_pidpar`, `gen_lin_addc`, `gen_lin_entry`, `gen_lin_table` and `gen_lin_frame`. Tests use only the top-level ports.

## Ports (gen_lin)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Everything happens on rising edges of PCLK. |
| PRESETn | in | 1 | Reset, active low, asynchronous. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [7:2] are decoded. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data. |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt, active high. |
| lin_rx_i | in | 1 | Level of the bus as driven by all other nodes: 1 = recessive, 0 = dominant. |
| lin_tx_o | out | 1 | The block's own drive: 0 = the block pulls the line dominant, 1 = the block releases the line. |

## Conventions

- An **edge** is a rising edge of PCLK. E + n is the n-th edge after edge E.
- A register value **before** an edge is the value it holds in the cycle that ends at that edge; its value **after** an edge is the value it holds in the cycle that starts at that edge.
- Every condition in this document is evaluated on values before the edge, and every change takes effect after the edge, unless a rule says otherwise. An **event** occurs on one edge.
- ⌊x⌋ rounds down and ⌈x⌉ rounds up to an integer.
- **M** is the value of BITTIME. **N** is the number of data bytes of the frame in progress.

## Reset

While PRESETn = 0 every register holds the reset value given in the register map, `lin_tx_o` = 1, `IRQ` = 0, `PREADY` = 1 and `PRDATA` shows the reset value of the register selected by PADDR[7:2]. Let R1 be the first edge at which PRESETn = 1. All rules of this document apply from R1 on: an APB write whose access phase ends on R1 is performed, SLVL can first change on R2, and FLVL can first change on R3.

## APB reads and writes

- **Write.** A write is performed on an edge at which PSEL = 1, PENABLE = 1 and PWRITE = 1 (the **write edge**). The register is selected by PADDR[7:2] at that edge; PADDR[31:8] and PADDR[1:0] are ignored. A written value is the register value after the write edge.
- **Read.** `PRDATA` is combinational. In every cycle it shows the register selected by PADDR[7:2], whatever the values of PSEL, PENABLE and PWRITE. A read transfer whose access phase ends on edge R therefore returns the values before R; a value changed on edge E is first returned by a read whose access phase ends on E + 1.
- Reads have no side effects.
- Offsets not listed in the register map, write-only registers and reserved bits read as 0. Writes to unlisted offsets, to read-only registers and fields, and to reserved bits are ignored.
- An **ignored** write changes no register and sets no flag.
- There is no error response.

## Register map

Bits not listed are reserved. "Immediate" means the written value is used by every rule from the edge after the write edge on, also while a frame is in progress, and that reads return it from then on.

| Offset | Register | Field | Bits | Access | Reset | Write timing | Function and side effects |
|---|---|---|---|---|---|---|---|
| 0x00 | CTRL | EN | 0 | RW | 0 | immediate | 0 (reset): the block is disabled (see "Enable"). 1: enabled. |
| | | ABEN | 1 | RW | 1 | immediate | 1 (reset): an accepted sync field measurement is loaded into BITTIME. 0: BITTIME is not loaded. |
| | | SLPEN | 2 | RW | 0 | immediate | 0 (reset): go-to-sleep commands are not acted on. 1: they are (see "Sleep and wake-up"). |
| | | FLEN | 6:4 | RW | 3 | immediate | Glitch filter length, 0 to 7 (see "Input path"). Reset value 3. |
| | | TXDLY | 10:8 | RW | 1 | immediate | Response space of a published response: TXDLY + 1 bit times (see "Published response"). Reset value 1 selects 2 bit times. |
| 0x04 | CMD | ARM | 0 | WO | - | immediate | Writing 1 sets TXRDY and copies IDX to TXSEL. Ignored on an edge at which EN = 0. |
| | | CANCEL | 1 | WO | - | immediate | Writing 1 clears TXRDY. Ignored if ARM = 1 in the same write. |
| | | SLEEP | 2 | WO | - | immediate | Writing 1 is a sleep command (see "Sleep and wake-up"). Ignored on an edge at which EN = 0. |
| | | WAKE | 3 | WO | - | immediate | Writing 1 is a wake command (see "Sleep and wake-up"). Ignored if SLEEP = 1 in the same write, if STATE is not SLEEP, or if EN = 0. |
| | | IDX | 6:4 | WO | - | immediate | Entry number used by ARM. Without ARM = 1 it has no effect. |
| 0x08 | STATUS | STATE | 3:0 | RO | 0 | - | Frame sequence state (see "Frame sequence"). Reset value 0 is IDLE. |
| | | FLVL | 4 | RO | 1 | - | Filtered level. |
| | | SLVL | 5 | RO | 1 | - | Synchronized level. |
| | | RXBUSY | 6 | RO | 0 | - | 1 while a byte field is being received. |
| | | TXRDY | 8 | RO | 0 | - | 1: a response is pending (see "Pending response"). |
| | | TXSEL | 11:9 | RO | 0 | - | Entry number the pending response belongs to. |
| 0x0C | IFLAG | (18 flags) | 9:0, 23:16 | W1C | 0 | immediate | Event flags (see "Flags and interrupt"). Writing 1 to a bit clears it; writing 0 leaves it. |
| 0x10 | IEN | (18 enables) | 9:0, 23:16 | RW | 0 | immediate | Interrupt enable, same bit positions as IFLAG. Reset value 0: no flag drives IRQ. |
| 0x14 | IPEND | | 9:0, 23:16 | RO | 0 | - | IFLAG AND IEN. |
| 0x18 | BITTIME | | 15:0 | RW | 3333 | ignored unless STATE is IDLE or SLEEP on the write edge | Bit time in units of 1/8 PCLK cycle. A written value below 96 is stored as 96. Also loaded by the sync field (see "Break end and sync field"); a load happens only in STATE SYN1, so it never coincides with an accepted write. |
| 0x1C | BTMIN | | 15:0 | RW | 2866 | immediate | Smallest accepted sync field measurement. A written value below 96 is stored as 96. |
| 0x20 | BTMAX | | 15:0 | RW | 3800 | immediate | Largest accepted sync field measurement. |
| 0x24 | SYNCCAP | | 15:0 | RO | 0 | - | Most recent sync field measurement. |
| 0x28 | HDRTO | | 15:0 | RW | 15250 | immediate | Header timeout in PCLK cycles (see "Header timeout"). |
| 0x2C | WUPTH | | 15:0 | RW | 1200 | immediate | Wake-up threshold in PCLK cycles (see "Dominant runs"). |
| 0x30 | FRINFO | PID | 7:0 | RO | 0 | - | Byte received in the most recent identifier field. |
| | | MIDX | 10:8 | RO | 0 | - | Number of the entry matched by that identifier field, 0 if MHIT = 0. |
| | | MHIT | 11 | RO | 0 | - | 1: that identifier field matched an entry. |
| | | RXCNT | 15:12 | RO | 0 | - | Byte fields received in the current or most recent subscribed response. |
| | | TXCNT | 19:16 | RO | 0 | - | Byte fields ended in the current or most recent published response. |
| 0x34 | ERRCAP | CODE | 3:0 | RO | 0 | - | Code of the captured error event (see "Error capture"). |
| | | BYTE | 7:4 | RO | 0 | - | Byte field number at the captured error event. |
| | | BIT | 11:8 | RO | 0 | - | Bit position at the captured error event. |
| | | ESTATE | 15:12 | RO | 0 | - | STATE before the edge of the captured error event. |
| | | VALID | 31 | W1C | 0 | immediate | 1: the capture fields are held. Writing 1 clears VALID so that the next error event is captured; the capture fields keep their values. |
| 0x38 | ERRCNT | | 7:0 | RW | 0 | immediate | Error event counter (see "Error capture"). Software may write any value. |
| 0x40 + 4 × n | ENTn (n = 0 to 7) | ID | 5:0 | RW | 0 | immediate | Identifier of the entry. |
| | | MODE | 7:6 | RW | 0 | immediate | 0 (reset): ignore. 1: subscribe. 2: publish. 3: reserved; the entry behaves as MODE 0 and reads back 3. |
| | | DLC | 10:8 | RW | 0 | immediate | Data length (see "Response table"). Reset value 0 selects 1 byte. |
| | | CKS | 11 | RW | 0 | immediate | 0 (reset): classic checksum. 1: enhanced checksum. |
| 0x60 | TXD0 | | 31:0 | RW | 0 | ignored while TXRDY = 1 on the write edge | Transmit data bytes 0 to 3: byte 0 in bits 7:0, byte 3 in bits 31:24. |
| 0x64 | TXD1 | | 31:0 | RW | 0 | ignored while TXRDY = 1 on the write edge | Transmit data bytes 4 to 7: byte 4 in bits 7:0, byte 7 in bits 31:24. |
| 0x68 | RXD0 | | 31:0 | RO | 0 | - | Received data bytes 0 to 3, same layout as TXD0. |
| 0x6C | RXD1 | | 31:0 | RO | 0 | - | Received data bytes 4 to 7, same layout as TXD1. |
| 0x70 | RXINFO | PID | 7:0 | RO | 0 | - | Identifier field byte of the stored response. |
| | | LEN | 11:8 | RO | 0 | - | N of the stored response. |
| | | IDX | 14:12 | RO | 0 | - | Entry number of the stored response. |

No register access has any effect other than those listed in the register table.

## Protocol rules used

- The line is recessive (1) when no node drives it and dominant (0) when any node drives it.
- A **byte field** is 10 bit times long: a start bit (0), 8 data bits sent least significant bit first, and a stop bit (1).
- A frame starts with a **header** sent by the commander: a break of at least 13 bit times of dominant level, a recessive delimiter of at least 1 bit time, a sync byte field with data 0x55, and an identifier byte field.
- The identifier byte holds a 6-bit identifier ID in bits 5:0 and two parity bits in bits 7:6 (see "Identifier parity").
- A header is followed by a **response** sent by one node: N data byte fields (N = 1 to 8) and one checksum byte field (see "Checksum").
- Frames with identifier 0x3C or 0x3D carry 8 data bytes and always use the classic checksum.
- A frame with identifier 0x3C whose first data byte is 0x00 is the go-to-sleep command.
- A responder detects a break when the line has been dominant for 11 bit times.
- The commander's bit time must be at least 12 PCLK cycles.

## Input path

`lin_rx_i` is sampled on every edge. Each high phase and each low phase of `lin_rx_i` must last at least 2 PCLK cycles; faster input is illegal. The block uses the sampled level and acts on changes of the filtered level in both directions.

The **line level** is `lin_rx_i` AND `lin_tx_o`.

**Synchronizer.** Two stages, both reset to 1. The line level sampled on edge E is the value of SLVL after edge E + 1.

**Glitch filter.** The filter keeps a mismatch count (reset 0) and the filtered level FLVL (reset 1). On every edge:

1. if SLVL equals FLVL, the mismatch count becomes 0;
2. otherwise, if the mismatch count is greater than or equal to FLEN, FLVL takes the value of SLVL and the mismatch count becomes 0;
3. otherwise the mismatch count increases by 1.

A **falling event** is an edge on which FLVL changes from 1 to 0. A **rising event** is an edge on which FLVL changes from 0 to 1.

The synchronizer and the filter run on every edge, whatever the values of EN and STATE.

When the line level (`lin_rx_i` AND `lin_tx_o`) stops changing, FLVL stops changing. With `lin_rx_i` held recessive, a change of the line still inside the filter (see the rules above) and a byte field already in reception (RXBUSY = 1) still act under their own rules: the field keeps taking its samples (each 1 once FLVL is 1) until it completes or is abandoned under "Byte field reception", and that event or completion edge can end or advance the frame first (for example IFLAG.PARERR or a match in STATE PID, IFLAG.RXDONE on the checksum field in STATE RXR). After the last such change has reached FLVL and any such field has completed or been abandoned, a frame still in progress in STATE BRK, SYN0, SYN1 or PID ends by the header timeout (see "Header timeout"), one still in STATE RXR ends by the response timeout (see "Subscribed response"), and one in STATE TXW or TXR ends when its response ends under "End of a field (tick 10)" (no timeout applies), FLVL following `lin_tx_o` while it is transmitted; in STATE IDLE and SLEEP the block waits without limit. With the line held dominant, the block produces the single break event or wake-up event of "Dominant runs" and no further event until the next rising event, apart from the header timeout that follows a break event.

## Enable

On every edge at which EN = 0: STATE becomes IDLE, `lin_tx_o` becomes 1, TXRDY becomes 0, RXBUSY becomes 0, and no event of any kind occurs (no flag is set and no capture register changes). The CMD fields ARM, SLEEP and WAKE written on such an edge are ignored. All other registers keep their values and remain readable and writable under their own rules.

## Dominant runs: break and wake-up detection

On each edge, the **run length** is the number of consecutive edges, ending with and including this edge, at each of which EN = 1 and FLVL = 0. It is 0 on an edge at which EN = 0 or FLVL = 1. A **run** is a maximal sequence of consecutive edges with a run length of at least 1. The **origin edge** of a run is the edge immediately before its first edge.

The **break threshold** is BRKTH = ⌊11 × M / 8⌋ PCLK cycles.

A **break event** occurs on an edge when all of these hold:
- the run length is greater than or equal to BRKTH;
- STATE is not SLEEP;
- no break event and no wake-up event has occurred on an earlier edge of the same run.

A **wake-up event** occurs on an edge when all of these hold:
- STATE is SLEEP;
- the run length is at least 1 and greater than or equal to WUPTH (WUPTH = 0 behaves as WUPTH = 1);
- STATE was SLEEP on the origin edge of the run.

A break event sets IFLAG.BRK. If STATE is not IDLE on that edge it also sets IFLAG.FABT, which is an error event (see "Error capture"). Its effect on the frame sequence is given in "Frame sequence".

A wake-up event sets IFLAG.WAKE and ends the SLEEP state (see "Sleep and wake-up").

## Bit timer

A bit timer is started on an edge E with a start phase A, which is either 0 or ⌊M / 2⌋. Its k-th **tick** (k = 1, 2, 3, ...) occurs on edge E + ⌈(k × M − A) / 8⌉. BITTIME does not change while a bit timer runs.

## Response table

An entry **matches** an identifier when its MODE is 1 or 2 and its ID field equals the identifier. When several entries match, the entry with the lowest number is used.

DLC selects N:

| DLC | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|---|
| N | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |

The identifier selects how DLC and CKS are used:

| ID | N | Checksum |
|---|---|---|
| 0x00 to 0x3B | from DLC | from CKS |
| 0x3C | 8, whatever DLC is | classic, whatever CKS is |
| 0x3D | 8, whatever DLC is | classic, whatever CKS is |
| 0x3E, 0x3F | from DLC | from CKS |

The table is read on the completion edge of the identifier field. The entry number, N, the checksum type and the identifier byte found on that edge are used for the whole response; later writes to the table do not change them.

## Frame sequence

STATE encodings:

| STATE | Name | Meaning |
|---|---|---|
| 0 | IDLE | Waiting for a break event. |
| 1 | BRK | Break detected, waiting for the line to return to recessive. |
| 2 | SYN0 | Waiting for the first falling event of the sync field. |
| 3 | SYN1 | Measuring the sync field. |
| 4 | PID | Receiving the identifier field. |
| 5 | RXR | Receiving a subscribed response. |
| 6 | TXW | Response space before a published response. |
| 7 | TXR | Transmitting a published response. |
| 8 | SLEEP | Asleep. |

Values 9 to 15 never occur. A **frame is in progress** when STATE is neither IDLE nor SLEEP.

On every edge exactly one of the following applies, the first whose condition holds:

1. EN = 0: see "Enable".
2. A sleep command is written on this edge: STATE becomes SLEEP and `lin_tx_o` becomes 1. Nothing listed under 3 to 5 happens on this edge, except that a break event or wake-up event occurring on this edge still sets its flags.
3. STATE is SLEEP: see "Sleep and wake-up".
4. A break event occurs: STATE becomes SYN0 if a rising event occurs on the same edge, otherwise BRK. `lin_tx_o` becomes 1. The header count restarts (see "Header timeout"). Nothing listed under 5 happens on this edge.
5. The **step** of the current STATE, given in the following sections. In IDLE there is no step.

### Header timeout

Let B be the edge of the most recent break event. The **header count** on edge B + n is n.

On an edge in STATE BRK, SYN0, SYN1 or PID at which the header count is greater than or equal to HDRTO, a header timeout occurs, unless that edge is the completion edge of the identifier field. A header timeout sets IFLAG.HDRTO (an error event) and STATE becomes IDLE; no other step of those four states happens on that edge. HDRTO = 0 behaves as HDRTO = 1.

### Break end and sync field

- STATE BRK: on a rising event, STATE becomes SYN0.
- STATE SYN0: on a falling event, STATE becomes SYN1. Call this edge F1.
- STATE SYN1: falling events are counted. Call the edge of the fourth falling event after F1 F5. On F5 the **measurement** F5 − F1, in PCLK cycles, is stored in SYNCCAP. If BTMIN ≤ measurement ≤ BTMAX, STATE becomes PID and, if ABEN = 1, BITTIME takes the measurement. Otherwise IFLAG.SYNCERR is set (an error event), BITTIME is unchanged and STATE becomes IDLE.

### Byte field reception

Byte fields are received in STATE PID and RXR. A falling event on an edge at which STATE is PID or RXR and RXBUSY = 0 is a **start edge** S; RXBUSY becomes 1. A bit timer is started on S with start phase ⌊M / 2⌋. On its tick number s + 1 the block takes **sample** s (s = 0 to 9), which is the value of FLVL before that edge:

- sample 0 is the start bit. If it is 1, RXBUSY becomes 0 and the field is abandoned with no other effect;
- samples 1 to 8 are data bits 0 to 7;
- sample 9 is the stop bit. Its edge is the **completion edge** of the field; RXBUSY becomes 0.

RXBUSY is 0 after every edge after which STATE is neither PID nor RXR, and a field in reception at such an edge is abandoned.

### Identifier field

On the completion edge P of a byte field in STATE PID, FRINFO.PID takes the received byte, and:

- if the stop bit is 0: IFLAG.FRAMERR is set (an error event) and STATE becomes IDLE;
- otherwise, if the parity bits are wrong: IFLAG.PARERR is set (an error event) and STATE becomes IDLE;
- otherwise IFLAG.HDR is set and the table is searched for ID:
  - no entry matches: STATE becomes IDLE;
  - the matching entry has MODE 1: STATE becomes RXR and RXCNT becomes 0;
  - the matching entry has MODE 2, TXRDY = 1 and TXSEL equals the entry number: STATE becomes TXW and TXCNT becomes 0;
  - the matching entry has MODE 2 otherwise: IFLAG.TXMISS is set and STATE becomes IDLE.

MHIT becomes 1 and MIDX the entry number if the stop bit is 1, the parity is right and an entry matches; otherwise MHIT and MIDX become 0.

### Subscribed response

A bit timer is started on P with start phase 0. A **response timeout** occurs on its tick number 14 × (N + 1) if STATE is RXR on that edge, unless that edge is the completion edge of the checksum field. A response timeout sets IFLAG.NORSP if RXCNT = 0, and otherwise IFLAG.RSPTO (an error event). STATE becomes IDLE. A completion edge of any other field that coincides with the response timeout has no effect of its own.

On the completion edge of a byte field in STATE RXR, with c the value of RXCNT:

- if the stop bit is 0: IFLAG.FRAMERR is set (an error event) and STATE becomes IDLE;
- otherwise, if c < N: the byte is data byte c and RXCNT becomes c + 1;
- otherwise (c = N, the checksum field): RXCNT becomes N + 1. If the byte differs from the checksum of the received data bytes (see "Checksum"), IFLAG.CKSERR is set (an error event) and STATE becomes IDLE. If it is equal, the response is **complete**:
  - if IFLAG.RXDONE = 0: data bytes 0 to N − 1 are stored in RXD0 and RXD1, bytes N to 7 of RXD0 and RXD1 become 0x00, RXINFO takes the identifier byte, N and the entry number, and IFLAG.RXDONE is set;
  - if IFLAG.RXDONE = 1: RXD0, RXD1 and RXINFO are unchanged and IFLAG.RXOVR is set;
  - STATE becomes IDLE, or SLEEP when the go-to-sleep rule of "Sleep and wake-up" applies.

### Published response

**Response space.** A bit timer is started on P with start phase 0. The response starts on its first tick whose number is greater than or equal to TXDLY + 1. Call that edge T0. On T0, STATE becomes TXR and the first field starts. A published response has no timeout.

**Fields.** The response consists of fields 0 to N: fields 0 to N − 1 carry transmit data bytes 0 to N − 1, field N carries the checksum of those bytes (see "Checksum"). A data byte is read from TXD0 or TXD1 on the start edge of its field.

On the start edge S of a field, `lin_tx_o` becomes 0 (start bit) and a bit timer is started with start phase 0. On its ticks:

| Tick | Effect |
|---|---|
| 1 to 8 | `lin_tx_o` takes data bit (tick − 1), least significant bit first. |
| 9 | `lin_tx_o` becomes 1 (stop bit). |
| 10 | The field ends and TXCNT increases by 1. |

**Read-back.** On each tick 1 to 10 of a field, the block compares the bit it has driven during the bit that ends on this tick with FLVL. If `lin_tx_o` = 1 and FLVL = 0, and no bit error has occurred earlier in this response, a **bit error** occurs: IFLAG.BITERR is set (an error event). This is the only use of the line the block makes in STATE TXW and TXR, apart from "Dominant runs".

**End of a field (tick 10).**
- If a bit error has occurred in this response, on this tick or earlier: the response stops. STATE becomes IDLE and `lin_tx_o` stays 1. TXRDY is unchanged.
- Otherwise, if the field is field N: the response is **sent**. IFLAG.TXDONE is set, TXRDY becomes 0 (see "Pending response") and STATE becomes IDLE.
- Otherwise this edge is the start edge of the next field.

`lin_tx_o` is 1 after every edge after which STATE is not TXR.

## Identifier parity

With ID0 to ID5 the bits 0 to 5 of the identifier byte:

- bit 6 must equal ID0 XOR ID1 XOR ID2 XOR ID4;
- bit 7 must equal NOT (ID1 XOR ID3 XOR ID4 XOR ID5).

Example: identifier 0x22 has ID1 = 1 and ID5 = 1. Bit 6 = 0 XOR 1 XOR 0 XOR 0 = 1, bit 7 = NOT (1 XOR 0 XOR 0 XOR 1) = 1, so the identifier byte is 0xE2.

## Checksum

The checksum of a response is computed with a 9-bit working sum S:

1. S starts at 0x00 for the classic checksum, and at the identifier byte (all 8 bits, parity included) for the enhanced checksum;
2. for each data byte D in order, byte 0 first: S = S + D, and then if S ≥ 256, S = S − 255;
3. the checksum is 255 − S.

Example: enhanced checksum, identifier byte 0x50, data bytes 0x4B and 0xA7. S = 0x50 + 0x4B = 0x9B. S = 0x9B + 0xA7 = 0x142, which is ≥ 256, so S = 0x43. Checksum = 0xFF − 0x43 = 0xBC.

## Pending response

TXRDY = 1 means software has armed the transmit data for the entry named by TXSEL. Same-edge collisions on TXRDY:

| On the same edge | TXRDY after the edge |
|---|---|
| EN = 0 | 0, whatever else happens |
| ARM written | 1, and TXSEL takes IDX, also when CANCEL is written or a response is sent on this edge |
| CANCEL written without ARM | 0 |
| A response is sent, no ARM written | 0 |

A CANCEL, or an ARM that changes TXSEL, does not affect a response whose identifier field has already completed. The identifier field uses TXRDY and TXSEL as they are before edge P.

## Sleep and wake-up

**Entering SLEEP.**
- A sleep command (CMD.SLEEP written as 1 on an edge at which EN = 1) in any STATE. A frame in progress is abandoned without any flag.
- The go-to-sleep rule: on the edge on which a subscribed response is complete, if SLPEN = 1, the identifier is 0x3C and data byte 0 is 0x00, IFLAG.SLEEP is set and STATE becomes SLEEP. The rules for RXDONE and RXOVR apply unchanged.

**In SLEEP** there is no step and `lin_tx_o` is 1. Entering and leaving SLEEP change no register other than STATE; all register writes act as in STATE IDLE.

**Leaving SLEEP.** On an edge in STATE SLEEP on which a wake-up event occurs or a wake command is written, STATE becomes IDLE. A wake command sets no flag.

## Flags and interrupt

| IFLAG bit | Name | Set on the edge of |
|---|---|---|
| 0 | BRK | a break event |
| 1 | HDR | an identifier field completed with stop bit 1 and right parity |
| 2 | RXDONE | a complete subscribed response that is stored |
| 3 | TXDONE | a sent published response |
| 4 | WAKE | a wake-up event |
| 5 | SLEEP | the go-to-sleep rule |
| 6 | NORSP | a response timeout with RXCNT = 0 |
| 7 | TXMISS | a matching MODE 2 entry without a pending response for it |
| 8 | RXOVR | a complete subscribed response while RXDONE = 1 |
| 9 | ERROVR | an error event that is not captured (see "Error capture") |
| 16 | SYNCERR | a sync field measurement outside BTMIN to BTMAX |
| 17 | PARERR | an identifier field with wrong parity |
| 18 | FRAMERR | a byte field completed with stop bit 0 |
| 19 | CKSERR | a wrong checksum byte |
| 20 | BITERR | a bit error |
| 21 | HDRTO | a header timeout |
| 22 | RSPTO | a response timeout with RXCNT not 0 |
| 23 | FABT | a break event while STATE is not IDLE |

A flag is set on the edge of its event whatever the value of IEN. A flag stays 1 until software writes 1 to it. Same-edge collisions on an IFLAG bit:

| On the same edge | Bit after the edge |
|---|---|
| its event occurs, with or without a write of 1 to the bit | 1 |
| a write of 1 to the bit, its event does not occur | 0 |

`IRQ` is the OR of all bits of IFLAG AND IEN, combinational from the two registers. A flag whose IEN bit is 0 does not drive `IRQ`. When a write sets an IEN bit whose flag is already 1, `IRQ` is 1 after the write edge.

## Error capture

**Error events** and their codes:

| CODE | Error event |
|---|---|
| 0 | none captured since reset |
| 1 | SYNCERR |
| 2 | PARERR |
| 3 | FRAMERR |
| 4 | CKSERR |
| 5 | BITERR |
| 6 | HDRTO |
| 7 | RSPTO |
| 8 | FABT |

Two error events never occur on the same edge.

An error event is **captured** when ERRCAP.VALID = 0, or when 1 is written to ERRCAP.VALID on the same edge. A captured error event sets VALID and loads:

- CODE with its code;
- ESTATE with STATE;
- BYTE with RXCNT if STATE is RXR, with the number of the field being transmitted if STATE is TXR, and with 0 otherwise;
- BIT, if STATE is TXR, with the position of the bit the block has been driving: 0 for the start bit, 1 to 8 for data bits 0 to 7, 9 for the stop bit; and with 0 otherwise.

Same-edge collisions on ERRCAP.VALID:

| On the same edge | Result |
|---|---|
| error event, VALID = 0 | captured, VALID = 1 |
| error event, VALID = 1, no write of 1 to VALID | not captured, capture fields unchanged, VALID = 1, IFLAG.ERROVR set |
| error event, VALID = 1, write of 1 to VALID | captured, VALID = 1, IFLAG.ERROVR not set |
| no error event, write of 1 to VALID | VALID = 0, capture fields unchanged |

ERRCNT increases by 1 on every error event, captured or not, and stays at 255 once it is 255. When ERRCNT is written on the edge of an error event, the written value is stored.
