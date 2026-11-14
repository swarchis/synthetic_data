# gen_uart: 16550-style UART with FIFOs and an APB interface

A UART in the style of a 16550 with a 32-bit APB3 slave port. It has a 16-bit baud divisor with 16x oversampling; 5 to 8 data bits; no, even, odd or stick parity; 1 or 2 stop bits; transmit and receive FIFOs of 16 entries (single holding registers while the FIFOs are disabled); a two-flop synchronizer and a programmable glitch filter on the receive pin; majority-vote bit sampling; parity, framing and break flags stored with every received character; overrun detection; a programmable receive trigger level; a character timeout; an interrupt identification register with fixed priorities; break control; and an internal loopback. Pins: `rxd_i`, `txd_o`, `IRQ`.

The block follows the 16550 only in style. It has no divisor latch access bit and no modem signals, FCR is a readable register at its own offset, there are extra registers, and several details differ. Only this document defines its behavior.

The file `gen_r1_fable.v` contains: `gen_uart` (top: APB decode, configuration registers, read mux), `gen_uart_baud` (baud tick generator), `gen_uart_fifo` (FIFO, used twice), `gen_uart_tx` (transmitter), `gen_uart_rxfilt` (synchronizer, loopback mux, glitch filter), `gen_uart_rx` (receiver), `gen_uart_rxstat` (line status and timeout) and `gen_uart_intr` (interrupts). Tests use only the top-level ports.

## Ports (gen_uart)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Everything is clocked on its rising edge. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: every register takes its reset value as soon as PRESETn falls and holds it while PRESETn = 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [11:2] are decoded. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt request, active high (see "Interrupts"). |
| rxd_i | in | 1 | Serial input (idle high). |
| txd_o | out | 1 | Serial output (idle high). |

## Timing conventions

- "Edge" means a rising edge of PCLK. A *cycle* is the time between two consecutive edges.
- A condition "at an edge" is evaluated with the values that registers and inputs have in the cycle that ends at that edge (the values just before the edge). A register that "becomes" or "takes" a value at an edge shows the new value from the cycle that starts at that edge.
- Signals described as *combinational* follow their sources within the same cycle.
- Where numbered rules are given for a register, they are tried in order at every edge and the first rule whose condition holds applies.
- "The k-th tick edge after edge T" does not count T itself.

## APB writes and reads

- **Address decoding.** PADDR[11:2] selects the register. PADDR[31:12] and PADDR[1:0] are ignored, so an offset in the register map is PADDR[11:0] with bits [1:0] taken as 0.
- **Write.** A write happens at an edge with PSEL = 1, PENABLE = 1 and PWRITE = 1 (the edge that ends the access cycle), using PADDR and PWDATA of that cycle. Register fields take the PWDATA bits at their bit positions; all other PWDATA bits are ignored.
- **Read.** A read happens at an edge with PSEL = 1, PENABLE = 1 and PWRITE = 0. Only reads of RBR, IIR and LSR have side effects; the side effects happen at that edge.
- **PRDATA** is combinational. In every cycle with PSEL = 1 and PWRITE = 0 (whatever PENABLE is) it shows the read value of the register selected by PADDR[11:2], built from the current register values. In every other cycle it is 0. So during the access cycle of a read, PRDATA shows the value before the side effects of that read.
- Offsets not listed in the register map read as 0 and ignore writes. Reserved bits read as 0 and ignore writes. Writes to the read-only registers IIR, LSR and FSR do nothing (in particular a write to LSR clears nothing).
- With PSEL = 0 the other APB inputs are ignored. PREADY is always 1; there is no error response.

## Register map

| Offset | Name | Access | Reset value | Meaning |
|---|---|---|---|---|
| 0x00 | RBR | R | 0x0000_0000 | Receive buffer: head entry of the RX FIFO; a read pops it. |
| 0x00 | THR | W | - | Transmit holding: a write pushes PWDATA[7:0] into the TX FIFO. Not readable: a read at 0x00 returns RBR. |
| 0x04 | IER | RW | 0x0000_0000 | Interrupt enables (3 bits). |
| 0x08 | IIR | R | 0x0000_0001 | Interrupt identification. |
| 0x0C | LCR | RW | 0x0000_0000 | Line control (7 bits): frame format and break control. |
| 0x10 | MCR | RW | 0x0000_0000 | Mode control: loopback (1 bit, at bit 4). |
| 0x14 | LSR | R | 0x0000_0060 | Line status. A read clears bits 4:1. |
| 0x1C | SCR | RW | 0x0000_0000 | Scratch (8 bits); no effect on the block. |
| 0x20 | DIV | RW | 0x0000_0000 | Baud divisor (16 bits). |
| 0x24 | GFR | RW | 0x0000_0000 | Glitch filter width (4 bits). |
| 0x28 | FSR | R | 0x0001_0000 | FIFO levels and status. |
| 0x2C | FCR | RW | 0x0000_0000 | FIFO control: FIFO enable, FIFO clears, RX trigger level. |

Offset 0x18 and all offsets from 0x30 to 0xFFC are unmapped.

### RBR (0x00, read)

| Bits | Name | Meaning |
|---|---|---|
| 7:0 | DATA | Received data bits of the head entry (see "Receiver"). |
| 8 | PE | Parity error flag stored with this entry. |
| 9 | FE | Framing error flag stored with this entry. |
| 10 | BI | Break flag stored with this entry. |
| 31:11 | | 0 |

While the RX FIFO is empty RBR reads as 0. A read of RBR pops the RX FIFO at the read's edge (nothing happens if the FIFO is empty).

### THR (0x00, write)

A write pushes PWDATA[7:0] into the TX FIFO at the write's edge (see "FIFOs" for what happens when it is full).

### IER (0x04)

| Bits | Name | Meaning |
|---|---|---|
| 0 | ERBFI | Enables the received-data-available and the character-timeout interrupts. |
| 1 | ETBEI | Enables the THR-empty interrupt. |
| 2 | ELSI | Enables the receiver-line-status interrupt. |
| 31:3 | | Reserved. |

### IIR (0x08, read only)

| Bits | Name | Meaning |
|---|---|---|
| 3:0 | IID | Highest-priority pending interrupt (see "Interrupts"); 0x1 when none is pending. |
| 5:4 | | 0 |
| 7:6 | FEN | Both bits equal FCR.FIFOEN. |
| 31:8 | | 0 |

### LCR (0x0C)

| Bits | Name | Meaning |
|---|---|---|
| 1:0 | WLS | Data bits per character: N = 5 + WLS. |
| 2 | STB | 0: the transmitter sends 1 stop bit. 1: it sends 2 stop bits (for every word length). |
| 3 | PEN | 1: a parity bit follows the data bits. |
| 4 | EPS | Parity select (used when PEN = 1). |
| 5 | SP | Stick parity (used when PEN = 1). |
| 6 | BC | Break control: 1 forces the serial output low (see "Transmitter"). |
| 31:7 | | Reserved. |

The parity bit of a character, when PEN = 1 (X = XOR of the N data bits of the character):

| SP | EPS | Parity bit |
|---|---|---|
| 0 | 0 | NOT X (odd parity) |
| 0 | 1 | X (even parity) |
| 1 | 0 | 1 |
| 1 | 1 | 0 |

### MCR (0x10)

| Bits | Name | Meaning |
|---|---|---|
| 3:0 | | Reserved. |
| 4 | LOOP | 1: internal loopback (see "Transmitter" and "Receive input path"). |
| 31:5 | | Reserved. |

### LSR (0x14, read only)

| Bits | Name | Meaning |
|---|---|---|
| 0 | DR | 1 while the RX FIFO is not empty. Combinational from the RX level. |
| 1 | OE | Overrun error. A register, reset 0 (see "Line status"). |
| 2 | PE | Parity error. A register, reset 0 (see "Line status"). |
| 3 | FE | Framing error. A register, reset 0 (see "Line status"). |
| 4 | BI | Break. A register, reset 0 (see "Line status"). |
| 5 | THRE | 1 while the TX FIFO is empty. Combinational from the TX level. |
| 6 | TEMT | 1 while the TX FIFO is empty and the transmitter is idle. Combinational. |
| 7 | RFE | 1 while FIFOEN = 1 and at least one entry stored in the RX FIFO has its PE, FE or BI flag set. Always 0 while FIFOEN = 0. Combinational. |
| 31:8 | | 0 |

### SCR (0x1C)

Bits 7:0 are stored and read back. Bits 31:8 are reserved.

### DIV (0x20)

Bits 15:0: the baud divisor (see "Baud generator"). Bits 31:16 are reserved.

### GFR (0x24)

Bits 3:0: GFW, the glitch filter width in PCLK cycles, 0 to 15; 0 bypasses the filter (see "Receive input path"). Bits 31:4 are reserved.

### FSR (0x28, read only)

| Bits | Name | Meaning |
|---|---|---|
| 4:0 | RXLVL | Number of entries in the RX FIFO, 0 to 16. |
| 7:5 | | 0 |
| 12:8 | TXLVL | Number of entries in the TX FIFO, 0 to 16. |
| 15:13 | | 0 |
| 16 | RXLINE | The receiver input RXIN (see "Receive input path"). Combinational. |
| 17 | RXACT | 1 while the receiver is not idle (see "Receiver"). |
| 18 | TXACT | 1 while the transmitter is not idle (see "Transmitter"). |
| 19 | TOF | Character timeout flag (see "Character timeout"). |
| 20 | THRIP | THR-empty interrupt latch (see "Interrupts"). |
| 31:21 | | 0 |

### FCR (0x2C)

| Bits | Name | Meaning |
|---|---|---|
| 0 | FIFOEN | 1: FIFO mode (16-entry FIFOs). 0: non-FIFO mode (each FIFO holds one entry). Stored and read back. |
| 1 | RXCLR | Writing 1 clears the RX FIFO. Not stored; reads as 0. |
| 2 | TXCLR | Writing 1 clears the TX FIFO. Not stored; reads as 0. |
| 5:3 | | Reserved. |
| 7:6 | RXTRIG | RX trigger level select: 0 = 1 entry, 1 = 4, 2 = 8, 3 = 14. Stored and read back. |
| 31:8 | | Reserved. |

A write to FCR does all of this at the write's edge:
- FIFOEN takes PWDATA[0] and RXTRIG takes PWDATA[7:6], whatever the other bits are.
- If PWDATA[1] = 1 the RX FIFO is cleared; if PWDATA[2] = 1 the TX FIFO is cleared.
- If PWDATA[0] differs from the value FIFOEN has before the edge, both FIFOs are cleared, whatever bits 1 and 2 are.

## Baud generator

A 16-bit baud counter (reset 0) is updated at every edge:

1. If a write to DIV happens at this edge, the counter takes the written value PWDATA[15:0] (also when it equals the value DIV already has).
2. Otherwise, if the counter is 0 or 1, it takes DIV.
3. Otherwise it decrements by 1.

A **tick edge** is an edge at which the baud counter is 1. An edge at which the counter is 1 is a tick edge even if DIV is written at that edge. The transmitter, the receiver and the timeout counter advance only at tick edges; one bit time is 16 tick edges.

With DIV = 0 the counter stays at 0 and there are no tick edges. With DIV = 1 the counter stays at 1 and every edge is a tick edge.

## FIFOs

There are two FIFOs. A TX FIFO entry is 8 data bits. An RX FIFO entry is 11 bits: 8 data bits and the flags PE, FE and BI of that character. The *head* is the oldest entry. Each FIFO holds up to 16 entries while FIFOEN = 1 (FIFO mode) and one entry while FIFOEN = 0 (non-FIFO mode); it is *full* when it holds that many. Both are empty after reset. RXLVL and TXLVL show the number of stored entries.

At an edge a FIFO can be cleared, popped and pushed. "Empty", "full" and "head" in these rules refer to the FIFO as it is before the edge; a value pushed at an edge is in the FIFO from the next cycle on.

- **Clear** (FCR write): the FIFO becomes empty. A clear wins over a pop and a push at the same edge: the pushed value is not stored. A clear does not affect the character that is being transmitted or received, and it does not change LSR bits OE, PE, FE and BI.
- **Pop**: the head is removed. A pop of an empty FIFO does nothing.
- **Push**: if the FIFO is not full, or a pop removes an entry at the same edge, the pushed value is stored as the newest entry. Otherwise (the FIFO is full and nothing is removed at this edge) the pushed value is discarded in FIFO mode, and in non-FIFO mode it replaces the stored entry.

The TX FIFO is pushed by a write to THR and popped by the transmitter. The RX FIFO is pushed when a character completes (see "Receiver") and popped by a read of RBR.

If the TX FIFO is cleared at the same edge at which the transmitter takes its head, the transmitter still gets that entry and sends it.

## Transmitter

The transmitter drives an internal serial level TXS, a register with reset value 1. The pin is combinational:

`txd_o` = (TXS AND NOT BC) OR LOOP

So break control forces `txd_o` low, and loopback forces it high (loopback wins). BC and LOOP do not change what the transmitter does.

The transmitter changes state only at tick edges. It is *idle* (TXS = 1) or sending a frame.

- **Load.** At a tick edge where the TX FIFO is not empty, and the transmitter is idle or the frame it is sending ends at this edge, the transmitter takes the head entry (this pops the TX FIFO at this edge), captures WLS, STB, PEN, EPS and SP from LCR, and starts a frame: the start bit begins at this edge.
- **Frame.** A frame is, in order: a start bit (0); N = 5 + WLS data bits, bit 0 of the entry first; a parity bit if PEN = 1 (see LCR, computed over the N data bits that are sent); one stop bit (1), or two if STB = 1. The frame uses the LCR values captured at load; later LCR writes affect later frames only. Bits of the entry above bit N - 1 are not sent and do not count for parity.
- **Bit timing.** Each bit lasts 16 tick edges: a bit that begins at tick edge T (TXS takes the bit's value at T) ends at the 16th tick edge after T, where the next bit of the frame begins.
- **End.** The frame ends at the edge where its last stop bit ends. If the TX FIFO is not empty at that edge, the load rule applies and the next start bit begins at that same edge. Otherwise the transmitter becomes idle at that edge and TXS stays 1.

TXACT (FSR[18]) is 1 from the load edge until the transmitter becomes idle.

## Receive input path

The receiver does not look at `rxd_i` directly. From the pin to the receiver:

1. **Synchronizer.** Two registers S1 and S2 (reset value 1 each). At every edge S1 takes `rxd_i` and S2 takes S1.
2. **Loopback mux** (combinational). D = (TXS AND NOT BC) if LOOP = 1, else S2.
3. **Glitch filter.** A filter register F (reset 1) and a 4-bit filter counter (reset 0), updated at every edge:
   1. If GFW = 0: F takes D and the counter becomes 0.
   2. Otherwise, if D equals F: the counter becomes 0.
   3. Otherwise, if counter + 1 >= GFW: F takes D and the counter becomes 0.
   4. Otherwise the counter increments by 1.
4. **Receiver input** (combinational). RXIN = D if GFW = 0, else F. FSR.RXLINE shows RXIN.

The filter is updated at every edge whatever GFW is, and its state is kept when GFW changes.

## Receiver

The receiver changes state only at tick edges, and it reads RXIN only at tick edges. It is *idle*, *receiving*, or in *hold*. RXACT (FSR[17]) is 1 while it is receiving or in hold.

- **Start.** At a tick edge where the receiver is idle and RXIN = 0, it starts receiving. This tick edge is *sample 0* of the start bit. At this edge the receiver captures WLS, PEN, EPS and SP from LCR; they are used for the whole character.
- **Samples.** While receiving, every tick edge is one sample. A bit has samples 0 to 15; the tick edge after sample 15 of a bit is sample 0 of the next bit.
- **Bit value.** The value of a bit is the majority of RXIN at its samples 7, 8 and 9. The bit is acted on at its sample 9 (its *decision edge*).
- **Start bit.** If the start bit's value is 1, the receiver becomes idle at the decision edge and nothing is stored. If it is 0, reception continues.
- **Data bits.** N = 5 + WLS data bits follow, least significant first.
- **Parity bit.** If PEN = 1 (as captured), one parity bit follows the data bits.
- **Stop bit.** One stop bit follows; the receiver never looks at a second stop bit, whatever STB is. At the stop bit's decision edge the character **completes**:
  - DATA = the N data bit values, right-aligned (bits N to 7 are 0).
  - PE = 1 if PEN = 1 and the parity bit's value differs from the value the LCR parity table gives for the received data bits (with the captured EPS and SP); otherwise 0.
  - FE = 1 if the stop bit's value is 0.
  - BI = 1 if the stop bit's value is 0, all N data bit values are 0, and the parity bit's value (if there is a parity bit) is 0.
  - The entry {BI, FE, PE, DATA} is pushed into the RX FIFO at this edge (see "FIFOs" and "Line status").
  - If the stop bit's value is 1, the receiver becomes idle at this edge. If it is 0, the receiver goes to hold at this edge.
- **Hold.** At a tick edge in hold with RXIN = 1 the receiver becomes idle. Nothing else happens in hold.

A receiver that became idle at a tick edge can start a new character at the next tick edge.

## Line status

LSR bits OE, PE, FE and BI are registers.

- **OE** becomes 1 at an edge where a character completes while the RX FIFO is full, no read of RBR removes an entry at that edge, and the RX FIFO is not cleared at that edge. (As "FIFOs" says, in FIFO mode that character is discarded and in non-FIFO mode it replaces the stored one.)
- **PE, FE, BI.** An entry *becomes the head* of the RX FIFO at an edge where one of these happens (and the RX FIFO is not cleared at that edge):
  - a completing character is stored into the empty RX FIFO;
  - a read of RBR removes the only stored entry and a completing character is stored at the same edge (the new character becomes the head);
  - a read of RBR removes the head while more entries are stored (the entry behind the old head becomes the head);
  - in non-FIFO mode, a completing character replaces the stored entry.

  At that edge LSR.PE, LSR.FE and LSR.BI each become 1 if the same flag of the entry that becomes the head is 1. Flags that are 0 change nothing.
- **Read.** A read of LSR makes OE, PE, FE and BI 0 at the read's edge, except for any of them that the rules above set at that same edge (setting wins).

These four bits change in no other way. In particular they are not changed by a FIFO clear or by a read of RBR as such.

## Character timeout

A 10-bit timeout counter (reset 0) is updated at every edge:

1. If FIFOEN = 0, or the RX FIFO is empty, or a character completes at this edge (stored or not), or a read of RBR removes an entry at this edge, or the RX FIFO is cleared at this edge: the counter becomes 0.
2. Otherwise, if this is a tick edge and the counter is less than LIMIT: the counter increments by 1.
3. Otherwise it keeps its value.

LIMIT = 64 x (7 + WLS + PEN + STB), using the current LCR value. This is four character times: a character is 1 start bit, 5 + WLS data bits, PEN parity bits and 1 + STB stop bits, at 16 tick edges per bit.

TOF (FSR[19]) is combinational: TOF = 1 when the counter >= LIMIT.

## Interrupts

Four sources, in fixed priority order (highest first):

| Priority | IID | Source | Pending when |
|---|---|---|---|
| 1 | 0x6 | Receiver line status | ELSI = 1 and at least one of LSR.OE, PE, FE, BI is 1 |
| 2 | 0x4 | Received data available | ERBFI = 1 and: in FIFO mode, RXLVL >= the trigger level selected by RXTRIG; in non-FIFO mode, RXLVL is not 0 |
| 3 | 0xC | Character timeout | ERBFI = 1 and TOF = 1 |
| 4 | 0x2 | THR empty | ETBEI = 1 and THRIP = 1 |

IID (IIR[3:0]) is combinational: the IID of the highest-priority pending source, or 0x1 if no source is pending.

**IRQ** is a register (reset 0). At every edge it takes 1 if at least one source is pending (IID is not 0x1), else 0.

**THRIP**, the THR-empty interrupt latch (reset 0, readable in FSR[20]), is updated at every edge:

1. If a write to THR happens at this edge (whether or not the value is stored): THRIP becomes 0.
2. Otherwise, if LSR.THRE is 1 at this edge and was 0 at the previous edge; or a write to IER at this edge has PWDATA[1] = 1 while ETBEI is 0 and LSR.THRE is 1: THRIP becomes 1.
3. Otherwise, if a read of IIR happens at this edge and IID is 0x2: THRIP becomes 0.
4. Otherwise it keeps its value.

"THRE at the previous edge" is a register with reset value 1 that takes LSR.THRE at every edge.

A read of IIR has no other side effect, and no effect at all when IID is not 0x2.

## Reset

While PRESETn = 0, and until changed by the rules above: all registers have the reset values given in this document; both FIFOs are empty; the transmitter is idle with TXS = 1, so `txd_o` = 1; the receiver is idle; S1 = S2 = F = 1; the baud counter, the filter counter and the timeout counter are 0; OE, PE, FE, BI, THRIP and IRQ are 0. PRDATA and PREADY follow their combinational rules during reset.
