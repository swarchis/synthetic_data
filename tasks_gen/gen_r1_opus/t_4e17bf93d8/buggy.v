// ============================================================================
// gen_r1_opus.v
//
// gen_uart : 16550-style UART with an APB3 slave interface.
//
//   * 16-entry TX FIFO and 16-entry RX FIFO (1-entry holding registers with
//     16450 overwrite behaviour when the FIFOs are disabled)
//   * 16-bit baud divisor plus 4-bit fractional divisor, 16 ticks per bit
//   * 5 to 8 data bits, none / odd / even / stick parity, 1, 1.5 or 2 stop bits
//   * receive pin synchronizer, programmable glitch filter, 3-sample majority
//     with noise detection
//   * framing error resynchronization (the bad stop bit is taken as the next
//     start bit), break detection with wait-for-mark
//   * receive holding stage between the receiver and the RX FIFO
//   * per-character parity / framing / break / noise flags stored with the
//     data and latched into status when the character reaches the FIFO head
//   * latched character timeout measured in character times
//   * programmable RX FIFO trigger level, overrun detection
//   * programmable THRE interrupt mode with a TX FIFO empty trigger
//   * send-break request, transmit halt
//   * RS-485 multidrop auto address detection
//   * modem status register driven from MCR in loopback
//   * line control protection with busy-detect interrupt
//   * 16550 interrupt identification with fixed priorities, registered IRQ
//   * internal loopback
//
// Modules in this file:
//   gen_uart          top level: APB registers, line status, interrupts
//   gen_uart_baud     baud tick generator with fractional divisor
//   gen_uart_fifo     16-entry FIFO with per-entry flags
//   gen_uart_tx       transmitter
//   gen_uart_rxfilt   receive pin synchronizer and glitch filter
//   gen_uart_rx       receiver and receive holding stage
//   gen_uart_msr      modem status register
// ============================================================================


// ----------------------------------------------------------------------------
// Baud tick generator.
//
// A 17-bit down counter. When the counter is 0 it loads the divisor. When it
// is 1 (a tick) it reloads the divisor, plus one extra cycle whenever adding
// the fraction to a 4-bit accumulator carries out. Otherwise it decrements.
// A divisor of 0 holds the counter and the accumulator at 0 and stops all
// ticks. A new divisor or fraction is used at the next reload.
// ----------------------------------------------------------------------------
module gen_uart_baud (
  input  wire        clk,
  input  wire        rst_n,
  input  wire [15:0] divisor,
  input  wire [3:0]  frac,
  output wire        tick
);
  // TODO: implement the module
endmodule


// ----------------------------------------------------------------------------
// 16-entry FIFO with per-entry flag bits.
//
//   clr       empties the FIFO; wins over push and pop in the same cycle
//   one_deep  limits the capacity to 1 entry; a push into the full 1-entry
//             FIFO without a pop replaces the stored entry (16450 holding
//             register behaviour)
//   push      stored at the tail if the FIFO is not full, or if a pop
//             happens in the same cycle; otherwise lost (16 deep) or
//             replaces the entry (1 deep)
//   pop       ignored when the FIFO is empty
//
// new_head pulses in a cycle at whose end a different entry becomes the head
// entry; new_head_flags are that entry's flags. Flag bits of an entry are
// cleared when the entry is popped or the FIFO is cleared, so flag_or (the
// OR of each flag bit over all slots) only covers stored entries.
// ----------------------------------------------------------------------------
module gen_uart_fifo #(
  parameter DW = 8,
  parameter FW = 3
) (
  input  wire          clk,
  input  wire          rst_n,
  input  wire          clr,
  input  wire          one_deep,
  input  wire          push,
  input  wire [DW-1:0] push_data,
  input  wire [FW-1:0] push_flags,
  input  wire          pop,
  output wire [DW-1:0] head_data,
  output wire [4:0]    count,
  output wire          full,
  output wire          push_ok,
  output wire          ovw,
  output wire          going_empty,
  output reg  [FW-1:0] flag_or,
  output wire          new_head,
  output wire [FW-1:0] new_head_flags
);
  // TODO: implement the module
endmodule


// ----------------------------------------------------------------------------
// Transmitter.
//
// Advances only on baud ticks. A frame can start on a tick where the
// transmitter is idle or on the last tick of its current frame, provided it
// is not halted. A pending break request wins over the TX FIFO: it sends a
// break frame (all zero up to the end of the stop period, then 32 ticks of
// mark) without popping the FIFO. Otherwise the head entry is taken. tn is
// the number of the current tick within the frame (the start tick is 0).
// Every bit lasts 16 ticks; the stop period lasts 16, 24 (1.5 stop bits,
// 5-bit characters) or 32 ticks. The frame format is captured at the start.
// ----------------------------------------------------------------------------
module gen_uart_tx (
  input  wire       clk,
  input  wire       rst_n,
  input  wire       tick,
  input  wire       halt,
  input  wire       brk_req,
  input  wire       fifo_ne,
  input  wire [7:0] fifo_head,
  input  wire [1:0] wls,
  input  wire       stb,
  input  wire       pen,
  input  wire       eps,
  input  wire       stick,
  output wire       start,
  output wire       load,
  output wire       busy,
  output reg        line
);
  // TODO: implement the module
endmodule


// ----------------------------------------------------------------------------
// Receive pin conditioning: two-flop synchronizer followed by a glitch filter.
//
// With glen = 0 the filter is bypassed (its output register still follows
// the synchronizer). With glen = n > 0, the filter output takes a new level
// only after the synchronized input has differed from the filter output on
// n consecutive clock edges.
// ----------------------------------------------------------------------------
module gen_uart_rxfilt (
  input  wire       clk,
  input  wire       rst_n,
  input  wire       rxd,
  input  wire [3:0] glen,
  output wire       out
);
  // TODO: implement the module
endmodule


// ----------------------------------------------------------------------------
// Receiver.
//
// Advances only on baud ticks. In idle, a tick that sees 0 starts a frame
// (that tick is phase 0 of the start bit). Each bit is 16 ticks long; the
// input is sampled at phases 7, 8 and 9 and the bit value is the majority of
// the three samples, decided at phase 9; samples that are not all equal mark
// the character as noisy. A start bit that votes 1 is rejected. The frame
// completes when the first stop bit is decided. The receiver then returns to
// idle; after a break it waits for a tick that sees 1; after any other
// framing error it resynchronizes, taking the stop bit as the start bit of a
// new frame. The frame format is captured at the start tick (or at the
// resynchronization).
//
// The completed character goes into a holding stage (cv and the c* outputs)
// for exactly one clock cycle, the transfer cycle, in which the top level
// decides whether to store it.
// ----------------------------------------------------------------------------
module gen_uart_rx (
  input  wire       clk,
  input  wire       rst_n,
  input  wire       tick,
  input  wire       rin,
  input  wire [1:0] wls,
  input  wire       pen,
  input  wire       eps,
  input  wire       stick,
  output reg        cv,
  output reg  [7:0] cdata,
  output reg        cpe,
  output reg        cfe,
  output reg        cbi,
  output reg        cne,
  output reg        caddr,
  output wire       busy,
  output wire       brk_wait
);
  // TODO: implement the module
endmodule


// ----------------------------------------------------------------------------
// Modem status register.
//
// The UART has no modem pins: CTS, DSR, RI and DCD are inactive (0) unless
// loopback is on, in which case they follow RTS, DTR, OUT1 and OUT2. The
// status bits are registered once; the delta bits latch every change of the
// registered status (RI only on its 1-to-0 trailing edge) and are cleared by
// a read of the register. A change at the same edge as the read wins.
// ----------------------------------------------------------------------------
module gen_uart_msr (
  input  wire       clk,
  input  wire       rst_n,
  input  wire       loop_en,
  input  wire       dtr,
  input  wire       rts,
  input  wire       out1,
  input  wire       out2,
  input  wire       rd_clr,
  output wire [7:0] msr
);
  // TODO: implement the module
endmodule


// ----------------------------------------------------------------------------
// Top level: APB3 slave, register file, line status and interrupt logic.
//
// Word offsets (PADDR[11:2]); PADDR[1:0] and PADDR[31:12] are ignored.
//   0x00  RBR (R) / THR (W)        DLL when LCR.DLAB = 1
//   0x04  IER                      DLM when LCR.DLAB = 1
//   0x08  IIR (R) / FCR (W)
//   0x0C  LCR
//   0x10  MCR
//   0x14  LSR
//   0x18  MSR
//   0x1C  SCR
//   0x20  TFL   TX FIFO level
//   0x24  RFL   RX FIFO level
//   0x28  GLF   glitch filter length
//   0x2C  RTO   receive timeout in character times
//   0x30  USR   UART status
//   0x34  DLF   fractional divisor
//   0x38  CTL   transmit halt, line control protection, send break,
//               auto address detection
//   0x3C  ADR   RS-485 station address
// ----------------------------------------------------------------------------
module gen_uart (
  input  wire        PCLK,
  input  wire        PRESETn,
  input  wire        PSEL,
  input  wire        PENABLE,
  input  wire        PWRITE,
  input  wire [31:0] PADDR,
  input  wire [31:0] PWDATA,
  output reg  [31:0] PRDATA,
  output wire        PREADY,
  input  wire        rxd_i,
  output wire        txd_o,
  output reg         IRQ
);
  // TODO: implement the module
endmodule
