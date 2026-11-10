# gen_uart: 16550-style UART with APB interface

A serial UART with the register model of the classic 16550 and the common extensions of later 16550-compatible IP. It has a 16-entry transmit FIFO and a 16-entry receive FIFO (1-entry holding registers with 16450 behavior when the FIFOs are disabled), a 16-bit baud divisor with a 4-bit fractional part and 16 baud ticks per bit, 5 to 8 data bits, no / odd / even / stick parity, and 1, 1.5 or 2 stop bits. The receive pin goes through a synchronizer and a programmable glitch filter, and each bit is decided by a 3-sample majority vote that also detects noise. After a framing error the receiver resynchronizes on the bad stop bit, as the 16550 does; after a break it waits for the line to return to mark. Every received character passes through a one-cycle holding stage and is stored with its own parity error, framing error, break and noise flags, which are latched into status registers when the character reaches the head of the receive FIFO. A latched receive timeout measured in character times, a programmable RX FIFO trigger level, overrun detection, a programmable THR-empty interrupt mode with a TX FIFO trigger level, a send-break request, a transmit halt, RS-485 multidrop auto address detection, line control protection with a busy-detect interrupt, a modem status register driven in loopback, 16550 interrupt identification with fixed priorities, and an internal loopback are included. Software controls it through an APB3 slave port.

The file `gen_r1_opus.v` contains these modules: `gen_uart` (top: APB registers, line status, address detection and interrupts), `gen_uart_baud` (baud tick generator), `gen_uart_fifo` (FIFO), `gen_uart_tx` (transmitter), `gen_uart_rxfilt` (receive pin synchronizer and glitch filter), `gen_uart_rx` (receiver and receive holding stage) and `gen_uart_msr` (modem status). Tests use only the top-level ports.

## Conventions

Everything is clocked by the rising edge of PCLK. A *cycle* is the time between two rising edges, and "the edge ending a cycle" is the rising edge at its end. A register "set at an edge" shows its new value from the cycle that follows that edge. Unless a rule says otherwise, a condition "in a cycle" or "during a cycle" uses the values that registers hold during that cycle (before the edge ending it). PRDATA and txd_o are combinational from the registers (and, for PRDATA, from PADDR), so they change right after the edge at which the registers they depend on change. IRQ is itself a register (see "Interrupts").

Throughout, W is the number of data bits (5 to 8), P is 1 when parity is enabled and 0 otherwise, and a *baud tick* is a cycle defined in "Baud generator".

## Ports

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: every register takes its reset value as soon as PRESETn is 0 and holds it while PRESETn is 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [11:2] are decoded; bits [1:0] and [31:12] are ignored. |
| PWDATA | in | 32 | Write data. Only bits [7:0] are used. |
| PRDATA | out | 32 | Read data (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1: every transfer completes in its access cycle. |
| rxd_i | in | 1 | Serial input. Idle (mark) level is 1. May change at any time relative to the bus. |
| txd_o | out | 1 | Serial output. Idle (mark) level is 1. |
| IRQ | out | 1 | Interrupt request, active high, level, registered (see "Interrupts"). |

## APB writes and reads

- **Offsets.** The register is selected by PADDR[11:2]; "offset" below means PADDR[11:0] with bits [1:0] taken as 0. Offsets 0x00 and 0x04 also depend on LCR bit 7 (DLAB) during the cycle, as listed in the register map.
- **Writes.** A write happens at the edge ending a cycle with PSEL = 1, PENABLE = 1 and PWRITE = 1 (the access cycle). The selected register takes the bits of PWDATA[7:0] that it implements. A cycle with PSEL = 1 and PENABLE = 0 does nothing. Writes to read-only registers (LSR, MSR, TFL, RFL, USR) and to unmapped offsets have no effect. LCR, DLL, DLM and DLF writes can be refused (see "Line control protection"). There are no wait states and no error response.
- **Reads.** PRDATA is combinational and shows, in **every** cycle (whatever PSEL, PENABLE and PWRITE are), the register selected by the current PADDR (and DLAB), zero-extended to 32 bits. Unmapped offsets (0x40 to 0xFFC) read 0.
- **Read side effects** happen only for a *read transfer*: a cycle with PSEL = 1, PENABLE = 1 and PWRITE = 0. The data returned is the value shown during that cycle; the side effect takes place at the edge ending it.

The following names are used for specific transfers:

| Name | Transfer |
|---|---|
| THR write | write at offset 0x00 with DLAB = 0 |
| DLL write | write at offset 0x00 with DLAB = 1 |
| IER write | write at offset 0x04 with DLAB = 0 |
| DLM write | write at offset 0x04 with DLAB = 1 |
| FCR write | write at offset 0x08 (any DLAB) |
| LCR write | write at offset 0x0C (any DLAB) |
| DLF write | write at offset 0x34 (any DLAB) |
| CTL write | write at offset 0x38 (any DLAB) |
| RBR read | read transfer at offset 0x00 with DLAB = 0 |
| IIR read | read transfer at offset 0x08 (any DLAB) |
| LSR read | read transfer at offset 0x14 (any DLAB) |
| MSR read | read transfer at offset 0x18 (any DLAB) |
| USR read | read transfer at offset 0x30 (any DLAB) |

Reads of every other offset, and reads of offset 0x00 with DLAB = 1, have no side effect.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | RBR | 8 | R, DLAB = 0 | 0x00 | Receive buffer: data of the RX FIFO head entry, 0x00 when the RX FIFO is empty. An RBR read pops the head entry. |
| 0x00 | THR | 8 | W, DLAB = 0 | (none) | Transmit holding register: a THR write pushes PWDATA[7:0] into the TX FIFO. Not readable (a read at 0x00 returns RBR). |
| 0x00 | DLL | 8 | RW, DLAB = 1 | 0x00 | Divisor latch, low byte. |
| 0x04 | IER | 5 | RW, DLAB = 0 | 0x00 | Interrupt enable (see "IER"). Bits [6:4] read 0 and ignore writes. |
| 0x04 | DLM | 8 | RW, DLAB = 1 | 0x00 | Divisor latch, high byte. |
| 0x08 | IIR | 8 | R | 0x01 | Interrupt identification (see "Interrupts"). An IIR read can clear the THRE flag. |
| 0x08 | FCR | 8 | W | see "FIFO control" | FIFO control. Not readable (a read at 0x08 returns IIR). |
| 0x0C | LCR | 8 | RW | 0x00 | Line control. All 8 bits are stored and read back. |
| 0x10 | MCR | 5 | RW | 0x00 | Modem control (see "MCR"). Bits [7:5] read 0 and ignore writes. |
| 0x14 | LSR | 8 | R | 0x60 | Line status (see "Line status register"). An LSR read clears bits [4:1], except a bit set at the same edge. |
| 0x18 | MSR | 8 | R | 0x00 | Modem status (see "Modem status register"). An MSR read clears bits [3:0], except a bit set at the same edge. |
| 0x1C | SCR | 8 | RW | 0x00 | Scratch register: stores the written value, no other effect. |
| 0x20 | TFL | 5 | R | 0x00 | TX FIFO level: number of entries in the TX FIFO, 0 to 16. |
| 0x24 | RFL | 5 | R | 0x00 | RX FIFO level: number of entries in the RX FIFO, 0 to 16. |
| 0x28 | GLF | 4 | RW | 0x0 | Glitch filter length, bits [3:0]. 0 disables the filter. Bits [7:4] read 0. |
| 0x2C | RTO | 4 | RW | 0x4 | Receive timeout in character times, bits [3:0]. While RTO = 0 the timeout flag cannot become 1 (a flag already at 1 stays 1; see "Receive timeout"). Bits [7:4] read 0. |
| 0x30 | USR | 9 | R | 0x010 | UART status (see "UART status register"). A USR read clears BDET and NE, except a bit set at the same edge. |
| 0x34 | DLF | 4 | RW | 0x0 | Fractional divisor, bits [3:0] (see "Baud generator"). Bits [7:4] read 0. |
| 0x38 | CTL | 4 | RW | 0x0 | UART control (see "CTL"). Bit 2 (SBRK) can only be set by a write, not cleared. Bits [7:4] read 0. |
| 0x3C | ADR | 8 | RW | 0x00 | Station address for auto address detection (see "Address detection"). |

The reset values of IIR, LSR, MSR and USR are what those registers show while PRESETn = 0, given the reset values of everything else.

### LCR (0x0C)

| Bits | Name | Meaning |
|---|---|---|
| 1:0 | WLS | Data bits: 00 = 5, 01 = 6, 10 = 7, 11 = 8. |
| 2 | STB | Stop bits sent: 0 = one; 1 = two, except 1.5 when WLS = 00. |
| 3 | PEN | Parity enable. |
| 4 | EPS | Even parity select. |
| 5 | SP | Stick parity. |
| 6 | BC | Break control (see "Serial output"). |
| 7 | DLAB | Divisor latch access: selects DLL/DLM at offsets 0x00/0x04. |

The parity bit for data bits d (the W data bits only):

| PEN | SP | EPS | Parity bit |
|---|---|---|---|
| 0 | x | x | none (no parity bit in the frame) |
| 1 | 0 | 0 | odd: NOT (XOR of d), so data plus parity hold an odd number of 1s |
| 1 | 0 | 1 | even: XOR of d |
| 1 | 1 | 0 | always 1 |
| 1 | 1 | 1 | always 0 |

### IER (0x04, DLAB = 0)

| Bit | Name | Meaning |
|---|---|---|
| 0 | ERBFI | Enable the received data available and character timeout interrupts. |
| 1 | ETBEI | Enable the THR empty interrupt. |
| 2 | ELSI | Enable the receiver line status interrupt. |
| 3 | EDSSI | Enable the modem status interrupt. |
| 7 | PTIME | Programmable THRE interrupt mode (see "Interrupts" and "Line status register"). |

*PTIME mode* is active in a cycle when IER.PTIME = 1 and FIFOE = 1 during that cycle.

### MCR (0x10)

| Bit | Name | Meaning |
|---|---|---|
| 0 | DTR | Data terminal ready. |
| 1 | RTS | Request to send. |
| 2 | OUT1 | User output 1. |
| 3 | OUT2 | User output 2. |
| 4 | LOOP | Internal loopback (see "Loopback"). |

This UART has no modem pins. DTR, RTS, OUT1 and OUT2 are stored and read back; their only effect is on MSR while LOOP = 1.

### CTL (0x38)

| Bit | Name | Meaning |
|---|---|---|
| 0 | HTX | Halt transmitter: while 1, no frame starts (see "Transmitter"). |
| 1 | LCRP | Line control protection (see "Line control protection"). |
| 2 | SBRK | Send-break request (see "Transmitter"). |
| 3 | AAD | Auto address detection (see "Address detection"). |

A CTL write sets HTX, LCRP and AAD to PWDATA[0], PWDATA[1] and PWDATA[3]. SBRK is not written directly: at each edge, SBRK becomes 1 if the cycle ending at that edge is a CTL write with PWDATA[2] = 1; otherwise it becomes 0 if a break frame starts on that cycle (see "Transmitter"); otherwise it holds. A CTL write with PWDATA[2] = 0 leaves SBRK unchanged.

### FIFO control (FCR, 0x08 write)

| Bits | Name | Meaning |
|---|---|---|
| 0 | FIFOE | FIFO enable. Reset 0. |
| 1 | RXCLR | 1 empties the RX FIFO. Not stored. |
| 2 | TXCLR | 1 empties the TX FIFO. Not stored. |
| 3 | | Ignored. |
| 5:4 | TET | TX empty trigger level: 00 = 0, 01 = 2, 10 = 4, 11 = 8 entries. Reset 00. |
| 7:6 | RXTRIG | RX FIFO trigger level: 00 = 1, 01 = 4, 10 = 8, 11 = 14 entries. Reset 00. |

On an FCR write, at the edge ending its cycle:
- FIFOE takes PWDATA[0].
- If PWDATA[0] differs from FIFOE during the cycle, both FIFOs are emptied.
- If PWDATA[0] = 1: RXTRIG takes PWDATA[7:6] and TET takes PWDATA[5:4]; PWDATA[1] = 1 empties the RX FIFO; PWDATA[2] = 1 empties the TX FIFO.
- If PWDATA[0] = 0: PWDATA[7:1] have no effect, and RXTRIG and TET keep their values.

FIFOE, RXTRIG and TET are visible only through their effects (IIR bits [7:6], FIFO capacity, trigger levels, timeout, PTIME mode, LSR bit 7).

## Baud generator

The divisor D is {DLM, DLL}, 16 bits, and the fraction is DLF (0 to 15). The baud generator has a 17-bit counter and a 4-bit fraction accumulator A, both reset 0. At every edge, using the values of D, DLF, the counter and A during the cycle ending at that edge:
- if D = 0: the counter and A become 0;
- otherwise, if the counter is 0: the counter becomes D, and A holds;
- otherwise, if the counter is 1: let s = A + DLF; A becomes s mod 16, and the counter becomes D + 1 if s ≥ 16, or D if s < 16;
- otherwise: the counter decreases by 1, and A holds.

A **baud tick** is a cycle in which D ≠ 0 and the counter equals 1. A DLL, DLM or DLF write changes D or DLF from the next cycle on; it does not restart the counter and does not change A. When D = 0 there are no baud ticks.

The transmitter and the receiver change state only at the edges ending baud ticks, and the receive timeout timer counts only at those edges. Start, data and parity bits last 16 baud ticks each; stop bits are described in "Transmitter".

## FIFOs

Each FIFO stores 8-bit entries; RX FIFO entries also carry four flags, PE, FE, BI and NE, stored with the data. Nothing changes a stored entry except the replacement described below. The *capacity* of each FIFO is 16 entries when FIFOE = 1 and 1 entry when FIFOE = 0. A FIFO is *full* when its level equals its capacity and *empty* when its level is 0. After reset both FIFOs are empty.

In one cycle a FIFO can receive a push, a pop, and an empty request. At the edge ending the cycle:
- An empty request wins: the FIFO becomes empty, and a value pushed in the same cycle is lost.
- Otherwise, a pop takes place only if the FIFO is not empty at the start of the cycle; it removes the head entry.
- A push is stored at the tail if the FIFO is not full at the start of the cycle, or if a pop takes place in the same cycle.
- Otherwise (the FIFO is full, no pop takes place, and there is no empty request): with capacity 16, the pushed value is lost and the FIFO is unchanged; with capacity 1, the pushed value **replaces** the stored entry (its data, and in the RX FIFO its flags), and the level stays 1.

The *head entry* is the oldest stored entry. An entry **becomes the head** at an edge if it is the head entry after that edge and was not the head entry before it: a value stored into a FIFO that is empty at the start of the cycle, a value stored in a cycle in which the only entry is popped, a value that replaces the stored entry, and, when the head is popped from a FIFO holding two or more entries, the entry that was second-oldest.

TX FIFO: pushed by THR writes, popped when the transmitter takes a character, emptied by FCR. RX FIFO: pushed by an accepted character in its transfer cycle (see "Receiver" and "Address detection"), popped by RBR reads, emptied by FCR. An RBR read when the RX FIFO is empty returns 0x00 and pops nothing. TFL and RFL show the levels.

## Transmitter

The transmitter is either idle or sending a frame, which is a *data frame* or a *break frame*; it is idle after reset. It drives an internal serial value, the *TX line*, which is 1 after reset and while idle.

**Frame slots.** A *frame slot* is a baud tick in which CTL.HTX = 0 and the transmitter is idle or is on the last tick E of its frame (see below). In a frame slot, using the values during that cycle:
- if CTL.SBRK = 1, a break frame starts and the TX FIFO is not popped (see "CTL" for how this clears SBRK);
- otherwise, if the TX FIFO is not empty at the start of the cycle, the transmitter takes the head entry of the TX FIFO (popping it) and a data frame starts;
- otherwise no frame starts.

The tick on which a frame starts is tick 0 of that frame; the following baud ticks are ticks 1, 2, 3, and so on. At the edge ending tick 0, the transmitter captures LCR bits WLS, STB, PEN, EPS and SP and uses the captured values for the whole frame (W, P and S below are from the captured values). For a data frame, the parity bit is computed from the low W bits of the entry taken; bits of the entry above the low W bits are not sent. Let S = 16 when STB = 0, S = 24 when STB = 1 and WLS = 00, and S = 32 when STB = 1 and WLS ≠ 00.

**Data frame.** The TX line changes only at the edges ending these ticks:

| Tick | TX line becomes |
|---|---|
| 0 | 0 (start bit) |
| 16 × k, for k = 1 to W | data bit k − 1 (least significant first) |
| 16 × (W + 1), when P = 1 | parity bit |
| 16 × (W + 1 + P) | 1 (stop) |

The last tick of a data frame is E = 16 × (W + 1 + P) + S.

**Break frame.** The TX line becomes 0 at the edge ending tick 0, stays 0, and becomes 1 at the edge ending tick 16 × (W + 1 + P) + S. It changes at no other tick. The last tick of a break frame is E = 16 × (W + 1 + P) + S + 32.

**End of a frame.** Tick E is a frame slot when HTX = 0. If a frame starts on tick E, tick E is also tick 0 of the new frame (the TX line becomes 0 at its edge). Otherwise the transmitter becomes idle at the edge ending tick E, with the TX line at 1. When HTX = 1 on tick E, the transmitter becomes idle at that edge.

HTX does not affect a frame that has started; while HTX = 1 no frame starts, and a pending SBRK stays 1. Once a frame has started, emptying the TX FIFO does not affect it. If the transmitter takes a character in the same cycle as the TX FIFO is emptied, it still takes the entry that was at the head, and the FIFO is empty after the edge.

## Serial output

txd_o is 1 when MCR.LOOP = 1. Otherwise txd_o is the TX line AND NOT LCR.BC. Break control only forces the pin; the transmitter keeps running and its frames continue underneath. After reset txd_o is 1.

## Receive input path

**Synchronizer.** rxd_i goes through two flip-flops, both reset to 1: the first takes rxd_i at every edge and the second takes the first. Call the second flip-flop's value S. A level that rxd_i has at edge t becomes the value of S at edge t + 1.

**Glitch filter.** Let n be the value of GLF. The filter has an output level F (reset 1) and a 4-bit counter C (reset 0). At every edge, using the values during the cycle ending at that edge:
- if n = 0: F takes S and C becomes 0;
- otherwise, if S equals F: C becomes 0;
- otherwise, if C ≥ n − 1: F takes S and C becomes 0;
- otherwise C increments by 1.

The **pin input** is S while GLF = 0 and F while GLF ≠ 0 (selected by the current GLF).

**Receiver input.** While MCR.LOOP = 1, the receiver input is the TX line AND NOT LCR.BC, taken directly (no synchronizer, no filter); rxd_i does not reach the receiver, but the synchronizer and the filter keep running. While LOOP = 0, the receiver input is the pin input. USR.RXIN shows the receiver input.

## Receiver

The receiver is in one of three states: *idle*, *receiving* or *break wait*. It is idle after reset. It changes state only at the edges ending baud ticks, and it uses the receiver input value during the tick.

**Idle.** On a baud tick on which the receiver input is 0, the receiver starts a frame and becomes receiving. At the edge ending that tick it captures LCR bits WLS, PEN, EPS and SP and uses the captured values for the whole frame (W and P below are from the captured values).

**Receiving.** The start tick has number 0 and the baud ticks after it are numbered 1, 2, 3, and so on. Tick m belongs to bit ⌊m / 16⌋ of the frame at phase m mod 16. The bits of the frame are: bit 0 the start bit, bits 1 to W the data bits (bit 1 is the least significant), then the parity bit when P = 1, then the stop bit. In each bit the receiver input is sampled on the ticks at phases 7, 8 and 9. On the phase-9 tick the bit is *decided*: its *value* is the majority of the three samples, and the bit is *noisy* when the three samples are not all equal.
- **Start bit:** if its value is 1, the receiver returns to idle at the edge ending the phase-9 tick. Nothing is stored and no flag changes.
- **Stop bit:** only one stop bit is examined, whatever STB is. On its phase-9 tick the character is *complete* (its data and flags are given below). At the edge ending that tick:
  - if FE = 0, the receiver becomes idle;
  - if BI = 1, the receiver becomes break wait;
  - otherwise (FE = 1 and BI = 0) the receiver **resynchronizes**: it stays receiving and starts a new frame in which this tick is tick 9, so the following baud tick is tick 10 of the new frame. The new frame's start bit is taken as valid and is not decided. The receiver captures LCR bits WLS, PEN, EPS and SP at that edge for the new frame.

**Break wait.** On a baud tick on which the receiver input is 1, the receiver becomes idle at the edge ending that tick. (So that tick cannot start a frame; a later tick can.)

**Data and flags** of a complete character, from the bit values:
- Data: the W data bit values, data bit 1 in bit 0; bits above W − 1 are 0.
- FE = 1 when the stop bit value is 0.
- BI = 1 when the stop bit value is 0, all W data bit values are 0, and either P = 0 or the parity bit value is 0.
- PE = 1 when P = 1, BI = 0, and the parity bit value differs from the parity bit the LCR table gives for the received data bits (using the captured EPS and SP). PE is stored as 0 when CTL.AAD = 1 during the transfer cycle.
- NE = 1 when at least one decided bit of the frame is noisy. The decided bits are the start bit (not in a frame started by resynchronization), the data bits, the parity bit when P = 1, and the stop bit.
- The character is an *address character* when P = 1 and the parity bit value is 1.

**Transfer cycle.** The cycle that follows the edge at which a character completes is that character's *transfer cycle*. In it the character is accepted or discarded (see "Address detection"; with CTL.AAD = 0 every character is accepted), and an accepted character is pushed into the RX FIFO, so the FIFO rules apply at the edge ending the transfer cycle. A discarded character is not pushed.

**Overrun.** An *overrun* happens in a transfer cycle in which the character is accepted, the RX FIFO is full at the start of the cycle, no RBR read pops an entry in that cycle, and the RX FIFO is not emptied by an FCR write in that cycle. The FIFO rules then apply: with FIFOE = 1 the character is lost; with FIFOE = 0 it replaces the character in the RX FIFO. An overrun sets LSR.OE at the edge ending that cycle. If the RX FIFO is emptied by an FCR write in a transfer cycle, the character is lost and OE is not set.

## Address detection

This implements RS-485 multidrop reception, where the parity bit position carries an address flag. ADR (0x3C) holds this station's address, CTL.AAD turns detection on, and MATCH (USR bit 8, reset 0) records whether the last address character matched. Everything below uses the values of AAD, ADR and MATCH during the transfer cycle, and takes effect at the edge ending it.

- **AAD = 0:** the character is accepted. MATCH holds.
- **AAD = 1, address character:** if its data equals ADR (all 8 bits compared), the character is accepted and MATCH becomes 1; otherwise the character is discarded and MATCH becomes 0.
- **AAD = 1, any other character** (including every character of a frame with P = 0): the character is accepted if MATCH = 1 and discarded if MATCH = 0. MATCH holds.

MATCH changes only as listed above, whatever happens to the push (for example when the RX FIFO is emptied by an FCR write in the same cycle). Writes to CTL and ADR do not change MATCH. A discarded character has no effect: it is not pushed, causes no overrun, and does not reset the timeout timer. Address detection does not change what the receiver does (resynchronization, break wait, flags).

## Receive timeout

Let T be the number of baud ticks in one character time, from the **current** LCR: T = 16 × (1 + W + P) + S, with W, P and S computed from the current LCR as in "Transmitter". The timeout limit is L = RTO × T.

A 12-bit timeout timer (reset 0) changes at every edge as follows:
- it becomes 0 if, in the cycle ending at that edge, the RX FIFO is empty at the start of the cycle, or a pushed character is stored into the RX FIFO (at the tail or by replacing the stored entry), or there is an RBR read, or the RX FIFO is emptied by an FCR write;
- otherwise, if the cycle is a baud tick and the timer is below L, it increments by 1;
- otherwise it holds.

The **timeout flag** TOUT (USR bit 5, reset 0) changes at every edge as follows:
- it becomes 0 if the cycle ending at that edge has an RBR read, or the RX FIFO is emptied by an FCR write in that cycle;
- otherwise it becomes 1 if, during that cycle, FIFOE = 1, RTO ≠ 0, the RX FIFO is not empty, and the timer is greater than or equal to L;
- otherwise it holds.

Nothing else clears TOUT: it stays 1 when characters are pushed and when RTO or LCR change.

## Line status register (LSR, 0x14)

| Bit | Name | Meaning |
|---|---|---|
| 0 | DR | RX FIFO not empty. |
| 1 | OE | Overrun error, sticky (reset 0). |
| 2 | PE | Parity error, sticky (reset 0). |
| 3 | FE | Framing error, sticky (reset 0). |
| 4 | BI | Break interrupt, sticky (reset 0). |
| 5 | THRE | In PTIME mode: 1 when the TX FIFO is full (16 entries). Otherwise: 1 when the TX FIFO is empty. |
| 6 | TEMT | TX FIFO empty and transmitter idle. |
| 7 | RXFE | While FIFOE = 1: 1 when at least one entry in the RX FIFO has its PE, FE or BI flag set. While FIFOE = 0: 0. |

Bits 0, 5, 6 and 7 have no state of their own: they are evaluated from the current values in every cycle.

At each edge, each of the sticky bits OE, PE, FE and BI:
- becomes 1 if its set event happens at that edge;
- otherwise becomes 0 if the cycle ending at that edge is an LSR read;
- otherwise holds.

The set events are: for OE, an overrun (see "Receiver"); for PE, an RX FIFO entry whose PE flag is 1 becomes the head (see "FIFOs"); for FE and BI likewise with the entry's FE and BI flags. Nothing else changes these bits: they keep their values when the entry is popped, when the RX FIFO is emptied, and when FIFOE changes.

## Modem status register (MSR, 0x18)

| Bit | Name | Meaning |
|---|---|---|
| 0 | DCTS | Delta CTS, sticky. |
| 1 | DDSR | Delta DSR, sticky. |
| 2 | TERI | Trailing edge of RI, sticky. |
| 3 | DDCD | Delta DCD, sticky. |
| 4 | CTS | Clear to send. |
| 5 | DSR | Data set ready. |
| 6 | RI | Ring indicator. |
| 7 | DCD | Data carrier detect. |

All eight bits reset to 0. Bits [7:4] are registers: at every edge, if MCR.LOOP = 1 during the cycle ending at that edge, CTS takes MCR.RTS, DSR takes MCR.DTR, RI takes MCR.OUT1 and DCD takes MCR.OUT2 (values during that cycle); if LOOP = 0, all four become 0.

At each edge, each of the bits [3:0]:
- becomes 1 if its event happens at that edge: for DCTS, DDSR and DDCD, the value of CTS, DSR or DCD (respectively) changes at that edge; for TERI, RI changes from 1 to 0 at that edge;
- otherwise becomes 0 if the cycle ending at that edge is an MSR read;
- otherwise holds.

## UART status register (USR, 0x30)

| Bit | Name | Meaning |
|---|---|---|
| 0 | BUSY | 1 when the TX FIFO is not empty, or the transmitter is sending a frame, or the receiver is receiving or in break wait. |
| 1 | TXBUSY | The transmitter is sending a frame (data or break), that is, it is not idle. |
| 2 | RXBUSY | The receiver is in the receiving state. |
| 3 | RXBRK | The receiver is in the break wait state. |
| 4 | RXIN | The receiver input (see "Receive input path"). |
| 5 | TOUT | The timeout flag (see "Receive timeout"), whatever IER is. |
| 6 | BDET | Busy-detect flag, sticky (reset 0; see "Line control protection"). |
| 7 | NE | Noise error, sticky (reset 0). |
| 8 | MATCH | Address match state (see "Address detection"). |

Bits 0 to 4 have no state of their own: they are evaluated from the current values in every cycle.

At each edge, NE becomes 1 if an RX FIFO entry whose NE flag is 1 becomes the head at that edge (see "FIFOs"); otherwise it becomes 0 if the cycle ending at that edge is a USR read; otherwise it holds. NE does not cause an interrupt.

## Line control protection

An LCR write, DLL write, DLM write or DLF write is *refused* when CTL.LCRP = 1 and USR.BUSY = 1 during its cycle. A refused write does not change the register and has no effect other than on BDET (a refused DLL write does not push into the TX FIFO). Every other LCR, DLL, DLM and DLF write takes effect normally. Other registers, including CTL, IER, FCR, THR and ADR, are never refused.

At each edge, BDET becomes 1 if the cycle ending at that edge has a refused write; otherwise it becomes 0 if that cycle is a USR read; otherwise it holds.

## Interrupts

Six interrupt conditions are evaluated in every cycle from the current values:

| Priority | Interrupt | IIR[3:0] | Condition |
|---|---|---|---|
| 1 (highest) | Receiver line status (RLS) | 0110 | ELSI = 1 and at least one of LSR bits OE, PE, FE and BI is 1. |
| 2 | Received data available (RDA) | 0100 | ERBFI = 1 and the RX FIFO level ≥ the trigger level. The trigger level is 1 while FIFOE = 0, and the RXTRIG level while FIFOE = 1. |
| 3 | Character timeout (CTI) | 1100 | ERBFI = 1 and USR.TOUT = 1. |
| 4 | THR empty (THRE) | 0010 | ETBEI = 1 and: in PTIME mode, the TX FIFO level ≤ the TET level; otherwise, the THRE flag is 1. |
| 5 | Modem status (MSI) | 0000 | EDSSI = 1 and at least one of MSR bits [3:0] is 1. |
| 6 (lowest) | Busy detect (BDI) | 0111 | BDET = 1. No IER bit masks it. |

IIR bits [3:0] show the code of the highest-priority interrupt whose condition is true, or 0001 when none is. IIR bits [5:4] are 0. IIR bits [7:6] are both equal to FIFOE.

**IRQ** is a register (reset 0). At each edge it becomes 1 if IIR bits [3:0] during the cycle ending at that edge are not 0001, and 0 if they are 0001.

Apart from the THRE flag below, TOUT, and the sticky bits of LSR, MSR and USR, interrupts have no state of their own: every condition is evaluated from the current register, flag and FIFO values in every cycle, and an interrupt stops being shown in IIR as soon as its condition is false.

**THRE flag** (reset 0). At each edge:
- it becomes 1 if, at that edge, the TX FIFO goes from not empty to empty (the transmitter takes the last entry, or the TX FIFO is emptied by an FCR write), or if the cycle is an IER write with PWDATA[1] = 1 while the TX FIFO is empty;
- otherwise it becomes 0 if the cycle is a THR write (whether or not the TX FIFO stores the value), or an IIR read during which IIR bits [3:0] are 0010;
- otherwise it holds.

The THRE flag follows these rules in every mode, including PTIME mode, in which the THRE interrupt does not use it.

## Loopback

While MCR.LOOP = 1, txd_o is held at 1, the receiver input is the transmitter's own output (see "Receive input path"), so transmitted frames are received by this UART, and MSR bits [7:4] follow MCR (see "Modem status register"). Break control (LCR.BC) is applied to the looped-back value as it is to the pin. Leaving or entering loopback does not reset the transmitter or the receiver.

## Reset

While PRESETn = 0, all registers hold their reset values: the register map values above, both FIFOs empty, the transmitter and receiver idle, no character in the holding stage, the baud counter and the fraction accumulator 0, both synchronizer flip-flops and the filter output F at 1, the filter counter C at 0, the timeout timer 0, TOUT 0, the THRE flag 0, LSR bits OE, PE, FE and BI 0, MSR 0, BDET 0, NE 0, MATCH 0, CTL 0 (including SBRK), ADR 0x00, and IRQ 0. The outputs are then txd_o = 1, IRQ = 0, PREADY = 1, and PRDATA as given by the register reset values for the current PADDR.
