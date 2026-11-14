# gen_uart: 16550-style UART with APB interface

A serial port in the style of the 16550: a transmitter and a receiver with 16-entry TX and RX FIFOs, a 16-bit integer plus 4-bit fractional baud divisor with 16 baud ticks per bit, 5 to 8 data bits, none / even / odd / stick parity, 1, 1.5 or 2 stop bits, a 9-bit multidrop mode with a receive address filter, a synchronizer and glitch filter on the receive pin, 3-sample majority voting at the middle of every received bit, parity / framing / break flags stored with every received character, a receiver character timeout, a programmable RX trigger level, a programmable THR-empty mode with a TX empty trigger, overrun detection, busy detection on writes to the line settings, a transmitter halt, a prioritized interrupt identification register, and internal loopback. Software controls it through an APB3 slave port. Unlike the original 16550, the divisor has its own registers (there is no DLAB bit).

The file `gen_r1_opus.v` contains the modules `gen_uart` (top: APB registers, line status, interrupts), `gen_uart_baud`, `gen_uart_txfifo`, `gen_uart_rxfifo`, `gen_uart_tx`, `gen_uart_rxfront`, `gen_uart_rx`, `gen_uart_rxto` and `gen_uart_addrf`. Tests use only the top-level ports.

## Ports (gen_uart)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Every register changes only on the rising edge of PCLK. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: every register takes its reset value as soon as PRESETn is 0 and holds it while PRESETn is 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [11:2] are decoded; bits [31:12] and [1:0] are ignored. |
| PWDATA | in | 32 | Write data. Only bits [15:0] are used by any register. |
| PRDATA | out | 32 | Read data (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1 (no wait states). There is no error response. |
| rxd_i | in | 1 | Serial receive input (idle high). |
| txd_o | out | 1 | Serial transmit output (idle high). |
| IRQ | out | 1 | Interrupt request, active high, registered (see "Interrupts"). |

## Conventions

- A *cycle* is the time between two rising edges of PCLK; "the edge ending the cycle" is the rising edge at its end. Every rule below uses register and input values **as they are during the cycle**, and every update it causes takes effect at the edge ending that cycle. A register written by APB therefore shows its new value, and affects other logic, from the next cycle on.
- "Set" means becomes 1, "clear" means becomes 0.

## APB writes and reads

- **Write transfer:** a cycle with PSEL = 1, PENABLE = 1 and PWRITE = 1. The register selected by PADDR[11:2] takes the PWDATA bits listed for it at the edge ending that cycle, except for blocked writes (see "Busy detection"). Writes to read-only registers, to reserved bits and to unmapped addresses do nothing.
- **Read transfer:** a cycle with PSEL = 1, PENABLE = 1 and PWRITE = 0. Read side effects (RBR pop, LSR clears, IIR clearing the THRE pending flag, USR clearing the busy-detect flag) happen at the edge ending the read transfer cycle, and only for read transfers.
- **PRDATA** is combinational and depends only on PADDR[11:2] and the current register state, in every cycle (not only during transfers). It shows the selected register zero-extended to 32 bits. Reserved bits read 0. Unmapped addresses read 0.
- THR and FCR are write only. Offset 0x00 reads RBR and offset 0x08 reads IIR.

## Register map

Offsets are PADDR[11:0] with PADDR[1:0] ignored.

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | RBR | 9 | R | 0x000 | Receive buffer: [7:0] data and [8] address flag A of the oldest RX FIFO entry; 0x000 when the RX FIFO is empty. A read transfer removes that entry. |
| 0x00 | THR | 9 | W | – | Transmit holding: a write transfer pushes PWDATA[8:0] (bit 8 is the address flag) into the TX FIFO. |
| 0x04 | IER | 8 | RW | 0x00 | Interrupt enable: [0] ERBFI (received data and timeout), [1] ETBEI (THR empty), [2] ELSI (receiver line status), [7] PTIME (programmable THRE mode). Bits [6:3] reserved. |
| 0x08 | IIR | 8 | R | 0x01 | Interrupt identification (see "Interrupts"). A read transfer can clear the THRE pending flag. |
| 0x08 | FCR | 8 | W | – | FIFO control (see "FIFO control"). Its stored fields FIFOE, TET and RT reset to 0. |
| 0x0C | LCR | 7 | RW | 0x03 | Line control: [1:0] WLS, [2] STB, [3] PEN, [4] EPS, [5] SP, [6] BC. Bit 7 reserved. Bits [5:0] are protected (see "Busy detection"). |
| 0x10 | MCR | 8 | RW | 0x00 | Modem control: [4] LOOP (internal loopback). All other bits reserved. |
| 0x14 | LSR | 8 | R | 0x60 | Line status (see "Line status"). A read transfer has side effects. |
| 0x18 | – | – | – | – | Unmapped. |
| 0x1C | SCR | 8 | RW | 0x00 | Scratch: stores PWDATA[7:0], no other effect. |
| 0x20 | DLR | 16 | RW | 0x0000 | Integer baud divisor, PWDATA[15:0] (see "Baud generator"). Protected. |
| 0x24 | DLF | 4 | RW | 0x0 | Fractional baud divisor in sixteenths, PWDATA[3:0]. Bits [31:4] reserved. Protected. |
| 0x28 | RFL | 5 | R | 0x00 | RX FIFO level, 0 to 16. |
| 0x2C | TFL | 5 | R | 0x00 | TX FIFO level, 0 to 16. |
| 0x30 | XCR | 8 | RW | 0x40 | Extended receive control: [3:0] GFLEN (glitch filter length, PCLK cycles), [7:4] TOC (receiver timeout length in character times; 0 = no timeout). |
| 0x34 | USR | 6 | R | 0x10 | UART status: [0] BUSY, [1] TBUSY, [2] RBUSY, [3] RBRK, [4] RLINE, [5] RSEL. A read transfer clears the busy-detect flag. |
| 0x38 | MDR | 16 | RW | 0x0000 | Multidrop control: [0] MDE (9-bit mode), [1] AME (address match enable), [15:8] MADDR (match address). Bits [7:2] reserved. Protected. |
| 0x3C | TCR | 1 | RW | 0x0 | Transmit control: [0] HTX (halt transmitter). Bits [31:1] reserved. |
| 0x40 to 0xFFC | – | – | – | – | Unmapped. |

**LCR fields.**
- WLS: data bits per character, 5 + WLS (00 = 5, 01 = 6, 10 = 7, 11 = 8).
- STB: 0 = one stop bit. 1 = two stop bits, except 1.5 stop bits when WLS = 00.
- PEN: 1 = a parity bit follows the data bits (in frames with MDE = 0; see "Multidrop mode").
- EPS and SP give the parity bit, computed over the 5 + WLS data bits only:
  - SP = 0, EPS = 1 (even): the parity bit is the XOR of the data bits;
  - SP = 0, EPS = 0 (odd): the parity bit is the inverse of the XOR of the data bits;
  - SP = 1, EPS = 1: the parity bit is 0;
  - SP = 1, EPS = 0: the parity bit is 1.
- BC: break control (see "Transmitter").

**USR fields** (read only; the only side effect of a read transfer is clearing the busy-detect flag):
- BUSY: the line is busy (see "Busy detection").
- TBUSY: the transmitter is busy (see "Transmitter").
- RBUSY: the receiver is in a frame (see "Receiver").
- RBRK: the receiver is waiting for the line to return to 1 after a break character.
- RLINE: the receive line, the glitch filter output (see "Receive input path").
- RSEL: the address filter's selected state (see "Multidrop mode").

## Baud generator

The baud generator has a counter (reset 0) and a 4-bit fraction accumulator A (reset 0). On every rising edge the first rule that applies updates them:
1. If DLR is 0 during the cycle, the counter becomes 0 and A becomes 0.
2. If the counter is 0 or 1, it **reloads**: with S = A + DLF (0 to 30), the counter becomes DLR + 1 when S is 16 or more and DLR otherwise, and A becomes S modulo 16.
3. Otherwise the counter decreases by 1.

DLR and DLF act only through these rules, with their values during the cycle; a write to DLR or DLF does not change the counter or A. A **tick** is a cycle in which the counter equals 1. The transmitter, the receiver and the receiver timeout advance only in tick cycles, and all their durations below are counted in ticks.

## Busy detection

The line is **busy** in a cycle in which the TX FIFO is non-empty, or the transmitter is busy (USR.TBUSY = 1), or the receiver is in a frame (USR.RBUSY = 1). USR.BUSY shows this.

LCR bits [5:0], DLR, DLF and MDR are **protected**. A write transfer to LCR, DLR, DLF or MDR in a cycle in which the line is busy is **blocked**:
- a blocked DLR, DLF or MDR write changes nothing in that register;
- a blocked LCR write keeps LCR bits [5:0] unchanged, but BC still takes PWDATA[6];
- every blocked write sets the busy-detect flag.

A write transfer to those registers in a cycle in which the line is not busy is a normal write.

**Busy-detect flag** (reset 0): set at the edge ending a blocked write; cleared at the edge ending a USR read transfer; otherwise holds. (A blocked write and a USR read transfer cannot be in the same cycle.)

## FIFOs

Both FIFOs keep their entries in order and report a level (RFL, TFL). Their **capacity** is 16 entries when FCR.FIFOE = 1 (FIFO mode) and 1 entry when FIFOE = 0 (character mode). A FIFO is *full* when its level equals its capacity.

**TX FIFO** (9-bit entries: 8 data bits and the address flag):
- A THR write transfer is *accepted* when the TX FIFO is not full during that cycle. An accepted write adds PWDATA[8:0] as the newest entry at the edge ending the cycle. A THR write while the FIFO is full is ignored, even if the transmitter removes an entry at the same edge.
- The transmitter removes the oldest entry when it starts a frame (see "Transmitter").
- An accepted write and a removal at the same edge both happen; the level is unchanged.

**RX FIFO** (entries of 8 data bits, the address flag A, and the PE, FE and BI flags of that character):
- A character is added when the receiver completes it and the address filter keeps it (see "Receive FIFO and overrun").
- An RBR read transfer while the RX FIFO is non-empty removes the oldest entry at the edge ending the cycle. An RBR read of an empty FIFO returns 0x000 and removes nothing.
- An addition and a removal at the same edge both happen; the level is unchanged.

**Clearing:** a FIFO clear (from FCR) empties the FIFO at the edge ending the FCR write transfer. It overrides every addition and removal of that FIFO at the same edge. Clearing the TX FIFO does not stop a frame the transmitter has already started. If the transmitter starts a frame at the same edge as a TX FIFO clear, it still starts that frame with the oldest entry, and the FIFO is empty after the edge.

## FIFO control (FCR, write only)

A write transfer to offset 0x08 with W = PWDATA[7:0] does the following at the edge ending the cycle:
- FIFOE takes W[0].
- If W[0] differs from the current FIFOE, both FIFOs are cleared.
- If W[0] = 1: W[1] = 1 clears the RX FIFO, W[2] = 1 clears the TX FIFO, TET takes W[5:4] and RT takes W[7:6].
- If W[0] = 0, W[7:1] are ignored: TET and RT keep their values and W[1], W[2] clear nothing.
- W[3] has no effect.

RT selects the RX trigger level: 00 = 1, 01 = 4, 10 = 8, 11 = 14 entries. TET selects the TX empty trigger: 00 = 0, 01 = 2, 10 = 4, 11 = 8 entries. RT is used only while FIFOE = 1, and TET only in programmable THRE mode (see "Interrupts").

FCR writes are never blocked and do not change the transmitter, the receiver, OE, the THRE pending flag (except through the "becomes empty" rule in "Interrupts") or any other register.

## Transmitter

The transmitter has a *line bit* register (reset 1) and is either idle or busy (reset: idle). The *serial bit* is 0 while LCR.BC = 1 and the line bit otherwise. `txd_o` is 1 while MCR.LOOP = 1 and the serial bit otherwise. Both are combinational, so `txd_o` changes right after the edge that changes BC, LOOP or the line bit.

**Frame start.** In a tick cycle in which the TX FIFO is non-empty, TCR.HTX = 0, and the transmitter is either idle or in the last tick of a stop period (below), the transmitter starts a frame at the edge ending that cycle: it removes the oldest TX FIFO entry, captures WLS, STB, PEN, EPS and SP from LCR and MDE from MDR for the whole frame, sets the line bit to 0 (the start bit) and is busy. Changes of these fields after that edge do not affect the frame.

**Bit timing.** Number the ticks that follow the edge on which a bit began as 1, 2, 3, ...
- The start bit, each data bit and the ninth bit end at the edge ending their tick 16. At that edge the line bit takes the next bit's value.
- The data bits are bits 0 to 4 + WLS of the removed entry, bit 0 first. Entry bits 5 + WLS to 7 are not sent.
- If MDE = 1 or PEN = 1, a ninth bit follows the last data bit: bit 8 of the removed entry when MDE = 1, otherwise the parity bit (see "LCR fields"). If MDE = 0 and PEN = 0 there is no ninth bit and entry bit 8 is not sent.
- Then the stop period, with the line bit at 1. It ends at the edge ending its tick 16 when STB = 0, its tick 24 when STB = 1 and WLS = 00, and its tick 32 when STB = 1 and WLS is not 00. That tick is the last tick of the stop period: if a new frame starts in that cycle (TX FIFO non-empty and HTX = 0) the line bit goes straight from 1 to 0 at that edge; otherwise the transmitter becomes idle at that edge with the line bit at 1.

USR.TBUSY is 1 while the transmitter is busy: from the edge that starts a frame until the edge at which it becomes idle.

**Halt.** HTX = 1 only prevents frame starts. A frame in progress continues and ends normally, entries stay in the TX FIFO, and THR writes are still accepted.

**Break and loopback.** BC forces the serial bit to 0 but does not stop or delay the transmitter: frames are still timed and entries still removed. With LOOP = 1, `txd_o` stays 1 and the serial bit drives the receiver instead of `rxd_i` (see "Receive input path").

## Receive input path

1. **Synchronizer:** two registers, both reset to 1. On every rising edge the first takes `rxd_i` and the second takes the first.
2. **Select:** the filter input is the serial bit (see "Transmitter") while MCR.LOOP = 1, and the second synchronizer register while LOOP = 0. The select is combinational.
3. **Glitch filter:** an output register, the *receive line* (reset 1, shown as USR.RLINE), and a 4-bit counter (reset 0). On every rising edge, with X the filter input and L the receive line during that cycle:
   - if X = L, the counter becomes 0;
   - otherwise, if counter + 1 is greater than or equal to XCR.GFLEN, L takes X and the counter becomes 0;
   - otherwise the counter increases by 1.

The filter cannot be bypassed. GFLEN is used as it is in each cycle.

## Receiver

The receiver looks at the receive line only in tick cycles, using its value during the tick cycle. It is idle (reset), in a frame, or waiting after a break.

**Start.** In a tick cycle in which the receiver is idle and the receive line is 0, the receiver enters a frame at the edge ending that cycle and captures WLS, PEN, EPS and SP from LCR and MDE from MDR for the whole frame. This tick is tick 0 of the start bit. Ticks are counted 0 to 15 within each bit; the tick after tick 15 of a bit is tick 0 of the next bit. The bits of a frame are the start bit, 5 + WLS data bits, a ninth bit if MDE = 1 or PEN = 1, and one stop bit (the receiver never looks at a second stop bit; STB does not affect it).

**Sampling.** In each bit the receiver takes the receive line on ticks 7, 8 and 9; the bit's value is the majority of those three samples, decided in the tick 9 cycle.
- **Start bit:** if its value is 1 this is a false start: the receiver becomes idle at the edge ending the tick 9 cycle, with no character and no flag.
- **Data bits** are received bit 0 first. In the character, data bits 5 + WLS to 7 are 0.
- **Stop bit:** its tick 9 cycle is the **completion cycle** of the character. The character has:
  - A = the ninth bit's value when MDE = 1; otherwise 0;
  - PE = 1 when MDE = 0, PEN = 1 and the ninth bit differs from the parity bit the transmitter would send for the received data bits with the captured EPS and SP; otherwise 0;
  - FE = 1 when the stop bit value is 0;
  - BI = 1 when every data bit, the ninth bit (if there is one) and the stop bit have value 0.

  At the edge ending the completion cycle the receiver becomes idle when BI = 0, and starts waiting after a break when BI = 1. This happens whether or not the address filter keeps the character.

**Waiting after a break.** In a tick cycle in which the receiver is waiting and the receive line is 1, the receiver becomes idle at the edge ending that cycle. It does not look for a start bit while waiting.

USR.RBUSY is 1 while the receiver is in a frame: from the edge ending the start tick until the edge ending the completion cycle or the false-start decision. USR.RBRK is 1 while it is waiting after a break.

## Multidrop mode

MDR.MDE selects 9-bit frames, in which the ninth bit (in the place of the parity bit) is always present and carries an address flag instead of parity; PEN, EPS and SP do not affect such frames. The transmitter and the receiver each use the MDE value they captured for the frame (see "Transmitter" and "Receiver").

**Address filter.** In the completion cycle of a character whose frame was received with MDE = 1, while MDR.AME = 1 during that cycle:
- an *address character* (A = 1) is kept when its data (bits 0 to 7 of the character, with bits 5 + WLS to 7 equal to 0) equals MDR.MADDR, and dropped otherwise. At the edge ending the cycle, the selected state becomes 1 when it is kept and 0 when it is dropped;
- a *data character* (A = 0) is kept when the selected state is 1 during the cycle, and dropped when it is 0.

Every other completed character (received with MDE = 0, or AME = 0 during the completion cycle) is kept. The **selected state** (reset 0, shown as USR.RSEL) changes only by the address character rule above; it holds through mode changes and FIFO clears. A dropped character has no effect on the RX FIFO, OE or the timeout counter.

## Receive FIFO and overrun

In the completion cycle of a kept character:
- If the RX FIFO is not full during that cycle, the character with its A, PE, FE and BI flags is added as the newest entry at the edge ending the cycle.
- If the RX FIFO is full during that cycle (an RBR read in the same cycle does not make room), this is an **overrun**: OE is set at that edge, and
  - in FIFO mode the new character is discarded;
  - in character mode the new character replaces the held one, so after the edge the RX FIFO holds only the new character (an RBR read in the same cycle returns the old one).
- An RX FIFO clear at the same edge wins over both: the FIFO is empty after the edge and the character is lost. OE is still set if the FIFO was full during that cycle.

## Line status (LSR, read only)

| Bit | Name | Value during a cycle |
|---|---|---|
| 0 | DR | 1 when the RX FIFO is non-empty. |
| 1 | OE | The overrun flag. |
| 2 | PE | The PE flag of the oldest RX FIFO entry; 0 when the RX FIFO is empty. |
| 3 | FE | The FE flag of the oldest RX FIFO entry; 0 when the RX FIFO is empty. |
| 4 | BI | The BI flag of the oldest RX FIFO entry; 0 when the RX FIFO is empty. |
| 5 | THRE | In programmable THRE mode (see "Interrupts"): 1 when the TX FIFO is full. Otherwise: 1 when the TX FIFO is empty. |
| 6 | TEMT | 1 when the TX FIFO is empty and the transmitter is idle. |
| 7 | RXFE | 1 when FIFOE = 1 and at least one entry in the RX FIFO has PE, FE or BI set; always 0 when FIFOE = 0. |

**OE** (reset 0): set at the edge ending an overrun completion cycle; otherwise cleared at the edge ending an LSR read transfer; otherwise holds.

**Flag clearing:** at the edge ending an LSR read transfer in a cycle in which the RX FIFO is non-empty, the PE, FE and BI flags stored with the oldest RX FIFO entry are cleared. Its data, its A flag and all other entries are unchanged, and an entry added at the same edge keeps its flags. The read returns the LSR value from before these clears. Otherwise flags stay with their entry until it is removed or the FIFO is cleared.

## Receiver timeout

A 12-bit timeout counter (reset 0) is updated on every rising edge by the first rule that applies:
1. It becomes 0 if, during the cycle, FIFOE = 0, or XCR.TOC = 0, or the RX FIFO is empty, or there is an RBR read transfer (even of an empty FIFO), or it is the completion cycle of a kept character (including one discarded by overrun or lost to a clear).
2. In a tick cycle, it increases by 1 if it is less than T.
3. Otherwise it holds.

T = TOC × C, where C is the character time in ticks for the current settings: C = 16 × (6 + WLS + N) + S, with N = 1 when LCR.PEN = 1 or MDR.MDE = 1 and N = 0 otherwise, and S = 16 when STB = 0, 24 when STB = 1 and WLS = 00, and 32 when STB = 1 and WLS is not 00. TOC, WLS, PEN, STB and MDE are used as they are in each cycle.

The **timeout condition** is true in a cycle in which FIFOE = 1, TOC is not 0, the RX FIFO is non-empty and the timeout counter is greater than or equal to T.

## Interrupts

**Programmable THRE mode** is on in a cycle in which IER.PTIME = 1 and FIFOE = 1. It changes LSR.THRE (see "Line status") and the THRE source below.

Five interrupt sources are evaluated in every cycle:

| Priority | Source | Active when | IIR[3:0] |
|---|---|---|---|
| 1 (highest) | Receiver line status (RLS) | ELSI = 1 and at least one of LSR bits 1 to 4 is 1 | 0110 |
| 2 | Received data available (RDA) | ERBFI = 1, and the RX level is at least the RT trigger level (FIFOE = 1) or at least 1 (FIFOE = 0) | 0100 |
| 3 | Character timeout (CTI) | ERBFI = 1 and the timeout condition is true | 1100 |
| 4 | THR empty (THRE) | ETBEI = 1, and: in programmable THRE mode, the TX level is at most the TET trigger level; otherwise, the THRE pending flag is 1 | 0010 |
| 5 (lowest) | Busy detect (BSY) | the busy-detect flag is 1 (no enable bit) | 0111 |
| – | none | no source active | 0001 |

**IIR** (read only): [3:0] is the code of the highest-priority active source (0001 when none); [5:4] are 0; [7:6] are 11 when FIFOE = 1 and 00 when FIFOE = 0.

**THRE pending flag** (reset 0), updated on every rising edge by the first rule that applies:
1. Cleared if a THR write is accepted at that edge.
2. Set if the TX FIFO level is not 0 during the cycle and is 0 after the edge (the transmitter removes the last entry, or a clear empties the FIFO); or if an IER write changes ETBEI from 0 to 1 in a cycle in which the TX FIFO is empty.
3. Cleared if there is an IIR read transfer in a cycle in which IIR[3:0] = 0010.
4. Otherwise holds.

The flag follows these rules whatever ETBEI is and in every mode; ETBEI and the mode only decide whether it makes the THRE source active.

**IRQ** is a register (reset 0). On every rising edge it takes 1 if IIR[3:0] is not 0001 during that cycle, and 0 otherwise.

## Reset

While PRESETn = 0: all registers take the reset values in the register map; both FIFOs are empty and every stored flag is 0; the baud counter, the fraction accumulator, the timeout counter and the glitch filter counter are 0; the transmitter is idle with line bit 1; the receiver is idle; both synchronizer registers and the receive line are 1; OE, the THRE pending flag, the busy-detect flag, the selected state and IRQ are 0. So `txd_o` = 1, `IRQ` = 0 and `PREADY` = 1, and reads show LSR = 0x60, IIR = 0x01, LCR = 0x03, XCR = 0x40, USR = 0x10 and 0 for every other register. With DLR = 0 there are no ticks until DLR is written.
