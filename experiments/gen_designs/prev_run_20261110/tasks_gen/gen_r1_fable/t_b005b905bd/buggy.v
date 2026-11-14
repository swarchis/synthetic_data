// ---------------------------------------------------------------------------
// gen_uart: 16550-style UART with an APB3 slave interface
//
//   gen_uart         top level: APB decode, configuration registers, read mux
//   gen_uart_baud    baud tick generator (16 ticks per bit)
//   gen_uart_fifo    16-entry / single-entry synchronous FIFO
//   gen_uart_tx      transmitter
//   gen_uart_rxfilt  receive synchronizer, loopback mux and glitch filter
//   gen_uart_rx      receiver (majority-vote sampling)
//   gen_uart_rxstat  receive line status, FIFO error count, character timeout
//   gen_uart_intr    interrupt identification and interrupt request
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// Baud tick generator
// ---------------------------------------------------------------------------
module gen_uart_baud (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [15:0] div,        // divisor register
    input  wire        div_load,   // divisor register is being written
    input  wire [15:0] div_wdata,  // value being written
    output wire        tick        // 1/16 bit time strobe
);
  // TODO: implement the module
endmodule

// ---------------------------------------------------------------------------
// Synchronous FIFO: 16 entries when deep = 1, a single entry when deep = 0
// ---------------------------------------------------------------------------
module gen_uart_fifo #(
    parameter DW = 8
) (
    input  wire          clk,
    input  wire          rst_n,
    input  wire          clr,      // synchronous clear, wins over push and pop
    input  wire          deep,     // 1: 16 entries, 0: single entry
    input  wire          push,
    input  wire [DW-1:0] din,
    input  wire          pop,
    output wire [DW-1:0] dout,     // head entry
    output wire [DW-1:0] dnext,    // entry behind the head
    output wire [4:0]    level,
    output wire          empty,
    output wire          wr_new,   // din stored as a new entry
    output wire          wr_over,  // din replaces the single entry (deep = 0)
    output wire          wr_drop,  // din discarded (deep = 1, FIFO full)
    output wire          rd_ok     // head entry removed
);
  // TODO: implement the module
endmodule

// ---------------------------------------------------------------------------
// Transmitter
// ---------------------------------------------------------------------------
module gen_uart_tx (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       tick,
    input  wire [1:0] wls,         // word length select
    input  wire       stb,         // two stop bits
    input  wire       pen,         // parity enable
    input  wire       eps,         // even parity select
    input  wire       sp,          // stick parity
    input  wire       fifo_empty,
    input  wire [7:0] fifo_data,
    output wire       fifo_pop,
    output wire       serial,      // line before break and loopback gating
    output wire       active
);
  // TODO: implement the module
endmodule

// ---------------------------------------------------------------------------
// Receive input path: two-flop synchronizer, loopback mux, glitch filter
// ---------------------------------------------------------------------------
module gen_uart_rxfilt (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       rxd_i,
    input  wire       loop,        // take loop_in instead of the pin
    input  wire       loop_in,
    input  wire [3:0] width,       // filter width in clock cycles, 0 = bypass
    output wire       rxf          // receiver input
);
  // TODO: implement the module
endmodule

// ---------------------------------------------------------------------------
// Receiver
// ---------------------------------------------------------------------------
module gen_uart_rx (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        tick,
    input  wire        rxf,
    input  wire [1:0]  wls,
    input  wire        pen,
    input  wire        eps,
    input  wire        sp,
    output wire        done,       // a character completes in this cycle
    output wire [10:0] char,       // {BI, FE, PE, data}
    output wire        active
);
  // TODO: implement the module
endmodule

// ---------------------------------------------------------------------------
// Receive status: OE/PE/FE/BI latches, FIFO error count, character timeout
// ---------------------------------------------------------------------------
module gen_uart_rxstat (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       tick,
    input  wire       fifoen,
    input  wire [1:0] wls,
    input  wire       stb,
    input  wire       pen,
    input  wire       rx_done,     // a character completes (stored or not)
    input  wire       rx_clr,      // receive FIFO is being cleared
    input  wire       wr_new,      // receive FIFO write events
    input  wire       wr_over,
    input  wire       wr_drop,
    input  wire       rd_ok,       // receive FIFO head removed
    input  wire       rx_empty,
    input  wire [4:0] rx_level,
    input  wire [2:0] din_flags,   // {BI, FE, PE} of the completing character
    input  wire [2:0] head_flags,  // of the head entry
    input  wire [2:0] next_flags,  // of the entry behind the head
    input  wire       rd_lsr,
    output reg        oe,
    output reg        pe,
    output reg        fe,
    output reg        bi,
    output wire       fifo_err,
    output wire       to_flag
);
  // TODO: implement the module
endmodule

// ---------------------------------------------------------------------------
// Interrupt identification and interrupt request
// ---------------------------------------------------------------------------
module gen_uart_intr (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [2:0] ier,         // {ELSI, ETBEI, ERBFI}
    input  wire       ls_any,      // OE | PE | FE | BI
    input  wire       fifoen,
    input  wire [1:0] rxtrig,
    input  wire [4:0] rx_level,
    input  wire       to_flag,
    input  wire       tx_empty,
    input  wire       wr_thr,      // write to THR
    input  wire       etbei_rise,  // IER write turning ETBEI on
    input  wire       rd_iir,      // read of IIR
    output wire [3:0] iid,         // IIR[3:0]
    output reg        thre_ip,     // THR-empty interrupt latch
    output reg        irq
);
  // TODO: implement the module
endmodule

// ---------------------------------------------------------------------------
// Top level
// ---------------------------------------------------------------------------
module gen_uart (
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    input  wire [31:0] PADDR,
    input  wire [31:0] PWDATA,
    output wire [31:0] PRDATA,
    output wire        PREADY,
    output wire        IRQ,
    input  wire        rxd_i,
    output wire        txd_o
);
  // TODO: implement the module
endmodule
