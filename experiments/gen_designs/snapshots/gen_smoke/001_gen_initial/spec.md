# gen_uart: 16550-style UART with APB interface

An asynchronous serial transmitter and receiver modelled on the 16550. Each direction has a 16-entry FIFO (or a single holding register in character mode). A 16-bit divisor produces a baud tick, and each bit lasts 16 ticks. Frames have 5 to 8 data bits, optional even, odd or stick parity, and 1 or 2 stop bits. The receiver passes the pin through a synchronizer and an optional glitch filter. It takes a two-of-three majority vote in the middle of each bit and stores the parity error, framing error and break flags with each character. It also detects a character timeout, a programmable trigger level and overrun. A 16550-style interrupt identification register reports the highest-priority pending interrupt. An internal loopback connects the transmitter to the receiver. Software controls the block through an APB3 slave port.

The file `gen_smoke.v` contains these modules: `gen_uart` (top: APB registers, line status, interrupts), `gen_uart_baud` (baud tick generator), `gen_uart_rxfilt` (receive synchronizer and glitch filter), `gen_uart_rx` (receiver), `gen_uart_tx` (transmitter) and `gen_uart_fifo` (FIFO). Tests use only the top-level ports.

## Conventions

- "Edge" means a rising edge of PCLK. A register "is set at edge n" means it holds the new value right after edge n. Every rule that says "at an edge" uses the values that registers, the ports and combinational signals had during the clock cycle that ends at that edge.
- A **write transfer** to a register is a cycle with PSEL = 1, PENABLE = 1, PWRITE = 1 and PADDR selecting that register. A **read transfer** is the same with PWRITE = 0. Their effects take place at the edge that ends that cycle. Cycles with PSEL = 1 and PENABLE = 0 (the APB setup phase) have no effect.
- A **tick edge** is an edge that ends a cycle in which the baud tick is 1 (see "Baud generator").

## Ports (gen_uart)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: every register in the block takes its reset value immediately when PRESETn is 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [7:2] are decoded; bits [31:8] and [1:0] are ignored. |
| PWDATA | in | 32 | Write data. Only bits [7:0] are used. |
| PRDATA | out | 32 | Read data (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1 (no wait states). |
| rxd_i | in | 1 | Serial receive input (idle level 1). |
| txd_o | out | 1 | Serial transmit output (idle level 1). |
| IRQ | out | 1 | Interrupt request, active high (see "Interrupts"). |

Reset values of the outputs: txd_o = 1, IRQ = 0, PREADY = 1. PRDATA is combinational: after reset it shows the reset contents of the addressed register.

## APB writes and reads

- **Writes:** a write transfer updates the selected register at the end of the cycle, taking the low bits of PWDATA (as wide as the register). Writes to read-only registers, to reserved bits and to unmapped addresses have no effect. There is no error response.
- **Reads:** PRDATA is combinational. In every cycle, not only during read transfers, it shows the register selected by PADDR[7:2], as that register is in that cycle. Registers narrower than 32 bits are zero-extended, and reserved bits read 0. Unmapped addresses read 0x00000000.
- **Read side effects** happen only on read transfers (PSEL = PENABLE = 1, PWRITE = 0). Reading RBR pops the RX FIFO, reading LSR clears its error bits, and reading IIR can clear the THRE interrupt. PRDATA in the read transfer cycle shows the value before the side effect.
- **DLAB:** bit 7 of LCR selects what offsets 0x00 and 0x04 access. With DLAB = 0 they are RBR/THR and IER. With DLAB = 1 they are DLL and DLH, both for reads and writes. With DLAB = 1, reads of offset 0x00 do not pop the RX FIFO and writes to offsets 0x00 and 0x04 do not reach THR or IER. No other offset depends on DLAB.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | RBR | 11 | R (DLAB = 0) | 0x000 | Head of the RX FIFO: [7:0] data, [8] PE, [9] FE, [10] BI. Reads 0 when the RX FIFO is empty. A read transfer pops the head (no pop when empty). |
| 0x00 | THR | 8 | W (DLAB = 0) | - | A write transfer pushes PWDATA[7:0] into the TX FIFO. |
| 0x00 | DLL | 8 | RW (DLAB = 1) | 0x00 | Divisor bits [7:0]. |
| 0x04 | IER | 3 | RW (DLAB = 0) | 0x0 | Interrupt enables: [0] ERBFI (received data available and character timeout), [1] ETBEI (THR empty), [2] ELSI (receiver line status). Bits [7:3] are reserved. |
| 0x04 | DLH | 8 | RW (DLAB = 1) | 0x00 | Divisor bits [15:8]. |
| 0x08 | IIR | 8 | R | 0x01 | Interrupt identification (see "Interrupts"). A read transfer can clear the THRE interrupt. |
| 0x08 | FCR | 8 | W | - | FIFO control (see "FIFO control"). Not readable: reads of 0x08 return IIR. |
| 0x0C | LCR | 8 | RW | 0x00 | Line control: [1:0] WLS, [2] STB, [3] PEN, [4] EPS, [5] SP, [6] BC, [7] DLAB. |
| 0x10 | MCR | 5 | RW | 0x00 | [4] LOOP (internal loopback). Bits [3:0] are reserved: they read 0 and writes to them are ignored. |
| 0x14 | LSR | 8 | R | 0x60 | Line status (see "Line status"). A read transfer clears bits [4:1]. |
| 0x18 | - | - | - | - | Reserved: reads 0, writes ignored. |
| 0x1C | SCR | 8 | RW | 0x00 | Scratch register. It is stored and read back and has no other effect. |
| 0x20 | GFR | 4 | RW | 0x0 | Glitch filter length in PCLK cycles; 0 = filter off (see "Receive input path"). |
| 0x24 | RFL | 5 | R | 0x00 | RX FIFO level: number of entries, 0 to 16. |
| 0x28 | TFL | 5 | R | 0x00 | TX FIFO level: number of entries, 0 to 16. |

All other offsets from 0x2C to 0xFC are unmapped. The divisor DIV is {DLH, DLL}. FCR holds two stored fields, FIFOEN (reset 0) and RXTRIG (reset 00). They are not readable directly: FIFOEN shows in IIR[7:6].

## Line control (LCR)

- **WLS** [1:0]: data bits per character. 00 = 5, 01 = 6, 10 = 7, 11 = 8.
- **STB** [2]: stop bits sent by the transmitter. 0 = 1, 1 = 2. The receiver checks only the first stop bit.
- **PEN** [3]: 1 = a parity bit follows the data bits.
- **EPS** [4]: with PEN = 1 and SP = 0, EPS = 1 selects even parity: the parity bit is the XOR of the data bits. EPS = 0 selects odd parity: the parity bit is the inverted XOR.
- **SP** [5]: stick parity. With PEN = 1 and SP = 1 the parity bit is NOT EPS, a constant 1 when EPS = 0 and a constant 0 when EPS = 1. With PEN = 0, EPS and SP have no effect.
- **BC** [6]: break control (see "Transmit output and loopback").
- **DLAB** [7]: divisor latch access (see "APB writes and reads").

The transmitter and the receiver each take a copy of WLS, PEN, EPS and SP when a character starts (the transmitter also takes STB). A copy is made at the edge that starts the character, from the LCR value in the cycle before that edge. A character in progress uses its copy, so LCR writes during a character affect only later characters. Only the data bits of the character's word length are sent, and the parity is computed over only those bits.

## Baud generator

A 16-bit down-counter (reset 0) runs at every edge:
- if the counter is 0, it loads DIV − 1, or 0 when DIV = 0;
- otherwise it decrements by 1.

The **baud tick** is 1 in every cycle where the counter is 0 and DIV is not 0. With DIV = 1 the tick is 1 in every cycle. While DIV stays at N ≥ 1, the tick repeats every N cycles once the counter has loaded N − 1. With DIV = 0 there are no ticks: the transmitter, the receiver and the timeout counter stop but keep their state, and the counter still follows the two rules above. Writes to DLL and DLH do not change the counter. A new DIV takes effect only when the counter next loads, at an edge where the counter is 0.

## Transmit output and loopback

The transmitter produces a line level T, which is a register with reset value 1. The transmitted line is L = T AND NOT BC.
- With LOOP = 0: txd_o = L.
- With LOOP = 1: txd_o = 1, and L replaces rxd_i as the receiver's input (see "Receive input path"). rxd_i is ignored.

txd_o is combinational from T, BC and LOOP. It changes right after the edge that changes any of them.

## Transmitter

The transmitter is either idle (T = 1) or sending a character. It acts only at tick edges.

- **Start:** at a tick edge where the transmitter is idle and the TX FIFO level is at least 1, it pops the head of the TX FIFO, copies the LCR fields (see "Line control"), and sets T = 0 (start bit).
- **Bit timing:** every bit lasts 16 ticks. The bit begins at a tick edge, and the transmitter moves to the next part of the frame at the 16th tick edge after it. The parts are, in order: the start bit (0); the data bits, least significant first; the parity bit if PEN = 1; then one stop bit (1), or two stop bits if STB = 1.
- **End of frame:** at the tick edge that ends the last stop bit, if the TX FIFO level is at least 1, the transmitter pops the next entry and starts its start bit at that same edge, so there is no idle time between frames. Otherwise it becomes idle, with T = 1.

A TX FIFO clear (see "FIFO control") does not affect the character being sent. If a clear happens at the same edge where the transmitter takes the head entry, the transmitter still sends that entry, and the FIFO is empty after the edge.

## Receive input path

The receiver's pin input P is rxd_i, or L when LOOP = 1. P passes through:

1. **Synchronizer:** two flip-flops (both reset to 1). The value P has during the cycle ending at edge n appears on the synchronized signal S right after edge n + 1.
2. **Glitch filter:** an output register F (reset 1) and a 4-bit counter C (reset 0). At every edge, using GFR, S, F and C from the cycle before the edge:
   - if GFR = 0: F takes S and C becomes 0;
   - otherwise, if S = F: C becomes 0;
   - otherwise, if C ≥ GFR − 1: F takes S and C becomes 0;
   - otherwise C increments by 1.

The receiver input R is S when GFR = 0, and F when GFR is not 0.

## Receiver

The receiver acts only at tick edges. It is idle (reset), receiving, or waiting for mark.

- **Idle:** at a tick edge with R = 0, it starts a character. That tick is tick 0 of the start bit, and the receiver copies the LCR fields at this edge. Each later tick edge is the next tick of the bit, numbered 1 to 15. The tick after tick 15 is tick 0 of the next bit.
- **Bit value:** for each bit, the receiver samples R at ticks 7, 8 and 9. At tick 9 the bit value is the majority (two of three) of those three samples.
- **Start bit:** if its value at tick 9 is 1, the receiver returns to idle at that edge and no character is produced. The next tick edge can start a new character.
- **Data bits** (WLS + 5 of them, least significant first), then the **parity bit** if PEN = 1, then the **stop bit**. The value of each bit is fixed at its tick 9.
- **Character complete:** at tick 9 of the stop bit, the character is complete. At that same edge it goes to the RX FIFO (see "FIFOs") with:
  - data: the received data bits, with bit 0 being the first data bit and the bits above the word length 0;
  - FE = 1 if the stop bit value is 0;
  - PE = 1 if PEN = 1 and the received parity bit differs from the parity the transmitter would send for the received data bits under the copied EPS and SP;
  - BI = 1 if the data bits, the parity bit (when PEN = 1) and the stop bit are all 0.
- **After completion:** if BI = 0, the receiver is idle from that edge, so a start bit can be detected from the next tick edge (tick 10 of the stop bit onward). If BI = 1, it waits for mark: at each later tick edge with R = 1 it becomes idle, and a start can be detected from the tick edge after that.

## FIFOs

Each direction has a FIFO with a capacity of 16 entries when FIFOEN = 1 and 1 entry when FIFOEN = 0. A TX entry is 8 bits. An RX entry is 8 data bits plus PE, FE and BI. Both FIFOs reset to empty. RFL and TFL show the number of entries. Per FIFO and per edge:

- A **clear** (see "FIFO control") empties the FIFO at that edge and overrides any push or pop at the same edge. A character completed at that edge is discarded and does not cause an overrun.
- A **pop** happens when one is requested and the level is at least 1. A request on an empty FIFO is ignored.
- A **push** is accepted when the level is below the capacity, or when a pop happens at the same edge. If both happen, the level is unchanged.
- A push that is not accepted:
  - TX FIFO: the byte is discarded.
  - RX FIFO: an **overrun**. LSR OE sets (see "Line status"). With FIFOEN = 1 the new character is discarded. With FIFOEN = 0 the new character (data and flags) replaces the one held, and the level stays 1.

Pop requests: the transmitter pops the TX FIFO (see "Transmitter"); a read transfer of RBR pops the RX FIFO. Push requests: a write transfer to THR pushes the TX FIFO; a completed character pushes the RX FIFO.

## FIFO control (FCR)

A write transfer to offset 0x08 is an FCR write:
- **PWDATA[0] = 1:** FIFOEN becomes 1 and RXTRIG takes PWDATA[7:6]. The RX FIFO is cleared if PWDATA[1] = 1 or FIFOEN was 0. The TX FIFO is cleared if PWDATA[2] = 1 or FIFOEN was 0.
- **PWDATA[0] = 0:** FIFOEN becomes 0. If FIFOEN was 1, both FIFOs are cleared. PWDATA[7:1] are ignored: RXTRIG is unchanged and no clear is requested by bits 1 and 2.

Bits [5:3] have no effect. Clears happen at the edge of the write.

RXTRIG selects the RX trigger level used in FIFO mode: 00 = 1, 01 = 4, 10 = 8, 11 = 14 entries.

## Line status (LSR)

| Bit | Name | Meaning |
|---|---|---|
| 0 | DR | RX FIFO level ≥ 1. |
| 1 | OE | Overrun error (latched). |
| 2 | PE | Parity error (latched). |
| 3 | FE | Framing error (latched). |
| 4 | BI | Break interrupt (latched). |
| 5 | THRE | TX FIFO level = 0. |
| 6 | TEMT | TX FIFO level = 0 and the transmitter is idle. |
| 7 | RXFE | At least one entry currently in the RX FIFO has PE, FE or BI set. |

Bits 0, 5, 6 and 7 are combinational from the current state. Bits 1 to 4 are latched flags, reset 0, and update at every edge as follows:

- **OE sets** at an edge where an overrun occurs.
- **PE, FE, BI set** at an edge where an RX entry becomes the head of the RX FIFO. Each flag is ORed with that entry's own flag. An entry becomes the head when:
  - a character is pushed into an empty RX FIFO;
  - a pop leaves the FIFO non-empty, and the new head is the entry after the popped one, or the character pushed at that edge if the FIFO held one entry;
  - an overrun in FIFOEN = 0 mode replaces the held character.

  A clear never sets these flags.
- **Clear:** a read transfer of LSR clears bits 1 to 4 at the end of that cycle. If a bit's set condition occurs at that same edge, the bit is 1 after the edge (set wins).

A FIFO clear does not change bits 1 to 4.

## Receiver timeout

A tick counter (reset 0) and a timeout flag TO (reset 0) measure how long the RX FIFO has gone without activity. The character time is N = 7 + WLS + PEN + STB bits, from the current LCR. The limit is 64 × N ticks (four character times). At every edge:

- The counter returns to 0 if FIFOEN = 0, or the RX FIFO level is 0, or a character is pushed into the RX FIFO at this edge, or the RX FIFO pops at this edge, or the RX FIFO is cleared at this edge.
- Otherwise, at a tick edge with TO = 0: if the counter is ≥ limit − 1, TO sets and the counter returns to 0; otherwise the counter increments by 1.
- Otherwise the counter holds.

TO clears at an edge where the RX FIFO pops or is cleared, or where FIFOEN = 0. A push does not clear TO. The overrun case with FIFOEN = 1 discards the character and does not count as a push.

## Interrupts

Four interrupt conditions exist, listed in priority order:

| Priority | IIR[3:0] | Name | Pending when | Goes away when |
|---|---|---|---|---|
| 1 (highest) | 0x6 | Receiver line status | ELSI = 1 and any of LSR OE, PE, FE, BI is 1 | Those LSR bits are 0 (see "Line status") |
| 2 | 0x4 | Received data available | ERBFI = 1 and RX level ≥ the trigger level (FIFOEN = 1), or RX level ≥ 1 (FIFOEN = 0) | The condition is false |
| 3 | 0xC | Character timeout | ERBFI = 1 and TO = 1 | TO is 0 (see "Receiver timeout") |
| 4 | 0x2 | THR empty | ETBEI = 1 and the THRE flag is 1 | The THRE flag is 0 (see below) |

Clearing ERBFI, ETBEI or ELSI hides the matching interrupt but does not change LSR, TO or the THRE flag.

IIR[3:0] shows the code of the highest-priority pending interrupt, or 0x1 when none is pending. IIR[5:4] are 0. IIR[7:6] are both equal to FIFOEN. IIR is combinational from the current state.

**THRE flag** (reset 0). It is not visible directly, only through IIR and IRQ, and it updates at every edge:
- It sets at an edge where the TX FIFO level goes from at least 1 to 0, by a transmitter pop or by a clear. It also sets at an edge with a write transfer to IER that writes bit 1 = 1 while ETBEI is 0 and the TX FIFO level is 0. It sets whatever ETBEI is.
- It clears at an edge with a write transfer to THR, whether or not the TX FIFO accepts the byte. It also clears at an edge ending a read transfer of IIR in a cycle where IIR[3:0] = 0x2.
- If it sets and clears at the same edge, it is 1 after the edge.

**IRQ** is a register (reset 0). At every edge it takes 1 if IIR[3:0] in the cycle before the edge is not 0x1, and 0 otherwise. IRQ therefore follows IIR one cycle late.
