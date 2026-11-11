//=============================================================================
// gen_r3_fable.v
//
// gen_timer - general-purpose 32-bit timer with an APB3 slave interface
//
//   * 32-bit up / down / center-aligned counter behind a 16-bit prescaler
//   * prescaler clock: every PCLK edge, PCLK gated by an input level, one
//     clock per trigger, or the quadrature steps of two inputs (encoder)
//   * prescaler, auto-reload and compare values have preload registers that
//     are transferred to the working (active) registers at the update event
//   * 8-bit repetition counter: an update event every (RCR + 1) counter wraps
//   * 4 capture/compare channels
//       compare : frozen, set / clear / toggle on match, forced level,
//                 PWM mode 1 and 2, output mode preload (commutation event);
//                 own or complementary reference, dead-time on-delay,
//                 polarity, idle level, registered pin
//       capture : two-flop synchroniser, consecutive-sample digital filter,
//                 own or paired input, rising / falling / both edges,
//                 /1 /2 /4 /8 event prescaler, 4-entry capture FIFO that
//                 stops storing after an overcapture
//   * software update, trigger, break, commutation and capture/compare events
//   * trigger from the pin capture of a selected channel: counter start,
//     restart, clock, or commutation
//   * one-pulse mode
//   * break: the main output enable is cleared by the break input or by
//     software and set again by software or at the update event; lock bit
//   * sticky write-1-to-clear flags, interrupt enables and a registered
//     interrupt request
//
// Module list
//   gen_timer_sync      two-flop synchroniser
//   gen_timer_filter    consecutive-sample digital filter
//   gen_timer_capin     capture input conditioning (sync, filter, edge, prescale)
//   gen_timer_fifo      4-entry capture FIFO
//   gen_timer_trgsel    trigger and gate selection, trigger register
//   gen_timer_clksel    prescaler clock selection and quadrature decoder
//   gen_timer_base      time base: control register, prescaler, counter, update
//   gen_timer_outstage  output stage: source, dead time, idle level, pin
//   gen_timer_chan      one capture/compare channel
//   gen_timer_brk       break and dead-time register, main output enable, lock
//   gen_timer_flags     status flags, interrupt enables, interrupt request
//   gen_timer           top level: APB decode, read mux, trigger select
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
// with the output restarts the run.  The run counter is compared for equality
// and wraps, so the length should not be lowered while a run is in progress.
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
    wire accept  = (run == len);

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
// cleared whenever it is not.  The selected level and its change flag also go
// to the time base (gate, quadrature decoder).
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
    output wire       sel,        // selected level
    output wire       chg,        // selected level changed since the last edge
    output wire       gate,       // selected level seen as a gate (active = 1)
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

    // A channel that captures falling edges only gates on the low level.
    wire low_act = (edge_sel == 2'b10);

    assign level = pin_f;
    assign sel   = det_in;
    assign chg   = rise | fall;
    assign gate  = det_in ^ low_act;
    assign fire  = armed & edge_hit & ev_last;

endmodule


//-----------------------------------------------------------------------------
// Capture FIFO: four 32-bit slots, write and read positions, level.
//
// A push with the FIFO full is only taken when the same edge pops, and no
// push is taken while the hold input (the overcapture flag) is set; a push
// that is not taken is dropped and reported as an overrun.  A flush empties
// the FIFO but leaves the slots alone, and the head output always shows the
// slot at the read position, so an empty FIFO reads an old value.
//-----------------------------------------------------------------------------
module gen_timer_fifo (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        flush,      // empty the FIFO
    input  wire        hold,       // refuse pushes
    input  wire        push_req,   // capture event
    input  wire        pop_req,    // capture register read
    input  wire [31:0] din,
    output reg  [31:0] head,       // slot at the read position
    output wire [2:0]  level,
    output wire        overrun     // capture dropped at this edge
);

    reg [31:0] slot0;
    reg [31:0] slot1;
    reg [31:0] slot2;
    reg [31:0] slot3;
    reg [1:0]  wpos;
    reg [1:0]  rpos;
    reg [2:0]  fill;

    wire empty = (fill == 3'd0);
    wire full  = (fill == 3'd4);

    wire pop  = pop_req & ~empty;
    wire push = push_req & ~hold & (~full | pop);

    assign overrun = push_req & ~push;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            slot0 <= 32'd0;
            slot1 <= 32'd0;
            slot2 <= 32'd0;
            slot3 <= 32'd0;
        end else if (push) begin
            case (wpos)
                2'd0:    slot0 <= din;
                2'd1:    slot1 <= din;
                2'd2:    slot2 <= din;
                default: slot3 <= din;
            endcase
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wpos <= 2'd0;
            rpos <= 2'd0;
            fill <= 3'd0;
        end else if (flush) begin
            wpos <= 2'd0;
            rpos <= 2'd0;
            fill <= 3'd0;
        end else begin
            if (push) begin
                wpos <= wpos + 2'd1;
            end
            if (pop) begin
                rpos <= rpos + 2'd1;
            end
            if (push & ~pop) begin
                fill <= fill + 3'd1;
            end else if (pop & ~push) begin
                fill <= fill - 3'd1;
            end
        end
    end

    always @(*) begin
        case (rpos)
            2'd0:    head = slot0;
            2'd1:    head = slot1;
            2'd2:    head = slot2;
            default: head = slot3;
        endcase
    end

    assign level = fill;

endmodule


//-----------------------------------------------------------------------------
// Trigger select.
//
// The trigger source is the pin capture of the selected channel or a software
// request.  It is registered once, so the time base sees the trigger on the
// edge after the capture.  The gate is the gate level of the same channel and
// is not registered.
//-----------------------------------------------------------------------------
module gen_timer_trgsel (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [1:0] tsel,
    input  wire [3:0] pin_cap,
    input  wire [3:0] gate_in,
    input  wire       sw_trg,     // software trigger request (EVT.TG)
    output wire       trig,
    output reg        gate
);

    reg cap_sel;

    always @(*) begin
        case (tsel)
            2'd0: begin
                cap_sel = pin_cap[0];
                gate    = gate_in[0];
            end
            2'd1: begin
                cap_sel = pin_cap[1];
                gate    = gate_in[1];
            end
            2'd2: begin
                cap_sel = pin_cap[2];
                gate    = gate_in[2];
            end
            default: begin
                cap_sel = pin_cap[3];
                gate    = gate_in[3];
            end
        endcase
    end

    reg trg_r;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            trg_r <= 1'b0;
        end else begin
            trg_r <= cap_sel | sw_trg;
        end
    end

    assign trig = trg_r;

endmodule


//-----------------------------------------------------------------------------
// Prescaler clock selection.
//
//   cks 0  every edge
//   cks 1  every edge with the gate open
//   cks 2  every trigger
//   cks 3  quadrature steps of inputs A and B (encoder)
//
// Encoder: a step is a change of exactly one input, counted if that input is
// enabled.  A leads B when counting up, so a change of A counts up when it
// makes A differ from B, and a change of B counts up when it makes B equal
// to A.  Both inputs changing together is an error and never a step.
//-----------------------------------------------------------------------------
module gen_timer_clksel (
    input  wire [1:0] cks,
    input  wire [1:0] enc,        // [0] count changes of A, [1] of B
    input  wire       trig,
    input  wire       gate,
    input  wire       in_a,
    input  wire       in_a_chg,
    input  wire       in_b,
    input  wire       in_b_chg,
    output reg        clk_ev,     // the prescaler is clocked at this edge
    output wire       enc_mode,
    output wire       enc_step,   // counted quadrature step
    output wire       enc_down,   // direction of that step, 1 = down
    output wire       enc_err     // both inputs changed
);

    assign enc_mode = (cks == 2'd3);

    wire step_a = in_a_chg & ~in_b_chg & enc[0];
    wire step_b = in_b_chg & ~in_a_chg & enc[1];
    wire same   = (in_a == in_b);

    assign enc_step = enc_mode & (step_a | step_b);
    assign enc_down = step_a ? same : ~same;
    assign enc_err  = enc_mode & in_a_chg & in_b_chg;

    always @(*) begin
        case (cks)
            2'd0:    clk_ev = 1'b1;
            2'd1:    clk_ev = gate;
            2'd2:    clk_ev = trig;
            default: clk_ev = enc_step;
        endcase
    end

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
    input  wire        sw_com,     // software commutation request (EVT.COMG)
    input  wire [31:0] wdata,
    // trigger and clock inputs
    input  wire        trig,       // trigger at this edge
    input  wire        gate,       // gate level of the trigger channel
    input  wire        in_a,       // encoder input A: channel 0 selected level
    input  wire        in_a_chg,
    input  wire        in_b,       // encoder input B: channel 1 selected level
    input  wire        in_b_chg,
    // register read-back
    output wire [18:0] ctrl_q,
    output wire [31:0] cnt_q,
    output wire [15:0] psc_q,
    output wire [31:0] arr_q,
    output wire [7:0]  rcr_q,
    // to the channels, the break logic and the flags
    output wire        tick,       // counter advances at this edge
    output wire        dir,        // current direction, 1 = down
    output wire        upd,        // update event at this edge
    output wire        com,        // commutation event at this edge
    output wire        uif_set,
    output wire        qef_set,
    output wire        ccpc,
    output wire [1:0]  fdiv,
    output wire [1:0]  tsel
);

    // Control register fields.
    reg        cen;
    reg        opm;
    reg        dir_r;
    reg        cms;
    reg        arpe;
    reg        udis;
    reg        urs;
    reg        ccpc_r;
    reg [1:0]  fdiv_r;
    reg        tstart;
    reg        trst;
    reg [1:0]  cks;
    reg [1:0]  enc;
    reg [1:0]  tsel_r;
    reg        ccus;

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
    // Prescaler clock.  In encoder mode the decoder gives the direction of
    // each step and the counter never turns around by itself.
    //-------------------------------------------------------------------------
    wire clk_ev;
    wire enc_mode;
    wire enc_step;
    wire enc_down;
    wire enc_err;

    gen_timer_clksel u_clksel (
        .cks      (cks),
        .enc      (enc),
        .trig     (trig),
        .gate     (gate),
        .in_a     (in_a),
        .in_a_chg (in_a_chg),
        .in_b     (in_b),
        .in_b_chg (in_b_chg),
        .clk_ev   (clk_ev),
        .enc_mode (enc_mode),
        .enc_step (enc_step),
        .enc_down (enc_down),
        .enc_err  (enc_err)
    );

    wire cdir   = enc_mode ? enc_down : dir_r;
    wire center = cms & ~enc_mode;

    //-------------------------------------------------------------------------
    // Count tick and wrap detection (all from the present register values).
    //-------------------------------------------------------------------------
    wire presc_end = (psc_cnt == psc_act);

    assign tick = cen & clk_ev & presc_end;

    wire at_top  = (cnt == arr_act);
    wire at_zero = (cnt == 32'd0);
    wire ovf     = tick & ~cdir & at_top;
    wire unf     = tick & cdir & at_zero;
    wire wrap    = ovf | unf;

    //-------------------------------------------------------------------------
    // Trigger.  It can start the counter and / or restart it the same way a
    // software update does.
    //-------------------------------------------------------------------------
    wire trg_start = trig & tstart;
    wire restart   = sw_upd | (trig & trst);

    // Commutation event: transfers the preloaded output modes of the channels.
    assign com = sw_com | (trig & ccus);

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
    // (trigger start, one-pulse stop) and DIR (encoder step, center-aligned
    // turn-around).  A trigger start wins over a one-pulse stop, so a trigger
    // that arrives on the last edge of a pulse starts the next one.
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
            ccpc_r <= 1'b0;
            fdiv_r <= 2'd0;
            tstart <= 1'b0;
            trst   <= 1'b0;
            cks    <= 2'd0;
            enc    <= 2'd0;
            tsel_r <= 2'd0;
            ccus   <= 1'b0;
        end else if (wr_ctrl) begin
            cen    <= wdata[0];
            opm    <= wdata[1];
            dir_r  <= wdata[2];
            cms    <= wdata[3];
            arpe   <= wdata[4];
            udis   <= wdata[5];
            urs    <= wdata[6];
            ccpc_r <= wdata[7];
            fdiv_r <= wdata[9:8];
            tstart <= wdata[10];
            trst   <= wdata[11];
            cks    <= wdata[13:12];
            enc    <= wdata[15:14];
            tsel_r <= wdata[17:16];
            ccus   <= wdata[18];
        end else begin
            if (trg_start) begin
                cen <= 1'b1;
            end else if (upd & opm) begin
                cen <= 1'b0;
            end
            if (enc_mode) begin
                if (enc_step) begin
                    dir_r <= enc_down;
                end
            end else if (cms) begin
                if (restart) begin
                    dir_r <= 1'b0;
                end else if (wrap) begin
                    dir_r <= ~dir_r;
                end
            end
        end
    end

    //-------------------------------------------------------------------------
    // Prescaler.  The counter only runs on prescaler clocks while the timer
    // is enabled and keeps its value otherwise.  A restart clears it.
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
        end else if (cen & clk_ev) begin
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
        if (!cdir) begin
            if (at_top) begin
                cnt_step = center ? (cnt - 32'd1) : 32'd0;
            end else begin
                cnt_step = cnt + 32'd1;
            end
        end else begin
            if (at_zero) begin
                cnt_step = center ? 32'd1 : reload;
            end else begin
                cnt_step = cnt - 32'd1;
            end
        end
    end

    wire [31:0] cnt_init = (center | ~dir_r) ? 32'd0 : reload;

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
    assign ctrl_q  = {ccus, tsel_r, enc, cks, trst, tstart, fdiv_r, ccpc_r,
                      urs, udis, arpe, cms, dir_r, opm, cen};
    assign cnt_q   = cnt;
    assign psc_q   = psc;
    assign arr_q   = arr;
    assign rcr_q   = rcr;
    assign dir     = dir_r;
    assign qef_set = enc_err;
    assign ccpc    = ccpc_r;
    assign fdiv    = fdiv_r;
    assign tsel    = tsel_r;

endmodule


//-----------------------------------------------------------------------------
// Output stage of one channel.
//
//   reference (own, or the paired channel's inverted) -> on-delay (dead time)
//   -> polarity -> main output enable / idle level -> pin register
//
// The delay counter is reloaded while the source is off and counts down while
// it is on; with dead time enabled the output only turns on once the counter
// has run out.  Turning off is never delayed.
//-----------------------------------------------------------------------------
module gen_timer_outstage (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       drive,      // channel drives its pin
    input  wire       pol,
    input  wire       cpl,        // 1: source is the paired reference, inverted
    input  wire       dte,        // dead-time enable
    input  wire       oref,
    input  wire       oref_x,
    input  wire [7:0] dtg,
    input  wire       moe,
    input  wire       ois,        // pin level while the main output is off
    output wire       pwm
);

    wire src = cpl ? ~oref_x : oref;

    reg [7:0] dly;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            dly <= 8'd0;
        end else if (!src) begin
            dly <= dtg;
        end else if (dly != 8'd0) begin
            dly <= dly - 8'd1;
        end
    end

    wire on = src & (~dte | (dly == 8'd0));

    reg pwm_r;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pwm_r <= 1'b0;
        end else if (!drive) begin
            pwm_r <= 1'b0;
        end else if (!moe) begin
            pwm_r <= ois;
        end else begin
            pwm_r <= on ^ pol;
        end
    end

    assign pwm = pwm_r;

endmodule


//-----------------------------------------------------------------------------
// One capture/compare channel.
//
// Compare mode (CCS = 0): CCR is the preload of the active compare value.  A
// match is taken on the count tick that finds the counter equal to the active
// value.  The output reference follows the output mode and goes to the output
// stage of this channel and, inverted, to that of the paired channel.
//
// Capture mode (CCS = 1): a capture event (pin edge through the input
// conditioning, or software) pushes the counter into the capture FIFO; CCR
// reads the FIFO and a read pops it.  The FIFO is held empty in compare mode.
//-----------------------------------------------------------------------------
module gen_timer_chan (
    input  wire        clk,
    input  wire        rst_n,
    // register access
    input  wire        wr_ccmr,
    input  wire        wr_ccr,
    input  wire        rd_ccr,
    input  wire        sw_evt,     // software capture/compare event (EVT.CCG)
    input  wire [31:0] wdata,
    input  wire        lock,       // output configuration is write-protected
    input  wire        ccpc,       // output mode is preloaded
    input  wire        ovc,        // overcapture flag of this channel
    // time base
    input  wire [31:0] cnt,
    input  wire        dir,
    input  wire        tick,
    input  wire        upd,
    input  wire        com,
    // capture input
    input  wire        smp_tick,
    input  wire        cap_pin,
    input  wire        level_x,    // filtered level of the paired channel
    // output stage
    input  wire        oref_x,     // output reference of the paired channel
    input  wire [7:0]  dtg,
    input  wire        moe,
    input  wire        ois,
    // register read-back
    output wire [17:0] ccmr_q,
    output wire [31:0] ccr_q,
    output wire [2:0]  cap_lvl,    // capture FIFO level
    // status
    output wire        level,      // filtered capture input
    output wire        sel,        // selected capture input
    output wire        chg,        // selected capture input changed
    output wire        gate,       // selected capture input as a gate
    output wire        pin_cap,    // pin capture taken at this edge
    output wire        ccf_set,    // channel flag set request
    output wire        ccf_rdclr,  // channel flag cleared by a capture read
    output wire        ovc_set,    // overcapture flag set request
    output wire        oref_q,     // output reference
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
    reg        cpl;
    reg        dte;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cce   <= 1'b0;
            ccs   <= 1'b0;
            ccpe  <= 1'b0;
            ocm   <= 3'd0;
            icx   <= 1'b0;
            eds   <= 2'd0;
            icpsc <= 2'd0;
            icf   <= 4'd0;
        end else if (wr_ccmr) begin
            cce   <= wdata[0];
            ccs   <= wdata[1];
            ccpe  <= wdata[3];
            ocm   <= wdata[6:4];
            icx   <= wdata[7];
            eds   <= wdata[9:8];
            icpsc <= wdata[11:10];
            icf   <= wdata[15:12];
        end
    end

    // Output configuration: frozen while the lock bit is set.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pol <= 1'b0;
            cpl <= 1'b0;
            dte <= 1'b0;
        end else if (wr_ccmr & ~lock) begin
            pol <= wdata[2];
            cpl <= wdata[16];
            dte <= wdata[17];
        end
    end

    assign ccmr_q = {dte, cpl, icf, icpsc, eds, icx, ocm, ccpe, pol, ccs, cce};

    // Output mode in use.  Without preload it follows the bus write; with
    // preload it is taken from the register at the commutation event.
    reg [2:0] ocm_act;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ocm_act <= 3'd0;
        end else if (wr_ccmr & ~ccpc) begin
            ocm_act <= wdata[6:4];
        end else if (com & ccpc) begin
            ocm_act <= ocm;
        end
    end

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
        .sel      (sel),
        .chg      (chg),
        .gate     (gate),
        .fire     (pin_fire)
    );

    wire sw_cap  = sw_evt & ccs;
    wire cap_evt = pin_fire | sw_cap;

    assign pin_cap = pin_fire;

    //-------------------------------------------------------------------------
    // Capture FIFO.  A read of CCR in capture mode pops it; the read that
    // finds at most one entry also clears the channel flag.  After an
    // overcapture nothing more is stored until the overcapture flag is clear.
    //-------------------------------------------------------------------------
    wire [31:0] cap_head;
    wire        cap_rd = rd_ccr & ccs;

    gen_timer_fifo u_fifo (
        .clk      (clk),
        .rst_n    (rst_n),
        .flush    (~ccs),
        .hold     (ovc),
        .push_req (cap_evt),
        .pop_req  (cap_rd),
        .din      (cnt),
        .head     (cap_head),
        .level    (cap_lvl),
        .overrun  (ovc_set)
    );

    assign ccf_rdclr = cap_rd & (cap_lvl <= 3'd1);

    //-------------------------------------------------------------------------
    // Compare.
    //-------------------------------------------------------------------------
    reg [31:0] ccr;        // compare preload
    reg [31:0] ccr_act;    // compare value in use

    wire match  = tick & ~ccs & (cnt == ccr_act);
    wire sw_cmp = sw_evt & ~ccs;

    assign ccf_set = cap_evt | match | sw_cmp;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ccr <= 32'd0;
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

    assign ccr_q = ccs ? cap_head : ccr;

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
            case (ocm_act)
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

    assign oref_q = oref;

    //-------------------------------------------------------------------------
    // Output stage.
    //-------------------------------------------------------------------------
    gen_timer_outstage u_out (
        .clk    (clk),
        .rst_n  (rst_n),
        .drive  (cce & ~ccs),
        .pol    (pol),
        .cpl    (cpl),
        .dte    (dte),
        .oref   (oref),
        .oref_x (oref_x),
        .dtg    (dtg),
        .moe    (moe),
        .ois    (ois),
        .pwm    (pwm)
    );

endmodule


//-----------------------------------------------------------------------------
// Break and dead-time register.
//
//   [7:0]  DTG   dead time
//   [11:8] OIS   idle pin levels
//   [12]   BKE   break input enable
//   [13]   BKP   break input active level
//   [14]   AOE   automatic output enable
//   [15]   MOE   main output enable
//   [16]   LOCK  write protection, set once
//
// A break (the enabled break input at its active level, or a software break)
// clears MOE and wins over everything else.  MOE is set again by a bus write
// or, with AOE, by the update event.  Once LOCK is set a write only reaches
// MOE.
//-----------------------------------------------------------------------------
module gen_timer_brk (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        wr_bkdt,
    input  wire [16:0] wdata,
    input  wire        sw_brk,     // software break request (EVT.BG)
    input  wire        brk_lvl,    // filtered level of the break pin
    input  wire        upd,        // update event at this edge
    output wire [16:0] bkdt_q,
    output wire [7:0]  dtg,
    output wire [3:0]  ois,
    output wire        moe,
    output wire        lock,
    output wire        bif_set
);

    reg [7:0] dtg_r;
    reg [3:0] ois_r;
    reg       bke;
    reg       bkp;
    reg       aoe;
    reg       moe_r;
    reg       lock_r;

    wire brk_in  = bke & (brk_lvl == bkp);
    wire brk_evt = brk_in | sw_brk;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            dtg_r  <= 8'd0;
            ois_r  <= 4'd0;
            bke    <= 1'b0;
            bkp    <= 1'b0;
            aoe    <= 1'b0;
            lock_r <= 1'b0;
        end else if (wr_bkdt & ~lock_r) begin
            dtg_r  <= wdata[7:0];
            ois_r  <= wdata[11:8];
            bke    <= wdata[12];
            bkp    <= wdata[13];
            aoe    <= wdata[14];
            lock_r <= wdata[16];
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            moe_r <= 1'b0;
        end else if (brk_evt) begin
            moe_r <= 1'b0;
        end else if (wr_bkdt) begin
            moe_r <= wdata[15];
        end else if (upd & aoe) begin
            moe_r <= 1'b1;
        end
    end

    assign bkdt_q  = {lock_r, moe_r, aoe, bkp, bke, ois_r, dtg_r};
    assign dtg     = dtg_r;
    assign ois     = ois_r;
    assign moe     = moe_r;
    assign lock    = lock_r;
    assign bif_set = brk_evt;

endmodule


//-----------------------------------------------------------------------------
// Status flags, interrupt enables and interrupt request.
//
//   stat[3:0] CCF  channel capture/compare flags
//   stat[7:4] OVC  overcapture flags
//   stat[8]   UIF  update flag
//   stat[9]   TIF  trigger flag
//   stat[10]  BIF  break flag
//   stat[11]  QEF  quadrature error flag
//   stat[12]  COMF commutation flag
//
// Flags are sticky.  A set request wins over a clear in the same cycle.
//-----------------------------------------------------------------------------
module gen_timer_flags (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        wr_stat,
    input  wire        wr_ien,
    input  wire [12:0] wdata,
    input  wire [3:0]  ccf_set,
    input  wire [3:0]  ccf_rdclr,  // capture register read clears the flag
    input  wire [3:0]  ovc_set,
    input  wire        uif_set,
    input  wire        tif_set,
    input  wire        bif_set,
    input  wire        qef_set,
    input  wire        comf_set,
    output wire [12:0] stat_q,
    output wire [12:0] ien_q,
    output wire        irq
);

    reg [3:0]  ccf;
    reg [3:0]  ovc;
    reg        uif;
    reg        tif;
    reg        bif;
    reg        qef;
    reg        comf;
    reg [12:0] ien;
    reg        irq_r;

    wire [12:0] w1c     = {13{wr_stat}} & wdata;
    wire [3:0]  ccf_clr = w1c[3:0] | ccf_rdclr;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ccf  <= 4'd0;
            ovc  <= 4'd0;
            uif  <= 1'b0;
            tif  <= 1'b0;
            bif  <= 1'b0;
            qef  <= 1'b0;
            comf <= 1'b0;
        end else begin
            ccf  <= ccf_set | (ccf & ~ccf_clr);
            ovc  <= ovc_set | (ovc & ~w1c[7:4]);
            uif  <= uif_set | (uif & ~w1c[8]);
            tif  <= tif_set | (tif & ~w1c[9]);
            bif  <= bif_set | (bif & ~w1c[10]);
            qef  <= qef_set | (qef & ~w1c[11]);
            comf <= comf_set | (comf & ~w1c[12]);
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ien <= 13'd0;
        end else if (wr_ien) begin
            ien <= wdata;
        end
    end

    assign stat_q = {comf, qef, bif, tif, uif, ovc, ccf};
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

    //-------------------------------------------------------------------------
    // APB access decode.  Word address is PADDR[11:2]; the other address bits
    // are not decoded.
    //-------------------------------------------------------------------------
    wire       apb_acc = PSEL & PENABLE;
    wire       apb_wr  = apb_acc & PWRITE;
    wire       apb_rd  = apb_acc & ~PWRITE;
    wire [9:0] word    = PADDR[11:2];

    localparam [9:0] W_CTRL  = 10'd0;    // 0x00
    localparam [9:0] W_STAT  = 10'd1;    // 0x04
    localparam [9:0] W_IEN   = 10'd2;    // 0x08
    localparam [9:0] W_MIS   = 10'd3;    // 0x0C
    localparam [9:0] W_EVT   = 10'd4;    // 0x10
    localparam [9:0] W_CNT   = 10'd5;    // 0x14
    localparam [9:0] W_PSC   = 10'd6;    // 0x18
    localparam [9:0] W_ARR   = 10'd7;    // 0x1C
    localparam [9:0] W_RCR   = 10'd8;    // 0x20
    localparam [9:0] W_PINS  = 10'd9;    // 0x24
    localparam [9:0] W_BKDT  = 10'd10;   // 0x28
    localparam [9:0] W_CAPS  = 10'd11;   // 0x2C
    localparam [9:0] W_CCMR0 = 10'd12;   // 0x30
    localparam [9:0] W_CCMR1 = 10'd13;   // 0x34
    localparam [9:0] W_CCMR2 = 10'd14;   // 0x38
    localparam [9:0] W_CCMR3 = 10'd15;   // 0x3C
    localparam [9:0] W_CCR0  = 10'd16;   // 0x40
    localparam [9:0] W_CCR1  = 10'd17;   // 0x44
    localparam [9:0] W_CCR2  = 10'd18;   // 0x48
    localparam [9:0] W_CCR3  = 10'd19;   // 0x4C

    wire wr_ctrl  = apb_wr & (word == W_CTRL);
    wire wr_stat  = apb_wr & (word == W_STAT);
    wire wr_ien   = apb_wr & (word == W_IEN);
    wire wr_evt   = apb_wr & (word == W_EVT);
    wire wr_cnt   = apb_wr & (word == W_CNT);
    wire wr_psc   = apb_wr & (word == W_PSC);
    wire wr_arr   = apb_wr & (word == W_ARR);
    wire wr_rcr   = apb_wr & (word == W_RCR);
    wire wr_bkdt  = apb_wr & (word == W_BKDT);

    wire wr_ccmr0 = apb_wr & (word == W_CCMR0);
    wire wr_ccmr1 = apb_wr & (word == W_CCMR1);
    wire wr_ccmr2 = apb_wr & (word == W_CCMR2);
    wire wr_ccmr3 = apb_wr & (word == W_CCMR3);

    wire wr_ccr0  = apb_wr & (word == W_CCR0);
    wire wr_ccr1  = apb_wr & (word == W_CCR1);
    wire wr_ccr2  = apb_wr & (word == W_CCR2);
    wire wr_ccr3  = apb_wr & (word == W_CCR3);

    wire rd_ccr0  = apb_rd & (word == W_CCR0);
    wire rd_ccr1  = apb_rd & (word == W_CCR1);
    wire rd_ccr2  = apb_rd & (word == W_CCR2);
    wire rd_ccr3  = apb_rd & (word == W_CCR3);

    // Event generation register: write-only strobes.
    wire [3:0] sw_cc  = {4{wr_evt}} & PWDATA[3:0];
    wire       sw_upd = wr_evt & PWDATA[8];
    wire       sw_trg = wr_evt & PWDATA[9];
    wire       sw_brk = wr_evt & PWDATA[10];
    wire       sw_com = wr_evt & PWDATA[11];

    //-------------------------------------------------------------------------
    // Trigger select.
    //-------------------------------------------------------------------------
    wire [1:0] tsel;
    wire [3:0] pin_cap;
    wire [3:0] gate;
    wire       trig;
    wire       trg_gate;

    gen_timer_trgsel u_trgsel (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .tsel    (tsel),
        .pin_cap (pin_cap),
        .gate_in (gate),
        .sw_trg  (sw_trg),
        .trig    (trig),
        .gate    (trg_gate)
    );

    //-------------------------------------------------------------------------
    // Time base.  Channels 0 and 1 supply the encoder inputs.
    //-------------------------------------------------------------------------
    wire [18:0] ctrl_q;
    wire [31:0] cnt_q;
    wire [15:0] psc_q;
    wire [31:0] arr_q;
    wire [7:0]  rcr_q;
    wire        tick;
    wire        dir;
    wire        upd;
    wire        com;
    wire        uif_set;
    wire        qef_set;
    wire        ccpc;
    wire [1:0]  fdiv;
    wire [3:0]  sel;
    wire [3:0]  chg;

    wire        unused_ok = &{1'b0, PADDR[31:12], PADDR[1:0], sel[3:2], chg[3:2]};

    gen_timer_base u_base (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .wr_ctrl  (wr_ctrl),
        .wr_cnt   (wr_cnt),
        .wr_psc   (wr_psc),
        .wr_arr   (wr_arr),
        .wr_rcr   (wr_rcr),
        .sw_upd   (sw_upd),
        .sw_com   (sw_com),
        .wdata    (PWDATA),
        .trig     (trig),
        .gate     (trg_gate),
        .in_a     (sel[0]),
        .in_a_chg (chg[0]),
        .in_b     (sel[1]),
        .in_b_chg (chg[1]),
        .ctrl_q   (ctrl_q),
        .cnt_q    (cnt_q),
        .psc_q    (psc_q),
        .arr_q    (arr_q),
        .rcr_q    (rcr_q),
        .tick     (tick),
        .dir      (dir),
        .upd      (upd),
        .com      (com),
        .uif_set  (uif_set),
        .qef_set  (qef_set),
        .ccpc     (ccpc),
        .fdiv     (fdiv),
        .tsel     (tsel)
    );

    //-------------------------------------------------------------------------
    // Filter sample divider: free running, shared by the four channels.
    //-------------------------------------------------------------------------
    reg [2:0] fdiv_cnt;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            fdiv_cnt <= 3'd0;
        end else begin
            fdiv_cnt <= fdiv_cnt + 3'd1;
        end
    end

    reg smp_tick;

    always @(*) begin
        case (fdiv)
            2'd0:    smp_tick = 1'b1;
            2'd1:    smp_tick = (fdiv_cnt[0] == 1'b0);
            2'd2:    smp_tick = (fdiv_cnt[1:0] == 2'b00);
            default: smp_tick = (fdiv_cnt == 3'b000);
        endcase
    end

    //-------------------------------------------------------------------------
    // Break, dead time and main output enable.  The break pin is the
    // filtered capture input of channel 3.
    //-------------------------------------------------------------------------
    wire [3:0]  level;
    wire [16:0] bkdt_q;
    wire [7:0]  dtg;
    wire [3:0]  ois;
    wire        moe;
    wire        lock;
    wire        bif_set;

    gen_timer_brk u_brk (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .wr_bkdt (wr_bkdt),
        .wdata   (PWDATA[16:0]),
        .sw_brk  (sw_brk),
        .brk_lvl (level[3]),
        .upd     (upd),
        .bkdt_q  (bkdt_q),
        .dtg     (dtg),
        .ois     (ois),
        .moe     (moe),
        .lock    (lock),
        .bif_set (bif_set)
    );

    //-------------------------------------------------------------------------
    // Channels.  Channels 0/1 and 2/3 are pairs: each can detect edges on the
    // filtered input of its partner and drive its pin from the inverted
    // output reference of its partner.
    //-------------------------------------------------------------------------
    wire [17:0] ccmr0_q;
    wire [17:0] ccmr1_q;
    wire [17:0] ccmr2_q;
    wire [17:0] ccmr3_q;
    wire [31:0] ccr0_q;
    wire [31:0] ccr1_q;
    wire [31:0] ccr2_q;
    wire [31:0] ccr3_q;
    wire [2:0]  cap_lvl0;
    wire [2:0]  cap_lvl1;
    wire [2:0]  cap_lvl2;
    wire [2:0]  cap_lvl3;
    wire [3:0]  ccf_set;
    wire [3:0]  ccf_rdclr;
    wire [3:0]  ovc_set;
    wire [3:0]  oref;
    wire [3:0]  pwm;
    wire [12:0] stat_q;

    gen_timer_chan u_chan0 (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .wr_ccmr   (wr_ccmr0),
        .wr_ccr    (wr_ccr0),
        .rd_ccr    (rd_ccr0),
        .sw_evt    (sw_cc[0]),
        .wdata     (PWDATA),
        .lock      (lock),
        .ccpc      (ccpc),
        .ovc       (stat_q[4]),
        .cnt       (cnt_q),
        .dir       (dir),
        .tick      (tick),
        .upd       (upd),
        .com       (com),
        .smp_tick  (smp_tick),
        .cap_pin   (cap_i[0]),
        .level_x   (level[1]),
        .oref_x    (oref[1]),
        .dtg       (dtg),
        .moe       (moe),
        .ois       (ois[0]),
        .ccmr_q    (ccmr0_q),
        .ccr_q     (ccr0_q),
        .cap_lvl   (cap_lvl0),
        .level     (level[0]),
        .sel       (sel[0]),
        .chg       (chg[0]),
        .gate      (gate[0]),
        .pin_cap   (pin_cap[0]),
        .ccf_set   (ccf_set[0]),
        .ccf_rdclr (ccf_rdclr[0]),
        .ovc_set   (ovc_set[0]),
        .oref_q    (oref[0]),
        .pwm       (pwm[0])
    );

    gen_timer_chan u_chan1 (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .wr_ccmr   (wr_ccmr1),
        .wr_ccr    (wr_ccr1),
        .rd_ccr    (rd_ccr1),
        .sw_evt    (sw_cc[1]),
        .wdata     (PWDATA),
        .lock      (lock),
        .ccpc      (ccpc),
        .ovc       (stat_q[5]),
        .cnt       (cnt_q),
        .dir       (dir),
        .tick      (tick),
        .upd       (upd),
        .com       (com),
        .smp_tick  (smp_tick),
        .cap_pin   (cap_i[1]),
        .level_x   (level[0]),
        .oref_x    (oref[0]),
        .dtg       (dtg),
        .moe       (moe),
        .ois       (ois[1]),
        .ccmr_q    (ccmr1_q),
        .ccr_q     (ccr1_q),
        .cap_lvl   (cap_lvl1),
        .level     (level[1]),
        .sel       (sel[1]),
        .chg       (chg[1]),
        .gate      (gate[1]),
        .pin_cap   (pin_cap[1]),
        .ccf_set   (ccf_set[1]),
        .ccf_rdclr (ccf_rdclr[1]),
        .ovc_set   (ovc_set[1]),
        .oref_q    (oref[1]),
        .pwm       (pwm[1])
    );

    gen_timer_chan u_chan2 (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .wr_ccmr   (wr_ccmr2),
        .wr_ccr    (wr_ccr2),
        .rd_ccr    (rd_ccr2),
        .sw_evt    (sw_cc[2]),
        .wdata     (PWDATA),
        .lock      (lock),
        .ccpc      (ccpc),
        .ovc       (stat_q[6]),
        .cnt       (cnt_q),
        .dir       (dir),
        .tick      (tick),
        .upd       (upd),
        .com       (com),
        .smp_tick  (smp_tick),
        .cap_pin   (cap_i[2]),
        .level_x   (level[3]),
        .oref_x    (oref[3]),
        .dtg       (dtg),
        .moe       (moe),
        .ois       (ois[2]),
        .ccmr_q    (ccmr2_q),
        .ccr_q     (ccr2_q),
        .cap_lvl   (cap_lvl2),
        .level     (level[2]),
        .sel       (sel[2]),
        .chg       (chg[2]),
        .gate      (gate[2]),
        .pin_cap   (pin_cap[2]),
        .ccf_set   (ccf_set[2]),
        .ccf_rdclr (ccf_rdclr[2]),
        .ovc_set   (ovc_set[2]),
        .oref_q    (oref[2]),
        .pwm       (pwm[2])
    );

    gen_timer_chan u_chan3 (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .wr_ccmr   (wr_ccmr3),
        .wr_ccr    (wr_ccr3),
        .rd_ccr    (rd_ccr3),
        .sw_evt    (sw_cc[3]),
        .wdata     (PWDATA),
        .lock      (lock),
        .ccpc      (ccpc),
        .ovc       (stat_q[7]),
        .cnt       (cnt_q),
        .dir       (dir),
        .tick      (tick),
        .upd       (upd),
        .com       (com),
        .smp_tick  (smp_tick),
        .cap_pin   (cap_i[3]),
        .level_x   (level[2]),
        .oref_x    (oref[2]),
        .dtg       (dtg),
        .moe       (moe),
        .ois       (ois[3]),
        .ccmr_q    (ccmr3_q),
        .ccr_q     (ccr3_q),
        .cap_lvl   (cap_lvl3),
        .level     (level[3]),
        .sel       (sel[3]),
        .chg       (chg[3]),
        .gate      (gate[3]),
        .pin_cap   (pin_cap[3]),
        .ccf_set   (ccf_set[3]),
        .ccf_rdclr (ccf_rdclr[3]),
        .ovc_set   (ovc_set[3]),
        .oref_q    (oref[3]),
        .pwm       (pwm[3])
    );

    //-------------------------------------------------------------------------
    // Flags and interrupt.
    //-------------------------------------------------------------------------
    wire [12:0] ien_q;
    wire        irq;

    gen_timer_flags u_flags (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .wr_stat   (wr_stat),
        .wr_ien    (wr_ien),
        .wdata     (PWDATA[12:0]),
        .ccf_set   (ccf_set),
        .ccf_rdclr (ccf_rdclr),
        .ovc_set   (ovc_set),
        .uif_set   (uif_set),
        .tif_set   (trig),
        .bif_set   (bif_set),
        .qef_set   (qef_set),
        .comf_set  (com),
        .stat_q    (stat_q),
        .ien_q     (ien_q),
        .irq       (irq)
    );

    //-------------------------------------------------------------------------
    // Read mux: purely combinational on the word address.
    //-------------------------------------------------------------------------
    wire [14:0] caps_q = {cap_lvl3, 1'b0, cap_lvl2, 1'b0, cap_lvl1, 1'b0, cap_lvl0};

    reg [31:0] rdata;

    always @(*) begin
        case (word)
            W_CTRL:  rdata = {13'd0, ctrl_q};
            W_STAT:  rdata = {19'd0, stat_q};
            W_IEN:   rdata = {19'd0, ien_q};
            W_MIS:   rdata = {19'd0, stat_q & ien_q};
            W_EVT:   rdata = 32'd0;
            W_CNT:   rdata = cnt_q;
            W_PSC:   rdata = {16'd0, psc_q};
            W_ARR:   rdata = arr_q;
            W_RCR:   rdata = {24'd0, rcr_q};
            W_PINS:  rdata = {28'd0, level};
            W_BKDT:  rdata = {15'd0, bkdt_q};
            W_CAPS:  rdata = {17'd0, caps_q};
            W_CCMR0: rdata = {14'd0, ccmr0_q};
            W_CCMR1: rdata = {14'd0, ccmr1_q};
            W_CCMR2: rdata = {14'd0, ccmr2_q};
            W_CCMR3: rdata = {14'd0, ccmr3_q};
            W_CCR0:  rdata = ccr0_q;
            W_CCR1:  rdata = ccr1_q;
            W_CCR2:  rdata = ccr2_q;
            W_CCR3:  rdata = ccr3_q;
            default: rdata = 32'd0;
        endcase
    end

    //-------------------------------------------------------------------------
    // Outputs.
    //-------------------------------------------------------------------------
    assign PRDATA = rdata;
    assign PREADY = 1'b1;
    assign pwm_o  = pwm;
    assign IRQ    = irq;

endmodule
