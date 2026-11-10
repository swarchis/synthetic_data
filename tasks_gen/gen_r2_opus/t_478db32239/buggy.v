// =============================================================================
// gen_r2_opus.v
//
// gen_spiflash: single-lane SPI NOR flash controller with an APB3 slave port.
//
//   * software command register: opcode, 0 / 3 / 4 address bytes, 0 to 15
//     dummy cycles, data length and direction
//   * SCK divider, SPI modes 0 and 3, optional late (full-cycle) MISO sampling
//   * programmable chip-select setup, hold and minimum deselect times
//   * 8-entry TX and RX data FIFOs; the serial clock pauses at data byte
//     boundaries while the TX FIFO is empty or the RX FIFO has no room
//   * automatic status polling with a poll interval and a poll-count timeout
//   * done / error / timeout interrupts, abort
//
// Modules in this file:
//   gen_spiflash  top level: APB register file, error flags, interrupts
//   spf_engine    frame sequencer: CS timing, SCK, shift registers, polling
//   spf_fifo      8 x 8-bit synchronous FIFO (one for TX, one for RX)
//   spf_sync      two-flop input synchronizer (MISO)
//
// Single clock (PCLK), asynchronous active-low reset (PRESETn).
// =============================================================================


// -----------------------------------------------------------------------------
// spf_sync: two-flop synchronizer
// -----------------------------------------------------------------------------
module spf_sync (
    input  wire clk,
    input  wire rst_n,
    input  wire d,
    output wire q
);
    reg s1;
    reg s2;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            s1 <= 1'b0;
            s2 <= 1'b0;
        end else begin
            s1 <= d;
            s2 <= s1;
        end
    end

    assign q = s2;
endmodule


// -----------------------------------------------------------------------------
// spf_fifo: 8-entry, 8-bit synchronous FIFO
//
// A push into a full FIFO and a pop from an empty FIFO are ignored. A push and
// a pop in the same cycle both happen. A flush empties the FIFO at the edge and
// overrides any push or pop in that cycle. dout is the entry at the read
// pointer (stale when the FIFO is empty; the top level masks it).
// -----------------------------------------------------------------------------
module spf_fifo (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       flush,
    input  wire       push,
    input  wire [7:0] din,
    input  wire       pop,
    output wire [7:0] dout,
    output reg  [3:0] level,
    output wire       full,
    output wire       empty
);
    reg [63:0] mem;
    reg [2:0]  wptr;
    reg [2:0]  rptr;

    assign full  = (level == 4'd8);
    assign empty = (level == 4'd0);

    wire push_ok = push & ~full;
    wire pop_ok  = pop & ~empty;

    assign dout = mem[{rptr, 3'b000} +: 8];

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            mem   <= 64'd0;
            wptr  <= 3'd0;
            rptr  <= 3'd0;
            level <= 4'd0;
        end else if (flush) begin
            wptr  <= 3'd0;
            rptr  <= 3'd0;
            level <= 4'd0;
        end else begin
            if (push_ok) begin
                mem[{wptr, 3'b000} +: 8] <= din;
                wptr <= wptr + 3'd1;
            end
            if (pop_ok)
                rptr <= rptr + 3'd1;
            if (push_ok & ~pop_ok)
                level <= level + 4'd1;
            else if (pop_ok & ~push_ok)
                level <= level - 4'd1;
        end
    end
endmodule


// -----------------------------------------------------------------------------
// spf_engine: SPI frame sequencer
//
// A command runs one frame (or, for status polling, a series of frames). A
// frame is: CS falls, setup time, opcode cells, address cells, dummy cells,
// data cells, hold time, CS rises. Every cell is one SCK period made of two
// half-periods: the first with SCK low, the second with SCK high. All timing
// is counted in half-periods of DIV+1 PCLK cycles.
//
// Command fields are captured when the command launches. Frame timing fields
// (DIV, CS times, MODE, LATE) are captured each time CS falls.
// -----------------------------------------------------------------------------
module spf_engine (
    input  wire        clk,
    input  wire        rst_n,

    // command launch (fields captured at the launch edge; only while idle)
    input  wire        go,
    input  wire [7:0]  c_opc,
    input  wire [1:0]  c_amode,
    input  wire [3:0]  c_dummy,
    input  wire        c_dir,
    input  wire        c_poll,
    input  wire [31:0] c_addr,
    input  wire [15:0] c_len,
    input  wire [2:0]  c_pbit,
    input  wire        c_ppol,
    input  wire [7:0]  c_pmax,
    input  wire [15:0] c_pint,

    // frame timing (live register values, captured when CS falls)
    input  wire [7:0]  f_div,
    input  wire [3:0]  f_css,
    input  wire [3:0]  f_csh,
    input  wire [3:0]  f_csd,
    input  wire        f_mode,
    input  wire        f_late,

    // abort request (CTRL write with ABORT = 1)
    input  wire        abort,

    // synchronized MISO
    input  wire        miso_s,

    // TX FIFO
    input  wire        tx_empty,
    input  wire [7:0]  tx_head,
    output wire        tx_pop,

    // RX FIFO
    input  wire        rx_room,
    output wire        rx_push,
    output wire [7:0]  rx_byte,

    // pins
    output reg         sck,
    output reg         cs_n,
    output reg         mosi,

    // status
    output wire        busy,
    output wire        stall,
    output reg  [15:0] dcount,
    output reg  [7:0]  plast,
    output reg  [7:0]  pcount,

    // command end events (high in the cycle before the edge that ends it)
    output wire        ev_done,
    output wire        ev_tmo,
    output wire        ev_abort
);
  // TODO: missing logic
endmodule


// -----------------------------------------------------------------------------
// gen_spiflash: top level
// -----------------------------------------------------------------------------
module gen_spiflash (
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    input  wire [31:0] PADDR,
    input  wire [31:0] PWDATA,
    output reg  [31:0] PRDATA,
    output wire        PREADY,
    output wire        IRQ,
    output wire        sck_o,
    output wire        cs_n_o,
    output wire        mosi_o,
    input  wire        miso_i
);
  // TODO: missing logic
endmodule
