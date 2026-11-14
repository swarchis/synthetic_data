# gen_uart: 16550-style UART with FIFOs and APB interface

A UART in the style of the 16550, with a 32-bit APB3 slave port. It has a 16-bit baud divisor with 16x oversampling; 5 to 8 data bits; no, even, odd or stick parity; 1 or 2 stop bits; 16-entry transmit and receive FIFOs that can be switched to single holding registers (non-FIFO mode); a two-flop synchronizer, an optional glitch filter and majority-vote sampling on the receive pin; parity, framing and break flags stored with every received character; overrun detection; a receiver timeout measured in character times; a programmable receive trigger level; a prioritized interrupt identification register; break generation; and an internal loopback.

The file `gen_r1_fable.v` contains these modules: `gen_uart` (top: APB registers, line status, timeout, interrupts), `gen_uart_baud` (baud tick generator), `gen_uart_fifo` (FIFO, used twice), `gen_uart_tx` (transmitter), `gen_uart_rxin` (receive pin synchronizer and glitch filter) and `gen_uart_rx` (receiver). Tests use only the top-level ports.

## Ports (gen_uart)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Everything happens on its rising edges. |
| PRESETn | in | 1 | Reset, active low, **asynchronous** (see "Reset"). |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [11:2] are decoded; bits [31:12] and [1:0] are ignored. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data, combinational (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| rxd_i | in | 1 | Serial input (idle high). |
| txd_o | out | 1 | Serial output (idle high). |
| IRQ | out | 1 | Interrupt request, active high, registered (see "Interrupts"). |

## Conventions

- An **edge** is a rising edge of PCLK with PRESETn = 1. Every register in the block changes only at edges (or by reset).
- Every condition in a rule is evaluated with the values that registers and inputs have **before** the edge (the values in the clock cycle that the edge ends), unless the rule says otherwise. "At edge x, A becomes v" means A has the value v in the cycle after x.
- Edges are counted: "edge x + 3" is the third edge after edge x.
- A rule that says a register is "set", "cleared" or "takes" a value describes its only ways of changing; in every other case it holds.

## APB writes and reads

- An **access edge** is an edge with PSEL = 1 and PENABLE = 1. It is a **write access** if PWRITE = 1 and a **read access** if PWRITE = 0. PREADY is always 1, so every access takes one access cycle. The register is selected by PADDR[11:2] (so, for example, addresses 0x1004 and 0x0007 both select IER).
- **Writes.** At a write access the selected register takes the low bits of PWDATA, as many as its width in the register map (IER takes PWDATA[2:0], LCR PWDATA[6:0], MCR PWDATA[3:0], SCR PWDATA[7:0], DIV PWDATA[15:0]; THR and FCR use PWDATA[7:0]); all other PWDATA bits are ignored. Writes to read-only registers (LSR, FLR, ISR), to reserved bits and to unmapped addresses do nothing. A write to offset 0x00 goes to THR and a write to offset 0x08 goes to FCR. There is no error response.
- **Read data.** PRDATA is combinational. In every cycle with PSEL = 1 and PWRITE = 0 (setup cycle and access cycle alike, whatever PENABLE is) it shows the current read value of the register selected by PADDR[11:2], zero-extended to 32 bits. In every other cycle (PSEL = 0, or PWRITE = 1) PRDATA is 0. Unmapped addresses read 0. Reserved bits read 0. A read of offset 0x00 shows RBR and a read of offset 0x08 shows IIR; THR and FCR cannot be read back.
- **Read side effects** happen only at a read access edge (not in the setup cycle): RBR pops the receive FIFO, LSR clears its four error bits, and IIR may clear the transmitter-empty interrupt request. The details are in the sections below. The value on PRDATA during the access cycle is the value from before those side effects.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | RBR | 11 | R (read pops) | 0x000 | Oldest receive FIFO entry: [7:0] data, [8] PE, [9] FE, [10] BI flags of that character. 0 when the receive FIFO is empty. |
| 0x00 | THR | 8 | W | - | Pushes PWDATA[7:0] into the transmit FIFO. |
| 0x04 | IER | 3 | RW | 0x0 | Interrupt enables: [0] ERBFI, [1] ETBEI, [2] ELSI. |
| 0x08 | IIR | 8 | R (side effect) | 0x01 | Interrupt identification. |
| 0x08 | FCR | 8 | W | FIFOEN = 0, RXTRIG = 0 | FIFO control. |
| 0x0C | LCR | 7 | RW | 0x03 | Line control (frame format and break). |
| 0x10 | MCR | 4 | RW | 0xC | Mode control (loopback, glitch filter, timeout length). |
| 0x14 | LSR | 8 | R (read clears bits 4:1) | 0x60 | Line status. |
| 0x18 | FLR | 16 | R | 0x0000 | FIFO levels. |
| 0x1C | SCR | 8 | RW | 0x00 | Scratch register: stores PWDATA[7:0], no other function. |
| 0x20 | DIV | 16 | RW | 0x0000 | Baud divisor: stores PWDATA[15:0]. Writing it also restarts the baud ticks. |
| 0x24 | ISR | 4 | R | 0x0 | Raw interrupt status (before the IER enables). |

All other offsets (0x28 to 0xFFC) are unmapped.

**IER** (0x04)

| Bit | Name | Meaning |
|---|---|---|
| 0 | ERBFI | Enables the received-data-available and the character-timeout interrupts. |
| 1 | ETBEI | Enables the transmitter-empty interrupt. |
| 2 | ELSI | Enables the receiver-line-status interrupt. |

**LCR** (0x0C)

| Bit | Name | Meaning |
|---|---|---|
| 1:0 | WLS | Data bits per character: 5 + WLS (0 = 5 bits ... 3 = 8 bits). |
| 2 | STB | Stop bits sent by the transmitter: 0 = one, 1 = two (for every word length). |
| 3 | PEN | 1 = a parity bit follows the data bits. |
| 4 | EPS | Parity select (used when PEN = 1; its meaning depends on SP). |
| 5 | SP | Stick parity (used when PEN = 1). |
| 6 | BRK | 1 = break: the serial output is forced to 0 (see "Transmitter"). |

The parity bit of a character with data bits d (only the 5 + WLS bits that are sent or received) is:

| SP | EPS | Parity bit |
|---|---|---|
| 0 | 0 | odd parity: NOT (XOR of the data bits) |
| 0 | 1 | even parity: XOR of the data bits |
| 1 | 0 | always 1 |
| 1 | 1 | always 0 |

**MCR** (0x10)

| Bit | Name | Meaning |
|---|---|---|
| 0 | LOOP | 1 = internal loopback (see "Receive input"). |
| 1 | GFEN | 1 = the receiver uses the glitch-filtered pin value. |
| 3:2 | RTOC | Receiver timeout length: RTOC + 1 character times. |

**FCR** (0x08, write only)

| Bit | Name | Meaning |
|---|---|---|
| 0 | FIFOEN | 1 = FIFO mode (16-entry FIFOs), 0 = non-FIFO mode (each FIFO holds one entry). |
| 1 | RXCLR | Written as 1 (with bit 0 = 1): clears the receive FIFO at this write. Not stored. |
| 2 | TXCLR | Written as 1 (with bit 0 = 1): clears the transmit FIFO at this write. Not stored. |
| 5:3 | - | Ignored. |
| 7:6 | RXTRIG | Receive trigger level: 0 = 1 entry, 1 = 4, 2 = 8, 3 = 14. |

At a write access to FCR:
1. FIFOEN takes PWDATA[0]. If PWDATA[0] differs from the old FIFOEN, **both FIFOs are cleared** at this edge.
2. If PWDATA[0] = 1: RXTRIG takes PWDATA[7:6]; the receive FIFO is cleared at this edge if PWDATA[1] = 1; the transmit FIFO is cleared at this edge if PWDATA[2] = 1.
3. If PWDATA[0] = 0: PWDATA[7:1] have no effect (rule 1 still applies). In particular RXCLR and TXCLR written with bit 0 = 0 do not clear anything by themselves.

**LSR** (0x14, read only)

| Bit | Name | Value |
|---|---|---|
| 0 | DR | 1 when the receive FIFO level is not 0. |
| 1 | OE | Overrun error (latched, see "Line status"). |
| 2 | PE | Parity error (latched). |
| 3 | FE | Framing error (latched). |
| 4 | BI | Break indication (latched). |
| 5 | THRE | 1 when the transmit FIFO level is 0. |
| 6 | TEMT | 1 when the transmit FIFO level is 0 and the transmitter is idle. |
| 7 | RXFE | 1 when FIFOEN = 1 and at least one entry currently in the receive FIFO has its PE, FE or BI flag set. Always 0 in non-FIFO mode. |

**FLR** (0x18, read only): [4:0] receive FIFO level (0 to 16), [6:5] 0, [7] receive FIFO full, [12:8] transmit FIFO level (0 to 16), [14:13] 0, [15] transmit FIFO full. "Full" means level = 16 in FIFO mode and level = 1 in non-FIFO mode.

**IIR** (0x08, read only) and **ISR** (0x24, read only) are described under "Interrupts".

## Reset

While PRESETn = 0 every register holds its reset value; reset takes effect immediately when PRESETn falls, without a clock. Rising clock edges with PRESETn = 0 do nothing (no APB access, no side effect). The first rising clock edge with PRESETn = 1 is a normal edge.

Reset state: the registers as in the table above; both FIFOs empty; no baud ticks scheduled; transmitter idle with serial level 1; receiver idle; the receive input history all 1 (see "Receive input"); OE, PE, FE, BI = 0; timeout counter and timeout flag 0; transmitter-empty interrupt request 0; IRQ = 0. So after reset `txd_o` = 1 and `IRQ` = 0. PRDATA stays combinational during reset and shows the reset values.

## Baud ticks

All serial timing is counted in **baud ticks**. One bit lasts 16 ticks. Whether an edge is a tick is decided by the last write to DIV:

- Let f be the latest edge **before** edge x at which DIV was written (a write access to offset 0x20) since the last reset, and N the 16-bit value written there. Edge x is a **tick edge** if and only if N is not 0 and x - f is a multiple of N (x = f + N, f + 2N, ...).
- If DIV has not been written since reset, there are no tick edges.

So every write to DIV restarts the tick sequence from the write edge, even when the value does not change. With N = 1 every edge after the write is a tick edge; with N = 0 there are none. Because f must lie before x, a tick that falls on the same edge as a new DIV write still happens.

The transmitter and the receiver change state only at tick edges; between ticks (and for as long as there are none) they hold their state. The timeout counter counts tick edges.

## FIFOs

There is a transmit FIFO (8-bit entries) and a receive FIFO (11-bit entries: data and the three flags). Both follow the same rules. Each has a level L (number of stored entries, reset 0) and a capacity C: C = 16 when FIFOEN = 1 and C = 1 when FIFOEN = 0. Entries leave in the order in which they were stored.

At every edge a FIFO may get a clear, a pop request and a push request, in any combination:

- **Clear** (from an FCR write): L becomes 0. A push request at the same edge is discarded with no other effect, and a pop request at the same edge removes nothing.

When there is no clear at that edge:

- A **pop** request removes the oldest entry if L > 0, and does nothing if L = 0.
- A **push** request
  - stores the new entry behind the existing ones if L < C, **or** if a pop removes an entry at the same edge (the pop makes room);
  - else (the FIFO is full and nothing is popped at this edge): in FIFO mode the new entry is **discarded**; in non-FIFO mode the new entry **replaces** the stored one (L stays 1).

The new level is L, plus 1 if an entry was stored, minus 1 if an entry was removed.

- Transmit FIFO: the push request is a write access to THR (entry = PWDATA[7:0]); the pop request is a transmitter load (see "Transmitter").
- Receive FIFO: the push request is the completion of a received character (see "Receiver"); the pop request is a read access to RBR. RBR shows the oldest entry, or 0 when L = 0. A read access to RBR while L = 0 changes nothing.

## Transmitter

The transmitter is **idle** or **sending a frame**. It drives a serial level TXS (reset 1) that changes only at tick edges.

**Load.** At a tick edge x the transmitter loads a character if the transmit FIFO level is not 0 and either the transmitter is idle or x is the tick edge that ends the frame being sent. A load does three things at x: it takes the oldest entry of the transmit FIFO (this is the FIFO's pop request); it captures WLS, STB, PEN, EPS and SP from LCR; and it starts a frame. If the transmit FIFO is cleared at the same edge as a load, the load still takes and sends the character that was the oldest entry.

**Frame.** Let x0 be the load edge, n = 5 + WLS, P = PEN and T = STB (captured values), and number the tick edges after x0 as tick 1, tick 2, and so on. TXS becomes

- 0 at x0 (start bit);
- bit i of the loaded character at tick 16(i + 1), for i = 0 to n - 1 (least significant bit first; bits n and above of the character are not used);
- the parity bit at tick 16(n + 1), if P = 1, computed from the captured EPS and SP and the n data bits (table under LCR);
- 1 at tick 16(n + 1 + P) (stop bits).

The frame **ends** at tick 16(n + 2 + P + T). At that tick edge the transmitter loads the next character if the transmit FIFO level is not 0 (its start bit begins at this edge), and otherwise becomes idle with TXS = 1. Changes of LCR during a frame do not affect that frame.

**Outputs.** With BRK = LCR[6] and LOOP = MCR[0], combinationally:

- the **transmit line** TXL = 0 if BRK = 1, else TXS;
- `txd_o` = 1 if LOOP = 1, else TXL.

BRK only forces the line: the transmitter keeps loading and sending frames and the FIFO keeps draining while BRK = 1.

LSR.THRE = (transmit FIFO level is 0). LSR.TEMT = THRE and the transmitter is idle. The transmitter is not idle from the load edge (in the cycle after it) until the tick edge that ends a frame without loading another.

## Receive input

`rxd_i` is sampled at every edge. Write rxd(x) for its value at edge x.

- **Synchronized value U.** U(x), the synchronized value available to rules evaluated at edge x, is rxd(x - 2): the pin value two edges earlier. For the first two edges after reset, U is 1.
- **Filtered value F.** F(x) = v if U(x - 4), U(x - 3) and U(x - 2) are all equal to v; otherwise F(x) = F(x - 1). The filter always runs, whatever GFEN is. After reset F is 1, and U counts as 1 for every edge before the reset ended.
- **Receiver input R.** R(x) = TXL if LOOP = 1; else F(x) if GFEN = 1; else U(x). LOOP, GFEN and TXL are the values before edge x. In loopback the receiver sees the transmit line (including a break forced by BRK) with no synchronizer or filter delay, `rxd_i` has no effect on the receiver, and the synchronizer and filter keep following `rxd_i`.

## Receiver

The receiver acts only at tick edges, on the value R at that tick edge. It is **idle**, **receiving a frame**, or **waiting for mark**. After reset it is idle.

**Start.** A tick edge x0 at which the receiver is idle and R = 0 is a **start tick**: the receiver begins a frame and captures WLS, PEN, EPS and SP from LCR (STB is not used by the receiver). Let n = 5 + WLS and P = PEN (captured), and number the tick edges after x0 as tick 1, tick 2, and so on.

**Bit cells.** The frame consists of bit cells j = 0, 1, 2, ...: cell 0 is the start bit, cells 1 to n are the data bits, cell n + 1 is the parity bit if P = 1, and the next cell (n + 1 + P) is the stop bit. The **value** of cell j is the majority of the three values of R at ticks 16j + 7, 16j + 8 and 16j + 9. It is decided at tick 16j + 9. R is not looked at on any other tick of a frame.

- **Start bit.** If cell 0 has the value 1, the frame is abandoned at tick 9: the receiver is idle again from that edge (so tick 10 can be a new start tick) and nothing is stored.
- **Data.** Bit i of the received character is the value of cell i + 1. Bits n to 7 of the character are 0.
- **Completion.** At the tick that decides the stop cell, tick 16(n + 1 + P) + 9, the character is complete: at that edge it is offered to the receive FIFO (push request) together with its three flags:
  - PE = 1 if P = 1 and the value of the parity cell differs from the parity bit computed from the captured EPS and SP and the received data bits (table under LCR);
  - FE = 1 if the stop cell has the value 0;
  - BI = 1 if FE = 1, all data bits are 0 and (when P = 1) the parity cell has the value 0.
- **After the stop cell.** If the stop cell has the value 1, the receiver is idle from the completion edge on, so the next tick can already be a start tick. If it has the value 0, the receiver waits for mark: it stays in that state until a tick edge at which R = 1, becomes idle at that edge, and can start a new frame at any later tick. A second stop bit is not checked.

Changes of LCR during a frame do not affect that frame.

## Line status

What happens to a completed character follows the FIFO rules above:

- it is **stored** as a new entry if the receive FIFO has room or an RBR read pops an entry at the same edge;
- otherwise it is an **overrun**: in FIFO mode the character is lost and the FIFO is unchanged; in non-FIFO mode the character replaces the stored one (the old character is lost);
- if the receive FIFO is cleared at the same edge, the character is lost without an overrun.

LSR bits OE, PE, FE and BI are latches (reset 0):

- **OE** is set at an edge where an overrun happens.
- **PE**, **FE**, **BI** are set when a character whose corresponding flag is 1 **becomes the oldest entry** of the receive FIFO. That happens at an edge where
  - the character is stored into a receive FIFO whose level was 0, or whose level was 1 with that one entry popped at the same edge; or
  - the character replaces the stored one (non-FIFO overrun); or
  - an RBR read pops the oldest entry while the level was 2 or more: the entry behind it becomes the oldest.
- A read access to LSR clears all four at that edge. A bit whose set condition occurs at the same edge ends up 1.
- Nothing else clears them: not an RBR read, not clearing the FIFO.

The flags stored with a character stay with it in the FIFO and are shown in RBR[10:8] whatever has happened to the LSR latches.

## Receiver timeout

A timeout counter CT (reset 0) counts baud ticks while the receive FIFO holds unread data in FIFO mode. With WLS, PEN, STB and RTOC taken from LCR and MCR as they are before each edge:

LIMIT = 16 x (RTOC + 1) x (7 + WLS + PEN + STB)

(the number of ticks in RTOC + 1 characters of start bit, data bits, parity bit and stop bits). At every edge:

- CT becomes 0 if any of these holds: FIFOEN = 0; the receive FIFO level is 0; a character is stored into the receive FIFO at this edge; an RBR read pops an entry at this edge; the receive FIFO is cleared at this edge.
- Otherwise CT increments by 1 if the edge is a tick edge and CT < LIMIT.

The **timeout flag** (reset 0), at every edge:

- is cleared if an RBR read pops an entry at this edge or the receive FIFO is cleared at this edge;
- otherwise is set if CT >= LIMIT;
- otherwise holds. In particular a newly stored character restarts CT but does not clear the flag.

## Interrupts

There are four sources. Their **raw** conditions are readable in ISR; IIR and IRQ use the conditions gated by IER.

| Priority | IIR[3:0] | ISR bit | Source | Raw condition | Enable |
|---|---|---|---|---|---|
| 1 (highest) | 0110 | 0 | Receiver line status | OE or PE or FE or BI is 1 | ELSI |
| 2 | 0100 | 1 | Received data available | FIFO mode: receive FIFO level >= trigger level (RXTRIG). Non-FIFO mode: receive FIFO level = 1 | ERBFI |
| 3 | 1100 | 2 | Character timeout | the timeout flag is 1 | ERBFI |
| 4 (lowest) | 0010 | 3 | Transmitter empty | the transmitter-empty request (below) is 1 | ETBEI |

A source is **pending** when its raw condition and its enable bit are both 1.

- **ISR** = the four raw conditions in bits 3:0. Reading it has no side effect.
- **IIR**: bits [3:0] are the code of the highest-priority pending source, or 0001 when none is pending. Bits [5:4] are 0. Bits [7:6] are both equal to FIFOEN.
- **IRQ** is a register (reset 0). At every edge it takes 1 if at least one source is pending, else 0. So IRQ shows the pending state one clock later than IIR and ISR do.

**Transmitter-empty request** (reset 0). At every edge:

- it is set if the transmit FIFO level goes from non-zero to 0 at this edge (the last entry is loaded by the transmitter, or the FIFO is cleared while not empty); it is also set by a write access to IER with PWDATA[1] = 1 while ETBEI is 0 and the transmit FIFO level is 0;
- otherwise it is cleared by a write access to THR (whether or not the character is stored), and by a read access to IIR in which IIR[3:0] reads 0010;
- otherwise it holds. A read of IIR that returns any other code does not clear it.

The other three raw conditions follow only from the rules in their own sections: the line-status condition is the OR of the four LSR latches, the received-data condition is a level comparison with no memory, and the timeout condition is the timeout flag. Reading IIR never changes them.
