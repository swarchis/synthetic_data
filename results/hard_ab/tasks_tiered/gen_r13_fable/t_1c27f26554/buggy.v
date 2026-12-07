// =============================================================================
//  gen_r13_fable.v
//
//  gen_wdt : windowed watchdog timer with a key-protected APB3 register
//            port, an early-warning interrupt, a held reset request and a
//            debug freeze input.
//
//  Module list (all in this file)
//
//    gen_wdt          top level: APB decode, CTRL register, read multiplexer
//    gen_wdt_sync2    two-stage synchronizer for the freeze input
//    gen_wdt_keydec   KEY command decoder, lock state and run state
//    gen_wdt_cfgch    configuration update channel (pending, active, busy)
//    gen_wdt_ratio    prescaler ratio decode table
//    gen_wdt_presc    prescaler count and tick generation
//    gen_wdt_rfpipe   refresh request pipeline
//    gen_wdt_counter  12-bit down-counter, window compare, early warning
//    gen_wdt_rstlog   reset events: cause flags and reset request
//    gen_wdt_diag     refresh capture register and event counters
//    gen_wdt_irq      interrupt status, interrupt enable, IRQ register
//
//  Clocking and reset
//
//    One clock, PCLK. One reset, PRESETn, active low and asynchronous.
//    Every register in this file has a reset value.
//
//  Timing convention used in the comments
//
//    "Edge" means a rising edge of PCLK with PRESETn high. Every decision
//    taken on an edge uses the register values from before that edge.
//    W is the edge on which an APB write completes (PSEL, PENABLE and
//    PWRITE all high). W+n is the n-th edge after W.
//
//  Register map (word index = PADDR[11:2])
//
//    0x00 KEY      write-only key command register
//    0x04 CTRL     freeze enable and reset-request mode   (protected)
//    0x08 PRESC    prescaler select, pending and active   (protected)
//    0x0C RELOAD   counter reload value                   (protected)
//    0x10 WINDOW   refresh window value                   (protected)
//    0x14 EWARN    early-warning threshold                (protected)
//    0x18 STATUS   run, lock, freeze, refresh and busy flags
//    0x1C COUNT    counter and prescaler count
//    0x20 CAUSE    sticky reset cause and reset request   (protected)
//    0x24 INTEN    interrupt enable
//    0x28 INTSTAT  interrupt status, write 1 to clear
//    0x2C RFCAP    counter value captured at the last refresh execution
//    0x30 EVCNT    event counters, cleared by a read
// =============================================================================


// -----------------------------------------------------------------------------
//  gen_wdt_sync2
//
//  Two-stage synchronizer. stages[0] is the first stage and stages[1] the
//  second. The level sampled on edge E is present on q_o after edge E+1.
//  Both stages reset to 0.
// -----------------------------------------------------------------------------
module gen_wdt_sync2 (
    input  wire clk,
    input  wire rst_n,
    input  wire d_i,
    output wire q_o
);

    reg [1:0] stages;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            stages <= 2'b00;
        end else begin
            stages <= {stages[0], d_i};
        end
    end

    assign q_o = stages[1];

endmodule


// -----------------------------------------------------------------------------
//  gen_wdt_keydec
//
//  Decodes the 16-bit value written to KEY.
//
//    UNLOCK   opens the protected registers for writing
//    RELOCK   closes them again
//    START    starts the watchdog (only once: RUN is cleared by reset only)
//    REFRESH  requests a counter refresh (only while the watchdog runs)
//    other    closes the protected registers and reports a key error
//
//  start_o is high on the edge that takes RUN from 0 to 1.
//  refresh_o is high on an edge on which REFRESH is written while RUN is 1.
// -----------------------------------------------------------------------------
module gen_wdt_keydec (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        key_wr_i,     // KEY is written on this edge
    input  wire [15:0] key_i,        // value being written
    output wire        unlocked_o,   // STATUS.UNLOCKED
    output wire        run_o,        // STATUS.RUN
    output wire        start_o,      // START accepted on this edge
    output wire        refresh_o,    // REFRESH written while running
    output wire        badkey_o      // unrecognized key written
);

    localparam [15:0] KEY_UNLOCK  = 16'h3C96;
    localparam [15:0] KEY_RELOCK  = 16'hC369;
    localparam [15:0] KEY_START   = 16'hA5E1;
    localparam [15:0] KEY_REFRESH = 16'h6D2B;

    reg unlocked;
    reg run;

    wire is_unlock  = (key_i == KEY_UNLOCK);
    wire is_relock  = (key_i == KEY_RELOCK);
    wire is_start   = (key_i == KEY_START);
    wire is_refresh = (key_i == KEY_REFRESH);
    wire is_known   = is_unlock | is_relock | is_start | is_refresh;

    wire cmd_unlock  = key_wr_i & is_unlock;
    wire cmd_relock  = key_wr_i & is_relock;
    wire cmd_start   = key_wr_i & is_start;
    wire cmd_refresh = key_wr_i & is_refresh;
    wire cmd_bad     = key_wr_i & ~is_known;

    // Lock state. Only one key command can arrive per edge, so the order
    // of the branches below never decides between two commands.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            unlocked <= 1'b0;
        end else if (cmd_unlock) begin
            unlocked <= 1'b1;
        end else if (cmd_relock | cmd_bad) begin
            unlocked <= 1'b0;
        end
    end

    // Run state. There is no stop command.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            run <= 1'b0;
        end else if (cmd_start) begin
            run <= 1'b1;
        end
    end

    assign unlocked_o = unlocked;
    assign run_o      = run;
    assign start_o    = cmd_start & ~run;
    assign refresh_o  = cmd_refresh & run;
    assign badkey_o   = cmd_bad;

endmodule


// -----------------------------------------------------------------------------
//  gen_wdt_cfgch
//
//  One configuration update channel. It holds the pending value (what
//  software wrote), the active value (what the hardware uses) and the
//  busy flag of one configuration register.
//
//    edge W      accepted write: pending takes the data, busy sets
//    edge W+1    transfer step 1
//    edge W+2    transfer step 2, the update is armed after this edge
//    edge L      load event: the first edge at or after W+3 on which
//                load_ok_i is high; active takes pending
//    edge L+1    acknowledge step 1
//    edge L+2    busy clears; done_o is high on this edge
//
//  A write that arrives while busy is high is not taken; ign_o reports it.
// -----------------------------------------------------------------------------
module gen_wdt_cfgch #(
    parameter             WIDTH  = 12,
    parameter [WIDTH-1:0] RSTVAL = {WIDTH{1'b0}}
) (
    input  wire             clk,
    input  wire             rst_n,
    input  wire             wr_i,        // unlocked write to this register
    input  wire [WIDTH-1:0] wdata_i,     // value being written
    input  wire             load_ok_i,   // load condition of this register
    output wire [WIDTH-1:0] pend_o,      // pending field
    output wire [WIDTH-1:0] act_o,       // active field
    output wire             busy_o,      // busy flag
    output wire             ign_o,       // write ignored on this edge
    output wire             done_o       // busy flag clears on this edge
);

    localparam [2:0] ST_IDLE  = 3'd0;
    localparam [2:0] ST_XFER1 = 3'd1;
    localparam [2:0] ST_XFER2 = 3'd2;
    localparam [2:0] ST_ARMED = 3'd3;
    localparam [2:0] ST_ACK1  = 3'd4;
    localparam [2:0] ST_ACK2  = 3'd5;

    reg [2:0]       state;
    reg [WIDTH-1:0] pend;
    reg [WIDTH-1:0] act;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= ST_IDLE;
            pend  <= RSTVAL;
            act   <= (RSTVAL) ^ 1;
        end else begin
            case (state)
                ST_IDLE: begin
                    if (wr_i) begin
                        pend  <= wdata_i;
                        state <= ST_XFER1;
                    end
                end
                ST_XFER1: begin
                    state <= ST_XFER2;
                end
                ST_XFER2: begin
                    state <= ST_ARMED;
                end
                ST_ARMED: begin
                    if (load_ok_i) begin
                        act   <= pend;
                        state <= ST_ACK1;
                    end
                end
                ST_ACK1: begin
                    state <= ST_ACK2;
                end
                default: begin
                    state <= ST_IDLE;
                end
            endcase
        end
    end

    assign pend_o = pend;
    assign act_o  = act;
    assign busy_o = (state != ST_IDLE);
    assign ign_o  = wr_i & busy_o;
    assign done_o = (state == ST_ACK2);

endmodule


// -----------------------------------------------------------------------------
//  gen_wdt_ratio
//
//  Prescaler ratio table. The output is the division ratio minus one.
//
//    ratio = (2 + DIV[0]) * 2^DIV[3:1], limited to 256
//
//    DIV    0   1   2   3   4   5   6   7
//    ratio  2   3   4   6   8  12  16  24
//
//    DIV    8   9  10  11  12  13  14  15
//    ratio 32  48  64  96 128 192 256 256
// -----------------------------------------------------------------------------
module gen_wdt_ratio (
    input  wire [3:0] div_i,
    output reg  [7:0] limit_o
);

    always @(*) begin
        case (div_i)
            4'd0:    limit_o = 8'd1;
            4'd1:    limit_o = 8'd2;
            4'd2:    limit_o = 8'd3;
            4'd3:    limit_o = 8'd5;
            4'd4:    limit_o = 8'd7;
            4'd5:    limit_o = 8'd11;
            4'd6:    limit_o = 8'd15;
            4'd7:    limit_o = 8'd23;
            4'd8:    limit_o = 8'd31;
            4'd9:    limit_o = 8'd47;
            4'd10:   limit_o = 8'd63;
            4'd11:   limit_o = 8'd95;
            4'd12:   limit_o = 8'd127;
            4'd13:   limit_o = 8'd191;
            default: limit_o = 8'd255;   // DIV 14 and DIV 15
        endcase
    end

endmodule


// -----------------------------------------------------------------------------
//  gen_wdt_presc
//
//  Prescaler. While the watchdog runs and is not frozen the count goes up
//  by one per edge. An edge on which the count has reached the limit of
//  the active ratio is a tick edge and returns the count to 0. The compare
//  is "greater than or equal", so a ratio that becomes smaller than the
//  running count produces a tick on the next counting edge.
//
//  While the watchdog is stopped the count stays at its reset value 0.
//  While it is frozen the count holds and no tick is produced.
// -----------------------------------------------------------------------------
module gen_wdt_presc (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       run_i,       // STATUS.RUN
    input  wire       frozen_i,    // STATUS.FROZEN
    input  wire [3:0] div_i,       // active prescaler select
    output wire       tick_o,      // this edge is a tick edge
    output wire [7:0] psc_o        // COUNT.PSC
);

    reg  [7:0] psc;
    wire [7:0] limit;

    gen_wdt_ratio u_ratio (
        .div_i   (div_i),
        .limit_o (limit)
    );

    wire counting = run_i & ~frozen_i;
    wire at_limit = (psc >= limit);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            psc <= 8'd0;
        end else if (counting) begin
            if (at_limit) begin
                psc <= 8'd0;
            end else begin
                psc <= psc + 8'd1;
            end
        end
    end

    assign tick_o = counting & at_limit;
    assign psc_o  = psc;

endmodule


// -----------------------------------------------------------------------------
//  gen_wdt_rfpipe
//
//  Refresh request pipeline.
//
//    edge W      REFRESH issued: pending sets
//    edge W+1    step 1
//    edge W+2    step 2
//    edge W+3    execution edge: exec_o is high, pending clears
//
//  A REFRESH that arrives while pending is high (this includes the
//  execution edge itself) is a duplicate: it is dropped and reported on
//  dup_o.
// -----------------------------------------------------------------------------
module gen_wdt_rfpipe (
    input  wire clk,
    input  wire rst_n,
    input  wire req_i,     // REFRESH written while running
    output wire pend_o,    // STATUS.RFPEND
    output wire exec_o,    // this edge is the execution edge
    output wire dup_o      // duplicate refresh on this edge
);

    localparam [1:0] RF_IDLE = 2'd0;
    localparam [1:0] RF_S1   = 2'd1;
    localparam [1:0] RF_S2   = 2'd2;
    localparam [1:0] RF_S3   = 2'd3;

    reg [1:0] stage;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            stage <= RF_IDLE;
        end else begin
            case (stage)
                RF_IDLE: begin
                    if (req_i) begin
                        stage <= RF_S1;
                    end
                end
                RF_S1: begin
                    stage <= RF_S2;
                end
                RF_S2: begin
                    stage <= RF_S3;
                end
                default: begin
                    stage <= RF_IDLE;
                end
            endcase
        end
    end

    assign pend_o = (stage != RF_IDLE);
    assign exec_o = (stage == RF_S3);
    assign dup_o  = req_i & pend_o;

endmodule


// -----------------------------------------------------------------------------
//  gen_wdt_counter
//
//  The 12-bit down-counter and the decisions taken on its value.
//
//  Priority on one edge:
//    1. START accepted                     counter takes the active reload
//    2. accepted refresh execution         counter takes the active reload
//    3. tick edge with the counter at 0    timeout event, counter reloads
//    4. tick edge with the counter not 0   counter decrements
//
//  A refresh that executes while the counter is above the active window
//  value is an early refresh. It does not reload the counter.
//
//  The early-warning event is raised on a decrement whose result equals
//  the active early-warning threshold.
// -----------------------------------------------------------------------------
module gen_wdt_counter (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start_i,      // START accepted on this edge
    input  wire        tick_i,       // this edge is a tick edge
    input  wire        rf_exec_i,    // this edge is a refresh execution edge
    input  wire [11:0] rld_act_i,    // active reload value
    input  wire [11:0] win_act_i,    // active window value
    input  wire [11:0] ewt_act_i,    // active early-warning threshold
    output wire [11:0] cnt_o,        // COUNT.CNT
    output wire        wopen_o,      // STATUS.WOPEN
    output wire        rf_ok_o,      // accepted refresh on this edge
    output wire        rf_early_o,   // early refresh on this edge
    output wire        timeout_o,    // timeout event on this edge
    output wire        reload_o,     // counter reload by refresh or timeout
    output wire        ew_o          // early-warning event on this edge
);

    reg  [11:0] cnt;

    wire        wopen    = (cnt <= win_act_i);
    wire        at_zero  = (cnt == 12'd0);
    wire [11:0] cnt_dec  = cnt - 12'd1;

    wire        rf_ok    = rf_exec_i & wopen;
    wire        rf_early = rf_exec_i & ~wopen;
    wire        timeout  = tick_i & at_zero & ~rf_ok;
    wire        dec      = tick_i & ~at_zero & ~rf_ok;
    wire        reload   = rf_ok | timeout;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cnt <= 12'hFFF;
        end else if (start_i | reload) begin
            cnt <= rld_act_i;
        end else if (dec) begin
            cnt <= cnt_dec;
        end
    end

    assign cnt_o      = cnt;
    assign wopen_o    = wopen;
    assign rf_ok_o    = rf_ok;
    assign rf_early_o = rf_early;
    assign timeout_o  = timeout;
    assign reload_o   = reload;
    assign ew_o       = dec & (cnt_dec == ewt_act_i);

endmodule


// -----------------------------------------------------------------------------
//  gen_wdt_rstlog
//
//  Reset events. A reset event is a timeout event or an early refresh.
//
//    CAUSE.TO     set by a timeout event
//    CAUSE.EARLY  set by an early refresh
//    CAUSE.MULT   set by a reset event that finds TO or EARLY already set
//    CAUSE.REQ    the reset request, set by a reset event as RSTMODE selects
//
//  RSTMODE
//    0  the reset request is never set
//    1  every reset event sets the reset request
//    2  only a reset event that finds TO or EARLY already set does
//    3  same as 1
//
//  All four flags are cleared by writing 1 to them through an accepted
//  write. A set on the same edge wins over the clear.
// -----------------------------------------------------------------------------
module gen_wdt_rstlog (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       timeout_i,    // timeout event on this edge
    input  wire       early_i,      // early refresh on this edge
    input  wire [1:0] rstmode_i,    // CTRL.RSTMODE
    input  wire       clr_wr_i,     // accepted write to CAUSE on this edge
    input  wire [3:0] clr_i,        // written bits 3:0
    output wire       to_o,         // CAUSE.TO
    output wire       early_o,      // CAUSE.EARLY
    output wire       mult_o,       // CAUSE.MULT
    output wire       req_o,        // CAUSE.REQ and the rst_req_o pin
    output wire       rst_ev_o      // reset event on this edge
);

    reg cause_to;
    reg cause_early;
    reg cause_mult;
    reg req;
    reg req_gate;

    wire rst_ev  = timeout_i | early_i;
    wire flagged = cause_to | cause_early;

    always @(*) begin
        case (rstmode_i)
            2'b00:   req_gate = 1'b0;
            2'b10:   req_gate = flagged;
            default: req_gate = 1'b1;
        endcase
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cause_to <= 1'b0;
        end else if (timeout_i) begin
            cause_to <= 1'b1;
        end else if (clr_wr_i & clr_i[0]) begin
            cause_to <= 1'b0;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cause_early <= 1'b0;
        end else if (early_i) begin
            cause_early <= 1'b1;
        end else if (clr_wr_i & clr_i[1]) begin
            cause_early <= 1'b0;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cause_mult <= 1'b0;
        end else if (rst_ev & flagged) begin
            cause_mult <= 1'b1;
        end else if (clr_wr_i & clr_i[2]) begin
            cause_mult <= 1'b0;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            req <= 1'b0;
        end else if (rst_ev & req_gate) begin
            req <= 1'b1;
        end else if (clr_wr_i & clr_i[3]) begin
            req <= 1'b0;
        end
    end

    assign to_o     = cause_to;
    assign early_o  = cause_early;
    assign mult_o   = cause_mult;
    assign req_o    = req;
    assign rst_ev_o = rst_ev;

endmodule


// -----------------------------------------------------------------------------
//  gen_wdt_diag
//
//  Diagnostics.
//
//    RFCAP.CAP    counter value from before the latest refresh execution
//    RFCAP.RFOK   1 if that refresh was accepted, 0 if it was early
//    EVCNT.NREF   number of accepted refreshes, saturates at 255
//    EVCNT.NEVT   number of reset events, saturates at 255
//
//  A read of EVCNT clears both counters. An event on the edge of the read
//  is not lost: the counter restarts at 1.
// -----------------------------------------------------------------------------
module gen_wdt_diag (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        rf_exec_i,    // refresh execution edge
    input  wire        rf_ok_i,      // accepted refresh on this edge
    input  wire [11:0] cnt_i,        // counter value
    input  wire        rst_ev_i,     // reset event on this edge
    input  wire        evcnt_rd_i,   // EVCNT is read on this edge
    output wire [11:0] cap_o,        // RFCAP.CAP
    output wire        rfok_o,       // RFCAP.RFOK
    output wire [7:0]  nref_o,       // EVCNT.NREF
    output wire [7:0]  nevt_o        // EVCNT.NEVT
);

    reg [11:0] cap;
    reg        rfok;
    reg [7:0]  nref;
    reg [7:0]  nevt;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cap  <= 12'd0;
            rfok <= 1'b0;
        end else if (rf_exec_i) begin
            cap  <= cnt_i;
            rfok <= rf_ok_i;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            nref <= 8'd0;
        end else if (evcnt_rd_i) begin
            if (rf_ok_i) begin
                nref <= 8'd1;
            end else begin
                nref <= 8'd0;
            end
        end else if (rf_ok_i & (nref != 8'hFF)) begin
            nref <= nref + 8'd1;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            nevt <= 8'd0;
        end else if (evcnt_rd_i) begin
            if (rst_ev_i) begin
                nevt <= 8'd1;
            end else begin
                nevt <= 8'd0;
            end
        end else if (rst_ev_i & (nevt != 8'hFF)) begin
            nevt <= nevt + 8'd1;
        end
    end

    assign cap_o  = cap;
    assign rfok_o = rfok;
    assign nref_o = nref;
    assign nevt_o = nevt;

endmodule


// -----------------------------------------------------------------------------
//  gen_wdt_irq
//
//  Interrupt status (sticky, write 1 to clear), interrupt enable and the
//  IRQ output register.
//
//    INTSTAT bit   source
//      0  EW       early-warning event
//      1  UPD      a busy flag cleared
//      2  RSTEV    reset event
//      3  RFDUP    duplicate refresh
//      4  KEYERR   unrecognized key
//      5  WRERR    rejected or ignored write
//
//  A set on the same edge as a clear wins. IRQ is a register that takes
//  the OR of (INTSTAT and INTEN) on every edge, so it follows a status or
//  enable change one edge later.
// -----------------------------------------------------------------------------
module gen_wdt_irq (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [5:0] set_i,       // event strobes, one per source
    input  wire       ist_wr_i,    // INTSTAT written on this edge
    input  wire       ien_wr_i,    // INTEN written on this edge
    input  wire [5:0] wdata_i,     // written bits 5:0
    output wire [5:0] ist_o,       // INTSTAT
    output wire [5:0] ien_o,       // INTEN
    output wire       irq_o        // IRQ pin
);

    reg [5:0] ist;
    reg [5:0] ien;
    reg       irq;

    wire [5:0] clr = {6{ist_wr_i}} & wdata_i;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ist <= 6'd0;
        end else begin
            ist <= (ist & ~clr) | set_i;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ien <= 6'd0;
        end else if (ien_wr_i) begin
            ien <= wdata_i;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            irq <= 1'b0;
        end else begin
            irq <= |(ist & ien);
        end
    end

    assign ist_o = ist;
    assign ien_o = ien;
    assign irq_o = irq;

endmodule


// -----------------------------------------------------------------------------
//  gen_wdt
//
//  Top level. Decodes the APB access, owns the CTRL register, connects the
//  function blocks and builds the read data.
//
//  PREADY is tied high: every transfer completes in its access cycle.
//  PRDATA is combinational from PADDR[11:2] and the register values.
// -----------------------------------------------------------------------------
module gen_wdt (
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
    input  wire        freeze_i,
    output wire        rst_req_o
);

    // -------------------------------------------------------------------------
    //  Register word indices
    // -------------------------------------------------------------------------
    localparam [9:0] IDX_KEY     = 10'd0;
    localparam [9:0] IDX_CTRL    = 10'd1;
    localparam [9:0] IDX_PRESC   = 10'd2;
    localparam [9:0] IDX_RELOAD  = 10'd3;
    localparam [9:0] IDX_WINDOW  = 10'd4;
    localparam [9:0] IDX_EWARN   = 10'd5;
    localparam [9:0] IDX_STATUS  = 10'd6;
    localparam [9:0] IDX_COUNT   = 10'd7;
    localparam [9:0] IDX_CAUSE   = 10'd8;
    localparam [9:0] IDX_INTEN   = 10'd9;
    localparam [9:0] IDX_INTSTAT = 10'd10;
    localparam [9:0] IDX_RFCAP   = 10'd11;
    localparam [9:0] IDX_EVCNT   = 10'd12;

    // -------------------------------------------------------------------------
    //  APB access decode
    // -------------------------------------------------------------------------
    wire [9:0] widx   = PADDR[11:2];
    wire       apb_wr = PSEL & PENABLE & PWRITE;
    wire       apb_rd = PSEL & PENABLE & ~PWRITE;

    wire sel_key     = (widx == IDX_KEY);
    wire sel_ctrl    = (widx == IDX_CTRL);
    wire sel_presc   = (widx == IDX_PRESC);
    wire sel_reload  = (widx == IDX_RELOAD);
    wire sel_window  = (widx == IDX_WINDOW);
    wire sel_ewarn   = (widx == IDX_EWARN);
    wire sel_cause   = (widx == IDX_CAUSE);
    wire sel_inten   = (widx == IDX_INTEN);
    wire sel_intstat = (widx == IDX_INTSTAT);
    wire sel_evcnt   = (widx == IDX_EVCNT);

    // -------------------------------------------------------------------------
    //  Signals between the blocks
    // -------------------------------------------------------------------------
    wire        unlocked;
    wire        run;
    wire        start_ev;
    wire        rf_req;
    wire        key_bad;

    wire        frz_sync;
    wire        frozen;

    wire [3:0]  div_pend;
    wire [3:0]  div_act;
    wire        pbusy;
    wire        presc_ign;
    wire        presc_done;

    wire [11:0] rld_pend;
    wire [11:0] rld_act;
    wire        rbusy;
    wire        reload_ign;
    wire        reload_done;

    wire [11:0] win_pend;
    wire [11:0] win_act;
    wire        wbusy;
    wire        window_ign;
    wire        window_done;

    wire [11:0] ewt_pend;
    wire [11:0] ewt_act;
    wire        ebusy;
    wire        ewarn_ign;
    wire        ewarn_done;

    wire        tick;
    wire [7:0]  psc;

    wire        rf_pend;
    wire        rf_exec;
    wire        rf_dup;

    wire [11:0] cnt;
    wire        wopen;
    wire        rf_ok;
    wire        rf_early;
    wire        timeout;
    wire        cnt_reload;
    wire        ew_ev;

    wire        cause_to;
    wire        cause_early;
    wire        cause_mult;
    wire        cause_req;
    wire        rst_ev;

    wire [11:0] rf_cap;
    wire        rf_capok;
    wire [7:0]  nref;
    wire [7:0]  nevt;

    wire [5:0]  ist;
    wire [5:0]  ien;

    // -------------------------------------------------------------------------
    //  Write strobes
    //
    //  CTRL, PRESC, RELOAD, WINDOW, EWARN and CAUSE are protected: a write
    //  while the lock is closed is rejected and only raises WRERR.
    // -------------------------------------------------------------------------
    wire key_wr     = apb_wr & sel_key;
    wire ctrl_we    = apb_wr & sel_ctrl   & unlocked;
    wire presc_wr   = apb_wr & sel_presc  & unlocked;
    wire reload_wr  = apb_wr & sel_reload & unlocked;
    wire window_wr  = apb_wr & sel_window & unlocked;
    wire ewarn_wr   = apb_wr & sel_ewarn  & unlocked;
    wire cause_we   = apb_wr & sel_cause  & unlocked;
    wire inten_wr   = apb_wr & sel_inten;
    wire intstat_wr = apb_wr & sel_intstat;
    wire evcnt_rd   = apb_rd & sel_evcnt;

    wire sel_prot    = sel_ctrl | sel_presc | sel_reload |
                       sel_window | sel_ewarn | sel_cause;
    wire wr_rejected = apb_wr & sel_prot & ~unlocked;
    wire wr_ignored  = presc_ign | reload_ign | window_ign | ewarn_ign;
    wire wr_err      = wr_rejected | wr_ignored;

    // -------------------------------------------------------------------------
    //  Key commands, lock and run state
    // -------------------------------------------------------------------------
    gen_wdt_keydec u_keydec (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .key_wr_i   (key_wr),
        .key_i      (PWDATA[15:0]),
        .unlocked_o (unlocked),
        .run_o      (run),
        .start_o    (start_ev),
        .refresh_o  (rf_req),
        .badkey_o   (key_bad)
    );

    // -------------------------------------------------------------------------
    //  CTRL register
    //
    //    bit 0     FRZEN    1: the freeze input is honored
    //    bits 2:1  RSTMODE  reset-request mode
    // -------------------------------------------------------------------------
    reg       frzen;
    reg [1:0] rstmode;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            frzen   <= 1'b0;
            rstmode <= 2'b01;
        end else if (ctrl_we) begin
            frzen   <= PWDATA[0];
            rstmode <= PWDATA[2:1];
        end
    end

    // -------------------------------------------------------------------------
    //  Freeze input
    // -------------------------------------------------------------------------
    gen_wdt_sync2 u_frz_sync (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .d_i   (freeze_i),
        .q_o   (frz_sync)
    );

    assign frozen = frz_sync & frzen;

    // -------------------------------------------------------------------------
    //  Configuration update channels
    //
    //    PRESC   loads as soon as its transfer is complete
    //    RELOAD  loads on a tick edge, or at once while stopped
    //    WINDOW  loads on a tick edge, or at once while stopped
    //    EWARN   loads on a counter reload, or at once while stopped
    // -------------------------------------------------------------------------
    wire tick_load_ok   = ~run | tick;
    wire reload_load_ok = ~run | cnt_reload;

    gen_wdt_cfgch #(
        .WIDTH  (4),
        .RSTVAL (4'd4)
    ) u_ch_presc (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .wr_i      (presc_wr),
        .wdata_i   (PWDATA[3:0]),
        .load_ok_i (1'b1),
        .pend_o    (div_pend),
        .act_o     (div_act),
        .busy_o    (pbusy),
        .ign_o     (presc_ign),
        .done_o    (presc_done)
    );

    gen_wdt_cfgch #(
        .WIDTH  (12),
        .RSTVAL (12'hFFF)
    ) u_ch_reload (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .wr_i      (reload_wr),
        .wdata_i   (PWDATA[11:0]),
        .load_ok_i (tick_load_ok),
        .pend_o    (rld_pend),
        .act_o     (rld_act),
        .busy_o    (rbusy),
        .ign_o     (reload_ign),
        .done_o    (reload_done)
    );

    gen_wdt_cfgch #(
        .WIDTH  (12),
        .RSTVAL (12'hFFF)
    ) u_ch_window (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .wr_i      (window_wr),
        .wdata_i   (PWDATA[11:0]),
        .load_ok_i (tick_load_ok),
        .pend_o    (win_pend),
        .act_o     (win_act),
        .busy_o    (wbusy),
        .ign_o     (window_ign),
        .done_o    (window_done)
    );

    gen_wdt_cfgch #(
        .WIDTH  (12),
        .RSTVAL (12'h000)
    ) u_ch_ewarn (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .wr_i      (ewarn_wr),
        .wdata_i   (PWDATA[11:0]),
        .load_ok_i (reload_load_ok),
        .pend_o    (ewt_pend),
        .act_o     (ewt_act),
        .busy_o    (ebusy),
        .ign_o     (ewarn_ign),
        .done_o    (ewarn_done)
    );

    wire upd_done = presc_done | reload_done | window_done | ewarn_done;

    // -------------------------------------------------------------------------
    //  Prescaler
    // -------------------------------------------------------------------------
    gen_wdt_presc u_presc (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .run_i    (run),
        .frozen_i (frozen),
        .div_i    (div_act),
        .tick_o   (tick),
        .psc_o    (psc)
    );

    // -------------------------------------------------------------------------
    //  Refresh pipeline
    // -------------------------------------------------------------------------
    gen_wdt_rfpipe u_rfpipe (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .req_i  (rf_req),
        .pend_o (rf_pend),
        .exec_o (rf_exec),
        .dup_o  (rf_dup)
    );

    // -------------------------------------------------------------------------
    //  Down-counter
    // -------------------------------------------------------------------------
    gen_wdt_counter u_counter (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .start_i    (start_ev),
        .tick_i     (tick),
        .rf_exec_i  (rf_exec),
        .rld_act_i  (rld_act),
        .win_act_i  (win_act),
        .ewt_act_i  (ewt_act),
        .cnt_o      (cnt),
        .wopen_o    (wopen),
        .rf_ok_o    (rf_ok),
        .rf_early_o (rf_early),
        .timeout_o  (timeout),
        .reload_o   (cnt_reload),
        .ew_o       (ew_ev)
    );

    // -------------------------------------------------------------------------
    //  Reset events, cause flags and reset request
    // -------------------------------------------------------------------------
    gen_wdt_rstlog u_rstlog (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .timeout_i (timeout),
        .early_i   (rf_early),
        .rstmode_i (rstmode),
        .clr_wr_i  (cause_we),
        .clr_i     (PWDATA[3:0]),
        .to_o      (cause_to),
        .early_o   (cause_early),
        .mult_o    (cause_mult),
        .req_o     (cause_req),
        .rst_ev_o  (rst_ev)
    );

    assign rst_req_o = cause_req;

    // -------------------------------------------------------------------------
    //  Diagnostics
    // -------------------------------------------------------------------------
    gen_wdt_diag u_diag (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .rf_exec_i  (rf_exec),
        .rf_ok_i    (rf_ok),
        .cnt_i      (cnt),
        .rst_ev_i   (rst_ev),
        .evcnt_rd_i (evcnt_rd),
        .cap_o      (rf_cap),
        .rfok_o     (rf_capok),
        .nref_o     (nref),
        .nevt_o     (nevt)
    );

    // -------------------------------------------------------------------------
    //  Interrupts
    // -------------------------------------------------------------------------
    wire [5:0] irq_set = {wr_err, key_bad, rf_dup, rst_ev, upd_done, ew_ev};

    gen_wdt_irq u_irq (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .set_i    (irq_set),
        .ist_wr_i (intstat_wr),
        .ien_wr_i (inten_wr),
        .wdata_i  (PWDATA[5:0]),
        .ist_o    (ist),
        .ien_o    (ien),
        .irq_o    (IRQ)
    );

    // -------------------------------------------------------------------------
    //  Read data
    //
    //  The value follows PADDR[11:2] in every cycle. KEY and every address
    //  without a register read as zero.
    // -------------------------------------------------------------------------
    reg [31:0] rdata;

    always @(*) begin
        case (widx)
            IDX_CTRL: begin
                rdata = {29'd0, rstmode, frzen};
            end
            IDX_PRESC: begin
                rdata = {12'd0, div_act, 12'd0, div_pend};
            end
            IDX_RELOAD: begin
                rdata = {4'd0, rld_act, 4'd0, rld_pend};
            end
            IDX_WINDOW: begin
                rdata = {4'd0, win_act, 4'd0, win_pend};
            end
            IDX_EWARN: begin
                rdata = {4'd0, ewt_act, 4'd0, ewt_pend};
            end
            IDX_STATUS: begin
                rdata = {20'd0,
                         ebusy, wbusy, rbusy, pbusy,
                         3'd0,
                         wopen, rf_pend, frozen, unlocked, run};
            end
            IDX_COUNT: begin
                rdata = {8'd0, psc, 4'd0, cnt};
            end
            IDX_CAUSE: begin
                rdata = {28'd0, cause_req, cause_mult, cause_early, cause_to};
            end
            IDX_INTEN: begin
                rdata = {26'd0, ien};
            end
            IDX_INTSTAT: begin
                rdata = {26'd0, ist};
            end
            IDX_RFCAP: begin
                rdata = {15'd0, rf_capok, 4'd0, rf_cap};
            end
            IDX_EVCNT: begin
                rdata = {16'd0, nevt, nref};
            end
            default: begin
                rdata = 32'h0000_0000;
            end
        endcase
    end

    assign PRDATA = rdata;
    assign PREADY = 1'b1;

endmodule
