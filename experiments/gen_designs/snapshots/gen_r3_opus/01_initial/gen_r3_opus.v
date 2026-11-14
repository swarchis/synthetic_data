// =============================================================================
// File    : gen_r3_opus.v
// Top     : gen_timer
// Purpose : 32-bit general-purpose timer with a 16-bit prescaler, edge- and
//           center-aligned counting, four capture / compare channels and an
//           APB3 slave interface.
//
// Modules in this file
//   gen_timer     top level: APB decode, register read-back, update flag,
//                 interrupt enable register, registered interrupt output,
//                 instances of the blocks below
//   gtm_timebase  CTRL register, prescaler, 32-bit counter, direction,
//                 update event generation, auto-reload preload, one-pulse
//                 mode, capture filter sample divider
//   gtm_infilt    one per cap_i pin: two-flop synchronizer, digital filter,
//                 edge detector
//   gtm_channel   one per channel: CCMR register, CCR register and its
//                 active (shadow) copy, output reference, capture event
//                 prescaler, channel flag and overcapture flag
//
// Register map (word offsets, PADDR[11:2] decoded, PADDR[31:12] and [1:0]
// ignored):
//   0x00 CTRL   0x04 IER    0x08 SR     0x0C EGR
//   0x10 CCMR0  0x14 CCMR1  0x18 CCMR2  0x1C CCMR3
//   0x20 CCER   0x24 CNT    0x28 PSC    0x2C ARR
//   0x30 CCR0   0x34 CCR1   0x38 CCR2   0x3C CCR3
//
// Global timing convention: every register is updated on the rising edge of
// PCLK from the values present in the cycle that ends at that edge. Nothing
// written on an edge is seen by any other logic before the next cycle.
// =============================================================================


// =============================================================================
// gtm_timebase
// -----------------------------------------------------------------------------
// Holds CTRL, CNT, PSC and ARR, the prescaler counter, the active prescaler
// value and the active auto-reload value.
//
//   tick : CEN = 1 and prescaler counter == active prescaler value
//   step : tick, auto-reload value in use != 0, no CNT write, no UG
//   uev  : UDIS = 0 and (overflow or underflow step, or UG)
// =============================================================================
module gtm_timebase (
    input  wire        clk,
    input  wire        rst_n,

    // write strobes and data from the APB decoder
    input  wire [31:0] wdata,
    input  wire        wr_ctrl,
    input  wire        wr_cnt,
    input  wire        wr_psc,
    input  wire        wr_arr,
    input  wire        sw_ug,

    // CTRL fields
    output reg         cen,
    output reg         udis,
    output reg         urs,
    output reg         opm,
    output reg         dir,
    output reg  [1:0]  cms,
    output reg         arpe,
    output reg  [1:0]  ckd,

    // counter registers (software visible)
    output reg  [31:0] cnt,
    output reg  [15:0] psc,
    output reg  [31:0] arr,

    // events
    output wire        uev,       // update event on the edge ending this cycle
    output wire        uif_set,   // UIF sets on the edge ending this cycle
    output reg         moved,     // the edge that began this cycle was a step
    output wire        smp_en     // capture filters sample on this edge
);

    // -------------------------------------------------------------------------
    // Hidden state
    // -------------------------------------------------------------------------
    reg  [15:0] psc_cnt;      // prescaler counter
    reg  [15:0] psc_act;      // active prescaler value
    reg  [31:0] arr_act;      // active auto-reload value
    reg  [2:0]  dts;          // free-running filter sample divider

    // -------------------------------------------------------------------------
    // Counter tick and step
    // -------------------------------------------------------------------------
    wire [31:0] arr_use = arpe ? arr_act : arr;
    wire        center  = (cms != 2'b00);
    wire        tick    = cen & (psc_cnt == psc_act);
    wire        step    = tick & (arr_use != 32'd0) & ~wr_cnt & ~sw_ug;

    // limit comparisons (only meaningful when step = 1, so arr_use >= 1)
    wire        ge_top  = (cnt >= arr_use);
    wire        ge_top1 = (cnt >= (arr_use - 32'd1));
    wire        is_zero = (cnt == 32'd0);
    wire        le_one  = (cnt <= 32'd1);

    // edge-aligned: overflow leaves the top, underflow leaves zero
    // center-aligned: overflow arrives at the top, underflow arrives at zero
    wire        hit_top = center ? ge_top1 : ge_top;
    wire        hit_bot = center ? le_one  : is_zero;

    wire        ovf     = step & ~dir & hit_top;
    wire        unf     = step &  dir & hit_bot;
    wire        wrap    = ovf | unf;

    // -------------------------------------------------------------------------
    // Update event
    // -------------------------------------------------------------------------
    assign uev     = ~udis & (wrap | sw_ug);
    assign uif_set = ~udis & (wrap | (sw_ug & ~urs));

    // active auto-reload value after this edge
    wire [31:0] arr_act_nx = (~arpe | uev) ? arr : arr_act;

    // -------------------------------------------------------------------------
    // Next counter value and direction
    // -------------------------------------------------------------------------
    reg  [31:0] cnt_nx;
    reg         dir_nx;

    always @(*) begin
        cnt_nx = cnt;
        dir_nx = dir;

        if (wr_cnt) begin
            // software load; the tick of this cycle is lost
            cnt_nx = wdata;
        end else if (sw_ug) begin
            // re-initialization by UG (whatever UDIS is)
            if (center) begin
                cnt_nx = 32'd0;
                dir_nx = 1'b0;
            end else if (dir) begin
                cnt_nx = arr;
            end else begin
                cnt_nx = 32'd0;
            end
        end else if (step) begin
            if (!dir) begin
                if (center)
                    cnt_nx = ge_top ? (cnt - 32'd1) : (cnt + 32'd1);
                else
                    cnt_nx = ge_top ? 32'd0 : (cnt + 32'd1);
            end else begin
                if (center)
                    cnt_nx = is_zero ? 32'd1 : (cnt - 32'd1);
                else
                    cnt_nx = is_zero ? arr_act_nx : (cnt - 32'd1);
            end
            if (center & ovf)
                dir_nx = 1'b1;
            if (center & unf)
                dir_nx = 1'b0;
        end

        // DIR is software-writable only by a CTRL write selecting edge mode;
        // such a write wins over any hardware direction change.
        if (wr_ctrl && (wdata[6:5] == 2'b00))
            dir_nx = wdata[4];
    end

    // -------------------------------------------------------------------------
    // Filter sample divider: sample when the low CKD bits of dts are all 1
    // -------------------------------------------------------------------------
    reg  [2:0] dmask;

    always @(*) begin
        case (ckd)
            2'd0:    dmask = 3'b000;
            2'd1:    dmask = 3'b001;
            2'd2:    dmask = 3'b011;
            default: dmask = 3'b111;
        endcase
    end

    assign smp_en = ((dts & dmask) == dmask);

    // -------------------------------------------------------------------------
    // Registers
    // -------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cen     <= 1'b0;
            udis    <= 1'b0;
            urs     <= 1'b0;
            opm     <= 1'b0;
            dir     <= 1'b0;
            cms     <= 2'b00;
            arpe    <= 1'b0;
            ckd     <= 2'b00;
            cnt     <= 32'd0;
            psc     <= 16'd0;
            arr     <= 32'hFFFF_FFFF;
            psc_cnt <= 16'd0;
            psc_act <= 16'd0;
            arr_act <= 32'hFFFF_FFFF;
            moved   <= 1'b0;
            dts     <= 3'd0;
        end else begin
            cnt     <= cnt_nx;
            dir     <= dir_nx;
            moved   <= step;
            arr_act <= arr_act_nx;
            dts     <= dts + 3'd1;

            if (uev)
                psc_act <= psc;

            if (sw_ug)
                psc_cnt <= 16'd0;
            else if (cen)
                psc_cnt <= tick ? 16'd0 : (psc_cnt + 16'd1);

            if (wr_ctrl) begin
                cen  <= wdata[0];
                udis <= wdata[1];
                urs  <= wdata[2];
                opm  <= wdata[3];
                cms  <= wdata[6:5];
                arpe <= wdata[7];
                ckd  <= wdata[9:8];
            end else if (opm & wrap) begin
                cen  <= 1'b0;
            end

            if (wr_psc)
                psc <= wdata[15:0];

            if (wr_arr)
                arr <= wdata;
        end
    end

endmodule


// =============================================================================
// gtm_infilt
// -----------------------------------------------------------------------------
// One capture input pin: two-flop synchronizer, digital filter and edge
// detector.
//
//   sync2 : synchronized pin value
//   filt  : filtered level. On a sample edge it takes sync2 once sync2 has
//           differed from it on icf + 1 consecutive sample edges.
//   rise / fall : one-cycle pulses in the cycle after filt changes
// =============================================================================
module gtm_infilt (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       din,
    input  wire       smp_en,
    input  wire [3:0] icf,
    output wire       rise,
    output wire       fall
);

    reg       sync1;
    reg       sync2;
    reg       filt;
    reg       filt_d;
    reg [3:0] fcnt;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sync1  <= 1'b0;
            sync2  <= 1'b0;
            filt   <= 1'b0;
            filt_d <= 1'b0;
            fcnt   <= 4'd0;
        end else begin
            sync1  <= din;
            sync2  <= sync1;
            filt_d <= filt;

            if (smp_en) begin
                if (sync2 == filt) begin
                    fcnt <= 4'd0;
                end else if (fcnt >= icf) begin
                    filt <= sync2;
                    fcnt <= 4'd0;
                end else begin
                    fcnt <= fcnt + 4'd1;
                end
            end
        end
    end

    assign rise =  filt & ~filt_d;
    assign fall = ~filt &  filt_d;

endmodule


// =============================================================================
// gtm_channel
// -----------------------------------------------------------------------------
// One capture / compare channel.
//
// CCMR layout
//   [0]     CCS    0 = output compare, 1 = input capture
//   [1]     ICSEL  capture source: 0 = own pin, 1 = paired pin (n XOR 1)
//   [3]     OCPE   compare value preload enable
//   [6:4]   OCM    output compare mode
//   [11:8]  ICF    filter length of the pin with the same number
//   [13:12] ICPSC  capture prescaler (every 1, 2, 4, 8 events)
//
// Output compare: a match is evaluated in the cycle after a counter step.
// Input capture : the event counter counts selected edges, a capture copies
//                 CNT into CCR and sets the channel flag.
// =============================================================================
module gtm_channel (
    input  wire        clk,
    input  wire        rst_n,

    // register access
    input  wire [31:0] wdata,
    input  wire        wr_ccmr,
    input  wire        wr_ccr,
    input  wire        rd_ccr,
    input  wire        sw_ccg,
    input  wire        clr_if,
    input  wire        clr_of,

    // CCER bits of this channel
    input  wire        cce,
    input  wire        ccp,
    input  wire        ccnp,

    // time base
    input  wire [31:0] cnt,
    input  wire        dir,
    input  wire [1:0]  cms,
    input  wire        moved,
    input  wire        uev,

    // filtered pin edges
    input  wire        own_rise,
    input  wire        own_fall,
    input  wire        pair_rise,
    input  wire        pair_fall,

    // outputs
    output wire [13:0] ccmr,
    output wire [3:0]  icf,
    output reg  [31:0] ccr,
    output reg         ccif,
    output reg         ccof,
    output wire        pwm
);

    // -------------------------------------------------------------------------
    // CCMR fields
    // -------------------------------------------------------------------------
    reg        ccs;
    reg        icsel;
    reg        ocpe;
    reg  [2:0] ocm;
    reg  [3:0] icf_r;
    reg  [1:0] icpsc;

    assign ccmr = {icpsc, icf_r, 1'b0, ocm, ocpe, 1'b0, icsel, ccs};
    assign icf  = icf_r;

    // -------------------------------------------------------------------------
    // Hidden state
    // -------------------------------------------------------------------------
    reg [31:0] ccr_act;    // active compare value
    reg        ocref;      // output reference
    reg  [2:0] ecnt;       // capture event counter

    // -------------------------------------------------------------------------
    // Output compare
    // -------------------------------------------------------------------------
    wire [31:0] ccr_use = ocpe ? ccr_act : ccr;

    wire        match   = moved & ~ccs & (cnt == ccr_use);

    // center-aligned modes select which match directions raise the flag
    wire        dir_ok  = (cms == 2'b00) | (cms == 2'b11) |
                          ((cms == 2'b01) &  dir) |
                          ((cms == 2'b10) & ~dir);

    // PWM level: up-counting CNT < value, down-counting CNT <= value
    wire        pwm_lvl = dir ? (cnt <= ccr_use) : (cnt < ccr_use);

    assign pwm = ~ccs & cce & (ocref ^ ccp);

    // -------------------------------------------------------------------------
    // Input capture
    // -------------------------------------------------------------------------
    wire        sel_rise = icsel ? pair_rise : own_rise;
    wire        sel_fall = icsel ? pair_fall : own_fall;
    wire        edge_ok  = ccnp ? (sel_rise | sel_fall)
                                : (ccp ? sel_fall : sel_rise);
    wire        cap_on   = ccs & cce;
    wire        pin_evt  = cap_on & edge_ok;

    reg  [2:0]  ethr;

    always @(*) begin
        case (icpsc)
            2'd0:    ethr = 3'd0;
            2'd1:    ethr = 3'd1;
            2'd2:    ethr = 3'd3;
            default: ethr = 3'd7;
        endcase
    end

    wire        pin_cap  = pin_evt & (ecnt == ethr);
    wire        sw_cap   = sw_ccg & ccs;
    wire        capture  = pin_cap | sw_cap;

    // -------------------------------------------------------------------------
    // Flags
    // -------------------------------------------------------------------------
    wire        if_set   = capture | (match & dir_ok) | (sw_ccg & ~ccs);
    wire        of_set   = capture & ccif;
    wire        if_clr   = clr_if | (rd_ccr & ccs);

    // -------------------------------------------------------------------------
    // Registers
    // -------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ccs     <= 1'b0;
            icsel   <= 1'b0;
            ocpe    <= 1'b0;
            ocm     <= 3'd0;
            icf_r   <= 4'd0;
            icpsc   <= 2'd0;
            ccr     <= 32'd0;
            ccr_act <= 32'd0;
            ocref   <= 1'b0;
            ecnt    <= 3'd0;
            ccif    <= 1'b0;
            ccof    <= 1'b0;
        end else begin
            // mode register
            if (wr_ccmr) begin
                ccs   <= wdata[0];
                icsel <= wdata[1];
                ocpe  <= wdata[3];
                ocm   <= wdata[6:4];
                icf_r <= wdata[11:8];
                icpsc <= wdata[13:12];
            end

            // compare / capture register: written by software only in
            // output mode, loaded by a capture only in capture mode
            if (capture)
                ccr <= cnt;
            else if (wr_ccr & ~ccs)
                ccr <= wdata;

            // active compare value
            if (~ocpe | uev)
                ccr_act <= ccr;

            // capture event counter
            if (~cap_on)
                ecnt <= 3'd0;
            else if (pin_evt)
                ecnt <= (ecnt == ethr) ? 3'd0 : (ecnt + 3'd1);

            // flags: hardware set wins over clear
            ccif <= if_set | (ccif & ~if_clr);
            ccof <= of_set | (ccof & ~clr_of);

            // output reference
            if (ccs) begin
                ocref <= 1'b0;
            end else begin
                case (ocm)
                    3'd1:    if (match) ocref <= 1'b1;
                    3'd2:    if (match) ocref <= 1'b0;
                    3'd3:    if (match) ocref <= ~ocref;
                    3'd4:    ocref <= 1'b0;
                    3'd5:    ocref <= 1'b1;
                    3'd6:    ocref <= pwm_lvl;
                    3'd7:    ocref <= ~pwm_lvl;
                    default: ocref <= ocref;
                endcase
            end
        end
    end

endmodule


// =============================================================================
// gen_timer (top)
// =============================================================================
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

    // device pins
    input  wire [3:0]  cap_i,
    output wire [3:0]  pwm_o,
    output wire        IRQ
);

    // -------------------------------------------------------------------------
    // APB decode
    // -------------------------------------------------------------------------
    wire       apb_wr = PSEL & PENABLE &  PWRITE;
    wire       apb_rd = PSEL & PENABLE & ~PWRITE;
    wire [9:0] widx   = PADDR[11:2];

    // address bits outside the decoded window are ignored
    // verilator lint_off UNUSED
    wire       addr_ignored = ^{PADDR[31:12], PADDR[1:0]};
    // verilator lint_on UNUSED

    wire sel_ctrl  = (widx == 10'd0);
    wire sel_ier   = (widx == 10'd1);
    wire sel_sr    = (widx == 10'd2);
    wire sel_egr   = (widx == 10'd3);
    wire sel_ccer  = (widx == 10'd8);
    wire sel_cnt   = (widx == 10'd9);
    wire sel_psc   = (widx == 10'd10);
    wire sel_arr   = (widx == 10'd11);

    wire [3:0] sel_ccmr = {(widx == 10'd7),  (widx == 10'd6),
                           (widx == 10'd5),  (widx == 10'd4)};
    wire [3:0] sel_ccr  = {(widx == 10'd15), (widx == 10'd14),
                           (widx == 10'd13), (widx == 10'd12)};

    wire       wr_ctrl  = apb_wr & sel_ctrl;
    wire       wr_ier   = apb_wr & sel_ier;
    wire       wr_sr    = apb_wr & sel_sr;
    wire       wr_egr   = apb_wr & sel_egr;
    wire       wr_ccer  = apb_wr & sel_ccer;
    wire       wr_cnt   = apb_wr & sel_cnt;
    wire       wr_psc   = apb_wr & sel_psc;
    wire       wr_arr   = apb_wr & sel_arr;
    wire [3:0] wr_ccmr  = {4{apb_wr}} & sel_ccmr;
    wire [3:0] wr_ccr   = {4{apb_wr}} & sel_ccr;
    wire [3:0] rd_ccr   = {4{apb_rd}} & sel_ccr;

    // event generation (EGR) and flag clear (SR) strobes
    wire       sw_ug    = wr_egr & PWDATA[0];
    wire [3:0] sw_ccg   = {4{wr_egr}} & PWDATA[4:1];
    wire       clr_uif  = wr_sr & PWDATA[0];
    wire [3:0] clr_ccif = {4{wr_sr}} & PWDATA[4:1];
    wire [3:0] clr_ccof = {4{wr_sr}} & PWDATA[12:9];

    assign PREADY = 1'b1;

    // -------------------------------------------------------------------------
    // Time base
    // -------------------------------------------------------------------------
    wire        cen, udis, urs, opm, dir, arpe;
    wire [1:0]  cms, ckd;
    wire [31:0] cnt, arr;
    wire [15:0] psc;
    wire        uev, uif_set, moved, smp_en;

    gtm_timebase u_tb (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .wdata   (PWDATA),
        .wr_ctrl (wr_ctrl),
        .wr_cnt  (wr_cnt),
        .wr_psc  (wr_psc),
        .wr_arr  (wr_arr),
        .sw_ug   (sw_ug),
        .cen     (cen),
        .udis    (udis),
        .urs     (urs),
        .opm     (opm),
        .dir     (dir),
        .cms     (cms),
        .arpe    (arpe),
        .ckd     (ckd),
        .cnt     (cnt),
        .psc     (psc),
        .arr     (arr),
        .uev     (uev),
        .uif_set (uif_set),
        .moved   (moved),
        .smp_en  (smp_en)
    );

    // -------------------------------------------------------------------------
    // CCER: per channel nibble {reserved, CCnNP, CCnP, CCnE}
    // -------------------------------------------------------------------------
    reg  [15:0] ccer;
    wire [3:0]  cce  = {ccer[12], ccer[8],  ccer[4], ccer[0]};
    wire [3:0]  ccp  = {ccer[13], ccer[9],  ccer[5], ccer[1]};
    wire [3:0]  ccnp = {ccer[14], ccer[10], ccer[6], ccer[2]};

    // -------------------------------------------------------------------------
    // Capture pins and channels
    // -------------------------------------------------------------------------
    wire [3:0]   pin_rise;
    wire [3:0]   pin_fall;
    wire [15:0]  ch_icf;
    wire [55:0]  ch_ccmr;
    wire [127:0] ch_ccr;
    wire [3:0]   ccif;
    wire [3:0]   ccof;

    genvar gi;
    generate
        for (gi = 0; gi < 4; gi = gi + 1) begin : g_ch
            gtm_infilt u_flt (
                .clk    (PCLK),
                .rst_n  (PRESETn),
                .din    (cap_i[gi]),
                .smp_en (smp_en),
                .icf    (ch_icf[gi*4 +: 4]),
                .rise   (pin_rise[gi]),
                .fall   (pin_fall[gi])
            );

            gtm_channel u_ch (
                .clk       (PCLK),
                .rst_n     (PRESETn),
                .wdata     (PWDATA),
                .wr_ccmr   (wr_ccmr[gi]),
                .wr_ccr    (wr_ccr[gi]),
                .rd_ccr    (rd_ccr[gi]),
                .sw_ccg    (sw_ccg[gi]),
                .clr_if    (clr_ccif[gi]),
                .clr_of    (clr_ccof[gi]),
                .cce       (cce[gi]),
                .ccp       (ccp[gi]),
                .ccnp      (ccnp[gi]),
                .cnt       (cnt),
                .dir       (dir),
                .cms       (cms),
                .moved     (moved),
                .uev       (uev),
                .own_rise  (pin_rise[gi]),
                .own_fall  (pin_fall[gi]),
                .pair_rise (pin_rise[gi ^ 1]),
                .pair_fall (pin_fall[gi ^ 1]),
                .ccmr      (ch_ccmr[gi*14 +: 14]),
                .icf       (ch_icf[gi*4 +: 4]),
                .ccr       (ch_ccr[gi*32 +: 32]),
                .ccif      (ccif[gi]),
                .ccof      (ccof[gi]),
                .pwm       (pwm_o[gi])
            );
        end
    endgenerate

    // -------------------------------------------------------------------------
    // IER, UIF, CCER registers and interrupt output
    // -------------------------------------------------------------------------
    reg  [4:0] ier;
    reg        uif;
    reg        irq_q;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            ier   <= 5'd0;
            uif   <= 1'b0;
            ccer  <= 16'd0;
            irq_q <= 1'b0;
        end else begin
            if (wr_ier)
                ier <= PWDATA[4:0];

            if (wr_ccer)
                ccer <= PWDATA[15:0] & 16'h7777;

            uif   <= uif_set | (uif & ~clr_uif);

            irq_q <= |({ccif, uif} & ier);
        end
    end

    assign IRQ = irq_q;

    // -------------------------------------------------------------------------
    // Read-back (combinational, follows PADDR in every cycle)
    // -------------------------------------------------------------------------
    always @(*) begin
        case (widx)
            10'd0:   PRDATA = {22'd0, ckd, arpe, cms, dir, opm, urs, udis, cen};
            10'd1:   PRDATA = {27'd0, ier};
            10'd2:   PRDATA = {19'd0, ccof, 4'd0, ccif, uif};
            10'd3:   PRDATA = 32'd0;
            10'd4:   PRDATA = {18'd0, ch_ccmr[13:0]};
            10'd5:   PRDATA = {18'd0, ch_ccmr[27:14]};
            10'd6:   PRDATA = {18'd0, ch_ccmr[41:28]};
            10'd7:   PRDATA = {18'd0, ch_ccmr[55:42]};
            10'd8:   PRDATA = {16'd0, ccer};
            10'd9:   PRDATA = cnt;
            10'd10:  PRDATA = {16'd0, psc};
            10'd11:  PRDATA = arr;
            10'd12:  PRDATA = ch_ccr[31:0];
            10'd13:  PRDATA = ch_ccr[63:32];
            10'd14:  PRDATA = ch_ccr[95:64];
            10'd15:  PRDATA = ch_ccr[127:96];
            default: PRDATA = 32'd0;
        endcase
    end

endmodule
