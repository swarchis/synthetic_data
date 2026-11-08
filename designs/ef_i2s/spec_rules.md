# EF_I2S_APB: I2S microphone receiver with FIFO and voice-activity detection, APB interface

An I2S master receiver for digital microphones. It generates the serial clock `sck` and the word select `ws`,
shifts in serial data from `sdi`, turns each received word into a sample of programmable size (optionally
sign-extended), keeps left, right or both channels in a 16-entry FIFO, and runs two simple voice-activity
detectors on the sample stream: an average-magnitude detector and a zero-crossing-rate detector. Software
controls it through an APB slave port.

The design is Efabless's open-source EF_I2S IP (Apache-2.0). Tests use only the top-level ports.

## Ports

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Every state change except the reset happens on its rising edge. |
| PRESETn | in | 1 | Reset, active low, asynchronous (see "Reset"). |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits 15:0 are decoded. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (see "APB"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt request (see "Interrupts"). |
| sck | out | 1 | I2S serial clock. |
| ws | out | 1 | I2S word select. |
| sdi | in | 1 | I2S serial data from the microphone. |

## Conventions

Every rule about what happens on a clock edge uses the values in the cycle that the edge ends (the values
before the edge), even when the same edge also changes them.

Everything described below with a reset value is a register. Every other value, except the FIFO entries, is
combinational: in each cycle it is computed from that cycle's register values, FIFO entries and inputs.

## Reset

The reset is asynchronous: as soon as PRESETn falls, every register takes its reset value, and it keeps that
value while PRESETn stays 0. The FIFO entries have no reset.

## APB

- A write takes effect on the edge at the end of a cycle with PSEL = PENABLE = PWRITE = 1: the register at
  offset PADDR[15:0] takes the low bits of PWDATA, as many as the register is wide. A write to a read-only
  register or to an offset that is not in the register table is ignored.
- A read cycle is a cycle with PSEL = PENABLE = 1 and PWRITE = 0. Every read cycle with PADDR[15:0] = 0x0000 is
  a FIFO read request (see "FIFO").
- In every cycle, whatever PSEL, PENABLE and PWRITE are, PRDATA shows the contents of the register at offset
  PADDR[15:0], zero-extended to 32 bits. At the offset of IC and at every offset that is not in the register
  table, PRDATA is 0xDEADBEEF.

## Registers

| Offset | Name | Width | Access | Reset | Contents |
|---|---|---|---|---|---|
| 0x0000 | RXDATA | 32 | R | | FIFO entry at the read pointer |
| 0x0004 | PR | 8 | RW | 0 | Serial clock prescaler value |
| 0x0008 | AVGT | 32 | RW | 0 | Average detector threshold |
| 0x000C | ZCRT | 32 | RW | 0 | Zero-crossing detector threshold |
| 0x0010 | CTRL | 4 | RW | 0 | Enables (fields below) |
| 0x0014 | CFG | 12 | RW | 0x201 | Configuration (fields below) |
| 0xFE00 | RX_LEVEL | 4 | R | | FIFO level |
| 0xFE04 | RX_THRESHOLD | 4 | RW | 0 | FIFO level threshold |
| 0xFE08 | RX_FLUSH | 1 | RW | 0 | FIFO flush |
| 0xFF00 | IM | 6 | RW | 0 | Interrupt mask |
| 0xFF04 | MIS | 6 | R | | RIS AND IM |
| 0xFF08 | RIS | 6 | R | 0 | Raw interrupt status |
| 0xFF0C | IC | 6 | W | 0 | Interrupt clear |
| 0xFF10 | GCLK | 1 | RW | 0 | Clock-gate enable; it has no effect other than being read back |

A writable register keeps its value except on an edge with a write to it. RX_FLUSH and IC are different: on an
edge with a write to them they take the written bits, and on every other edge they become 0.

| CTRL bit | Field | Function |
|---|---|---|
| 0 | EN | Clock generator enable |
| 1 | FIFO_EN | FIFO write enable |
| 2 | AVG_EN | Average detector enable |
| 3 | ZCR_EN | Zero-crossing detector enable |

| CFG bits | Field | Function |
|---|---|---|
| 1:0 | CHANNELS | Selected channels (table below) |
| 2 | SIGN_EXTEND | Sign extension of the processed value |
| 3 | LEFT_JUSTIFIED | Framing: 1 left-justified, 0 I2S |
| 9:4 | SAMPLE_SIZE | Sample size in bits |
| 10 | AVG_SEL | Average detector window select |
| 11 | ZCR_SEL | Zero-crossing detector window select |

| CHANNELS | Selected channels |
|---|---|
| 00 | none |
| 01 | right |
| 10 | left |
| 11 | both |

## Input synchronizer

`sdi` passes through two registers in series, both reset to 0: on every edge the first takes `sdi` and the
second takes the first. The second one's value is called the *synchronized data*.

## Serial clock and word select

The clock generator has an 8-bit prescale counter (reset 0), the `sck` register (reset 0), a 5-bit bit counter
(reset 0) and the `ws` register (reset 1). On an edge where EN is 0, none of them changes. On an edge where EN
is 1:

- the prescale counter takes the value of PR if the prescale counter is 0, and otherwise decreases by 1;
- `sck` toggles if the prescale counter is 0;
- the bit counter increases by 1, wrapping from 31 to 0, if the prescale counter is 0 and `sck` is 1;
- `ws` toggles if the prescale counter is 0, `sck` is 1 and the bit counter is 0.

## Receiver

The receiver's registers follow the rules below on every edge, whatever EN is.

**Serial clock edges.** A previous-sck register (reset 0) takes `sck` on every edge. A cycle with `sck` = 1 and
previous-sck = 0 is an *sck-rise cycle*; a cycle with `sck` = 0 and previous-sck = 1 is an *sck-fall cycle*.

**Word select changes.** A previous-ws register (reset 1) takes `ws` on every edge. The *ws-change flag*
(reset 0) becomes 1 on an edge where `ws` differs from previous-ws, and 0 on every other edge.

**Delayed word select.** Two registers, the delay stage and the *delayed ws* (both reset 0), change only on an
edge that ends an sck-fall cycle: then the delay stage takes `ws` and the delayed ws takes the delay stage. A
previous-delayed-ws register (reset 0) takes the delayed ws on every edge. The *delayed-ws-change flag*
(reset 0) becomes 1 on an edge where the delayed ws differs from previous-delayed-ws, and 0 on every other edge.

**Words.** The *capture flag* is the ws-change flag when LEFT_JUSTIFIED is 1, and the delayed-ws-change flag when
LEFT_JUSTIFIED is 0.

- The 32-bit shift register (reset 0) changes only on an edge that ends an sck-rise cycle: then it shifts up by
  one place (its bit 31 is dropped) and its bit 0 takes the synchronized data.
- The 32-bit sample register (reset 0) takes the value of the shift register on an edge where the capture flag
  is 1, and otherwise keeps its value.
- The *started flag* (reset 0) becomes 1 on an edge where the ws-change flag or the delayed-ws-change flag is 1,
  whatever LEFT_JUSTIFIED is, and otherwise keeps its value.
- The *ready flag* (reset 0) becomes 1 on an edge where the capture flag and the started flag are both 1, and 0
  on every other edge.

## Sample processing

A *sample cycle* is a cycle in which the ready flag is 1. In a sample cycle, the sample's channel is left if
LEFT_JUSTIFIED equals NOT `ws`, and right otherwise, and the sample is *selected* if CHANNELS selects its channel.

The *processed value* is computed from the sample register S:

    value = (S >> (32 - SAMPLE_SIZE)) | sign
    sign  = SIGN_EXTEND ? ({32{S[31]}} << SAMPLE_SIZE) : 0

where `{32{S[31]}}` is 32 copies of bit 31 of S. Both shifts are logical shifts of 32-bit values. The right-shift
amount 32 - SAMPLE_SIZE is computed as an unsigned 32-bit number (modulo 2^32), and a shift by 32 or more places
gives 0.

In a sample cycle with a selected sample and FIFO_EN = 1, the FIFO has a write request with the processed value
as its data. The detectors below do not depend on FIFO_EN.

## FIFO

The FIFO has 16 entries of 32 bits, a 4-bit write pointer, a 4-bit read pointer, a 4-bit level, an empty flag
and a full flag. Reset: both pointers 0, level 0, empty flag 1, full flag 0. Pointer and level arithmetic is
modulo 16. An entry that has never been written holds an undefined value.

A write request is *accepted* in a cycle where the full flag is 0. On the edge that ends a cycle with an
accepted write, the entry at the write pointer takes the write data, whatever RX_FLUSH and the read request are.
No other event changes an entry.

On every edge, the pointers, the level and the flags change as follows.

- If RX_FLUSH is 1: both pointers and the level become 0, the empty flag becomes 1 and the full flag 0.
- Otherwise, the case is chosen by the accepted write and the read request (the read request is not blocked
  when the FIFO is empty):
  - accepted write and read request: both pointers increase by 1; the level and both flags keep their values;
  - accepted write only: the write pointer and the level increase by 1 and the empty flag becomes 0; the full
    flag becomes 1 if the write pointer plus 1 equals the read pointer, and otherwise keeps its value;
  - read request only, with the empty flag 0: the read pointer increases by 1, the level decreases by 1 and the
    full flag becomes 0; the empty flag becomes 1 if the read pointer plus 1 equals the write pointer, and
    otherwise keeps its value;
  - read request only with the empty flag 1, or neither: nothing changes.

The *level-above flag* is 1 when the level is greater than RX_THRESHOLD or the full flag is 1.

## Average detector

The average detector has a 6-bit sample counter (reset 0) and a 32-bit sum (reset 0). Both change only on an
edge that ends a sample cycle with a selected sample. On such an edge:

- the sample counter increases by 1, wrapping from 63 to 0;
- if the sample counter is at zero, the sum takes the magnitude; otherwise, if AVG_EN is 1, the sum takes the
  sum plus the magnitude, modulo 2^32; otherwise the sum keeps its value.

The sample counter is at zero when all its 6 bits are 0 (AVG_SEL = 1), or when its low 5 bits are 0
(AVG_SEL = 0). The *magnitude* is the processed value if its bit 31 is 0, and the bitwise inversion of the
processed value (not its negation) if its bit 31 is 1.

The *average flag* is 1 when AVG_EN is 1 and the unsigned number in bits 31:6 of the sum (AVG_SEL = 1), or in
bits 31:5 of the sum (AVG_SEL = 0), is greater than AVGT.

## Zero-crossing detector

The zero-crossing detector has its own 6-bit sample counter (reset 0), a previous-sign bit (reset 0) and a
32-bit crossing count (reset 0). All three change only on an edge that ends a sample cycle with a selected
sample. On such an edge:

- the sample counter increases by 1, wrapping from 63 to 0;
- the previous-sign bit takes bit 31 of the processed value;
- if the sample counter is at zero (ZCR_SEL = 1: all its 6 bits are 0; ZCR_SEL = 0: its low 5 bits are 0), the
  crossing count becomes 0; otherwise, if ZCR_EN is 1, the crossing count increases by (previous-sign bit XOR
  bit 31 of the processed value), modulo 2^32; otherwise it keeps its value.

The *zero-crossing flag* is 1 when ZCR_EN is 1 and the crossing count is greater than ZCRT (unsigned). The
*voice flag* is 1 when the average flag and the zero-crossing flag are both 1.

## Interrupts

| RIS bit | Name | Condition |
|---|---|---|
| 0 | FIFOE | FIFO empty flag |
| 1 | FIFOA | level-above flag |
| 2 | FIFOF | FIFO full flag |
| 3 | AVGF | average flag |
| 4 | ZCRF | zero-crossing flag |
| 5 | VADF | voice flag |

On every edge, each RIS bit becomes 0 if the same bit of IC is 1; otherwise it becomes 1 if its condition is 1;
otherwise it keeps its value. IRQ is 1 when any bit of MIS is 1.
