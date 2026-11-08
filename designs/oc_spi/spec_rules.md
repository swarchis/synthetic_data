# simple_spi_top: SPI master with Wishbone interface and FIFOs

An SPI master modeled on the Motorola MC68HC11E SPI, with an 8-bit classic Wishbone slave port, a 4-entry write
FIFO (bytes to send) and a 4-entry read FIFO (bytes received), a programmable serial-clock divider, all four SPI
clock modes, and an interrupt after a programmable number of transfers. It drives SCK and MOSI and samples MISO;
there is no slave-select output.

The design is the OpenCores simple_spi core by Richard Herveille. Tests use only the top-level ports.

## Ports

| Port | Dir | Width | Meaning |
|---|---|---|---|
| clk_i | in | 1 | Clock. Registers change on its rising edge, apart from the asynchronous resets (see "Reset"). |
| rst_i | in | 1 | Reset, active low (see "Reset"). |
| cyc_i, stb_i, we_i | in | 1 each | Wishbone cycle, strobe, write enable. |
| adr_i | in | 2 | Register address. |
| dat_i | in | 8 | Write data. |
| dat_o | out | 8 | Read data. |
| ack_o | out | 1 | Wishbone acknowledge. |
| inta_o | out | 1 | Interrupt request. |
| sck_o | out | 1 | SPI serial clock. |
| mosi_o | out | 1 | SPI data out. |
| miso_i | in | 1 | SPI data in. |

## Conventions

A cycle is the time from one rising edge of clk_i to the next, and the rising edge that ends a cycle is that
cycle's edge. Every rule about what happens at an edge uses the values in the cycle that the edge ends (the
values before the edge): the inputs, the registers, the register fields (SPE, CPOL, ICNT and the others) and
every value defined from them, even when the same edge also changes them. A value that this document defines
from registers and inputs, rather than as a register, is computed in each cycle from that cycle's values.

At each edge, a register keeps its value unless a rule in this document changes it at that edge.

At power-up, all registers and FIFO storage entries hold unknown values.

## Reset

rst_i = 0 is reset.

- SPCR, SPER, ack_o and the read and write pointers of both FIFOs are reset asynchronously. From the moment
  rst_i becomes 0 they hold their reset values (SPCR and SPER: see the register map; ack_o: 0; the pointers: 0),
  and they keep them as long as rst_i is 0. Their update rules below apply only at edges at which rst_i is 1.
- The guard bits of both FIFOs are reset on clock edges: their rule (see "FIFOs") makes them 0 at every edge
  at which rst_i is 0. During the first cycle of a reset they still hold their previous values.
- Nothing else has a reset, the FIFO storage included. During reset, every other register keeps following its
  own rules, using the values that the other registers hold.

## Wishbone bus

An access is a cycle in which cyc_i = 1 and stb_i = 1.

ack_o is a register. At each edge it becomes 1 if the cycle is an access and ack_o is 0, and 0 otherwise.

dat_o is a register. At each edge, whatever cyc_i, stb_i and we_i are, it becomes the read value (see the
register map) of the register that adr_i selects.

Register writes: at the edge of every access with we_i = 1, whether ack_o is 0 or 1, adr_i = 0 sets SPCR to
dat_i OR 0x10, adr_i = 3 sets SPER to dat_i, and adr_i = 1 makes the edge an SPSR write (see "Transfer
counter, status flags and interrupt"). Apart from reset, SPCR and SPER change in no other way.

The edge of an access with adr_i = 2 in which ack_o = 1 is an SPDR push if we_i = 1 and an SPDR pop if
we_i = 0 (see "FIFOs"). An access with adr_i = 2 in which ack_o = 0 neither pushes nor pops a FIFO.

## Register map

| adr_i | Name | Reset | Read value | Write |
|---|---|---|---|---|
| 0 | SPCR | 0x10 | SPCR | SPCR = dat_i OR 0x10 |
| 1 | SPSR | (not stored) | status byte (below) | SPSR write: may clear SPIF and WCOL |
| 2 | SPDR | (not stored) | the read FIFO's output | SPDR push |
| 3 | SPER | 0x00 | SPER | SPER = dat_i |

**SPCR** (control): bit 7 SPIE (interrupt enable), bit 6 SPE (core enable), bit 5 DWOM (no function), bit 4
MSTR (no function), bit 3 CPOL (clock polarity), bit 2 CPHA (clock phase), bits 1:0 SPR (clock rate select,
low bits).

**SPER** (extension): bits 7:6 ICNT (transfer count setting), bits 5:2 no function, bits 1:0 SPRE (clock rate
select, high bits).

**SPSR** (status): bit 7 SPIF (interrupt flag), bit 6 WCOL (write collision flag), bits 5:4 0, bit 3 write
FIFO full, bit 2 write FIFO empty, bit 1 read FIFO full, bit 0 read FIFO empty.

## FIFOs

There are two FIFOs, and both follow the rules of this section:

- the write FIFO is pushed with dat_i at each SPDR push, and popped at each edge at which the transfer
  engine's pop flag is 1;
- the read FIFO is pushed with the value of the transfer engine's shift register at each edge at which the
  transfer engine's push flag is 1, and popped at each SPDR pop.

Each FIFO has four 8-bit storage entries, numbered 0 to 3, a 2-bit write pointer, a 2-bit read pointer and a
guard bit. A pointer that advances goes up by one, and from 3 it wraps to 0. At each edge:

- Storage: at an edge with a push, the pushed byte is stored in the entry that the write pointer selects. This
  happens at every edge with a push, including a push into a full FIFO and edges with SPE = 0 or rst_i = 0.
  The storage changes in no other way.
- Write pointer: it becomes 0 if SPE = 0; otherwise it advances if the edge has a push; otherwise it keeps its
  value.
- Read pointer: it becomes 0 if SPE = 0; otherwise it advances if the edge has a pop, including a pop from an
  empty FIFO; otherwise it keeps its value.
- Guard bit: the first of these that applies: 0 if rst_i = 0 or SPE = 0; 1 if the edge has a push and the
  write pointer plus one (3 plus one being 0) equals the read pointer; 0 if the edge has a pop; otherwise it
  keeps its value.

A FIFO is empty when its pointers are equal and its guard bit is 0, and full when its pointers are equal and its
guard bit is 1. Its output is the entry that its read pointer selects, at all times.

## Serial clock divider

ESPR is the 4-bit value whose bits 3:2 are SPRE and whose bits 1:0 are SPR. It selects a reload value N:

| ESPR | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12-15 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| N | 0 | 1 | 3 | 15 | 31 | 7 | 63 | 127 | 255 | 511 | 1023 | 2047 | (none) |

The divider counter is a 12-bit register. At each edge: if SPE = 1, the divider counter is not 0 and the
transfer engine is not in IDLE, the divider counter decreases by one; otherwise it becomes N, or, when ESPR is
12 to 15, it keeps its value.

The step enable is 1 in a cycle in which the divider counter is 0, and 0 otherwise.

## Transfer engine

The transfer engine has a state (IDLE, PHASE2 or PHASE1), a 3-bit bit counter, an 8-bit shift register, the
sck_o register, a pop flag and a push flag. mosi_o is bit 7 of the shift register, at all times.

At each edge:

- If SPE = 0: the state becomes IDLE, the bit counter 0, the shift register 0x00, sck_o 0, and both flags 0.
- If SPE = 1: both flags become 0 unless a rule below sets one of them to 1, and the rest changes according to
  the state:
  - IDLE: the bit counter becomes 7, the shift register becomes the write FIFO's output (whether or not the
    write FIFO is empty), and sck_o becomes CPOL. If the write FIFO is not empty, then also the pop flag
    becomes 1 and the state becomes PHASE2, and, if CPHA = 1, sck_o becomes the inverse of its value before the
    edge instead of CPOL. If the write FIFO is empty, the state stays IDLE.
  - PHASE2: if the step enable is 1, sck_o is inverted and the state becomes PHASE1. If the step enable is 0,
    the state, the bit counter, the shift register and sck_o keep their values.
  - PHASE1: if the step enable is 1, the shift register shifts left by one place, with miso_i entering at bit 0,
    and the bit counter decreases by one (from 0 it wraps to 7); then, if the bit counter was 0 before the
    edge, the state becomes IDLE, sck_o becomes CPOL and the push flag becomes 1; otherwise the state becomes
    PHASE2 and sck_o is inverted. If the step enable is 0, the state, the bit counter, the shift register and
    sck_o keep their values.

## Transfer counter, status flags and interrupt

The transfer counter is a 2-bit register. At each edge: if SPE = 0, it becomes ICNT; otherwise, if the push
flag is 1, it decreases by one when it is not 0 and becomes ICNT when it is 0; otherwise it keeps its value.

For each cycle and its edge:

- count done: the push flag is 1 and the transfer counter is 0;
- overrun: the edge is an SPDR push and the write FIFO is full;
- SPIF clear: the edge is an SPSR write with dat_i bit 7 = 1;
- WCOL clear: the edge is an SPSR write with dat_i bit 6 = 1.

SPIF and WCOL are 1-bit registers. At each edge, SPIF becomes 0 if SPE = 0, and otherwise (count done OR SPIF)
AND NOT SPIF clear; WCOL becomes 0 if SPE = 0, and otherwise (overrun OR WCOL) AND NOT WCOL clear.

inta_o is a register. At each edge it becomes SPIF AND SPIE.
