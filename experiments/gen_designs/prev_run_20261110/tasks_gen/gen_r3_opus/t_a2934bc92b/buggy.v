// ============================================================================
// gen_r3_opus.v
//
// gen_timer: general-purpose 32-bit timer/counter with an APB3 slave port.
//
//   * 32-bit counter, 16-bit prescaler (preloaded, applied at update events)
//   * up, down and two center-aligned counting modes
//   * 8-bit repetition counter (update event every RCR + 1 wraps)
//   * auto-reload and compare preload (shadow) registers
//   * software update, capture/compare and trigger event generation
//   * one-pulse mode
//   * slave mode controller (reset, gated and trigger modes) driven by a
//     capture input
//   * four capture/compare channels:
//       - capture: two-flop synchronizer, programmable digital filter,
//         edge select, capture prescaler, overcapture detection
//       - compare: frozen / set / clear / toggle on match, forced levels,
//         two PWM modes, output polarity and enable
//   * write-1-to-clear flags, interrupt enables, registered IRQ
//
// Modules in this file:
//   gen_timer     top level: APB register file, flags, interrupt, slave mode
//   gtm_timebase  prescaler, counter, direction, repetition counter, update
//                 event generation and auto-reload shadow
//   gtm_channel   one capture/compare channel (instantiated four times)
//   gtm_sync2     two-flop input synchronizer
//   gtm_filter    capture input digital filter
// ============================================================================

module gen_timer (
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    input  wire [31:0] PADDR,
    input  wire [31:0] PWDATA,
    output reg  [31:0] PRDATA,
    output wire        PREADY,
    input  wire [3:0]  cap_i,
    output wire [3:0]  pwm_o,
    output reg         IRQ
);

    // ------------------------------------------------------------------
    // Register map: word index = PADDR[11:2]
    // ------------------------------------------------------------------
    localparam [9:0] A_CTRL = 10'd0;    // 0x00 control
    localparam [9:0] A_SMCR = 10'd1;    // 0x04 slave mode control
    localparam [9:0] A_IER  = 10'd2;    // 0x08 interrupt enable
    localparam [9:0] A_SR   = 10'd3;    // 0x0C status flags (W1C)
    localparam [9:0] A_EGR  = 10'd4;    // 0x10 event generation (WO)
    localparam [9:0] A_CCMR = 10'd5;    // 0x14 channel mode
    localparam [9:0] A_CCER = 10'd6;    // 0x18 channel enable / polarity
    localparam [9:0] A_CNT  = 10'd7;    // 0x1C counter
    localparam [9:0] A_PSC  = 10'd8;    // 0x20 prescaler (preload)
    localparam [9:0] A_ARR  = 10'd9;    // 0x24 auto-reload (preload)
    localparam [9:0] A_RCR  = 10'd10;   // 0x28 repetition count
    localparam [9:0] A_CCR0 = 10'd11;   // 0x2C capture/compare 0
    localparam [9:0] A_CCR1 = 10'd12;   // 0x30 capture/compare 1
    localparam [9:0] A_CCR2 = 10'd13;   // 0x34 capture/compare 2
    localparam [9:0] A_CCR3 = 10'd14;   // 0x38 capture/compare 3
    localparam [9:0] A_STAT = 10'd15;   // 0x3C live status (RO)

    // Slave mode selection (SMCR.SMS)
    localparam [1:0] SMS_OFF   = 2'b00;
    localparam [1:0] SMS_RESET = 2'b01;
    localparam [1:0] SMS_GATED = 2'b10;
    localparam [1:0] SMS_TRIG  = 2'b11;

    // ------------------------------------------------------------------
    // APB decode
    // ------------------------------------------------------------------
    wire [9:0] word  = PADDR[11:2];
    wire       wr_en = PSEL & PENABLE &  PWRITE;
    wire       rd_en = PSEL & PENABLE & ~PWRITE;

    // Address bits outside the decoded window are ignored.
    wire unused_addr = |{PADDR[31:12], PADDR[1:0]};

    wire wr_ctrl = wr_en & (word == A_CTRL);
    wire wr_smcr = wr_en & (word == A_SMCR);
    wire wr_ier  = wr_en & (word == A_IER);
    wire wr_sr   = wr_en & (word == A_SR);
    wire wr_egr  = wr_en & (word == A_EGR);
    wire wr_ccmr = wr_en & (word == A_CCMR);
    wire wr_ccer = wr_en & (word == A_CCER);
    wire wr_cnt  = wr_en & (word == A_CNT);
    wire wr_psc  = wr_en & (word == A_PSC);
    wire wr_arr  = wr_en & (word == A_ARR);
    wire wr_rcr  = wr_en & (word == A_RCR);

    wire [3:0] wr_ccr;
    assign wr_ccr[0] = wr_en & (word == A_CCR0);
    assign wr_ccr[1] = wr_en & (word == A_CCR1);
    assign wr_ccr[2] = wr_en & (word == A_CCR2);
    assign wr_ccr[3] = wr_en & (word == A_CCR3);

    wire [3:0] rd_ccr;
    assign rd_ccr[0] = rd_en & (word == A_CCR0);
    assign rd_ccr[1] = rd_en & (word == A_CCR1);
    assign rd_ccr[2] = rd_en & (word == A_CCR2);
    assign rd_ccr[3] = rd_en & (word == A_CCR3);

    assign PREADY = 1'b1;

    // ------------------------------------------------------------------
    // Configuration registers
    // ------------------------------------------------------------------
    reg         cen;        // CTRL[0] counter enable
    reg         udis;       // CTRL[1] update disable
    reg         urs;        // CTRL[2] update request source
    reg         opm;        // CTRL[3] one-pulse mode
    reg  [1:0]  mode;       // CTRL[5:4] counting mode
    reg         arpe;       // CTRL[6] auto-reload preload enable
    reg  [1:0]  sms;        // SMCR[1:0] slave mode
    reg  [1:0]  ts;         // SMCR[5:4] trigger source channel
    reg  [9:0]  ier;        // interrupt enables
    reg  [31:0] ccmr;       // channel mode, one byte per channel
    reg  [15:0] ccer;       // channel enable/polarity, one nibble per channel
    reg  [15:0] psc;        // prescaler preload
    reg  [31:0] arr;        // auto-reload preload
    reg  [7:0]  rcr;        // repetition count

    // Status flags held in the top level
    reg         uif;        // SR[8] update
    reg         tif;        // SR[9] trigger

    // ------------------------------------------------------------------
    // Event generation (EGR is write-only; each bit is a one-cycle event)
    // ------------------------------------------------------------------
    wire       ug  = wr_egr & PWDATA[8];
    wire       tg  = wr_egr & PWDATA[9];
    wire [3:0] ccg = {4{wr_egr}} & PWDATA[3:0];

    // ------------------------------------------------------------------
    // Per-channel signals
    // ------------------------------------------------------------------
    wire [3:0]  ch_fin;     // filtered input level
    wire [3:0]  ch_evt;     // selected input edge seen in this cycle
    wire [3:0]  ch_ocref;   // output reference
    wire [3:0]  ch_ccif;
    wire [3:0]  ch_ccof;
    wire [31:0] ccr0, ccr1, ccr2, ccr3;
    wire [3:0]  ch_ccp = {ccer[13], ccer[9], ccer[5], ccer[1]};

    // ------------------------------------------------------------------
    // Slave mode controller
    // ------------------------------------------------------------------
    // Trigger: selected edge on the input of channel TS, or software TG.
    wire trg     = ch_evt[ts] | tg;
    // Gated mode: count only while the trigger input is at its active level.
    wire gate_lv = ch_fin[ts] ^ ch_ccp[ts];
    wire gate    = (sms != SMS_GATED) | gate_lv;
    // Counter re-initialization: software UG, or a trigger in reset mode.
    wire reinit  = ug | ((sms == SMS_RESET) & trg);

    // ------------------------------------------------------------------
    // Time base
    // ------------------------------------------------------------------
    wire [31:0] cnt;
    wire        dir;
    wire        step_q;
    wire        uev;
    wire        uev_cnt;

    gtm_timebase u_tb (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .cen       (cen),
        .udis      (udis),
        .mode      (mode),
        .arpe      (arpe),
        .psc_pre   (psc),
        .arr_pre   (arr),
        .rcr       (rcr),
        .gate      (gate),
        .reinit    (reinit),
        .cnt_wr    (wr_cnt),
        .cnt_wdata (PWDATA),
        .cnt       (cnt),
        .dir       (dir),
        .step_q    (step_q),
        .uev       (uev),
        .uev_cnt   (uev_cnt)
    );

    // ------------------------------------------------------------------
    // CTRL: written by software; CEN is also set by a trigger in trigger
    // mode and cleared by an update event in one-pulse mode. Priority for
    // CEN: one-pulse clear, then trigger set, then the APB write.
    // ------------------------------------------------------------------
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            cen  <= 1'b0;
            udis <= 1'b0;
            urs  <= 1'b0;
            opm  <= 1'b0;
            mode <= 2'b00;
            arpe <= 1'b0;
        end else begin
            if (wr_ctrl) begin
                cen  <= PWDATA[0];
                udis <= PWDATA[1];
                urs  <= PWDATA[2];
                opm  <= PWDATA[3];
                mode <= PWDATA[5:4];
                arpe <= PWDATA[6];
            end
            if ((sms == SMS_TRIG) & trg)
                cen <= 1'b1;
            if (opm & uev)
                cen <= 1'b0;
        end
    end

    // ------------------------------------------------------------------
    // Plain read/write registers
    // ------------------------------------------------------------------
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            sms  <= 2'b00;
            ts   <= 2'b00;
            ier  <= 10'h000;
            ccmr <= 32'h0000_0000;
            ccer <= 16'h0000;
            psc  <= 16'h0000;
            arr  <= 32'hFFFF_FFFF;
            rcr  <= 8'h00;
        end else begin
            if (wr_smcr) begin
                sms <= PWDATA[1:0];
                ts  <= PWDATA[5:4];
            end
            if (wr_ier)
                ier <= PWDATA[9:0];
            if (wr_ccmr)
                ccmr <= PWDATA;
            if (wr_ccer)
                ccer <= PWDATA[15:0] & 16'h7777;
            if (wr_psc)
                psc <= PWDATA[15:0];
            if (wr_arr)
                arr <= PWDATA;
            if (wr_rcr)
                rcr <= PWDATA[7:0];
        end
    end

    // ------------------------------------------------------------------
    // Update and trigger flags. A hardware set wins over a W1C clear.
    // ------------------------------------------------------------------
    wire uif_set = uev_cnt | (reinit & ~udis & ~urs);
    wire tif_set = trg & (sms != SMS_OFF);

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            uif <= 1'b0;
            tif <= 1'b0;
        end else begin
            if (uif_set)
                uif <= 1'b1;
            else if (wr_sr & PWDATA[8])
                uif <= 1'b0;

            if (tif_set)
                tif <= 1'b1;
            else if (wr_sr & PWDATA[9])
                tif <= 1'b0;
        end
    end

    // ------------------------------------------------------------------
    // Capture/compare channels
    // ------------------------------------------------------------------
    gtm_channel u_ch0 (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .cap_in (cap_i[0]),
        .cfg    (ccmr[7:0]),
        .cce    (ccer[0]),
        .ccp    (ccer[1]),
        .ccnp   (ccer[2]),
        .cnt    (cnt),
        .step_q (step_q),
        .uev    (uev),
        .ccr_wr (wr_ccr[0]),
        .ccr_rd (rd_ccr[0]),
        .wdata  (PWDATA),
        .ccg    (ccg[0]),
        .clr_if (wr_sr & PWDATA[0]),
        .clr_of (wr_sr & PWDATA[4]),
        .ccr    (ccr0),
        .ccif   (ch_ccif[0]),
        .ccof   (ch_ccof[0]),
        .ocref  (ch_ocref[0]),
        .fin    (ch_fin[0]),
        .evt    (ch_evt[0]),
        .pwm    (pwm_o[0])
    );

    gtm_channel u_ch1 (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .cap_in (cap_i[1]),
        .cfg    (ccmr[15:8]),
        .cce    (ccer[4]),
        .ccp    (ccer[5]),
        .ccnp   (ccer[6]),
        .cnt    (cnt),
        .step_q (step_q),
        .uev    (uev),
        .ccr_wr (wr_ccr[1]),
        .ccr_rd (rd_ccr[1]),
        .wdata  (PWDATA),
        .ccg    (ccg[1]),
        .clr_if (wr_sr & PWDATA[1]),
        .clr_of (wr_sr & PWDATA[5]),
        .ccr    (ccr1),
        .ccif   (ch_ccif[1]),
        .ccof   (ch_ccof[1]),
        .ocref  (ch_ocref[1]),
        .fin    (ch_fin[1]),
        .evt    (ch_evt[1]),
        .pwm    (pwm_o[1])
    );

    gtm_channel u_ch2 (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .cap_in (cap_i[2]),
        .cfg    (ccmr[23:16]),
        .cce    (ccer[8]),
        .ccp    (ccer[9]),
        .ccnp   (ccer[10]),
        .cnt    (cnt),
        .step_q (step_q),
        .uev    (uev),
        .ccr_wr (wr_ccr[2]),
        .ccr_rd (rd_ccr[2]),
        .wdata  (PWDATA),
        .ccg    (ccg[2]),
        .clr_if (wr_sr & PWDATA[2]),
        .clr_of (wr_sr & PWDATA[6]),
        .ccr    (ccr2),
        .ccif   (ch_ccif[2]),
        .ccof   (ch_ccof[2]),
        .ocref  (ch_ocref[2]),
        .fin    (ch_fin[2]),
        .evt    (ch_evt[2]),
        .pwm    (pwm_o[2])
    );

    gtm_channel u_ch3 (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .cap_in (cap_i[3]),
        .cfg    (ccmr[31:24]),
        .cce    (ccer[12]),
        .ccp    (ccer[13]),
        .ccnp   (ccer[14]),
        .cnt    (cnt),
        .step_q (step_q),
        .uev    (uev),
        .ccr_wr (wr_ccr[3]),
        .ccr_rd (rd_ccr[3]),
        .wdata  (PWDATA),
        .ccg    (ccg[3]),
        .clr_if (wr_sr & PWDATA[3]),
        .clr_of (wr_sr & PWDATA[7]),
        .ccr    (ccr3),
        .ccif   (ch_ccif[3]),
        .ccof   (ch_ccof[3]),
        .ocref  (ch_ocref[3]),
        .fin    (ch_fin[3]),
        .evt    (ch_evt[3]),
        .pwm    (pwm_o[3])
    );

    // ------------------------------------------------------------------
    // Interrupt: registered OR of the enabled flags
    // ------------------------------------------------------------------
    wire [9:0] flags = {tif, uif, ch_ccof, ch_ccif};

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            IRQ <= 1'b0;
        else
            IRQ <= |(flags & ier);
    end

    // ------------------------------------------------------------------
    // Read data: combinational, driven only while PSEL = 1 and PWRITE = 0
    // ------------------------------------------------------------------
    always @(*) begin
        PRDATA = 32'h0000_0000;
        if (PSEL & ~PWRITE) begin
            case (word)
                A_CTRL:  PRDATA = {25'd0, arpe, mode, opm, urs, udis, cen};
                A_SMCR:  PRDATA = {26'd0, ts, 2'b00, sms};
                A_IER:   PRDATA = {22'd0, ier};
                A_SR:    PRDATA = {22'd0, flags};
                A_EGR:   PRDATA = 32'h0000_0000;
                A_CCMR:  PRDATA = ccmr;
                A_CCER:  PRDATA = {16'd0, ccer};
                A_CNT:   PRDATA = cnt;
                A_PSC:   PRDATA = {16'd0, psc};
                A_ARR: begin
                  // TODO: missing logic
                end
                A_RCR:   PRDATA = {24'd0, rcr};
                A_CCR0:  PRDATA = ccr0;
                A_CCR1:  PRDATA = ccr1;
                A_CCR2:  PRDATA = ccr2;
                A_CCR3:  PRDATA = ccr3;
                A_STAT:  PRDATA = {23'd0, dir, ch_ocref, ch_fin};
                default: PRDATA = 32'h0000_0000;
            endcase
        end
    end

endmodule


// ============================================================================
// gtm_timebase: prescaler, counter, direction, repetition counter, update
// event generation, prescaler and auto-reload shadows.
//
// All event outputs (uev, uev_cnt) are combinational and describe what the
// next rising clock edge does; all state changes on that edge.
// ============================================================================
module gtm_timebase (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        cen,        // counter enable
    input  wire        udis,       // update disable
    input  wire [1:0]  mode,       // 00 up, 01 down, 10/11 center-aligned
    input  wire        arpe,       // auto-reload preload enable
    input  wire [15:0] psc_pre,    // PSC register
    input  wire [31:0] arr_pre,    // ARR register
    input  wire [7:0]  rcr,        // RCR register
    input  wire        gate,       // 1: counting clock allowed (slave gate)
    input  wire        reinit,     // re-initialize counter at this edge
    input  wire        cnt_wr,     // APB write to CNT at this edge
    input  wire [31:0] cnt_wdata,
    output reg  [31:0] cnt,
    output reg         dir,        // 0 up, 1 down
    output reg         step_q,     // the previous edge was a count step
    output wire        uev,        // update event at this edge
    output wire        uev_cnt     // update event caused by a counter wrap
);

    reg  [15:0] psc_cnt;    // prescaler counter
    reg  [15:0] psc_act;    // active prescaler value
    reg  [31:0] arr_sh;     // auto-reload shadow
    reg  [7:0]  rep;        // repetition down-counter

    wire [31:0] arr_act  = arpe ? arr_sh : arr_pre;
    wire        center   = mode[1];
    wire        down     = center ? dir : mode[0];
    wire        run      = cen & gate;
    wire        tick     = run & (psc_cnt == psc_act);
    // A count step is a prescaler tick that actually moves the counter.
    wire        step     = tick & (arr_act != 32'd0) & ~reinit & ~cnt_wr;
    wire        at_top   = (cnt == arr_act);
    wire        at_bot   = (cnt == 32'd0);
    wire        ovf      = step & ~down & at_top;
    wire        unf      = step &  down & at_bot;
    // Wraps that are update sources: in mode 11 only the bottom turn counts.
    wire        wrap     = unf | (ovf & (mode != 2'b11));
    wire        rep_zero = (rep == 8'd0);

    assign uev_cnt = wrap & rep_zero & ~udis;
    assign uev     = uev_cnt | (reinit & ~udis);

    // Value loaded into the counter at a down-mode underflow or reload.
    wire [31:0] reload = (~arpe | uev) ? arr_pre : arr_sh;

    // ------------------------------------------------------------------
    // Prescaler
    // ------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            psc_cnt <= 16'd0;
        else if (reinit)
            psc_cnt <= 16'd0;
        else if (run)
            psc_cnt <= tick ? 16'd0 : psc_cnt + 16'd1;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            psc_act <= 16'd0;
        else if (uev)
            psc_act <= psc_pre;
    end

    // ------------------------------------------------------------------
    // Auto-reload shadow: follows ARR while preload is off, otherwise
    // loads only at update events.
    // ------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            arr_sh <= 32'hFFFF_FFFF;
        else if (~arpe | uev)
            arr_sh <= arr_pre;
    end

    // ------------------------------------------------------------------
    // Repetition counter
    // ------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            rep <= 8'd0;
        else if (reinit)
            rep <= rcr;
        else if (wrap)
            rep <= rep_zero ? rcr : rep - 8'd1;
    end

    // ------------------------------------------------------------------
    // Counter. Priority: re-initialization, APB write, count step.
    // ------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            cnt <= 32'd0;
        else if (reinit)
            cnt <= (mode == 2'b01) ? reload : 32'd0;
        else if (cnt_wr)
            cnt <= cnt_wdata;
        else if (step) begin
            if (down) begin
                if (at_bot)
                    cnt <= center ? 32'd1 : reload;
                else
                    cnt <= cnt - 32'd1;
            end else begin
                if (at_top)
                    cnt <= center ? cnt - 32'd1 : 32'd0;
                else
                    cnt <= cnt + 32'd1;
            end
        end
    end

    // ------------------------------------------------------------------
    // Direction. Fixed by the mode in edge-aligned modes; in center-aligned
    // modes it flips at each turn and returns to up at a re-initialization.
    // ------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            dir <= 1'b0;
        else if (!center)
            dir <= mode[0];
        else if (reinit)
            dir <= 1'b0;
        else if (step & (down ? at_bot : at_top))
            dir <= ~dir;
    end

    // ------------------------------------------------------------------
    // Delayed step strobe for the compare logic
    // ------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            step_q <= 1'b0;
        else
            step_q <= step;
    end

endmodule


// ============================================================================
// gtm_channel: one capture/compare channel.
//
// cfg is the channel's CCMR byte. Bit 0 (CCS) selects the mode and decides
// how the other bits are used:
//   compare (CCS = 0): [1] OCPE, [4:2] OCM
//   capture (CCS = 1): [2:1] ICPSC
//   always:            [7:4] ICF (input filter; the input path always runs)
// ============================================================================
module gtm_channel (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        cap_in,     // capture pin (asynchronous)
    input  wire [7:0]  cfg,        // CCMR byte
    input  wire        cce,        // CCER: capture enable / output enable
    input  wire        ccp,        // CCER: polarity / edge
    input  wire        ccnp,       // CCER: both edges
    input  wire [31:0] cnt,        // counter value
    input  wire        step_q,     // previous edge was a count step
    input  wire        uev,        // update event at this edge
    input  wire        ccr_wr,     // APB write to this CCR
    input  wire        ccr_rd,     // APB read access of this CCR
    input  wire [31:0] wdata,
    input  wire        ccg,        // software capture/compare event
    input  wire        clr_if,     // W1C of CCIF
    input  wire        clr_of,     // W1C of CCOF
    output reg  [31:0] ccr,
    output reg         ccif,
    output reg         ccof,
    output reg         ocref,
    output wire        fin,        // filtered input level
    output wire        evt,        // selected edge seen on the filtered input
    output wire        pwm         // pin output
);

    wire       ccs   = cfg[0];
    wire       ocpe  = cfg[1];
    wire [2:0] ocm   = cfg[4:2];
    wire [1:0] icpsc = cfg[2:1];
    wire [3:0] icf   = cfg[7:4];

    // ------------------------------------------------------------------
    // Input path: synchronizer, filter, edge detector
    // ------------------------------------------------------------------
    wire cap_s;

    gtm_sync2 u_sync (
        .clk   (clk),
        .rst_n (rst_n),
        .d     (cap_in),
        .q     (cap_s)
    );

    gtm_filter u_filt (
        .clk   (clk),
        .rst_n (rst_n),
        .d     (cap_s),
        .icf   (icf),
        .q     (fin)
    );

    reg fin_d;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            fin_d <= 1'b0;
        else
            fin_d <= fin;
    end

    wire rise = fin & ~fin_d;
    wire fall = ~fin & fin_d;

    assign evt = ccnp ? (rise | fall) : (ccp ? fall : rise);

    // ------------------------------------------------------------------
    // Capture prescaler: capture on every 1st, 2nd, 4th or 8th edge
    // ------------------------------------------------------------------
    wire       cap_en = ccs & cce;
    reg  [2:0] ecnt;
    reg  [2:0] elim;

    always @(*) begin
        case (icpsc)
            2'b00:   elim = 3'd0;
            2'b01:   elim = 3'd1;
            2'b10:   elim = 3'd3;
            default: elim = 3'd7;
        endcase
    end

    wire hw_cap  = cap_en & evt & (ecnt == elim);
    wire sw_cap  = ccg & ccs;
    wire capture = hw_cap | sw_cap;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ecnt <= 3'd0;
        else if (!cap_en)
            ecnt <= 3'd0;
        else if (evt)
            ecnt <= (ecnt == elim) ? 3'd0 : ecnt + 3'd1;
    end

    // ------------------------------------------------------------------
    // Compare: active value, match strobe, output reference
    // ------------------------------------------------------------------
    reg  [31:0] ccr_sh;
    wire        preload = ~ccs & ocpe;
    wire [31:0] cmp     = preload ? ccr_sh : ccr;
    wire        match   = step_q & ~ccs & (cnt == cmp);
    wire        below   = (cnt < cmp);

    // Capture/compare register: captured value, or software compare value.
    // Software writes are ignored while the channel is in capture mode.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ccr <= 32'd0;
        else if (capture)
            ccr <= cnt;
        else if (ccr_wr & ~ccs)
            ccr <= wdata;
    end

    // Compare shadow: follows CCR unless compare preload is on, in which
    // case it loads only at update events.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ccr_sh <= 32'd0;
        else if (~preload | uev)
            ccr_sh <= ccr;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ocref <= 1'b0;
        else if (ccs)
            ocref <= 1'b0;
        else begin
            case (ocm)
                3'b000:  ocref <= ocref;              // frozen
                3'b001:  if (match) ocref <= 1'b1;    // active on match
                3'b010:  if (match) ocref <= 1'b0;    // inactive on match
                3'b011:  if (match) ocref <= ~ocref;  // toggle on match
                3'b100:  ocref <= 1'b0;               // force inactive
                3'b101:  ocref <= 1'b1;               // force active
                3'b110:  ocref <= below;              // PWM mode 1
                default: ocref <= ~below;             // PWM mode 2
            endcase
        end
    end

    // ------------------------------------------------------------------
    // Flags. A hardware set wins over a clear in the same cycle.
    // ------------------------------------------------------------------
    wire if_set = capture | match | (ccg & ~ccs);
    wire if_clr = clr_if | (ccr_rd & ccs);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ccif <= 1'b0;
        else if (if_set)
            ccif <= 1'b1;
        else if (if_clr)
            ccif <= 1'b0;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ccof <= 1'b0;
        else if (capture & ccif)
            ccof <= 1'b1;
        else if (clr_of)
            ccof <= 1'b0;
    end

    // ------------------------------------------------------------------
    // Pin output
    // ------------------------------------------------------------------
    assign pwm = ~ccs & cce & (ocref ^ ccp);

endmodule


// ============================================================================
// gtm_sync2: two-flop synchronizer, reset to 0
// ============================================================================
module gtm_sync2 (
    input  wire clk,
    input  wire rst_n,
    input  wire d,
    output reg  q
);

    reg meta;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            meta <= 1'b0;
            q    <= 1'b0;
        end else begin
            meta <= d;
            q    <= meta;
        end
    end

endmodule


// ============================================================================
// gtm_filter: digital filter. The output takes a new level once the input
// has differed from it on icf + 1 consecutive clocks; a sample equal to the
// output restarts the count.
// ============================================================================
module gtm_filter (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       d,
    input  wire [3:0] icf,
    output reg        q
);

    reg [3:0] n;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            n <= 4'd0;
            q <= 1'b0;
        end else if (d == q) begin
            n <= 4'd0;
        end else if (n == icf) begin
            q <= d;
            n <= 4'd0;
        end else begin
            n <= n + 4'd1;
        end
    end

endmodule
