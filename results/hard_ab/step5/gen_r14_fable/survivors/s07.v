// =============================================================================
//  gen_r14_fable.v
//
//  gen_timer : general-purpose 32-bit timer, APB3 slave
//
//    * 32-bit counter with 16-bit prescaler and 8-bit repetition counter
//    * up, down and center-aligned counting, one-pulse mode
//    * preload (shadow) registers for prescaler, auto-reload and compare
//      values, transferred at the update event
//    * four channels, each either input capture or output compare / PWM
//    * capture inputs: 2-flop synchroniser, programmable digital filter,
//      polarity / both-edge select, capture divider (1, 2, 4, 8 edges)
//    * sticky status flags (write 1 to clear) with overcapture detection
//    * one registered interrupt output
//
//  Modules in this file
//    gen_timer    top level: APB decode, read mux, status flags, interrupt
//    gt_timebase  control register, prescaler, counter, repetition counter,
//                 prescaler / auto-reload shadow registers, update event
//    gt_channel   one capture / compare channel
//    gt_capfilt   synchroniser and digital filter for one capture pin
//    gt_flag      sticky status flag, set wins over clear
//
//  Single clock PCLK, asynchronous active-low reset PRESETn.
// =============================================================================


// -----------------------------------------------------------------------------
//  gt_flag : one sticky status bit.  A set request wins over a clear request
//  that arrives on the same clock edge.
// -----------------------------------------------------------------------------
module gt_flag (
    input  wire clk,
    input  wire rst_n,
    input  wire set,
    input  wire clr,
    output reg  q
);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            q <= 1'b0;
        else if (set)
            q <= 1'b1;
        else if (clr)
            q <= 1'b0;
    end

endmodule


// -----------------------------------------------------------------------------
//  gt_capfilt : capture pin conditioning.
//
//  The pin goes through two flip-flops.  The filtered level only follows the
//  synchronised pin after it has differed from the filtered level on
//  (icf + 1) consecutive clock edges.  The filter runs on every clock,
//  whatever the channel is configured to do.
// -----------------------------------------------------------------------------
module gt_capfilt (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       pin_i,     // raw pin
    input  wire [3:0] icf,       // filter length field
    output reg        filt_o     // filtered level
);

    reg       sync1;
    reg       sync2;
    reg [3:0] fcnt;

    // two-stage synchroniser
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sync1 <= 1'b0;
            sync2 <= 1'b0;
        end else begin
            sync1 <= pin_i;
            sync2 <= sync1;
        end
    end

    wire differs = (sync2 != filt_o);
    wire fdone   = (fcnt == icf);

    // filter counter: counts consecutive differing samples
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            fcnt <= 4'd0;
        else if (!differs)
            fcnt <= 4'd0;
        else if (fdone)
            fcnt <= 4'd0;
        else
            fcnt <= fcnt + 4'd1;
    end

    // filtered level
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            filt_o <= 1'b0;
        else if (differs && fdone)
            filt_o <= sync2;
    end

endmodule


// -----------------------------------------------------------------------------
//  gt_timebase : control register, prescaler, counter, repetition counter and
//  the prescaler / auto-reload shadow registers.
// -----------------------------------------------------------------------------
module gt_timebase (
    input  wire        clk,
    input  wire        rst_n,

    // register write strobes (one clock wide) and write data
    input  wire        ctrl_wr,
    input  wire        cnt_wr,
    input  wire        psc_wr,
    input  wire        arr_wr,
    input  wire        rep_wr,
    input  wire        ug,          // software update request (EGR.UG)
    input  wire [31:0] wdata,

    // register read values
    output wire [7:0]  ctrl_q,
    output reg  [31:0] cnt,
    output reg  [15:0] psc_pre,
    output reg  [31:0] arr_pre,
    output reg  [7:0]  rep_pre,

    // events to the channels and the status register
    output wire        tick,        // counter advances on this edge
    output wire        uev,         // update event on this edge
    output wire        uif_set      // update flag set request
);

    // ---------------------------------------------------------------- control
    reg        en;
    reg        dir;
    reg  [1:0] cms;
    reg        opm;
    reg        arpe;
    reg        udis;
    reg        urs;

    // ---------------------------------------------------------- working state
    reg [15:0] psc_act;     // prescaler value in use
    reg [15:0] psc_cnt;     // prescaler counter
    reg [31:0] arr_act;     // auto-reload value in use
    reg [7:0]  rep_cnt;     // repetition counter

    wire center   = (cms != 2'b00);
    wire at_top   = (cnt == arr_act);
    wire at_zero  = (cnt == 32'd0);
    wire arr_zero = (arr_act == 32'd0);
    wire rep_zero = (rep_cnt == 8'd0);

    // The counter advances when it is enabled and the prescaler has expired.
    assign tick = en & (psc_cnt == psc_act);

    // Overflow (counting up at the top) or underflow (counting down at zero).
    wire wrap = tick & (dir ? at_zero : at_top);

    // Update event sources.
    wire uev_cnt = wrap & rep_zero & ~udis;
    wire uev_sw  = ug & ~udis;

    assign uev     = uev_cnt | uev_sw;
    assign uif_set = uev_cnt | (uev_sw & ~urs);

    // Auto-reload value that is in use after this edge.
    wire [31:0] arr_nxt = uev ? arr_pre : arr_act;

    assign ctrl_q = {urs, udis, arpe, opm, cms, dir, en};

    // ------------------------------------------------------- control register
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cms  <= 2'b00;
            opm  <= 1'b0;
            arpe <= 1'b0;
            udis <= 1'b0;
            urs  <= 1'b0;
        end else if (ctrl_wr) begin
            cms  <= wdata[3:2];
            opm  <= wdata[4];
            arpe <= wdata[5];
            udis <= wdata[6];
            urs  <= wdata[7];
        end
    end

    // Counter enable: cleared by an update event in one-pulse mode, which
    // wins over a simultaneous register write.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            en <= 1'b0;
        else if (uev && opm)
            en <= 1'b0;
        else if (ctrl_wr)
            en <= wdata[0];
    end

    // Direction: software-controlled in edge-aligned mode, toggled by the
    // counter at each turn-around in center-aligned mode.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            dir <= 1'b0;
        else if (center) begin
            if (wrap)
                dir <= ~dir;
        end else if (ctrl_wr)
            dir <= wdata[1];
    end

    // ------------------------------------------------------ preload registers
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            psc_pre <= 16'd0;
        else if (psc_wr)
            psc_pre <= wdata[15:0];
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            arr_pre <= 32'hFFFF_FFFF;
        else if (arr_wr)
            arr_pre <= wdata;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            rep_pre <= 8'd0;
        else if (rep_wr)
            rep_pre <= wdata[7:0];
    end

    // ------------------------------------------------------- shadow registers
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            psc_act <= 16'd0;
        else if (uev)
            psc_act <= psc_pre;
    end

    // A write with ARPE = 0 goes straight through to the value in use.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            arr_act <= 32'hFFFF_FFFF;
        else if (arr_wr && !arpe)
            arr_act <= wdata;
        else if (uev)
            arr_act <= arr_pre;
    end

    // -------------------------------------------------------------- prescaler
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            psc_cnt <= 16'd0;
        else if (ug)
            psc_cnt <= 16'd0;
        else if (tick)
            psc_cnt <= 16'd0;
        else if (en)
            psc_cnt <= psc_cnt + 16'd1;
    end

    // ----------------------------------------------------- repetition counter
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            rep_cnt <= 8'd0;
        else if (ug)
            rep_cnt <= rep_pre;
        else if (wrap) begin
            if (rep_zero)
                rep_cnt <= rep_pre;
            else
                rep_cnt <= rep_cnt - 8'd1;
        end
    end

    // ---------------------------------------------------------------- counter
    reg [31:0] cnt_step;

    always @(*) begin
        if (!dir) begin
            // counting up
            if (!at_top)
                cnt_step = cnt + 32'd1;
            else if (center && !arr_zero)
                cnt_step = cnt - 32'd1;
            else
                cnt_step = 32'd0;
        end else begin
            // counting down
            if (!at_zero)
                cnt_step = cnt - 32'd1;
            else if (!center)
                cnt_step = arr_nxt;
            else if (arr_zero)
                cnt_step = 32'd0;
            else
                cnt_step = 32'd1;
        end
    end

    // Value loaded by a software update request.
    wire [31:0] cnt_init = (dir && !center) ? arr_nxt : 32'd0;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            cnt <= 32'd0;
        else if (cnt_wr)
            cnt <= wdata;
        else if (ug)
            cnt <= cnt_init;
        else if (tick)
            cnt <= cnt_step;
    end

endmodule


// -----------------------------------------------------------------------------
//  gt_channel : one capture / compare channel.
//
//  CCFG fields
//    [0]     CCE    channel enable
//    [1]     CCP    polarity
//    [2]     CCS    0 = compare / PWM, 1 = capture
//    [3]     PE     compare preload enable
//    [6:4]   OCM    output mode
//    [7]     BOTH   capture on both edges
//    [9:8]   ICPSC  capture divider (1, 2, 4, 8 edges)
//    [15:12] ICF    input filter length
// -----------------------------------------------------------------------------
module gt_channel (
    input  wire        clk,
    input  wire        rst_n,

    // register access
    input  wire        cfg_wr,      // CCFG write strobe
    input  wire        ccr_wr,      // CCR write strobe
    input  wire        ccr_rd,      // CCR read transfer strobe
    input  wire [31:0] wdata,
    input  wire        sw_evt,      // software capture / compare event

    // timebase
    input  wire [31:0] cnt,
    input  wire        tick,
    input  wire        dir,
    input  wire [1:0]  cms,
    input  wire        uev,

    // status flag interface
    input  wire        ccif,        // current value of this channel's flag
    output wire        ccif_set,
    output wire        ccof_set,
    output wire        ccif_rdclr,

    // register read values
    output wire [15:0] cfg_q,
    output wire [31:0] ccr_q,

    // pins and live status
    input  wire        cap_pin,
    output wire        filt,
    output reg         ocref,
    output wire        pwm
);

    // ---------------------------------------------------------- configuration
    reg        cce;
    reg        ccp;
    reg        ccs;
    reg        pe;
    reg  [2:0] ocm;
    reg        both;
    reg  [1:0] icpsc;
    reg  [3:0] icf;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cce   <= 1'b0;
            ccp   <= 1'b0;
            ccs   <= 1'b0;
            pe    <= 1'b0;
            ocm   <= 3'd0;
            both  <= 1'b0;
            icpsc <= 2'd0;
            icf   <= 4'd0;
        end else if (cfg_wr) begin
            cce   <= wdata[0];
            ccp   <= wdata[1];
            ccs   <= wdata[2];
            pe    <= wdata[3];
            ocm   <= wdata[6:4];
            both  <= wdata[7];
            icpsc <= wdata[9:8];
            icf   <= wdata[15:12];
        end
    end

    assign cfg_q = {icf, 2'b00, icpsc, both, ocm, pe, ccs, ccp, cce};

    // ------------------------------------------------------------ input path
    gt_capfilt u_filt (
        .clk    (clk),
        .rst_n  (rst_n),
        .pin_i  (cap_pin),
        .icf    (icf),
        .filt_o (filt)
    );

    // Polarity is applied after the filter; the edge detector remembers the
    // previous value of the result.
    wire ti = filt ^ ccp;
    reg  ti_d;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ti_d <= 1'b0;
        else
            ti_d <= ti;
    end

    wire edge_sel = both ? (ti ^ ti_d) : (ti & ~ti_d);

    // --------------------------------------------------------- capture divider
    wire       cap_en = cce & ccs;
    reg  [2:0] icdiv;
    reg  [2:0] icmask;

    always @(*) begin
        case (icpsc)
            2'd0:    icmask = 3'b000;
            2'd1:    icmask = 3'b001;
            2'd2:    icmask = 3'b011;
            default: icmask = 3'b111;
        endcase
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            icdiv <= 3'd0;
        else if (!cap_en)
            icdiv <= 3'd0;
        else if (edge_sel)
            icdiv <= icdiv + 3'd1;
    end

    wire div_hit = ((icdiv & icmask) == icmask);
    wire hw_cap  = cap_en & edge_sel & div_hit;
    wire cap_evt = hw_cap | (ccs & sw_evt);

    // ---------------------------------------------- capture / compare register
    reg [31:0] ccr_pre;     // value read by software
    reg [31:0] ccr_act;     // compare value in use

    // ---------------------------------------------------------------- compare
    wire match  = tick & ~ccs & (cnt == ccr_act);
    wire below  = (cnt < ccr_act);
    wire dir_ok = (cms == 2'b00) | (cms[0] & dir) | (cms[1] & ~dir);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ccr_pre <= 32'd0;
        else if (cap_evt)
            ccr_pre <= cnt;
        else if (ccr_wr && !ccs)
            ccr_pre <= wdata;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ccr_act <= 32'd0;
        else if (ccr_wr && !ccs && !pe)
            ccr_act <= wdata;
        else if (uev)
            ccr_act <= ccr_pre;
    end

    assign ccr_q = ccr_pre;

    // ------------------------------------------------------- output reference
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ocref <= 1'b0;
        else if (!ccs) begin
            case (ocm)
                3'd1: if (match) ocref <= 1'b1;         // set on match
                3'd2: if (match) ocref <= 1'b0;         // clear on match
                3'd3: if (match) ocref <= ~ocref;       // toggle on match
                3'd4: ocref <= 1'b0;                    // force low
                3'd5: ocref <= 1'b1;                    // force high
                3'd6: ocref <= below;                   // PWM mode 1
                3'd7: ocref <= ~below;                  // PWM mode 2
                default: begin
                  // TODO: missing logic
                end
            endcase
        end
    end

    assign pwm = cce & ~ccs & (ocref ^ ccp);

    // ------------------------------------------------------------------ flags
    assign ccif_set   = cap_evt | (~ccs & sw_evt) | (match & dir_ok);
    assign ccof_set   = cap_evt & ccif;
    assign ccif_rdclr = ccr_rd & ccs;

endmodule


// -----------------------------------------------------------------------------
//  gen_timer : top level.
//
//  Register map (word index = PADDR[7:2])
//    0x00 CTRL    0x04 SR      0x08 IER     0x0C EGR
//    0x10 CNT     0x14 PSC     0x18 ARR     0x1C REP
//    0x20 CCFG0   0x24 CCFG1   0x28 CCFG2   0x2C CCFG3
//    0x30 CCR0    0x34 CCR1    0x38 CCR2    0x3C CCR3
//    0x40 PINS
// -----------------------------------------------------------------------------
module gen_timer (
    input  wire        PCLK,
    input  wire        PRESETn,

    // APB3 slave
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    input  wire [31:0] PADDR,
    input  wire [31:0] PWDATA,
    output reg  [31:0] PRDATA,
    output wire        PREADY,

    // timer pins
    input  wire [3:0]  cap_i,
    output wire [3:0]  pwm_o,

    // interrupt
    output reg         IRQ
);

    // word indices
    localparam [5:0] A_CTRL  = 6'h00;
    localparam [5:0] A_SR    = 6'h01;
    localparam [5:0] A_IER   = 6'h02;
    localparam [5:0] A_EGR   = 6'h03;
    localparam [5:0] A_CNT   = 6'h04;
    localparam [5:0] A_PSC   = 6'h05;
    localparam [5:0] A_ARR   = 6'h06;
    localparam [5:0] A_REP   = 6'h07;
    localparam [5:0] A_CCFG0 = 6'h08;
    localparam [5:0] A_CCFG1 = 6'h09;
    localparam [5:0] A_CCFG2 = 6'h0A;
    localparam [5:0] A_CCFG3 = 6'h0B;
    localparam [5:0] A_CCR0  = 6'h0C;
    localparam [5:0] A_CCR1  = 6'h0D;
    localparam [5:0] A_CCR2  = 6'h0E;
    localparam [5:0] A_CCR3  = 6'h0F;
    localparam [5:0] A_PINS  = 6'h10;

    // ------------------------------------------------------------- APB decode
    assign PREADY = 1'b1;

    wire       apb_wr = PSEL & PENABLE & PWRITE;
    wire       apb_rd = PSEL & PENABLE & ~PWRITE;
    wire [5:0] widx   = PADDR[7:2];

    wire wr_ctrl = apb_wr & (widx == A_CTRL);
    wire wr_sr   = apb_wr & (widx == A_SR);
    wire wr_ier  = apb_wr & (widx == A_IER);
    wire wr_egr  = apb_wr & (widx == A_EGR);
    wire wr_cnt  = apb_wr & (widx == A_CNT);
    wire wr_psc  = apb_wr & (widx == A_PSC);
    wire wr_arr  = apb_wr & (widx == A_ARR);
    wire wr_rep  = apb_wr & (widx == A_REP);

    wire [3:0] wr_ccfg;
    wire [3:0] wr_ccr;
    wire [3:0] rd_ccr;

    assign wr_ccfg[0] = apb_wr & (widx == A_CCFG0);
    assign wr_ccfg[1] = apb_wr & (widx == A_CCFG1);
    assign wr_ccfg[2] = apb_wr & (widx == A_CCFG2);
    assign wr_ccfg[3] = apb_wr & (widx == A_CCFG3);

    assign wr_ccr[0]  = apb_wr & (widx == A_CCR0);
    assign wr_ccr[1]  = apb_wr & (widx == A_CCR1);
    assign wr_ccr[2]  = apb_wr & (widx == A_CCR2);
    assign wr_ccr[3]  = apb_wr & (widx == A_CCR3);

    assign rd_ccr[0]  = apb_rd & (widx == A_CCR0);
    assign rd_ccr[1]  = apb_rd & (widx == A_CCR1);
    assign rd_ccr[2]  = apb_rd & (widx == A_CCR2);
    assign rd_ccr[3]  = apb_rd & (widx == A_CCR3);

    // software event requests (EGR is write-only, nothing is stored)
    wire       egr_ug  = wr_egr & PWDATA[8];
    wire [3:0] egr_ccg = {4{wr_egr}} & PWDATA[3:0];

    // --------------------------------------------------------------- timebase
    wire [7:0]  ctrl_q;
    wire [31:0] cnt;
    wire [15:0] psc_q;
    wire [31:0] arr_q;
    wire [7:0]  rep_q;
    wire        tick;
    wire        uev;
    wire        uif_set;

    gt_timebase u_timebase (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .ctrl_wr (wr_ctrl),
        .cnt_wr  (wr_cnt),
        .psc_wr  (wr_psc),
        .arr_wr  (wr_arr),
        .rep_wr  (wr_rep),
        .ug      (egr_ug),
        .wdata   (PWDATA),
        .ctrl_q  (ctrl_q),
        .cnt     (cnt),
        .psc_pre (psc_q),
        .arr_pre (arr_q),
        .rep_pre (rep_q),
        .tick    (tick),
        .uev     (uev),
        .uif_set (uif_set)
    );

    wire       dir = ctrl_q[1];
    wire [1:0] cms = ctrl_q[3:2];

    // --------------------------------------------------------------- channels
    wire [3:0]  ccif;
    wire [3:0]  ccof;
    wire        uif;
    wire [3:0]  ccif_set;
    wire [3:0]  ccof_set;
    wire [3:0]  ccif_rdclr;
    wire [3:0]  filt;
    wire [3:0]  ocref;
    wire [15:0] ccfg0_q;
    wire [15:0] ccfg1_q;
    wire [15:0] ccfg2_q;
    wire [15:0] ccfg3_q;
    wire [31:0] ccr0_q;
    wire [31:0] ccr1_q;
    wire [31:0] ccr2_q;
    wire [31:0] ccr3_q;

    gt_channel u_ch0 (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .cfg_wr     (wr_ccfg[0]),
        .ccr_wr     (wr_ccr[0]),
        .ccr_rd     (rd_ccr[0]),
        .wdata      (PWDATA),
        .sw_evt     (egr_ccg[0]),
        .cnt        (cnt),
        .tick       (tick),
        .dir        (dir),
        .cms        (cms),
        .uev        (uev),
        .ccif       (ccif[0]),
        .ccif_set   (ccif_set[0]),
        .ccof_set   (ccof_set[0]),
        .ccif_rdclr (ccif_rdclr[0]),
        .cfg_q      (ccfg0_q),
        .ccr_q      (ccr0_q),
        .cap_pin    (cap_i[0]),
        .filt       (filt[0]),
        .ocref      (ocref[0]),
        .pwm        (pwm_o[0])
    );

    gt_channel u_ch1 (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .cfg_wr     (wr_ccfg[1]),
        .ccr_wr     (wr_ccr[1]),
        .ccr_rd     (rd_ccr[1]),
        .wdata      (PWDATA),
        .sw_evt     (egr_ccg[1]),
        .cnt        (cnt),
        .tick       (tick),
        .dir        (dir),
        .cms        (cms),
        .uev        (uev),
        .ccif       (ccif[1]),
        .ccif_set   (ccif_set[1]),
        .ccof_set   (ccof_set[1]),
        .ccif_rdclr (ccif_rdclr[1]),
        .cfg_q      (ccfg1_q),
        .ccr_q      (ccr1_q),
        .cap_pin    (cap_i[1]),
        .filt       (filt[1]),
        .ocref      (ocref[1]),
        .pwm        (pwm_o[1])
    );

    gt_channel u_ch2 (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .cfg_wr     (wr_ccfg[2]),
        .ccr_wr     (wr_ccr[2]),
        .ccr_rd     (rd_ccr[2]),
        .wdata      (PWDATA),
        .sw_evt     (egr_ccg[2]),
        .cnt        (cnt),
        .tick       (tick),
        .dir        (dir),
        .cms        (cms),
        .uev        (uev),
        .ccif       (ccif[2]),
        .ccif_set   (ccif_set[2]),
        .ccof_set   (ccof_set[2]),
        .ccif_rdclr (ccif_rdclr[2]),
        .cfg_q      (ccfg2_q),
        .ccr_q      (ccr2_q),
        .cap_pin    (cap_i[2]),
        .filt       (filt[2]),
        .ocref      (ocref[2]),
        .pwm        (pwm_o[2])
    );

    gt_channel u_ch3 (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .cfg_wr     (wr_ccfg[3]),
        .ccr_wr     (wr_ccr[3]),
        .ccr_rd     (rd_ccr[3]),
        .wdata      (PWDATA),
        .sw_evt     (egr_ccg[3]),
        .cnt        (cnt),
        .tick       (tick),
        .dir        (dir),
        .cms        (cms),
        .uev        (uev),
        .ccif       (ccif[3]),
        .ccif_set   (ccif_set[3]),
        .ccof_set   (ccof_set[3]),
        .ccif_rdclr (ccif_rdclr[3]),
        .cfg_q      (ccfg3_q),
        .ccr_q      (ccr3_q),
        .cap_pin    (cap_i[3]),
        .filt       (filt[3]),
        .ocref      (ocref[3]),
        .pwm        (pwm_o[3])
    );

    // ----------------------------------------------------------- status flags
    //  SR[3:0] CCIF   SR[7:4] CCOF   SR[8] UIF
    //  Write 1 to clear.  Reading a CCR in capture mode also clears its CCIF.
    wire [3:0] ccif_clr = ({4{wr_sr}} & PWDATA[3:0]) | ccif_rdclr;
    wire [3:0] ccof_clr =  {4{wr_sr}} & PWDATA[7:4];
    wire       uif_clr  =  wr_sr & PWDATA[8];

    gt_flag u_ccif0 (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .set   (ccif_set[0]),
        .clr   (ccif_clr[0]),
        .q     (ccif[0])
    );

    gt_flag u_ccif1 (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .set   (ccif_set[1]),
        .clr   (ccif_clr[1]),
        .q     (ccif[1])
    );

    gt_flag u_ccif2 (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .set   (ccif_set[2]),
        .clr   (ccif_clr[2]),
        .q     (ccif[2])
    );

    gt_flag u_ccif3 (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .set   (ccif_set[3]),
        .clr   (ccif_clr[3]),
        .q     (ccif[3])
    );

    gt_flag u_ccof0 (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .set   (ccof_set[0]),
        .clr   (ccof_clr[0]),
        .q     (ccof[0])
    );

    gt_flag u_ccof1 (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .set   (ccof_set[1]),
        .clr   (ccof_clr[1]),
        .q     (ccof[1])
    );

    gt_flag u_ccof2 (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .set   (ccof_set[2]),
        .clr   (ccof_clr[2]),
        .q     (ccof[2])
    );

    gt_flag u_ccof3 (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .set   (ccof_set[3]),
        .clr   (ccof_clr[3]),
        .q     (ccof[3])
    );

    gt_flag u_uif (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .set   (uif_set),
        .clr   (uif_clr),
        .q     (uif)
    );

    wire [8:0] sr_q = {uif, ccof, ccif};

    // ------------------------------------------------------ interrupt enables
    reg [8:0] ier;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            ier <= 9'd0;
        else if (wr_ier)
            ier <= PWDATA[8:0];
    end

    // The interrupt output is registered.
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            IRQ <= 1'b0;
        else
            IRQ <= |(sr_q & ier);
    end

    // --------------------------------------------------------------- read mux
    //  Combinational on the address only; unmapped words read as zero.
    always @(*) begin
        case (widx)
            A_CTRL:  PRDATA = {24'd0, ctrl_q};
            A_SR:    PRDATA = {23'd0, sr_q};
            A_IER:   PRDATA = {23'd0, ier};
            A_CNT:   PRDATA = cnt;
            A_PSC:   PRDATA = {16'd0, psc_q};
            A_ARR:   PRDATA = arr_q;
            A_REP:   PRDATA = {24'd0, rep_q};
            A_CCFG0: PRDATA = {16'd0, ccfg0_q};
            A_CCFG1: PRDATA = {16'd0, ccfg1_q};
            A_CCFG2: PRDATA = {16'd0, ccfg2_q};
            A_CCFG3: PRDATA = {16'd0, ccfg3_q};
            A_CCR0:  PRDATA = ccr0_q;
            A_CCR1:  PRDATA = ccr1_q;
            A_CCR2:  PRDATA = ccr2_q;
            A_CCR3:  PRDATA = ccr3_q;
            A_PINS:  PRDATA = {24'd0, ocref, filt};
            default: PRDATA = 32'd0;
        endcase
    end

    // address bits outside the decoded window are ignored
    wire unused_addr = &{1'b0, PADDR[31:8], PADDR[1:0]};

endmodule
