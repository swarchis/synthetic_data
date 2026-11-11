//=============================================================================
// gen_r3_fable.v
//
// gen_timer - general-purpose 32-bit timer with an APB3 slave interface
//
//   * 32-bit up / down / center-aligned counter behind a 16-bit prescaler
//   * prescaler, auto-reload, compare values and output controls have preload
//     registers that are transferred to the working (active) registers at the
//     update event
//   * 8-bit repetition counter: an update event every (RCR + 1) counter wraps
//   * slave mode controller: trigger input with polarity and prescaler;
//     reset, gated, start, external clock and quadrature encoder modes
//   * 4 capture/compare channels
//       compare : frozen, set / clear / toggle on match, forced level,
//                 PWM mode 1 and 2, asymmetric PWM, output clear from the
//                 trigger level, combination with or complement of the
//                 paired channel, dead time, polarity, registered pin
//       capture : two-flop synchroniser, consecutive-sample digital filter,
//                 own input, paired input or trigger level, rising / falling
//                 / both edges, /1 /2 /4 /8 event prescaler, 4-entry capture
//                 FIFO with optional overwrite
//   * output protection: break input, main output enable with automatic
//     re-enable at the update event, idle levels, write-once lock
//   * software update, trigger, break and capture/compare events
//   * one-pulse mode
//   * sticky write-1-to-clear flags with overcapture detection, interrupt
//     enables and a registered interrupt request
//
// Module list
//   gen_timer_sync    two-flop synchroniser
//   gen_timer_filter  consecutive-sample digital filter
//   gen_timer_capin   capture input conditioning (sync, filter, edge, prescale)
//   gen_timer_fifo    capture FIFO / compare preload storage
//   gen_timer_smc     slave mode controller: trigger, clock select, encoder
//   gen_timer_base    time base: control register, prescaler, counter, update
//   gen_timer_prot    output protection: break, main output enable, lock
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
//   pin -> synchroniser -> filter -+-> level (to PINS, the paired channel,
//                                  |          the trigger, encoder and break)
//           paired channel level --+-> select -> edge detector -> prescaler
//                  trigger level --+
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
    input  wire [1:0] xsel,       // edge detector input: own, paired, trigger, none
    input  wire       level_x,    // filtered level of the paired channel
    input  wire       trg_lvl,    // trigger level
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

    // Edge detector on the selected level.
    reg det_in;
    reg det_prev;

    always @(*) begin
        case (xsel)
            2'd0:    det_in = pin_f;
            2'd1:    det_in = level_x;
            2'd2:    det_in = trg_lvl;
            default: det_in = 1'b0;
        endcase
    end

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
// Capture FIFO / compare preload storage for one channel.
//
// Four 32-bit entries.  In capture mode (run = 1) a capture request stores the
// counter at the write pointer, and a read of the capture register releases
// the entry at the read pointer unless the FIFO is empty.  A capture request
// on a full FIFO is dropped (ovw = 0) or replaces the oldest entry (ovw = 1).
// In compare mode (run = 0) the pointers are held at zero and entry 0 is the
// compare preload register, written from the bus.
//-----------------------------------------------------------------------------
module gen_timer_fifo (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        run,        // channel is in capture mode
    input  wire        ovw,        // overwrite the oldest entry when full
    input  wire        push_req,   // capture event (only raised in capture mode)
    input  wire        pop_req,    // bus read of the capture register
    input  wire        wr0,        // bus write of entry 0 (compare mode)
    input  wire [31:0] wdata,
    input  wire [31:0] cnt,
    output wire [31:0] rdata,      // register read value
    output wire [31:0] entry0,     // compare preload value
    output wire [2:0]  level,
    output wire        over        // a capture is lost at this edge
);

    reg [31:0] mem0;
    reg [31:0] mem1;
    reg [31:0] mem2;
    reg [31:0] mem3;
    reg [1:0]  wptr;
    reg [1:0]  rptr;
    reg [2:0]  count;

    wire empty = (count == 3'd0);
    wire full  = (count == 3'd4);

    // A pop of an empty FIFO is ignored.  A push into a full FIFO is ignored
    // without overwrite, even when a pop makes room at the same edge.  With
    // overwrite it goes into the slot of the oldest entry: that entry is
    // either popped at this edge or dropped unread.
    wire push = push_req & (~full | ovw);
    wire pop  = pop_req & ~empty;
    wire drop = push & full & ~pop;

    assign over = push_req & full & ~(ovw & pop);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wptr  <= 2'd0;
            rptr  <= 2'd0;
            count <= 3'd0;
        end else if (!run) begin
            wptr  <= 2'd0;
            rptr  <= 2'd0;
            count <= 3'd0;
        end else begin
            if (push) begin
                wptr <= wptr + 2'd1;
            end
            if (pop | drop) begin
                rptr <= rptr + 2'd1;
            end
            if (push & ~pop & ~full) begin
                count <= count + 3'd1;
            end else if (pop & ~push) begin
                count <= count - 3'd1;
            end
        end
    end

    // Storage.  Entries keep their contents when the pointers are cleared.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            mem0 <= 32'd0;
        end else if (push & (wptr == 2'd0)) begin
            mem0 <= cnt;
        end else if (wr0) begin
            mem0 <= wdata;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            mem1 <= 32'd0;
        end else if (push & (wptr == 2'd1)) begin
            mem1 <= cnt;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            mem2 <= 32'd0;
        end else if (push & (wptr == 2'd2)) begin
            mem2 <= cnt;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            mem3 <= 32'd0;
        end else if (push & (wptr == 2'd3)) begin
            mem3 <= cnt;
        end
    end

    reg [31:0] head;

    always @(*) begin
        case (rptr)
            2'd0:    head = mem0;
            2'd1:    head = mem1;
            2'd2:    head = mem2;
            default: head = mem3;
        endcase
    end

    assign rdata  = run ? head : mem0;
    assign entry0 = mem0;
    assign level  = count;

endmodule


//-----------------------------------------------------------------------------
// Slave mode controller.
//
// Holds the SMC register.  Makes the trigger (selected filtered input, optional
// inversion, rising edge, /1 /2 /4 /8 prescaler, or a software request), the
// quadrature decoder on inputs 0 and 1, and from them the clock enable of the
// prescaler and the trigger actions on the time base.
//-----------------------------------------------------------------------------
module gen_timer_smc (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       wr_smc,
    input  wire [7:0] wdata,
    input  wire       sw_trg,     // software trigger (EVT.TG)
    input  wire [3:0] level,      // filtered capture inputs
    output wire [7:0] smc_q,
    output wire       trg_level,  // trigger level, after selection and polarity
    output wire       trg_evt,    // trigger event at this edge
    output wire       clk_evt,    // prescaler clock enable at this edge
    output wire       trg_rst,    // the trigger restarts the counter
    output wire       trg_start,  // the trigger sets the counter enable
    output wire       enc,        // encoder mode
    output wire       qstep,      // quadrature step at this edge
    output wire       qdir,       // direction of that step, 1 = down
    output wire       qerr        // quadrature error at this edge
);

    localparam [2:0] SMS_RESET   = 3'd1;
    localparam [2:0] SMS_GATED   = 3'd2;
    localparam [2:0] SMS_START   = 3'd3;
    localparam [2:0] SMS_RSTART  = 3'd4;
    localparam [2:0] SMS_EXTCLK  = 3'd5;
    localparam [2:0] SMS_ENCODER = 3'd6;
    localparam [2:0] SMS_ENCIDX  = 3'd7;

    reg [2:0] sms;
    reg       tinv;
    reg [1:0] tsel;
    reg [1:0] tps;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sms  <= 3'd0;
            tinv <= 1'b0;
            tsel <= 2'd0;
            tps  <= 2'd0;
        end else if (wr_smc) begin
            sms  <= wdata[2:0];
            tinv <= wdata[3];
            tsel <= wdata[5:4];
            tps  <= wdata[7:6];
        end
    end

    assign smc_q = {tps, tsel, tinv, sms};

    //-------------------------------------------------------------------------
    // Trigger input: selected level, polarity, rising-edge detector.
    //-------------------------------------------------------------------------
    reg trg_in;

    always @(*) begin
        case (tsel)
            2'd0:    trg_in = level[0];
            2'd1:    trg_in = level[1];
            2'd2:    trg_in = level[2];
            default: trg_in = level[3];
        endcase
    end

    wire trg_lvl = trg_in ^ tinv;
    reg  trg_prev;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            trg_prev <= 1'b0;
        end else begin
            trg_prev <= trg_lvl;
        end
    end

    wire trg_edge = trg_lvl & ~trg_prev;

    assign trg_level = trg_lvl;

    //-------------------------------------------------------------------------
    // Trigger prescaler: modulo-8 edge counter that never stops; an edge is
    // let through when it finds the low tps bits all ones.  A software
    // trigger is not prescaled.
    //-------------------------------------------------------------------------
    reg [2:0] tpcnt;
    reg [2:0] tpmask;

    always @(*) begin
        case (tps)
            2'd0:    tpmask = 3'b000;
            2'd1:    tpmask = 3'b001;
            2'd2:    tpmask = 3'b011;
            default: tpmask = 3'b111;
        endcase
    end

    wire tp_last = ((tpcnt & tpmask) == tpmask);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tpcnt <= 3'd0;
        end else if (trg_edge) begin
            tpcnt <= tpcnt + 3'd1;
        end
    end

    assign trg_evt = (trg_edge & tp_last) | sw_trg;

    //-------------------------------------------------------------------------
    // Quadrature decoder on filtered inputs 0 (A) and 1 (B).  A change of one
    // input is a step; A leading B counts up.  Both inputs changing at once is
    // an error and no step.
    //-------------------------------------------------------------------------
    reg qa_prev;
    reg qb_prev;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            qa_prev <= 1'b0;
            qb_prev <= 1'b0;
        end else begin
            qa_prev <= level[0];
            qb_prev <= level[1];
        end
    end

    wire qa_chg = level[0] ^ qa_prev;
    wire qb_chg = level[1] ^ qb_prev;

    assign enc   = (sms == SMS_ENCODER) | (sms == SMS_ENCIDX);
    assign qstep = qa_chg ^ qb_chg;
    assign qdir  = qa_chg ? (level[0] == level[1]) : (level[0] != level[1]);
    assign qerr  = enc & qa_chg & qb_chg;

    //-------------------------------------------------------------------------
    // Clock enable of the prescaler and trigger actions, by slave mode.  In
    // the second encoder mode the trigger is the index: it restarts the count.
    //-------------------------------------------------------------------------
    reg clk_sel;

    always @(*) begin
        case (sms)
            SMS_GATED:   clk_sel = trg_lvl;
            SMS_EXTCLK:  clk_sel = trg_evt;
            SMS_ENCODER: clk_sel = qstep;
            SMS_ENCIDX:  clk_sel = qstep;
            default:     clk_sel = 1'b1;
        endcase
    end

    wire rst_mode = (sms == SMS_RESET) | (sms == SMS_RSTART) | (sms == SMS_ENCIDX);

    assign clk_evt   = clk_sel;
    assign trg_rst   = trg_evt & rst_mode;
    assign trg_start = trg_evt & ((sms == SMS_START) | (sms == SMS_RSTART));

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
    // slave mode controller
    input  wire        clk_evt,
    input  wire        trg_rst,
    input  wire        trg_start,
    input  wire        enc,
    input  wire        qstep,
    input  wire        qdir,
    // register read-back
    output wire [10:0] ctrl_q,
    output wire [31:0] cnt_q,
    output wire [15:0] psc_q,
    output wire [31:0] arr_q,
    output wire [7:0]  rcr_q,
    // to the channels, the protection and the flags
    output wire        tick,       // counter advances at this edge
    output wire        dir,        // direction register, 1 = down
    output wire        cdir,       // direction of the count at this edge
    output wire        upd,        // update event at this edge
    output wire        uif_set,
    output wire [1:0]  cms,
    output wire        ocpe,
    output wire [1:0]  fdiv
);

    // Control register fields.
    reg        cen;
    reg        opm;
    reg        dir_r;
    reg [1:0]  cms_r;
    reg        arpe;
    reg        udis;
    reg        urs;
    reg [1:0]  fdiv_r;
    reg        ocpe_r;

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
    // In encoder mode the count direction comes from the quadrature step that
    // makes the tick, otherwise from the direction register.
    //-------------------------------------------------------------------------
    wire center    = (cms_r != 2'd0);
    wire presc_end = (psc_cnt == psc_act);

    assign tick = cen & clk_evt & presc_end;
    assign cdir = enc ? qdir : dir_r;

    wire at_top  = (cnt == arr_act);
    wire at_zero = (cnt == 32'd0);
    wire ovf     = tick & ~cdir & at_top;
    wire unf     = tick & cdir & at_zero;
    wire wrap    = ovf | unf;

    // A software update and, in the reset modes, a trigger restart the count.
    wire restart = sw_upd | trg_rst;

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
    // Control register.  CEN and DIR are also changed by hardware and have
    // their own rules below.
    //-------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            opm    <= 1'b0;
            cms_r  <= 2'd0;
            arpe   <= 1'b0;
            udis   <= 1'b0;
            urs    <= 1'b0;
            fdiv_r <= 2'd0;
            ocpe_r <= 1'b0;
        end else if (wr_ctrl) begin
            opm    <= wdata[1];
            cms_r  <= wdata[4:3];
            arpe   <= wdata[5];
            udis   <= wdata[6];
            urs    <= wdata[7];
            fdiv_r <= wdata[9:8];
            ocpe_r <= wdata[10];
        end
    end

    // Counter enable.  A bus write wins.  A trigger start wins over a
    // one-pulse stop, so a trigger that arrives on the last edge of a pulse
    // starts the next one.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cen <= 1'b0;
        end else if (wr_ctrl) begin
            cen <= wdata[0];
        end else if (trg_start) begin
            cen <= 1'b1;
        end else if (upd & opm) begin
            cen <= 1'b0;
        end
    end

    // Direction.  Software owns it only in edge-aligned mode without the
    // encoder; the encoder sets it at every step, center-aligned counting
    // turns it around at each end.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            dir_r <= 1'b0;
        end else if (wr_ctrl & ~center & ~enc) begin
            dir_r <= wdata[2];
        end else if (enc & qstep) begin
            dir_r <= qdir;
        end else if (center & restart) begin
            dir_r <= 1'b0;
        end else if (center & wrap) begin
            dir_r <= ~dir_r;
        end
    end

    //-------------------------------------------------------------------------
    // Prescaler.  The counter advances on clock events while the timer is
    // enabled and keeps its value otherwise.  A restart clears it.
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
        end else if (cen & clk_evt) begin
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
    assign ctrl_q = {ocpe_r, fdiv_r, urs, udis, arpe, cms_r, dir_r, opm, cen};
    assign cnt_q  = cnt;
    assign psc_q  = psc;
    assign arr_q  = arr;
    assign rcr_q  = rcr;
    assign dir    = dir_r;
    assign cms    = cms_r;
    assign ocpe   = ocpe_r;
    assign fdiv   = fdiv_r;

endmodule


//-----------------------------------------------------------------------------
// Output protection.
//
// Holds the BRK register.  A break (the break input at its active level while
// enabled, or a software request) clears the main output enable; it comes back
// by a bus write or, with automatic output enable, at the update event, but
// only after the break flag has been cleared.  The lock field can be written
// once after reset and then freezes the protection settings here and, at the
// higher levels, output settings of the channels.  The register also holds
// the dead time used by the pin stage of the channels.
//-----------------------------------------------------------------------------
module gen_timer_prot (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        wr_brk,
    input  wire [13:0] wdata,
    input  wire        sw_brk,     // software break (EVT.BG)
    input  wire        brk_pin,    // filtered level of capture input 3
    input  wire        bif,        // break flag still pending
    input  wire        upd,
    output wire [13:0] brk_q,
    output wire        moe,
    output wire [3:0]  ois,
    output wire [1:0]  lock,
    output wire [3:0]  dtg,
    output wire        brk_evt     // break asserted at this edge
);

    reg       bke;
    reg       bkp;
    reg       aoe;
    reg       moe_r;
    reg [3:0] ois_r;
    reg [1:0] lock_r;
    reg [3:0] dtg_r;

    wire unlocked = (lock_r == 2'd0);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            bke    <= 1'b0;
            bkp    <= 1'b0;
            aoe    <= 1'b0;
            ois_r  <= 4'd0;
            lock_r <= 2'd0;
            dtg_r  <= 4'd0;
        end else if (wr_brk & unlocked) begin
            bke    <= wdata[0];
            bkp    <= wdata[1];
            aoe    <= wdata[2];
            ois_r  <= wdata[7:4];
            lock_r <= wdata[9:8];
            dtg_r  <= wdata[13:10];
        end
    end

    // The break input is active when it differs from the polarity bit.
    wire brk_in = bke & (brk_pin ^ bkp);

    assign brk_evt = brk_in | sw_brk;

    // Main output enable.  Not covered by the lock.  It cannot be changed
    // while the break flag is pending.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            moe_r <= 1'b0;
        end else if (brk_evt) begin
            moe_r <= 1'b0;
        end else if (wr_brk & ~bif) begin
            moe_r <= wdata[3];
        end else if (upd & aoe & ~bif) begin
            moe_r <= 1'b1;
        end
    end

    assign brk_q = {dtg_r, lock_r, ois_r, moe_r, aoe, bkp, bke};
    assign moe   = moe_r;
    assign ois   = ois_r;
    assign lock  = lock_r;
    assign dtg   = dtg_r;

endmodule


//-----------------------------------------------------------------------------
// One capture/compare channel.
//
// Compare mode (CCS = 0): CCR is the preload of the active compare value.  A
// match is taken on the count tick that finds the counter equal to the active
// value.  The output reference follows the active output mode; it is combined
// with the reference of the paired channel, and registered once more, after
// polarity, main output enable and channel enable, to make the pin.
//
// Capture mode (CCS = 1): the counter is pushed into the capture FIFO on a
// capture event (pin edge through the input conditioning, or software); CCR
// reads the oldest entry and the read releases it.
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
    // time base
    input  wire [31:0] cnt,
    input  wire        dir,
    input  wire        cdir,
    input  wire        tick,
    input  wire        upd,
    input  wire [1:0]  cms,
    input  wire        ocpe,       // output controls are preloaded
    // output protection
    input  wire [1:0]  lock,
    input  wire        moe,
    input  wire        ois,        // idle level of this pin
    input  wire [3:0]  dtg,        // dead time in clock cycles
    input  wire        ref_x,      // output reference of the paired channel
    input  wire [31:0] ccr_x,      // active compare value of the paired channel
    // capture input
    input  wire        smp_tick,
    input  wire        cap_pin,
    input  wire        level_x,    // filtered level of the paired channel
    input  wire        trg_lvl,    // trigger level
    // register read-back
    output wire [21:0] ccmr_q,
    output wire [31:0] ccr_q,
    output wire [2:0]  cap_lvl,    // capture FIFO level
    // status
    output wire        level,      // filtered capture input
    output wire        ref_q,      // output reference, after the output clear
    output wire [31:0] ccr_a,      // active compare value
    output wire        ccf_set,    // channel flag set request
    output wire        ccf_rdclr,  // channel flag cleared by a capture read
    output wire        ovc_set,    // overcapture flag set request
    // pin
    output wire        pwm
);

    // Mode register fields.
    reg        cce;
    reg        ccs;
    reg        pol;
    reg        ccpe;
    reg [2:0]  ocm;
    reg        asy;
    reg [1:0]  ocx;
    reg [1:0]  ics;
    reg [1:0]  eds;
    reg [1:0]  icpsc;
    reg [3:0]  icf;
    reg        ovw;
    reg        occe;

    // Lock level 2 and up freezes the polarity, level 3 also the output mode,
    // the asymmetric and combination selects and the compare preload enable.
    wire lk_pol = (lock >= 2'd2);
    wire lk_ocm = (lock == 2'd3);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cce   <= 1'b0;
            ccs   <= 1'b0;
            pol   <= 1'b0;
            ccpe  <= 1'b0;
            ocm   <= 3'd0;
            asy   <= 1'b0;
            ocx   <= 2'd0;
            ics   <= 2'd0;
            eds   <= 2'd0;
            icpsc <= 2'd0;
            icf   <= 4'd0;
            ovw   <= 1'b0;
            occe  <= 1'b0;
        end else if (wr_ccmr) begin
            cce   <= wdata[0];
            ccs   <= wdata[1];
            ics   <= wdata[11:10];
            eds   <= wdata[13:12];
            icpsc <= wdata[15:14];
            icf   <= wdata[19:16];
            ovw   <= wdata[20];
            occe  <= wdata[21];
            if (!lk_pol) begin
                pol <= wdata[2];
            end
            if (!lk_ocm) begin
                ccpe <= wdata[3];
                ocm  <= wdata[6:4];
                asy  <= wdata[7];
                ocx  <= wdata[9:8];
            end
        end
    end

    assign ccmr_q = {occe, ovw, icf, icpsc, eds, ics, ocx, asy, ocm, ccpe, pol, ccs, cce};

    //-------------------------------------------------------------------------
    // Active output mode and polarity.  Without output preload a (not locked)
    // write goes straight through; with it they follow the register at the
    // update event.
    //-------------------------------------------------------------------------
    reg [2:0] ocm_act;
    reg       pol_act;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ocm_act <= 3'd0;
        end else if (wr_ccmr & ~ocpe & ~lk_ocm) begin
            ocm_act <= wdata[6:4];
        end else if (upd & ocpe) begin
            ocm_act <= ocm;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pol_act <= 1'b0;
        end else if (wr_ccmr & ~ocpe & ~lk_pol) begin
            pol_act <= wdata[2];
        end else if (upd & ocpe) begin
            pol_act <= pol;
        end
    end

    //-------------------------------------------------------------------------
    // Capture input and capture FIFO.
    //-------------------------------------------------------------------------
    wire armed = cce & ccs;
    wire pin_fire;

    gen_timer_capin u_capin (
        .clk      (clk),
        .rst_n    (rst_n),
        .pin      (cap_pin),
        .smp_tick (smp_tick),
        .icf      (icf),
        .xsel     (ics),
        .level_x  (level_x),
        .trg_lvl  (trg_lvl),
        .edge_sel (eds),
        .icpsc    (icpsc),
        .armed    (armed),
        .level    (level),
        .fire     (pin_fire)
    );

    wire sw_cap  = sw_evt & ccs;
    wire cap_evt = pin_fire | sw_cap;

    wire [31:0] ccr_pre;

    gen_timer_fifo u_fifo (
        .clk      (clk),
        .rst_n    (rst_n),
        .run      (ccs),
        .ovw      (ovw),
        .push_req (cap_evt),
        .pop_req  (rd_ccr & ccs),
        .wr0      (wr_ccr & ~ccs),
        .wdata    (wdata),
        .cnt      (cnt),
        .rdata    (ccr_q),
        .entry0   (ccr_pre),
        .level    (cap_lvl),
        .over     (ovc_set)
    );

    // A read that leaves no older capture behind acknowledges the channel
    // flag.
    assign ccf_rdclr = rd_ccr & ccs & (cap_lvl[2:1] == 2'b00);

    //-------------------------------------------------------------------------
    // Compare.  In center-aligned mode the flag can be limited to matches
    // while counting down (CMS = 1) or up (CMS = 2); the output reference sees
    // every match.
    //-------------------------------------------------------------------------
    reg [31:0] ccr_act;    // compare value in use

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ccr_act <= 32'd0;
        end else if (wr_ccr & ~ccs & ~ccpe) begin
            ccr_act <= wdata;
        end else if (upd & ~ccs & ccpe) begin
            ccr_act <= ccr_pre;
        end
    end

    wire match    = tick & ~ccs & (cnt == ccr_act);
    wire flag_dir = (cms == 2'd0) | (cms[0] & cdir) | (cms[1] & ~cdir);
    wire sw_cmp   = sw_evt & ~ccs;

    assign ccf_set = cap_evt | (match & flag_dir) | sw_cmp;
    assign ccr_a   = ccr_act;

    //-------------------------------------------------------------------------
    // Output reference.
    //   PWM compare: counting up the channel is on below the compare value,
    //   counting down it is on up to and including the compare value.  In
    //   asymmetric mode the way down uses the compare value of the paired
    //   channel.
    //-------------------------------------------------------------------------
    reg  oref;

    wire [31:0] ccr_dn  = asy ? ccr_x : ccr_act;
    wire        pwm_cmp = dir ? (cnt <= ccr_dn) : (cnt < ccr_act);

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
                end
            endcase
        end
    end

    //-------------------------------------------------------------------------
    // Output clear.  While enabled, a high trigger level masks the output
    // reference, and the mask stays until the first update event that finds
    // the trigger level low again.
    //-------------------------------------------------------------------------
    reg ocl;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ocl <= 1'b0;
        end else if (!occe) begin
            ocl <= 1'b0;
        end else if (trg_lvl) begin
            ocl <= 1'b1;
        end else if (upd) begin
            ocl <= 1'b0;
        end
    end

    wire oref_m = oref & ~ocl;

    assign ref_q = oref_m;

    //-------------------------------------------------------------------------
    // Output combination, dead time and pin register.  The combined output
    // turns the pin on only after it has been on for the dead time, and
    // turns it off at once; with the complement of the paired channel
    // selected, the two pins of a pair are never on together.  With the main
    // output enable off an enabled compare pin shows its idle level.
    //-------------------------------------------------------------------------
    reg out_cmb;

    always @(*) begin
        case (ocx)
            2'd0:    out_cmb = oref_m;
            2'd1:    out_cmb = oref_m & ref_x;
            2'd2:    out_cmb = oref_m | ref_x;
            default: out_cmb = ~ref_x;
        endcase
    end

    reg [3:0] dt_cnt;

    wire dt_done = (dt_cnt >= dtg);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            dt_cnt <= 4'd0;
        end else if (!out_cmb) begin
            dt_cnt <= 4'd0;
        end else if (!dt_done) begin
            dt_cnt <= dt_cnt + 4'd1;
        end
    end

    wire pin_on = cce & ~ccs;
    reg  pwm_r;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pwm_r <= 1'b0;
        end else if (!pin_on) begin
            pwm_r <= 1'b0;
        end else if (!moe) begin
            pwm_r <= ois;
        end else begin
            pwm_r <= (out_cmb & dt_done) ^ pol_act;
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
//   stat[9]   TIF  trigger flag
//   stat[10]  BIF  break flag
//   stat[11]  QEF  quadrature error flag
//
// Flags are sticky.  A set request wins over a clear in the same cycle.
//-----------------------------------------------------------------------------
module gen_timer_flags (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        wr_stat,
    input  wire        wr_ien,
    input  wire [11:0] wdata,
    input  wire [3:0]  ccf_set,
    input  wire [3:0]  ovc_set,
    input  wire [3:0]  ccf_rdclr,  // capture register read clears the flag
    input  wire        uif_set,
    input  wire        tif_set,
    input  wire        bif_set,
    input  wire        qef_set,
    output wire [11:0] stat_q,
    output wire [11:0] ien_q,
    output wire        irq
);

    reg [11:0] stat;
    reg [11:0] ien;
    reg        irq_r;

    wire [11:0] set_req = {qef_set, bif_set, tif_set, uif_set, ovc_set, ccf_set};
    wire [11:0] w1c     = {12{wr_stat}} & wdata;
    wire [11:0] clr_req = w1c | {8'd0, ccf_rdclr};

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            stat <= 12'd0;
        end else begin
            stat <= set_req | (stat & ~clr_req);
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ien <= 12'd0;
        end else if (wr_ien) begin
            ien <= wdata;
        end
    end

    assign stat_q = stat;
    assign ien_q  = ien;

    // Registered interrupt request.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            irq_r <= 1'b0;
        end else begin
            irq_r <= |(stat & ien);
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
    localparam [9:0] W_SMC   = 10'd10;   // 0x28
    localparam [9:0] W_BRK   = 10'd11;   // 0x2C
    localparam [9:0] W_CCMR0 = 10'd12;   // 0x30
    localparam [9:0] W_CCMR1 = 10'd13;   // 0x34
    localparam [9:0] W_CCMR2 = 10'd14;   // 0x38
    localparam [9:0] W_CCMR3 = 10'd15;   // 0x3C
    localparam [9:0] W_CCR0  = 10'd16;   // 0x40
    localparam [9:0] W_CCR1  = 10'd17;   // 0x44
    localparam [9:0] W_CCR2  = 10'd18;   // 0x48
    localparam [9:0] W_CCR3  = 10'd19;   // 0x4C
    localparam [9:0] W_CAPS  = 10'd20;   // 0x50

    wire wr_ctrl  = apb_wr & (word == W_CTRL);
    wire wr_stat  = apb_wr & (word == W_STAT);
    wire wr_ien   = apb_wr & (word == W_IEN);
    wire wr_evt   = apb_wr & (word == W_EVT);
    wire wr_cnt   = apb_wr & (word == W_CNT);
    wire wr_psc   = apb_wr & (word == W_PSC);
    wire wr_arr   = apb_wr & (word == W_ARR);
    wire wr_rcr   = apb_wr & (word == W_RCR);
    wire wr_smc   = apb_wr & (word == W_SMC);
    wire wr_brk   = apb_wr & (word == W_BRK);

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

    wire       unused_ok = &{1'b0, PADDR[31:12], PADDR[1:0]};

    //-------------------------------------------------------------------------
    // Filter sample divider: free running, shared by the four channels.
    //-------------------------------------------------------------------------
    wire [1:0] fdiv;
    reg  [2:0] fdiv_cnt;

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
    // Slave mode controller.  It sees the filtered levels of all four capture
    // inputs: any of them can be the trigger, inputs 0 and 1 are the encoder
    // phases.
    //-------------------------------------------------------------------------
    wire [3:0] level;
    wire [7:0] smc_q;
    wire       trg_lvl;
    wire       trg_evt;
    wire       clk_evt;
    wire       trg_rst;
    wire       trg_start;
    wire       enc;
    wire       qstep;
    wire       qdir;
    wire       qerr;

    gen_timer_smc u_smc (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .wr_smc    (wr_smc),
        .wdata     (PWDATA[7:0]),
        .sw_trg    (sw_trg),
        .level     (level),
        .smc_q     (smc_q),
        .trg_level (trg_lvl),
        .trg_evt   (trg_evt),
        .clk_evt   (clk_evt),
        .trg_rst   (trg_rst),
        .trg_start (trg_start),
        .enc       (enc),
        .qstep     (qstep),
        .qdir      (qdir),
        .qerr      (qerr)
    );

    //-------------------------------------------------------------------------
    // Time base.
    //-------------------------------------------------------------------------
    wire [10:0] ctrl_q;
    wire [31:0] cnt_q;
    wire [15:0] psc_q;
    wire [31:0] arr_q;
    wire [7:0]  rcr_q;
    wire        tick;
    wire        dir;
    wire        cdir;
    wire        upd;
    wire        uif_set;
    wire [1:0]  cms;
    wire        ocpe;

    gen_timer_base u_base (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .wr_ctrl   (wr_ctrl),
        .wr_cnt    (wr_cnt),
        .wr_psc    (wr_psc),
        .wr_arr    (wr_arr),
        .wr_rcr    (wr_rcr),
        .sw_upd    (sw_upd),
        .wdata     (PWDATA),
        .clk_evt   (clk_evt),
        .trg_rst   (trg_rst),
        .trg_start (trg_start),
        .enc       (enc),
        .qstep     (qstep),
        .qdir      (qdir),
        .ctrl_q    (ctrl_q),
        .cnt_q     (cnt_q),
        .psc_q     (psc_q),
        .arr_q     (arr_q),
        .rcr_q     (rcr_q),
        .tick      (tick),
        .dir       (dir),
        .cdir      (cdir),
        .upd       (upd),
        .uif_set   (uif_set),
        .cms       (cms),
        .ocpe      (ocpe),
        .fdiv      (fdiv)
    );

    //-------------------------------------------------------------------------
    // Output protection.  The break input is the filtered capture input 3.
    //-------------------------------------------------------------------------
    wire [11:0] stat_q;
    wire [13:0] brk_q;
    wire        moe;
    wire [3:0]  ois;
    wire [1:0]  lock;
    wire [3:0]  dtg;
    wire        brk_evt;

    gen_timer_prot u_prot (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .wr_brk  (wr_brk),
        .wdata   (PWDATA[13:0]),
        .sw_brk  (sw_brk),
        .brk_pin (level[3]),
        .bif     (stat_q[10]),
        .upd     (upd),
        .brk_q   (brk_q),
        .moe     (moe),
        .ois     (ois),
        .lock    (lock),
        .dtg     (dtg),
        .brk_evt (brk_evt)
    );

    //-------------------------------------------------------------------------
    // Channels.  Channels 0/1 and 2/3 are pairs: each can detect edges on the
    // filtered input of its partner, combine its output with the output
    // reference of its partner and use the compare value of its partner.
    //-------------------------------------------------------------------------
    wire [21:0] ccmr0_q;
    wire [21:0] ccmr1_q;
    wire [21:0] ccmr2_q;
    wire [21:0] ccmr3_q;
    wire [31:0] ccr0_q;
    wire [31:0] ccr1_q;
    wire [31:0] ccr2_q;
    wire [31:0] ccr3_q;
    wire [31:0] ccr0_a;
    wire [31:0] ccr1_a;
    wire [31:0] ccr2_a;
    wire [31:0] ccr3_a;
    wire [2:0]  lvl0;
    wire [2:0]  lvl1;
    wire [2:0]  lvl2;
    wire [2:0]  lvl3;
    wire [3:0]  oref;
    wire [3:0]  ccf_set;
    wire [3:0]  ccf_rdclr;
    wire [3:0]  ovc_set;
    wire [3:0]  pwm;

    gen_timer_chan u_chan0 (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .wr_ccmr   (wr_ccmr0),
        .wr_ccr    (wr_ccr0),
        .rd_ccr    (rd_ccr0),
        .sw_evt    (sw_cc[0]),
        .wdata     (PWDATA),
        .cnt       (cnt_q),
        .dir       (dir),
        .cdir      (cdir),
        .tick      (tick),
        .upd       (upd),
        .cms       (cms),
        .ocpe      (ocpe),
        .lock      (lock),
        .moe       (moe),
        .ois       (ois[0]),
        .dtg       (dtg),
        .ref_x     (oref[1]),
        .ccr_x     (ccr1_a),
        .smp_tick  (smp_tick),
        .cap_pin   (cap_i[0]),
        .level_x   (level[1]),
        .trg_lvl   (trg_lvl),
        .ccmr_q    (ccmr0_q),
        .ccr_q     (ccr0_q),
        .cap_lvl   (lvl0),
        .level     (level[0]),
        .ref_q     (oref[0]),
        .ccr_a     (ccr0_a),
        .ccf_set   (ccf_set[0]),
        .ccf_rdclr (ccf_rdclr[0]),
        .ovc_set   (ovc_set[0]),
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
        .cnt       (cnt_q),
        .dir       (dir),
        .cdir      (cdir),
        .tick      (tick),
        .upd       (upd),
        .cms       (cms),
        .ocpe      (ocpe),
        .lock      (lock),
        .moe       (moe),
        .ois       (ois[1]),
        .dtg       (dtg),
        .ref_x     (oref[0]),
        .ccr_x     (ccr0_a),
        .smp_tick  (smp_tick),
        .cap_pin   (cap_i[1]),
        .level_x   (level[0]),
        .trg_lvl   (trg_lvl),
        .ccmr_q    (ccmr1_q),
        .ccr_q     (ccr1_q),
        .cap_lvl   (lvl1),
        .level     (level[1]),
        .ref_q     (oref[1]),
        .ccr_a     (ccr1_a),
        .ccf_set   (ccf_set[1]),
        .ccf_rdclr (ccf_rdclr[1]),
        .ovc_set   (ovc_set[1]),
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
        .cnt       (cnt_q),
        .dir       (dir),
        .cdir      (cdir),
        .tick      (tick),
        .upd       (upd),
        .cms       (cms),
        .ocpe      (ocpe),
        .lock      (lock),
        .moe       (moe),
        .ois       (ois[2]),
        .dtg       (dtg),
        .ref_x     (oref[3]),
        .ccr_x     (ccr3_a),
        .smp_tick  (smp_tick),
        .cap_pin   (cap_i[2]),
        .level_x   (level[3]),
        .trg_lvl   (trg_lvl),
        .ccmr_q    (ccmr2_q),
        .ccr_q     (ccr2_q),
        .cap_lvl   (lvl2),
        .level     (level[2]),
        .ref_q     (oref[2]),
        .ccr_a     (ccr2_a),
        .ccf_set   (ccf_set[2]),
        .ccf_rdclr (ccf_rdclr[2]),
        .ovc_set   (ovc_set[2]),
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
        .cnt       (cnt_q),
        .dir       (dir),
        .cdir      (cdir),
        .tick      (tick),
        .upd       (upd),
        .cms       (cms),
        .ocpe      (ocpe),
        .lock      (lock),
        .moe       (moe),
        .ois       (ois[3]),
        .dtg       (dtg),
        .ref_x     (oref[2]),
        .ccr_x     (ccr2_a),
        .smp_tick  (smp_tick),
        .cap_pin   (cap_i[3]),
        .level_x   (level[2]),
        .trg_lvl   (trg_lvl),
        .ccmr_q    (ccmr3_q),
        .ccr_q     (ccr3_q),
        .cap_lvl   (lvl3),
        .level     (level[3]),
        .ref_q     (oref[3]),
        .ccr_a     (ccr3_a),
        .ccf_set   (ccf_set[3]),
        .ccf_rdclr (ccf_rdclr[3]),
        .ovc_set   (ovc_set[3]),
        .pwm       (pwm[3])
    );

    //-------------------------------------------------------------------------
    // Flags and interrupt.
    //-------------------------------------------------------------------------
    wire [11:0] ien_q;
    wire        irq;

    gen_timer_flags u_flags (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .wr_stat   (wr_stat),
        .wr_ien    (wr_ien),
        .wdata     (PWDATA[11:0]),
        .ccf_set   (ccf_set),
        .ovc_set   (ovc_set),
        .ccf_rdclr (ccf_rdclr),
        .uif_set   (uif_set),
        .tif_set   (trg_evt),
        .bif_set   (brk_evt),
        .qef_set   (qerr),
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
            W_CTRL:  rdata = {21'd0, ctrl_q};
            W_STAT:  rdata = {20'd0, stat_q};
            W_IEN:   rdata = {20'd0, ien_q};
            W_MIS:   rdata = {20'd0, stat_q & ien_q};
            W_EVT:   rdata = 32'd0;
            W_CNT:   rdata = cnt_q;
            W_PSC:   rdata = {16'd0, psc_q};
            W_ARR:   rdata = arr_q;
            W_RCR:   rdata = {24'd0, rcr_q};
            W_PINS:  rdata = {28'd0, level};
            W_SMC:   rdata = {24'd0, smc_q};
            W_BRK:   rdata = {18'd0, brk_q};
            W_CCMR0: rdata = {10'd0, ccmr0_q};
            W_CCMR1: rdata = {10'd0, ccmr1_q};
            W_CCMR2: rdata = {10'd0, ccmr2_q};
            W_CCMR3: rdata = {10'd0, ccmr3_q};
            W_CCR0:  rdata = ccr0_q;
            W_CCR1:  rdata = ccr1_q;
            W_CCR2:  rdata = ccr2_q;
            W_CCR3:  rdata = ccr3_q;
            W_CAPS:  rdata = {17'd0, lvl3, 1'b0, lvl2, 1'b0, lvl1, 1'b0, lvl0};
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
