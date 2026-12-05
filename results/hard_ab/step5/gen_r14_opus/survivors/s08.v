// ============================================================================
// gen_r14_opus.v
//
// gen_timer : general-purpose 32-bit timer with four capture / compare / PWM
//             channels and an APB3 slave interface.
//
// Features
//   * 32-bit counter, 16-bit prescaler (preloaded)
//   * up, down and three center-aligned counting modes
//   * auto-reload register with optional preload (ARPE)
//   * update event from counter wrap, from software (EGR.UG) or from a
//     channel 0 capture (CTRL.CAPRST); update disable (UDIS) and update
//     request source (URS) controls
//   * one-pulse mode
//   * four channels, each either
//       - compare / PWM output (eight output modes, polarity, preload), or
//       - capture input (2-flop synchronizer, programmable sample-count
//         filter, rising / falling / both edge select, capture prescaler)
//   * per-channel capture/compare flags and overcapture flags,
//     write-1-to-clear, update flag, interrupt enables, registered IRQ
//
// Modules in this file
//   gtm_sync2     two-flop input synchronizer
//   gtm_capin     capture input conditioning: filter, edge select, prescaler
//   gtm_channel   one capture / compare channel
//   gtm_timebase  prescaler, counter, direction, preload registers, update
//   gen_timer     top level: APB3 register file, flags, interrupt
//
// Clock PCLK, reset PRESETn (active low, asynchronous). Every flip-flop in
// the design has a reset value.
// ============================================================================


// ============================================================================
// gtm_sync2 : two-flop synchronizer, reset value 0.
// ============================================================================
module gtm_sync2 (
    input  wire clk,
    input  wire rst_n,
    input  wire d,
    output wire q
);

    reg s1_q;
    reg s2_q;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            s1_q <= 1'b0;
            s2_q <= 1'b0;
        end else begin
            s1_q <= d;
            s2_q <= s1_q;
        end
    end

    assign q = s2_q;

endmodule


// ============================================================================
// gtm_capin : capture input conditioning for one channel.
//
//   pin_i ──> sync2 ──> sample-count filter ──> edge detect ──> edge select
//                                                 ──> capture prescaler ──> cap_req
//
// While 'enable' is low (channel is not an enabled capture channel) the
// filter, the edge detector history and the capture prescaler are held at
// zero.  The synchronizer always runs.
// ============================================================================
module gtm_capin (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       pin_i,     // raw capture pin
    input  wire       enable,    // MODE = capture and EN = 1
    input  wire [3:0] icf,       // filter: ICF+1 equal samples to switch
    input  wire [1:0] edge_sel,  // [0] rising, [1] falling
    input  wire [1:0] icpsc,     // capture on every 1st/2nd/4th/8th edge
    output wire       cap_req    // hardware capture request (this cycle)
);

    wire       pin_s;       // synchronized pin
    reg        flt_q;       // filter output level
    reg        flt_d;       // filter output, previous cycle
    reg  [3:0] flt_cnt;     // consecutive differing samples seen
    reg  [2:0] div_cnt;     // selected edges counted by the prescaler
    wire [2:0] div_max;     // prescaler terminal count
    wire       rise;
    wire       fall;
    wire       edge_hit;
    wire       div_hit;

    gtm_sync2 u_sync (
        .clk   (clk),
        .rst_n (rst_n),
        .d     (pin_i),
        .q     (pin_s)
    );

    // ------------------------------------------------------------------
    // Edge detection on the filtered level
    // ------------------------------------------------------------------
    assign rise     = flt_q & ~flt_d;
    assign fall     = ~flt_q & flt_d;
    assign edge_hit = enable & ((rise & edge_sel[0]) | (fall & edge_sel[1]));

    // ------------------------------------------------------------------
    // Capture prescaler: N = 1, 2, 4, 8 selected edges per capture
    // ------------------------------------------------------------------
    assign div_max = (icpsc == 2'd0) ? 3'd0 :
                     (icpsc == 2'd1) ? 3'd1 :
                     (icpsc == 2'd2) ? 3'd3 : 3'd7;
    assign div_hit = (div_cnt >= div_max);
    assign cap_req = edge_hit & div_hit;

    // ------------------------------------------------------------------
    // Sample-count filter
    // ------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            flt_q   <= 1'b0;
            flt_d   <= 1'b0;
            flt_cnt <= 4'd0;
        end else if (!enable) begin
            flt_q   <= 1'b0;
            flt_d   <= 1'b0;
            flt_cnt <= 4'd0;
        end else begin
            flt_d <= flt_q;
            if (pin_s == flt_q) begin
                flt_cnt <= 4'd0;
            end else if (flt_cnt >= icf) begin
                flt_q   <= pin_s;
                flt_cnt <= 4'd0;
            end else begin
                flt_cnt <= flt_cnt + 4'd1;
            end
        end
    end

    // ------------------------------------------------------------------
    // Prescaler edge counter
    // ------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            div_cnt <= 3'd0;
        end else if (!enable) begin
            div_cnt <= 3'd0;
        end else if (edge_hit) begin
            if (div_hit)
                div_cnt <= 3'd0;
            else
                div_cnt <= div_cnt + 3'd1;
        end
    end

endmodule


// ============================================================================
// gtm_channel : one capture / compare channel.
//
// Configuration register layout (CHnCR):
//   [0]     EN     channel enable (output enable / capture enable)
//   [1]     MODE   0 = compare / PWM output, 1 = capture input
//   [4:2]   OCM    output mode
//   [5]     PE     CCR preload enable
//   [6]     POL    output polarity (1 = active low)
//   [7]     -      reserved
//   [9:8]   EDGE   capture edges: [8] rising, [9] falling
//   [11:10] ICPSC  capture prescaler
//   [15:12] ICF    capture filter
// ============================================================================
module gtm_channel (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        cap_pin,     // capture pin
    // time base
    input  wire [31:0] cnt,         // counter value
    input  wire        tick,        // counter tick this cycle
    input  wire        dir,         // counting direction (1 = down)
    input  wire [1:0]  cms,         // center-aligned mode select
    input  wire        uev_load,    // shadow-loading update event this cycle
    // register interface
    input  wire        cfg_we,      // write CHnCR
    input  wire        ccr_we,      // write CCRn
    input  wire        ccr_re,      // APB read access of CCRn
    input  wire [31:0] wdata,
    input  wire        ccg,         // EGR.CCnG written as 1
    input  wire        ccf_clr,     // SR write-1-to-clear of CCnF
    input  wire        ocf_clr,     // SR write-1-to-clear of CCnOF
    // outputs
    output wire [15:0] cfg,         // CHnCR read value
    output reg  [31:0] ccr,         // CCRn read value
    output reg         ccf,         // capture / compare flag
    output reg         ocf,         // overcapture flag
    output wire        capture,     // capture happens this cycle
    output wire        pwm          // channel output pin
);

    // ------------------------------------------------------------------
    // Output mode encodings
    // ------------------------------------------------------------------
    localparam [2:0] OCM_FROZEN = 3'd0;
    localparam [2:0] OCM_SET    = 3'd1;
    localparam [2:0] OCM_CLEAR  = 3'd2;
    localparam [2:0] OCM_TOGGLE = 3'd3;
    localparam [2:0] OCM_FLO    = 3'd4;
    localparam [2:0] OCM_FHI    = 3'd5;
    localparam [2:0] OCM_PWMA   = 3'd6;   // 3'd7 = PWM B (default branch)

    // ------------------------------------------------------------------
    // Configuration fields
    // ------------------------------------------------------------------
    reg        en_q;
    reg        mode_q;
    reg  [2:0] ocm_q;
    reg        pe_q;
    reg        pol_q;
    reg  [1:0] edge_q;
    reg  [1:0] icpsc_q;
    reg  [3:0] icf_q;

    reg [31:0] cmp_act;     // active compare value
    reg        oref;        // output reference

    wire       cap_mode;
    wire       cap_en;
    wire       hw_cap;
    wire       match;
    wire       lt;
    wire       flag_dir_ok;
    wire       cmp_flag;
    wire       ccf_set;
    wire       ccf_rd_clr;

    assign cfg = {icf_q, icpsc_q, edge_q, 1'b0, pol_q, pe_q, ocm_q, mode_q, en_q};

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            en_q    <= 1'b0;
            mode_q  <= 1'b0;
            ocm_q   <= 3'd0;
            pe_q    <= 1'b0;
            pol_q   <= 1'b0;
            edge_q  <= 2'd0;
            icpsc_q <= 2'd0;
            icf_q   <= 4'd0;
        end else if (cfg_we) begin
            en_q    <= wdata[0];
            mode_q  <= wdata[1];
            ocm_q   <= wdata[4:2];
            pe_q    <= wdata[5];
            pol_q   <= wdata[6];
            edge_q  <= wdata[9:8];
            icpsc_q <= wdata[11:10];
            icf_q   <= wdata[15:12];
        end
    end

    assign cap_mode = mode_q;
    assign cap_en   = mode_q & en_q;

    // ------------------------------------------------------------------
    // Capture input path
    // ------------------------------------------------------------------
    gtm_capin u_capin (
        .clk      (clk),
        .rst_n    (rst_n),
        .pin_i    (cap_pin),
        .enable   (cap_en),
        .icf      (icf_q),
        .edge_sel (edge_q),
        .icpsc    (icpsc_q),
        .cap_req  (hw_cap)
    );

    // A capture happens in capture mode on a hardware request or on a
    // software capture (EGR.CCnG). Both in one cycle are one capture.
    assign capture = cap_mode & (hw_cap | ccg);

    // ------------------------------------------------------------------
    // Compare
    // ------------------------------------------------------------------
    assign match = ~cap_mode & tick & (cnt == cmp_act);
    assign lt    = (cnt < cmp_act);

    // Flag direction qualification in center-aligned modes
    assign flag_dir_ok = (cms == 2'b00) | (cms == 2'b11) |
                         ((cms == 2'b01) &  dir) |
                         ((cms == 2'b10) & ~dir);

    assign cmp_flag = ~cap_mode & ((match & flag_dir_ok) | ccg);

    // ------------------------------------------------------------------
    // Flags
    // ------------------------------------------------------------------
    assign ccf_set    = capture | cmp_flag;
    assign ccf_rd_clr = cap_mode & ccr_re;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ccf <= 1'b0;
        else if (ccf_set)
            ccf <= 1'b1;
        else if (ccf_clr | ccf_rd_clr)
            ccf <= 1'b0;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ocf <= 1'b0;
        else if (capture & ccf)
            ocf <= 1'b1;
        else if (ocf_clr)
            ocf <= 1'b0;
    end

    // ------------------------------------------------------------------
    // CCR register and active compare value
    // ------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ccr <= 32'd0;
        else if (capture)
            ccr <= cnt;
        else if (ccr_we & ~cap_mode)
            ccr <= wdata;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            cmp_act <= 32'd0;
        else if (ccr_we & ~cap_mode & ~pe_q)
            cmp_act <= wdata;
        else if (uev_load)
            cmp_act <= ccr;
    end

    // ------------------------------------------------------------------
    // Output reference
    // ------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            oref <= 1'b0;
        end else if (cap_mode) begin
            oref <= 1'b0;
        end else begin
            case (ocm_q)
                OCM_FROZEN: begin
                  // TODO: missing logic
                end
                OCM_SET:    if (match) oref <= 1'b1;
                OCM_CLEAR:  if (match) oref <= 1'b0;
                OCM_TOGGLE: if (match) oref <= ~oref;
                OCM_FLO:    oref <= 1'b0;
                OCM_FHI:    oref <= 1'b1;
                OCM_PWMA:   oref <= lt;
                default:    oref <= ~lt;        // PWM B
            endcase
        end
    end

    assign pwm = ~mode_q & en_q & (oref ^ pol_q);

endmodule


// ============================================================================
// gtm_timebase : prescaler, counter, direction and update event logic.
// ============================================================================
module gtm_timebase (
    input  wire        clk,
    input  wire        rst_n,
    // control
    input  wire        cen,         // counter enable
    input  wire        udis,        // update disable
    input  wire        urs,         // update request source
    input  wire        arpe,        // auto-reload preload enable
    input  wire [1:0]  cms,         // center-aligned mode select
    // register writes
    input  wire        dir_we,      // write DIR (only in edge-aligned mode)
    input  wire        dir_wd,
    input  wire        cnt_we,
    input  wire        psc_we,
    input  wire        arr_we,
    input  wire [31:0] wdata,
    // reinitialization requests
    input  wire        ug_sw,       // EGR.UG
    input  wire        ug_hw,       // channel 0 capture with CAPRST
    // outputs
    output reg  [31:0] cnt,
    output reg         dir,
    output reg  [15:0] psc,
    output reg  [31:0] arr,
    output wire        tick,
    output wire        wrap,
    output wire        uev_load,
    output wire        uif_set
);

    reg  [15:0] psc_act;    // active prescaler value
    reg  [15:0] pcnt;       // prescaler counter
    reg  [31:0] arr_act;    // active auto-reload value

    wire        center;
    wire        ug;
    wire        at_top;
    wire        at_zero;
    wire        ovf_up;
    wire        unf_down;
    wire        peak;
    wire        valley;
    wire [31:0] arr_act_nxt;

    assign center  = (cms != 2'b00);
    assign ug      = ug_sw | ug_hw;
    assign tick    = cen & (pcnt == psc_act);

    assign at_top  = (cnt >= arr_act);
    assign at_zero = (cnt == 32'd0);

    // Wrap events (only on ticks)
    assign ovf_up   = tick & ~center & ~dir & at_top;
    assign unf_down = tick & ~center &  dir & at_zero;
    assign peak     = tick &  center & ~dir & at_top;
    assign valley   = tick &  center &  dir & at_zero;
    assign wrap     = ovf_up | unf_down | peak | valley;

    // Update events
    assign uev_load = ~udis & (wrap | ug);
    assign uif_set  = ~udis & (wrap | (ug & ~urs));

    // Value of the active auto-reload after this edge
    assign arr_act_nxt = (arr_we & ~arpe) ? wdata :
                         uev_load         ? arr   : arr_act;

    // ------------------------------------------------------------------
    // Prescaler counter
    // ------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pcnt <= 16'd0;
        end else if (ug) begin
            pcnt <= 16'd0;
        end else if (cen) begin
            if (pcnt == psc_act)
                pcnt <= 16'd0;
            else
                pcnt <= pcnt + 16'd1;
        end
    end

    // ------------------------------------------------------------------
    // Prescaler and auto-reload: preload and active registers
    // ------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            psc     <= 16'd0;
            psc_act <= 16'd0;
        end else begin
            if (psc_we)
                psc <= wdata[15:0];
            if (uev_load)
                psc_act <= psc;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            arr     <= 32'hFFFF_FFFF;
            arr_act <= 32'hFFFF_FFFF;
        end else begin
            if (arr_we)
                arr <= wdata;
            arr_act <= arr_act_nxt;
        end
    end

    // ------------------------------------------------------------------
    // Counter
    // ------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cnt <= 32'd0;
        end else if (ug) begin
            if (~center & dir)
                cnt <= arr_act_nxt;
            else
                cnt <= 32'd0;
        end else if (cnt_we) begin
            cnt <= wdata;
        end else if (tick) begin
            if (~center) begin
                if (~dir) begin
                    // up-counting
                    if (at_top)
                        cnt <= 32'd0;
                    else
                        cnt <= cnt + 32'd1;
                end else begin
                    // down-counting
                    if (at_zero)
                        cnt <= arr_act_nxt;
                    else
                        cnt <= cnt - 32'd1;
                end
            end else begin
                if (~dir) begin
                    // center-aligned, counting up
                    if (at_top) begin
                        if (at_zero)
                            cnt <= 32'd0;
                        else
                            cnt <= cnt - 32'd1;
                    end else begin
                        cnt <= cnt + 32'd1;
                    end
                end else begin
                    // center-aligned, counting down
                    if (at_zero)
                        cnt <= 32'd1;
                    else
                        cnt <= cnt - 32'd1;
                end
            end
        end
    end

    // ------------------------------------------------------------------
    // Direction
    // ------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            dir <= 1'b0;
        end else if (dir_we) begin
            dir <= dir_wd;
        end else if (center) begin
            if (ug)
                dir <= 1'b0;
            else if (peak)
                dir <= 1'b1;
            else if (valley)
                dir <= 1'b0;
        end
    end

endmodule


// ============================================================================
// gen_timer : top level. APB3 slave, control and status registers, interrupt.
//
// Register map (byte offsets, decoded from PADDR[11:2]):
//   0x000 CTRL    0x004 IER     0x008 SR      0x00C EGR
//   0x010 CNT     0x014 PSC     0x018 ARR
//   0x020 CH0CR   0x024 CH1CR   0x028 CH2CR   0x02C CH3CR
//   0x030 CCR0    0x034 CCR1    0x038 CCR2    0x03C CCR3
//   0x0FC ID
// ============================================================================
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
    output reg         IRQ
);

    // ------------------------------------------------------------------
    // Address map (word index = PADDR[11:2])
    // ------------------------------------------------------------------
    localparam [9:0] W_CTRL  = 10'd0;
    localparam [9:0] W_IER   = 10'd1;
    localparam [9:0] W_SR    = 10'd2;
    localparam [9:0] W_EGR   = 10'd3;
    localparam [9:0] W_CNT   = 10'd4;
    localparam [9:0] W_PSC   = 10'd5;
    localparam [9:0] W_ARR   = 10'd6;
    localparam [9:0] W_CH0CR = 10'd8;
    localparam [9:0] W_CH1CR = 10'd9;
    localparam [9:0] W_CH2CR = 10'd10;
    localparam [9:0] W_CH3CR = 10'd11;
    localparam [9:0] W_CCR0  = 10'd12;
    localparam [9:0] W_CCR1  = 10'd13;
    localparam [9:0] W_CCR2  = 10'd14;
    localparam [9:0] W_CCR3  = 10'd15;
    localparam [9:0] W_ID    = 10'd63;

    localparam [31:0] ID_VALUE = 32'h4754_0101;

    // ------------------------------------------------------------------
    // APB decode
    // ------------------------------------------------------------------
    wire [9:0] word;
    wire       apb_wr;
    wire       apb_rd;

    assign word   = PADDR[11:2];

    // PADDR[31:12] and PADDR[1:0] are not decoded.
    wire   unused_paddr_bits = |{PADDR[31:12], PADDR[1:0]};

    assign apb_wr = PSEL & PENABLE &  PWRITE;
    assign apb_rd = PSEL & PENABLE & ~PWRITE;
    assign PREADY = 1'b1;

    wire wr_ctrl = apb_wr & (word == W_CTRL);
    wire wr_ier  = apb_wr & (word == W_IER);
    wire wr_sr   = apb_wr & (word == W_SR);
    wire wr_egr  = apb_wr & (word == W_EGR);
    wire wr_cnt  = apb_wr & (word == W_CNT);
    wire wr_psc  = apb_wr & (word == W_PSC);
    wire wr_arr  = apb_wr & (word == W_ARR);

    wire [3:0] wr_chcr;
    wire [3:0] wr_ccr;
    wire [3:0] rd_ccr;

    assign wr_chcr[0] = apb_wr & (word == W_CH0CR);
    assign wr_chcr[1] = apb_wr & (word == W_CH1CR);
    assign wr_chcr[2] = apb_wr & (word == W_CH2CR);
    assign wr_chcr[3] = apb_wr & (word == W_CH3CR);

    assign wr_ccr[0]  = apb_wr & (word == W_CCR0);
    assign wr_ccr[1]  = apb_wr & (word == W_CCR1);
    assign wr_ccr[2]  = apb_wr & (word == W_CCR2);
    assign wr_ccr[3]  = apb_wr & (word == W_CCR3);

    assign rd_ccr[0]  = apb_rd & (word == W_CCR0);
    assign rd_ccr[1]  = apb_rd & (word == W_CCR1);
    assign rd_ccr[2]  = apb_rd & (word == W_CCR2);
    assign rd_ccr[3]  = apb_rd & (word == W_CCR3);

    // ------------------------------------------------------------------
    // CTRL
    // ------------------------------------------------------------------
    reg        cen;
    reg        udis;
    reg        urs;
    reg        opm;
    reg  [1:0] cms;
    reg        arpe;
    reg        caprst;

    wire       tb_dir;
    wire       tb_wrap;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            cen    <= 1'b0;
            udis   <= 1'b0;
            urs    <= 1'b0;
            opm    <= 1'b0;
            cms    <= 2'b00;
            arpe   <= 1'b0;
            caprst <= 1'b0;
        end else if (wr_ctrl) begin
            cen    <= PWDATA[0];
            udis   <= PWDATA[1];
            urs    <= PWDATA[2];
            opm    <= PWDATA[3];
            cms    <= PWDATA[6:5];
            arpe   <= PWDATA[7];
            caprst <= PWDATA[8];
        end else if (tb_wrap & opm) begin
            // one-pulse mode: stop at the wrap event
            cen    <= 1'b0;
        end
    end

    // ------------------------------------------------------------------
    // IER
    // ------------------------------------------------------------------
    reg [8:0] ier;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            ier <= 9'd0;
        else if (wr_ier)
            ier <= PWDATA[8:0];
    end

    // ------------------------------------------------------------------
    // EGR (write-only pulses)
    // ------------------------------------------------------------------
    wire       ug_sw = wr_egr & PWDATA[8];
    wire [3:0] ccg   = {4{wr_egr}} & PWDATA[3:0];

    // ------------------------------------------------------------------
    // SR write-1-to-clear strobes
    // ------------------------------------------------------------------
    wire [3:0] ccf_clr = {4{wr_sr}} & PWDATA[3:0];
    wire [3:0] ocf_clr = {4{wr_sr}} & PWDATA[7:4];
    wire       uif_clr = wr_sr & PWDATA[8];

    // ------------------------------------------------------------------
    // Time base
    // ------------------------------------------------------------------
    wire [31:0] cnt;
    wire [15:0] psc;
    wire [31:0] arr;
    wire        tick;
    wire        uev_load;
    wire        uif_set;
    wire [3:0]  capture;

    gtm_timebase u_tb (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .cen      (cen),
        .udis     (udis),
        .urs      (urs),
        .arpe     (arpe),
        .cms      (cms),
        .dir_we   (wr_ctrl & (cms == 2'b00)),
        .dir_wd   (PWDATA[4]),
        .cnt_we   (wr_cnt),
        .psc_we   (wr_psc),
        .arr_we   (wr_arr),
        .wdata    (PWDATA),
        .ug_sw    (ug_sw),
        .ug_hw    (caprst & capture[0]),
        .cnt      (cnt),
        .dir      (tb_dir),
        .psc      (psc),
        .arr      (arr),
        .tick     (tick),
        .wrap     (tb_wrap),
        .uev_load (uev_load),
        .uif_set  (uif_set)
    );

    // ------------------------------------------------------------------
    // Channels
    // ------------------------------------------------------------------
    wire [15:0] cfg0, cfg1, cfg2, cfg3;
    wire [31:0] ccr0, ccr1, ccr2, ccr3;
    wire [3:0]  ccf;
    wire [3:0]  ocf;

    gtm_channel u_ch0 (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .cap_pin  (cap_i[0]),
        .cnt      (cnt),
        .tick     (tick),
        .dir      (tb_dir),
        .cms      (cms),
        .uev_load (uev_load),
        .cfg_we   (wr_chcr[0]),
        .ccr_we   (wr_ccr[0]),
        .ccr_re   (rd_ccr[0]),
        .wdata    (PWDATA),
        .ccg      (ccg[0]),
        .ccf_clr  (ccf_clr[0]),
        .ocf_clr  (ocf_clr[0]),
        .cfg      (cfg0),
        .ccr      (ccr0),
        .ccf      (ccf[0]),
        .ocf      (ocf[0]),
        .capture  (capture[0]),
        .pwm      (pwm_o[0])
    );

    gtm_channel u_ch1 (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .cap_pin  (cap_i[1]),
        .cnt      (cnt),
        .tick     (tick),
        .dir      (tb_dir),
        .cms      (cms),
        .uev_load (uev_load),
        .cfg_we   (wr_chcr[1]),
        .ccr_we   (wr_ccr[1]),
        .ccr_re   (rd_ccr[1]),
        .wdata    (PWDATA),
        .ccg      (ccg[1]),
        .ccf_clr  (ccf_clr[1]),
        .ocf_clr  (ocf_clr[1]),
        .cfg      (cfg1),
        .ccr      (ccr1),
        .ccf      (ccf[1]),
        .ocf      (ocf[1]),
        .capture  (capture[1]),
        .pwm      (pwm_o[1])
    );

    gtm_channel u_ch2 (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .cap_pin  (cap_i[2]),
        .cnt      (cnt),
        .tick     (tick),
        .dir      (tb_dir),
        .cms      (cms),
        .uev_load (uev_load),
        .cfg_we   (wr_chcr[2]),
        .ccr_we   (wr_ccr[2]),
        .ccr_re   (rd_ccr[2]),
        .wdata    (PWDATA),
        .ccg      (ccg[2]),
        .ccf_clr  (ccf_clr[2]),
        .ocf_clr  (ocf_clr[2]),
        .cfg      (cfg2),
        .ccr      (ccr2),
        .ccf      (ccf[2]),
        .ocf      (ocf[2]),
        .capture  (capture[2]),
        .pwm      (pwm_o[2])
    );

    gtm_channel u_ch3 (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .cap_pin  (cap_i[3]),
        .cnt      (cnt),
        .tick     (tick),
        .dir      (tb_dir),
        .cms      (cms),
        .uev_load (uev_load),
        .cfg_we   (wr_chcr[3]),
        .ccr_we   (wr_ccr[3]),
        .ccr_re   (rd_ccr[3]),
        .wdata    (PWDATA),
        .ccg      (ccg[3]),
        .ccf_clr  (ccf_clr[3]),
        .ocf_clr  (ocf_clr[3]),
        .cfg      (cfg3),
        .ccr      (ccr3),
        .ccf      (ccf[3]),
        .ocf      (ocf[3]),
        .capture  (capture[3]),
        .pwm      (pwm_o[3])
    );

    // ------------------------------------------------------------------
    // Update interrupt flag (UIF)
    // ------------------------------------------------------------------
    reg uif;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            uif <= 1'b0;
        else if (uif_set)
            uif <= 1'b1;
        else if (uif_clr)
            uif <= 1'b0;
    end

    // ------------------------------------------------------------------
    // Status register view and interrupt output
    // ------------------------------------------------------------------
    wire [8:0] sr = {uif, ocf, ccf};

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            IRQ <= 1'b0;
        else
            IRQ <= |(sr & ier);
    end

    // ------------------------------------------------------------------
    // Read data (combinational, follows PADDR in every cycle)
    // ------------------------------------------------------------------
    always @(*) begin
        case (word)
            W_CTRL:  PRDATA = {23'd0, caprst, arpe, cms, tb_dir, opm, urs, udis, cen};
            W_IER:   PRDATA = {23'd0, ier};
            W_SR:    PRDATA = {23'd0, sr};
            W_EGR:   PRDATA = 32'd0;
            W_CNT:   PRDATA = cnt;
            W_PSC:   PRDATA = {16'd0, psc};
            W_ARR:   PRDATA = arr;
            W_CH0CR: PRDATA = {16'd0, cfg0};
            W_CH1CR: PRDATA = {16'd0, cfg1};
            W_CH2CR: PRDATA = {16'd0, cfg2};
            W_CH3CR: PRDATA = {16'd0, cfg3};
            W_CCR0:  PRDATA = ccr0;
            W_CCR1:  PRDATA = ccr1;
            W_CCR2:  PRDATA = ccr2;
            W_CCR3:  PRDATA = ccr3;
            W_ID:    PRDATA = ID_VALUE;
            default: PRDATA = 32'd0;
        endcase
    end

endmodule
