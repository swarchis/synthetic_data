# sasc_sys: simple asynchronous serial controller with baud generator

A UART-style serial port: 8 data bits, no parity, one start and one stop bit, LSB first. A two-stage baud
generator makes a 4x bit-rate tick; the receiver recovers bit timing with a small digital PLL (DPLL)
running on those ticks. Each direction has a 4-entry FIFO. `cts_i` gates transmission and `rts_o`
reports a full receive FIFO.

The file contains `sasc_fifo4` (FIFO), `sasc_brg` (baud generator), `sasc_top` (serial controller) and
the top `sasc_sys`, which connects them and adds an internal loopback. Tests use only the top-level
ports. The serial controller is Rudolf Usselmann's OpenCores SASC core.

## Ports (sasc_sys)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| clk | in | 1 | Clock. Everything is on the rising edge. |
| rst | in | 1 | Reset, **active low** (see "Reset"). |
| div0 | in | 8 | Baud generator first-stage divider. |
| div1 | in | 8 | Baud generator second-stage divider. |
| loop | in | 1 | 1: the receiver input is `txd_o`; 0: it is `rxd_i`. |
| rxd_i | in | 1 | Serial input (idle 1). |
| cts_i | in | 1 | 1 blocks the start of a new transmitted frame. |
| txd_o | out | 1 | Serial output (idle 1). |
| rts_o | out | 1 | Receive FIFO full, one cycle late. |
| din_i | in | 8 | Byte to transmit. |
| we_i | in | 1 | Push `din_i` into the transmit FIFO. |
| dout_o | out | 8 | Receive FIFO head entry. |
| re_i | in | 1 | Pop the receive FIFO. |
| full_o | out | 1 | Transmit FIFO full. |
| empty_o | out | 1 | Receive FIFO empty. |

`div0`, `div1` and `loop` may change at any time; every rule below uses their current values.

## Reset

`rst` = 0 is reset. The FIFO read and write pointers and the DPLL state reset **asynchronously** (as soon
as `rst` falls); every other register with a reset value resets on a rising edge while `rst` = 0.
Registers listed with "no reset" keep following their normal per-clock rule during reset, using the
other registers' current values; registers that reset on a rising edge still hold their pre-reset values
during the first reset cycle. As everywhere in this spec, every rule uses the values before the edge,
even when the same edge also updates them. At power-up, hold reset for at least 8 cycles.

## FIFOs (`sasc_fifo4`, one for each direction)

Each FIFO has 4 data entries (no reset), a 2-bit write pointer `wp` and read pointer `rp` (reset 0), and
a guard flag `gb` (reset 0). On each clock edge:

- a write stores the input byte at entry `wp` and increments `wp` (mod 4);
- a read increments `rp` (mod 4);
- `gb` becomes 1 if there is a write and `wp + 1` (mod 4) equals `rp`; otherwise it becomes 0 if there
  is a read; otherwise it holds.

`empty` = (`wp` == `rp`) and `gb` = 0; `full` = (`wp` == `rp`) and `gb` = 1. The output byte is entry `rp`,
combinationally. Writes and reads are **not** blocked by full or empty: a write to a full FIFO still
overwrites entry `wp` and moves `wp`, and a read of an empty FIFO still moves `rp`; either leaves the
pointers apart with `gb` unchanged by that rule, so the FIFO then reports neither full nor empty. A
write and a read in the same cycle both take effect.

- **Transmit FIFO:** written by `we_i` with `din_i`; read by the transmitter's load (below). `full_o` is
  its full flag.
- **Receive FIFO:** written by the receiver (below); read by `re_i`. `dout_o` is its output byte and
  `empty_o` its empty flag. `dout_o` is undefined for an entry that was never written.

## Baud generator (`sasc_brg`)

Registers, updated on every clock edge:

| Register | Reset | Next value |
|---|---|---|
| `ps` (8-bit) | 0 | 0 if `ps_clr` = 1, else `ps` + 1 (mod 256) |
| `ps_clr` | no reset | (`ps` == `div0`) |
| `br_cnt` (8-bit) | 0 | 0 if `br_clr` = 1; else `br_cnt` + 1 (mod 256) if `ps_clr` = 1; else hold |
| `br_clr` | no reset | (`br_cnt` == `div1`) |
| `x4_r` | no reset | `br_clr` |
| `x4_t` | no reset | `br_clr` and not `x4_r` |
| `sio_ce_x4` | no reset | `x4_t` |
| `cnt` (2-bit) | 0 | `cnt` + 1 (mod 4) if (`br_clr` and not `x4_r`), else hold |
| `sio_ce_r` | no reset | (`cnt` == 0) |
| `sio_ce` | no reset | (`cnt` == 0) and not `sio_ce_r` |

In words: with a steady `div0` >= 1, `ps_clr` pulses once every `div0` + 2 cycles; with `div0` = 0 held
since reset it stays high every cycle. Each `ps_clr` cycle advances `br_cnt`, and one cycle after
`br_cnt` equals `div1` it is cleared (`ps_clr` is ignored while `br_clr` is high). When `div0` or `div1`
changes while running, the counters simply continue under the table from their current values (a counter
above its new limit counts on to 255 and wraps first). The table is the definition; there is no simpler
exact formula for the tick period. Each rising edge of `br_clr` gives a one-cycle tick **`sio_ce_x4`** two cycles later. Every
4th such tick (when `cnt` wraps to 0) is also a **`sio_ce`** tick, in the same cycle. (Exception: a
reset that clears a nonzero `cnt` can give one `sio_ce` without `sio_ce_x4`, during the reset or within
two cycles after it.) `sio_ce` is the
bit-rate tick for the transmitter; `sio_ce_x4` is four per bit for the DPLL. With `div1` = 0 held since reset,
`br_cnt` stays 0 and `br_clr` stays high, so there are no ticks. After a change to `div1` = 0 while
running, ticks may continue; the table decides.

## Transmitter

Registers (all updated on every clock edge):

| Register | Reset | Next value |
|---|---|---|
| `txf_empty_r` | 1 | on a `sio_ce` cycle: the transmit FIFO's empty flag; otherwise hold |
| `load` | no reset | not `txf_empty_r` and not `shift_en` and not `cts_i` |
| `hold_reg` (10-bit) | no reset | on `load_e`: {1, transmit FIFO head byte, 0}; else if `shift_en` and `sio_ce`: {1, `hold_reg`[9:1]}; else hold |
| `tx_bit_cnt` (4-bit) | 9 | on `load_e`: 0; else if `shift_en` and `sio_ce`: + 1; else hold |
| `shift_en` | no reset | (`tx_bit_cnt` != 9) |
| `shift_en_r` | 0 | on a `sio_ce` cycle: `shift_en`; otherwise hold |
| `txd_o` | 1 | on a `sio_ce` cycle: `hold_reg`[0] if (`shift_en` or `shift_en_r`), else 1; otherwise hold |

`load_e` = `load` and `sio_ce` (combinational). It is the transmit FIFO's read: on that edge the head
byte is popped and copied into `hold_reg`.

In words: the transmitter only notices a non-empty FIFO at a `sio_ce` tick (`txf_empty_r`), decides to
load one cycle later (`load`, which `cts_i` = 1 blocks), and loads at the next `sio_ce` after that.
`hold_reg` then shifts out start bit, 8 data bits LSB first, and stop bit, one per `sio_ce`, and `txd_o`
shows each bit one `sio_ce` after `hold_reg`[0] holds it. `cts_i` is only checked before a frame starts;
raising it mid-frame does not stop the frame.

## Receiver

**Input pipeline.** The receiver input is `rxd` = `txd_o` when `loop` = 1, else `rxd_i`. It passes
through a 6-stage shift register `d[0..5]` (`d[0]` takes `rxd`, `d[k]` takes `d[k-1]`) and then two more
registers, `rxd_s` (takes `d[5]`) and `rxd_r` (takes `rxd_s`). None of these have a reset. So `d[1]` is
`rxd` delayed 2 cycles, `rxd_s` delayed 7 and `rxd_r` delayed 8.

**DPLL.** It produces the receiver's sample tick `rx_sio_ce`.

| Register | Reset | Next value |
|---|---|---|
| `rxd_r1` | no reset | on a `sio_ce_x4` cycle: `rxd_s`; otherwise hold |
| `change` | 0 | 1 if `d[1]` != `rxd_r1` or `d[1]` != `rxd_s`; else 0 on a `sio_ce_x4` cycle; else hold |
| `dpll_state` (2-bit) | 1 (asynchronous) | on a `sio_ce_x4` cycle: next state (table below); otherwise hold |
| `ce_r1` | no reset | (`dpll_state` == 1) |
| `ce_r2` | no reset | `ce_r1` |
| `rx_sio_ce` | no reset | `ce_r1` and not `ce_r2` |

| `dpll_state` | next if `change` = 0 | next if `change` = 1 |
|---|---|---|
| 0 | 1 | 0 |
| 1 | 2 | 3 |
| 2 | 3 | 0 |
| 3 | 0 | 0 |

So with no input changes the state cycles 1, 2, 3, 0 and `rx_sio_ce` pulses for one cycle, two cycles
after the state enters 1. A detected change moves the phase: it holds state 0, skips state 2, or sends
state 2 back to 0.

**Frame receiver.** `start` = (`rxd_r` == 1 and `rxd_s` == 0), combinational.

| Register | Reset | Next value |
|---|---|---|
| `rx_bit_cnt` (4-bit) | 10 | 0 if (not `rx_go` and `start`); else + 1 if (`rx_go` and `rx_sio_ce`); else hold |
| `rx_go` | no reset | (`rx_bit_cnt` != 10) |
| `rxr` (10-bit) | no reset | {`rxd_s`, `rxr`[9:1]} if (`rx_go` and `rx_sio_ce`); else hold |
| `rx_valid` | no reset | (`rx_bit_cnt` == 9) |
| `rx_valid_r` | no reset | `rx_valid` |
| `rts_o` | no reset | the receive FIFO's full flag |

The receive FIFO write is `rx_we` = `rx_valid` and not `rx_valid_r` and not (receive FIFO full), with
data `rxr`[9:2]. A falling edge of `rxd_s` while the receiver is idle starts a frame; it then shifts in
one sample per `rx_sio_ce`. When the 9th sample is in (`rx_bit_cnt` = 9), the first sample is in
`rxr`[1] and the 8 data bits in `rxr`[9:2]. `rx_we` is high in the cycle after `rx_bit_cnt` becomes 9,
so the byte enters the FIFO on that cycle's closing edge, unless the receive FIFO is full, in which case
it is dropped. The 10th sample (the stop bit) is shifted
in but never checked, and the receiver then returns to idle. The start bit's value is not checked either.
