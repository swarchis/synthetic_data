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
  // TODO: missing logic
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
