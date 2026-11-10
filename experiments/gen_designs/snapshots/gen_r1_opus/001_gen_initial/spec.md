# gen_uart: 16550-style UART with APB interface

A serial UART with the register model of the classic 16550. It has a 16-entry transmit FIFO and a 16-entry receive FIFO (1-entry holding registers when the FIFOs are disabled), a 16-bit baud divisor with 16 baud ticks per bit, 5 to 8 data bits, no / odd / even / stick parity, and 1, 1.5 or 2 stop bits. The receive pin goes through a synchronizer and a programmable glitch filter, and each bit is decided by a 3-sample majority vote. Every received character is stored with its own parity error, framing error and break flags. A receive timeout measured in character times, a programmable RX FIFO trigger level, overrun detection, 16550 interrupt identification with fixed priorities, and an internal loopback are included. Software controls it through an APB3 slave port.

The file `gen_r1_opus.v` contains these modules: `gen_uart` (top: APB registers and interrupts), `gen_uart_baud` (baud tick generator), `gen_uart_fifo` (FIFO), `gen_uart_tx` (transmitter), `gen_uart_rxfilt` (receive pin synchronizer and glitch filter) and `gen_uart_rx` (receiver). Tests use only the top-level ports.

## Conventions

Everything is clocked by the rising edge of PCLK. A *cycle* is the time between two rising edges, and "the edge ending a cycle" is the rising edge at its end. A register "set at an edge" shows its new value from the cycle that follows that edge. Unless a rule says otherwise, a condition "in a cycle" uses the values that registers hold during that cycle (before the edge ending it). PRDATA, IRQ and txd_o are combinational from the registers (and, for PRDATA, from PADDR), so they change right after the edge at which the registers they depend on change.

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
| IRQ | out | 1 | Interrupt request, active high, level (see "Interrupts"). |

## APB writes and reads

- **Offsets.** The register is selected by PADDR[11:2]; "offset" below means PADDR[11:0] with bits [1:0] taken as 0. Offsets 0x00 and 0x04 also depend on LCR bit 7 (DLAB) during the cycle, as listed in the register map.
- **Writes.** A write happens at the edge ending a cycle with PSEL = 1, PENABLE = 1 and PWRITE = 1 (the access cycle). The selected register takes the bits of PWDATA[7:0] that it implements. A cycle with PSEL = 1 and PENABLE = 0 does nothing. Writes to read-only registers (LSR, TFL, RFL, USR) and to unmapped offsets have no effect. There are no wait states and no error response.
- **Reads.** PRDATA is combinational and shows, in **every** cycle (whatever PSEL, PENABLE and PWRITE are), the register selected by the current PADDR (and DLAB), zero-extended to 32 bits. Unmapped offsets (0x18, and 0x34 to 0xFFC) read 0.
- **Read side effects** happen only for a *read transfer*: a cycle with PSEL = 1, PENABLE = 1 and PWRITE = 0. The data returned is the value shown during that cycle; the side effect takes place at the edge ending it.

The following names are used for specific transfers:

| Name | Transfer |
|---|---|
| THR write | write at offset 0x00 with DLAB = 0 |
| RBR read | read transfer at offset 0x00 with DLAB = 0 |
| IER write | write at offset 0x04 with DLAB = 0 |
| FCR write | write at offset 0x08 (any DLAB) |
| IIR read | read transfer at offset 0x08 (any DLAB) |
| LSR read | read transfer at offset 0x14 (any DLAB) |

Reads of every other offset, and reads of offset 0x00 with DLAB = 1, have no side effect.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | RBR | 8 | R, DLAB = 0 | 0x00 | Receive buffer: data of the RX FIFO head entry, 0x00 when the RX FIFO is empty. An RBR read pops the head entry. |
| 0x00 | THR | 8 | W, DLAB = 0 | (none) | Transmit holding register: a THR write pushes PWDATA[7:0] into the TX FIFO. Not readable (a read at 0x00 returns RBR). |
| 0x00 | DLL | 8 | RW, DLAB = 1 | 0x00 | Divisor latch, low byte. |
| 0x04 | IER | 3 | RW, DLAB = 0 | 0x00 | Interrupt enable. Bit 0 ERBFI (received data available and character timeout), bit 1 ETBEI (THR empty), bit 2 ELSI (receiver line status). Bits [7:3] read 0. |
| 0x04 | DLM | 8 | RW, DLAB = 1 | 0x00 | Divisor latch, high byte. |
| 0x08 | IIR | 8 | R | 0x01 | Interrupt identification (see "Interrupts"). An IIR read can clear the THRE interrupt. |
| 0x08 | FCR | 8 | W | see "FIFO control" | FIFO control. Not readable (a read at 0x08 returns IIR). |
| 0x0C | LCR | 8 | RW | 0x00 | Line control. All 8 bits are stored and read back. |
| 0x10 | MCR | 1 | RW | 0x00 | Bit 4 LOOP (internal loopback). All other bits read 0 and ignore writes. |
| 0x14 | LSR | 8 | R | 0x60 | Line status. An LSR read clears OE and the head entry's error flags. |
| 0x18 | (none) | | | | Unmapped: reads 0. |
| 0x1C | SCR | 8 | RW | 0x00 | Scratch register: stores the written value, no other effect. |
| 0x20 | TFL | 5 | R | 0x00 | TX FIFO level: number of entries in the TX FIFO, 0 to 16. |
| 0x24 | RFL | 5 | R | 0x00 | RX FIFO level: number of entries in the RX FIFO, 0 to 16. |
| 0x28 | GLF | 4 | RW | 0x0 | Glitch filter length, bits [3:0]. 0 disables the filter. Bits [7:4] read 0. |
| 0x2C | RTO | 4 | RW | 0x4 | Receive timeout in character times, bits [3:0]. 0 disables the character timeout. Bits [7:4] read 0. |
| 0x30 | USR | 5 | R | 0x08 | UART status (see "Status register"). |

The reset values of IIR, LSR and USR are what those registers show while PRESETn = 0, given the reset values of everything else.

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

### FIFO control (FCR, 0x08 write)

| Bits | Name | Meaning |
|---|---|---|
| 0 | FIFOE | FIFO enable. Reset 0. |
| 1 | RXCLR | 1 empties the RX FIFO. Not stored. |
| 2 | TXCLR | 1 empties the TX FIFO. Not stored. |
| 5:3 | | Ignored. |
| 7:6 | RXTRIG | RX FIFO trigger level: 00 = 1, 01 = 4, 10 = 8, 11 = 14 entries. Reset 00. |

On an FCR write, at the edge ending its cycle:
- FIFOE takes PWDATA[0].
- If PWDATA[0] differs from the current FIFOE, both FIFOs are emptied.
- If PWDATA[0] = 1: RXTRIG takes PWDATA[7:6]; PWDATA[1] = 1 empties the RX FIFO; PWDATA[2] = 1 empties the TX FIFO.
- If PWDATA[0] = 0: PWDATA[7:6], [2] and [1] have no effect, and RXTRIG keeps its value.

FIFOE and RXTRIG are visible only through their effects (IIR bits [7:6], FIFO capacity, trigger level, timeout).

## Baud generator

The divisor is {DLM, DLL}, 16 bits. A 16-bit baud counter (reset 0) changes at every edge as follows:
- if the divisor is 0, the counter becomes 0;
- otherwise, if the counter is 0 or 1, it loads the divisor;
- otherwise it decrements by 1.

A **baud tick** is a cycle in which the counter equals 1 and the divisor is not 0. The divisor used in each of these rules is its value during the cycle; a DLL or DLM write changes it from the next cycle on, and the counter is not restarted by such a write. When the divisor is 0 there are no baud ticks.

The transmitter, the receiver and the receive timeout timer advance only at the edges ending baud ticks. Start, data and parity bits last 16 baud ticks each; stop bits are described in "Transmitter".

## FIFOs

Each FIFO stores 8-bit entries; RX FIFO entries also carry three flags, PE, FE and BI. The *capacity* of each FIFO is 16 entries when FIFOE = 1 and 1 entry when FIFOE = 0. A FIFO is *full* when its level equals its capacity and *empty* when its level is 0. After reset both FIFOs are empty.

In one cycle a FIFO can receive a push, a pop, and an empty request. At the edge ending the cycle:
- An empty request wins: the FIFO becomes empty, and a value pushed in the same cycle is lost.
- Otherwise, a pop takes place only if the FIFO is not empty at the start of the cycle; it removes the head entry.
- A push is stored at the tail if the FIFO is not full at the start of the cycle, or if a pop takes place in the same cycle. Otherwise the pushed value is lost.

The head entry is the oldest stored entry. TFL and RFL show the levels.

TX FIFO: pushed by THR writes, popped when the transmitter takes a character, emptied by FCR. RX FIFO: pushed when the receiver completes a character, popped by RBR reads, emptied by FCR. An RBR read when the RX FIFO is empty returns 0x00 and pops nothing.

## Transmitter

The transmitter is either idle or sending a frame; it is idle after reset. It drives an internal serial value, the *TX line*, which is 1 after reset and while idle.

**Starting a frame.** On a baud tick in which the transmitter is idle and the TX FIFO is not empty at the start of the cycle, the transmitter takes the head entry of the TX FIFO (popping it) and starts a frame. That tick is tick 0 of the frame; the following baud ticks are ticks 1, 2, 3, and so on. At the edge ending tick 0, the transmitter captures LCR bits WLS, STB, PEN, EPS and SP and uses the captured values for the whole frame. The parity bit is computed from the low W bits of the entry at that edge. Bits of the entry above the low W bits are not sent.

**Frame.** The TX line changes only at the edges ending these ticks:

| Tick | TX line becomes |
|---|---|
| 0 | 0 (start bit) |
| 16 × k, for k = 1 to W | data bit k − 1 (least significant first) |
| 16 × (W + 1), when P = 1 | parity bit |
| 16 × (W + 1 + P) | 1 (stop) |

The frame ends at tick E = 16 × (W + 1 + P) + S, where S = 16 when STB = 0, S = 24 when STB = 1 and WLS = 00, and S = 32 when STB = 1 and WLS ≠ 00. On tick E, if the TX FIFO is not empty at the start of the cycle, the transmitter takes the next head entry and tick E is tick 0 of the next frame (the TX line becomes 0 at its edge). Otherwise the transmitter becomes idle at the edge ending tick E, with the TX line at 1.

Once a frame has started, emptying the TX FIFO does not affect it. If the transmitter takes a character in the same cycle as the TX FIFO is emptied, it still takes the entry that was at the head, and the FIFO is empty after the edge.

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

The receiver is in one of three states: *idle*, *receiving* or *break wait*. It is idle after reset. It changes only at the edges ending baud ticks, and it uses the receiver input value during the tick.

**Idle.** On a baud tick on which the receiver input is 0, the receiver starts a frame and becomes receiving. At the edge ending that tick it captures LCR bits WLS, PEN, EPS and SP and uses the captured values for the whole frame.

**Receiving.** The start tick has number 0 and the baud ticks after it are numbered 1, 2, 3, and so on. Tick m belongs to bit ⌊m / 16⌋ of the frame at phase m mod 16. The bits of the frame are: bit 0 the start bit, bits 1 to W the data bits (bit 1 is the least significant), then the parity bit when P = 1, then the stop bit. In each bit the receiver input is sampled on the ticks at phases 7, 8 and 9, and the bit's *value* is the majority of these three samples; the value is decided on the phase-9 tick.
- **Start bit:** if its value is 1, the receiver returns to idle at the edge ending the phase-9 tick. Nothing is stored and no flag changes.
- **Stop bit:** only one stop bit is examined, whatever STB is. On its phase-9 tick the character is complete: it is pushed into the RX FIFO at the edge ending that tick, with the data and flags below. At that same edge the receiver returns to idle, or becomes break wait if BI = 1.

**Break wait.** On a baud tick on which the receiver input is 1, the receiver becomes idle at the edge ending that tick. (So that tick cannot start a frame; a later tick can.)

**Data and flags** of a completed character, from the bit values:
- Data: the W data bit values, data bit 1 in bit 0; bits above W − 1 are 0.
- FE = 1 when the stop bit value is 0.
- BI = 1 when the stop bit value is 0, all W data bit values are 0, and either P = 0 or the parity bit value is 0.
- PE = 1 when P = 1, BI = 0, and the parity bit value differs from the parity bit the LCR table gives for the received data bits.

**Overrun.** If a character completes in a cycle in which the RX FIFO is full at the start of the cycle and no RBR read pops it, the character is lost and LSR.OE is set at the edge ending that cycle. If the RX FIFO is emptied by an FCR write in the same cycle, the character is lost and OE is not set.

## Receive timeout

Let T be the number of baud ticks in one character time, from the **current** LCR: T = 16 × (1 + W + P) + S, with S as in "Transmitter" (16, 24 or 32). The timeout limit is L = RTO × T.

A 12-bit timeout timer (reset 0) changes at every edge as follows:
- it becomes 0 if, in the cycle ending at that edge, the RX FIFO is empty at the start of the cycle, or a completed character is stored into the RX FIFO, or there is an RBR read, or the RX FIFO is emptied by an FCR write;
- otherwise, if the cycle is a baud tick and the timer is below L, it increments by 1;
- otherwise it holds.

The **timeout condition** is true in a cycle when FIFOE = 1, RTO ≠ 0, the RX FIFO is not empty, and the timer is greater than or equal to L.

## Line status register (LSR, 0x14)

| Bit | Name | Meaning |
|---|---|---|
| 0 | DR | RX FIFO not empty. |
| 1 | OE | Overrun error, a sticky flag (reset 0). |
| 2 | PE | PE flag of the RX FIFO head entry (0 when the RX FIFO is empty). |
| 3 | FE | FE flag of the head entry (0 when empty). |
| 4 | BI | BI flag of the head entry (0 when empty). |
| 5 | THRE | TX FIFO empty. |
| 6 | TEMT | TX FIFO empty and transmitter idle. |
| 7 | RXFE | At least one entry in the RX FIFO has PE, FE or BI set. |

OE is set by an overrun (see "Receiver") and cleared at the edge ending an LSR read; if an overrun sets it at the same edge, it is set.

An LSR read also clears the PE, FE and BI flags of the entry that is at the head of the RX FIFO during that cycle, at the edge ending it (if the RX FIFO is not empty). The entry stays in the FIFO with its flags cleared. A character pushed in the same cycle keeps its flags.

## Status register (USR, 0x30)

| Bit | Name | Meaning |
|---|---|---|
| 0 | TXBUSY | The transmitter is sending a frame (not idle). |
| 1 | RXBUSY | The receiver is in the receiving state. |
| 2 | RXBRK | The receiver is in the break wait state. |
| 3 | RXIN | The receiver input (see "Receive input path"). |
| 4 | TOUT | The timeout condition (see "Receive timeout"), whatever IER is. |
| 7:5 | | Read 0. |

## Interrupts

Four interrupt conditions are evaluated in every cycle from the current values:

| Priority | Interrupt | IIR[3:0] | Condition |
|---|---|---|---|
| 1 (highest) | Receiver line status (RLS) | 0110 | ELSI = 1 and (OE = 1 or LSR bits [4:2] are not all 0). |
| 2 | Received data available (RDA) | 0100 | ERBFI = 1 and the RX FIFO level ≥ the trigger level. The trigger level is 1 while FIFOE = 0, and the RXTRIG level while FIFOE = 1. |
| 3 | Character timeout (CTI) | 1100 | ERBFI = 1 and the timeout condition is true. |
| 4 (lowest) | THR empty (THRE) | 0010 | ETBEI = 1 and the THRE flag is 1. |

IIR bits [3:0] show the code of the highest-priority interrupt whose condition is true, or 0001 when none is. IIR bits [5:4] are 0. IIR bits [7:6] are both equal to FIFOE. IRQ is 1 exactly when IIR bit 0 is 0.

Apart from the THRE flag below, interrupts have no state of their own: every condition is evaluated from the current register, flag and FIFO values in every cycle, and an interrupt stops being reported as soon as its condition is false.

**THRE flag** (reset 0). At each edge:
- it becomes 1 if, at that edge, the TX FIFO goes from not empty to empty (the transmitter takes the last entry, or the TX FIFO is emptied by an FCR write), or if the cycle is an IER write with PWDATA[1] = 1 while the TX FIFO is empty;
- otherwise it becomes 0 if the cycle is a THR write (whether or not the TX FIFO stores the value), or an IIR read during which IIR bits [3:0] are 0010;
- otherwise it holds.

## Loopback

While MCR.LOOP = 1, txd_o is held at 1 and the receiver input is the transmitter's own output (see "Receive input path"), so transmitted characters are received by this UART. Break control (LCR.BC) is applied to the looped-back value as it is to the pin. Leaving or entering loopback does not reset the transmitter or the receiver.

## Reset

While PRESETn = 0, all registers hold their reset values: the register map values above, both FIFOs empty, the transmitter and receiver idle, the baud counter 0, both synchronizer flip-flops and the filter output F at 1, the filter counter C at 0, the timeout timer 0, the THRE flag 0 and OE 0. The outputs are then txd_o = 1, IRQ = 0, PREADY = 1, and PRDATA as given by the register reset values for the current PADDR.
