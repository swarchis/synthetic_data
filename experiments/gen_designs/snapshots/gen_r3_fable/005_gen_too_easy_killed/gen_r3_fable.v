//=============================================================================
// gen_r3_fable.v
//
// gen_timer - general-purpose 32-bit timer with an APB3 slave interface
//
//   * 32-bit up / down / center-aligned counter behind a 16-bit prescaler
//   * prescaler, auto-reload and compare values have preload registers that
//     are transferred to the working (active) registers at the update event
//   * 8-bit repetition counter: an update event every (RCR + 1) counter wraps
//   * trigger controller: the pin capture of a selectable channel or a
//     software trigger can start the counter, restart it and clock the
//     prescaler; the selected input level can gate the prescaler
//   * 4 capture/compare channels
//       compare : frozen, set / clear / toggle on match, forced level,
//                 PWM mode 1 and 2, output mode preloaded with the compare
//                 value; the capture input can clear the output reference
//                 until the next update event
//       capture : two-flop synchroniser, consecutive-sample digital filter,
//                 own or paired input, rising / falling / both edges,
//                 /1 /2 /4 /8 event prescaler, 4-word capture FIFO with a
//                 flag watermark; an overcapture either blocks the FIFO
//                 until its flag is cleared or overwrites the oldest word
//   * output stage per channel pair: optional complementary outputs with
//     dead time, polarity, idle level, registered pins
//   * main output enable removed by a fault (filtered pin of channel 3 or
//     software), restored by software or automatically at an update event
//   * write-once configuration lock
//   * software update, trigger, fault, capture/compare and FIFO flush events
//   * one-pulse mode
//   * sticky write-1-to-clear flags, interrupt enables and a registered
//     interrupt request
//
// Module list
//   gen_timer_sync    two-flop synchroniser
//   gen_timer_filter  consecutive-sample digital filter
//   gen_timer_capin   capture input conditioning (sync, filter, edge, prescale)
//   gen_timer_fifo    4-word capture FIFO
//   gen_timer_base    time base: control registers, trigger controller,
//                     prescaler, counter, update event
//   gen_timer_chan    one capture/compare channel
//   gen_timer_pair    output stage of a channel pair: dead time and pins
//   gen_timer_prot    dead-time / fault / lock register, main output enable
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
//   pin -> synchroniser -> filter -+-> level (to PINS, the paired channel
//                                  |          and the fault input)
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
    input  wire       xsel,       // 1: use the paired channel input
    input  wire       level_x,    // filtered level of the paired channel
    input  wire [1:0] edge_sel,   // [0] rising edges, [1] falling edges
    input  wire [1:0] icpsc,      // capture every 1 / 2 / 4 / 8 selected edges
    input  wire       armed,
    output wire       level,      // filtered pin level
    output wire       sel,        // selected level (own or paired)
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
    assign sel   = det_in;
    assign fire  = armed & edge_hit & ev_last;

endmodule


//-----------------------------------------------------------------------------
// Capture FIFO: four 32-bit words.
//
// The caller qualifies push, pop and drop.  A drop goes with a push into the
// full FIFO: the oldest word is given up, so the read position moves on and
// the fill level stays.  A clear empties the FIFO and wins over everything
// else in the same cycle; the pushed word is still written to the store.
// The output is the word at the read position whether or not the FIFO holds
// anything.
//-----------------------------------------------------------------------------
module gen_timer_fifo (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        clr,
    input  wire        push,
    input  wire        pop,
    input  wire        drop,
    input  wire [31:0] din,
    output wire [31:0] dout,
    output wire [2:0]  level
);

    reg [31:0] word0;
    reg [31:0] word1;
    reg [31:0] word2;
    reg [31:0] word3;
    reg [1:0]  wr_pos;
    reg [1:0]  rd_pos;
    reg [2:0]  count;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            word0 <= 32'd0;
            word1 <= 32'd0;
            word2 <= 32'd0;
            word3 <= 32'd0;
        end else if (push) begin
            case (wr_pos)
                2'd0:    word0 <= din;
                2'd1:    word1 <= din;
                2'd2:    word2 <= din;
                default: word3 <= din;
            endcase
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wr_pos <= 2'd0;
            rd_pos <= 2'd0;
            count  <= 3'd0;
        end else if (clr) begin
            wr_pos <= 2'd0;
            rd_pos <= 2'd0;
            count  <= 3'd0;
        end else begin
            if (push) begin
                wr_pos <= wr_pos + 2'd1;
            end
            if (pop | drop) begin
                rd_pos <= rd_pos + 2'd1;
            end
            if (push & ~pop & ~drop) begin
                count <= count + 3'd1;
            end else if (pop & ~push) begin
                count <= count - 3'd1;
            end
        end
    end

    reg [31:0] head;

    always @(*) begin
        case (rd_pos)
            2'd0:    head = word0;
            2'd1:    head = word1;
            2'd2:    head = word2;
            default: head = word3;
        endcase
    end

    assign dout  = head;
    assign level = count;

endmodule


//-----------------------------------------------------------------------------
// Time base.
//
// Holds the control register, the trigger controller, the prescaler (preload,
// active value, counter), the auto-reload register (preload, active value),
// the repetition counter and the 32-bit counter.  Produces the count tick,
// the trigger and the update event for the rest of the block.
//-----------------------------------------------------------------------------
module gen_timer_base (
    input  wire        clk,
    input  wire        rst_n,
    // register write strobes, taken at the clock edge
    input  wire        wr_ctrl,
    input  wire        wr_smc,
    input  wire        wr_cnt,
    input  wire        wr_psc,
    input  wire        wr_arr,
    input  wire        wr_rcr,
    input  wire        sw_upd,     // software update request (EVT.UG)
    input  wire        sw_trg,     // software trigger request (EVT.TG)
    input  wire [31:0] wdata,
    // trigger channel: its pin capture and its selected input level
    input  wire        trig_pin,
    input  wire        trig_lvl,
    // register read-back
    output wire [9:0]  ctrl_q,
    output wire [6:0]  smc_q,
    output wire [31:0] cnt_q,
    output wire [15:0] psc_q,
    output wire [31:0] arr_q,
    output wire [7:0]  rcr_q,
    // to the channels, the output stage and the flags
    output wire        tick,       // counter advances at this edge
    output wire        upd,        // update event at this edge
    output wire        uif_set,
    output wire        trig        // trigger at this edge
);

    // Control register fields.
    reg        cen;
    reg        opm;
    reg        dir;
    reg [1:0]  cms;
    reg        arpe;
    reg        udis;
    reg        urs;
    reg [1:0]  fdiv;

    // Trigger controller fields.
    reg [1:0]  tsel;
    reg        tstart;
    reg        trst;
    reg        tgate;
    reg        tclk;
    reg        tinv;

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

    wire center = (cms != 2'd0);

    //-------------------------------------------------------------------------
    // Trigger controller.  The trigger is the pin capture of the selected
    // channel or a software request.  It can start the counter, restart it
    // and, in external clock mode, be the only thing that steps the
    // prescaler.  The gate holds the prescaler while the selected input is at
    // the inactive level.
    //-------------------------------------------------------------------------
    assign trig = trig_pin | sw_trg;

    wire gate_open = ~tgate | (trig_lvl ^ tinv);
    wire presc_en  = cen & gate_open & (~tclk | trig);
    wire trg_start = trig & tstart;
    wire restart   = sw_upd | (trig & trst);

    //-------------------------------------------------------------------------
    // Count tick and wrap detection (all from the present register values).
    //-------------------------------------------------------------------------
    wire presc_end = (psc_cnt == psc_act);

    assign tick = presc_en & presc_end;

    wire at_top  = (cnt == arr_act);
    wire at_zero = (cnt == 32'd0);
    wire ovf     = tick & ~dir & at_top;
    wire unf     = tick & dir & at_zero;
    wire wrap    = ovf | unf;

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
    // Control register.  A bus write wins over the hardware changes of CEN.
    // A trigger start wins over a one-pulse stop, so a trigger that arrives
    // on the last edge of a pulse starts the next one.  The alignment mode
    // can only be changed while the counter is stopped.
    //-------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cen  <= 1'b0;
            opm  <= 1'b0;
            cms  <= 2'd0;
            arpe <= 1'b0;
            udis <= 1'b0;
            urs  <= 1'b0;
            fdiv <= 2'd0;
        end else if (wr_ctrl) begin
            cen  <= wdata[0];
            opm  <= wdata[1];
            if (!cen) begin
                cms <= wdata[4:3];
            end
            arpe <= wdata[5];
            udis <= wdata[6];
            urs  <= wdata[7];
            fdiv <= wdata[9:8];
        end else if (trg_start) begin
            cen <= 1'b1;
        end else if (upd & opm) begin
            cen <= 1'b0;
        end
    end

    // Direction.  Software owns the bit in edge-aligned mode; in the
    // center-aligned modes it belongs to the counter and writes are ignored.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            dir <= 1'b0;
        end else if (!center) begin
            if (wr_ctrl) begin
                dir <= wdata[2];
            end
        end else if (restart) begin
            dir <= 1'b0;
        end else if (wrap) begin
            dir <= ~dir;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tsel   <= 2'd0;
            tstart <= 1'b0;
            trst   <= 1'b0;
            tgate  <= 1'b0;
            tclk   <= 1'b0;
            tinv   <= 1'b0;
        end else if (wr_smc) begin
            tsel   <= wdata[1:0];
            tstart <= wdata[2];
            trst   <= wdata[3];
            tgate  <= wdata[4];
            tclk   <= wdata[5];
            tinv   <= wdata[6];
        end
    end

    //-------------------------------------------------------------------------
    // Prescaler.  The counter only steps while the timer is enabled, the gate
    // is open and (in external clock mode) a trigger arrives; otherwise it
    // keeps its value.  A restart clears it.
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
        end else if (presc_en) begin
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
        if (!dir) begin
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

    wire [31:0] cnt_init = (center | ~dir) ? 32'd0 : reload;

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
    assign ctrl_q = {fdiv, urs, udis, arpe, cms, dir, opm, cen};
    assign smc_q  = {tinv, tclk, tgate, trst, tstart, tsel};
    assign cnt_q  = cnt;
    assign psc_q  = psc;
    assign arr_q  = arr;
    assign rcr_q  = rcr;

endmodule


//-----------------------------------------------------------------------------
// One capture/compare channel.
//
// Compare mode (CCS = 0): CCR is the preload of the active compare value.  A
// match is taken on the count tick that finds the counter equal to the active
// value.  The output reference follows the active output mode, which is
// preloaded together with the compare value; the selected capture input can
// clear the reference, and it then stays clear until the next update event.
//
// Capture mode (CCS = 1): a capture event (pin edge through the input
// conditioning, or software) pushes the counter into the FIFO.  Reading CCR
// returns the oldest word and pops it.  The FIFO is held empty in compare
// mode.
//-----------------------------------------------------------------------------
module gen_timer_chan (
    input  wire        clk,
    input  wire        rst_n,
    // register access
    input  wire        wr_ccmr,
    input  wire        wr_ccr,
    input  wire        rd_ccr,
    input  wire        sw_evt,     // software capture/compare event (EVT.CCG)
    input  wire        sw_flush,   // software FIFO flush (EVT.CFL)
    input  wire [31:0] wdata,
    input  wire [1:0]  lock,       // configuration lock level
    input  wire        ovc,        // overcapture flag of this channel
    // time base
    input  wire [31:0] cnt,
    input  wire        dir,
    input  wire [1:0]  cms,
    input  wire        tick,
    input  wire        upd,
    // capture input
    input  wire        smp_tick,
    input  wire        cap_pin,
    input  wire        level_x,    // filtered level of the paired channel
    // register read-back
    output wire [20:0] ccmr_q,
    output wire [31:0] ccr_q,      // compare preload, or FIFO word in capture mode
    output wire [2:0]  fifo_lvl,
    // status
    output wire        level,      // filtered capture input
    output wire        sel,        // selected capture input
    output wire        pin_cap,    // pin capture taken at this edge
    output wire        ccf_set,    // channel flag set request
    output wire        ccf_clr,    // FIFO read that releases the channel flag
    output wire        ovc_set,    // capture lost at this edge
    // to the output stage
    output wire        oref
);

    // Mode register fields.
    reg        cce;
    reg        ccs;
    reg        pol;
    reg        ois;
    reg [2:0]  ocm;
    reg        ccpe;
    reg        occe;
    reg        icx;
    reg [1:0]  eds;
    reg [1:0]  icpsc;
    reg [1:0]  icw;
    reg [3:0]  icf;
    reg        fovw;

    // Configuration lock.  It only protects a channel that is in compare
    // mode: level 2 and up freeze the mode select, the polarity and the idle
    // level, level 3 also the output mode and the preload and clear enables.
    // The mode select can in any case only be changed while the channel is
    // disabled.
    wire prot_pin  = lock[1] & ~ccs;
    wire prot_mode = lock[1] & lock[0] & ~ccs;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cce   <= 1'b0;
            ccs   <= 1'b0;
            pol   <= 1'b0;
            ois   <= 1'b0;
            ocm   <= 3'd0;
            ccpe  <= 1'b0;
            occe  <= 1'b0;
            icx   <= 1'b0;
            eds   <= 2'd0;
            icpsc <= 2'd0;
            icw   <= 2'd0;
            icf   <= 4'd0;
            fovw  <= 1'b0;
        end else if (wr_ccmr) begin
            cce <= wdata[0];
            if (!prot_pin) begin
                if (!cce) begin
                    ccs <= wdata[1];
                end
                pol <= wdata[2];
                ois <= wdata[3];
            end
            if (!prot_mode) begin
                ocm  <= wdata[6:4];
                ccpe <= wdata[7];
                occe <= wdata[8];
            end
            icx   <= wdata[9];
            eds   <= wdata[11:10];
            icpsc <= wdata[13:12];
            icw   <= wdata[15:14];
            icf   <= wdata[19:16];
            fovw  <= wdata[20];
        end
    end

    assign ccmr_q = {fovw, icf, icw, icpsc, eds, icx, occe, ccpe, ocm, ois, pol, ccs, cce};

    //-------------------------------------------------------------------------
    // Capture input.
    //-------------------------------------------------------------------------
    wire armed = cce & ccs;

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
        .fire     (pin_cap)
    );

    //-------------------------------------------------------------------------
    // Capture FIFO.  Without overwrite a capture is kept when there is room
    // and no overcapture is pending; otherwise it is lost.  With overwrite
    // every capture is kept, and one that finds the FIFO full and not being
    // read pushes the oldest word out.  Both cases raise the overcapture
    // flag.  The channel flag is raised by the kept capture that takes the
    // fill level above the watermark, and released by the read that takes it
    // back.
    //-------------------------------------------------------------------------
    wire       sw_cap  = sw_evt & ccs;
    wire       cap_evt = pin_cap | sw_cap;

    wire [2:0]  lvl;
    wire [31:0] fifo_q;

    wire       fifo_full  = (lvl == 3'd4);
    wire       fifo_empty = (lvl == 3'd0);
    wire       cap_keep   = cap_evt & (fovw | (~fifo_full & ~ovc));
    wire       cap_lost   = cap_evt & ~fovw & (fifo_full | ovc);
    wire       fifo_pop   = rd_ccr & ccs & ~fifo_empty;
    wire       cap_over   = cap_keep & fifo_full & ~fifo_pop;
    wire       fifo_clr   = ~ccs | sw_flush;

    gen_timer_fifo u_fifo (
        .clk   (clk),
        .rst_n (rst_n),
        .clr   (fifo_clr),
        .push  (cap_keep),
        .pop   (fifo_pop),
        .drop  (cap_over),
        .din   (cnt),
        .dout  (fifo_q),
        .level (lvl)
    );

    wire [2:0] mark     = {1'b0, icw};
    wire       cap_flag = cap_keep & (lvl >= mark);

    assign ccf_clr  = rd_ccr & ccs & (lvl <= (mark + 3'd1));
    assign ovc_set  = cap_lost | cap_over;
    assign fifo_lvl = lvl;

    //-------------------------------------------------------------------------
    // Compare.  In the center-aligned modes the channel flag can be limited
    // to matches found while counting down (CMS 1) or up (CMS 2).
    //-------------------------------------------------------------------------
    reg [31:0] ccr;        // CCR register: compare preload
    reg [31:0] ccr_act;    // compare value in use

    wire match      = tick & ~ccs & (cnt == ccr_act);
    wire skip_up    = (cms == 2'd1) & ~dir;
    wire skip_down  = (cms == 2'd2) & dir;
    wire match_flag = match & ~skip_up & ~skip_down;
    wire sw_cmp     = sw_evt & ~ccs;

    assign ccf_set = cap_flag | match_flag | sw_cmp;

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

    assign ccr_q = ccs ? fifo_q : ccr;

    // Output mode in use.  It follows the same preload scheme as the compare
    // value: written straight through without preload, otherwise taken from
    // the mode register at the update event.
    reg [2:0] ocm_act;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ocm_act <= 3'd0;
        end else if (wr_ccmr & ~prot_mode & ~ccpe) begin
            ocm_act <= wdata[6:4];
        end else if (upd & ~ccs & ccpe) begin
            ocm_act <= ocm;
        end
    end

    //-------------------------------------------------------------------------
    // Reference clear.  A high level on the selected capture input clears the
    // output reference and sets a hold that keeps it clear until the next
    // update event.
    //-------------------------------------------------------------------------
    reg clr_hold;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            clr_hold <= 1'b0;
        end else if (~ccs & occe & sel) begin
            clr_hold <= 1'b1;
        end else if (upd) begin
            clr_hold <= 1'b0;
        end
    end

    wire ref_clr = occe & (sel | clr_hold);

    //-------------------------------------------------------------------------
    // Output reference.
    //   PWM compare: counting up the channel is on below the compare value,
    //   counting down it is on up to and including the compare value.
    //   The forced modes win over the reference clear.
    //-------------------------------------------------------------------------
    reg  oref_r;

    wire pwm_cmp = dir ? (cnt <= ccr_act) : (cnt < ccr_act);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            oref_r <= 1'b0;
        end else if (!ccs) begin
            if (ocm_act == 3'd4) begin
                oref_r <= 1'b0;
            end else if (ocm_act == 3'd5) begin
                oref_r <= 1'b1;
            end else if (ref_clr) begin
                oref_r <= 1'b0;
            end else begin
                case (ocm_act)
                    3'd1: begin
                        if (match) begin
                            oref_r <= 1'b1;
                        end
                    end
                    3'd2: begin
                        if (match) begin
                            oref_r <= 1'b0;
                        end
                    end
                    3'd3: begin
                        if (match) begin
                            oref_r <= ~oref_r;
                        end
                    end
                    3'd6: begin
                        oref_r <= pwm_cmp;
                    end
                    3'd7: begin
                        oref_r <= ~pwm_cmp;
                    end
                    default: begin
                        oref_r <= oref_r;
                    end
                endcase
            end
        end
    end

    assign oref = oref_r;

endmodule


//-----------------------------------------------------------------------------
// Output stage of a channel pair (channels 0/1 or 2/3).
//
// Dead-time generator: break-before-make switch between a main and a
// complementary drive, both made from the reference of the even channel.
// When the reference leaves the side that is on, that side goes off at once
// and the other side comes on dt cycles later (at once for dt = 0), taking
// the level the reference has by then.  The generator always runs; its
// outputs are only used in complementary mode.
//
// Pin registers: a pin is low unless its channel is an enabled compare
// channel; without the main output enable it shows the idle level.
//-----------------------------------------------------------------------------
module gen_timer_pair (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       cpl,        // complementary mode
    input  wire [7:0] dt,         // dead time in clock cycles
    input  wire       moe,        // main output enable
    input  wire       ref_a,      // output reference of the even channel
    input  wire       ref_b,      // output reference of the odd channel
    input  wire [3:0] cfg_a,      // {OIS, POL, CCS, CCE} of the even channel
    input  wire [3:0] cfg_b,      // {OIS, POL, CCS, CCE} of the odd channel
    output wire       pwm_a,
    output wire       pwm_b
);

    reg       main_on;
    reg       comp_on;
    reg [7:0] dead_cnt;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            main_on  <= 1'b0;
            comp_on  <= 1'b0;
            dead_cnt <= 8'd0;
        end else if (main_on & ~ref_a) begin
            main_on <= 1'b0;
            if (dt == 8'd0) begin
                comp_on <= 1'b1;
            end else begin
                dead_cnt <= dt;
            end
        end else if (comp_on & ref_a) begin
            comp_on <= 1'b0;
            if (dt == 8'd0) begin
                main_on <= 1'b1;
            end else begin
                dead_cnt <= dt;
            end
        end else if (~main_on & ~comp_on) begin
            if (dead_cnt > 8'd1) begin
                dead_cnt <= dead_cnt - 8'd1;
            end else begin
                dead_cnt <= 8'd0;
                main_on  <= ref_a;
                comp_on  <= ~ref_a;
            end
        end
    end

    wire drv_a = cpl ? main_on : ref_a;
    wire drv_b = cpl ? comp_on : ref_b;

    wire out_a = cfg_a[0] & ~cfg_a[1];
    wire out_b = cfg_b[0] & ~cfg_b[1];

    reg pwm_a_r;
    reg pwm_b_r;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pwm_a_r <= 1'b0;
        end else if (!out_a) begin
            pwm_a_r <= 1'b0;
        end else if (!moe) begin
            pwm_a_r <= cfg_a[3];
        end else begin
            pwm_a_r <= drv_a ^ cfg_a[2];
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pwm_b_r <= 1'b0;
        end else if (!out_b) begin
            pwm_b_r <= 1'b0;
        end else if (!moe) begin
            pwm_b_r <= cfg_b[3];
        end else begin
            pwm_b_r <= drv_b ^ cfg_b[2];
        end
    end

    assign pwm_a = pwm_a_r;
    assign pwm_b = pwm_b_r;

endmodule


//-----------------------------------------------------------------------------
// Dead-time / fault / lock register and main output enable.
//
//   bdt[7:0]   DT    dead time
//   bdt[9:8]   CPL   complementary mode of pair 0 and pair 1
//   bdt[10]    BKE   fault input enable
//   bdt[11]    BKP   fault input active level
//   bdt[12]    AOE   automatic output enable
//   bdt[13]    MOE   main output enable
//   bdt[15:14] LOCK  configuration lock level, write-once
//
// A fault (the enabled fault input at its active level, or a software
// request) removes MOE and wins over everything else.  Software can write
// MOE at any lock level; with AOE an update event sets it again.
//-----------------------------------------------------------------------------
module gen_timer_prot (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        wr_bdt,
    input  wire [15:0] wdata,
    input  wire        sw_brk,     // software fault request (EVT.BG)
    input  wire        flt_pin,    // filtered level of the fault pin
    input  wire        upd,        // update event at this edge
    output wire [15:0] bdt_q,
    output wire        fault       // fault event at this edge
);

    reg [7:0] dt;
    reg [1:0] cpl;
    reg       bke;
    reg       bkp;
    reg       aoe;
    reg       moe;
    reg [1:0] lock;

    wire unlocked = (lock == 2'd0);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            dt   <= 8'd0;
            cpl  <= 2'd0;
            bke  <= 1'b0;
            bkp  <= 1'b0;
            aoe  <= 1'b0;
            lock <= 2'd0;
        end else if (wr_bdt & unlocked) begin
            dt   <= wdata[7:0];
            cpl  <= wdata[9:8];
            bke  <= wdata[10];
            bkp  <= wdata[11];
            aoe  <= wdata[12];
            lock <= wdata[15:14];
        end
    end

    assign fault = (bke & (flt_pin == bkp)) | sw_brk;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            moe <= 1'b0;
        end else if (fault) begin
            moe <= 1'b0;
        end else if (wr_bdt) begin
            moe <= wdata[13];
        end else if (upd & aoe) begin
            moe <= 1'b1;
        end
    end

    assign bdt_q = {lock, moe, aoe, bkp, bke, cpl, dt};

endmodule


//-----------------------------------------------------------------------------
// Status flags, interrupt enables and interrupt request.
//
//   stat[3:0] CCF  channel capture/compare flags
//   stat[7:4] OVC  overcapture flags
//   stat[8]   UIF  update flag
//   stat[9]   TIF  trigger flag
//   stat[10]  BIF  fault flag
//
// Flags are sticky.  A set request wins over a clear in the same cycle.
//-----------------------------------------------------------------------------
module gen_timer_flags (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        wr_stat,
    input  wire        wr_ien,
    input  wire [10:0] wdata,
    input  wire [3:0]  ccf_set,
    input  wire [3:0]  ccf_rdclr,  // capture FIFO read releases the flag
    input  wire [3:0]  ovc_set,
    input  wire        uif_set,
    input  wire        tif_set,
    input  wire        bif_set,
    output wire [10:0] stat_q,
    output wire [10:0] ien_q,
    output wire        irq
);

    reg [3:0]  ccf;
    reg [3:0]  ovc;
    reg        uif;
    reg        tif;
    reg        bif;
    reg [10:0] ien;
    reg        irq_r;

    wire [10:0] w1c     = {11{wr_stat}} & wdata;
    wire [3:0]  ccf_clr = w1c[3:0] | ccf_rdclr;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ccf <= 4'd0;
            ovc <= 4'd0;
            uif <= 1'b0;
            tif <= 1'b0;
            bif <= 1'b0;
        end else begin
            ccf <= ccf_set | (ccf & ~ccf_clr);
            ovc <= ovc_set | (ovc & ~w1c[7:4]);
            uif <= uif_set | (uif & ~w1c[8]);
            tif <= tif_set | (tif & ~w1c[9]);
            bif <= bif_set | (bif & ~w1c[10]);
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ien <= 11'd0;
        end else if (wr_ien) begin
            ien <= wdata;
        end
    end

    assign stat_q = {bif, tif, uif, ovc, ccf};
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
module gen_timer_dut (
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
    localparam [9:0] W_SMC   = 10'd10;   // 0x28
    localparam [9:0] W_BDT   = 10'd11;   // 0x2C
    localparam [9:0] W_CCMR0 = 10'd12;   // 0x30
    localparam [9:0] W_CCMR1 = 10'd13;   // 0x34
    localparam [9:0] W_CCMR2 = 10'd14;   // 0x38
    localparam [9:0] W_CCMR3 = 10'd15;   // 0x3C
    localparam [9:0] W_CCR0  = 10'd16;   // 0x40
    localparam [9:0] W_CCR1  = 10'd17;   // 0x44
    localparam [9:0] W_CCR2  = 10'd18;   // 0x48
    localparam [9:0] W_CCR3  = 10'd19;   // 0x4C
    localparam [9:0] W_CSTAT = 10'd20;   // 0x50

    wire wr_ctrl  = apb_wr & (word == W_CTRL);
    wire wr_stat  = apb_wr & (word == W_STAT);
    wire wr_ien   = apb_wr & (word == W_IEN);
    wire wr_evt   = apb_wr & (word == W_EVT);
    wire wr_cnt   = apb_wr & (word == W_CNT);
    wire wr_psc   = apb_wr & (word == W_PSC);
    wire wr_arr   = apb_wr & (word == W_ARR);
    wire wr_rcr   = apb_wr & (word == W_RCR);
    wire wr_smc   = apb_wr & (word == W_SMC);
    wire wr_bdt   = apb_wr & (word == W_BDT);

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
    wire [3:0] sw_fl  = {4{wr_evt}} & PWDATA[7:4];
    wire       sw_upd = wr_evt & PWDATA[8];
    wire       sw_trg = wr_evt & PWDATA[9];
    wire       sw_brk = wr_evt & PWDATA[10];

    //-------------------------------------------------------------------------
    // Time base.  Its trigger input is the channel selected by SMC.TSEL.
    //-------------------------------------------------------------------------
    wire [9:0]  ctrl_q;
    wire [6:0]  smc_q;
    wire [31:0] cnt_q;
    wire [15:0] psc_q;
    wire [31:0] arr_q;
    wire [7:0]  rcr_q;
    wire        tick;
    wire        upd;
    wire        uif_set;
    wire        trig;
    wire [3:0]  pin_cap;
    wire [3:0]  sel;

    wire        dir  = ctrl_q[2];
    wire [1:0]  cms  = ctrl_q[4:3];
    wire [1:0]  fdiv = ctrl_q[9:8];
    wire [1:0]  tsel = smc_q[1:0];

    wire        trig_pin = pin_cap[tsel];
    wire        trig_lvl = sel[tsel];

    wire        unused_ok = &{1'b0, PADDR[31:12], PADDR[1:0]};

    gen_timer_base u_base (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .wr_ctrl  (wr_ctrl),
        .wr_smc   (wr_smc),
        .wr_cnt   (wr_cnt),
        .wr_psc   (wr_psc),
        .wr_arr   (wr_arr),
        .wr_rcr   (wr_rcr),
        .sw_upd   (sw_upd),
        .sw_trg   (sw_trg),
        .wdata    (PWDATA),
        .trig_pin (trig_pin),
        .trig_lvl (trig_lvl),
        .ctrl_q   (ctrl_q),
        .smc_q    (smc_q),
        .cnt_q    (cnt_q),
        .psc_q    (psc_q),
        .arr_q    (arr_q),
        .rcr_q    (rcr_q),
        .tick     (tick),
        .upd      (upd),
        .uif_set  (uif_set),
        .trig     (trig)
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
    // Dead-time / fault / lock register.  The fault pin is the filtered
    // capture input of channel 3.
    //-------------------------------------------------------------------------
    wire [15:0] bdt_q;
    wire        fault;
    wire [3:0]  level;

    wire [7:0]  dt   = bdt_q[7:0];
    wire [1:0]  cpl  = bdt_q[9:8];
    wire        moe  = bdt_q[13];
    wire [1:0]  lock = bdt_q[15:14];

    gen_timer_prot u_prot (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .wr_bdt  (wr_bdt),
        .wdata   (PWDATA[15:0]),
        .sw_brk  (sw_brk),
        .flt_pin (level[3]),
        .upd     (upd),
        .bdt_q   (bdt_q),
        .fault   (fault)
    );

    //-------------------------------------------------------------------------
    // Channels.  Channels 0/1 and 2/3 are pairs: each can use the filtered
    // input of its partner.
    //-------------------------------------------------------------------------
    wire [20:0] ccmr0_q;
    wire [20:0] ccmr1_q;
    wire [20:0] ccmr2_q;
    wire [20:0] ccmr3_q;
    wire [31:0] ccr0_q;
    wire [31:0] ccr1_q;
    wire [31:0] ccr2_q;
    wire [31:0] ccr3_q;
    wire [2:0]  lvl0;
    wire [2:0]  lvl1;
    wire [2:0]  lvl2;
    wire [2:0]  lvl3;
    wire [3:0]  ccf_set;
    wire [3:0]  ccf_rdclr;
    wire [3:0]  ovc_set;
    wire [3:0]  oref;
    wire [10:0] stat_q;

    gen_timer_chan u_chan0 (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .wr_ccmr  (wr_ccmr0),
        .wr_ccr   (wr_ccr0),
        .rd_ccr   (rd_ccr0),
        .sw_evt   (sw_cc[0]),
        .sw_flush (sw_fl[0]),
        .wdata    (PWDATA),
        .lock     (lock),
        .ovc      (stat_q[4]),
        .cnt      (cnt_q),
        .dir      (dir),
        .cms      (cms),
        .tick     (tick),
        .upd      (upd),
        .smp_tick (smp_tick),
        .cap_pin  (cap_i[0]),
        .level_x  (level[1]),
        .ccmr_q   (ccmr0_q),
        .ccr_q    (ccr0_q),
        .fifo_lvl (lvl0),
        .level    (level[0]),
        .sel      (sel[0]),
        .pin_cap  (pin_cap[0]),
        .ccf_set  (ccf_set[0]),
        .ccf_clr  (ccf_rdclr[0]),
        .ovc_set  (ovc_set[0]),
        .oref     (oref[0])
    );

    gen_timer_chan u_chan1 (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .wr_ccmr  (wr_ccmr1),
        .wr_ccr   (wr_ccr1),
        .rd_ccr   (rd_ccr1),
        .sw_evt   (sw_cc[1]),
        .sw_flush (sw_fl[1]),
        .wdata    (PWDATA),
        .lock     (lock),
        .ovc      (stat_q[5]),
        .cnt      (cnt_q),
        .dir      (dir),
        .cms      (cms),
        .tick     (tick),
        .upd      (upd),
        .smp_tick (smp_tick),
        .cap_pin  (cap_i[1]),
        .level_x  (level[0]),
        .ccmr_q   (ccmr1_q),
        .ccr_q    (ccr1_q),
        .fifo_lvl (lvl1),
        .level    (level[1]),
        .sel      (sel[1]),
        .pin_cap  (pin_cap[1]),
        .ccf_set  (ccf_set[1]),
        .ccf_clr  (ccf_rdclr[1]),
        .ovc_set  (ovc_set[1]),
        .oref     (oref[1])
    );

    gen_timer_chan u_chan2 (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .wr_ccmr  (wr_ccmr2),
        .wr_ccr   (wr_ccr2),
        .rd_ccr   (rd_ccr2),
        .sw_evt   (sw_cc[2]),
        .sw_flush (sw_fl[2]),
        .wdata    (PWDATA),
        .lock     (lock),
        .ovc      (stat_q[6]),
        .cnt      (cnt_q),
        .dir      (dir),
        .cms      (cms),
        .tick     (tick),
        .upd      (upd),
        .smp_tick (smp_tick),
        .cap_pin  (cap_i[2]),
        .level_x  (level[3]),
        .ccmr_q   (ccmr2_q),
        .ccr_q    (ccr2_q),
        .fifo_lvl (lvl2),
        .level    (level[2]),
        .sel      (sel[2]),
        .pin_cap  (pin_cap[2]),
        .ccf_set  (ccf_set[2]),
        .ccf_clr  (ccf_rdclr[2]),
        .ovc_set  (ovc_set[2]),
        .oref     (oref[2])
    );

    gen_timer_chan u_chan3 (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .wr_ccmr  (wr_ccmr3),
        .wr_ccr   (wr_ccr3),
        .rd_ccr   (rd_ccr3),
        .sw_evt   (sw_cc[3]),
        .sw_flush (sw_fl[3]),
        .wdata    (PWDATA),
        .lock     (lock),
        .ovc      (stat_q[7]),
        .cnt      (cnt_q),
        .dir      (dir),
        .cms      (cms),
        .tick     (tick),
        .upd      (upd),
        .smp_tick (smp_tick),
        .cap_pin  (cap_i[3]),
        .level_x  (level[2]),
        .ccmr_q   (ccmr3_q),
        .ccr_q    (ccr3_q),
        .fifo_lvl (lvl3),
        .level    (level[3]),
        .sel      (sel[3]),
        .pin_cap  (pin_cap[3]),
        .ccf_set  (ccf_set[3]),
        .ccf_clr  (ccf_rdclr[3]),
        .ovc_set  (ovc_set[3]),
        .oref     (oref[3])
    );

    //-------------------------------------------------------------------------
    // Output stages, one per channel pair.
    //-------------------------------------------------------------------------
    wire [3:0] pwm;

    gen_timer_pair u_pair0 (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .cpl   (cpl[0]),
        .dt    (dt),
        .moe   (moe),
        .ref_a (oref[0]),
        .ref_b (oref[1]),
        .cfg_a (ccmr0_q[3:0]),
        .cfg_b (ccmr1_q[3:0]),
        .pwm_a (pwm[0]),
        .pwm_b (pwm[1])
    );

    gen_timer_pair u_pair1 (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .cpl   (cpl[1]),
        .dt    (dt),
        .moe   (moe),
        .ref_a (oref[2]),
        .ref_b (oref[3]),
        .cfg_a (ccmr2_q[3:0]),
        .cfg_b (ccmr3_q[3:0]),
        .pwm_a (pwm[2]),
        .pwm_b (pwm[3])
    );

    //-------------------------------------------------------------------------
    // Flags and interrupt.
    //-------------------------------------------------------------------------
    wire [10:0] ien_q;
    wire        irq;

    gen_timer_flags u_flags (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .wr_stat   (wr_stat),
        .wr_ien    (wr_ien),
        .wdata     (PWDATA[10:0]),
        .ccf_set   (ccf_set),
        .ccf_rdclr (ccf_rdclr),
        .ovc_set   (ovc_set),
        .uif_set   (uif_set),
        .tif_set   (trig),
        .bif_set   (fault),
        .stat_q    (stat_q),
        .ien_q     (ien_q),
        .irq       (irq)
    );

    //-------------------------------------------------------------------------
    // Read mux: purely combinational on the word address.
    //-------------------------------------------------------------------------
    reg [31:0] rdata;

    always @(*) begin
        case (word)
            W_CTRL:  rdata = {22'd0, ctrl_q};
            W_STAT:  rdata = {21'd0, stat_q};
            W_IEN:   rdata = {21'd0, ien_q};
            W_MIS:   rdata = {21'd0, stat_q & ien_q};
            W_EVT:   rdata = 32'd0;
            W_CNT:   rdata = cnt_q;
            W_PSC:   rdata = {16'd0, psc_q};
            W_ARR:   rdata = arr_q;
            W_RCR:   rdata = {24'd0, rcr_q};
            W_PINS:  rdata = {28'd0, level};
            W_SMC:   rdata = {25'd0, smc_q};
            W_BDT:   rdata = {16'd0, bdt_q};
            W_CCMR0: rdata = {11'd0, ccmr0_q};
            W_CCMR1: rdata = {11'd0, ccmr1_q};
            W_CCMR2: rdata = {11'd0, ccmr2_q};
            W_CCMR3: rdata = {11'd0, ccmr3_q};
            W_CCR0:  rdata = ccr0_q;
            W_CCR1:  rdata = ccr1_q;
            W_CCR2:  rdata = ccr2_q;
            W_CCR3:  rdata = ccr3_q;
            W_CSTAT: rdata = {17'd0, lvl3, 1'b0, lvl2, 1'b0, lvl1, 1'b0, lvl0};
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
//@@HARNESS-BEGIN  temporary equivalence harness, not part of the design:
// a reference model transcribed from spec.md and a wrapper that turns every
// difference between the model and the design into X on the outputs.
module gen_timer_refch #(parameter [1:0] N = 2'd0) (
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        wr,
    input  wire        rd,
    input  wire [9:0]  off,
    input  wire [31:0] D,
    input  wire        pin,
    input  wire        sample,
    input  wire        flt_m,
    input  wire        ovc,
    input  wire [1:0]  LOCK,
    input  wire [31:0] CNT,
    input  wire        DIR,
    input  wire [1:0]  CMS,
    input  wire        tick,
    input  wire        uev,
    output wire [20:0] CCMR,
    output wire [31:0] ccr_rd,
    output wire [2:0]  LVLo,
    output wire        FLTo,
    output wire        Xo,
    output wire        pincap,
    output wire        ccf_set,
    output wire        ccf_clr,
    output wire        ovc_set,
    output wire        REFo
);
    reg [20:0] M;
    reg [31:0] PRE, ACT, W0, W1, W2, W3;
    reg        S1, SYN, FLT, PREV, REF, RCL;
    reg [3:0]  FCNT;
    reg [2:0]  EVC, LVL, OCMA;
    reg [1:0]  WP, RP;

    wire       CCE   = M[0];
    wire       CCS   = M[1];
    wire [2:0] OCM   = M[6:4];
    wire       CCPE  = M[7];
    wire       OCCE  = M[8];
    wire       ICX   = M[9];
    wire [1:0] ICPSC = M[13:12];
    wire [1:0] ICW   = M[15:14];
    wire [3:0] ICF   = M[19:16];
    wire       FOVW  = M[20];
    wire       lock2 = (LOCK >= 2'd2) & ~CCS;
    wire       lock3 = (LOCK == 2'd3) & ~CCS;

    wire wr_evt  = wr & (off == 10'd4);
    wire wr_ccmr = wr & (off == {8'd3, N});
    wire wr_ccr  = wr & (off == {8'd4, N});
    wire rd_ccr  = rd & (off == {8'd4, N});

    wire X      = ICX ? flt_m : FLT;
    wire sedge  = (X & ~PREV & M[10]) | (~X & PREV & M[11]);
    wire armed  = CCE & CCS;
    wire pscok  = (ICPSC == 2'd0) | ((ICPSC == 2'd1) & EVC[0]) |
                  ((ICPSC == 2'd2) & (EVC[1:0] == 2'd3)) | ((ICPSC == 2'd3) & (EVC == 3'd7));
    wire swcap  = wr_evt & D[N] & CCS;
    wire capev  = pincap | swcap;
    wire room   = FOVW | ((LVL < 3'd4) & ~ovc);
    wire stored = capev & room;
    wire lost   = capev & ~room;
    wire pop    = rd_ccr & CCS & (LVL != 3'd0);
    wire ovrun  = stored & (LVL == 3'd4) & ~pop;
    wire flush  = wr_evt & D[{1'b1, N}];
    wire cmatch = tick & ~CCS & (CNT == ACT);
    wire noflag = ((CMS == 2'd1) & ~DIR) | ((CMS == 2'd2) & DIR);
    wire P      = (~DIR & (CNT < ACT)) | (DIR & (CNT <= ACT));
    wire [2:0] wmark = {1'b0, ICW};
    wire [31:0] Wrp  = (RP == 2'd0) ? W0 : (RP == 2'd1) ? W1 : (RP == 2'd2) ? W2 : W3;

    assign pincap  = armed & sedge & pscok;
    assign ccf_set = (cmatch & ~noflag) | (stored & (LVL >= wmark)) | (wr_evt & D[N] & ~CCS);
    assign ccf_clr = rd_ccr & CCS & (LVL <= (wmark + 3'd1));
    assign ovc_set = lost | ovrun;
    assign CCMR    = M;
    assign ccr_rd  = CCS ? Wrp : PRE;
    assign LVLo    = LVL;
    assign FLTo    = FLT;
    assign Xo      = X;
    assign REFo    = REF;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            M <= 21'd0; PRE <= 32'd0; ACT <= 32'd0; OCMA <= 3'd0;
            W0 <= 32'd0; W1 <= 32'd0; W2 <= 32'd0; W3 <= 32'd0;
            S1 <= 1'b0; SYN <= 1'b0; FLT <= 1'b0; PREV <= 1'b0; REF <= 1'b0; RCL <= 1'b0;
            FCNT <= 4'd0; EVC <= 3'd0; LVL <= 3'd0; WP <= 2'd0; RP <= 2'd0;
        end else begin
            if (wr_ccmr) begin
                M[0]    <= D[0];
                M[20:9] <= D[20:9];
                if (~CCE & ~lock2) M[1] <= D[1];
                if (~lock2) M[3:2] <= D[3:2];
                if (~lock3) M[8:4] <= D[8:4];
            end
            if (wr_ccr & ~CCS) PRE <= D;
            if (wr_ccr & ~CCS & ~CCPE) ACT <= D;
            else if (uev & ~CCS & CCPE) ACT <= PRE;
            if (wr_ccmr & ~CCPE & ~lock3) OCMA <= D[6:4];
            else if (uev & ~CCS & CCPE) OCMA <= OCM;
            S1  <= pin;
            SYN <= S1;
            if (sample) begin
                if (SYN == FLT) FCNT <= 4'd0;
                else if (FCNT >= ICF) begin FLT <= SYN; FCNT <= 4'd0; end
                else FCNT <= FCNT + 4'd1;
            end
            PREV <= X;
            if (!armed) EVC <= 3'd0;
            else if (sedge) EVC <= EVC + 3'd1;
            if (stored) begin
                if (WP == 2'd0) W0 <= CNT;
                if (WP == 2'd1) W1 <= CNT;
                if (WP == 2'd2) W2 <= CNT;
                if (WP == 2'd3) W3 <= CNT;
            end
            if (~CCS | flush) begin
                WP <= 2'd0; RP <= 2'd0; LVL <= 3'd0;
            end else begin
                if (stored) WP <= WP + 2'd1;
                if (pop | ovrun) RP <= RP + 2'd1;
                if (stored & ~ovrun & ~pop) LVL <= LVL + 3'd1;
                if (pop & ~stored) LVL <= LVL - 3'd1;
            end
            if (~CCS & OCCE & X) RCL <= 1'b1;
            else if (uev) RCL <= 1'b0;
            if (~CCS) begin
                if (OCMA == 3'd4) REF <= 1'b0;
                else if (OCMA == 3'd5) REF <= 1'b1;
                else if (OCCE & (X | RCL)) REF <= 1'b0;
                else if (OCMA == 3'd1) begin if (cmatch) REF <= 1'b1; end
                else if (OCMA == 3'd2) begin if (cmatch) REF <= 1'b0; end
                else if (OCMA == 3'd3) begin if (cmatch) REF <= ~REF; end
                else if (OCMA == 3'd6) REF <= P;
                else if (OCMA == 3'd7) REF <= ~P;
            end
        end
    end
endmodule

module gen_timer_ref (
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    input  wire [31:0] PADDR,
    input  wire [31:0] PWDATA,
    output reg  [31:0] PRDATA,
    input  wire [3:0]  cap_i,
    output reg  [3:0]  pwm_o,
    output reg         IRQ
);
    wire        wr  = PSEL & PENABLE & PWRITE;
    wire        rd  = PSEL & PENABLE & ~PWRITE;
    wire [9:0]  off = PADDR[11:2];
    wire [31:0] D   = PWDATA;
    wire        unused_ok = &{1'b0, PADDR[31:12], PADDR[1:0]};

    reg [9:0]  CTRL;
    reg [10:0] STAT, IEN;
    reg [31:0] CNT, ARR, ARR_A;
    reg [15:0] PSC, BDT, PSC_A, PCNT;
    reg [7:0]  RCR, RCNT, DTC0, DTC1;
    reg [6:0]  SMC;
    reg [2:0]  FDC;
    reg [1:0]  MAIN, COMP;

    wire       CEN    = CTRL[0];
    wire       OPM    = CTRL[1];
    wire       DIR    = CTRL[2];
    wire [1:0] CMS    = CTRL[4:3];
    wire       ARPE   = CTRL[5];
    wire       UDIS   = CTRL[6];
    wire       URS    = CTRL[7];
    wire [1:0] FDIV   = CTRL[9:8];
    wire [1:0] TSEL   = SMC[1:0];
    wire       TSTART = SMC[2];
    wire       TRST   = SMC[3];
    wire       TGATE  = SMC[4];
    wire       TCLK   = SMC[5];
    wire       TINV   = SMC[6];
    wire [7:0] DT     = BDT[7:0];
    wire [1:0] CPL    = BDT[9:8];
    wire       BKE    = BDT[10];
    wire       BKP    = BDT[11];
    wire       AOE    = BDT[12];
    wire       MOE    = BDT[13];
    wire [1:0] LOCK   = BDT[15:14];

    wire [3:0]  FLT;
    wire [3:0]  X;
    wire [3:0]  pincap;
    wire [3:0]  ccf_set;
    wire [3:0]  ccf_clr;
    wire [3:0]  ovc_set;
    wire [3:0]  REF;
    wire [20:0] M0, M1, M2, M3;
    wire [31:0] R0, R1, R2, R3;
    wire [2:0]  L0, L1, L2, L3;

    wire wr_evt  = wr & (off == 10'd4);
    wire trigger = pincap[TSEL] | (wr_evt & D[9]);
    wire gate    = ~TGATE | (X[TSEL] != TINV);
    wire pstep   = CEN & gate & (~TCLK | trigger);
    wire tick    = pstep & (PCNT == PSC_A);
    wire ovf     = tick & ~DIR & (CNT == ARR_A);
    wire unf     = tick & DIR & (CNT == 32'd0);
    wire pend    = (ovf | unf) & (RCNT == 8'd0);
    wire swupd   = wr_evt & D[8];
    wire restart = swupd | (trigger & TRST);
    wire uev     = (pend | restart) & ~UDIS;
    wire [31:0] RLD = (uev & ARPE) ? ARR : ARR_A;
    wire sample  = (FDIV == 2'd0) | ((FDIV == 2'd1) & ~FDC[0]) |
                   ((FDIV == 2'd2) & (FDC[1:0] == 2'd0)) | ((FDIV == 2'd3) & (FDC == 3'd0));
    wire fault   = (BKE & (FLT[3] == BKP)) | (wr_evt & D[10]);
    wire edgeal  = (CMS == 2'd0);
    wire [10:0] w1c = (wr & (off == 10'd1)) ? D[10:0] : 11'd0;

    gen_timer_refch #(.N(2'd0)) c0 (PCLK, PRESETn, wr, rd, off, D, cap_i[0], sample, FLT[1], STAT[4], LOCK, CNT, DIR, CMS,
        tick, uev, M0, R0, L0, FLT[0], X[0], pincap[0], ccf_set[0], ccf_clr[0], ovc_set[0], REF[0]);
    gen_timer_refch #(.N(2'd1)) c1 (PCLK, PRESETn, wr, rd, off, D, cap_i[1], sample, FLT[0], STAT[5], LOCK, CNT, DIR, CMS,
        tick, uev, M1, R1, L1, FLT[1], X[1], pincap[1], ccf_set[1], ccf_clr[1], ovc_set[1], REF[1]);
    gen_timer_refch #(.N(2'd2)) c2 (PCLK, PRESETn, wr, rd, off, D, cap_i[2], sample, FLT[3], STAT[6], LOCK, CNT, DIR, CMS,
        tick, uev, M2, R2, L2, FLT[2], X[2], pincap[2], ccf_set[2], ccf_clr[2], ovc_set[2], REF[2]);
    gen_timer_refch #(.N(2'd3)) c3 (PCLK, PRESETn, wr, rd, off, D, cap_i[3], sample, FLT[2], STAT[7], LOCK, CNT, DIR, CMS,
        tick, uev, M3, R3, L3, FLT[3], X[3], pincap[3], ccf_set[3], ccf_clr[3], ovc_set[3], REF[3]);

    wire [3:0] CCE = {M3[0], M2[0], M1[0], M0[0]};
    wire [3:0] CCS = {M3[1], M2[1], M1[1], M0[1]};
    wire [3:0] POL = {M3[2], M2[2], M1[2], M0[2]};
    wire [3:0] OIS = {M3[3], M2[3], M1[3], M0[3]};
    wire [3:0] DRV = {CPL[1] ? COMP[1] : REF[3], CPL[1] ? MAIN[1] : REF[2],
                      CPL[0] ? COMP[0] : REF[1], CPL[0] ? MAIN[0] : REF[0]};

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            CTRL <= 10'd0; STAT <= 11'd0; IEN <= 11'd0; CNT <= 32'd0; PSC <= 16'd0;
            ARR <= 32'hFFFFFFFF; RCR <= 8'd0; SMC <= 7'd0; BDT <= 16'd0;
            PSC_A <= 16'd0; PCNT <= 16'd0; ARR_A <= 32'hFFFFFFFF; RCNT <= 8'd0; FDC <= 3'd0;
            MAIN <= 2'd0; COMP <= 2'd0; DTC0 <= 8'd0; DTC1 <= 8'd0; pwm_o <= 4'd0; IRQ <= 1'b0;
        end else begin
            FDC <= FDC + 3'd1;
            if (restart) PCNT <= 16'd0;
            else if (pstep) PCNT <= (PCNT == PSC_A) ? 16'd0 : (PCNT + 16'd1);
            if (uev) PSC_A <= PSC;
            if (wr & (off == 10'd6)) PSC <= D[15:0];
            if (wr & (off == 10'd7) & ~ARPE) ARR_A <= D;
            else if (uev & ARPE) ARR_A <= ARR;
            if (wr & (off == 10'd7)) ARR <= D;
            if (restart) RCNT <= RCR;
            else if (ovf | unf) RCNT <= (RCNT == 8'd0) ? RCR : (RCNT - 8'd1);
            if (wr & (off == 10'd8)) RCR <= D[7:0];
            if (wr & (off == 10'd5)) CNT <= D;
            else if (restart) CNT <= (~edgeal | ~DIR) ? 32'd0 : RLD;
            else if (tick) begin
                if (~DIR) CNT <= (CNT == ARR_A) ? (edgeal ? 32'd0 : (CNT - 32'd1)) : (CNT + 32'd1);
                else CNT <= (CNT == 32'd0) ? (edgeal ? RLD : 32'd1) : (CNT - 32'd1);
            end
            if (wr & (off == 10'd0)) begin
                CTRL[9:5] <= D[9:5];
                CTRL[1]   <= D[1];
                if (~CEN) CTRL[4:3] <= D[4:3];
            end
            if (wr & (off == 10'd0) & edgeal) CTRL[2] <= D[2];
            else if (~edgeal & restart) CTRL[2] <= 1'b0;
            else if (~edgeal & (ovf | unf)) CTRL[2] <= ~DIR;
            if (wr & (off == 10'd0)) CTRL[0] <= D[0];
            else if (trigger & TSTART) CTRL[0] <= 1'b1;
            else if (uev & OPM) CTRL[0] <= 1'b0;
            if (wr & (off == 10'd10)) SMC <= D[6:0];
            if (wr & (off == 10'd11) & (LOCK == 2'd0)) begin
                BDT[15:14] <= D[15:14];
                BDT[12:0]  <= D[12:0];
            end
            if (fault) BDT[13] <= 1'b0;
            else if (wr & (off == 10'd11)) BDT[13] <= D[13];
            else if (uev & AOE) BDT[13] <= 1'b1;
            STAT[3:0] <= ccf_set | (STAT[3:0] & ~(w1c[3:0] | ccf_clr));
            STAT[7:4] <= ovc_set | (STAT[7:4] & ~w1c[7:4]);
            STAT[8]   <= (uev & (pend | ~URS)) | (STAT[8] & ~w1c[8]);
            STAT[9]   <= trigger | (STAT[9] & ~w1c[9]);
            STAT[10]  <= fault | (STAT[10] & ~w1c[10]);
            if (wr & (off == 10'd2)) IEN <= D[10:0];
            IRQ <= |(STAT & IEN);
            // dead-time generator, pair 0
            if (MAIN[0] & ~REF[0]) begin
                MAIN[0] <= 1'b0;
                if (DT == 8'd0) COMP[0] <= 1'b1; else DTC0 <= DT;
            end else if (COMP[0] & REF[0]) begin
                COMP[0] <= 1'b0;
                if (DT == 8'd0) MAIN[0] <= 1'b1; else DTC0 <= DT;
            end else if (~MAIN[0] & ~COMP[0]) begin
                if (DTC0 > 8'd1) DTC0 <= DTC0 - 8'd1;
                else begin DTC0 <= 8'd0; MAIN[0] <= REF[0]; COMP[0] <= ~REF[0]; end
            end
            // dead-time generator, pair 1
            if (MAIN[1] & ~REF[2]) begin
                MAIN[1] <= 1'b0;
                if (DT == 8'd0) COMP[1] <= 1'b1; else DTC1 <= DT;
            end else if (COMP[1] & REF[2]) begin
                COMP[1] <= 1'b0;
                if (DT == 8'd0) MAIN[1] <= 1'b1; else DTC1 <= DT;
            end else if (~MAIN[1] & ~COMP[1]) begin
                if (DTC1 > 8'd1) DTC1 <= DTC1 - 8'd1;
                else begin DTC1 <= 8'd0; MAIN[1] <= REF[2]; COMP[1] <= ~REF[2]; end
            end
            // pins
            pwm_o[0] <= (~CCE[0] | CCS[0]) ? 1'b0 : (~MOE ? OIS[0] : (DRV[0] ^ POL[0]));
            pwm_o[1] <= (~CCE[1] | CCS[1]) ? 1'b0 : (~MOE ? OIS[1] : (DRV[1] ^ POL[1]));
            pwm_o[2] <= (~CCE[2] | CCS[2]) ? 1'b0 : (~MOE ? OIS[2] : (DRV[2] ^ POL[2]));
            pwm_o[3] <= (~CCE[3] | CCS[3]) ? 1'b0 : (~MOE ? OIS[3] : (DRV[3] ^ POL[3]));
        end
    end

    always @(*) begin
        case (off)
            10'd0:   PRDATA = {22'd0, CTRL};
            10'd1:   PRDATA = {21'd0, STAT};
            10'd2:   PRDATA = {21'd0, IEN};
            10'd3:   PRDATA = {21'd0, STAT & IEN};
            10'd5:   PRDATA = CNT;
            10'd6:   PRDATA = {16'd0, PSC};
            10'd7:   PRDATA = ARR;
            10'd8:   PRDATA = {24'd0, RCR};
            10'd9:   PRDATA = {28'd0, FLT};
            10'd10:  PRDATA = {25'd0, SMC};
            10'd11:  PRDATA = {16'd0, BDT};
            10'd12:  PRDATA = {11'd0, M0};
            10'd13:  PRDATA = {11'd0, M1};
            10'd14:  PRDATA = {11'd0, M2};
            10'd15:  PRDATA = {11'd0, M3};
            10'd16:  PRDATA = R0;
            10'd17:  PRDATA = R1;
            10'd18:  PRDATA = R2;
            10'd19:  PRDATA = R3;
            10'd20:  PRDATA = {17'd0, L3, 1'b0, L2, 1'b0, L1, 1'b0, L0};
            default: PRDATA = 32'd0;
        endcase
    end
endmodule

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
    wire [31:0] d_rdata;
    wire [31:0] r_rdata;
    wire [3:0]  d_pwm;
    wire [3:0]  r_pwm;
    wire        d_irq;
    wire        r_irq;

    gen_timer_dut u_dut (PCLK, PRESETn, PSEL, PENABLE, PWRITE, PADDR, PWDATA, d_rdata, PREADY, cap_i, d_pwm, d_irq);
    gen_timer_ref u_ref (PCLK, PRESETn, PSEL, PENABLE, PWRITE, PADDR, PWDATA, r_rdata, cap_i, r_pwm, r_irq);

    wire [31:0] rd_mark = (d_rdata != r_rdata) ? (32'd1 << PADDR[6:2]) : 32'd0;

    assign PRDATA = d_rdata ^ (rd_mark & 32'hxxxxxxxx);
    assign pwm_o  = d_pwm ^ ((d_pwm ^ r_pwm) & 4'bxxxx);
    assign IRQ    = d_irq ^ ((d_irq ^ r_irq) & 1'bx);
endmodule
//@@HARNESS-END
