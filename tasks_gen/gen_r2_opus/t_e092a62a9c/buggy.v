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

    // ---- register offsets (word index = PADDR[11:2]) ------------------------------
    localparam [9:0] A_CTRL     = 10'h000;   // 0x00
    localparam [9:0] A_CLKDIV   = 10'h001;   // 0x04
    localparam [9:0] A_CSTIME   = 10'h002;   // 0x08
    localparam [9:0] A_CMD      = 10'h003;   // 0x0C
    localparam [9:0] A_ADDR     = 10'h004;   // 0x10
    localparam [9:0] A_LEN      = 10'h005;   // 0x14
    localparam [9:0] A_TXDATA   = 10'h006;   // 0x18
    localparam [9:0] A_RXDATA   = 10'h007;   // 0x1C
    localparam [9:0] A_STATUS   = 10'h008;   // 0x20
    localparam [9:0] A_POLLCFG  = 10'h009;   // 0x24
    localparam [9:0] A_POLLSTAT = 10'h00A;   // 0x28
    localparam [9:0] A_INTEN    = 10'h00B;   // 0x2C
    localparam [9:0] A_INTSTAT  = 10'h00C;   // 0x30
    localparam [9:0] A_ERRSRC   = 10'h00D;   // 0x34
    localparam [9:0] A_ID       = 10'h00E;   // 0x38

    localparam [31:0] ID_VALUE  = 32'h5346_0102;

    // ---- APB decode -----------------------------------------------------------------
    wire [9:0] word = PADDR[11:2];
    wire       wr   = PSEL & PENABLE & PWRITE;
    wire       rd   = PSEL & PENABLE & ~PWRITE;

    wire wr_ctrl     = wr & (word == A_CTRL);
    wire wr_clkdiv   = wr & (word == A_CLKDIV);
    wire wr_cstime   = wr & (word == A_CSTIME);
    wire wr_cmd      = wr & (word == A_CMD);
    wire wr_addr     = wr & (word == A_ADDR);
    wire wr_len      = wr & (word == A_LEN);
    wire wr_txdata   = wr & (word == A_TXDATA);
    wire wr_pollcfg  = wr & (word == A_POLLCFG);
    wire wr_inten    = wr & (word == A_INTEN);
    wire wr_intstat  = wr & (word == A_INTSTAT);
    wire wr_errsrc   = wr & (word == A_ERRSRC);
    wire rd_rxdata   = rd & (word == A_RXDATA);

    assign PREADY = 1'b1;

    // ---- registers ------------------------------------------------------------------
    reg        ctrl_en;
    reg        ctrl_mode;
    reg        ctrl_late;
    reg [7:0]  div;
    reg [3:0]  css;
    reg [3:0]  csh;
    reg [3:0]  csd;
    reg [7:0]  cmd_opc;
    reg [1:0]  cmd_amode;
    reg [3:0]  cmd_dummy;
    reg        cmd_dir;
    reg        cmd_poll;
    reg [31:0] addr;
    reg [15:0] len;
    reg [2:0]  pbit;
    reg        ppol;
    reg [7:0]  pmax;
    reg [15:0] pint;
    reg [2:0]  inten;
    reg        st_done;
    reg        st_tmo;
    reg [4:0]  errsrc;
    reg        irq_q;

    // ---- engine and FIFO interconnect -------------------------------------------------
    wire        busy;
    wire        stall;
    wire [15:0] dcount;
    wire [7:0]  plast;
    wire [7:0]  pcount;
    wire        ev_done;
    wire        ev_tmo;
    wire        ev_abort;
    wire        miso_s;

    wire        tx_pop;
    wire [7:0]  tx_head;
    wire [3:0]  tx_level;
    wire        tx_full;
    wire        tx_empty;

    wire        rx_push;
    wire [7:0]  rx_byte;
    wire [7:0]  rx_head;
    wire [3:0]  rx_level;
    wire        rx_full;
    wire        rx_empty;

    // ---- CTRL actions -------------------------------------------------------------------
    wire abort  = wr_ctrl & PWDATA[10];
    wire tx_clr = wr_ctrl & (PWDATA[8] | PWDATA[10]);
    wire rx_clr = wr_ctrl & (PWDATA[9] | PWDATA[10]);

    // ---- command launch -----------------------------------------------------------------
    wire go_req  = wr_cmd & PWDATA[31];
    wire bad_cmd = ~ctrl_en | (PWDATA[9:8] == 2'b11);
    wire go_busy = go_req & busy;
    wire go_bad  = go_req & ~busy & bad_cmd;
    wire go      = go_req & ~busy & ~bad_cmd;

    // ---- RX room: RX FIFO level after this edge is below 8 ----------------------------
    wire       rx_pop_ok    = rd_rxdata & ~rx_empty;
    wire [3:0] rx_level_nxt = rx_clr ? 4'd0 :
                              ((rx_level + {3'd0, rx_push}) - {3'd0, rx_pop_ok});
    wire       rx_room      = (rx_level_nxt != 4'd8);

    // ---- register writes ----------------------------------------------------------------
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            ctrl_en   <= 1'b0;
            ctrl_mode <= 1'b0;
            ctrl_late <= 1'b0;
        end else if (wr_ctrl) begin
            ctrl_en   <= PWDATA[0];
            ctrl_mode <= PWDATA[1];
            ctrl_late <= PWDATA[2];
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            div <= 8'h04;
        else if (wr_clkdiv)
            div <= PWDATA[7:0];
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            css <= 4'h1;
            csh <= 4'h1;
            csd <= 4'h3;
        end else if (wr_cstime) begin
            css <= PWDATA[3:0];
            csh <= PWDATA[11:8];
            csd <= PWDATA[19:16];
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            cmd_opc   <= 8'd0;
            cmd_amode <= 2'd0;
            cmd_dummy <= 4'd0;
            cmd_dir   <= 1'b0;
            cmd_poll  <= 1'b0;
        end else if (wr_cmd) begin
            cmd_opc   <= PWDATA[7:0];
            cmd_amode <= PWDATA[9:8];
            cmd_dummy <= PWDATA[15:12];
            cmd_dir   <= PWDATA[16];
            cmd_poll  <= PWDATA[17];
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            addr <= 32'd0;
        else if (wr_addr)
            addr <= PWDATA;
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            len <= 16'd0;
        else if (wr_len)
            len <= PWDATA[15:0];
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            pbit <= 3'd0;
            ppol <= 1'b0;
            pmax <= 8'd0;
            pint <= 16'h0100;
        end else if (wr_pollcfg) begin
            pbit <= PWDATA[2:0];
            ppol <= PWDATA[3];
            pmax <= PWDATA[15:8];
            pint <= PWDATA[31:16];
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            inten <= 3'd0;
        else if (wr_inten)
            inten <= PWDATA[2:0];
    end

    // ---- interrupt status (write 1 to clear; a new event in the same cycle wins) --
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            st_done <= 1'b0;
            st_tmo  <= 1'b0;
        end else begin
            st_done <= ev_done | (st_done & ~(wr_intstat & PWDATA[0]));
            st_tmo  <= ev_tmo  | (st_tmo  & ~(wr_intstat & PWDATA[2]));
        end
    end

    // ---- error sources (write 1 to clear; a new event in the same cycle wins) ------
    wire [4:0] err_set = {ev_abort,
                          go_bad,
                          go_busy,
                          rd_rxdata & rx_empty,
                          wr_txdata & tx_full};
    wire [4:0] err_clr = wr_errsrc ? PWDATA[4:0] : 5'd0;
    wire       err_any = |errsrc;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            errsrc <= 5'd0;
        else
            errsrc <= err_set | (errsrc & ~err_clr);
    end

    // ---- interrupt output (registered) ------------------------------------------------
    wire [2:0] int_raw = {st_tmo, err_any, st_done};

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            irq_q <= 1'b0;
        else
            irq_q <= |(int_raw & inten);
    end

    assign IRQ = irq_q;

    // ---- read mux ----------------------------------------------------------------------
    always @(*) begin
        case (word)
            A_CTRL:     PRDATA = {29'd0, ctrl_late, ctrl_mode, ctrl_en};
            A_CLKDIV:   PRDATA = {24'd0, div};
            A_CSTIME:   PRDATA = {12'd0, csd, 4'd0, csh, 4'd0, css};
            A_CMD:      PRDATA = {14'd0, cmd_poll, cmd_dir, cmd_dummy, 2'd0,
                                  cmd_amode, cmd_opc};
            A_ADDR:     PRDATA = addr;
            A_LEN:      PRDATA = {16'd0, len};
            A_TXDATA:   PRDATA = 32'd0;
            A_RXDATA:   PRDATA = {24'd0, (rx_empty ? 8'd0 : rx_head)};
            A_STATUS:   PRDATA = {dcount, rx_level, tx_level, 2'd0,
                                  rx_empty, rx_full, tx_empty, tx_full,
                                  stall, busy};
            A_POLLCFG:  PRDATA = {pint, pmax, 4'd0, ppol, pbit};
            A_POLLSTAT: PRDATA = {16'd0, pcount, plast};
            A_INTEN:    PRDATA = {29'd0, inten};
            A_INTSTAT:  PRDATA = {29'd0, int_raw};
            A_ERRSRC:   PRDATA = {27'd0, errsrc};
            A_ID:       PRDATA = ID_VALUE;
            default:    PRDATA = 32'd0;
        endcase
    end

    // ---- submodules ----------------------------------------------------------------------
    spf_sync u_sync (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .d     (miso_i),
        .q     (miso_s)
    );

    spf_fifo u_txf (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .flush (tx_clr),
        .push  (wr_txdata),
        .din   (PWDATA[7:0]),
        .pop   (tx_pop),
        .dout  (tx_head),
        .level (tx_level),
        .full  (tx_full),
        .empty (tx_empty)
    );

    spf_fifo u_rxf (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .flush (rx_clr),
        .push  (rx_push),
        .din   (rx_byte),
        .pop   (rd_rxdata),
        .dout  (rx_head),
        .level (rx_level),
        .full  (rx_full),
        .empty (rx_empty)
    );

    spf_engine u_eng (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .go       (go),
        .c_opc    (PWDATA[7:0]),
        .c_amode  (PWDATA[9:8]),
        .c_dummy  (PWDATA[15:12]),
        .c_dir    (PWDATA[16]),
        .c_poll   (PWDATA[17]),
        .c_addr   (addr),
        .c_len    (len),
        .c_pbit   (pbit),
        .c_ppol   (ppol),
        .c_pmax   (pmax),
        .c_pint   (pint),
        .f_div    (div),
        .f_css    (css),
        .f_csh    (csh),
        .f_csd    (csd),
        .f_mode   (ctrl_mode),
        .f_late   (ctrl_late),
        .abort    (abort),
        .miso_s   (miso_s),
        .tx_empty (tx_empty),
        .tx_head  (tx_head),
        .tx_pop   (tx_pop),
        .rx_room  (rx_room),
        .rx_push  (rx_push),
        .rx_byte  (rx_byte),
        .sck      (sck_o),
        .cs_n     (cs_n_o),
        .mosi     (mosi_o),
        .busy     (busy),
        .stall    (stall),
        .dcount   (dcount),
        .plast    (plast),
        .pcount   (pcount),
        .ev_done  (ev_done),
        .ev_tmo   (ev_tmo),
        .ev_abort (ev_abort)
    );

endmodule
