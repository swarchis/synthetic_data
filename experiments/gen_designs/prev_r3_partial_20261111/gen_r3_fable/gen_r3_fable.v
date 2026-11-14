//------------------------------------------------------------------------------
// gen_r3_fable.v
//
// gen_timer : general-purpose 32-bit timer with a 16-bit prescaler, four
//             capture / compare / PWM channels and an APB3 slave port.
//
// Modules in this file
//   gt_cap_filter : capture pin synchronizer, sample-count filter and edge
//                   detector
//   gt_timebase   : control register, prescaler, counter, update event,
//                   PSC / ARR shadow registers, trigger handling, update flag
//   gt_channel    : one capture / compare channel: configuration register,
//                   CCR and its shadow, comparator, output reference, capture
//                   prescaler, capture and overcapture flags
//   gen_timer     : top level: APB decode, read multiplexer, interrupt enable
//                   register and the IRQ output register
//
// Conventions
//   * one clock (PCLK), asynchronous active-low reset (PRESETn)
//   * every register has a reset value
//   * all strobes named wr_*, rd_*, sw_*, clr_* are decoded from the APB access
//     phase and are high for the cycle that ends in the edge on which the
//     transfer takes effect
//------------------------------------------------------------------------------


//------------------------------------------------------------------------------
// gt_cap_filter
//
// Two-flop synchronizer followed by a "consecutive samples" filter.
//
// The filtered level only changes after the synchronized pin has been different
// from it on (flt_len + 1) consecutive clock edges.  The run counter is compared
// for equality with flt_len and is four bits wide (it wraps from 15 to 0).
//
// rise_o / fall_o are one-cycle pulses in the cycle that follows a change of
// the filtered level.
//------------------------------------------------------------------------------
module gt_cap_filter (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       pin_i,      // raw capture pin
    input  wire [3:0] flt_len,    // filter length field (FLT)
    output wire       level_o,    // filtered level
    output wire       rise_o,     // filtered level rose in the previous edge
    output wire       fall_o      // filtered level fell in the previous edge
);

    reg       sync_a;
    reg       sync_b;
    reg       level;
    reg       level_prev;
    reg [3:0] run_cnt;

    wire differs = (sync_b != level);
    wire accept  = differs && (run_cnt == flt_len);

    // synchronizer
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sync_a <= 1'b0;
            sync_b <= 1'b0;
        end else begin
            sync_a <= pin_i;
            sync_b <= sync_a;
        end
    end

    // filter: run counter and filtered level
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            level   <= 1'b0;
            run_cnt <= 4'd0;
        end else if (!differs) begin
            run_cnt <= 4'd0;
        end else if (accept) begin
            level   <= sync_b;
            run_cnt <= 4'd0;
        end else begin
            run_cnt <= run_cnt + 4'd1;
        end
    end

    // previous filtered level, for the edge detector
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            level_prev <= 1'b0;
        else
            level_prev <= level;
    end

    assign level_o = level;
    assign rise_o  = level & ~level_prev;
    assign fall_o  = ~level & level_prev;

endmodule


//------------------------------------------------------------------------------
// gt_timebase
//
// CTRL register, PSC / ARR preload registers and their shadows, the prescaler
// counter, the 32-bit counter, the update event and the update flag.
//
// CTRL layout
//   [0]     EN    counter enable
//   [1]     OPM   one-pulse mode: EN clears at an update event
//   [2]     ARPE  auto-reload preload enable (use the ARR shadow)
//   [3]     UDIS  update disable (no update event is generated)
//   [4]     URS   update request source (1: re-initialization does not set UIF)
//   [5]     DIR   count direction (0 up, 1 down)
//   [7:6]   CMS   00 edge-aligned, other values center-aligned
//   [8]     TRST  trigger re-initializes the counter
//   [9]     TSTA  trigger sets EN
//   [11:10] TSEL  trigger source channel (decoded in the top level)
//------------------------------------------------------------------------------
module gt_timebase (
    input  wire        clk,
    input  wire        rst_n,
    // register access strobes
    input  wire        wr_ctrl,
    input  wire        wr_psc,
    input  wire        wr_arr,
    input  wire        wr_cnt,
    input  wire        sw_ug,       // EGR written with UG = 1
    input  wire        clr_uif,     // SR written with bit 0 = 1
    input  wire [31:0] wdata,
    // trigger: pin capture event of the selected channel
    input  wire        trg,
    // register read-back
    output wire [11:0] ctrl_o,
    output wire [15:0] psc_o,
    output wire [31:0] arr_o,
    output wire [31:0] cnt_o,
    // to the channels
    output wire        dir_o,
    output wire [1:0]  cms_o,
    output wire        uev_o,       // update event on the coming edge
    // update flag
    output wire        uif_o
);

    // CTRL fields
    reg        en;
    reg        opm;
    reg        arpe;
    reg        udis;
    reg        urs;
    reg        dir;
    reg [1:0]  cms;
    reg        trst;
    reg        tsta;
    reg [1:0]  tsel;

    // prescaler
    reg [15:0] psc;        // preload register
    reg [15:0] psc_act;    // shadow (active) value
    reg [15:0] psc_cnt;    // prescaler counter

    // auto-reload and counter
    reg [31:0] arr;        // preload register
    reg [31:0] arr_sh;     // shadow register
    reg [31:0] cnt;

    reg        uif;

    //--------------------------------------------------------------------------
    // event decoding (all from values before the edge)
    //--------------------------------------------------------------------------
    wire [31:0] arr_act  = arpe ? arr_sh : arr;          // active auto-reload
    wire        run      = en && (arr_act != 32'd0);     // counting enabled
    wire        psc_hit  = (psc_cnt == psc_act);
    wire        tick     = run && psc_hit;               // counter tick
    wire        center   = (cms != 2'b00);
    wire        reinit   = sw_ug || (trst && trg);       // re-initialization
    wire        step     = tick && !reinit && !wr_cnt;   // a counting step is taken
    wire        at_top   = (cnt == arr_act);
    wire        at_zero  = (cnt == 32'd0);
    wire        ovf      = step && !dir && at_top;       // overflow
    wire        unf      = step && dir && at_zero;       // underflow
    wire        wrap     = ovf || unf;
    wire        uev      = (wrap || reinit) && !udis;    // update event
    wire [31:0] arr_load = udis ? arr_act : arr;         // auto-reload after the edge
    wire        set_uif  = (wrap && !udis) || (reinit && !udis && !urs);

    //--------------------------------------------------------------------------
    // CTRL
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            opm  <= 1'b0;
            arpe <= 1'b0;
            udis <= 1'b0;
            urs  <= 1'b0;
            cms  <= 2'b00;
            trst <= 1'b0;
            tsta <= 1'b0;
            tsel <= 2'b00;
        end else if (wr_ctrl) begin
            opm  <= wdata[1];
            arpe <= wdata[2];
            udis <= wdata[3];
            urs  <= wdata[4];
            cms  <= wdata[7:6];
            trst <= wdata[8];
            tsta <= wdata[9];
            tsel <= wdata[11:10];
        end
    end

    // EN: trigger start, then one-pulse stop, then the written value
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            en <= 1'b0;
        else if (tsta && trg)
            en <= 1'b1;
        else if (uev && opm)
            en <= 1'b0;
        else if (wr_ctrl)
            en <= wdata[0];
    end

    // DIR: center-aligned turn-around, then the written value
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            dir <= 1'b0;
        else if (wrap && center)
            dir <= ~dir;
        else if (wr_ctrl)
            dir <= wdata[5];
    end

    //--------------------------------------------------------------------------
    // PSC / ARR preload registers
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            psc <= 16'd0;
        else if (wr_psc)
            psc <= wdata[15:0];
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            arr <= 32'hFFFF_FFFF;
        else if (wr_arr)
            arr <= wdata;
    end

    //--------------------------------------------------------------------------
    // shadow registers: loaded at the update event with the preload values
    // from before the edge
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            psc_act <= 16'd0;
            arr_sh  <= 32'hFFFF_FFFF;
        end else if (uev) begin
            psc_act <= psc;
            arr_sh  <= arr;
        end
    end

    //--------------------------------------------------------------------------
    // prescaler counter
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            psc_cnt <= 16'd0;
        else if (reinit)
            psc_cnt <= 16'd0;
        else if (run) begin
            if (psc_hit)
                psc_cnt <= 16'd0;
            else
                psc_cnt <= psc_cnt + 16'd1;
        end
    end

    //--------------------------------------------------------------------------
    // counter
    //   priority: re-initialization, CNT write, counting step
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cnt <= 32'd0;
        end else if (reinit) begin
            if (dir)
                cnt <= arr_load;
            else
                cnt <= 32'd0;
        end else if (wr_cnt) begin
            cnt <= wdata;
        end else if (tick) begin
            if (!dir) begin
                // counting up
                if (at_top) begin
                    if (center)
                        cnt <= cnt - 32'd1;
                    else
                        cnt <= 32'd0;
                end else begin
                    cnt <= cnt + 32'd1;
                end
            end else begin
                // counting down
                if (at_zero) begin
                    if (center)
                        cnt <= 32'd1;
                    else
                        cnt <= arr_load;
                end else begin
                    cnt <= cnt - 32'd1;
                end
            end
        end
    end

    //--------------------------------------------------------------------------
    // update flag: set wins over clear
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            uif <= 1'b0;
        else if (set_uif)
            uif <= 1'b1;
        else if (clr_uif)
            uif <= 1'b0;
    end

    assign ctrl_o = {tsel, tsta, trst, cms, dir, urs, udis, arpe, opm, en};
    assign psc_o  = psc;
    assign arr_o  = arr;
    assign cnt_o  = cnt;
    assign dir_o  = dir;
    assign cms_o  = cms;
    assign uev_o  = uev;
    assign uif_o  = uif;

endmodule


//------------------------------------------------------------------------------
// gt_channel
//
// One capture / compare channel.
//
// CHCFG layout
//   [0]     CCE    channel enable (pin capture enable / output enable)
//   [1]     CAP    0 compare mode, 1 capture mode
//   [2]     POL    output polarity
//   [3]     PE     compare preload enable (use the CCR shadow)
//   [6:4]   OCM    output mode
//   [7]     -      reserved, reads 0
//   [8]     RISE   capture on rising edges
//   [9]     FALL   capture on falling edges
//   [11:10] ICPSC  capture every 1 / 2 / 4 / 8 selected edges
//   [15:12] FLT    input filter length
//------------------------------------------------------------------------------
module gt_channel (
    input  wire        clk,
    input  wire        rst_n,
    // register access strobes
    input  wire        wr_cfg,
    input  wire        wr_ccr,
    input  wire        rd_ccr,      // read transfer at CCR
    input  wire        sw_ccg,      // EGR written with this channel's CCG = 1
    input  wire        clr_if,      // SR written with this channel's CCIF = 1
    input  wire        clr_of,      // SR written with this channel's CCOF = 1
    input  wire [31:0] wdata,
    // from the time base
    input  wire [31:0] cnt,
    input  wire        dir,
    input  wire [1:0]  cms,
    input  wire        uev,
    // pin
    input  wire        cap_pin,
    // register read-back
    output wire [15:0] cfg_o,
    output wire [31:0] ccr_o,
    // status
    output wire        ccif_o,
    output wire        ccof_o,
    output wire        level_o,     // filtered capture input
    output wire        ref_o,       // output reference
    output wire        hwcap_o,     // pin capture event on the coming edge
    // pin
    output wire        pwm_o
);

    // CHCFG fields
    reg        cce;
    reg        capm;
    reg        pol;
    reg        pe;
    reg [2:0]  ocm;
    reg        rise_en;
    reg        fall_en;
    reg [1:0]  icpsc;
    reg [3:0]  flt;

    // capture / compare register and its shadow
    reg [31:0] ccr;
    reg [31:0] ccr_sh;

    // compare state
    reg        eq_prev;
    reg        oref;

    // capture state
    reg [2:0]  ediv;

    // flags
    reg        ccif;
    reg        ccof;

    //--------------------------------------------------------------------------
    // configuration register
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cce     <= 1'b0;
            capm    <= 1'b0;
            pol     <= 1'b0;
            pe      <= 1'b0;
            ocm     <= 3'd0;
            rise_en <= 1'b0;
            fall_en <= 1'b0;
            icpsc   <= 2'd0;
            flt     <= 4'd0;
        end else if (wr_cfg) begin
            cce     <= wdata[0];
            capm    <= wdata[1];
            pol     <= wdata[2];
            pe      <= wdata[3];
            ocm     <= wdata[6:4];
            rise_en <= wdata[8];
            fall_en <= wdata[9];
            icpsc   <= wdata[11:10];
            flt     <= wdata[15:12];
        end
    end

    //--------------------------------------------------------------------------
    // capture input path
    //--------------------------------------------------------------------------
    wire flt_level;
    wire flt_rise;
    wire flt_fall;

    gt_cap_filter u_filter (
        .clk     (clk),
        .rst_n   (rst_n),
        .pin_i   (cap_pin),
        .flt_len (flt),
        .level_o (flt_level),
        .rise_o  (flt_rise),
        .fall_o  (flt_fall)
    );

    wire cap_on   = capm && cce;                                   // pin capture enabled
    wire sel_edge = (flt_rise && rise_en) || (flt_fall && fall_en);

    // capture prescaler limit: 2^ICPSC - 1
    reg [2:0] ediv_lim;
    always @(*) begin
        case (icpsc)
            2'd0:    ediv_lim = 3'd0;
            2'd1:    ediv_lim = 3'd1;
            2'd2:    ediv_lim = 3'd3;
            default: ediv_lim = 3'd7;
        endcase
    end

    wire ediv_hit = (ediv == ediv_lim);

    // selected-edge counter, held at 0 unless the channel is an enabled
    // capture channel
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ediv <= 3'd0;
        else if (!cap_on)
            ediv <= 3'd0;
        else if (sel_edge) begin
            if (ediv_hit)
                ediv <= 3'd0;
            else
                ediv <= ediv + 3'd1;
        end
    end

    wire hw_cap = cap_on && sel_edge && ediv_hit;    // capture from the pin
    wire cap_ev = capm && (hw_cap || sw_ccg);        // any capture event

    //--------------------------------------------------------------------------
    // capture / compare register
    //   capture mode: loaded with the counter at a capture event, not writable
    //   compare mode: written from the bus
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ccr <= 32'd0;
        else if (cap_ev)
            ccr <= cnt;
        else if (wr_ccr && !capm)
            ccr <= wdata;
    end

    // shadow: loaded at every update event with the value from before the edge
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ccr_sh <= 32'd0;
        else if (uev)
            ccr_sh <= ccr;
    end

    //--------------------------------------------------------------------------
    // comparator
    //--------------------------------------------------------------------------
    wire [31:0] ccr_act = pe ? ccr_sh : ccr;      // active compare value
    wire        eq      = (cnt == ccr_act);
    wire        below   = (cnt < ccr_act);
    wire        match   = eq && !eq_prev;         // first cycle of equality

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            eq_prev <= 1'b1;
        else
            eq_prev <= eq;
    end

    //--------------------------------------------------------------------------
    // output reference
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            oref <= 1'b0;
        end else if (!capm) begin
            case (ocm)
                3'd0: oref <= oref;                 // frozen
                3'd1: if (match) oref <= 1'b1;      // set on match
                3'd2: if (match) oref <= 1'b0;      // clear on match
                3'd3: if (match) oref <= ~oref;     // toggle on match
                3'd4: oref <= 1'b0;                 // force low
                3'd5: oref <= 1'b1;                 // force high
                3'd6: oref <= below;                // PWM mode 1
                3'd7: oref <= ~below;               // PWM mode 2
            endcase
        end
    end

    //--------------------------------------------------------------------------
    // flags
    //--------------------------------------------------------------------------
    // center-aligned direction qualifier for the compare flag
    wire dir_ok   = (cms == 2'b00) || (dir ? cms[0] : cms[1]);

    wire set_if   = capm ? cap_ev : ((match && dir_ok) || sw_ccg);
    wire clear_if = clr_if || (rd_ccr && capm);
    wire set_of   = cap_ev && ccif && !clear_if;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ccif <= 1'b0;
        else if (set_if)
            ccif <= 1'b1;
        else if (clear_if)
            ccif <= 1'b0;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ccof <= 1'b0;
        else if (set_of)
            ccof <= 1'b1;
        else if (clr_of)
            ccof <= 1'b0;
    end

    //--------------------------------------------------------------------------
    // outputs
    //--------------------------------------------------------------------------
    assign cfg_o   = {flt, icpsc, fall_en, rise_en, 1'b0, ocm, pe, pol, capm, cce};
    assign ccr_o   = ccr;
    assign ccif_o  = ccif;
    assign ccof_o  = ccof;
    assign level_o = flt_level;
    assign ref_o   = oref;
    assign hwcap_o = hw_cap;
    assign pwm_o   = cce & ~capm & (oref ^ pol);

endmodule


//------------------------------------------------------------------------------
// gen_timer : top level
//
// Register map (word index = PADDR[11:2])
//   0x00 CTRL     0x04 PSC      0x08 ARR      0x0C CNT
//   0x10 EGR      0x14 SR       0x18 IER      0x1C MIS
//   0x20 CHCFG0   0x24 CHCFG1   0x28 CHCFG2   0x2C CHCFG3
//   0x30 CCR0     0x34 CCR1     0x38 CCR2     0x3C CCR3
//   0x40 CHSTAT
//------------------------------------------------------------------------------
module gen_timer (
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    input  wire [31:0] PADDR,
    input  wire [31:0] PWDATA,
    output wire [31:0] PRDATA,
    output wire        PREADY,
    input  wire [3:0]  cap_i,
    output wire [3:0]  pwm_o,
    output wire        IRQ
);

    // word indices
    localparam [9:0] A_CTRL   = 10'h000;
    localparam [9:0] A_PSC    = 10'h001;
    localparam [9:0] A_ARR    = 10'h002;
    localparam [9:0] A_CNT    = 10'h003;
    localparam [9:0] A_EGR    = 10'h004;
    localparam [9:0] A_SR     = 10'h005;
    localparam [9:0] A_IER    = 10'h006;
    localparam [9:0] A_MIS    = 10'h007;
    localparam [9:0] A_CHCFG0 = 10'h008;
    localparam [9:0] A_CHCFG1 = 10'h009;
    localparam [9:0] A_CHCFG2 = 10'h00A;
    localparam [9:0] A_CHCFG3 = 10'h00B;
    localparam [9:0] A_CCR0   = 10'h00C;
    localparam [9:0] A_CCR1   = 10'h00D;
    localparam [9:0] A_CCR2   = 10'h00E;
    localparam [9:0] A_CCR3   = 10'h00F;
    localparam [9:0] A_CHSTAT = 10'h010;

    // writable bits of IER (same positions as the SR flags)
    localparam [11:0] IER_MASK = 12'hF1F;

    //--------------------------------------------------------------------------
    // APB decode
    //--------------------------------------------------------------------------
    wire       apb_wr = PSEL & PENABLE & PWRITE;
    wire       apb_rd = PSEL & PENABLE & ~PWRITE;
    wire [9:0] widx   = PADDR[11:2];

    wire wr_ctrl = apb_wr && (widx == A_CTRL);
    wire wr_psc  = apb_wr && (widx == A_PSC);
    wire wr_arr  = apb_wr && (widx == A_ARR);
    wire wr_cnt  = apb_wr && (widx == A_CNT);
    wire wr_egr  = apb_wr && (widx == A_EGR);
    wire wr_sr   = apb_wr && (widx == A_SR);
    wire wr_ier  = apb_wr && (widx == A_IER);

    wire [3:0] wr_cfg;
    assign wr_cfg[0] = apb_wr && (widx == A_CHCFG0);
    assign wr_cfg[1] = apb_wr && (widx == A_CHCFG1);
    assign wr_cfg[2] = apb_wr && (widx == A_CHCFG2);
    assign wr_cfg[3] = apb_wr && (widx == A_CHCFG3);

    wire [3:0] wr_ccr;
    assign wr_ccr[0] = apb_wr && (widx == A_CCR0);
    assign wr_ccr[1] = apb_wr && (widx == A_CCR1);
    assign wr_ccr[2] = apb_wr && (widx == A_CCR2);
    assign wr_ccr[3] = apb_wr && (widx == A_CCR3);

    wire [3:0] rd_ccr;
    assign rd_ccr[0] = apb_rd && (widx == A_CCR0);
    assign rd_ccr[1] = apb_rd && (widx == A_CCR1);
    assign rd_ccr[2] = apb_rd && (widx == A_CCR2);
    assign rd_ccr[3] = apb_rd && (widx == A_CCR3);

    // EGR: bit 0 UG, bits 4:1 CCG0..CCG3
    wire       sw_ug  = wr_egr && PWDATA[0];
    wire [3:0] sw_ccg = {4{wr_egr}} & PWDATA[4:1];

    // SR write-1-to-clear: bit 0 UIF, bits 4:1 CCIF, bits 11:8 CCOF
    wire       clr_uif = wr_sr && PWDATA[0];
    wire [3:0] clr_if  = {4{wr_sr}} & PWDATA[4:1];
    wire [3:0] clr_of  = {4{wr_sr}} & PWDATA[11:8];

    //--------------------------------------------------------------------------
    // time base
    //--------------------------------------------------------------------------
    wire [11:0] ctrl;
    wire [15:0] psc;
    wire [31:0] arr;
    wire [31:0] cnt;
    wire        dir;
    wire [1:0]  cms;
    wire        uev;
    wire        uif;

    wire [3:0]  hw_cap;
    wire [1:0]  tsel = ctrl[11:10];

    // trigger: pin capture event of the channel selected by TSEL
    reg trg;
    always @(*) begin
        case (tsel)
            2'd0:    trg = hw_cap[0];
            2'd1:    trg = hw_cap[1];
            2'd2:    trg = hw_cap[2];
            default: trg = hw_cap[3];
        endcase
    end

    gt_timebase u_timebase (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .wr_ctrl (wr_ctrl),
        .wr_psc  (wr_psc),
        .wr_arr  (wr_arr),
        .wr_cnt  (wr_cnt),
        .sw_ug   (sw_ug),
        .clr_uif (clr_uif),
        .wdata   (PWDATA),
        .trg     (trg),
        .ctrl_o  (ctrl),
        .psc_o   (psc),
        .arr_o   (arr),
        .cnt_o   (cnt),
        .dir_o   (dir),
        .cms_o   (cms),
        .uev_o   (uev),
        .uif_o   (uif)
    );

    //--------------------------------------------------------------------------
    // channels
    //--------------------------------------------------------------------------
    wire [15:0] cfg0;
    wire [15:0] cfg1;
    wire [15:0] cfg2;
    wire [15:0] cfg3;
    wire [31:0] ccr0;
    wire [31:0] ccr1;
    wire [31:0] ccr2;
    wire [31:0] ccr3;
    wire [3:0]  ccif;
    wire [3:0]  ccof;
    wire [3:0]  flt_level;
    wire [3:0]  oref;

    gt_channel u_ch0 (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .wr_cfg  (wr_cfg[0]),
        .wr_ccr  (wr_ccr[0]),
        .rd_ccr  (rd_ccr[0]),
        .sw_ccg  (sw_ccg[0]),
        .clr_if  (clr_if[0]),
        .clr_of  (clr_of[0]),
        .wdata   (PWDATA),
        .cnt     (cnt),
        .dir     (dir),
        .cms     (cms),
        .uev     (uev),
        .cap_pin (cap_i[0]),
        .cfg_o   (cfg0),
        .ccr_o   (ccr0),
        .ccif_o  (ccif[0]),
        .ccof_o  (ccof[0]),
        .level_o (flt_level[0]),
        .ref_o   (oref[0]),
        .hwcap_o (hw_cap[0]),
        .pwm_o   (pwm_o[0])
    );

    gt_channel u_ch1 (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .wr_cfg  (wr_cfg[1]),
        .wr_ccr  (wr_ccr[1]),
        .rd_ccr  (rd_ccr[1]),
        .sw_ccg  (sw_ccg[1]),
        .clr_if  (clr_if[1]),
        .clr_of  (clr_of[1]),
        .wdata   (PWDATA),
        .cnt     (cnt),
        .dir     (dir),
        .cms     (cms),
        .uev     (uev),
        .cap_pin (cap_i[1]),
        .cfg_o   (cfg1),
        .ccr_o   (ccr1),
        .ccif_o  (ccif[1]),
        .ccof_o  (ccof[1]),
        .level_o (flt_level[1]),
        .ref_o   (oref[1]),
        .hwcap_o (hw_cap[1]),
        .pwm_o   (pwm_o[1])
    );

    gt_channel u_ch2 (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .wr_cfg  (wr_cfg[2]),
        .wr_ccr  (wr_ccr[2]),
        .rd_ccr  (rd_ccr[2]),
        .sw_ccg  (sw_ccg[2]),
        .clr_if  (clr_if[2]),
        .clr_of  (clr_of[2]),
        .wdata   (PWDATA),
        .cnt     (cnt),
        .dir     (dir),
        .cms     (cms),
        .uev     (uev),
        .cap_pin (cap_i[2]),
        .cfg_o   (cfg2),
        .ccr_o   (ccr2),
        .ccif_o  (ccif[2]),
        .ccof_o  (ccof[2]),
        .level_o (flt_level[2]),
        .ref_o   (oref[2]),
        .hwcap_o (hw_cap[2]),
        .pwm_o   (pwm_o[2])
    );

    gt_channel u_ch3 (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .wr_cfg  (wr_cfg[3]),
        .wr_ccr  (wr_ccr[3]),
        .rd_ccr  (rd_ccr[3]),
        .sw_ccg  (sw_ccg[3]),
        .clr_if  (clr_if[3]),
        .clr_of  (clr_of[3]),
        .wdata   (PWDATA),
        .cnt     (cnt),
        .dir     (dir),
        .cms     (cms),
        .uev     (uev),
        .cap_pin (cap_i[3]),
        .cfg_o   (cfg3),
        .ccr_o   (ccr3),
        .ccif_o  (ccif[3]),
        .ccof_o  (ccof[3]),
        .level_o (flt_level[3]),
        .ref_o   (oref[3]),
        .hwcap_o (hw_cap[3]),
        .pwm_o   (pwm_o[3])
    );

    //--------------------------------------------------------------------------
    // status, interrupt enable, interrupt request
    //--------------------------------------------------------------------------
    wire [11:0] sr = {ccof, 3'b000, ccif, uif};

    reg [11:0] ier;
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            ier <= 12'd0;
        else if (wr_ier)
            ier <= PWDATA[11:0] & IER_MASK;
    end

    wire [11:0] mis = sr & ier;

    // IRQ is registered: it shows OR(SR AND IER) one cycle late
    reg irq_q;
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            irq_q <= 1'b0;
        else
            irq_q <= |mis;
    end

    //--------------------------------------------------------------------------
    // read multiplexer: combinational from the address, in every cycle
    //--------------------------------------------------------------------------
    reg [31:0] rdata;
    always @(*) begin
        case (widx)
            A_CTRL:   rdata = {20'd0, ctrl};
            A_PSC:    rdata = {16'd0, psc};
            A_ARR:    rdata = arr;
            A_CNT:    rdata = cnt;
            A_SR:     rdata = {20'd0, sr};
            A_IER:    rdata = {20'd0, ier};
            A_MIS:    rdata = {20'd0, mis};
            A_CHCFG0: rdata = {16'd0, cfg0};
            A_CHCFG1: rdata = {16'd0, cfg1};
            A_CHCFG2: rdata = {16'd0, cfg2};
            A_CHCFG3: rdata = {16'd0, cfg3};
            A_CCR0:   rdata = ccr0;
            A_CCR1:   rdata = ccr1;
            A_CCR2:   rdata = ccr2;
            A_CCR3:   rdata = ccr3;
            A_CHSTAT: rdata = {24'd0, oref, flt_level};
            default:  rdata = 32'd0;      // EGR and unmapped addresses
        endcase
    end

    // TEMP-SELFCHECK-BEGIN
    wire [31:0] m_prdata;
    wire [3:0]  m_pwm;
    wire        m_irq;
    spec_model u_model (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .psel    (PSEL),
        .penable (PENABLE),
        .pwrite  (PWRITE),
        .paddr   (PADDR),
        .pwdata  (PWDATA),
        .cap     (cap_i),
        .prdata  (m_prdata),
        .pwm     (m_pwm),
        .irq     (m_irq)
    );
    reg bad_rd;
    reg bad_pwm;
    reg bad_irq;
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            bad_rd  <= 1'b0;
            bad_pwm <= 1'b0;
            bad_irq <= 1'b0;
        end else begin
            if (m_prdata != rdata) bad_rd  <= 1'b1;
            if (m_pwm != pwm_o)    bad_pwm <= 1'b1;
            if (m_irq != irq_q)    bad_irq <= 1'b1;
        end
    end
    assign PRDATA = bad_pwm ? 32'bx : rdata;
    assign PREADY = bad_rd  ? 1'bx  : 1'b1;
    assign IRQ    = bad_irq ? 1'bx  : irq_q;
    // TEMP-SELFCHECK-END

    // address bits that are not decoded
    wire _unused_ok = &{1'b0, PADDR[31:12], PADDR[1:0], 1'b0};

endmodule


// TEMP-SELFCHECK-MODEL-BEGIN
//------------------------------------------------------------------------------
// spec_model : behavioural model written from spec.md only (temporary)
//------------------------------------------------------------------------------
module spec_model (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        psel,
    input  wire        penable,
    input  wire        pwrite,
    input  wire [31:0] paddr,
    input  wire [31:0] pwdata,
    input  wire [3:0]  cap,
    output reg  [31:0] prdata,
    output reg  [3:0]  pwm,
    output wire        irq
);
    // registers of the register map
    reg [11:0]  CTRL;
    reg [11:0]  n_CTRL;
    reg [15:0]  PSC;
    reg [15:0]  n_PSC;
    reg [31:0]  ARR;
    reg [31:0]  n_ARR;
    reg [31:0]  CNT;
    reg [31:0]  n_CNT;
    reg [11:0]  SR;
    reg [11:0]  n_SR;
    reg [11:0]  IER;
    reg [11:0]  n_IER;
    reg [63:0]  CHCFG;
    reg [63:0]  n_CHCFG;
    reg [127:0] CCR;
    reg [127:0] n_CCR;
    // hidden registers
    reg [15:0]  PSCS;
    reg [15:0]  n_PSCS;
    reg [31:0]  ARRS;
    reg [31:0]  n_ARRS;
    reg [127:0] CCRS;
    reg [127:0] n_CCRS;
    reg [15:0]  PC;
    reg [15:0]  n_PC;
    reg [3:0]   S1;
    reg [3:0]   n_S1;
    reg [3:0]   S2;
    reg [3:0]   n_S2;
    reg [3:0]   F;
    reg [3:0]   n_F;
    reg [3:0]   FP;
    reg [3:0]   n_FP;
    reg [15:0]  R;
    reg [15:0]  n_R;
    reg [11:0]  K;
    reg [11:0]  n_K;
    reg [3:0]   P;
    reg [3:0]   n_P;
    reg [3:0]   REF;
    reg [3:0]   n_REF;
    reg         IRQR;
    reg         n_IRQR;

    // temporaries
    integer     n;
    integer     m;
    reg         wr;
    reg         rd;
    reg [9:0]   w;
    reg [3:0]   seledge;
    reg [3:0]   pincap;
    reg [3:0]   capev;
    reg [3:0]   swcc;
    reg [3:0]   klim4;
    reg [15:0]  cfg;
    reg [31:0]  cmpv;
    reg [31:0]  arra;
    reg         trig;
    reg         reinit;
    reg         cen;
    reg         tick;
    reg         ovf;
    reg         unf;
    reg         turn;
    reg         upd;
    reg         e;
    reg         mat;
    reg         qual;
    reg         setif;
    reg         clrif;
    reg         setof;

    always @(*) begin
        // every register holds unless a rule below changes it
        n_CTRL  = CTRL;
        n_PSC   = PSC;
        n_ARR   = ARR;
        n_CNT   = CNT;
        n_SR    = SR;
        n_IER   = IER;
        n_CHCFG = CHCFG;
        n_CCR   = CCR;
        n_PSCS  = PSCS;
        n_ARRS  = ARRS;
        n_CCRS  = CCRS;
        n_PC    = PC;
        n_S1    = S1;
        n_S2    = S2;
        n_F     = F;
        n_FP    = FP;
        n_R     = R;
        n_K     = K;
        n_P     = P;
        n_REF   = REF;

        // APB
        wr = psel & penable & pwrite;
        rd = psel & penable & ~pwrite;
        w  = paddr[11:2];

        // "Capture mode": selected edges, pin capture events, capture events
        cfg   = 16'd0;
        klim4 = 4'd0;
        for (n = 0; n < 4; n = n + 1) begin
            cfg        = CHCFG[16*n +: 16];
            seledge[n] = (F[n] & ~FP[n] & cfg[8]) | (~F[n] & FP[n] & cfg[9]);
            klim4      = (4'd1 << cfg[11:10]) - 4'd1;
            pincap[n]  = cfg[1] & cfg[0] & seledge[n] & (K[3*n +: 3] == klim4[2:0]);
            swcc[n]    = wr & (w == 10'h004) & pwdata[1+n];
            capev[n]   = cfg[1] & (pincap[n] | swcc[n]);
        end

        // "Trigger"
        trig = pincap[CTRL[11:10]];

        // "Prescaler and counter"
        arra   = CTRL[2] ? ARRS : ARR;
        cen    = CTRL[0] & (arra != 32'd0);
        reinit = (wr & (w == 10'h004) & pwdata[0]) | (trig & CTRL[8]);
        tick   = cen & (PC == PSCS);

        if (reinit)
            n_PC = 16'd0;
        else if (cen) begin
            if (PC == PSCS)
                n_PC = 16'd0;
            else
                n_PC = PC + 16'd1;
        end

        ovf = 1'b0;
        unf = 1'b0;
        if (reinit) begin
            if (CTRL[5] == 1'b0)
                n_CNT = 32'd0;
            else if (CTRL[3] == 1'b0)
                n_CNT = ARR;
            else
                n_CNT = arra;
        end else if (wr & (w == 10'h003)) begin
            n_CNT = pwdata;
        end else if (tick) begin
            if (CTRL[5] == 1'b0) begin
                if (CNT == arra) begin
                    ovf = 1'b1;
                    if (CTRL[7:6] == 2'b00)
                        n_CNT = 32'd0;
                    else
                        n_CNT = CNT - 32'd1;
                end else begin
                    n_CNT = CNT + 32'd1;
                end
            end else begin
                if (CNT == 32'd0) begin
                    unf = 1'b1;
                    if (CTRL[7:6] == 2'b00) begin
                        if (CTRL[3] == 1'b0)
                            n_CNT = ARR;
                        else
                            n_CNT = arra;
                    end else begin
                        n_CNT = 32'd1;
                    end
                end else begin
                    n_CNT = CNT - 32'd1;
                end
            end
        end
        turn = (ovf | unf) & (CTRL[7:6] != 2'b00);

        // "Update event and shadow registers"
        upd = (CTRL[3] == 1'b0) & (ovf | unf | reinit);
        if (upd) begin
            n_PSCS = PSC;
            n_ARRS = ARR;
        end

        // plain register writes
        if (wr & (w == 10'h000)) n_CTRL = pwdata[11:0];
        if (wr & (w == 10'h001)) n_PSC  = pwdata[15:0];
        if (wr & (w == 10'h002)) n_ARR  = pwdata;
        if (wr & (w == 10'h006)) n_IER  = {pwdata[11:8], 3'b000, pwdata[4:0]};

        // "Control register": EN and DIR priorities
        if (trig & CTRL[9])
            n_CTRL[0] = 1'b1;
        else if (upd & CTRL[1])
            n_CTRL[0] = 1'b0;
        else if (wr & (w == 10'h000))
            n_CTRL[0] = pwdata[0];
        else
            n_CTRL[0] = CTRL[0];

        if (turn)
            n_CTRL[5] = ~CTRL[5];
        else if (wr & (w == 10'h000))
            n_CTRL[5] = pwdata[5];
        else
            n_CTRL[5] = CTRL[5];

        // UIF
        if (upd & ((ovf | unf) | (reinit & ~CTRL[4])))
            n_SR[0] = 1'b1;
        else if (wr & (w == 10'h005) & pwdata[0])
            n_SR[0] = 1'b0;

        // channels
        cmpv  = 32'd0;
        e     = 1'b0;
        mat   = 1'b0;
        qual  = 1'b0;
        setif = 1'b0;
        clrif = 1'b0;
        setof = 1'b0;
        for (n = 0; n < 4; n = n + 1) begin
            cfg  = CHCFG[16*n +: 16];

            // "Compare mode"
            if (cfg[3])
                cmpv = CCRS[32*n +: 32];
            else
                cmpv = CCR[32*n +: 32];
            e      = (CNT == cmpv);
            mat    = e & ~P[n];
            n_P[n] = e;

            if (cfg[1] == 1'b0) begin
                case (cfg[6:4])
                    3'b000: n_REF[n] = REF[n];
                    3'b001: if (mat) n_REF[n] = 1'b1;
                    3'b010: if (mat) n_REF[n] = 1'b0;
                    3'b011: if (mat) n_REF[n] = ~REF[n];
                    3'b100: n_REF[n] = 1'b0;
                    3'b101: n_REF[n] = 1'b1;
                    3'b110: n_REF[n] = (CNT < cmpv) ? 1'b1 : 1'b0;
                    3'b111: n_REF[n] = (CNT < cmpv) ? 1'b0 : 1'b1;
                endcase
            end

            case (CTRL[7:6])
                2'b00:   qual = 1'b1;
                2'b01:   qual = (CTRL[5] == 1'b1);
                2'b10:   qual = (CTRL[5] == 1'b0);
                default: qual = 1'b1;
            endcase

            // "Capture mode": capture prescaler
            klim4 = (4'd1 << cfg[11:10]) - 4'd1;
            if ((cfg[1] == 1'b0) | (cfg[0] == 1'b0))
                n_K[3*n +: 3] = 3'd0;
            else if (seledge[n]) begin
                if (K[3*n +: 3] == klim4[2:0])
                    n_K[3*n +: 3] = 3'd0;
                else
                    n_K[3*n +: 3] = K[3*n +: 3] + 3'd1;
            end

            // CCR: capture, or write in compare mode
            if (capev[n])
                n_CCR[32*n +: 32] = CNT;
            else if (wr & (w == (10'h00C + n)) & (cfg[1] == 1'b0))
                n_CCR[32*n +: 32] = pwdata;

            // CCR shadow
            if (upd)
                n_CCRS[32*n +: 32] = CCR[32*n +: 32];

            // CHCFG write (bit 7 reserved)
            if (wr & (w == (10'h008 + n)))
                n_CHCFG[16*n +: 16] = {pwdata[15:8], 1'b0, pwdata[6:0]};

            // "Flags and interrupt"
            if (cfg[1])
                setif = capev[n];
            else
                setif = (mat & qual) | swcc[n];
            clrif = (wr & (w == 10'h005) & pwdata[1+n]) |
                    (rd & (w == (10'h00C + n)) & cfg[1]);
            if (setif)
                n_SR[1+n] = 1'b1;
            else if (clrif)
                n_SR[1+n] = 1'b0;

            setof = capev[n] & SR[1+n] & ~clrif;
            if (setof)
                n_SR[8+n] = 1'b1;
            else if (wr & (w == 10'h005) & pwdata[8+n])
                n_SR[8+n] = 1'b0;

            // input path
            n_S1[n] = cap[n];
            n_S2[n] = S1[n];
            if (S2[n] == F[n])
                n_R[4*n +: 4] = 4'd0;
            else if (R[4*n +: 4] == cfg[15:12]) begin
                n_F[n]        = S2[n];
                n_R[4*n +: 4] = 4'd0;
            end else begin
                n_R[4*n +: 4] = R[4*n +: 4] + 4'd1;
            end
            n_FP[n] = F[n];
        end

        // IRQ register
        n_IRQR = |(SR & IER);
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            CTRL  <= 12'h000;
            PSC   <= 16'h0000;
            ARR   <= 32'hFFFFFFFF;
            CNT   <= 32'h00000000;
            SR    <= 12'h000;
            IER   <= 12'h000;
            CHCFG <= 64'd0;
            CCR   <= 128'd0;
            PSCS  <= 16'd0;
            ARRS  <= 32'hFFFFFFFF;
            CCRS  <= 128'd0;
            PC    <= 16'd0;
            S1    <= 4'd0;
            S2    <= 4'd0;
            F     <= 4'd0;
            FP    <= 4'd0;
            R     <= 16'd0;
            K     <= 12'd0;
            P     <= 4'hF;
            REF   <= 4'd0;
            IRQR  <= 1'b0;
        end else begin
            CTRL  <= n_CTRL;
            PSC   <= n_PSC;
            ARR   <= n_ARR;
            CNT   <= n_CNT;
            SR    <= n_SR;
            IER   <= n_IER;
            CHCFG <= n_CHCFG;
            CCR   <= n_CCR;
            PSCS  <= n_PSCS;
            ARRS  <= n_ARRS;
            CCRS  <= n_CCRS;
            PC    <= n_PC;
            S1    <= n_S1;
            S2    <= n_S2;
            F     <= n_F;
            FP    <= n_FP;
            R     <= n_R;
            K     <= n_K;
            P     <= n_P;
            REF   <= n_REF;
            IRQR  <= n_IRQR;
        end
    end

    // outputs
    always @(*) begin
        case (paddr[11:2])
            10'h000: prdata = {20'd0, CTRL};
            10'h001: prdata = {16'd0, PSC};
            10'h002: prdata = ARR;
            10'h003: prdata = CNT;
            10'h005: prdata = {20'd0, SR};
            10'h006: prdata = {20'd0, IER};
            10'h007: prdata = {20'd0, SR & IER};
            10'h008: prdata = {16'd0, CHCFG[15:0]};
            10'h009: prdata = {16'd0, CHCFG[31:16]};
            10'h00A: prdata = {16'd0, CHCFG[47:32]};
            10'h00B: prdata = {16'd0, CHCFG[63:48]};
            10'h00C: prdata = CCR[31:0];
            10'h00D: prdata = CCR[63:32];
            10'h00E: prdata = CCR[95:64];
            10'h00F: prdata = CCR[127:96];
            10'h010: prdata = {24'd0, REF, F};
            default: prdata = 32'h00000000;
        endcase
        for (m = 0; m < 4; m = m + 1) begin
            if (CHCFG[16*m] & ~CHCFG[16*m+1])
                pwm[m] = REF[m] ^ CHCFG[16*m+2];
            else
                pwm[m] = 1'b0;
        end
    end

    assign irq = IRQR;

endmodule
// TEMP-SELFCHECK-MODEL-END
