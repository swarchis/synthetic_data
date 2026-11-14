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

    // ---- states ------------------------------------------------------------
    localparam [2:0] S_IDLE  = 3'd0;   // no command
    localparam [2:0] S_WAIT  = 3'd1;   // command pending, CS high
    localparam [2:0] S_SETUP = 3'd2;   // CS low, before the first cell
    localparam [2:0] S_LO    = 3'd3;   // first half of a cell (SCK low)
    localparam [2:0] S_HI    = 3'd4;   // second half of a cell (SCK high)
    localparam [2:0] S_GAP   = 3'd5;   // paused at a data byte boundary
    localparam [2:0] S_HOLD  = 3'd6;   // CS low, after the last cell

    // ---- frame phases ------------------------------------------------------
    localparam [1:0] P_OPC = 2'd0;
    localparam [1:0] P_ADR = 2'd1;
    localparam [1:0] P_DUM = 2'd2;
    localparam [1:0] P_DAT = 2'd3;

    reg [2:0]  state;
    reg [1:0]  phase;

    // captured command
    reg [7:0]  k_opc;
    reg [1:0]  k_amode;
    reg [3:0]  k_dummy;
    reg        k_dir;
    reg        k_poll;
    reg [31:0] k_addr;
    reg [15:0] k_len;
    reg [2:0]  k_pbit;
    reg        k_ppol;
    reg [7:0]  k_pmax;
    reg [15:0] k_pint;

    // captured frame timing
    reg [7:0]  r_div;
    reg [3:0]  r_csh;
    reg [3:0]  r_csd;
    reg        r_mode;
    reg        r_late;

    // counters and shifters
    reg [7:0]  tcnt;      // half-period timer
    reg [3:0]  scnt;      // setup / hold half-period counter
    reg [4:0]  ccnt;      // cells left in the current group, minus one
    reg [15:0] bleft;     // data bytes not yet started in this frame
    reg [12:0] dsel;      // deselect timer (PCLK cycles)
    reg [15:0] ival;      // poll interval timer (PCLK cycles)
    reg [31:0] osh;       // output shift register (bits after the current one)
    reg [7:0]  ish;       // input shift register
    reg        aborted;   // abort seen during this command
    reg        matched;   // last status byte had the target bit value

    // ---- state decode --------------------------------------------------------
    wire st_idle  = (state == S_IDLE);
    wire st_wait  = (state == S_WAIT);
    wire st_setup = (state == S_SETUP);
    wire st_lo    = (state == S_LO);
    wire st_hi    = (state == S_HI);
    wire st_gap   = (state == S_GAP);
    wire st_hold  = (state == S_HOLD);
    wire st_cells = st_setup | st_lo | st_hi | st_gap;
    wire st_frame = st_cells | st_hold;

    // ---- half-period timer ---------------------------------------------------
    wire       tick     = (tcnt == 8'd0);
    wire [7:0] tcnt_nxt = tick ? r_div : (tcnt - 8'd1);

    // ---- data direction --------------------------------------------------------
    wire wr_dat = k_dir & ~k_poll;    // data bytes come from the TX FIFO
    wire rd_dat = ~k_dir & ~k_poll;   // data bytes go to the RX FIFO

    // ---- per-edge events -------------------------------------------------------
    wire cut      = abort & st_cells;                        // abort into hold
    wire first    = st_setup & tick & ~abort & (scnt == 4'd0);
    wire lo_tick  = st_lo & tick & ~abort;
    wire hi_tick  = st_hi & tick & ~abort;
    wire gap_tick = st_gap & tick & ~abort;
    wire hold_end = st_hold & tick & (scnt == 4'd0);

    // MISO sample point: SCK rising edge, or end of the high half when LATE = 1
    wire       sample  = r_late ? hi_tick : lo_tick;
    wire [7:0] ish_nxt = {ish[6:0], miso_s};
    assign rx_byte = r_late ? ish_nxt : ish;

    // a cell ends; either the group continues or the group is complete
    wire nxt_cell = hi_tick & (ccnt != 5'd0);
    wire grp_end  = hi_tick & (ccnt == 5'd0);
    wire byte_end = grp_end & (phase == P_DAT);

    // what follows a completed group
    wire to_adr = (phase == P_OPC) & (k_amode != 2'd0);
    wire to_dum = ~to_adr & ((phase == P_OPC) | (phase == P_ADR)) &
                  (k_dummy != 4'd0);
    wire to_dat = ~to_adr & ~to_dum & (bleft != 16'd0);
    wire to_hld = grp_end & ~to_adr & ~to_dum & ~to_dat;

    // data byte start (with FIFO backpressure)
    wire dat_ok    = wr_dat ? ~tx_empty : (rd_dat ? rx_room : 1'b1);
    wire dat_try   = (grp_end & to_dat) | gap_tick;
    wire dat_start = dat_try & dat_ok;
    wire to_gap    = grp_end & to_dat & ~dat_ok;
    wire adr_start = grp_end & to_adr;
    wire dum_start = grp_end & to_dum;

    wire cell_start = first | nxt_cell | adr_start | dum_start | dat_start;

    assign tx_pop  = dat_start & wr_dat;
    assign rx_push = byte_end & rd_dat;

    // ---- command end ------------------------------------------------------------
    wire pmax_hit = (k_pmax != 8'd0) & (pcount == k_pmax);
    wire kill     = aborted | abort;
    wire again    = hold_end & ~kill & k_poll & ~matched & ~pmax_hit;

    assign ev_abort = (hold_end & kill) | (st_wait & abort);
    assign ev_done  = hold_end & ~kill & (~k_poll | matched);
    assign ev_tmo   = hold_end & ~kill & k_poll & ~matched & pmax_hit;

    // ---- CS assertion ---------------------------------------------------------
    wire cs_fall = st_wait & ~abort & (dsel == 13'd0) & (ival == 16'd0);

    // minimum deselect time of the frame that is ending, in PCLK cycles
    wire [12:0] dsel_len = ({9'd0, r_csd} + 13'd1) * ({5'd0, r_div} + 13'd1);

    assign busy  = ~st_idle;
    assign stall = st_gap;

    // ---- state register -------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            state <= S_IDLE;
        else if (go)
            state <= S_WAIT;
        else if (st_wait & abort)
            state <= S_IDLE;
        else if (cs_fall)
            state <= S_SETUP;
        else if (cut | to_hld)
            state <= S_HOLD;
        else if (to_gap)
            state <= S_GAP;
        else if (cell_start)
            state <= S_LO;
        else if (lo_tick)
            state <= S_HI;
        else if (hold_end)
            state <= again ? S_WAIT : S_IDLE;
    end

    // ---- captured command -------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            k_opc   <= 8'd0;
            k_amode <= 2'd0;
            k_dummy <= 4'd0;
            k_dir   <= 1'b0;
            k_poll  <= 1'b0;
            k_addr  <= 32'd0;
            k_len   <= 16'd0;
            k_pbit  <= 3'd0;
            k_ppol  <= 1'b0;
            k_pmax  <= 8'd0;
            k_pint  <= 16'd0;
        end else if (go) begin
            k_opc   <= c_opc;
            k_amode <= c_amode;
            k_dummy <= c_dummy;
            k_dir   <= c_dir;
            k_poll  <= c_poll;
            k_addr  <= c_addr;
            k_len   <= c_len;
            k_pbit  <= c_pbit;
            k_ppol  <= c_ppol;
            k_pmax  <= c_pmax;
            k_pint  <= c_pint;
        end
    end

    // ---- captured frame timing ------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            r_div  <= 8'd0;
            r_csh  <= 4'd0;
            r_csd  <= 4'd0;
            r_mode <= 1'b0;
            r_late <= 1'b0;
        end else if (cs_fall) begin
            r_div  <= f_div;
            r_csh  <= f_csh;
            r_csd  <= f_csd;
            r_mode <= f_mode;
            r_late <= f_late;
        end
    end

    // ---- half-period timer -------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            tcnt <= 8'd0;
        else if (cs_fall)
            tcnt <= f_div;
        else if (cut)
            tcnt <= r_div;
        else if (st_frame)
            tcnt <= tcnt_nxt;
    end

    // ---- setup / hold counter -----------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            scnt <= 4'd0;
        else if (cs_fall)
            scnt <= f_css;
        else if (cut | to_hld)
            scnt <= r_csh;
        else if ((st_setup | st_hold) & tick & (scnt != 4'd0))
            scnt <= scnt - 4'd1;
    end

    // ---- cell counter, phase and byte counter -----------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ccnt <= 5'd0;
        else if (first | dat_start)
            ccnt <= 5'd7;
        else if (nxt_cell)
            ccnt <= ccnt - 5'd1;
        else if (adr_start)
            ccnt <= k_amode[1] ? 5'd31 : 5'd23;
        else if (dum_start)
            ccnt <= {1'b0, k_dummy} - 5'd1;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            phase <= P_OPC;
        else if (first)
            phase <= P_OPC;
        else if (adr_start)
            phase <= P_ADR;
        else if (dum_start)
            phase <= P_DUM;
        else if (grp_end & to_dat)
            phase <= P_DAT;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            bleft <= 16'd0;
        else if (cs_fall)
            bleft <= k_poll ? 16'd1 : k_len;
        else if (dat_start)
            bleft <= bleft - 16'd1;
    end

    // ---- deselect and poll interval timers ----------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            dsel <= 13'd0;
        else if (hold_end)
            dsel <= dsel_len - 13'd1;
        else if (dsel != 13'd0)
            dsel <= dsel - 13'd1;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ival <= 16'd0;
        else if (again)
            ival <= (k_pint == 16'd0) ? 16'd0 : (k_pint - 16'd1);
        else if (go)
            ival <= 16'd0;
        else if (ival != 16'd0)
            ival <= ival - 16'd1;
    end

    // ---- output shift register and pins -------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            osh <= 32'd0;
        else if (first)
            osh <= {k_opc[6:0], 25'd0};
        else if (nxt_cell)
            osh <= {osh[30:0], 1'b0};
        else if (adr_start)
            osh <= k_amode[1] ? {k_addr[30:0], 1'b0} : {k_addr[22:0], 9'd0};
        else if (dum_start)
            osh <= 32'd0;
        else if (dat_start)
            osh <= wr_dat ? {tx_head[6:0], 25'd0} : 32'd0;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            mosi <= 1'b0;
        else if (hold_end)
            mosi <= 1'b0;
        else if (first)
            mosi <= k_opc[7];
        else if (nxt_cell)
            mosi <= osh[31];
        else if (adr_start)
            mosi <= k_amode[1] ? k_addr[31] : k_addr[23];
        else if (dum_start)
            mosi <= 1'b0;
        else if (dat_start)
            mosi <= wr_dat & tx_head[7];
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            sck <= 1'b0;
        else if (st_idle | st_wait | hold_end)
            sck <= f_mode;
        else if (cut | to_hld | to_gap)
            sck <= r_mode;
        else if (cell_start)
            sck <= 1'b0;
        else if (lo_tick)
            sck <= 1'b1;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            cs_n <= 1'b1;
        else if (cs_fall)
            cs_n <= 1'b0;
        else if (hold_end)
            cs_n <= 1'b1;
    end

    // ---- input shift register ---------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ish <= 8'd0;
        else if (sample)
            ish <= ish_nxt;
    end

    // ---- abort flag ---------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            aborted <= 1'b0;
        else if (go)
            aborted <= 1'b0;
        else if (abort & st_frame)
            aborted <= 1'b1;
    end

    // ---- byte and poll bookkeeping --------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            dcount <= 16'd0;
        else if (go)
            dcount <= 16'd0;
        else if (byte_end)
            dcount <= dcount + 16'd1;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            plast   <= 8'd0;
            pcount  <= 8'd0;
            matched <= 1'b0;
        end else if (go) begin
            pcount  <= 8'd0;
            matched <= 1'b0;
        end else if (byte_end & k_poll) begin
            plast   <= rx_byte;
            pcount  <= pcount + 8'd1;
            matched <= (rx_byte[k_pbit] == k_ppol);
        end
    end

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
