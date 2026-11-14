# gen_uart: 16550-style UART with APB interface

A serial port in the style of the 16550: a transmitter and a receiver with 16-entry TX and RX FIFOs, a 16-bit baud divisor with 16 baud ticks per bit, 5 to 8 data bits, none / even / odd / stick parity, 1, 1.5 or 2 stop bits, a synchronizer and glitch filter on the receive pin, 3-sample majority voting at the middle of every received bit, parity / framing / break flags stored with every received character, a receiver character timeout, a programmable RX trigger level, overrun detection, a prioritized interrupt identification register, and internal loopback. Software controls it through an APB3 slave port. Unlike the original 16550, the divisor has its own register (there is no DLAB bit).

The file `gen_r1_opus.v` contains the modules `gen_uart` (top: APB registers, line status, interrupts), `gen_uart_baud`, `gen_uart_txfifo`, `gen_uart_rxfifo`, `gen_uart_tx`, `gen_uart_rxfront`, `gen_uart_rx` and `gen_uart_rxto`. Tests use only the top-level ports.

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

- **Write transfer:** a cycle with PSEL = 1, PENABLE = 1 and PWRITE = 1. The register selected by PADDR[11:2] takes the PWDATA bits listed for it at the edge ending that cycle. Writes to read-only registers, to reserved bits and to unmapped addresses do nothing.
- **Read transfer:** a cycle with PSEL = 1, PENABLE = 1 and PWRITE = 0. Read side effects (RBR pop, LSR clears, IIR clearing the THRE interrupt) happen at the edge ending the read transfer cycle, and only for read transfers.
- **PRDATA** is combinational and depends only on PADDR[11:2] and the current register state, in every cycle (not only during transfers). It shows the selected register zero-extended to 32 bits. Reserved bits read 0. Unmapped addresses read 0.
- THR and FCR are write only. Offset 0x00 reads RBR and offset 0x08 reads IIR.

## Register map

Offsets are PADDR[11:0] with PADDR[1:0] ignored.

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | RBR | 8 | R | 0x00 | Receive buffer: data of the oldest RX FIFO entry, 0x00 when the RX FIFO is empty. A read transfer removes that entry. |
| 0x00 | THR | 8 | W | – | Transmit holding: a write transfer pushes PWDATA[7:0] into the TX FIFO. |
| 0x04 | IER | 3 | RW | 0x00 | Interrupt enable: [0] ERBFI (received data and timeout), [1] ETBEI (THR empty), [2] ELSI (receiver line status). Bits [7:3] reserved. |
| 0x08 | IIR | 8 | R | 0x01 | Interrupt identification (see "Interrupts"). A read transfer can clear the THRE interrupt. |
| 0x08 | FCR | 8 | W | – | FIFO control (see "FIFO control"). Its stored fields FIFOE and RT reset to 0. |
| 0x0C | LCR | 7 | RW | 0x03 | Line control: [1:0] WLS, [2] STB, [3] PEN, [4] EPS, [5] SP, [6] BC. Bit 7 reserved. |
| 0x10 | MCR | 1 | RW | 0x00 | Modem control: [4] LOOP (internal loopback). All other bits reserved. |
| 0x14 | LSR | 8 | R | 0x60 | Line status (see "Line status"). A read transfer has side effects. |
| 0x18 | – | – | – | – | Unmapped. |
| 0x1C | SCR | 8 | RW | 0x00 | Scratch: stores PWDATA[7:0], no other effect. |
| 0x20 | DLR | 16 | RW | 0x0000 | Baud divisor D = PWDATA[15:0] (see "Baud generator"). |
| 0x24 | RFL | 5 | R | 0x00 | RX FIFO level, 0 to 16. |
| 0x28 | TFL | 5 | R | 0x00 | TX FIFO level, 0 to 16. |
| 0x2C | XCR | 8 | RW | 0x40 | Extended receive control: [3:0] GFLEN (glitch filter length, PCLK cycles), [7:4] TOC (receiver timeout length in character times; 0 = no timeout). |
| 0x30 | USR | 4 | R | 0x08 | UART status: [0] TBUSY, [1] RBUSY, [2] RBRK, [3] RLINE. |
| 0x34 to 0xFFC | – | – | – | – | Unmapped. |

**LCR fields.**
- WLS: data bits per character, 5 + WLS (00 = 5, 01 = 6, 10 = 7, 11 = 8).
- STB: 0 = one stop bit. 1 = two stop bits, except 1.5 stop bits when WLS = 00.
- PEN: 1 = a parity bit follows the data bits.
- EPS and SP give the parity bit when PEN = 1, computed over the 5 + WLS data bits only:
  - SP = 0, EPS = 1 (even): the parity bit is the XOR of the data bits;
  - SP = 0, EPS = 0 (odd): the parity bit is the inverse of the XOR of the data bits;
  - SP = 1, EPS = 1: the parity bit is 0;
  - SP = 1, EPS = 0: the parity bit is 1.
- BC: break control (see "Transmitter").

**USR fields** (read only, no side effects):
- TBUSY: the transmitter is busy (see "Transmitter").
- RBUSY: the receiver is in a frame (see "Receiver").
- RBRK: the receiver is waiting for the line to return to 1 after a break character.
- RLINE: the receive line, the glitch filter output (see "Receive input path").

## Baud generator

A 16-bit baud counter (reset 0) is updated on every rising edge by the first rule that applies:
1. At the edge ending a DLR write transfer, the counter loads the written value PWDATA[15:0].
2. If D (the DLR value during the cycle) is 0, the counter becomes 0.
3. If the counter is 0 or 1, it loads D.
4. Otherwise it decreases by 1.

A **tick** is a cycle in which the baud counter equals 1. The transmitter, the receiver and the receiver timeout advance only in tick cycles, and all their durations below are counted in ticks.

## FIFOs

Both FIFOs keep their entries in order and report a level (RFL, TFL). Their **capacity** is 16 entries when FCR.FIFOE = 1 (FIFO mode) and 1 entry when FIFOE = 0 (character mode). A FIFO is *full* when its level equals its capacity.

**TX FIFO** (8-bit entries):
- A THR write transfer is *accepted* when the TX FIFO is not full during that cycle. An accepted write adds PWDATA[7:0] as the newest entry at the edge ending the cycle. A THR write while the FIFO is full is ignored, even if the transmitter removes an entry at the same edge.
- The transmitter removes the oldest entry when it starts a frame (see "Transmitter").
- An accepted write and a removal at the same edge both happen; the level is unchanged.

**RX FIFO** (entries of 8 data bits plus the PE, FE and BI flags of that character):
- A character is added when the receiver completes it (see "Receive FIFO and overrun").
- An RBR read transfer while the RX FIFO is non-empty removes the oldest entry at the edge ending the cycle. An RBR read of an empty FIFO returns 0x00 and removes nothing.
- An addition and a removal at the same edge both happen; the level is unchanged.

**Clearing:** a FIFO clear (from FCR) empties the FIFO at the edge ending the FCR write transfer. It overrides every addition and removal of that FIFO at the same edge. Clearing the TX FIFO does not stop a frame the transmitter has already started. If the transmitter starts a frame at the same edge as a TX FIFO clear, it still starts that frame with the oldest entry, and the FIFO is empty after the edge.

## FIFO control (FCR, write only)

A write transfer to offset 0x08 with W = PWDATA[7:0] does the following at the edge ending the cycle:
- FIFOE takes W[0].
- If W[0] differs from the current FIFOE, both FIFOs are cleared.
- If W[0] = 1: W[1] = 1 clears the RX FIFO, W[2] = 1 clears the TX FIFO, and RT takes W[7:6].
- If W[0] = 0, W[7:1] are ignored: RT keeps its value and W[1], W[2] clear nothing.
- W[3], W[4] and W[5] have no effect.

RT selects the RX trigger level: 00 = 1, 01 = 4, 10 = 8, 11 = 14 entries. It is used only while FIFOE = 1.

FCR writes do not change the transmitter, the receiver, OE, the THRE pending flag (except through the "becomes empty" rule in "Interrupts") or any other register.

## Transmitter

The transmitter has a *line bit* register (reset 1) and is either idle or busy (reset: idle). The *serial bit* is 0 while LCR.BC = 1 and the line bit otherwise. `txd_o` is 1 while MCR.LOOP = 1 and the serial bit otherwise. Both are combinational, so `txd_o` changes right after the edge that changes BC, LOOP or the line bit.

**Frame start.** In a tick cycle in which the TX FIFO is non-empty and the transmitter is either idle or in the last tick of a stop period (below), the transmitter starts a frame at the edge ending that cycle: it removes the oldest TX FIFO entry, captures WLS, STB, PEN, EPS and SP from LCR for the whole frame, sets the line bit to 0 (the start bit) and is busy. LCR changes after that edge do not affect the frame.

**Bit timing.** Number the ticks that follow the edge on which a bit began as 1, 2, 3, ...
- The start bit, each data bit and the parity bit end at the edge ending their tick 16. At that edge the line bit takes the next bit's value.
- The data bits are bits 0 to 4 + WLS of the removed entry, bit 0 first. Entry bits above the word length are not sent.
- If PEN = 1, the parity bit (see "LCR fields") follows the last data bit.
- Then the stop period, with the line bit at 1. It ends at the edge ending its tick 16 when STB = 0, its tick 24 when STB = 1 and WLS = 00, and its tick 32 when STB = 1 and WLS is not 00. That tick is the last tick of the stop period: if the TX FIFO is non-empty during that cycle a new frame starts at that edge (the line bit goes straight from 1 to 0); otherwise the transmitter becomes idle at that edge with the line bit at 1.

USR.TBUSY is 1 while the transmitter is busy: from the edge that starts a frame until the edge at which it becomes idle.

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

**Start.** In a tick cycle in which the receiver is idle and the receive line is 0, the receiver enters a frame at the edge ending that cycle and captures WLS, PEN, EPS and SP from LCR for the whole frame. This tick is tick 0 of the start bit. Ticks are counted 0 to 15 within each bit; the tick after tick 15 of a bit is tick 0 of the next bit. The bits of a frame are the start bit, 5 + WLS data bits, the parity bit if PEN = 1, and one stop bit (the receiver never looks at a second stop bit; STB does not affect it).

**Sampling.** In each bit the receiver takes the receive line on ticks 7, 8 and 9; the bit's value is the majority of those three samples, decided in the tick 9 cycle.
- **Start bit:** if its value is 1 this is a false start: the receiver becomes idle at the edge ending the tick 9 cycle, with no character and no flag.
- **Data bits** are received bit 0 first. In the character, data bits above the word length are 0.
- **Stop bit:** its tick 9 cycle is the **completion cycle** of the character. The character is offered to the RX FIFO in that cycle (next section) with:
  - PE = 1 when PEN = 1 and the received parity bit differs from the parity bit the transmitter would send for the received data bits with the captured EPS and SP; otherwise 0;
  - FE = 1 when the stop bit value is 0;
  - BI = 1 when every data bit, the parity bit (if PEN = 1) and the stop bit have value 0.

  At the edge ending the completion cycle the receiver becomes idle when BI = 0, and starts waiting after a break when BI = 1.

**Waiting after a break.** In a tick cycle in which the receiver is waiting and the receive line is 1, the receiver becomes idle at the edge ending that cycle. It does not look for a start bit while waiting.

USR.RBUSY is 1 while the receiver is in a frame: from the edge ending the start tick until the edge ending the completion cycle or the false-start decision. USR.RBRK is 1 while it is waiting after a break.

## Receive FIFO and overrun

In the completion cycle of a character:
- If the RX FIFO is not full during that cycle, the character with its PE, FE and BI flags is added as the newest entry at the edge ending the cycle.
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
| 5 | THRE | 1 when the TX FIFO is empty. |
| 6 | TEMT | 1 when the TX FIFO is empty and the transmitter is idle. |
| 7 | RXFE | 1 when FIFOE = 1 and at least one entry in the RX FIFO has PE, FE or BI set; always 0 when FIFOE = 0. |

**OE** (reset 0): set at the edge ending an overrun completion cycle; otherwise cleared at the edge ending an LSR read transfer; otherwise holds.

**Flag clearing:** at the edge ending an LSR read transfer in a cycle in which the RX FIFO is non-empty, the PE, FE and BI flags stored with the oldest RX FIFO entry are cleared. Its data and all other entries are unchanged, and an entry added at the same edge keeps its flags. The read returns the LSR value from before these clears. Otherwise flags stay with their entry until it is removed or the FIFO is cleared.

## Receiver timeout

A 12-bit timeout counter (reset 0) is updated on every rising edge by the first rule that applies:
1. It becomes 0 if, during the cycle, FIFOE = 0, or XCR.TOC = 0, or the RX FIFO is empty, or there is an RBR read transfer (even of an empty FIFO), or it is a completion cycle (including a character discarded by overrun or lost to a clear).
2. In a tick cycle, it increases by 1 if it is less than T.
3. Otherwise it holds.

T = TOC × C, where C is the character time in ticks for the current LCR: C = 16 × (6 + WLS + PEN) + S, with S = 16 when STB = 0, 24 when STB = 1 and WLS = 00, and 32 when STB = 1 and WLS is not 00. TOC, WLS, PEN and STB are used as they are in each cycle.

The **timeout condition** is true in a cycle in which FIFOE = 1, TOC is not 0, the RX FIFO is non-empty and the timeout counter is greater than or equal to T.

## Interrupts

Four interrupt sources are evaluated in every cycle:

| Priority | Source | Active when | IIR[3:0] |
|---|---|---|---|
| 1 (highest) | Receiver line status (RLS) | ELSI = 1 and at least one of LSR bits 1 to 4 is 1 | 0110 |
| 2 | Received data available (RDA) | ERBFI = 1, and the RX level is at least the RT trigger level (FIFOE = 1) or at least 1 (FIFOE = 0) | 0100 |
| 3 | Character timeout (CTI) | ERBFI = 1 and the timeout condition is true | 1100 |
| 4 (lowest) | THR empty (THRE) | ETBEI = 1 and the THRE pending flag is 1 | 0010 |
| – | none | no source active | 0001 |

**IIR** (read only): [3:0] is the code of the highest-priority active source (0001 when none, so IIR[0] = 0 means an interrupt is pending); [5:4] are 0; [7:6] are 11 when FIFOE = 1 and 00 when FIFOE = 0.

**THRE pending flag** (reset 0), updated on every rising edge by the first rule that applies:
1. Cleared if a THR write is accepted at that edge.
2. Set if the TX FIFO level is not 0 during the cycle and is 0 after the edge (the transmitter removes the last entry, or a clear empties the FIFO); or if an IER write changes ETBEI from 0 to 1 in a cycle in which the TX FIFO is empty.
3. Cleared if there is an IIR read transfer in a cycle in which IIR[3:0] = 0010.
4. Otherwise holds.

The flag follows these rules whatever ETBEI is; ETBEI only decides whether it is an active source.

**IRQ** is a register (reset 0). On every rising edge it takes 1 if IIR[0] = 0 during that cycle, and 0 otherwise.

## Reset

While PRESETn = 0: all registers take the reset values in the register map; both FIFOs are empty and every stored flag is 0; the baud counter, the timeout counter and the glitch filter counter are 0; the transmitter is idle with line bit 1; the receiver is idle; both synchronizer registers and the receive line are 1; OE, the THRE pending flag and IRQ are 0. So `txd_o` = 1, `IRQ` = 0 and `PREADY` = 1, and reads show LSR = 0x60, IIR = 0x01, LCR = 0x03, XCR = 0x40, USR = 0x08 and 0 for every other register. With D = 0 there are no ticks until DLR is written.
