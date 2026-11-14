# gen_uart: 16550-style UART with APB interface

A serial transmitter and receiver in the style of the 16550. It has a 16-entry transmit FIFO and a 16-entry receive FIFO, a 16-bit baud divisor that produces a 16x oversampling tick, 5 to 8 data bits, no / odd / even / stick parity, and 1, 1.5 or 2 stop bits. The receive pin passes through a synchronizer and an optional glitch filter, and each bit is decided by a 3-sample majority vote. Every received character is stored with its own parity error, framing error and break flags. The block also has a receive timeout measured in character times, a programmable RX FIFO trigger level, overrun detection, an interrupt identification register with fixed priorities, a registered interrupt output, and an internal loopback mode. Software controls it through an APB3 slave port.

The file `gen_smoke.v` contains these modules: `gen_uart` (top: APB decode, registers, interrupts), `gen_uart_baud` (baud tick generator), `gen_uart_fifo` (16-entry FIFO), `gen_uart_rxfront` (receive synchronizer and glitch filter), `gen_uart_tx` (transmitter) and `gen_uart_rx` (receiver). Tests use only the top-level ports.

## Conventions

- "Edge" means a rising edge of PCLK. Every register in the block changes only on an edge (or on reset).
- "Before the edge" means the value during the clock cycle that ends at that edge. Every rule of the form "on an edge where X" evaluates X with values before the edge, and its effect is visible after the edge.
- "After the edge" means the value during the clock cycle that starts at that edge.
- The **access cycle** of an APB transfer is a cycle with PSEL = 1 and PENABLE = 1. A transfer's effects (register write, FIFO push or pop, clear-on-read) happen on the edge that ends its access cycle.

## Ports (gen_uart)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: every register takes its reset value as soon as PRESETn is 0, and holds it while PRESETn = 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address (see "APB writes and reads"). |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data, combinational (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1: every transfer completes with no wait states. |
| IRQ | out | 1 | Interrupt request, a register (see "Interrupts"). Reset value 0. |
| rxd_i | in | 1 | Serial receive input. Idle (mark) level is 1. |
| txd_o | out | 1 | Serial transmit output, combinational from registers (see "Transmit output"). Idle level 1; it is 1 during and right after reset. |

## APB writes and reads

**Address decode.** PADDR[31:12] are ignored. PADDR[11:0] is the register offset. An address with PADDR[1:0] != 0 selects no register: reads of it return 0, and transfers to it have no effect and no side effect. Aligned offsets not listed in the register map are unmapped: they read as 0 and writes to them are ignored.

**Writes.** A write happens on the edge that ends an access cycle with PWRITE = 1. The selected register takes the low bits of PWDATA (as many as the register is wide); higher PWDATA bits are ignored. Writes to read-only registers (LSR, FLVL) are ignored. There is no error response (PSLVERR does not exist).

**Reads.** PRDATA is combinational and depends only on PADDR and on the block's registers, in **every** cycle, whatever PSEL, PENABLE and PWRITE are. It shows the register selected by PADDR, zero-extended to 32 bits; reserved bits read 0. Read side effects (RBR pop, IIR acknowledge, LSR clear) happen only in a read transfer: on the edge that ends an access cycle with PWRITE = 0, and they are based on the value PRDATA shows in that access cycle.

**Shared offsets.** Offset 0x00 is RBR for reads and THR for writes. Offset 0x08 is IIR for reads and FCR for writes. THR and FCR are write-only; they cannot be read back.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | RBR | 8 | R | 0x00 | Receive buffer: data bits of the RX FIFO head; a read pops it. |
| 0x00 | THR | 8 | W | n/a | Transmit holding: a write pushes PWDATA[7:0] into the TX FIFO. |
| 0x04 | IER | 3 | RW | 0x0 | Interrupt enable: [0] ERBFI receive data / timeout, [1] ETBEI transmit FIFO empty, [2] ELSI receive line status. |
| 0x08 | IIR | 8 | R | 0xC1 | Interrupt identification. |
| 0x08 | FCR | 8 | W | n/a | FIFO control: [7:6] RX trigger level, [2] TX FIFO clear, [1] RX FIFO clear. |
| 0x0C | LCR | 7 | RW | 0x03 | Line control: [1:0] WLS, [2] STB, [3] PEN, [4] EPS, [5] SP, [6] BC. |
| 0x10 | MCR | 2 | RW | 0x0 | Mode control: [0] LOOP, [1] GFEN. |
| 0x14 | LSR | 8 | R | 0x60 | Line status. A read clears OE. |
| 0x18 | SCR | 8 | RW | 0x00 | Scratch register, no effect on the block. |
| 0x1C | DIV | 16 | RW | 0x0000 | Baud divisor. |
| 0x20 | RTOR | 4 | RW | 0x4 | Receive timeout, in character times; 0 disables the timeout. |
| 0x24 | FLVL | 13 | R | 0x0000 | FIFO levels: [4:0] RX FIFO level (0 to 16), [12:8] TX FIFO level (0 to 16), other bits 0. |

The RX trigger level written through FCR[7:6] is held in a 2-bit register with reset value 00. It cannot be read back.

## Register details

### RBR (0x00, read)

When the RX FIFO is not empty, RBR[7:0] is the data of the head entry (for characters shorter than 8 bits, the bits above the character length are 0). When the RX FIFO is empty, RBR reads 0x00. A read transfer of RBR with the RX FIFO not empty pops the head entry on the edge that ends the access cycle; with the RX FIFO empty it does nothing.

### THR (0x00, write)

A write transfer to offset 0x00 pushes PWDATA[7:0] into the TX FIFO if the TX FIFO level before the edge is less than 16. If the level is 16, the data is dropped, even if the transmitter removes an entry from the TX FIFO on the same edge. Every write transfer to offset 0x00, accepted or dropped, acknowledges the THRE interrupt (see "Interrupts").

### IER (0x04)

Bits [2:0] are stored and read back. Bit 0 (ERBFI) enables the RDA and CTI interrupt sources, bit 1 (ETBEI) the THRE source, bit 2 (ELSI) the RLS source. A disabled source is not shown in IIR and does not drive IRQ. Writing IER with PWDATA[1] = 1 when IER[1] = 0 before the edge and the TX FIFO is empty before the edge sets the THRE pending flag (see "Interrupts").

### IIR (0x08, read)

IIR[7:6] always read 11. IIR[5:4] read 00. IIR[3:0] is the identification code of the highest-priority active interrupt source (see "Interrupts"), or 0001 when no source is active. A read transfer of IIR whose IIR[3:0] in the access cycle is 0010 (THRE) clears the THRE pending flag on the edge that ends the access cycle; a read with any other code has no side effect.

### FCR (0x08, write)

A write transfer to offset 0x08:
- always loads PWDATA[7:6] into the RX trigger level register: 00 = 1 entry, 01 = 4 entries, 10 = 8 entries, 11 = 14 entries;
- with PWDATA[1] = 1, clears the RX FIFO (see "FIFOs");
- with PWDATA[2] = 1, clears the TX FIFO.

PWDATA[0] and PWDATA[5:3] are ignored (the FIFOs are always enabled). Clearing a FIFO does not stop or restart the transmitter or the receiver: a character being sent continues to the end of its stop period, and a character being received continues and is stored when it completes, unless it completes on the clear edge itself (see "Storing the entry"). Clearing the RX FIFO does not change OE.

### LCR (0x0C)

All 7 bits are stored and read back; bit 7 reads 0.

| Bits | Name | Meaning |
|---|---|---|
| [1:0] | WLS | Data bits per character: 00 = 5, 01 = 6, 10 = 7, 11 = 8. |
| 2 | STB | 0: one stop bit. 1: two stop bits, except 1.5 stop bits when WLS = 00. |
| 3 | PEN | 1: a parity bit follows the data bits. |
| 4 | EPS | Parity select when SP = 0: 1 = even, 0 = odd. |
| 5 | SP | Stick parity (with PEN = 1): the parity bit is the constant NOT EPS (EPS = 1 gives 0, EPS = 0 gives 1). |
| 6 | BC | Break control: forces the serial transmit signal to 0 (see "Transmit output"). |

With PEN = 1 and SP = 0, the parity bit is the XOR of the data bits for even parity (EPS = 1) and NOT of that XOR for odd parity (EPS = 0). Only the WLS data bits of the character take part. With PEN = 0, EPS and SP have no effect.

The transmitter captures WLS, STB, PEN, EPS and SP when it loads a character (see "Transmitter"). The receiver captures WLS, PEN, EPS and SP when it detects a start bit (see "Receiver"); it does not use STB. BC and the receive timeout use the live LCR value.

### MCR (0x10)

Bits [1:0] stored and read back. Bit 0 LOOP enables internal loopback. Bit 1 GFEN selects the glitch-filtered input for the receiver (see "Receive input path").

### LSR (0x14, read only)

| Bit | Name | Value |
|---|---|---|
| 0 | DR | 1 when the RX FIFO is not empty. |
| 1 | OE | Overrun flag (see "Overrun"). |
| 2 | PE | Parity error flag of the RX FIFO head entry; 0 when the RX FIFO is empty. |
| 3 | FE | Framing error flag of the RX FIFO head entry; 0 when empty. |
| 4 | BI | Break flag of the RX FIFO head entry; 0 when empty. |
| 5 | THRE | 1 when the TX FIFO is empty. |
| 6 | TEMT | 1 when the TX FIFO is empty and the transmitter is idle. |
| 7 | RXFE | 1 when at least one entry in the RX FIFO has at least one of its PE, FE, BI flags set. |

Only OE is a stored status bit; all other LSR bits are live views of the FIFOs and transmitter. A read transfer of LSR clears OE on the edge that ends the access cycle (the read itself returns the value before clearing). Reading LSR does not change any other bit and does not pop the RX FIFO.

### SCR (0x18)

8-bit read/write register with no effect on the block.

### DIV (0x1C)

16-bit read/write baud divisor (see "Baud generator"). Reset value 0, which stops the baud generator: the block sends and receives nothing until DIV is written with a nonzero value.

### RTOR (0x20)

4-bit read/write receive timeout length, in character times (see "Receive timeout"). Reset value 4. 0 disables the timeout.

### FLVL (0x24, read only)

FLVL[4:0] is the number of entries in the RX FIFO, FLVL[12:8] the number of entries in the TX FIFO. Each ranges from 0 to 16.

## Baud generator

The baud generator has a 16-bit down-counter, reset value 0. On every edge:
- if DIV = 0, the counter becomes 0;
- otherwise, if the counter is 0, it loads DIV − 1;
- otherwise it decrements by 1.

A **tick edge** is an edge at which DIV != 0 and the counter is 0 (both before the edge). With DIV = 1 every edge is a tick edge; with DIV = N, tick edges are N edges apart. A write to DIV does not change the counter: a new nonzero value takes effect when the counter next reloads. A write of 0 stops tick edges starting with the edge after the write. The transmitter and receiver advance only on tick edges. One bit time is 16 tick edges.

## FIFOs

Both FIFOs hold 16 entries and keep the order of entries. The level is the number of entries (0 to 16). TX entries are 8 data bits; RX entries are 8 data bits plus PE, FE and BI flags. The "head" is the oldest entry.

On each edge:
- a **clear** (FCR write with the clear bit for that FIFO) empties the FIFO; it overrides any push or pop on the same edge, and anything pushed on that edge is lost;
- otherwise a push adds one entry at the tail and a pop removes the head; a push and a pop on the same edge both happen, and the level is unchanged.

Push and pop rules for each FIFO are in the sections that use them (THR, RBR, Transmitter, Receiver).

## Transmitter

The transmitter is either **idle** (reset state) or **busy** sending a character. It holds a transmit line register (reset 1) that changes only on tick edges.

**Loading a character.** On a tick edge at which the TX FIFO is not empty and the transmitter is either idle, or busy and at the last tick edge of its stop period (below), the transmitter **loads**: it pops the TX FIFO head, captures WLS, STB, PEN, EPS, SP from LCR, computes the parity bit from the popped data (using only the WLS data bits) and these captured settings, sets its line register to 0 (start bit), and is busy. If the TX FIFO is cleared on the same edge, the load still takes the head entry, and the FIFO is empty after the edge.

**Frame.** After the load edge, the line register holds these values in order; each new value is set on a tick edge, and a duration of n tick edges means the next value is set on the n-th tick edge after the one that set this value:
1. Start bit: 0, set on the load edge, for 16 tick edges.
2. Data bits, least significant bit first, the number given by the captured WLS: each lasts 16 tick edges.
3. Parity bit, only if the captured PEN = 1: 16 tick edges.
4. Stop period, line register 1: 16 tick edges with STB = 0; 32 with STB = 1 and WLS != 00; 24 with STB = 1 and WLS = 00.

The last tick edge of the stop period is the 16th, 24th or 32nd tick edge after the stop period began. On that edge, if the TX FIFO is not empty, the next character loads (so its start bit follows the stop period with no gap); otherwise the transmitter becomes idle and the line register stays 1. While idle, the line register is 1 and a character loads at the first tick edge at which the TX FIFO is not empty. A THR write and a tick edge on the same edge do not load that written character on that edge (the FIFO was empty before the edge).

Changes to LCR (other than BC) during a character affect only later characters. DIV changes take effect as described in "Baud generator".

## Transmit output

Let **Tser** = (transmit line register) AND NOT LCR.BC. Then:
- with MCR.LOOP = 0, `txd_o` = Tser;
- with MCR.LOOP = 1, `txd_o` = 1.

`txd_o` is combinational: an LCR or MCR write changes it right after the edge that performs the write. BC does not stop or delay the transmitter; it only forces Tser to 0 while it is 1.

## Receive input path

**Synchronizer.** `rxd_i` passes through two flip-flops (both reset to 1). The synchronized line **S** after edge t + 1 equals the value `rxd_i` had at edge t.

**Glitch filter.** The filter has an output **F** (reset 1) and a 2-bit count (reset 0). On every edge, regardless of MCR:
- if S = F, the count becomes 0;
- otherwise, if the count is 3, F takes the value of S and the count becomes 0;
- otherwise the count increments.

So F changes on the 4th consecutive edge at which S differs from F.

**Receiver input.** The receiver reads the combinational signal **R**:
- with MCR.LOOP = 1, R = Tser (the transmitter's signal, with no synchronizer and no filter; `rxd_i` is ignored);
- with MCR.LOOP = 0 and MCR.GFEN = 1, R = F;
- with MCR.LOOP = 0 and MCR.GFEN = 0, R = S.

The synchronizer and the filter run all the time, whichever input is selected.

## Receiver

The receiver is in one of three conditions: **idle** (reset state), **receiving** a character, or **waiting for mark** after a break. It changes only on tick edges and reads R as it is before each tick edge.

**Start.** On a tick edge where the receiver is idle and R = 0, it starts a character: this tick edge is tick 0 of the start bit, and the receiver captures WLS, PEN, EPS and SP from LCR (values before this edge). The following tick edges are ticks 1 to 15 of the start bit, then ticks 0 to 15 of each data bit, then of the parity bit (if the captured PEN = 1), then of the first stop bit.

**Bit decision.** In each bit, R is sampled at ticks 7, 8 and 9; at tick 9 the bit's value is the majority of the three samples.
- Start bit: if its value is 1, this is a false start: the receiver becomes idle at tick 9 and can detect a new start from the next tick edge on.
- Data bits (least significant first, as many as the captured WLS) and the parity bit are stored.
- First stop bit: at its tick 9 the character **completes** (see below). The receiver checks only one stop bit, whatever STB is.

**Character completion.** At tick 9 of the first stop bit, the receiver produces an entry:
- data: the received data bits, bits above the character length 0;
- PE = 1 when the captured PEN = 1 and the received parity bit differs from the parity bit computed from the received data bits with the captured EPS and SP (same rule as the transmitter); PE = 0 when PEN = 0;
- FE = 1 when the stop bit's value is 0;
- BI = 1 when every data bit is 0, the parity bit is 0 (or PEN = 0), and the stop bit is 0.

If BI = 0, the receiver becomes idle on the same tick edge, so it can detect a start bit from the next tick edge (tick 10 of the stop bit) on. If BI = 1, it enters waiting for mark: on each later tick edge with R = 1 it becomes idle (a start can then be detected from the following tick edge).

**Storing the entry.** On the completion edge:
- if the RX FIFO is being cleared on that edge, the entry is discarded (no overrun);
- otherwise, if the RX FIFO level is below 16, or an RBR read pops the RX FIFO on the same edge, the entry is pushed;
- otherwise the entry is lost and an overrun occurs.

## Overrun

OE (LSR bit 1, reset 0) sets on an edge where an overrun occurs (see "Storing the entry") and clears on an edge that ends a read transfer of LSR. When both happen on the same edge, OE is 1 after the edge. The RX FIFO contents are not changed by an overrun.

## Receive timeout

A 12-bit timeout counter (reset 0) and a threshold:

- threshold = RTOR × (ticks per character), where ticks per character = 16 × (1 + data bits + PEN) + stop ticks, data bits = 5 + WLS, and stop ticks = 16 with STB = 0, 32 with STB = 1 and WLS != 00, 24 with STB = 1 and WLS = 00. It uses the live RTOR and LCR values.

On every edge:
- if the RX FIFO is empty before the edge, or the RX FIFO is pushed, popped or cleared on that edge, the counter becomes 0;
- otherwise, on a tick edge with the counter below the threshold, the counter increments by 1;
- otherwise it holds.

The **timeout condition** is: RTOR != 0, the RX FIFO is not empty, and the counter is greater than or equal to the threshold. An entry lost to overrun is not a push.

## Interrupts

There are four interrupt sources. Each is a combinational condition on current register values:

| Priority | Source | IIR[3:0] | Active when |
|---|---|---|---|
| 1 (highest) | RLS, receive line status | 0110 | IER[2] = 1 and (OE = 1 or the RX FIFO head has PE, FE or BI set) |
| 2 | RDA, receive data available | 0100 | IER[0] = 1 and RX FIFO level ≥ the trigger level (1, 4, 8 or 14) |
| 3 | CTI, character timeout | 1100 | IER[0] = 1 and the timeout condition holds |
| 4 (lowest) | THRE, transmit FIFO empty | 0010 | IER[1] = 1 and the THRE pending flag is 1 |

IIR[3:0] shows the code of the highest-priority active source, or 0001 when none is active. The head-entry flags in the RLS condition are those shown in LSR[4:2]; they change only when the RX FIFO head changes (a push into an empty FIFO, a pop, or a clear). Reading IIR has no effect on RLS, RDA or CTI.

**THRE pending flag** (reset 0). On each edge:
- it sets if the TX FIFO is not empty before the edge and empty after it (the transmitter loads the last entry, or the TX FIFO is cleared), or if IER is written with PWDATA[1] = 1 while IER[1] = 0 and the TX FIFO is empty (both before the edge);
- otherwise it clears on a write transfer to THR, or a read transfer of IIR that returns IIR[3:0] = 0010;
- otherwise it holds.
Setting wins over clearing. The flag sets and clears whatever IER[1] is; IER[1] only gates it into IIR and IRQ.

**IRQ** is a register (reset 0). On every edge it takes the value 1 if any of the four sources is active before the edge, else 0. So IRQ follows IIR[0] inverted, one cycle late.

## Reset

While PRESETn = 0: all registers take the reset values in the register map; the trigger level is 00; both FIFOs are empty; the transmitter is idle with its line register at 1; the receiver is idle; the baud counter, the timeout counter and the glitch filter count are 0; the synchronizer flip-flops and F are 1; OE, the THRE pending flag and IRQ are 0. So after reset LSR = 0x60, IIR = 0xC1, FLVL = 0, `txd_o` = 1 and IRQ = 0.
