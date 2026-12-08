# gen_lin: LIN responder node controller with APB interface

A controller for one LIN responder (slave) node on a single-wire LIN bus. It watches the bus through a two-stage synchronizer and a programmable glitch filter, detects the break that starts every frame, measures the sync field to learn the bit time (auto-baud), receives the protected identifier (PID) and checks its parity, and looks the identifier up in a response table of 8 entries. For an identifier set to *publish* it transmits 1 to 8 data bytes from a transmit buffer plus a checksum, reading every bit back from the bus; for an identifier set to *subscribe* it receives the data bytes and the checksum into a receive buffer. It supports the classic and the enhanced checksum, a header timeout and a response timeout, the go-to-sleep command, wake-up pulse detection and generation, and 17 interrupt flags. All line timing is counted in PCLK cycles; bit times from 8 to 255 PCLK cycles are supported (the reset values suit a 2 MHz PCLK at 19200 baud). Software controls the block through an APB3 slave port.

The file contains: `gen_lin` (top: APB registers, buffers, interrupt flags), `gen_lin_line` (synchronizer, glitch filter, dominant-time counter), `gen_lin_rx` (byte receiver), `gen_lin_lookup` (identifier parity check and table lookup), `gen_lin_csum` (checksum step) and `gen_lin_frame` (frame sequencer, transmitter, timers, wake-up pulse). Tests use only the top-level ports.

## Ports (gen_lin)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Every register changes on the rising edge. |
| PRESETn | in | 1 | Reset, active low, **asynchronous** (see "Reset"). |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [11:2] are decoded. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (combinational, see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt request (a register, see "Interrupts"). |
| lin_rx_i | in | 1 | Level of the LIN bus: 1 = recessive (idle), 0 = dominant. |
| lin_tx_o | out | 1 | This node's drive: 0 = pull the bus dominant, 1 = release it. |

The bus is a wired-AND line. The block does not rely on `lin_rx_i` already containing its own drive: everything it does with the bus uses `lin_rx_i AND lin_tx_o`. A test may therefore hold `lin_rx_i` at 1 and the block still hears what it transmits.

## Conventions

- An **edge** is a rising edge of PCLK. A **cycle** is the time between two consecutive edges. Inputs are sampled at edges.
- Every rule of the form "on each edge: if C, then R becomes V" evaluates C and V with the values that inputs and registers have in the cycle that **ends** at that edge. R shows V from that edge on (in the cycle that begins there).
- An **event** is a condition that is true or false in each cycle. All actions listed for an event happen together at the edge that ends that cycle. So a flag set by an event in cycle k reads 1 from the edge that ends cycle k.
- "CMD.X is issued in a cycle" means that cycle is a write cycle (see below) to CMD with the PWDATA bit of X equal to 1.
- A register that no applicable rule changes keeps its value.
- Arithmetic on a counter of n bits is modulo 2^n unless a rule says that it stops.

## Reset

While PRESETn = 0 every register holds its reset value; the reset value is taken immediately when PRESETn falls, without a clock. The first edge with PRESETn = 1 follows the normal rules. After reset: `lin_tx_o` = 1, `IRQ` = 0, `PREADY` = 1, and `PRDATA` shows the reset value of the register selected by PADDR. The reset values of the registers in the register map are listed there; every other register named in this document has its reset value given where it is introduced.

## APB writes and reads

- **Write cycle:** a cycle with PSEL = 1, PENABLE = 1 and PWRITE = 1. The write takes effect at the edge that ends it. The register is selected by PADDR[11:2]; PADDR[31:12] and PADDR[1:0] are ignored (so 0x1004 and 0x0006 both select STATUS). The register takes the PWDATA bits listed for its fields; all other PWDATA bits are ignored.
- Writes to read-only registers (STATUS, IRQMASKED, PID, SYNCM, RXINFO, RXDATA0, RXDATA1) and to addresses that are not in the register map do nothing.
- **Reads:** PRDATA is combinational. In every cycle (not only during a read transfer, and whatever PSEL, PENABLE and PWRITE are) it shows the register selected by PADDR[11:2], with all bits that are not listed for the register reading 0. Addresses not in the register map, and CMD, read 0x00000000. Reading never changes anything: there are no read side effects.
- PREADY is always 1. There is no error response.

## Register map

Width is the number of the highest implemented bit plus 1; bits that are not listed below read 0 and ignore writes.

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | CTRL | 4 | RW | 0x00000000 | [0] EN: enable. [1] ABEN: auto-baud enable. [2] ASLP: enter sleep on a go-to-sleep command. [3] LOCK: receive buffer lock. |
| 0x04 | STATUS | 15 | R | 0x00000010 | [3:0] STATE. [4] LINE. [5] TXRDY. [6] RXFULL. [7] WUPACT. [11:8] BCNT. [14:12] ENTRY. |
| 0x08 | BAUD | 8 | RW | 0x00000068 | [7:0] bit time in PCLK cycles (104 after reset). Also loaded by the sync measurement when ABEN = 1. |
| 0x0C | TIMING | 13 | RW | 0x00000E10 | [3:0] FLT: glitch filter length (0). [7:4] RSP: response space (1). [12:8] RTOB: response timeout in bit times per byte (14). |
| 0x10 | BRKLEN | 12 | RW | 0x00000478 | [11:0] break threshold in PCLK cycles (1144). |
| 0x14 | HTO | 14 | RW | 0x00000000 | [13:0] header timeout in PCLK cycles; 0 = no header timeout. |
| 0x18 | WAKE | 28 | RW | 0x03E801F4 | [11:0] WAKELEN: wake-up detection threshold in PCLK cycles (500). [27:16] WUPLEN: length of a transmitted wake-up pulse (1000). Bits [15:12] are not implemented. |
| 0x1C | CMD | 6 | W | none | [0] TXARM. [1] TXCANCEL. [2] RXREL. [3] ABORT. [4] SLEEP. [5] WUP. Each bit written as 1 is a command for that write cycle; nothing is stored, and the register reads 0. |
| 0x20 | IRQSTAT | 17 | R, write 1 to clear | 0x00000000 | [16:0] interrupt flags (see "Interrupts"). |
| 0x24 | IRQEN | 17 | RW | 0x00000000 | [16:0] interrupt enables, same bit order. |
| 0x28 | IRQMASKED | 17 | R | 0x00000000 | [16:0] IRQSTAT AND IRQEN. |
| 0x2C | PID | 8 | R | 0x00000000 | [7:0] the last byte received as a protected identifier. |
| 0x30 | SYNCM | 11 | R | 0x00000000 | [10:0] the last sync field measurement. |
| 0x34 | RXINFO | 15 | R | 0x00000000 | [5:0] RXID. [10:8] RXDLEN. [14:12] RXENTRY. They describe the frame in the receive buffer. Bits [7:6] and [11] are not implemented. |
| 0x38 | TXDATA0 | 32 | RW | 0x00000000 | Transmit buffer bytes 0 to 3: byte 0 is [7:0], byte 3 is [31:24]. |
| 0x3C | TXDATA1 | 32 | RW | 0x00000000 | Transmit buffer bytes 4 to 7: byte 4 is [7:0], byte 7 is [31:24]. |
| 0x40 | RXDATA0 | 32 | R | 0x00000000 | Receive buffer bytes 0 to 3, same layout. |
| 0x44 | RXDATA1 | 32 | R | 0x00000000 | Receive buffer bytes 4 to 7, same layout. |
| 0x60 + 4n | TBLn, n = 0 to 7 | 12 | RW | 0x00000000 | Response table entry n: [5:0] ID. [7:6] MODE: 01 = subscribe, 10 = publish, 00 and 11 = entry not used. [10:8] DLEN: number of data bytes minus 1. [11] ENH: 1 = enhanced checksum, 0 = classic. |

Every RW register stores exactly the listed bits and reads them back; a write to it replaces all of its fields at once. STATUS reads the current values of the things described in the sections below (after reset LINE = 1, everything else 0).

## Line input path

This section runs on every edge, whatever EN and STATE are.

1. `bus = lin_rx_i AND lin_tx_o`.
2. **Synchronizer.** Two registers S1 and S2 (reset 1). On each edge S1 becomes `bus` and S2 becomes S1.
3. **Glitch filter.** LINE (STATUS bit 4, reset 1) is the filtered bus level; FC is a 4-bit counter (reset 0). On each edge the first matching line applies:
   - S2 = LINE: FC becomes 0.
   - FC = FLT: LINE becomes S2 and FC becomes 0.
   - otherwise: FC becomes FC + 1 (15 is followed by 0).

   FLT is the value the TIMING register holds in that cycle; a new FLT is used from the edge after the write.
4. **Falling-edge cycle.** LINEP (reset 1) becomes LINE on each edge. A cycle is a *falling-edge cycle* when LINE = 0 and LINEP = 1 in it.
5. **Dominant counter.** D is a 13-bit counter (reset 0). On each edge: if LINE = 1, D becomes 0; otherwise, if D is not 4096, D becomes D + 1; at 4096 it stays.
6. The **break condition** is true in a cycle with LINE = 0 and D = BRKLEN. The **wake condition** is true in a cycle with LINE = 0 and D = WAKELEN. Both compare with the register value of that cycle.

So with FLT = 0, a bus level sampled at edge n is in S1 from edge n, in S2 from edge n + 1 and in LINE from edge n + 2; a change of `lin_tx_o` at edge m (while `lin_rx_i` = 1) reaches LINE at edge m + 3.

## Frame sequencer

STATE (STATUS bits 3:0, reset 0) is the state of the frame sequencer:

| STATE | Name | Meaning |
|---|---|---|
| 0 | IDLE | Waiting for a break. |
| 1 | BREAK | A break was detected; waiting for the bus to become recessive. |
| 2 | SYNC | Measuring the sync field. |
| 3 | PID | Receiving the protected identifier. |
| 4 | RSPACE | Response space before a published response. |
| 5 | TXDATA | Transmitting data bytes. |
| 6 | TXCSUM | Transmitting the checksum byte. |
| 7 | RXDATA | Receiving data bytes. |
| 8 | RXCSUM | Receiving the checksum byte. |
| 9 | SLEEP | Asleep; waiting for a wake-up pulse. |

Values 10 to 15 never occur. TXBIT (reset 1) is the transmitter's drive register (see "Transmitter").

On each edge exactly one of the following rules applies: the first one in this list whose condition is true.

1. **Disabled.** EN = 0: STATE becomes IDLE and TXBIT becomes 1.
2. **Asleep.** STATE = SLEEP: if the wake condition is true, this is a **wake event**: STATE becomes IDLE and the WAKE flag is set. Otherwise nothing happens. (So in SLEEP the break condition, CMD.SLEEP and CMD.ABORT have no effect.)
3. **Sleep command from software.** CMD.SLEEP is issued: STATE becomes SLEEP and TXBIT becomes 1.
4. **Abort.** CMD.ABORT is issued: STATE becomes IDLE and TXBIT becomes 1.
5. **Break.** The break condition is true. This is a **break event**: STATE becomes BREAK, TXBIT becomes 1, the header timer HT becomes HTO, the BRK flag is set, and the FABT flag is set if STATE is not IDLE in this cycle.
6. **State rule.** Otherwise the rule of the current state applies (the sections below). In IDLE nothing happens.

Rules 1 to 5 change nothing except what they list. Everything in the state sections below (header timer, sync measurement, tick divider, response timer, transmitter, and every action taken on a byte event or a tick) advances or happens only on edges where rule 6 applies. The line input path, the byte receiver, the wake-up pulse generator, TXRDY, the receive buffer and the interrupt flags have their own rules, which are evaluated on every edge.

### Header timer

HT is a 14-bit counter (reset 0), loaded by a break event. On each edge where rule 6 applies in state BREAK, SYNC or PID:

- if HT is not 0, HT becomes HT - 1;
- if HT = 1, this is a **header timeout event**: STATE becomes IDLE and the HTO flag is set. The timeout has priority: on this edge BREAK does not go to SYNC, SYNC does not act on a falling-edge cycle (so there is no sync event), and PID does not act on a byte event.

HT = 0 never times out, so HTO = 0 switches the header timeout off. A write to the HTO register does not change HT.

### BREAK

On each edge where rule 6 applies in state BREAK: if there is no header timeout event and LINE = 1, STATE becomes SYNC and the edge count EC becomes 0.

### SYNC: bit time measurement

EC is a 3-bit edge count; M and H are 11-bit registers (all reset 0). On each edge where rule 6 applies in state SYNC:

- If EC is not 0 and M is not 2047, M becomes M + 1 (M stops at 2047).
- If there is no header timeout event and the cycle is a falling-edge cycle:
  - EC = 0: EC becomes 1 and M becomes 1 (instead of the increment above).
  - EC = 1, 2 or 3: EC becomes EC + 1; when EC = 2, H becomes M.
  - EC = 4: this is the **sync event**. Let T = M in this cycle. SYNCM becomes T. Let BT = floor((T + 4) / 8). The measurement is *valid* when 8 <= BT <= 255 and |T - 2 x H| <= floor(T / 16).
    - Valid: STATE becomes PID; and if ABEN = 1, BAUD becomes BT (a write to BAUD in the same cycle is then lost).
    - Not valid: STATE becomes IDLE and the SYNCERR flag is set. BAUD does not change.

So T is the number of cycles from the first to the fifth falling-edge cycle seen in SYNC (8 bit times of a 0x55 sync byte), and H is the number of cycles from the first to the third.

### Byte receiver

The receiver is **armed** in a cycle in which STATE is PID, RXDATA or RXCSUM. It has an active flag (reset 0), a latched bit time RB (8 bits), a cycle counter P (8 bits), a bit number K (4 bits) and an 8-bit shift register (all reset 0). On each edge the first matching line applies:

- Not armed: the receiver becomes not active.
- Armed and not active: if the cycle is a falling-edge cycle, the receiver becomes active, RB becomes BAUD, P becomes 0 and K becomes 0.
- Armed and active: both of the following are applied, each with the values of P and K before the edge:
  - *Sample.* If P = floor(RB / 2):
    - K = 0 (start bit): if LINE = 1 the receiver becomes not active (a false start; no flag is set). If LINE = 0 nothing happens.
    - K = 1 to 8 (data bits): the shift register shifts right by one bit and its bit 7 becomes LINE. The first data bit received ends in bit 0.
    - K = 9 (stop bit): the receiver becomes not active. This cycle is a **byte event**. The *received byte* is the shift register value in this cycle (all 8 data bits are already in it). The byte has a *framing error* if LINE = 0 in this cycle.
  - *Count.* If P = (RB - 1) mod 256, P becomes 0 and K becomes K + 1; otherwise P becomes P + 1.

The receiver uses RB, the BAUD value of the falling-edge cycle that started the byte, for the whole byte. A falling-edge cycle while the receiver is active does not start a byte.

### PID: header reception

On each edge where rule 6 applies in state PID, if there is no header timeout event and the cycle is a byte event:

- The PID register becomes the received byte (also when one of the two errors below is found).
- Framing error: STATE becomes IDLE and the FRAMERR flag is set.
- Otherwise, parity error: STATE becomes IDLE and the PARERR flag is set. With b = the received byte, the parity is correct when b[6] = b[0] XOR b[1] XOR b[2] XOR b[4] and b[7] = NOT (b[1] XOR b[3] XOR b[4] XOR b[5]).
- Otherwise this is a **header event**: the HDR flag is set and the identifier b[5:0] is looked up in the response table as it is in this cycle. Entry n *matches* when its MODE is 01 or 10 and its ID equals b[5:0]. If several entries match, the one with the lowest n is used.
  - No entry matches: STATE becomes IDLE.
  - Entry n matches: ENTRY (STATUS bits 14:12, reset 0) becomes n; the frame length FL becomes the entry's DLEN and the frame identifier FID becomes b[5:0] (3-bit and 6-bit registers, reset 0); BCNT (STATUS bits 11:8, reset 0) becomes 0; the tick divider TD becomes 0; and the checksum accumulator A becomes b (all 8 bits, parity included) if the frame uses the enhanced checksum, or 0 if it uses the classic one. The frame uses the enhanced checksum when the entry's ENH = 1 and b[5:0] is neither 0x3C nor 0x3D. Then:
    - MODE = 01 (subscribe): STATE becomes RXDATA and the response timer RT becomes RTOB x (DLEN + 2).
    - MODE = 10 (publish) and TXRDY = 1: STATE becomes RSPACE and the space counter SP becomes RSP.
    - MODE = 10 and TXRDY = 0: STATE becomes IDLE and the TXMISS flag is set.

The frame has FL + 1 data bytes. Later writes to the table do not change FL, FID or ENTRY of the frame in progress.

### Tick divider

TD is an 8-bit counter (reset 0). On each edge where rule 6 applies in state RSPACE, RXDATA or RXCSUM: the cycle is a **tick** if TD = (BAUD - 1) mod 256, using the BAUD value of that cycle. At a tick TD becomes 0; otherwise TD becomes TD + 1 (255 is followed by 0).

### RSPACE: response space

SP is a 4-bit counter (reset 0). On each edge where rule 6 applies in state RSPACE and the cycle is a tick:

- SP is not 0: SP becomes SP - 1.
- SP = 0: this is the **response start**. STATE becomes TXDATA, the transmitter starts transmit buffer byte 0 (see "Transmitter"), A becomes csum(A, that byte), and TXRDY becomes 0 (see "Transmit buffer").

TXRDY is not looked at again after the header event.

### Transmitter (TXDATA and TXCSUM)

`lin_tx_o` = TXBIT AND NOT WUPACT (see "Wake-up pulse generator" for WUPACT). The transmitter has a latched bit time TB (8 bits), a cycle counter TP (8 bits), a bit number TK (4 bits) and an 8-bit shift register TSH (all reset 0).

*Starting a byte with value v* at an edge means: TXBIT becomes 0 (the start bit), TP becomes 0, TK becomes 0, TB becomes BAUD and TSH becomes v.

On each edge where rule 6 applies in state TXDATA or TXCSUM:

- If TP is not (TB - 1) mod 256: TP becomes TP + 1.
- Otherwise the cycle is the last cycle of a bit, and the first matching line applies:
  - LINE is not equal to TXBIT: a **bit error**. STATE becomes IDLE, TXBIT becomes 1 and the BITERR flag is set.
  - TK = 9 (the stop bit ends) in state TXDATA: BCNT becomes BCNT + 1. If BCNT = FL (before the increment), STATE becomes TXCSUM and the transmitter starts a byte with value NOT A (bitwise). Otherwise the transmitter starts transmit buffer byte number BCNT + 1, and A becomes csum(A, that byte).
  - TK = 9 in state TXCSUM: STATE becomes IDLE, TXBIT stays 1 and the TXDONE flag is set.
  - TK = 0 to 8: TP becomes 0, TK becomes TK + 1, TXBIT becomes TSH[0] if TK is 0 to 7 or 1 (the stop bit) if TK = 8, and TSH shifts right by one bit.

So every byte is a start bit (0), 8 data bits with bit 0 first, and a stop bit (1); each bit lasts TB cycles (256 if TB = 0), and bytes follow each other without a gap. Every bit, including start and stop bits, is compared with LINE in its last cycle. A transmit buffer byte and BAUD are read in the cycle that ends at the edge where the byte starts, so a write to TXDATA0, TXDATA1 or BAUD during a response affects the bytes that start after it.

### RXDATA and RXCSUM: receiving a response

RT is a 9-bit counter (reset 0). The assembly buffer is 8 bytes (reset 0). On each edge where rule 6 applies in state RXDATA or RXCSUM:

- If the cycle is a tick and RT is not 0, RT becomes RT - 1.
- If the cycle is a tick and RT = 1, this is a **response timeout event**: STATE becomes IDLE, and the NORESP flag is set if BCNT = 0, otherwise the RTO flag is set. Nothing else below happens on this edge.
- Otherwise, if the cycle is a byte event:
  - Framing error: STATE becomes IDLE and the FRAMERR flag is set.
  - Otherwise in RXDATA: assembly buffer byte number BCNT becomes the received byte, A becomes csum(A, received byte), and BCNT becomes BCNT + 1. If BCNT = FL (before the increment), STATE becomes RXCSUM.
  - Otherwise in RXCSUM: if the received byte is not equal to NOT A (bitwise), STATE becomes IDLE and the CSUMERR flag is set. If it is equal, this is a **good frame**: see "Receive buffer" for what is stored, and
    - if FID = 0x3C and assembly buffer byte 0 is 0x00, the frame is a go-to-sleep command: the SLPCMD flag is set, and STATE becomes SLEEP if ASLP = 1, or IDLE if ASLP = 0;
    - otherwise STATE becomes IDLE.

RT = 0 never times out, so RTOB = 0 switches the response timeout off. Nothing clears the assembly buffer except reset: bytes that a frame does not overwrite keep the values that earlier frames (good or not) left there.

### Checksum

csum(a, v) for two 8-bit values is: s = a + v as a 9-bit sum; the result is (s mod 256) + floor(s / 256), kept to 8 bits (the carry is added back in). A is 8 bits (reset 0). The checksum byte of a frame is the bitwise NOT of A after all data bytes have been added.

## Transmit buffer and TXRDY

TXDATA0 and TXDATA1 form the 8-byte transmit buffer. TXRDY (STATUS bit 5, reset 0) says that the buffer is armed for the next published response. On each edge:

- if CMD.TXARM is issued, TXRDY becomes 1;
- otherwise, if CMD.TXCANCEL is issued or the cycle is a response start, TXRDY becomes 0.

TXARM, TXCANCEL and RXREL work whatever EN and STATE are.

## Receive buffer

RXDATA0 and RXDATA1 form the 8-byte receive buffer. RXFULL (STATUS bit 6, reset 0) says that it holds a frame that software has not released. On an edge that ends a cycle with a good frame, with *full* = RXFULL AND NOT (CMD.RXREL is issued in this cycle):

- If *full* = 1 and LOCK = 1: the OVR flag is set; the receive buffer, RXINFO and RXFULL do not change, and RXDONE is not set. The new frame is lost.
- Otherwise: all 8 bytes of the assembly buffer are copied to the receive buffer (as they are in this cycle), RXID becomes FID, RXDLEN becomes FL, RXENTRY becomes ENTRY, RXFULL becomes 1 and the RXDONE flag is set. If *full* = 1 (and LOCK = 0), the OVR flag is set as well: the old frame was overwritten.

On any other edge, RXFULL becomes 0 if CMD.RXREL is issued. The go-to-sleep check in the previous section does not depend on whether the frame was stored.

## Wake-up pulse generator

WUPACT (STATUS bit 7, reset 0) is 1 while the block drives a wake-up pulse; WC is a 12-bit counter (reset 0). On each edge the first matching line applies:

- EN = 0: WUPACT becomes 0.
- WUPACT = 1: if WC = 0, WUPACT becomes 0; otherwise WC becomes WC - 1.
- CMD.WUP is issued and STATE is IDLE or SLEEP: WUPACT becomes 1 and WC becomes WUPLEN.

So a pulse holds `lin_tx_o` at 0 for WUPLEN + 1 cycles, with the WUPLEN value of the write cycle. CMD.WUP in any other state, or while WUPACT = 1, does nothing. The block hears its own pulse through the line input path like any other dominant level.

## Interrupts

IRQSTAT has 17 flags (reset 0):

| Bit | Name | Set by |
|---|---|---|
| 0 | BRK | break event |
| 1 | HDR | header event (a PID with no framing error and correct parity, whether or not an entry matches) |
| 2 | RXDONE | good frame stored in the receive buffer |
| 3 | TXDONE | checksum byte of a published response completely transmitted |
| 4 | SYNCERR | sync event with a measurement that is not valid |
| 5 | PARERR | PID parity error |
| 6 | FRAMERR | framing error in a PID, data or checksum byte |
| 7 | CSUMERR | checksum mismatch |
| 8 | BITERR | bit error while transmitting |
| 9 | HTO | header timeout event |
| 10 | RTO | response timeout event with BCNT not 0 |
| 11 | NORESP | response timeout event with BCNT = 0 |
| 12 | OVR | good frame with *full* = 1 (see "Receive buffer") |
| 13 | TXMISS | header event for a publish entry while TXRDY = 0 |
| 14 | SLPCMD | go-to-sleep command received |
| 15 | WAKE | wake event |
| 16 | FABT | break event while STATE was not IDLE |

On each edge, each flag becomes: (flag AND NOT clear) OR set, where *set* is 1 if its event occurs in the cycle and *clear* is 1 if the cycle is a write cycle to IRQSTAT with that PWDATA bit equal to 1. So an event wins over a clear on the same edge. Writing 0 to a bit does nothing.

`IRQ` is a register (reset 0): on each edge it becomes 1 if (IRQSTAT AND IRQEN) is not zero in the cycle that ends there, else 0. So `IRQ` follows IRQMASKED one cycle later.

## Timing examples

These follow from the rules above; they were checked in simulation and are given to fix the cycle counting.

- **Break and header timeout.** EN = 1, STATE = IDLE, FLT = 0, BRKLEN = 88, HTO = 100, IRQEN = 0x00001. `lin_rx_i` is sampled low for the first time at edge n and stays low. LINE reads 0 from edge n + 2. The break event is in the cycle that begins at edge n + 90; STATE = BREAK and IRQSTAT.BRK = 1 from edge n + 91; `IRQ` = 1 from edge n + 92. The header timeout event is in the cycle that begins at edge n + 190; STATE = IDLE and IRQSTAT.HTO = 1 from edge n + 191.
- **Wake-up pulse.** EN = 1, STATE = SLEEP, FLT = 0, WAKELEN = 20, WUPLEN = 30, `lin_rx_i` = 1. CMD.WUP is issued in the cycle that begins at edge w. `lin_tx_o` = 0 from edge w + 1 to edge w + 32 (31 cycles). LINE = 0 from edge w + 4 to edge w + 35. The wake event is in the cycle that begins at edge w + 24; STATE = IDLE and IRQSTAT.WAKE = 1 from edge w + 25.
- **Subscribed frame.** EN = 1, ABEN = 1, BAUD = 20, FLT = 0, RTOB = 14, BRKLEN = 88, TBL0 = 0x155 (subscribe, ID 0x15, 2 data bytes, classic). `lin_rx_i` is low for 104 cycles (break) and high for 8; then a sync byte 0x55, the PID 0x55, the data bytes 0x55 and 0x55 and the checksum 0x55 follow without gaps at 8 cycles per bit. The start bit of the PID is sampled low for the first time at edge p. The sync event sets SYNCM = 64 and BAUD = 8. The header event is in the cycle that begins at edge p + 79; IRQSTAT.HDR = 1 and STATE = RXDATA from edge p + 80; STATE = RXCSUM from edge p + 240; the good frame is in the cycle that begins at edge p + 319; from edge p + 320 RXDONE = 1, RXFULL = 1, STATE = IDLE, RXDATA0 = 0x00005555 and RXINFO = 0x00000115. If `lin_rx_i` stays 1 after the PID instead, the response timeout event is in the cycle that begins at edge p + 415 and IRQSTAT.NORESP = 1 from edge p + 416.
- **Published response.** BAUD = 8, FLT = 0, RSP = 1, a publish entry with DLEN = 1 and ENH = 0, TXRDY = 1, TXDATA0 = 0x12345678. The start bit of the PID is sampled low on `lin_rx_i` for the first time at edge p, and `lin_rx_i` stays 1 after the PID. `lin_tx_o` falls at edge p + 96 and sends 0x78, 0x56 and the checksum 0x31, 8 cycles per bit. The TXDONE flag is set at edge p + 336.
