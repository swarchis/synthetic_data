//=============================================================================
// gen_r3_fable.v
//
// gen_timer - general-purpose 32-bit timer with an APB3 slave interface
//
//   * 32-bit up / down / center-aligned counter behind a 16-bit prescaler
//   * prescaler, auto-reload, compare values and output controls have preload
//     registers that are transferred to the working (active) registers at the
//     update event: at every update event, or only at one that software has
//     armed (load mode)
//   * 8-bit repetition counter: an update event every (RCR + 1) counter wraps
//   * slave mode controller: trigger input with polarity and prescaler;
//     reset, gated, start, external clock and quadrature encoder modes
//   * 4 capture/compare channels
//       compare : frozen, set / clear / toggle on match, forced level,
//                 event-driven PWM mode 1 and 2, asymmetric PWM, output clear
//                 from the trigger level, combination with or complement of
//                 the paired channel, dead time, polarity, registered pin
//       capture : two-flop synchroniser, consecutive-sample digital filter,
//                 own input, paired input or trigger level, rising / falling
//                 / both edges, /1 /2 /4 /8 event prescaler, 4-entry capture
//                 FIFO with edge tags and optional overwrite, optional
//                 restart of the counter at the capture
//   * output protection: break from the break input (blanked after the update
//     event), from software, from a quadrature error or from the watchdog;
//     main output enable with delayed automatic restart, off-state delay,
//     idle levels, optional counter halt, write-once lock
//   * activity watchdog: timeout when the selected activity stays away
//   * software update, trigger, break and capture/compare events
//   * one-pulse mode
//   * sticky write-1-to-clear flags with overcapture detection, interrupt
//     enables and a registered interrupt request
//   * registered read data
//
// Module list
//   gen_timer_sync    two-flop synchroniser
//   gen_timer_filter  consecutive-sample digital filter
//   gen_timer_capin   capture input conditioning (sync, filter, edge, prescale)
//   gen_timer_fifo    capture FIFO / compare preload storage
//   gen_timer_smc     slave mode controller: trigger, clock select, encoder
//   gen_timer_base    time base: control register, prescaler, counter, update
//   gen_timer_prot    output protection: break, main output enable, lock
//   gen_timer_wdg     activity watchdog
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
//   pin -> synchroniser -> filter -+-> level (to MON, the paired channel,
//                                  |          the trigger, encoder and break)
//           paired channel level --+-> select -> edge detector -> prescaler
//                  trigger level --+
//    paired channel output (loop) -+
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
    input  wire [1:0] xsel,       // edge detector input: own, paired, trigger, loop
    input  wire       level_x,    // filtered level of the paired channel
    input  wire       trg_lvl,    // trigger level
    input  wire       loop_lvl,   // output reference of the paired channel
    input  wire [1:0] edge_sel,   // [0] rising edges, [1] falling edges
    input  wire [1:0] icpsc,      // capture every 1 / 2 / 4 / 8 selected edges
    input  wire       armed,
    output wire       level,      // filtered pin level
    output wire       sel_lvl,    // level at the edge detector input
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
            default: det_in = loop_lvl;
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

    assign level   = pin_f;
    assign sel_lvl = det_in;
    assign fire    = armed & edge_hit & ev_last;

endmodule


//-----------------------------------------------------------------------------
// Capture FIFO / compare preload storage for one channel.
//
// Four 32-bit entries, each with two tag bits.  In capture mode (run = 1) a
// capture request stores the counter and the tags at the write pointer, and a
// read of the capture register releases the entry at the read pointer unless
// the FIFO is empty.  A capture request on a full FIFO is dropped (ovw = 0) or
// replaces the oldest entry (ovw = 1).  In compare mode (run = 0) the pointers
// are held at zero and entry 0 is the compare preload register, written from
// the bus.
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
    input  wire [1:0]  tag_in,     // [0] capture input level, [1] counter wrapped
    output wire [31:0] rdata,      // register read value
    output wire [31:0] entry0,     // compare preload value
    output wire [2:0]  level,
    output wire [1:0]  tag,        // tags of the entry at the read pointer
    output wire        over        // a capture is lost at this edge
);

    reg [31:0] mem0;
    reg [31:0] mem1;
    reg [31:0] mem2;
    reg [31:0] mem3;
    reg [3:0]  tags_e;
    reg [3:0]  tags_w;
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

    // Storage.  Entries and tags keep their contents when the pointers are
    // cleared.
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
            mem1   <= 32'd0;
            mem2   <= 32'd0;
            mem3   <= 32'd0;
            tags_e <= 4'd0;
            tags_w <= 4'd0;
        end else if (push) begin
            if (wptr == 2'd1) begin
                mem1 <= cnt;
            end
            if (wptr == 2'd2) begin
                mem2 <= cnt;
            end
            if (wptr == 2'd3) begin
                mem3 <= cnt;
            end
            tags_e[wptr] <= tag_in[0];
            tags_w[wptr] <= tag_in[1];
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
    assign tag    = {tags_w[rptr], tags_e[rptr]};

endmodule


//-----------------------------------------------------------------------------
// Slave mode controller.
//
// Holds the SMC register.  Makes the trigger (selected filtered input, optional
// inversion, rising or both edges, /1 /2 /4 /8 prescaler, or a software
// request), the quadrature decoder on inputs 0 and 1, and from them the clock
// enable of the prescaler and the trigger actions on the time base.
//-----------------------------------------------------------------------------
module gen_timer_smc (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       wr_smc,
    input  wire [10:0] wdata,
    input  wire        sw_trg,    // software trigger (EVT.TG)
    input  wire [3:0]  level,     // filtered capture inputs
    output wire [10:0] smc_q,
    output wire        trg_level, // trigger level, after selection and polarity
    output wire        trg_edge,  // selected edge of the trigger level, not prescaled
    output wire        trg_evt,   // trigger event at this edge
    output wire        clk_evt,   // prescaler clock enable at this edge
    output wire        trg_rst,   // the trigger restarts the counter
    output wire        trg_start, // the trigger sets the counter enable
    output wire        enc,       // encoder mode
    output wire        qstep,     // quadrature step at this edge
    output wire        estep,     // encoder step at this edge
    output wire        edir,      // direction of the encoder, 1 = down
    output wire        qerr       // encoder error at this edge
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
    reg       tbe;
    reg [1:0] encm;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sms  <= 3'd0;
            tinv <= 1'b0;
            tsel <= 2'd0;
            tps  <= 2'd0;
            tbe  <= 1'b0;
            encm <= 2'd0;
        end else if (wr_smc) begin
            sms  <= wdata[2:0];
            tinv <= wdata[3];
            tsel <= wdata[5:4];
            tps  <= wdata[7:6];
            tbe  <= wdata[8];
            encm <= wdata[10:9];
        end
    end

    assign smc_q = {encm, tbe, tps, tsel, tinv, sms};

    //-------------------------------------------------------------------------
    // Trigger input: selected level, polarity, edge detector (rising edges,
    // or both edges).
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

    wire trg_rise = (trg_lvl & ~trg_prev) | (tbe & ~trg_lvl & trg_prev);

    assign trg_level = trg_lvl;
    assign trg_edge  = trg_rise;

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
        end else if (trg_rise) begin
            tpcnt <= tpcnt + 3'd1;
        end
    end

    assign trg_evt = (trg_rise & tp_last) | sw_trg;

    //-------------------------------------------------------------------------
    // Quadrature decoder on filtered inputs 0 (A) and 1 (B).  A change of one
    // input is a step; A leading B counts up.  Both inputs changing at once is
    // an error and no step.  The encoder counts every step, the steps of one
    // input only, or (clock and direction) rising edges of A in the direction
    // given by B.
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

    wire qdir = (qa_chg & (level[0] == level[1])) | (qb_chg & (level[0] != level[1]));

    reg  step_sel;
    reg  dir_sel;

    always @(*) begin
        dir_sel = qdir;
        case (encm)
            2'd0:    step_sel = qa_chg ^ qb_chg;
            2'd1:    step_sel = qa_chg & ~qb_chg;
            2'd2:    step_sel = qb_chg & ~qa_chg;
            default: begin
                step_sel = level[0] & ~qa_prev;
                dir_sel  = level[1];
            end
        endcase
    end

    assign enc   = (sms == SMS_ENCODER) | (sms == SMS_ENCIDX);
    assign qstep = qa_chg ^ qb_chg;
    assign estep = step_sel;
    assign edir  = dir_sel;
    assign qerr  = enc & qa_chg & qb_chg & (encm != 2'd3);

    //-------------------------------------------------------------------------
    // Clock enable of the prescaler and trigger actions, by slave mode.  In
    // the second encoder mode the trigger is the index: it restarts the count.
    //-------------------------------------------------------------------------
    reg clk_sel;

    always @(*) begin
        case (sms)
            SMS_GATED:   clk_sel = trg_lvl;
            SMS_EXTCLK:  clk_sel = trg_evt;
            SMS_ENCODER: clk_sel = step_sel;
            SMS_ENCIDX:  clk_sel = step_sel;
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
// and the 32-bit counter.  Produces the count tick, the update event and the
// load event (the update event that transfers the preload registers) for the
// channels.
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
    input  wire        estep,
    input  wire        edir,
    // channels and protection
    input  wire        cap_rst,    // a capture restarts the counter
    input  wire        brk_halt,   // a break stops the counter
    // register read-back
    output wire [14:0] ctrl_q,
    output wire [31:0] cnt_q,
    output wire [15:0] psc_q,
    output wire [31:0] arr_q,
    output wire [7:0]  rcr_q,
    // to the channels, the protection, the watchdog and the flags
    output wire        tick,       // counter advances at this edge
    output wire        wrap,       // counter passes an end at this edge
    output wire        restart,    // counter is restarted at this edge
    output wire        dir,        // direction register, 1 = down
    output wire        cdir,       // direction of the count at this edge
    output wire        mdir,       // direction the counter moves at this edge
    output wire        upd,        // update event at this edge
    output wire        load,       // update event that transfers the preloads
    output wire        uif_set,
    output wire        dirf_set,
    output wire [1:0]  cms,
    output wire        ocpe,
    output wire [1:0]  fdiv,
    output wire        irqm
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
    reg        ldm;
    reg        ldok;
    reg        irqm_r;
    reg        uifr;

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
    // In encoder mode the count direction comes from the encoder step that
    // makes the tick, otherwise from the direction register.
    //-------------------------------------------------------------------------
    wire center    = (cms_r != 2'd0);
    wire presc_end = (psc_cnt == psc_act);

    assign tick = cen & clk_evt & presc_end;
    assign cdir = enc ? edir : dir_r;

    wire at_top  = (cnt == arr_act);
    wire at_zero = (cnt == 32'd0);
    wire ovf     = tick & ~cdir & at_top;
    wire unf     = tick & cdir & at_zero;

    assign wrap = ovf | unf;

    // In center-aligned mode the counter turns around at a wrap: it moves
    // against the count direction.
    assign mdir = cdir ^ (center & wrap);

    // A software update, a capture with the restart option and, in the reset
    // modes, a trigger restart the count.
    assign restart = sw_upd | trg_rst | cap_rst;

    //-------------------------------------------------------------------------
    // Update event.  A wrap only asks for an update when the repetition
    // counter has run out.  UDIS blocks the event completely; URS keeps a
    // restart from raising the update flag.  In load mode the preload
    // registers are only transferred by an update event that finds LDOK set.
    //-------------------------------------------------------------------------
    wire rep_zero = (rep == 8'd0);
    wire wrap_upd = wrap & rep_zero;

    assign upd     = (wrap_upd | restart) & ~udis;
    assign load    = upd & (~ldm | ldok);
    assign uif_set = upd & (wrap_upd | ~urs);

    // Value a down-counter restarts from.  When this very edge transfers the
    // preload, the new period already uses it.
    wire [31:0] reload = (load & arpe) ? arr : arr_act;

    //-------------------------------------------------------------------------
    // Control register.  CEN, DIR and LDOK are also changed by hardware and
    // have their own rules below.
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
            ldm    <= 1'b0;
            irqm_r <= 1'b0;
            uifr   <= 1'b0;
        end else if (wr_ctrl) begin
            opm    <= wdata[1];
            cms_r  <= wdata[4:3];
            arpe   <= wdata[5];
            udis   <= wdata[6];
            urs    <= wdata[7];
            fdiv_r <= wdata[9:8];
            ocpe_r <= wdata[10];
            ldm    <= wdata[11];
            irqm_r <= wdata[13];
            uifr   <= wdata[14];
        end
    end

    // Counter enable.  A bus write wins.  A break with the halt option stops
    // the counter.  A trigger start wins over a one-pulse stop, so a trigger
    // that arrives on the last edge of a pulse starts the next one.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cen <= 1'b0;
        end else if (wr_ctrl) begin
            cen <= wdata[0];
        end else if (brk_halt) begin
            cen <= 1'b0;
        end else if (trg_start) begin
            cen <= 1'b1;
        end else if (upd & opm) begin
            cen <= 1'b0;
        end
    end

    // Load request.  Set (or withdrawn) by software, used up by the next
    // update event.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ldok <= 1'b0;
        end else if (wr_ctrl) begin
            ldok <= wdata[12];
        end else if (upd) begin
            ldok <= 1'b0;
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
        end else if (enc & estep) begin
            dir_r <= edir;
        end else if (center & restart) begin
            dir_r <= 1'b0;
        end else if (center & wrap) begin
            dir_r <= ~dir_r;
        end
    end

    // An encoder step against the direction of the step before it.
    assign dirf_set = enc & estep & (edir != dir_r);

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
        end else if (load) begin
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
    // active value; with preload the active value changes at the load event.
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
        end else if (load & arpe) begin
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
    assign ctrl_q = {uifr, irqm_r, ldok, ldm, ocpe_r, fdiv_r, urs, udis, arpe, cms_r, dir_r, opm, cen};
    assign cnt_q  = cnt;
    assign psc_q  = psc;
    assign arr_q  = arr;
    assign rcr_q  = rcr;
    assign dir    = dir_r;
    assign cms    = cms_r;
    assign ocpe   = ocpe_r;
    assign fdiv   = fdiv_r;
    assign irqm   = irqm_r;

endmodule


//-----------------------------------------------------------------------------
// Output protection.
//
// Holds the BRK register.  A break clears the main output enable.  It comes
// from the break input at its active level (while enabled, and not during the
// blanking time that follows every update event), from a software request,
// and optionally from a quadrature error or a watchdog timeout.  The main
// output enable comes back by a bus write or, with automatic output enable,
// at an update event after the restart delay, in both cases only after the
// break flag has been cleared.  While it is off, the off-state delay runs
// before the pins take their idle levels.  The lock field can be written once
// after reset and then freezes the protection settings here and, at the higher
// levels, output settings of the channels.  The register also holds the dead
// time used by the pin stage of the channels.
//-----------------------------------------------------------------------------
module gen_timer_prot (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        wr_brk,
    input  wire [22:0] wdata,
    input  wire        sw_brk,     // software break (EVT.BG)
    input  wire        brk_pin,    // filtered level of capture input 3
    input  wire        qerr,       // quadrature error at this edge
    input  wire        wd_to,      // watchdog timeout at this edge
    input  wire        bif,        // break flag still pending
    input  wire        upd,
    output wire [22:0] brk_q,
    output wire        moe,
    output wire [3:0]  ois,
    output wire [1:0]  lock,
    output wire [3:0]  dtg,
    output wire        off_done,   // off-state delay has run out
    output wire        brk_evt,    // break asserted at this edge
    output wire        brk_halt,   // break that stops the counter
    output wire        wr_err      // write that tries to change a locked field
);

    reg       bke;
    reg       bkp;
    reg       aoe;
    reg       moe_r;
    reg [3:0] ois_r;
    reg [1:0] lock_r;
    reg [3:0] dtg_r;
    reg [3:0] bkb;
    reg [1:0] rsd;
    reg       bkq;
    reg       bkw;
    reg       bkh;

    wire unlocked = (lock_r == 2'd0);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            bke    <= 1'b0;
            bkp    <= 1'b0;
            aoe    <= 1'b0;
            ois_r  <= 4'd0;
            lock_r <= 2'd0;
            dtg_r  <= 4'd0;
            bkb    <= 4'd0;
            rsd    <= 2'd0;
            bkq    <= 1'b0;
            bkw    <= 1'b0;
            bkh    <= 1'b0;
        end else if (wr_brk & unlocked) begin
            bke    <= wdata[0];
            bkp    <= wdata[1];
            aoe    <= wdata[2];
            ois_r  <= wdata[7:4];
            lock_r <= wdata[9:8];
            dtg_r  <= wdata[13:10];
            bkb    <= wdata[17:14];
            rsd    <= wdata[19:18];
            bkq    <= wdata[20];
            bkw    <= wdata[21];
            bkh    <= wdata[22];
        end
    end

    // A write under the lock is reported when its data differs from a locked
    // field (every field of the register except the main output enable).
    wire [18:0] cfg_hi = {bkh, bkw, bkq, rsd, bkb, dtg_r, lock_r, ois_r};
    wire [2:0]  cfg_lo = {aoe, bkp, bke};

    assign wr_err = wr_brk & ~unlocked & ((wdata[22:4] != cfg_hi) | (wdata[2:0] != cfg_lo));

    // Blanking: started by every update event, the break input is not looked
    // at while it runs.
    reg [3:0] blk_cnt;

    wire blanked = (blk_cnt != 4'd0);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            blk_cnt <= 4'd0;
        end else if (upd) begin
            blk_cnt <= bkb;
        end else if (blanked) begin
            blk_cnt <= blk_cnt - 4'd1;
        end
    end

    // The break input is active when it differs from the polarity bit.
    wire brk_in = bke & (brk_pin ^ bkp) & ~blanked;

    assign brk_evt  = brk_in | sw_brk | (bkq & qerr) | (bkw & wd_to);
    assign brk_halt = brk_evt & bkh;

    // Restart delay: update events that have to pass after a break before
    // the automatic output enable may act.
    reg [1:0] rs_cnt;

    wire rs_done = (rs_cnt == 2'd0);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rs_cnt <= 2'd0;
        end else if (brk_evt) begin
            rs_cnt <= rsd;
        end else if (upd & ~rs_done) begin
            rs_cnt <= rs_cnt - 2'd1;
        end
    end

    // Main output enable.  Not covered by the lock.  It cannot be changed
    // while the break flag is pending.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            moe_r <= 1'b0;
        end else if (brk_evt) begin
            moe_r <= 1'b0;
        end else if (wr_brk & ~bif) begin
            moe_r <= wdata[3];
        end else if (upd & aoe & ~bif & rs_done) begin
            moe_r <= 1'b1;
        end
    end

    // Off-state delay: counts the dead time once more after the main output
    // enable has gone off.
    reg [3:0] off_cnt;

    assign off_done = (off_cnt >= dtg_r);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            off_cnt <= 4'd0;
        end else if (moe_r) begin
            off_cnt <= 4'd0;
        end else if (!off_done) begin
            off_cnt <= off_cnt + 4'd1;
        end
    end

    assign brk_q = {cfg_hi, moe_r, cfg_lo};
    assign moe   = moe_r;
    assign ois   = ois_r;
    assign lock  = lock_r;
    assign dtg   = dtg_r;

endmodule


//-----------------------------------------------------------------------------
// Activity watchdog.
//
// Holds the WDG register.  A counter runs on the filter sample ticks and is
// cleared by the selected activity: a trigger edge, a quadrature step, a
// capture event or a count tick.  When it has reached the programmed value
// and the next sample tick comes without activity, the watchdog times out and
// starts again.
//-----------------------------------------------------------------------------
module gen_timer_wdg (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        wr_wdg,
    input  wire [12:0] wdata,
    input  wire        locked,     // the lock freezes the settings
    input  wire        smp_tick,
    input  wire        trg_edge,
    input  wire        qstep,
    input  wire        cap_any,    // capture event on any channel
    input  wire        tick,
    output wire [25:0] wdg_q,
    output wire        timeout,    // timeout at this edge
    output wire        wr_err      // write that tries to change a locked field
);

    reg       wde;
    reg [1:0] wds;
    reg [9:0] wdv;
    reg [9:0] wdc;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wde <= 1'b0;
            wds <= 2'd0;
            wdv <= 10'd0;
        end else if (wr_wdg & ~locked) begin
            wde <= wdata[0];
            wds <= wdata[2:1];
            wdv <= wdata[12:3];
        end
    end

    assign wr_err = wr_wdg & locked & (wdata != {wdv, wds, wde});

    reg kick;

    always @(*) begin
        case (wds)
            2'd0:    kick = trg_edge;
            2'd1:    kick = qstep;
            2'd2:    kick = cap_any;
            default: kick = tick;
        endcase
    end

    wire at_limit = (wdc == wdv);

    assign timeout = wde & ~kick & smp_tick & at_limit;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wdc <= 10'd0;
        end else if (!wde | kick) begin
            wdc <= 10'd0;
        end else if (smp_tick) begin
            if (at_limit) begin
                wdc <= 10'd0;
            end else begin
                wdc <= wdc + 10'd1;
            end
        end
    end

    assign wdg_q = {wdc, 3'd0, wdv, wds, wde};

endmodule


//-----------------------------------------------------------------------------
// One capture/compare channel.
//
// Compare mode (CCS = 0): CCR is the preload of the active compare value.  A
// match is taken on the count tick that finds no distance left between the
// counter and the compare value in use.  The output reference follows the
// active output mode; it only changes on events (match, wrap, restart) or is
// forced.  It is combined with the reference of the paired channel, and
// registered once more, after polarity, main output enable and channel
// enable, to make the pin.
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
    input  wire        sw_foc,     // software forced match (EVT.FOC)
    input  wire [31:0] wdata,
    // time base
    input  wire [31:0] cnt,
    input  wire        tick,
    input  wire        wrap,
    input  wire        restart,
    input  wire        upd,
    input  wire        load,
    input  wire        dir,
    input  wire        cdir,
    input  wire        mdir,
    input  wire [1:0]  cms,
    input  wire        ocpe,       // output controls are preloaded
    // output protection
    input  wire [1:0]  lock,
    input  wire        moe,
    input  wire        off_done,   // off-state delay has run out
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
    output wire [22:0] ccmr_q,
    output wire [31:0] ccr_q,
    output wire [5:0]  cap_stat,   // {tags of the oldest entry, 0, capture FIFO level}
    // status
    output wire        level,      // filtered capture input
    output wire        ref_q,      // output reference, after the output clear
    output wire [31:0] ccr_a,      // active compare value
    output wire        cap_evt,    // capture event at this edge
    output wire        cap_rst,    // capture event that restarts the counter
    output wire        ccf_set,    // channel flag set request
    output wire        ccf_rdclr,  // channel flag cleared by a capture read
    output wire        ovc_set,    // overcapture flag set request
    output wire        wr_err,     // write refused by the channel mode or by the lock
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
    reg        crs;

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
            crs   <= 1'b0;
        end else if (wr_ccmr) begin
            cce   <= wdata[0];
            ccs   <= wdata[1];
            ics   <= wdata[11:10];
            eds   <= wdata[13:12];
            icpsc <= wdata[15:14];
            icf   <= wdata[19:16];
            ovw   <= wdata[20];
            occe  <= wdata[21];
            crs   <= wdata[22];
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

    assign ccmr_q = {crs, occe, ovw, icf, icpsc, eds, ics, ocx, asy, ocm, ccpe, pol, ccs, cce};

    // Refused writes: a compare value written in capture mode, and a mode
    // register write whose data differs from a locked field.
    wire pol_err = lk_pol & (wdata[2] != pol);
    wire ocm_err = lk_ocm & (wdata[9:3] != {ocx, asy, ocm, ccpe});

    assign wr_err = (wr_ccr & ccs) | (wr_ccmr & (pol_err | ocm_err));

    //-------------------------------------------------------------------------
    // Active output mode and polarity.  Without output preload a (not locked)
    // write goes straight through; with it they follow the register at the
    // load event.
    //-------------------------------------------------------------------------
    reg [2:0] ocm_act;
    reg       pol_act;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ocm_act <= 3'd0;
        end else if (wr_ccmr & ~ocpe & ~lk_ocm) begin
            ocm_act <= wdata[6:4];
        end else if (load & ocpe) begin
            ocm_act <= ocm;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pol_act <= 1'b0;
        end else if (wr_ccmr & ~ocpe & ~lk_pol) begin
            pol_act <= wdata[2];
        end else if (load & ocpe) begin
            pol_act <= pol;
        end
    end

    //-------------------------------------------------------------------------
    // Capture input and capture FIFO.
    //-------------------------------------------------------------------------
    wire armed = cce & ccs;
    wire pin_fire;
    wire sel_lvl;

    gen_timer_capin u_capin (
        .clk (clk), .rst_n (rst_n),
        .pin (cap_pin), .smp_tick (smp_tick), .icf (icf),
        .xsel (ics), .level_x (level_x), .trg_lvl (trg_lvl), .loop_lvl (ref_x),
        .edge_sel (eds), .icpsc (icpsc), .armed (armed),
        .level (level), .sel_lvl (sel_lvl), .fire (pin_fire)
    );

    wire sw_cap  = sw_evt & ccs;
    wire cap_hit = pin_fire | sw_cap;

    assign cap_evt = cap_hit;
    assign cap_rst = cap_hit & crs;

    // Wrap latch: remembers that the counter has passed an end since the
    // last capture event; stored with the next capture as its second tag.
    reg wrapped;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wrapped <= 1'b0;
        end else if (wrap) begin
            wrapped <= 1'b1;
        end else if (cap_hit) begin
            wrapped <= 1'b0;
        end
    end

    wire [31:0] ccr_pre;
    wire [2:0]  cap_lvl;
    wire [1:0]  cap_tag;

    gen_timer_fifo u_fifo (
        .clk (clk), .rst_n (rst_n),
        .run (ccs), .ovw (ovw),
        .push_req (cap_hit), .pop_req (rd_ccr & ccs), .wr0 (wr_ccr & ~ccs),
        .wdata (wdata), .cnt (cnt), .tag_in ({wrapped, sel_lvl}),
        .rdata (ccr_q), .entry0 (ccr_pre), .level (cap_lvl), .tag (cap_tag), .over (ovc_set)
    );

    assign cap_stat = {cap_tag, 1'b0, cap_lvl};

    // A read that leaves no older capture behind acknowledges the channel
    // flag.
    assign ccf_rdclr = rd_ccr & ccs & (cap_lvl[2:1] == 2'b00);

    //-------------------------------------------------------------------------
    // Compare.  The channel measures how far the counter still has to go, in
    // the direction it moves, to the active compare value and to the active
    // value of the paired channel; in asymmetric mode the way down uses the
    // distance to the paired value.  A count tick that finds no distance
    // left is a match.  In center-aligned mode the flag can be limited to
    // matches while moving down (CMS = 1) or up (CMS = 2); the output
    // reference sees every match.
    //-------------------------------------------------------------------------
    reg [31:0] ccr_act;    // compare value in use

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ccr_act <= 32'd0;
        end else if (wr_ccr & ~ccs & ~ccpe) begin
            ccr_act <= wdata;
        end else if (load & ~ccs & ccpe) begin
            ccr_act <= ccr_pre;
        end
    end

    wire        center   = (cms != 2'd0);
    wire [31:0] own_hi   = mdir ? cnt : ccr_act;
    wire [31:0] own_lo   = mdir ? ccr_act : cnt;
    wire [31:0] pair_hi  = mdir ? cnt : ccr_x;
    wire [31:0] pair_lo  = mdir ? ccr_x : cnt;
    wire [31:0] to_own   = own_hi - own_lo;
    wire [31:0] to_pair  = pair_hi - pair_lo;
    wire [31:0] cmp_left = (asy & mdir) ? to_pair : to_own;
    wire        match    = tick & ~ccs & (cmp_left == 32'd0);
    wire        flag_dir = ~center | (cms[0] & mdir) | (cms[1] & ~mdir);
    wire        sw_cmp   = sw_evt & ~ccs;

    assign ccf_set = cap_hit | (match & flag_dir) | sw_cmp;
    assign ccr_a   = ccr_act;

    // A forced match acts on the output reference like a match, without the
    // counter and without the flag.
    wire ref_evt = match | (sw_foc & ~ccs);

    //-------------------------------------------------------------------------
    // Output reference.
    //   PWM: the reference is on from the start of the period up to the
    //   match when the counter moves up, and from the match down to the end
    //   of the period when it moves down.  A restart starts a period; in
    //   edge-aligned mode a wrap does too, and it wins over a match on the
    //   same tick.  Between these events the reference keeps its level.
    //-------------------------------------------------------------------------
    reg  oref;
    reg  pwm_evt;
    reg  pwm_lvl;

    always @(*) begin
        pwm_evt = 1'b1;
        if (restart) begin
            pwm_lvl = center | ~dir;
        end else if (wrap & ~center) begin
            pwm_lvl = ~cdir;
        end else if (ref_evt) begin
            pwm_lvl = mdir;
        end else begin
            pwm_lvl = 1'b0;
            pwm_evt = 1'b0;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            oref <= 1'b0;
        end else if (!ccs) begin
            case (ocm_act)
                3'd1:    oref <= oref | ref_evt;
                3'd2:    oref <= oref & ~ref_evt;
                3'd3:    oref <= oref ^ ref_evt;
                3'd4:    oref <= 1'b0;
                3'd5:    oref <= 1'b1;
                3'd6:    oref <= pwm_evt ? pwm_lvl : oref;
                3'd7:    oref <= pwm_evt ? ~pwm_lvl : oref;
                default: oref <= oref;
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
    // output enable off an enabled compare pin first shows its off level and,
    // when the off-state delay has run out, its idle level.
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
            pwm_r <= off_done ? ois : pol_act;
        end else begin
            pwm_r <= (out_cmb & dt_done) ^ pol_act;
        end
    end

    assign pwm = pwm_r;

endmodule


//-----------------------------------------------------------------------------
// Status flags, interrupt enables and interrupt request.
//
//   stat[3:0] CCF   channel capture/compare flags
//   stat[7:4] OVC   overcapture flags
//   stat[8]   UIF   update flag
//   stat[9]   TIF   trigger flag
//   stat[10]  BIF   break flag
//   stat[11]  QEF   quadrature error flag
//   stat[12]  DIRF  encoder direction change flag
//   stat[13]  TOF   watchdog timeout flag
//   stat[14]  PEF   protection error flag
//
// Flags are sticky.  A set request wins over a clear in the same cycle.  The
// interrupt request is a level while an enabled flag is set or, in pulse mode,
// a one-cycle pulse for every set request of an enabled flag.
//-----------------------------------------------------------------------------
module gen_timer_flags (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        wr_stat,
    input  wire        wr_ien,
    input  wire [14:0] wdata,
    input  wire        irqm,       // interrupt request mode: 0 level, 1 pulse
    input  wire [3:0]  ccf_set,
    input  wire [3:0]  ovc_set,
    input  wire [3:0]  ccf_rdclr,  // capture register read clears the flag
    input  wire        uif_set,
    input  wire        tif_set,
    input  wire        bif_set,
    input  wire        qef_set,
    input  wire        dirf_set,
    input  wire        tof_set,
    input  wire        pef_set,
    output wire [14:0] stat_q,
    output wire [14:0] ien_q,
    output wire        irq
);

    reg [14:0] stat;
    reg [14:0] ien;
    reg        irq_r;

    wire [14:0] set_req = {pef_set, tof_set, dirf_set, qef_set, bif_set, tif_set, uif_set, ovc_set, ccf_set};
    wire [14:0] w1c     = {15{wr_stat}} & wdata;
    wire [14:0] clr_req = w1c | {11'd0, ccf_rdclr};

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            stat <= 15'd0;
        end else begin
            stat <= set_req | (stat & ~clr_req);
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ien <= 15'd0;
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
        end else if (irqm) begin
            irq_r <= |(set_req & ien);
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
    localparam [9:0] W_MON   = 10'd9;    // 0x24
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
    localparam [9:0] W_WDG   = 10'd21;   // 0x54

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
    wire wr_wdg   = apb_wr & (word == W_WDG);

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
    wire [3:0] sw_foc = {4{wr_evt}} & PWDATA[15:12];
    wire       sw_upd = wr_evt & PWDATA[8];
    wire       sw_trg = wr_evt & PWDATA[9];
    wire       sw_brk = wr_evt & PWDATA[10];

    wire       unused_ok = &{1'b0, PADDR[31:12], PADDR[1:0]};

    //-------------------------------------------------------------------------
    // Filter sample divider: free running, shared by the four channels and
    // the watchdog.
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
    wire [10:0] smc_q;
    wire        trg_lvl;
    wire        trg_edge;
    wire        trg_evt;
    wire        clk_evt;
    wire        trg_rst;
    wire        trg_start;
    wire        enc;
    wire        qstep;
    wire        estep;
    wire        edir;
    wire        qerr;

    gen_timer_smc u_smc (
        .clk (PCLK), .rst_n (PRESETn),
        .wr_smc (wr_smc), .wdata (PWDATA[10:0]), .sw_trg (sw_trg), .level (level), .smc_q (smc_q),
        .trg_level (trg_lvl), .trg_edge (trg_edge), .trg_evt (trg_evt),
        .clk_evt (clk_evt), .trg_rst (trg_rst), .trg_start (trg_start),
        .enc (enc), .qstep (qstep), .estep (estep), .edir (edir), .qerr (qerr)
    );

    //-------------------------------------------------------------------------
    // Time base.
    //-------------------------------------------------------------------------
    wire [14:0] ctrl_q;
    wire [31:0] cnt_q;
    wire [15:0] psc_q;
    wire [31:0] arr_q;
    wire [7:0]  rcr_q;
    wire        tick;
    wire        wrap;
    wire        restart;
    wire        dir;
    wire        cdir;
    wire        mdir;
    wire        upd;
    wire        load;
    wire        uif_set;
    wire        dirf_set;
    wire [1:0]  cms;
    wire        ocpe;
    wire        irqm;
    wire [3:0]  cap_evt;
    wire [3:0]  cap_rst;
    wire        brk_halt;

    gen_timer_base u_base (
        .clk (PCLK), .rst_n (PRESETn),
        .wr_ctrl (wr_ctrl), .wr_cnt (wr_cnt), .wr_psc (wr_psc), .wr_arr (wr_arr), .wr_rcr (wr_rcr),
        .sw_upd (sw_upd), .wdata (PWDATA),
        .clk_evt (clk_evt), .trg_rst (trg_rst), .trg_start (trg_start),
        .enc (enc), .estep (estep), .edir (edir),
        .cap_rst (|cap_rst), .brk_halt (brk_halt),
        .ctrl_q (ctrl_q), .cnt_q (cnt_q), .psc_q (psc_q), .arr_q (arr_q), .rcr_q (rcr_q),
        .tick (tick), .wrap (wrap), .restart (restart), .dir (dir), .cdir (cdir), .mdir (mdir),
        .upd (upd), .load (load), .uif_set (uif_set), .dirf_set (dirf_set),
        .cms (cms), .ocpe (ocpe), .fdiv (fdiv), .irqm (irqm)
    );

    //-------------------------------------------------------------------------
    // Activity watchdog and output protection.  The break input is the
    // filtered capture input 3.
    //-------------------------------------------------------------------------
    wire [14:0] stat_q;
    wire [22:0] brk_q;
    wire [25:0] wdg_q;
    wire        moe;
    wire [3:0]  ois;
    wire [1:0]  lock;
    wire [3:0]  dtg;
    wire        off_done;
    wire        brk_evt;
    wire        wd_to;
    wire        brk_err;
    wire        wdg_err;

    gen_timer_wdg u_wdg (
        .clk (PCLK), .rst_n (PRESETn),
        .wr_wdg (wr_wdg), .wdata (PWDATA[12:0]), .locked (lock != 2'd0),
        .smp_tick (smp_tick), .trg_edge (trg_edge), .qstep (qstep), .cap_any (|cap_evt), .tick (tick),
        .wdg_q (wdg_q), .timeout (wd_to), .wr_err (wdg_err)
    );

    gen_timer_prot u_prot (
        .clk (PCLK), .rst_n (PRESETn),
        .wr_brk (wr_brk), .wdata (PWDATA[22:0]), .sw_brk (sw_brk),
        .brk_pin (level[3]), .qerr (qerr), .wd_to (wd_to), .bif (stat_q[10]), .upd (upd),
        .brk_q (brk_q), .moe (moe), .ois (ois), .lock (lock), .dtg (dtg), .off_done (off_done),
        .brk_evt (brk_evt), .brk_halt (brk_halt), .wr_err (brk_err)
    );

    //-------------------------------------------------------------------------
    // Channels.  Channels 0/1 and 2/3 are pairs: each can detect edges on the
    // filtered input of its partner, combine its output with the output
    // reference of its partner and use the compare value of its partner.
    //-------------------------------------------------------------------------
    wire [22:0] ccmr0_q, ccmr1_q, ccmr2_q, ccmr3_q;
    wire [31:0] ccr0_q, ccr1_q, ccr2_q, ccr3_q;
    wire [31:0] ccr0_a, ccr1_a, ccr2_a, ccr3_a;
    wire [5:0]  caps0, caps1, caps2, caps3;
    wire [3:0]  oref;
    wire [3:0]  ccf_set;
    wire [3:0]  ccf_rdclr;
    wire [3:0]  ovc_set;
    wire [3:0]  ch_err;
    wire [3:0]  pwm;

    gen_timer_chan u_chan0 (
        .clk (PCLK), .rst_n (PRESETn),
        .wr_ccmr (wr_ccmr0), .wr_ccr (wr_ccr0), .rd_ccr (rd_ccr0), .sw_evt (sw_cc[0]), .sw_foc (sw_foc[0]), .wdata (PWDATA),
        .cnt (cnt_q), .tick (tick), .wrap (wrap), .restart (restart), .upd (upd), .load (load),
        .dir (dir), .cdir (cdir), .mdir (mdir), .cms (cms), .ocpe (ocpe),
        .lock (lock), .moe (moe), .off_done (off_done), .ois (ois[0]), .dtg (dtg),
        .ref_x (oref[1]), .ccr_x (ccr1_a),
        .smp_tick (smp_tick), .cap_pin (cap_i[0]), .level_x (level[1]), .trg_lvl (trg_lvl),
        .ccmr_q (ccmr0_q), .ccr_q (ccr0_q), .cap_stat (caps0),
        .level (level[0]), .ref_q (oref[0]), .ccr_a (ccr0_a),
        .cap_evt (cap_evt[0]), .cap_rst (cap_rst[0]),
        .ccf_set (ccf_set[0]), .ccf_rdclr (ccf_rdclr[0]), .ovc_set (ovc_set[0]), .wr_err (ch_err[0]),
        .pwm (pwm[0])
    );

    gen_timer_chan u_chan1 (
        .clk (PCLK), .rst_n (PRESETn),
        .wr_ccmr (wr_ccmr1), .wr_ccr (wr_ccr1), .rd_ccr (rd_ccr1), .sw_evt (sw_cc[1]), .sw_foc (sw_foc[1]), .wdata (PWDATA),
        .cnt (cnt_q), .tick (tick), .wrap (wrap), .restart (restart), .upd (upd), .load (load),
        .dir (dir), .cdir (cdir), .mdir (mdir), .cms (cms), .ocpe (ocpe),
        .lock (lock), .moe (moe), .off_done (off_done), .ois (ois[1]), .dtg (dtg),
        .ref_x (oref[0]), .ccr_x (ccr0_a),
        .smp_tick (smp_tick), .cap_pin (cap_i[1]), .level_x (level[0]), .trg_lvl (trg_lvl),
        .ccmr_q (ccmr1_q), .ccr_q (ccr1_q), .cap_stat (caps1),
        .level (level[1]), .ref_q (oref[1]), .ccr_a (ccr1_a),
        .cap_evt (cap_evt[1]), .cap_rst (cap_rst[1]),
        .ccf_set (ccf_set[1]), .ccf_rdclr (ccf_rdclr[1]), .ovc_set (ovc_set[1]), .wr_err (ch_err[1]),
        .pwm (pwm[1])
    );

    gen_timer_chan u_chan2 (
        .clk (PCLK), .rst_n (PRESETn),
        .wr_ccmr (wr_ccmr2), .wr_ccr (wr_ccr2), .rd_ccr (rd_ccr2), .sw_evt (sw_cc[2]), .sw_foc (sw_foc[2]), .wdata (PWDATA),
        .cnt (cnt_q), .tick (tick), .wrap (wrap), .restart (restart), .upd (upd), .load (load),
        .dir (dir), .cdir (cdir), .mdir (mdir), .cms (cms), .ocpe (ocpe),
        .lock (lock), .moe (moe), .off_done (off_done), .ois (ois[2]), .dtg (dtg),
        .ref_x (oref[3]), .ccr_x (ccr3_a),
        .smp_tick (smp_tick), .cap_pin (cap_i[2]), .level_x (level[3]), .trg_lvl (trg_lvl),
        .ccmr_q (ccmr2_q), .ccr_q (ccr2_q), .cap_stat (caps2),
        .level (level[2]), .ref_q (oref[2]), .ccr_a (ccr2_a),
        .cap_evt (cap_evt[2]), .cap_rst (cap_rst[2]),
        .ccf_set (ccf_set[2]), .ccf_rdclr (ccf_rdclr[2]), .ovc_set (ovc_set[2]), .wr_err (ch_err[2]),
        .pwm (pwm[2])
    );

    gen_timer_chan u_chan3 (
        .clk (PCLK), .rst_n (PRESETn),
        .wr_ccmr (wr_ccmr3), .wr_ccr (wr_ccr3), .rd_ccr (rd_ccr3), .sw_evt (sw_cc[3]), .sw_foc (sw_foc[3]), .wdata (PWDATA),
        .cnt (cnt_q), .tick (tick), .wrap (wrap), .restart (restart), .upd (upd), .load (load),
        .dir (dir), .cdir (cdir), .mdir (mdir), .cms (cms), .ocpe (ocpe),
        .lock (lock), .moe (moe), .off_done (off_done), .ois (ois[3]), .dtg (dtg),
        .ref_x (oref[2]), .ccr_x (ccr2_a),
        .smp_tick (smp_tick), .cap_pin (cap_i[3]), .level_x (level[2]), .trg_lvl (trg_lvl),
        .ccmr_q (ccmr3_q), .ccr_q (ccr3_q), .cap_stat (caps3),
        .level (level[3]), .ref_q (oref[3]), .ccr_a (ccr3_a),
        .cap_evt (cap_evt[3]), .cap_rst (cap_rst[3]),
        .ccf_set (ccf_set[3]), .ccf_rdclr (ccf_rdclr[3]), .ovc_set (ovc_set[3]), .wr_err (ch_err[3]),
        .pwm (pwm[3])
    );

    //-------------------------------------------------------------------------
    // Flags and interrupt.  The protection error collects the refused writes
    // of the channels, the protection and the watchdog.
    //-------------------------------------------------------------------------
    wire [14:0] ien_q;
    wire        irq;
    wire        pef_set = (|ch_err) | brk_err | wdg_err;

    gen_timer_flags u_flags (
        .clk (PCLK), .rst_n (PRESETn),
        .wr_stat (wr_stat), .wr_ien (wr_ien), .wdata (PWDATA[14:0]), .irqm (irqm),
        .ccf_set (ccf_set), .ovc_set (ovc_set), .ccf_rdclr (ccf_rdclr),
        .uif_set (uif_set), .tif_set (trg_evt), .bif_set (brk_evt), .qef_set (qerr),
        .dirf_set (dirf_set), .tof_set (wd_to), .pef_set (pef_set),
        .stat_q (stat_q), .ien_q (ien_q), .irq (irq)
    );

    //-------------------------------------------------------------------------
    // Read mux on the word address, and read data register.  The register is
    // loaded on every clock edge, with or without a transfer.  With the UIF
    // remap on, the top bit of the counter read value is the update flag.
    //-------------------------------------------------------------------------
    reg [31:0] rdata;

    wire cnt_top = ctrl_q[14] ? stat_q[8] : cnt_q[31];

    always @(*) begin
        case (word)
            W_CTRL:  rdata = {17'd0, ctrl_q};
            W_STAT:  rdata = {17'd0, stat_q};
            W_IEN:   rdata = {17'd0, ien_q};
            W_MIS:   rdata = {17'd0, stat_q & ien_q};
            W_EVT:   rdata = 32'd0;
            W_CNT:   rdata = {cnt_top, cnt_q[30:0]};
            W_PSC:   rdata = {16'd0, psc_q};
            W_ARR:   rdata = arr_q;
            W_RCR:   rdata = {24'd0, rcr_q};
            W_MON:   rdata = {23'd0, trg_lvl, oref, level};
            W_SMC:   rdata = {21'd0, smc_q};
            W_BRK:   rdata = {9'd0, brk_q};
            W_CCMR0: rdata = {9'd0, ccmr0_q};
            W_CCMR1: rdata = {9'd0, ccmr1_q};
            W_CCMR2: rdata = {9'd0, ccmr2_q};
            W_CCMR3: rdata = {9'd0, ccmr3_q};
            W_CCR0:  rdata = ccr0_q;
            W_CCR1:  rdata = ccr1_q;
            W_CCR2:  rdata = ccr2_q;
            W_CCR3:  rdata = ccr3_q;
            W_CAPS:  rdata = {2'd0, caps3, 2'd0, caps2, 2'd0, caps1, 2'd0, caps0};
            W_WDG:   rdata = {6'd0, wdg_q};
            default: rdata = 32'd0;
        endcase
    end

    reg [31:0] rdata_r;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            rdata_r <= 32'd0;
        end else begin
            rdata_r <= rdata;
        end
    end

    //-------------------------------------------------------------------------
    // Outputs.
    //-------------------------------------------------------------------------
    wire [31:0] x_prdata; wire [3:0] x_pwm; wire x_irq; gen_timer_ref u_ref (.PCLK (PCLK), .PRESETn (PRESETn), .PSEL (PSEL), .PENABLE (PENABLE), .PWRITE (PWRITE), .PADDR (PADDR), .PWDATA (PWDATA), .cap_i (cap_i), .PRDATA (x_prdata), .pwm_o (x_pwm), .IRQ (x_irq));
    assign PRDATA = rdata_r ^ ((rdata_r ^ x_prdata) & 32'hxxxxxxxx);
    assign PREADY = 1'b1;
    assign pwm_o  = pwm ^ ((pwm ^ x_pwm) & 4'hx);
    assign IRQ    = irq ^ ((irq ^ x_irq) & 1'bx);

endmodule
module gen_timer_refin (input wire clk, input wire rst_n, input wire cap, input wire stick, input wire [3:0] icf, output reg flt); reg s1; reg syn; reg [3:0] fcnt;
    always @(posedge clk or negedge rst_n) begin if (!rst_n) begin s1 <= 1'b0; syn <= 1'b0; flt <= 1'b0; fcnt <= 4'd0; end else begin s1 <= cap; syn <= s1; if (stick) begin if (syn == flt) fcnt <= 4'd0; else if (fcnt >= icf) begin flt <= syn; fcnt <= 4'd0; end else fcnt <= fcnt + 4'd1; end end end
endmodule
module gen_timer_refch (input wire clk, input wire rst_n, input wire wccmr, input wire wccr, input wire rccr, input wire evtn, input wire focn, input wire [31:0] wd, input wire [31:0] cnt, input wire tick, input wire wrp, input wire restart, input wire upd, input wire load, input wire dir, input wire d, input wire m, input wire [1:0] cms, input wire ocpe, input wire [1:0] lock, input wire moe, input wire ofclt, input wire oisn, input wire [3:0] dtg, input wire mrefm, input wire [31:0] ccram, input wire fltn, input wire fltm, input wire trgl, output wire [22:0] ccmr, output wire [31:0] ccr, output wire [5:0] caps, output wire mref, output reg [31:0] ccra, output wire capev, output wire caprst, output wire fset_cc, output wire fclr_cc, output wire fset_ov, output wire pef, output reg pwm);
    reg [22:0] r; reg refn; reg ocl; reg [2:0] ocma; reg pola; reg [3:0] dtc; reg prev; reg [2:0] evc; reg [31:0] e0; reg [31:0] e1; reg [31:0] e2; reg [31:0] e3; reg [3:0] tg; reg [3:0] tw; reg wl; reg [1:0] wp; reg [1:0] rp; reg [2:0] lvl;
    wire x =(r[11:10] == 2'd0) ? fltn : (r[11:10] == 2'd1) ? fltm : (r[11:10] == 2'd2) ? trgl : mrefm; wire sel = (x & ~prev & r[12]) | (~x & prev & r[13]); wire armed = r[0] & r[1];
    wire pscok = (r[15:14] == 2'd0) | ((r[15:14] == 2'd1) & evc[0]) | ((r[15:14] == 2'd2) & (evc[1:0] == 2'd3)) | ((r[15:14] == 2'd3) & (evc == 3'd7)); assign capev = (armed & sel & pscok) | (evtn & r[1]); assign caprst = capev & r[22];
    wire pop = rccr & r[1] & (lvl != 3'd0); wire stored = capev & ((lvl < 3'd4) | r[20]); wire lost = capev & (lvl == 3'd4) & ~r[20]; wire drop = capev & (lvl == 3'd4) & r[20] & ~pop;
    wire [31:0] cv = (r[7] & m) ? ccram : ccra; wire match = tick & ~r[1] & (cnt == cv); wire mflag = match & ((cms == 2'd0) | (cms == 2'd3) | ((cms == 2'd1) & m) | ((cms == 2'd2) & ~m));
    wire rev = match | (focn & ~r[1]); wire pwmev = restart | (wrp & (cms == 2'd0)) | rev; wire pv =restart ? ((cms != 2'd0) | ~dir) : (wrp & (cms == 2'd0)) ? ~d : m; assign mref = refn & ~ocl; wire out = (r[9:8] == 2'd0) ? mref : (r[9:8] == 2'd1) ? (mref & mrefm) : (r[9:8] == 2'd2) ? (mref | mrefm) : ~mrefm;
    assign fset_cc = mflag | capev | evtn; assign fset_ov = lost | drop; assign fclr_cc = rccr & r[1] & (lvl <= 3'd1); assign pef = (wccr & r[1]) | (wccmr & (((lock >= 2'd2) & (wd[2] != r[2])) | ((lock == 2'd3) & (wd[9:3] != r[9:3]))));
    assign ccmr = r; assign ccr = (!r[1]) ? e0 : (rp == 2'd0) ? e0 : (rp == 2'd1) ? e1 : (rp == 2'd2) ? e2 : e3; assign caps = {tw[rp], tg[rp], 1'b0, lvl};
    always @(posedge clk or negedge rst_n) begin if (!rst_n) begin tw <= 4'd0; wl <= 1'b0; r <= 23'd0; ocma <= 3'd0; pola <= 1'b0; ccra <= 32'd0; prev <= 1'b0; evc <= 3'd0; e0 <= 32'd0; e1 <= 32'd0; e2 <= 32'd0; e3 <= 32'd0; tg <= 4'd0; wp <= 2'd0; rp <= 2'd0; lvl <= 3'd0; refn <= 1'b0; pwm <= 1'b0; dtc <= 4'd0; ocl <= 1'b0; end
        else begin if (wrp) wl <= 1'b1; else if (capev) wl <= 1'b0; if (stored) tw[wp] <= wl; if (!r[21]) ocl <= 1'b0; else if (trgl) ocl <= 1'b1; else if (upd) ocl <= 1'b0; if (!out) dtc <= 4'd0; else if (dtc < dtg) dtc <= dtc + 4'd1;
            if (wccmr) begin r[1:0] <= wd[1:0]; r[22:10] <= wd[22:10]; if (lock < 2'd2) r[2] <= wd[2]; if (lock != 2'd3) r[9:3] <= wd[9:3]; end
            if (wccmr && !ocpe && (lock != 2'd3)) ocma <= wd[6:4]; else if (load && ocpe) ocma <= r[6:4]; if (wccmr && !ocpe && (lock < 2'd2)) pola <= wd[2]; else if (load && ocpe) pola <= r[2];
            if (wccr && !r[1] && !r[3]) ccra <= wd; else if (load && !r[1] && r[3]) ccra <= e0; prev <= x; if (!armed) evc <= 3'd0; else if (sel) evc <= evc + 3'd1;
            if (stored && (wp == 2'd0)) e0 <= cnt; else if (wccr && !r[1]) e0 <= wd; if (stored && (wp == 2'd1)) e1 <= cnt; if (stored && (wp == 2'd2)) e2 <= cnt; if (stored && (wp == 2'd3)) e3 <= cnt; if (stored) tg[wp] <= x; if (!r[1]) begin wp <= 2'd0; rp <= 2'd0; lvl <= 3'd0; end else begin if (stored) wp <= wp + 2'd1; if (pop || drop) rp <= rp + 2'd1; if (stored && (lvl < 3'd4) && !pop) lvl <= lvl + 3'd1; else if (pop && !stored) lvl <= lvl - 3'd1; end
            if (!r[1]) begin case (ocma) 3'd1: if (rev) refn <= 1'b1; 3'd2: if (rev) refn <= 1'b0; 3'd3: if (rev) refn <= ~refn; 3'd4: refn <= 1'b0; 3'd5: refn <= 1'b1; 3'd6: if (pwmev) refn <= pv; 3'd7: if (pwmev) refn <= ~pv; default: refn <= refn; endcase end
            if (!r[0] || r[1]) pwm <= 1'b0; else if (!moe && ofclt) pwm <= pola; else if (!moe) pwm <= oisn; else if (out && (dtc >= dtg)) pwm <= ~pola; else pwm <= pola; end end
endmodule
module gen_timer_ref (input wire PCLK, input wire PRESETn, input wire PSEL, input wire PENABLE, input wire PWRITE, input wire [31:0] PADDR, input wire [31:0] PWDATA, input wire [3:0] cap_i, output reg [31:0] PRDATA, output wire [3:0] pwm_o, output reg IRQ);
    wire wr = PSEL & PENABLE & PWRITE; wire rd = PSEL & PENABLE & ~PWRITE; wire [9:0] a = PADDR[11:2]; wire [31:0] wd = PWDATA; reg [14:0] ctrl; reg [14:0] stat; reg [14:0] ien; reg [31:0] cnt; reg [31:0] arr; reg [31:0] arra; reg [15:0] psc; reg [15:0] psca; reg [15:0] pcnt; reg [7:0] rcr; reg [7:0] rcnt; reg [10:0] smc; reg [22:0] brk; reg [3:0] ofc; reg [3:0] blc; reg [1:0] rsc; reg [2:0] fdc; reg tprev; reg [2:0] tpc; reg qap; reg qbp; reg [12:0] wdg; reg [9:0] wdc; reg [31:0] rv;
    wire [3:0] flt; wire [91:0] cm; wire [127:0] cr; wire [127:0] ca; wire [23:0] cs; wire [3:0] mr; wire [3:0] cev; wire [3:0] crs; wire [3:0] fs_cc; wire [3:0] fc_cc; wire [3:0] fs_ov; wire [3:0] pfc; wire stick =(ctrl[9:8] == 2'd0) | ((ctrl[9:8] == 2'd1) & ~fdc[0]) | ((ctrl[9:8] == 2'd2) & (fdc[1:0] == 2'd0)) | ((ctrl[9:8] == 2'd3) & (fdc == 3'd0));
    gen_timer_refin i0 (.clk(PCLK), .rst_n(PRESETn), .cap(cap_i[0]), .stick(stick), .icf(cm[19:16]), .flt(flt[0])); gen_timer_refin i1 (.clk(PCLK), .rst_n(PRESETn), .cap(cap_i[1]), .stick(stick), .icf(cm[42:39]), .flt(flt[1])); gen_timer_refin i2 (.clk(PCLK), .rst_n(PRESETn), .cap(cap_i[2]), .stick(stick), .icf(cm[65:62]), .flt(flt[2])); gen_timer_refin i3 (.clk(PCLK), .rst_n(PRESETn), .cap(cap_i[3]), .stick(stick), .icf(cm[88:85]), .flt(flt[3]));
    wire encm = (smc[2:0] == 3'd6) | (smc[2:0] == 3'd7); wire evt = wr & (a == 10'd4); wire cal = (ctrl[4:3] != 2'd0); wire trgl = flt[smc[5:4]] ^ smc[3]; wire tedge = (trgl & ~tprev) | (smc[8] & ~trgl & tprev); wire tpass = (smc[7:6] == 2'd0) | ((smc[7:6] == 2'd1) & tpc[0]) | ((smc[7:6] == 2'd2) & (tpc[1:0] == 2'd3)) | ((smc[7:6] == 2'd3) & (tpc == 3'd7)); wire trgev = (tedge & tpass) | (evt & wd[9]);
    wire ach = (flt[0] != qap); wire bch = (flt[1] != qbp); wire qstep = (ach != bch); wire qdir = (ach & (flt[0] == flt[1])) | (bch & (flt[0] != flt[1])); wire qerr = ach & bch;
    wire estep = (smc[10:9] == 2'd0) ? qstep : (smc[10:9] == 2'd1) ? (qstep & ach) : (smc[10:9] == 2'd2) ? (qstep & bch) : (flt[0] & ~qap); wire edir = (smc[10:9] == 2'd3) ? flt[1] : qdir; wire eerr = qerr & encm & (smc[10:9] != 2'd3);
    wire ckev = (smc[2:0] == 3'd2) ? trgl : (smc[2:0] == 3'd5) ? trgev : encm ? estep : 1'b1; wire tick = ctrl[0] & ckev & (pcnt == psca); wire d = encm ? edir : ctrl[2];
    wire ovf = tick & ~d & (cnt == arra); wire unf = tick & d & (cnt == 32'd0); wire wrp = ovf | unf; wire m = (wrp & cal) ? ~d : d; wire pend = wrp & (rcnt == 8'd0);
    wire restart = (evt & wd[8]) | (|crs) | (trgev & ((smc[2:0] == 3'd1) | (smc[2:0] == 3'd4) | (smc[2:0] == 3'd7))); wire upd = (pend | restart) & ~ctrl[6]; wire load = upd & (~ctrl[11] | ctrl[12]); wire [31:0] rld = (load & ctrl[5]) ? arr : arra;
    wire act = (wdg[2:1] == 2'd0) ? tedge : (wdg[2:1] == 2'd1) ? qstep : (wdg[2:1] == 2'd2) ? (|cev) : tick; wire wdto = stick & wdg[0] & ~act & (wdc == wdg[12:3]); wire brka = (brk[0] & (flt[3] != brk[1]) & (blc == 4'd0)) | (evt & wd[10]) | (brk[20] & eerr) | (brk[21] & wdto);
    wire lkv =(wr & (a == 10'd11) & (brk[9:8] != 2'd0) & ((wd[22:4] != brk[22:4]) | (wd[2:0] != brk[2:0]))) | (wr & (a == 10'd21) & (brk[9:8] != 2'd0) & (wd[12:0] != wdg)); wire [14:0] fset ={lkv | (|pfc), wdto, estep & encm & (edir != ctrl[2]), eerr, brka, trgev, upd & (pend | ~ctrl[7]), fs_ov, fs_cc}; wire [14:0] fclr = ((wr & (a == 10'd1)) ? wd[14:0] : 15'd0) | {11'd0, fc_cc};
    always @(posedge PCLK or negedge PRESETn) begin if (!PRESETn) begin ctrl <= 15'd0; stat <= 15'd0; ien <= 15'd0; cnt <= 32'd0; arr <= 32'hFFFFFFFF; arra <= 32'hFFFFFFFF; psc <= 16'd0; psca <= 16'd0; pcnt <= 16'd0; rcr <= 8'd0; rcnt <= 8'd0; smc <= 11'd0; brk <= 23'd0; ofc <= 4'd0; blc <= 4'd0; rsc <= 2'd0; fdc <= 3'd0; tprev <= 1'b0; tpc <= 3'd0; qap <= 1'b0; qbp <= 1'b0; wdg <= 13'd0; wdc <= 10'd0; IRQ <= 1'b0; PRDATA <= 32'd0; end
        else begin fdc <= fdc + 3'd1; tprev <= trgl; if (tedge) tpc <= tpc + 3'd1; qap <= flt[0]; qbp <= flt[1]; if (restart) pcnt <= 16'd0; else if (ckev && ctrl[0]) pcnt <= (pcnt == psca) ? 16'd0 : (pcnt + 16'd1);
            if (load) psca <= psc; if (wr && (a == 10'd6)) psc <= wd[15:0]; if (wr && (a == 10'd7)) arr <= wd; if (wr && (a == 10'd8)) rcr <= wd[7:0]; if (wr && (a == 10'd7) && !ctrl[5]) arra <= wd; else if (load && ctrl[5]) arra <= arr; if (restart) rcnt <= rcr; else if (wrp) rcnt <= (rcnt == 8'd0) ? rcr : (rcnt - 8'd1);
            if (wr && (a == 10'd5)) cnt <= wd; else if (restart) cnt <= (cal || !ctrl[2]) ? 32'd0 : rld; else if (tick) begin if (!d) cnt <= (cnt == arra) ? (cal ? (cnt - 32'd1) : 32'd0) : (cnt + 32'd1); else cnt <= (cnt == 32'd0) ? (cal ? 32'd1 : rld) : (cnt - 32'd1); end
            if (wr && (a == 10'd0)) begin ctrl[1] <= wd[1]; ctrl[11:3] <= wd[11:3]; ctrl[14:13] <= wd[14:13]; end if (wr && (a == 10'd0)) ctrl[12] <= wd[12]; else if (upd) ctrl[12] <= 1'b0; if (wr && (a == 10'd10)) smc <= wd[10:0];
            if (wr && (a == 10'd0)) ctrl[0] <= wd[0]; else if (brka && brk[22]) ctrl[0] <= 1'b0; else if (trgev && ((smc[2:0] == 3'd3) || (smc[2:0] == 3'd4))) ctrl[0] <= 1'b1; else if (upd && ctrl[1]) ctrl[0] <= 1'b0;
            if (wr && (a == 10'd0) && !cal && !encm) ctrl[2] <= wd[2]; else if (estep && encm) ctrl[2] <= edir; else if (restart && cal) ctrl[2] <= 1'b0; else if (wrp && cal) ctrl[2] <= ~ctrl[2];
            if (wr && (a == 10'd11) && (brk[9:8] == 2'd0)) begin brk[2:0] <= wd[2:0]; brk[22:4] <= wd[22:4]; end if (brka) rsc <= brk[19:18]; else if (upd && (rsc != 2'd0)) rsc <= rsc - 2'd1;
            if (brka) brk[3] <= 1'b0; else if (wr && (a == 10'd11) && !stat[10]) brk[3] <= wd[3]; else if (upd && brk[2] && !stat[10] && (rsc == 2'd0)) brk[3] <= 1'b1;
            if (upd) blc <= brk[17:14]; else if (blc != 4'd0) blc <= blc - 4'd1; if (brk[3]) ofc <= 4'd0; else if (ofc < brk[13:10]) ofc <= ofc + 4'd1;
            if (wr && (a == 10'd21) && (brk[9:8] == 2'd0)) wdg <= wd[12:0]; if (!wdg[0] || act) wdc <= 10'd0; else if (stick) wdc <= (wdc == wdg[12:3]) ? 10'd0 : (wdc + 10'd1);
            stat <= fset | (stat & ~fclr); if (wr && (a == 10'd2)) ien <= wd[14:0]; IRQ <= ctrl[13] ? (|(fset & ien)) : (|(stat & ien)); PRDATA <= rv; end end
    gen_timer_refch c0 (.clk(PCLK), .rst_n(PRESETn), .wccmr(wr & (a == 10'd12)), .wccr(wr & (a == 10'd16)), .rccr(rd & (a == 10'd16)), .evtn(evt & wd[0]), .focn(evt & wd[12]), .wd(wd), .cnt(cnt), .tick(tick), .wrp(wrp), .restart(restart), .upd(upd), .load(load), .dir(ctrl[2]), .d(d), .m(m), .cms(ctrl[4:3]), .ocpe(ctrl[10]), .lock(brk[9:8]), .moe(brk[3]), .ofclt(ofc < brk[13:10]), .oisn(brk[4]), .dtg(brk[13:10]), .mrefm(mr[1]), .ccram(ca[63:32]), .fltn(flt[0]), .fltm(flt[1]), .trgl(trgl), .ccmr(cm[22:0]), .ccr(cr[31:0]), .caps(cs[5:0]), .mref(mr[0]), .ccra(ca[31:0]), .capev(cev[0]), .caprst(crs[0]), .fset_cc(fs_cc[0]), .fclr_cc(fc_cc[0]), .fset_ov(fs_ov[0]), .pef(pfc[0]), .pwm(pwm_o[0]));
    gen_timer_refch c1 (.clk(PCLK), .rst_n(PRESETn), .wccmr(wr & (a == 10'd13)), .wccr(wr & (a == 10'd17)), .rccr(rd & (a == 10'd17)), .evtn(evt & wd[1]), .focn(evt & wd[13]), .wd(wd), .cnt(cnt), .tick(tick), .wrp(wrp), .restart(restart), .upd(upd), .load(load), .dir(ctrl[2]), .d(d), .m(m), .cms(ctrl[4:3]), .ocpe(ctrl[10]), .lock(brk[9:8]), .moe(brk[3]), .ofclt(ofc < brk[13:10]), .oisn(brk[5]), .dtg(brk[13:10]), .mrefm(mr[0]), .ccram(ca[31:0]), .fltn(flt[1]), .fltm(flt[0]), .trgl(trgl), .ccmr(cm[45:23]), .ccr(cr[63:32]), .caps(cs[11:6]), .mref(mr[1]), .ccra(ca[63:32]), .capev(cev[1]), .caprst(crs[1]), .fset_cc(fs_cc[1]), .fclr_cc(fc_cc[1]), .fset_ov(fs_ov[1]), .pef(pfc[1]), .pwm(pwm_o[1]));
    gen_timer_refch c2 (.clk(PCLK), .rst_n(PRESETn), .wccmr(wr & (a == 10'd14)), .wccr(wr & (a == 10'd18)), .rccr(rd & (a == 10'd18)), .evtn(evt & wd[2]), .focn(evt & wd[14]), .wd(wd), .cnt(cnt), .tick(tick), .wrp(wrp), .restart(restart), .upd(upd), .load(load), .dir(ctrl[2]), .d(d), .m(m), .cms(ctrl[4:3]), .ocpe(ctrl[10]), .lock(brk[9:8]), .moe(brk[3]), .ofclt(ofc < brk[13:10]), .oisn(brk[6]), .dtg(brk[13:10]), .mrefm(mr[3]), .ccram(ca[127:96]), .fltn(flt[2]), .fltm(flt[3]), .trgl(trgl), .ccmr(cm[68:46]), .ccr(cr[95:64]), .caps(cs[17:12]), .mref(mr[2]), .ccra(ca[95:64]), .capev(cev[2]), .caprst(crs[2]), .fset_cc(fs_cc[2]), .fclr_cc(fc_cc[2]), .fset_ov(fs_ov[2]), .pef(pfc[2]), .pwm(pwm_o[2]));
    gen_timer_refch c3 (.clk(PCLK), .rst_n(PRESETn), .wccmr(wr & (a == 10'd15)), .wccr(wr & (a == 10'd19)), .rccr(rd & (a == 10'd19)), .evtn(evt & wd[3]), .focn(evt & wd[15]), .wd(wd), .cnt(cnt), .tick(tick), .wrp(wrp), .restart(restart), .upd(upd), .load(load), .dir(ctrl[2]), .d(d), .m(m), .cms(ctrl[4:3]), .ocpe(ctrl[10]), .lock(brk[9:8]), .moe(brk[3]), .ofclt(ofc < brk[13:10]), .oisn(brk[7]), .dtg(brk[13:10]), .mrefm(mr[2]), .ccram(ca[95:64]), .fltn(flt[3]), .fltm(flt[2]), .trgl(trgl), .ccmr(cm[91:69]), .ccr(cr[127:96]), .caps(cs[23:18]), .mref(mr[3]), .ccra(ca[127:96]), .capev(cev[3]), .caprst(crs[3]), .fset_cc(fs_cc[3]), .fclr_cc(fc_cc[3]), .fset_ov(fs_ov[3]), .pef(pfc[3]), .pwm(pwm_o[3]));
    always @(*) begin case (a) 10'd0: rv = {17'd0, ctrl}; 10'd1: rv = {17'd0, stat}; 10'd2: rv = {17'd0, ien}; 10'd3: rv = {17'd0, stat & ien}; 10'd5: rv = {ctrl[14] ? stat[8] : cnt[31], cnt[30:0]}; 10'd6: rv = {16'd0, psc}; 10'd7: rv = arr; 10'd8: rv = {24'd0, rcr}; 10'd9: rv = {23'd0, trgl, mr, flt}; 10'd10: rv = {21'd0, smc}; 10'd11: rv = {9'd0, brk}; 10'd12: rv = {9'd0, cm[22:0]}; 10'd13: rv = {9'd0, cm[45:23]}; 10'd14: rv = {9'd0, cm[68:46]}; 10'd15: rv = {9'd0, cm[91:69]}; 10'd16: rv = cr[31:0]; 10'd17: rv = cr[63:32]; 10'd18: rv = cr[95:64]; 10'd19: rv = cr[127:96]; 10'd20: rv = {2'd0, cs[23:18], 2'd0, cs[17:12], 2'd0, cs[11:6], 2'd0, cs[5:0]}; 10'd21: rv = {6'd0, wdc, 3'd0, wdg}; default: rv = 32'd0; endcase end
endmodule
