# EF_GPIO8_APB: 8-bit GPIO with interrupts, APB interface

An 8-pin general-purpose I/O block. Each pin has an output value, an output-enable (direction) bit, and an input path through a two-flop synchronizer. The synchronized inputs drive 32 interrupt sources: pin high, pin low, rising edge and falling edge, for each of the 8 pins. Software controls the block through an APB slave port.

The design is based on Efabless's open-source EF_GPIO8 IP (Apache-2.0). Tests use only the top-level ports.

## Ports

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. |
| PRESETn | in | 1 | Reset, active low (see "Reset"). |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [15:0] are decoded. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (see "Bus access"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt request (see "Interrupts"). |
| io_in | in | 8 | Pin inputs. Bit i is pin i. |
| io_out | out | 8 | Pin output values: the current value of DATAO. |
| io_oe | out | 8 | Pin output enables (1 = the pin drives io_out): the current value of DIR. |

Every register and flop changes only on rising edges of PCLK, except when reset clears it. Every rule below about what happens on a rising edge uses the values in the cycle that the edge ends (the values before the edge), even when the same edge also updates them.

## Reset

PRESETn = 0 is reset. DATAO, DIR, IM, IC, RIS and GCLK are reset to 0 asynchronously, as soon as PRESETn goes to 0, and stay 0 while PRESETn is 0. They follow their update rules only at rising edges that end a cycle in which PRESETn is 1. Their values at power-up are undefined.

The flops of the input path (see "Input path") have no reset: PRESETn does not affect them, and they update on every rising edge, during reset too. Their values at power-up are undefined.

## Bus access

A write takes place at every rising edge that ends a cycle in which PSEL, PENABLE and PWRITE are all 1. If PADDR[15:0] equals the offset of a register whose access is W or RW, that register takes the low bits of PWDATA, as many bits as its width. A write with any other value of PADDR[15:0] (the offset of a register whose access is R, or a value that is not an offset in the register map) has no effect. There is no error response. DATAO, DIR, IM and GCLK keep their values at every rising edge that does not write them.

PRDATA is combinational and is driven in every cycle, whatever the values of PSEL, PENABLE and PWRITE. When PADDR[15:0] equals the offset of a register whose access is R or RW, PRDATA is that register's current value, zero-extended to 32 bits. For every other value of PADDR[15:0], PRDATA is 0xDEADBEEF.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x0000 | DATAI | 8 | R | no reset | Synchronized pin inputs: bit i is pin i's synchronized input (see "Input path"). |
| 0x0004 | DATAO | 8 | RW | 0 | Pin output values. |
| 0x0008 | DIR | 8 | RW | 0 | Pin output enables. |
| 0xFF00 | IM | 32 | RW | 0 | Interrupt mask. |
| 0xFF04 | MIS | 32 | R | combinational | Masked interrupt status: RIS AND IM, bit by bit. |
| 0xFF08 | RIS | 32 | R | 0 | Raw interrupt status (see "Interrupts"). |
| 0xFF0C | IC | 32 | W | 0 | Interrupt clear (see "Interrupts"). |
| 0xFF10 | GCLK | 1 | RW | 0 | Clock-gate enable, but the clock is never gated: GCLK is only stored and read back. |

## Input path

Each pin i has a two-flop synchronizer. On every rising edge, the first flop takes io_in[i] and the second flop takes the first flop's value. The second flop's value is pin i's synchronized input. DIR and DATAO do not affect the input path.

Each pin also has a previous-value flop, which takes the pin's synchronized input on every rising edge. Each pin has a rising-edge flag and a falling-edge flag, both combinational:

- the rising-edge flag is 1 when the synchronized input is 1 and the previous-value flop is 0, and 0 otherwise;
- the falling-edge flag is 1 when the synchronized input is 0 and the previous-value flop is 1, and 0 otherwise.

## Interrupts

Each RIS bit has a condition. For pin i (0 to 7):

| RIS bit | Condition |
|---|---|
| i | pin i's synchronized input is 1 |
| 8 + i | pin i's synchronized input is 0 |
| 16 + i | pin i's rising-edge flag is 1 |
| 24 + i | pin i's falling-edge flag is 1 |

IC is written like the other registers (see "Bus access"); at every rising edge that does not write it, it becomes 0.

At each rising edge, each RIS bit becomes 0 if the same bit of IC is 1; otherwise it becomes 1 if its condition is 1; otherwise it keeps its value.

IRQ is combinational: 1 when any bit of MIS is 1, and 0 otherwise.
