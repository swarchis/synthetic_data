//=============================================================================
// gen_r3_fable.v
//
// gen_timer - general-purpose 32-bit timer with an APB3 slave interface
//
//   * 32-bit up / down / center-aligned counter behind a 16-bit prescaler
//   * prescaler, auto-reload and compare values have preload registers that
//     are transferred to the working (active) registers at the update event
//   * 8-bit repetition counter: an update event every (RCR + 1) counter wraps
//   * 4 capture/compare channels
//       compare : frozen, set / clear / toggle on match, forced level,
//                 PWM mode 1 and 2, programmable polarity, registered pin
//       capture : two-flop synchroniser, consecutive-sample digital filter,
//                 own or paired input, rising / falling / both edges,
//                 /1 /2 /4 /8 event prescaler
//   * software update event and software capture/compare events
//   * trigger from the pin capture of channel 0: counter start and restart
//   * one-pulse mode
//   * sticky write-1-to-clear flags with overcapture detection, interrupt
//     enables and a registered interrupt request
//
// Module list
//   gen_timer_sync    two-flop synchroniser
//   gen_timer_filter  consecutive-sample digital filter
//   gen_timer_capin   capture input conditioning (sync, filter, edge, prescale)
//   gen_timer_base    time base: control register, prescaler, counter, update
//   gen_timer_chan    one capture/compare channel
//   gen_timer_flags   status flags, interrupt enables, interrupt request
//   gen_timer         top level: APB decode, read mux, filter sample divider
//
// Coding rules: one clock, asynchronous active-low reset on every flop,
// non-blocking assignments in clocked blocks, no latches.
//=============================================================================


//-----------------------------------------------------------------------------
// Two-flop synchroniser for an asynchronous pin.
//-----------------------------------------------------------------------------
module gen_timer_sync (
    input  wire clk,
    input  wire rst_n,
    input  wire d,
    output wire q
);

    reg stage1;
    reg stage2;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            stage1 <= 1'b0;
            stage2 <= 1'b0;
        end else begin
            stage1 <= d;
            stage2 <= stage1;
        end
    end

    assign q = stage2;

endmodule


//-----------------------------------------------------------------------------
// Digital filter.
//
// The output only follows the input after the input has been seen different
// from the output on (len + 1) consecutive sample ticks.  A sample that agrees
// with the output restarts the run.
//-----------------------------------------------------------------------------
module gen_timer_filter (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       smp_tick,   // sample enable
    input  wire [3:0] len,        // required run length minus one
    input  wire       d,
    output wire       q
);

    reg       level;
    reg [3:0] run;

    wire differs = (d != level);
    wire accept  = (run >= len);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            level <= 1'b0;
            run   <= 4'd0;
        end else if (smp_tick) begin
            if (!differs) begin
                run <= 4'd0;
            end else if (accept) begin
                level <= d;
                run   <= 4'd0;
            end else begin
                run <= run + 4'd1;
            end
        end
    end

    assign q = level;

endmodule


//-----------------------------------------------------------------------------
// Capture input conditioning for one channel.
//
//   pin -> synchroniser -> filter -+-> level (to PINS and the paired channel)
//                                  |
//           paired channel level --+-> select -> edge detector -> prescaler
//
// The synchroniser, filter and edge detector always run.  The event prescaler
// only counts while the channel is armed (enabled and in capture mode) and is
// cleared whenever it is not.
//-----------------------------------------------------------------------------
module gen_timer_capin (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       pin,
    input  wire       smp_tick,
    input  wire [3:0] icf,        // filter length
    input  wire       xsel,       // 1: detect edges on the paired channel input
    input  wire       level_x,    // filtered level of the paired channel
    input  wire [1:0] edge_sel,   // [0] rising edges, [1] falling edges
    input  wire [1:0] icpsc,      // capture every 1 / 2 / 4 / 8 selected edges
    input  wire       armed,
    output wire       level,      // filtered pin level
    output wire       fire        // capture request, valid before the edge
);

    wire pin_s;
    wire pin_f;

    gen_timer_sync u_sync (
        .clk   (clk),
        .rst_n (rst_n),
        .d     (pin),
        .q     (pin_s)
    );

    gen_timer_filter u_filter (
        .clk      (clk),
        .rst_n    (rst_n),
        .smp_tick (smp_tick),
        .len      (icf),
        .d        (pin_s),
        .q        (pin_f)
    );

    // Edge detector on the selected filtered level.
    wire det_in = xsel ? level_x : pin_f;
    reg  det_prev;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            det_prev <= 1'b0;
        end else begin
            det_prev <= det_in;
        end
    end

    wire rise     = det_in & ~det_prev;
    wire fall     = ~det_in & det_prev;
    wire edge_hit = (rise & edge_sel[0]) | (fall & edge_sel[1]);

    // Event prescaler: modulo-8 edge counter, a capture is taken on the
    // selected edge that finds the low icpsc bits all ones.
    reg [2:0] evcnt;
    reg [2:0] evmask;

    always @(*) begin
        case (icpsc)
            2'd0:    evmask = 3'b000;
            2'd1:    evmask = 3'b001;
            2'd2:    evmask = 3'b011;
            default: evmask = 3'b111;
        endcase
    end

    wire ev_last = ((evcnt & evmask) == evmask);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            evcnt <= 3'd0;
        end else if (!armed) begin
            evcnt <= 3'd0;
        end else if (edge_hit) begin
            evcnt <= evcnt + 3'd1;
        end
    end

    assign level = pin_f;
    assign fire  = armed & edge_hit & ev_last;

endmodule


//-----------------------------------------------------------------------------
// Time base.
//
// Holds the control register, the prescaler (preload, active value, counter),
// the auto-reload register (preload, active value), the repetition counter
// and the 32-bit counter.  Produces the count tick and the update event for
// the channels.
//-----------------------------------------------------------------------------
module gen_timer_base (
    input  wire        clk,
    input  wire        rst_n,
    // register write strobes, taken at the clock edge
    input  wire        wr_ctrl,
    input  wire        wr_cnt,
    input  wire        wr_psc,
    input  wire        wr_arr,
    input  wire        wr_rcr,
    input  wire        sw_upd,     // software update request (EVT.UG)
    input  wire [31:0] wdata,
    // trigger: pin capture of channel 0
    input  wire        trig,
    // register read-back
    output wire [11:0] ctrl_q,
    output wire [31:0] cnt_q,
    output wire [15:0] psc_q,
    output wire [31:0] arr_q,
    output wire [7:0]  rcr_q,
    // to the channels and the flags
    output wire        tick,       // counter advances at this edge
    output wire        dir,        // current direction, 1 = down
    output wire        upd,        // update event at this edge
    output wire        uif_set,
    output wire [1:0]  fdiv
);

    // Control register fields.
    reg        cen;
    reg        opm;
    reg        dir_r;
    reg        cms;
    reg        arpe;
    reg        udis;
    reg        urs;
    reg [1:0]  fdiv_r;
    reg        tstart;
    reg        trst;

    // Prescaler.
    reg [15:0] psc;        // PSC register (preload)
    reg [15:0] psc_act;    // value in use
    reg [15:0] psc_cnt;    // prescaler counter

    // Auto-reload and counter.
    reg [31:0] arr;        // ARR register (preload)
    reg [31:0] arr_act;    // value in use
    reg [31:0] cnt;

    // Repetition.
    reg [7:0]  rcr;        // RCR register
    reg [7:0]  rep;        // wraps still to go before the next update

    //-------------------------------------------------------------------------
    // Count tick and wrap detection (all from the present register values).
    //-------------------------------------------------------------------------
    wire presc_end = (psc_cnt == psc_act);

    assign tick = cen & presc_end;

    wire at_top  = (cnt == arr_act);
    wire at_zero = (cnt == 32'd0);
    wire ovf     = tick & ~dir_r & at_top;
    wire unf     = tick & dir_r & at_zero;
    wire wrap    = ovf | unf;

    //-------------------------------------------------------------------------
    // Trigger.  A pin capture of channel 0 can start the counter and / or
    // restart it the same way a software update does.
    //-------------------------------------------------------------------------
    wire trg_start = trig & tstart;
    wire restart   = sw_upd | (trig & trst);

    //-------------------------------------------------------------------------
    // Update event.  A wrap only asks for an update when the repetition
    // counter has run out.  UDIS blocks the event completely; URS keeps a
    // restart from raising the update flag.
    //-------------------------------------------------------------------------
    wire rep_zero = (rep == 8'd0);
    wire wrap_upd = wrap & rep_zero;

    assign upd     = (wrap_upd | restart) & ~udis;
    assign uif_set = upd & (wrap_upd | ~urs);

    // Value a down-counter restarts from.  When this very edge transfers the
    // preload, the new period already uses it.
    wire [31:0] reload = (upd & arpe) ? arr : arr_act;

    //-------------------------------------------------------------------------
    // Control register.  A bus write wins over the hardware changes of CEN
    // (trigger start, one-pulse stop) and DIR (center-aligned turn-around).
    // A trigger start wins over a one-pulse stop, so a trigger that arrives
    // on the last edge of a pulse starts the next one.
    //-------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cen    <= 1'b0;
            opm    <= 1'b0;
            dir_r  <= 1'b0;
            cms    <= 1'b0;
            arpe   <= 1'b0;
            udis   <= 1'b0;
            urs    <= 1'b0;
            fdiv_r <= 2'd0;
            tstart <= 1'b0;
            trst   <= 1'b0;
        end else if (wr_ctrl) begin
            cen    <= wdata[0];
            opm    <= wdata[1];
            dir_r  <= wdata[2];
            cms    <= wdata[3];
            arpe   <= wdata[4];
            udis   <= wdata[5];
            urs    <= wdata[6];
            fdiv_r <= wdata[9:8];
            tstart <= wdata[10];
            trst   <= wdata[11];
        end else begin
            if (trg_start) begin
                cen <= 1'b1;
            end else if (upd & opm) begin
                cen <= 1'b0;
            end
            if (cms) begin
                if (restart) begin
                    dir_r <= 1'b0;
                end else if (wrap) begin
                    dir_r <= ~dir_r;
                end
            end
        end
    end

    //-------------------------------------------------------------------------
    // Prescaler.  The counter only runs while the timer is enabled and keeps
    // its value while it is stopped.  A restart clears it.
    //-------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            psc <= 16'd0;
        end else if (wr_psc) begin
            psc <= wdata[15:0];
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            psc_act <= 16'd0;
        end else if (upd) begin
            psc_act <= psc;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            psc_cnt <= 16'd0;
        end else if (restart) begin
            psc_cnt <= 16'd0;
        end else if (cen) begin
            if (presc_end) begin
                psc_cnt <= 16'd0;
            end else begin
                psc_cnt <= psc_cnt + 16'd1;
            end
        end
    end

    //-------------------------------------------------------------------------
    // Auto-reload.  Without preload a write goes straight through to the
    // active value; with preload the active value changes at the update event.
    //-------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            arr <= 32'hFFFF_FFFF;
        end else if (wr_arr) begin
            arr <= wdata;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            arr_act <= 32'hFFFF_FFFF;
        end else if (wr_arr & ~arpe) begin
            arr_act <= wdata;
        end else if (upd & arpe) begin
            arr_act <= arr;
        end
    end

    //-------------------------------------------------------------------------
    // Repetition counter.  Reloaded from RCR by a restart and by the wrap
    // that finds it at zero; every other wrap counts it down.
    //-------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rcr <= 8'd0;
        end else if (wr_rcr) begin
            rcr <= wdata[7:0];
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rep <= 8'd0;
        end else if (restart) begin
            rep <= rcr;
        end else if (wrap) begin
            if (rep_zero) begin
                rep <= rcr;
            end else begin
                rep <= rep - 8'd1;
            end
        end
    end

    //-------------------------------------------------------------------------
    // Counter.
    //   up     : 0 .. ARR, then 0
    //   down   : ARR .. 0, then ARR
    //   center : up to ARR, down to 0, turning at each end
    // Priority: bus write, restart, count tick.
    //-------------------------------------------------------------------------
    reg [31:0] cnt_step;

    always @(*) begin
        if (!dir_r) begin
            if (at_top) begin
                cnt_step = cms ? (cnt - 32'd1) : 32'd0;
            end else begin
                cnt_step = cnt + 32'd1;
            end
        end else begin
            if (at_zero) begin
                cnt_step = cms ? (cnt + 32'd1) : reload;
            end else begin
                cnt_step = cnt - 32'd1;
            end
        end
    end

    wire [31:0] cnt_init = (cms | ~dir_r) ? 32'd0 : reload;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cnt <= 32'd0;
        end else if (wr_cnt) begin
            cnt <= wdata;
        end else if (restart) begin
            cnt <= cnt_init;
        end else if (tick) begin
            cnt <= cnt_step;
        end
    end

    //-------------------------------------------------------------------------
    // Outputs.
    //-------------------------------------------------------------------------
    assign ctrl_q = {trst, tstart, fdiv_r, 1'b0, urs, udis, arpe, cms, dir_r, opm, cen};
    assign cnt_q  = cnt;
    assign psc_q  = psc;
    assign arr_q  = arr;
    assign rcr_q  = rcr;
    assign dir    = dir_r;
    assign fdiv   = fdiv_r;

endmodule


//-----------------------------------------------------------------------------
// One capture/compare channel.
//
// Compare mode (CCS = 0): CCR is the preload of the active compare value.  A
// match is taken on the count tick that finds the counter equal to the active
// value.  The output reference follows the output mode and is registered once
// more, after polarity and enable, to make the pin.
//
// Capture mode (CCS = 1): CCR receives the counter on a capture event (pin
// edge through the input conditioning, or software) and is read-only.
//-----------------------------------------------------------------------------
module gen_timer_chan (
    input  wire        clk,
    input  wire        rst_n,
    // register access
    input  wire        wr_ccmr,
    input  wire        wr_ccr,
    input  wire        sw_evt,     // software capture/compare event (EVT.CCG)
    input  wire [31:0] wdata,
    // time base
    input  wire [31:0] cnt,
    input  wire        dir,
    input  wire        tick,
    input  wire        upd,
    // capture input
    input  wire        smp_tick,
    input  wire        cap_pin,
    input  wire        level_x,    // filtered level of the paired channel
    // register read-back
    output wire [15:0] ccmr_q,
    output wire [31:0] ccr_q,
    // status
    output wire        level,      // filtered capture input
    output wire        pin_cap,    // pin capture taken at this edge
    output wire        cap_evt,    // capture (pin or software) at this edge
    output wire        ccf_set,    // channel flag set request
    // pin
    output wire        pwm
);

    // Mode register fields.
    reg        cce;
    reg        ccs;
    reg        pol;
    reg        ccpe;
    reg [2:0]  ocm;
    reg        icx;
    reg [1:0]  eds;
    reg [1:0]  icpsc;
    reg [3:0]  icf;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cce   <= 1'b0;
            ccs   <= 1'b0;
            pol   <= 1'b0;
            ccpe  <= 1'b0;
            ocm   <= 3'd0;
            icx   <= 1'b0;
            eds   <= 2'd0;
            icpsc <= 2'd0;
            icf   <= 4'd0;
        end else if (wr_ccmr) begin
            cce   <= wdata[0];
            ccs   <= wdata[1];
            pol   <= wdata[2];
            ccpe  <= wdata[3];
            ocm   <= wdata[6:4];
            icx   <= wdata[7];
            eds   <= wdata[9:8];
            icpsc <= wdata[11:10];
            icf   <= wdata[15:12];
        end
    end

    assign ccmr_q = {icf, icpsc, eds, icx, ocm, ccpe, pol, ccs, cce};

    //-------------------------------------------------------------------------
    // Capture input.
    //-------------------------------------------------------------------------
    wire armed = cce & ccs;
    wire pin_fire;

    gen_timer_capin u_capin (
        .clk      (clk),
        .rst_n    (rst_n),
        .pin      (cap_pin),
        .smp_tick (smp_tick),
        .icf      (icf),
        .xsel     (icx),
        .level_x  (level_x),
        .edge_sel (eds),
        .icpsc    (icpsc),
        .armed    (armed),
        .level    (level),
        .fire     (pin_fire)
    );

    wire sw_cap = sw_evt & ccs;

    assign pin_cap = pin_fire;
    assign cap_evt = pin_fire | sw_cap;

    //-------------------------------------------------------------------------
    // Compare.
    //-------------------------------------------------------------------------
    reg [31:0] ccr;        // CCR register: compare preload / captured value
    reg [31:0] ccr_act;    // compare value in use

    wire match  = tick & ~ccs & (cnt == ccr_act);
    wire sw_cmp = sw_evt & ~ccs;

    assign ccf_set = cap_evt | match | sw_cmp;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ccr <= 32'd0;
        end else if (cap_evt) begin
            ccr <= cnt;
        end else if (wr_ccr & ~ccs) begin
            ccr <= wdata;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ccr_act <= 32'd0;
        end else if (wr_ccr & ~ccs & ~ccpe) begin
            ccr_act <= wdata;
        end else if (upd & ~ccs & ccpe) begin
            ccr_act <= ccr;
        end
    end

    assign ccr_q = ccr;

    //-------------------------------------------------------------------------
    // Output reference.
    //   PWM compare: counting up the channel is on below the compare value,
    //   counting down it is on up to and including the compare value.
    //-------------------------------------------------------------------------
    reg  oref;

    wire pwm_cmp = dir ? (cnt <= ccr_act) : (cnt < ccr_act);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            oref <= 1'b0;
        end else if (!ccs) begin
            case (ocm)
                3'd1: begin
                    if (match) begin
                        oref <= 1'b1;
                    end
                end
                3'd2: begin
                    if (match) begin
                        oref <= 1'b0;
                    end
                end
                3'd3: begin
                    if (match) begin
                        oref <= ~oref;
                    end
                end
                3'd4: begin
                    oref <= 1'b0;
                end
                3'd5: begin
                    oref <= 1'b1;
                end
                3'd6: begin
                    oref <= pwm_cmp;
                end
                3'd7: begin
                    oref <= ~pwm_cmp;
                end
                default: begin
                    oref <= oref;
                end
            endcase
        end
    end

    //-------------------------------------------------------------------------
    // Pin register.
    //-------------------------------------------------------------------------
    reg pwm_r;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pwm_r <= 1'b0;
        end else begin
            pwm_r <= cce & ~ccs & (oref ^ pol);
        end
    end

    assign pwm = pwm_r;

endmodule


//-----------------------------------------------------------------------------
// Status flags, interrupt enables and interrupt request.
//
//   stat[3:0] CCF  channel capture/compare flags
//   stat[7:4] OVC  overcapture flags
//   stat[8]   UIF  update flag
//
// Flags are sticky.  A set request wins over a clear in the same cycle.  An
// overcapture is a capture that finds the channel flag still set and not being
// cleared in that same cycle.
//-----------------------------------------------------------------------------
module gen_timer_flags (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       wr_stat,
    input  wire       wr_ien,
    input  wire [8:0] wdata,
    input  wire [3:0] ccf_set,
    input  wire [3:0] cap_evt,
    input  wire [3:0] ccf_rdclr,   // capture register read clears the flag
    input  wire       uif_set,
    output wire [8:0] stat_q,
    output wire [8:0] ien_q,
    output wire       irq
);

    reg [3:0] ccf;
    reg [3:0] ovc;
    reg       uif;
    reg [8:0] ien;
    reg       irq_r;

    wire [8:0] w1c     = {9{wr_stat}} & wdata;
    wire [3:0] ccf_clr = w1c[3:0] | ccf_rdclr;
    wire [3:0] ovc_clr = w1c[7:4];
    wire       uif_clr = w1c[8];

    wire [3:0] ovc_set = cap_evt & ccf & ~ccf_clr;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ccf <= 4'd0;
            ovc <= 4'd0;
            uif <= 1'b0;
        end else begin
            ccf <= ccf_set | (ccf & ~ccf_clr);
            ovc <= ovc_set | (ovc & ~ovc_clr);
            uif <= uif_set | (uif & ~uif_clr);
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ien <= 9'd0;
        end else if (wr_ien) begin
            ien <= wdata;
        end
    end

    assign stat_q = {uif, ovc, ccf};
    assign ien_q  = ien;

    // Registered interrupt request.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            irq_r <= 1'b0;
        end else begin
            irq_r <= |(stat_q & ien);
        end
    end

    assign irq = irq_r;

endmodule


//-----------------------------------------------------------------------------
// Top level.
//-----------------------------------------------------------------------------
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
  // TODO: missing logic
endmodule
