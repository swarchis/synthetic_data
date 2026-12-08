# gen_lin: LIN responder node controller, APB interface

A LIN responder (slave) node controller for one shared single-wire LIN bus. The node watches the bus through a two-stage synchronizer and a programmable glitch filter, detects the break field, measures the bit time from the sync field (auto-baud), receives and parity-checks the protected identifier (PID), and looks the identifier up in an 8-entry response table. Each table entry either subscribes to the frame (receives 1 to 8 data bytes and a checksum into its data mailbox), publishes it (transmits its mailbox bytes and a checksum), or ignores it. Classic and enhanced checksums, bit-error detection while transmitting, header, response and bus-idle timeouts, the go-to-sleep command, wake-up pulse detection and generation, and 15 sticky event flags with an interrupt are included. Software controls the block through an APB3 slave port. All timing is counted in PCLK cycles.

The file `gen_r10_opus.v` contains these modules: `gen_lin` (top: APB registers, flags, interrupt), `lin_rxfront` (synchronizer and glitch filter), `lin_engine` (frame engine), and `lin_mbox` (one response table entry, instantiated 8 times). Tests use only the top-level ports.

## Ports (gen_lin)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Every register changes only on rising edges of PCLK. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: every register takes its reset value as soon as PRESETn is 0 and holds it while PRESETn is 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [11:2] are decoded; bits [31:12] and [1:0] are ignored. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt request, a register (see "Flags and interrupt"). Reset value 0. |
| lin_rx_i | in | 1 | Level of the LIN bus (0 = dominant, 1 = recessive). |
| lin_tx_o | out | 1 | Bus drive: 0 pulls the bus dominant, 1 releases it. Reset value 1. |

`lin_tx_o` is combinational from registers: it is 0 when the response transmitter drives a 0 or a wake-up pulse is active (see "Transmitting a response" and "Wake-up pulse generation"), otherwise 1. It therefore changes only just after rising edges of PCLK.

The node always judges the bus as **L = lin_rx_i AND lin_tx_o**: while it drives 0 it sees 0 whatever `lin_rx_i` is.

## Conventions

"Edge" means a rising edge of PCLK. The cycle *ending at* edge x is the clock period just before x. Every rule below that says what happens "at edge x" uses the values that registers and inputs hold in the cycle ending at x (values before the edge), and every register written at edge x shows its new value in the cycle after x. A register written by software at edge x is therefore used by the hardware from edge x+1 on.

An APB write *at edge x* is a write transfer whose access cycle (PSEL = PENABLE = PWRITE = 1) ends at x.

## APB writes and reads

- **Writes** happen at the edge ending a cycle with PSEL = 1, PENABLE = 1 and PWRITE = 1. The register selected by PADDR[11:2] takes the bits of PWDATA listed for it. Writes to read-only registers, to reserved bits and to unmapped addresses have no effect. There are no wait states and no error response.
- **Reads:** PRDATA is combinational and depends only on PADDR[11:2] and the register contents, in every cycle (not only during a read transfer, and whatever PSEL, PENABLE and PWRITE are). It shows the selected register with reserved bits as 0. Unmapped addresses, the reserved word of each mailbox, and the write-only CMD register read as 0x00000000.
- No read has a side effect.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x000 | CTRL | 14 | RW | 0x0000_0122 | [0] EN, [1] AUTOSLP, [3:2] reserved, [7:4] FILT, [11:8] RSPD, [13:12] IBS. |
| 0x004 | HDRCFG | 32 | RW | 0x0000_0200 | [15:0] BRKTH (break threshold, cycles), [31:16] HDRTO (header timeout, cycles; 0 = off). |
| 0x008 | WUPCFG | 32 | RW | 0x0400_0100 | [15:0] WUPTH (wake-up detection threshold, cycles), [31:16] WUPLEN (wake-up pulse length, cycles). |
| 0x00C | IDLECFG | 16 | RW | 0x0000_0000 | [15:0] IDLETO (bus-idle timeout in units of 1024 cycles; 0 = off). |
| 0x010 | STATUS | 6 | R | 0x0000_0010 | [2:0] STATE, [3] reserved, [4] LINE (the filtered bus level F), [5] WUPACT (a wake-up pulse is being driven). |
| 0x014 | BTIME | 16 | R | 0x0000_0000 | [15:0] the last sync field measurement (see "Header reception"). |
| 0x018 | FRAME | 28 | R | 0x0000_0000 | [7:0] PID, [10:8] IDX, [11] HIT, [13:12] MODE, [15:14] reserved, [23:16] CSUM, [27:24] NBYTES (see "FRAME register"). |
| 0x01C | FLAGS | 15 | RW1C | 0x0000_0000 | Sticky event flags (see "Flags and interrupt"). Writing 1 to a bit clears it. |
| 0x020 | IE | 15 | RW | 0x0000_0000 | Interrupt enable, one bit per FLAGS bit. |
| 0x024 | MIS | 15 | R | 0x0000_0000 | FLAGS AND IE. |
| 0x028 | CMD | 3 | W | (reads 0) | Command strobes: [0] SLEEP, [1] WAKE, [2] ABORT. Nothing is stored. |
| 0x02C | MBFULL | 8 | RW1C | 0x0000_0000 | Bit n: mailbox n holds received data that software has not acknowledged. Writing 1 to a bit clears it. |
| 0x030 | IPID | 32 | R | 0x4C49_4E01 | Constant identification value. |
| 0x100 + 16n | MBnCFG | 12 | RW | 0x0000_0000 | Entry n (n = 0 to 7) configuration: [5:0] ID, [7:6] MODE, [10:8] LEN, [11] ENH. |
| 0x104 + 16n | MBnD0 | 32 | RW | 0x0000_0000 | Entry n data bytes 0 to 3: byte j in bits [8j+7:8j]. |
| 0x108 + 16n | MBnD1 | 32 | RW | 0x0000_0000 | Entry n data bytes 4 to 7: byte 4+j in bits [8j+7:8j]. |
| 0x10C + 16n | (reserved) | - | - | - | Reads 0, writes ignored. |

All other offsets are unmapped. Every register is reset by PRESETn only; clearing EN resets no register.

### Field meanings

- **EN** (CTRL[0]): node enable. While EN = 0 the engine is held in the OFF state (see "Engine states").
- **AUTOSLP** (CTRL[1]): 1 = a received go-to-sleep command puts the node to sleep (see "Sleep").
- **FILT** (CTRL[7:4]): glitch filter length, 0 to 15.
- **RSPD** (CTRL[11:8]): response space for published responses, 0 to 15 bit times.
- **IBS** (CTRL[13:12]): inter-byte space for published responses, 0 to 3 bit times.
- **ID** (MBnCFG[5:0]): the 6-bit frame identifier of the entry.
- **MODE** (MBnCFG[7:6]): 00 OFF (the entry never matches), 01 SUBSCRIBE, 10 PUBLISH, 11 IGNORE (the entry matches its ID, and the node takes no part in the response).
- **LEN** (MBnCFG[10:8]): number of data bytes minus 1 (0 = 1 byte, 7 = 8 bytes). Below, **N** = LEN + 1 is the number of data bytes.
- **ENH** (MBnCFG[11]): 1 = enhanced checksum, 0 = classic checksum (see "Checksums").

## Bus input: synchronizer and glitch filter

The bus level L passes through two flip-flops S1 and S2 (both reset to 1): at every edge S1 takes L and S2 takes S1.

The glitch filter produces the **filtered level F** (reset 1, readable as STATUS.LINE) using a 4-bit counter C (reset 0). At every edge, with S2, F, C and FILT as they are before the edge:

- if S2 = F: C becomes 0;
- otherwise, if C = FILT: F takes S2 and C becomes 0;
- otherwise C increments by 1 (from 15 it wraps to 0).

For example, with FILT = 0, if L changes in the cycle ending at edge e and then stays, S1 changes at e, S2 at e+1 and F at e+2. With FILT = k, S2 must differ from F at k+1 consecutive edges, and F changes at the last of them.

A **fall of F** happens at edge e when F changes from 1 to 0 at e. The engine *sees* that fall at edge e+1 (the next edge).

The synchronizer, the filter and the dominant-time counter below run in every state, including OFF.

## Dominant-time counter, break hit and wake hit

A 16-bit counter LC (reset 0) counts consecutive cycles with F = 0. At every edge: if F = 1, LC becomes 0; otherwise LC increments by 1, except that at 0xFFFF it holds.

- A **break hit** occurs at edge x when, in the cycle ending at x, F = 0, BRKTH ≠ 0 and LC = BRKTH − 1. So if F falls at edge e and stays 0, the break hit is at edge e + BRKTH. BRKTH = 0 means break hits never occur.
- A **wake hit** occurs at edge x when F = 0, WUPTH ≠ 0 and LC = WUPTH − 1 in the cycle ending at x. WUPTH = 0 means wake hits never occur.

The thresholds are compared for equality only, so a hit happens at most once per dominant period. If a threshold is changed to a value at or below the current dominant time, no hit happens until F has been 1 again.

## Engine states

STATUS.STATE shows the engine state:

| STATE | Name | Meaning |
|---|---|---|
| 0 | OFF | EN = 0 (reset state). |
| 1 | SLEEP | Asleep: only wake-up detection runs. |
| 2 | IDLE | Awake, waiting for a break. |
| 3 | BREAK | Break detected, waiting for the break delimiter (F = 1). |
| 4 | SYNC | Measuring the sync field. |
| 5 | PID | Receiving the protected identifier. |
| 6 | RX | Receiving a subscribed response. |
| 7 | TX | Transmitting a published response. |

States 2 to 7 are **awake**. At every edge the engine applies the **first** rule in this list that matches (state, EN and command values as they are before the edge; "CMD.x at this edge" means a CMD write with bit x = 1 at this edge):

1. EN = 0: the state becomes OFF and the transmitter is released.
2. The state is OFF (and EN = 1): the state becomes IDLE.
3. The state is SLEEP: on a wake hit the state becomes IDLE (event WAKE); otherwise nothing happens. CMD.SLEEP and CMD.ABORT have no effect in this state.
4. The state is awake and either CMD.SLEEP is at this edge or an idle timeout occurs at this edge (see "Timeouts"): the state becomes SLEEP (event SLEEP) and the transmitter is released.
5. The state is awake and a break hit occurs: the state becomes BREAK, the transmitter is released, the header timer is cleared (event BRK). If the state was RX or TX, event ABT also occurs.
6. The state is awake and CMD.ABORT is at this edge: the state becomes IDLE and the transmitter is released.
7. Otherwise the rules of the current state apply (IDLE: nothing; the others are described below).

"The transmitter is released" means the response transmitter's level becomes 1 at that edge.

An **event** is recorded at the edge where its rule applies; the matching FLAGS bit sets at the next edge (see "Flags and interrupt").

## Header reception

**BREAK.** At each edge (rule 7): if a header timeout occurs, the state becomes IDLE (event HTO). Otherwise, if F = 1, the state becomes SYNC and the sync fall count E becomes 0.

**SYNC.** The engine counts falls of F with a count E (0 to 4) and a 16-bit measurement counter M. At each edge (rule 7):

- if a header timeout occurs, the state becomes IDLE (event HTO);
- otherwise, if a fall of F is seen at this edge:
  - with E = 0: E becomes 1 and M becomes 1;
  - with E = 4 (this is the fifth fall): BTIME takes M. If M < 32 the state becomes IDLE (event SYNERR); otherwise the state becomes PID with the receiver waiting for a start bit;
  - with E = 1, 2 or 3: E increments and M increments;
- otherwise, if E ≠ 0, M increments.

M stops at 0xFFFF (it never wraps). With a 0x55 sync byte the five falls are the falling edges at the start of the start bit and of data bits 1, 3, 5 and 7, eight bit times apart.

**Bit time.** From BTIME the engine uses **BT** = BTIME / 8 and **H** = BTIME / 16, both rounded down (BT = BTIME[15:3], H = BTIME[15:4]). The PID, RX and TX states are only entered after a sync field with BTIME ≥ 32, so there BT ≥ 4 and H ≥ 2. BTIME changes only at the fifth fall of a sync field.

**PID.** The receiver (next section) receives one byte. At each edge (rule 7) a header timeout, if it occurs, takes priority: the state becomes IDLE (event HTO) and the receiver does nothing at that edge. When the PID byte completes, see "Identifier check and table lookup".

## Byte receiver (PID and RX states)

The receiver is either *waiting* (for a start bit) or *in a byte*, and has a bit index B (0 = start bit, 1 to 8 = data bits 0 to 7, 9 = stop bit) and a timer T. It is waiting whenever the PID or RX state is entered. At each edge in PID or RX (rule 7, after the state's timeout check):

- Waiting: if a fall of F is seen at this edge, the receiver goes in a byte with B = 0 and T = H − 2.
- In a byte with T ≠ 0: T decrements.
- In a byte with T = 0: this edge is a **sample point**. T becomes BT − 1, and the sampled value is F in the cycle ending at this edge:
  - B = 0 (start bit): if F = 1 the receiver returns to waiting (a false start; nothing is reported); otherwise B becomes 1.
  - B = 1 to 8: F is the data bit B − 1 (bytes are sent least significant bit first); B increments.
  - B = 9 (stop bit): the receiver returns to waiting. If F = 0 the state becomes IDLE (event FERR) and the byte is discarded. If F = 1 the byte is complete.

So if F falls at edge e while the receiver is waiting, the start bit is sampled at edge e + H, data bit i (i = 0 to 7) at edge e + H + (i + 1) × BT, and the stop bit at edge e + H + 9 × BT.

## Identifier check and table lookup

When the PID byte completes at edge p:

- FRAME.PID takes the received byte and FRAME.NBYTES becomes 0.
- **Parity.** With ID = PID[5:0], the byte is valid when PID[6] = ID0 XOR ID1 XOR ID2 XOR ID4 and PID[7] = NOT (ID1 XOR ID3 XOR ID4 XOR ID5).
- **Invalid parity:** FRAME.HIT, FRAME.IDX and FRAME.MODE become 0 and the state becomes IDLE (event PERR).
- **Valid parity:** event HDR. An entry *matches* when its MODE ≠ 00 and its ID equals PID[5:0]. The matching entry with the lowest number is selected; later matching entries are not used. FRAME.HIT becomes 1 if an entry is selected, FRAME.IDX the selected entry number, FRAME.MODE its MODE (IDX and MODE become 0 when no entry matches). The table contents used are those before edge p. The engine also takes, at edge p, the selected entry's LEN (used for the whole response) and the initial checksum sum (see "Checksums"). Then:
  - MODE 01 (SUBSCRIBE): the state becomes RX, with the receiver waiting and the response byte index at 0;
  - MODE 10 (PUBLISH): the state becomes TX (see "Transmitting a response");
  - MODE 11 (IGNORE), or no entry selected: the state becomes IDLE.

Later writes to the selected entry's MBnCFG do not change the frame in progress. Its data bytes, however, are read from the mailbox when they are sent (see "Transmitting a response").

## Checksums

The checksum sum is 8 bits. Adding a byte b to a sum s gives s + b if that is at most 255, and s + b − 255 otherwise (an 8-bit add with the carry added back). The checksum byte on the bus is the bitwise inverse of the sum over the data bytes.

The sum starts at the PID byte (the full 8-bit PID) when the selected entry has ENH = 1 and PID[5:0] is neither 0x3C nor 0x3D (enhanced checksum). Otherwise it starts at 0 (classic checksum). Identifiers 0x3C and 0x3D therefore always use the classic checksum.

## Receiving a response (RX)

At each edge in RX (rule 7), if the response timeout occurs (see "Timeouts"), the state becomes IDLE (event RTO) and the receiver does nothing at that edge. Otherwise the byte receiver runs. Each completed byte increments FRAME.NBYTES. The response byte index k starts at 0:

- **Data byte** (k < N): it is kept as received byte k, added to the checksum sum, and k increments.
- **Checksum byte** (k = N): FRAME.CSUM takes the byte. If it equals the inverse of the sum, the response is **good** (event RXOK, and the commit below). Then, if AUTOSLP = 1, FRAME.PID[5:0] = 0x3C and received data byte 0 is 0x00, the state becomes SLEEP (event SLEEP as well). Otherwise the state becomes IDLE. If the byte differs from the inverse of the sum, the state becomes IDLE (event CERR) and nothing is committed.

**Commit.** At the edge after a good response's checksum byte completes, received bytes 0 to N − 1 are written into data bytes 0 to N − 1 of mailbox IDX (FRAME.IDX). Bytes N to 7 of the mailbox keep their values. At that same edge MBFULL[IDX] becomes 1, and if MBFULL[IDX] was already 1 before that edge, FLAGS.OVR sets as well. If software writes MBnD0 or MBnD1 of the same mailbox at the commit edge, the committed bytes take the received values and the other bytes of the written register take the written values.

## Transmitting a response (TX)

The transmitter has a level (the value it drives; it is 1 whenever the state is not TX), a byte index k (starting at 0), a bit index B (0 = start, 1 to 8 = data bits 0 to 7, 9 = stop), a space count S, a timer T, and one of three phases. At the PID edge p it enters the SPACE phase with T = BT − H − 1 and S = RSPD (RSPD as it is before edge p). At each edge in TX (rule 7):

- **SPACE**, T ≠ 0: T decrements. **SPACE**, T = 0 and S ≠ 0: S decrements and T becomes BT − 1. **SPACE**, T = 0 and S = 0: byte k begins. Its value is data byte k of mailbox IDX as stored before this edge when k < N, and the inverse of the checksum sum when k = N (data bytes are added to the sum here). The level becomes 0 (start bit), B becomes 0, T becomes H − 1, and the phase becomes CHECK.
- **CHECK**, T ≠ 0: T decrements. **CHECK**, T = 0: this edge is a **check point**. If F (in the cycle ending at this edge) differs from the level, the level becomes 1, the state becomes IDLE and event BERR occurs. Otherwise:
  - if B = 9 (stop bit): FRAME.NBYTES increments. If k = N, FRAME.CSUM takes the checksum byte just sent and the state becomes IDLE (event TXOK). If k < N, k increments, the phase becomes SPACE with T = BT − H − 1 and S = IBS (IBS as it is before this edge);
  - otherwise the phase becomes BOUNDARY with T = BT − H − 1.
- **BOUNDARY**, T ≠ 0: T decrements. **BOUNDARY**, T = 0: B increments, T becomes H − 1, the phase becomes CHECK, and the level becomes the next bit: data bit B − 1 of the byte for the new B = 1 to 8 (least significant bit first), and 1 (stop bit) for the new B = 9.

So the first start bit begins at edge p + (BT − H) + RSPD × BT, every bit lasts BT cycles, each check point is H edges after its bit begins, and the next byte begins (10 + IBS) × BT edges after the previous one began.

## Timeouts

**Header timeout.** A 16-bit header timer HT (reset 0) becomes 0 at every edge where rule 5 (break) applies. At every other edge where the state before the edge is BREAK, SYNC or PID, HT increments (from 0xFFFF it wraps to 0). In other states it holds. A header timeout occurs at edge x when the state is BREAK, SYNC or PID, HDRTO ≠ 0 and HT = HDRTO − 1 in the cycle ending at x. With HDRTO unchanged, this is the edge HDRTO cycles after the break hit. HDRTO = 0 turns the header timeout off.

**Response timeout.** In RX, if the state is still RX at edge r + 14 × (N + 1) × BT, where r is the edge at which RX was entered, the response timeout occurs at that edge. (14 × (N + 1) bit times is 1.4 times the nominal length of the response, N data bytes plus the checksum byte.) Published responses have no timeout.

**Bus-idle timeout.** An *idle cycle* is a cycle in which the state is awake, F = 1 and IDLETO ≠ 0. A 26-bit counter I (reset 0) increments at the end of every idle cycle and becomes 0 at the end of every other cycle (it wraps from 0x3FFFFFF to 0). An idle timeout occurs at edge x when the cycle ending at x is idle and I = IDLETO × 1024 − 1, that is, at the end of the (IDLETO × 1024)-th consecutive idle cycle. Its effect is rule 4.

## Sleep

The node enters SLEEP in three ways (rules 4 and RX): CMD.SLEEP, the bus-idle timeout, or a good response for identifier 0x3C whose data byte 0 is 0x00 while AUTOSLP = 1 (the LIN go-to-sleep command; it needs a SUBSCRIBE entry for ID 0x3C). Each one is event SLEEP. In SLEEP no break hits are acted on, and the only way out (other than EN = 0) is a wake hit (rule 3), which makes the state IDLE (event WAKE). LC keeps counting through the change of state, so after a wake hit a break hit can follow in the same dominant period if BRKTH > WUPTH.

## Wake-up pulse generation

A wake-up pulse flag WUPACT (reset 0, readable as STATUS.WUPACT) and a 16-bit counter W (reset 0). At every edge:

- if WUPACT = 1: if EN = 0 or W = 0, WUPACT becomes 0; otherwise W decrements;
- otherwise, if CMD.WAKE is at this edge, EN = 1, the state is SLEEP and WUPLEN ≠ 0 (all as before the edge): WUPACT becomes 1 and W becomes WUPLEN − 1.

While WUPACT = 1, `lin_tx_o` is 0. A pulse started at edge w therefore drives the bus dominant from edge w to edge w + WUPLEN (WUPLEN cycles), unless EN is cleared. CMD.WAKE has no effect while a pulse is active or when the state is not SLEEP. The pulse is seen on L like any other dominant level. It goes through the synchronizer and filter into LC, and can produce a wake hit and, after the state changes, a break hit. The pulse continues for its full length even after the state changes.

## FRAME register

FRAME.PID, HIT, IDX and MODE change only when a PID byte completes (see "Identifier check and table lookup"). A PID byte with a dominant stop bit (FERR) does not complete and changes nothing.

FRAME.NBYTES becomes 0 when a PID byte completes. It increments when a response byte completes: in RX at the stop-bit sample of each data and checksum byte (including a checksum byte that fails), and in TX at each stop-bit check point that passes.

FRAME.CSUM changes only when the checksum byte of a response completes. In RX it takes the received byte, whether the checksum is right or wrong. In TX it takes the transmitted byte, and only if the stop-bit check passes.

## Flags and interrupt

| Bit | Name | Event |
|---|---|---|
| 0 | BRK | A break hit was acted on (rule 5). |
| 1 | HDR | A PID with valid parity was received. |
| 2 | RXOK | A good subscribed response was received. |
| 3 | TXOK | A published response was transmitted completely. |
| 4 | PERR | A PID with invalid parity was received. |
| 5 | SYNERR | A sync field measured BTIME < 32. |
| 6 | FERR | A stop bit (of the PID or a response byte) was sampled dominant. |
| 7 | CERR | A received checksum byte was wrong. |
| 8 | BERR | A transmitted bit was read back wrong. |
| 9 | HTO | Header timeout. |
| 10 | RTO | Response timeout. |
| 11 | ABT | A break hit ended a response in progress (RX or TX). |
| 12 | OVR | A commit to a mailbox whose MBFULL bit was already 1. |
| 13 | SLEEP | The node entered SLEEP. |
| 14 | WAKE | A wake hit took the node out of SLEEP. |

Each FLAGS bit sets at the edge after the edge of its event (OVR: at the commit edge, which is the edge after the checksum byte). A write to FLAGS clears, at the write edge, every bit written as 1, except a bit that sets at that same edge (setting wins). Bits never clear otherwise. Bits 31:15 read 0.

MIS = FLAGS AND IE (combinational). IRQ is a register (reset 0) that takes OR of the 15 MIS bits at every edge, so it follows MIS one cycle late.

MBFULL bit n sets at each commit to mailbox n. A write to MBFULL clears, at the write edge, every bit written as 1, except a bit that sets at that same edge (setting wins).

## Commands

CMD is write-only. A write acts only at its own edge, through rules 3, 4 and 6 and the wake-up pulse rules:

- bit 0 SLEEP: rule 4 (awake states only);
- bit 1 WAKE: starts a wake-up pulse (SLEEP state only);
- bit 2 ABORT: rule 6 (awake states only). It reports no event.

When several bits are 1 in one write, each acts by its own rule. For example, SLEEP and ABORT together in an awake state give SLEEP (rule 4 comes first). WAKE together with SLEEP in an awake state does nothing more, because WAKE needs the state to be SLEEP before the edge.
