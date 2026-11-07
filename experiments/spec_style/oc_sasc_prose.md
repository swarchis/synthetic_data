# sasc_sys: simple asynchronous serial controller with baud generator

A UART-style serial port: 8 data bits, no parity, one start and one stop bit, LSB first. A two-stage baud
generator makes an oversampling tick (four per bit) and a bit tick; the receiver recovers bit timing with a
small digital PLL running on the oversampling ticks. Each direction has a 4-entry FIFO. `cts_i` gates
transmission and `rts_o` reports a full receive FIFO.

The design is Rudolf Usselmann's OpenCores SASC core with an in-house top level, `sasc_sys`, that adds an
internal loopback. Tests use only the top-level ports.

## Ports

| Port | Dir | Width | Meaning |
|---|---|---|---|
| clk | in | 1 | Clock. Everything happens on the rising edge. |
| rst | in | 1 | Reset, active low (see "Reset"). |
| div0 | in | 8 | Baud generator first-stage setting. |
| div1 | in | 8 | Baud generator second-stage setting. |
| loop | in | 1 | 1: the receiver listens to `txd_o`; 0: to `rxd_i`. |
| rxd_i | in | 1 | Serial input (idle 1). |
| cts_i | in | 1 | 1 stops a new transmitted frame from starting. |
| txd_o | out | 1 | Serial output (idle 1). |
| rts_o | out | 1 | Receive FIFO full, one cycle late. |
| din_i | in | 8 | Byte to transmit. |
| we_i | in | 1 | Push `din_i` into the transmit FIFO. |
| dout_o | out | 8 | Oldest byte in the receive FIFO. |
| re_i | in | 1 | Pop the receive FIFO. |
| full_o | out | 1 | Transmit FIFO full. |
| empty_o | out | 1 | Receive FIFO empty. |

`div0`, `div1` and `loop` may change at any time; the logic always uses their current values. Every rule
below about what happens on a clock edge uses the values in the cycle that the edge ends (the values
before the edge), even when the same edge also updates them.

## Reset

Holding `rst` low resets the design; hold it low for at least 8 cycles after power-up. The FIFO pointers
and the receiver's PLL phase are reset asynchronously, as soon as `rst` goes low. Everything else that this
document says is "cleared by reset" or "set by reset" is reset on rising clock edges while `rst` is low.
Anything not described as reset keeps working normally during reset, using the values the rest actually
hold: things reset on rising edges still hold their previous values during the first cycle of a reset.

## FIFOs

Both FIFOs hold 4 bytes. Each has a write pointer and a read pointer (2 bits each, cleared by reset) and a
"wrapped" flag (cleared by reset); the entries themselves are not reset. On each clock edge, a write stores
the incoming byte at the write pointer's entry and advances the write pointer, and a read advances the read
pointer (both wrap from 3 to 0). The wrapped flag becomes 1 on an edge with a write whose advanced write
pointer would equal the read pointer; otherwise a read clears it; otherwise it keeps its value. A FIFO is
empty when its pointers are equal and the flag is 0, and full when its pointers are equal and the flag is
1. Its output is the entry at the read pointer, at all times. Writes into a full FIFO and reads from an
empty one are carried out anyway, exactly as described; a write and a read in the same cycle both happen.

The transmit FIFO is written by `we_i` with `din_i` and read by the transmitter; `full_o` is its full flag.
The receive FIFO is written by the receiver and read by `re_i`; `dout_o` is its output and `empty_o` its empty
flag (`dout_o` is undefined while it shows an entry that was never written).

## Baud generator

The generator has two cascaded stages and an output divider.

The first stage is an 8-bit counter, cleared by reset, together with a "stage 1 done" flag. The flag is high
in exactly those cycles that follow a cycle in which the counter equaled `div0`. On each edge the counter is
cleared if the flag is high in that cycle, and otherwise counts up by one (from 255 it wraps to 0).

The second stage is another 8-bit counter, cleared by reset, with a "stage 2 done" flag that is high in
exactly those cycles that follow a cycle in which the second counter equaled `div1`. On each edge the second
counter is cleared if its own flag is high, and otherwise counts up by one when the stage 1 done flag is high
in that cycle (wrapping from 255 to 0).

Each cycle in which the stage 2 done flag is high but was low in the previous cycle is a *rise*. Every rise
produces one **oversampling tick**: a one-cycle pulse two cycles after the rise. The rises are also counted by
a 2-bit counter that is cleared by reset and steps on the edge that ends each rise (wrapping from 3 to 0). The
**bit tick** is high in a cycle exactly when this counter read 0 in the previous cycle and did not read 0 in
the cycle before that one. The transmitter runs on bit ticks; the receiver's PLL runs on
oversampling ticks.

## Transmitter

The transmitter keeps a snapshot of whether the transmit FIFO is empty: reset sets it to "empty", and at the
end of every cycle that has a bit tick it copies the FIFO's current empty flag; at other times it holds.

A frame is *requested* in a cycle when, in the previous cycle, the snapshot said "not empty", the transmitter
was not busy, and `cts_i` was 0. A frame *starts* on the edge at the end of a cycle that has both a request
and a bit tick: on that edge the transmit FIFO's oldest byte is read (popped) and placed in a 10-bit frame
register as {1 (stop), the byte, 0 (start)}, with the start bit at the low end, and a 4-bit bit counter is set to 0.
The bit counter is set to 9 by reset and wraps from 15 to 0.

The transmitter is *busy* in a cycle when its bit counter was not 9 in the previous cycle. At the end of each
cycle that has a bit tick and in which the transmitter is busy, unless a frame starts on that edge, the frame
register shifts down by one place (a 1 enters at the top) and the bit counter goes up by one.

`txd_o` is set to 1 by reset; otherwise it changes only at the end of cycles with a bit tick. At such an edge
it becomes the low bit of the frame register if the transmitter is busy in that cycle or was busy in the
cycle of the previous bit tick; otherwise it becomes 1. ("Was busy in the cycle of the previous bit tick" is a
flag, cleared by reset, that copies "busy" at the end of every cycle with a bit tick.)

## Receiver

The receiver's input is `txd_o` when `loop` is 1 and `rxd_i` otherwise. It goes through a chain of registers
(none of them reset). The value the receiver acts on, called *line* below, is the input as it was 7 cycles
earlier; *early line* is the input as it was 2 cycles earlier, and *previous line* is line one cycle earlier
(the input 8 cycles earlier).

**Clock recovery.** A digital PLL decides when to sample. It has a phase, 0 to 3, set to 1 by reset
(asynchronously). It also remembers the value that line had at the most recent oversampling tick (updated at
the end of every cycle with an oversampling tick; not reset), and it has a change flag, cleared by reset. On
each edge, the change flag becomes 1 if early line differs from line or from that remembered value;
otherwise it becomes 0 at the end of a cycle with an oversampling tick; otherwise it holds. The phase moves
only at the end of cycles with an oversampling tick. With the change flag at 0 it steps 1 to 2 to 3 to 0 to 1.
With the change flag at 1 it goes from 0 to 0, from 1 to 3, from 2 to 0 and from 3 to 0. The receiver's
**sample strobe** is a one-cycle pulse that is high two cycles after the first cycle of each stretch of
cycles in which the phase is 1 (that is, in a cycle whose phase two cycles earlier was 1 and three cycles
earlier was not 1).

**Frames.** The receiver has a 4-bit bit counter that reset sets to 10 (it wraps from 15 to 0). The receiver is *receiving* in a cycle when
the bit counter was not 10 in the previous cycle. When it is not receiving and line is 0 while previous line
is 1 (a start), the bit counter is set to 0 at the end of that cycle. Otherwise, at the end of each cycle that
is receiving and has a sample strobe, line is shifted into the top of a 10-bit receive register (the register
shifts down; not reset) and the bit counter goes up by one.

A received byte is written into the receive FIFO in a cycle when the bit counter was 9 in the previous cycle
and not 9 in the cycle before that, unless the receive FIFO is full in that cycle (then the byte is lost). The
byte written is bits 9 to 2 of the receive register. Start and stop bits are never checked.

`rts_o` is the receive FIFO's full flag one cycle late (not reset).
