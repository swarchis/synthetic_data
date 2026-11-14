//==============================================================================
// gen_r3_fable.v
//
// gen_timer : general-purpose 32-bit timer with an APB3 slave port.
//
//   * 32-bit counter, 16-bit prescaler with a preloaded divider
//   * up, down and center-aligned counting, one-pulse mode
//   * repetition counter: only every (RCR + 1)-th overflow / underflow is an
//     update event
//   * period (ARR) and compare (CCRn) shadow registers, loaded at the update
//     event; software update command
//   * slave modes driven by a selected channel input: reset, gated, start,
//     reset + start, external clock (with a trigger prescaler), and a
//     quadrature encoder mode on channels 0 and 1
//   * four channels, each either input capture or output compare / PWM
//   * capture inputs: two-flop synchronizer, consecutive-sample filter that
//     samples at a programmable rate, edge select, event prescaler,
//     alternate (paired) input select, two-entry capture buffer
//   * output protection: a break input (one of the filtered pins) or a
//     software break puts the outputs at their safe levels until software
//     re-arms them or, optionally, until the next update event
//   * sticky status flags (update, trigger, break, encoder error,
//     capture/compare, overcapture) with write-1-to-clear, interrupt
//     enables, registered interrupt request
//
// Modules in this file
//   gen_timer          top: APB decode, control registers, wiring, read mux
//   gen_timer_presc    prescaler: divider shadow, prescaler counter, count tick
//   gen_timer_count    counter, period shadow, repetition counter, updates
//   gen_timer_slave    slave-mode controller: trigger, gate, clock events
//   gen_timer_fdiv     sample divider of the capture input filters
//   gen_timer_sync     two-flop synchronizer
//   gen_timer_filter   capture input filter
//   gen_timer_chan     one capture / compare channel
//   gen_timer_brk      output protection (break)
//   gen_timer_flags    status flags, interrupt enables, interrupt request
//
// One clock (PCLK).  Asynchronous active-low reset (PRESETn).  Every
// register has a reset value.
//==============================================================================


//------------------------------------------------------------------------------
// gen_timer_presc
//
// The prescaler counter advances on clock events.  A count tick is a clock
// event taken while the prescaler counter equals the active divider.  The
// active divider is a shadow of the PSC register and is loaded only at an
// update event.  A forced update restarts the prescaler counter.
//------------------------------------------------------------------------------
module gen_timer_presc (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        ce,        // clock event
    input  wire        fupd,      // forced update
    input  wire        uev,       // update event: load the shadow
    input  wire [15:0] psc,       // PSC register (preload value)
    output wire        tick       // count tick
);

    reg  [15:0] div_sh;           // active divider (shadow of PSC)
    reg  [15:0] div_cnt;          // prescaler counter

    wire        div_hit = (div_cnt == div_sh);

    assign tick = ce & div_hit;

    // active divider
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            div_sh <= 16'h0000;
        end else if (uev) begin
            div_sh <= psc;
        end
    end

    // prescaler counter
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            div_cnt <= 16'h0000;
        end else if (fupd) begin
            div_cnt <= 16'h0000;
        end else if (ce) begin
            if (div_hit) begin
                div_cnt <= 16'h0000;
            end else begin
                div_cnt <= div_cnt + 16'h0001;
            end
        end
    end

endmodule


//------------------------------------------------------------------------------
// gen_timer_count
//
// 32-bit counter.  The active period is the ARR register itself while the
// period preload is off (arpe = 0) and the period shadow while it is on.
// The shadow follows ARR on every clock while the preload is off and is
// loaded at every update event.
//
// "wrap" marks a count tick taken at the limit of the count direction
// (counter at or above the active period when counting up, counter at zero
// when counting down).  In edge-aligned counting the counter restarts from
// the other end; in center-aligned counting it turns around (the direction
// bit itself lives in the top module).
//
// The repetition counter counts limit ticks.  Only a limit tick taken while
// it is zero is a counter update event; that tick reloads it from RCR, any
// other limit tick decrements it.
//------------------------------------------------------------------------------
module gen_timer_count (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        tick,      // count tick
    input  wire        fupd,      // forced update
    input  wire        cnt_we,    // APB write to CNT
    input  wire [31:0] wdata,     // APB write data
    input  wire        center,    // center-aligned counting
    input  wire        down,      // count direction of this clock
    input  wire        dir,       // CTRL.DIR
    input  wire        arpe,      // period preload enable
    input  wire        udis,      // update disable
    input  wire [31:0] arr,       // ARR register (preload value)
    input  wire [7:0]  rcr,       // RCR register (repetition preload)
    output reg  [31:0] cnt,       // counter
    output reg  [7:0]  rep,       // repetition counter
    output wire        wrap,      // limit tick
    output wire        cnt_uev,   // counter update event
    output wire        uev        // update event
);

    reg  [31:0] arr_sh;           // period shadow

    // active period
    wire [31:0] period   = arpe ? arr_sh : arr;

    wire        at_top   = (cnt >= period);
    wire        at_zero  = (cnt == 32'h0000_0000);
    wire        at_lim   = down ? at_zero : at_top;

    assign wrap = tick & at_lim;

    // update events
    wire        rep_zero = (rep == 8'h00);
    wire        frc_uev  = fupd & ~udis;

    assign cnt_uev = wrap & rep_zero & ~udis;
    assign uev     = cnt_uev | frc_uev;

    // the value a down-counter restarts from: the period that is active
    // after this clock
    wire [31:0] reload   = (uev | ~arpe) ? arr : arr_sh;

    // period shadow
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            arr_sh <= 32'hFFFF_FFFF;
        end else if (uev | ~arpe) begin
            arr_sh <= arr;
        end
    end

    // repetition counter
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rep <= 8'h00;
        end else if (frc_uev) begin
            rep <= rcr;
        end else if (wrap) begin
            if (rep_zero) begin
                rep <= rcr;
            end else begin
                rep <= rep - 8'h01;
            end
        end
    end

    // counter value after a count tick
    reg  [31:0] cnt_tick;

    always @* begin
        if (!center) begin
            // edge-aligned
            if (!down) begin
                if (at_top) begin
                    cnt_tick = 32'h0000_0000;
                end else begin
                    cnt_tick = cnt + 32'h0000_0001;
                end
            end else begin
                if (at_zero) begin
                    cnt_tick = reload;
                end else begin
                    cnt_tick = cnt - 32'h0000_0001;
                end
            end
        end else begin
            // center-aligned: at the limit the direction reverses and the
            // counter steps in the new direction, unless it already sits at
            // the limit of the new direction
            if (down ^ at_lim) begin
                // step down
                if (at_zero) begin
                    cnt_tick = 32'h0000_0000;
                end else begin
                    cnt_tick = cnt - 32'h0000_0001;
                end
            end else begin
                // step up
                if (at_top) begin
                    cnt_tick = 32'h0000_0000;
                end else begin
                    cnt_tick = cnt + 32'h0000_0001;
                end
            end
        end
    end

    // counter value after a forced update
    wire [31:0] cnt_init = (dir & ~center) ? reload : 32'h0000_0000;

    // counter: APB write, then forced update, then count tick
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cnt <= 32'h0000_0000;
        end else if (cnt_we) begin
            cnt <= wdata;
        end else if (fupd) begin
            cnt <= cnt_init;
        end else if (tick) begin
            cnt <= cnt_tick;
        end
    end

endmodule


//------------------------------------------------------------------------------
// gen_timer_slave
//
// Slave-mode controller.  It works on the selected input of the channel
// chosen by TSEL (the trigger channel), using that channel's transition
// detector.
//
//   SMS  001 reset           a trigger is a forced update
//        010 gated           the prescaler runs only while the gate is active
//        011 start           a trigger sets EN
//        100 reset + start   both
//        101 external clock  the prescaler advances on triggers only
//        110 encoder         the prescaler advances on quadrature steps of
//                            channels 0 (A) and 1 (B); the step gives the
//                            count direction
//        000, 111            off
//
// In the trigger modes (001, 011, 100, 101) the selected transitions of the
// trigger channel pass through a trigger prescaler (every 1st, 2nd, 4th or
// 8th one is a trigger); a software trigger bypasses it.
//------------------------------------------------------------------------------
module gen_timer_slave (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [2:0] sms,        // SMCR.SMS
    input  wire [1:0] tsel,       // SMCR.TSEL
    input  wire [1:0] tpsc,       // SMCR.TPSC
    input  wire       en,         // CTRL.EN
    input  wire       dir,        // CTRL.DIR
    input  wire       tg,         // software trigger command
    input  wire [3:0] in_lvl,     // selected input level, per channel
    input  wire [3:0] in_pol,     // CHCFGn.EDGE[0], per channel
    input  wire [3:0] any_ev,     // rising or falling transition seen
    input  wire [3:0] sel_ev,     // selected transition seen
    output wire       trg_reset,  // trigger that is a forced update
    output wire       trg_start,  // trigger that sets EN
    output wire       tf_set,     // set request for TF
    output wire       ef_set,     // set request for EF
    output wire       enc,        // encoder mode
    output wire       ce,         // clock event
    output wire       down        // count direction of this clock
);

    // ------------------------------------------------------------ mode decode
    wire m_reset = (sms == 3'b001) | (sms == 3'b100);
    wire m_start = (sms == 3'b011) | (sms == 3'b100);
    wire m_gate  = (sms == 3'b010);
    wire m_eclk  = (sms == 3'b101);
    wire m_enc   = (sms == 3'b110);
    wire m_trig  = m_reset | m_start | m_eclk;

    // ------------------------------------------------- trigger channel input
    reg  t_sel;                   // selected transition seen
    reg  t_any;                   // any transition seen
    reg  t_lvl;                   // selected input level
    reg  t_pol;                   // EDGE[0]

    always @* begin
        case (tsel)
            2'b00: begin
                t_sel = sel_ev[0];
                t_any = any_ev[0];
                t_lvl = in_lvl[0];
                t_pol = in_pol[0];
            end
            2'b01: begin
                t_sel = sel_ev[1];
                t_any = any_ev[1];
                t_lvl = in_lvl[1];
                t_pol = in_pol[1];
            end
            2'b10: begin
                t_sel = sel_ev[2];
                t_any = any_ev[2];
                t_lvl = in_lvl[2];
                t_pol = in_pol[2];
            end
            default: begin
                t_sel = sel_ev[3];
                t_any = any_ev[3];
                t_lvl = in_lvl[3];
                t_pol = in_pol[3];
            end
        endcase
    end

    // ----------------------------------------------------- trigger prescaler
    reg  [2:0] tev_cnt;
    reg  [2:0] tev_max;

    always @* begin
        case (tpsc)
            2'b00:   tev_max = 3'd0;
            2'b01:   tev_max = 3'd1;
            2'b10:   tev_max = 3'd3;
            default: tev_max = 3'd7;
        endcase
    end

    wire tev_hit = (tev_cnt >= tev_max);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tev_cnt <= 3'd0;
        end else if (!m_trig) begin
            tev_cnt <= 3'd0;
        end else if (t_sel) begin
            if (tev_hit) begin
                tev_cnt <= 3'd0;
            end else begin
                tev_cnt <= tev_cnt + 3'd1;
            end
        end
    end

    // ---------------------------------------------------------------- trigger
    wire trg = m_trig & ((t_sel & tev_hit) | tg);

    assign trg_reset = trg & m_reset;
    assign trg_start = trg & m_start;

    // ------------------------------------------------------------------- gate
    wire gate_on = t_lvl ^ t_pol;

    assign tf_set = trg | (m_gate & t_any);

    // --------------------------------------------------- quadrature decoder
    // channel 0 is phase A, channel 1 is phase B.  A step is a transition of
    // exactly one phase.  A leads B when counting up.  Both phases changing
    // together is a phase error.
    wire q_step = any_ev[0] ^ any_ev[1];
    wire q_same = (in_lvl[0] == in_lvl[1]);
    wire q_down = any_ev[0] ? q_same : ~q_same;

    assign ef_set = m_enc & any_ev[0] & any_ev[1];

    // ----------------------------------------------------------- clock event
    reg  ce_r;

    always @* begin
        if (m_eclk) begin
            ce_r = en & trg;
        end else if (m_enc) begin
            ce_r = en & q_step;
        end else if (m_gate) begin
            ce_r = en & gate_on;
        end else begin
            ce_r = en;
        end
    end

    assign ce   = ce_r;
    assign enc  = m_enc;
    assign down = m_enc ? q_down : dir;

endmodule


//------------------------------------------------------------------------------
// gen_timer_fdiv
//
// Sample divider shared by the four capture input filters.  A free-running
// counter; a filter tick is produced whenever it equals FDIV, and the tick
// restarts it.
//------------------------------------------------------------------------------
module gen_timer_fdiv (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [7:0] fdiv,       // FDIV register
    output wire       ftick       // filter tick
);

    reg [7:0] fdc;                // sample divider counter

    assign ftick = (fdc == fdiv);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            fdc <= 8'h00;
        end else if (ftick) begin
            fdc <= 8'h00;
        end else begin
            fdc <= fdc + 8'h01;
        end
    end

endmodule


//------------------------------------------------------------------------------
// gen_timer_sync
//
// Two-flop synchronizer for one capture pin.
//------------------------------------------------------------------------------
module gen_timer_sync (
    input  wire clk,
    input  wire rst_n,
    input  wire d,
    output wire q
);

    reg s1;
    reg s2;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            s1 <= 1'b0;
            s2 <= 1'b0;
        end else begin
            s1 <= d;
            s2 <= s1;
        end
    end

    assign q = s2;

endmodule


//------------------------------------------------------------------------------
// gen_timer_filter
//
// Capture input filter.  The synchronized pin is looked at on filter ticks.
// The filtered level changes only after the pin has differed from it on
// (filt + 1) consecutive filter ticks.  A filter tick on which the two agree
// restarts the count.
//------------------------------------------------------------------------------
module gen_timer_filter (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       pin,        // raw capture pin
    input  wire       ftick,      // filter tick
    input  wire [3:0] filt,       // CHCFGn.FILT
    output wire       level       // filtered level
);

    wire      s;                  // synchronized pin
    reg       f;                  // filtered level
    reg [3:0] run;                // consecutive differing samples seen so far

    gen_timer_sync u_sync (
        .clk   (clk),
        .rst_n (rst_n),
        .d     (pin),
        .q     (s)
    );

    wire differs  = (s != f);
    wire run_done = (run >= filt);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            f   <= 1'b0;
            run <= 4'h0;
        end else if (ftick) begin
            if (!differs) begin
                run <= 4'h0;
            end else if (run_done) begin
                f   <= s;
                run <= 4'h0;
            end else begin
                run <= run + 4'h1;
            end
        end
    end

    assign level = f;

endmodule


//------------------------------------------------------------------------------
// gen_timer_chan
//
// One channel.  CHCFGn selects compare (output) or capture (input) use.
//
// Compare: the compare value is CCRn itself while the compare preload is off
// and the CCRn shadow while it is on.  A compare match is a count tick taken
// while the counter equals the compare value.  The output reference follows
// the selected output mode.  The pin is a register; while the outputs are in
// the safe state it carries the channel's safe level instead.
//
// Capture: the selected filtered input is edge-detected; every 1st, 2nd, 4th
// or 8th selected edge is a capture event.  A software event is one too,
// without touching the event counter.  Captured counter values go into a
// two-entry buffer: CCRn is the older unread value, a second register the
// newer one.  Reading CCRn removes the older value.  A capture event that
// finds both entries in use is dropped and reported as an overcapture.
//
// The edge detector runs in both channel functions; its outputs are also
// offered to the slave-mode controller.
//------------------------------------------------------------------------------
module gen_timer_chan (
    input  wire        clk,
    input  wire        rst_n,
    // register access
    input  wire        cfg_we,    // APB write to CHCFGn
    input  wire        ccr_we,    // APB write to CCRn
    input  wire        ccr_re,    // APB read of CCRn
    input  wire [31:0] wdata,     // APB write data
    input  wire        ccg,       // CMD.CCGn written 1
    // timebase
    input  wire        tick,      // count tick
    input  wire        uev,       // update event
    input  wire        dir,       // CTRL.DIR
    input  wire        down,      // count direction of this clock
    input  wire [1:0]  cms,       // CTRL.CMS
    input  wire [31:0] cnt,       // counter
    // filtered capture inputs
    input  wire        f_own,     // this channel's pin
    input  wire        f_alt,     // the paired channel's pin
    // output protection
    input  wire        safe,      // outputs are in the safe state
    input  wire        ois,       // this channel's safe level
    // read data and status
    output wire [31:0] cfg_rd,    // CHCFGn read value
    output wire [31:0] ccr_rd,    // CCRn read value
    output wire [3:0]  filt,      // CHCFGn.FILT, for this channel's pin filter
    output wire        in_lvl,    // selected input level
    output wire        in_pol,    // CHCFGn.EDGE[0]
    output wire        any_ev,    // a rising or falling input edge is seen
    output wire        sel_ev,    // a selected input edge is seen
    output wire        flag_set,  // set request for the channel flag
    output wire        flag_clr,  // clear request for the channel flag
    output wire        ovf_set,   // set request for the overcapture flag
    output wire        pwm        // output pin
);

    // ---------------------------------------------------------------- CHCFGn
    reg        cce;               // [0]     channel enable
    reg        ccs;               // [1]     0 = compare, 1 = capture
    reg        pol;               // [2]     output polarity
    reg        ple;               // [3]     compare preload enable
    reg [2:0]  ocm;               // [6:4]   output mode
    reg [1:0]  esel;              // [9:8]   capture edge select
    reg        xsel;              // [10]    capture input select
    reg [1:0]  icpsc;             // [13:12] capture event prescaler
    reg [3:0]  filt_q;            // [19:16] filter length of this pin

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cce    <= 1'b0;
            ccs    <= 1'b0;
            pol    <= 1'b0;
            ple    <= 1'b0;
            ocm    <= 3'b000;
            esel   <= 2'b00;
            xsel   <= 1'b0;
            icpsc  <= 2'b00;
            filt_q <= 4'h0;
        end else if (cfg_we) begin
            cce    <= wdata[0];
            ccs    <= wdata[1];
            pol    <= wdata[2];
            ple    <= wdata[3];
            ocm    <= wdata[6:4];
            esel   <= wdata[9:8];
            xsel   <= wdata[10];
            icpsc  <= wdata[13:12];
            filt_q <= wdata[19:16];
        end
    end

    reg [1:0]  clv;               // [25:24] unread captures (read only)

    assign cfg_rd   = {6'h00, clv, 4'h0, filt_q, 2'b00, icpsc, 1'b0, xsel, esel,
                       1'b0, ocm, ple, pol, ccs, cce};
    assign filt     = filt_q;

    // ------------------------------------------------------- capture input
    wire x = xsel ? f_alt : f_own;      // selected filtered input
    reg  xd;                            // its value one clock earlier

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            xd <= 1'b0;
        end else begin
            xd <= x;
        end
    end

    wire rise = x & ~xd;
    wire fall = ~x & xd;

    reg  sel_edge;                      // an edge of the selected kind

    always @* begin
        case (esel)
            2'b00:   sel_edge = rise;
            2'b01:   sel_edge = fall;
            default: sel_edge = rise | fall;
        endcase
    end

    assign in_lvl = x;
    assign in_pol = esel[0];
    assign any_ev = rise | fall;
    assign sel_ev = sel_edge;

    // event prescaler: capture on every 1st, 2nd, 4th or 8th selected edge
    wire      cap_on = ccs & cce;
    reg [2:0] ev_cnt;
    reg [2:0] ev_max;

    always @* begin
        case (icpsc)
            2'b00:   ev_max = 3'd0;
            2'b01:   ev_max = 3'd1;
            2'b10:   ev_max = 3'd3;
            default: ev_max = 3'd7;
        endcase
    end

    wire ev_hit = (ev_cnt >= ev_max);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ev_cnt <= 3'd0;
        end else if (!cap_on) begin
            ev_cnt <= 3'd0;
        end else if (sel_edge) begin
            if (ev_hit) begin
                ev_cnt <= 3'd0;
            end else begin
                ev_cnt <= ev_cnt + 3'd1;
            end
        end
    end

    wire cap_ev = cap_on & ((sel_edge & ev_hit) | ccg);

    // ------------------------------------------------------- capture buffer
    // CCRn holds the older unread capture, capb the newer one, clv counts
    // them.  A read of CCRn removes the older one before a capture event of
    // the same clock looks for room.
    reg [31:0] ccr;               // CCRn
    reg [31:0] capb;              // second capture entry

    wire       cap_rd  = ccr_re & ccs;              // CCRn read, capture mode
    wire       pop     = cap_rd & cce & (clv != 2'd0);
    wire [1:0] clv_p   = pop ? (clv - 2'd1) : clv;  // entries left by the read
    wire       room    = (clv_p != 2'd2);
    wire       store   = cap_ev & room;
    wire       st_frnt = store & (clv_p == 2'd0);
    wire       st_back = store & (clv_p == 2'd1);
    wire       shift   = pop & (clv == 2'd2);

    assign ovf_set  = cap_ev & ~room;
    assign flag_clr = cap_rd & (clv != 2'd2);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            clv <= 2'd0;
        end else if (!cap_on) begin
            clv <= 2'd0;
        end else begin
            clv <= clv_p + {1'b0, store};
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ccr <= 32'h0000_0000;
        end else if (st_frnt) begin
            ccr <= cnt;
        end else if (shift) begin
            ccr <= capb;
        end else if (ccr_we & ~ccs) begin
            ccr <= wdata;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            capb <= 32'h0000_0000;
        end else if (st_back) begin
            capb <= cnt;
        end
    end

    // -------------------------------------------------------- compare shadow
    reg [31:0] ccr_sh;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ccr_sh <= 32'h0000_0000;
        end else if (uev | ~ple) begin
            ccr_sh <= ccr;
        end
    end

    assign ccr_rd = ccr;

    // -------------------------------------------------------------- compare
    wire [31:0] cmp_val = ple ? ccr_sh : ccr;
    wire        cmp_eq  = (cnt == cmp_val);
    wire        cmp_lt  = (cnt <  cmp_val);

    wire        match   = tick & cmp_eq & ~ccs;

    // CMS selects which matches set the flag
    reg         dir_ok;

    always @* begin
        case (cms)
            2'b01:   dir_ok = down;      // matches while counting down
            2'b10:   dir_ok = ~down;     // matches while counting up
            default: dir_ok = 1'b1;      // every match
        endcase
    end

    assign flag_set = cap_ev | (match & dir_ok) | (ccg & ~ccs);

    // PWM: active below the compare value; while the direction bit says
    // "down" the compare value itself is part of the active range
    wire        pwm_act = cmp_lt | (dir & cmp_eq);

    // ----------------------------------------------------- output reference
    reg oref;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            oref <= 1'b0;
        end else if (!ccs) begin
            case (ocm)
                3'b001: begin                       // set on match
                    if (match) begin
                        oref <= 1'b1;
                    end
                end
                3'b010: begin                       // clear on match
                    if (match) begin
                        oref <= 1'b0;
                    end
                end
                3'b011: begin                       // toggle on match
                    if (match) begin
                        oref <= ~oref;
                    end
                end
                3'b100: begin                       // force inactive
                    oref <= 1'b0;
                end
                3'b101: begin                       // force active
                    oref <= 1'b1;
                end
                3'b110: begin                       // PWM 1
                    oref <= pwm_act;
                end
                3'b111: begin                       // PWM 2
                    oref <= ~pwm_act;
                end
                default: begin                      // frozen
                    oref <= oref;
                end
            endcase
        end
    end

    // ------------------------------------------------------------ output pin
    reg  pwm_q;

    wire out_on  = cce & ~ccs;
    wire out_lvl = safe ? ois : (oref ^ pol);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pwm_q <= 1'b0;
        end else begin
            pwm_q <= out_on & out_lvl;
        end
    end

    assign pwm = pwm_q;

endmodule


//------------------------------------------------------------------------------
// gen_timer_brk
//
// Output protection.  The break input is the filtered level of one capture
// pin.  While the break is enabled and its input is at the active level, or
// when software commands a break, the outputs go to the safe state and the
// break flag is set.  The safe state ends on a re-arm command, or at an
// update event when the automatic output enable is on; neither works on a
// clock on which the break is still requested.
//
// The LOCK bit makes the BRK register read-only until the next reset.
//------------------------------------------------------------------------------
module gen_timer_brk (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        brk_we,    // APB write to BRK
    input  wire [15:0] wdata,     // APB write data, low half
    input  wire        bg,        // software break command
    input  wire        oen,       // re-arm command
    input  wire        uev,       // update event
    input  wire [3:0]  flt,       // filtered capture pins
    output wire [31:0] brk_rd,    // BRK read value
    output wire        safe,      // outputs are in the safe state
    output wire [3:0]  ois,       // safe levels
    output wire        brk_ev     // break request (sets the break flag)
);

    reg        bke;               // [0]    break enable
    reg        bkp;               // [1]    active level of the break input
    reg [1:0]  bksel;             // [3:2]  pin used as the break input
    reg        aoe;               // [4]    automatic output enable
    reg [3:0]  ois_q;             // [11:8] safe levels
    reg        lock;              // [15]   write lock
    reg        safe_q;            // [16]   safe state

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            bke   <= 1'b0;
            bkp   <= 1'b0;
            bksel <= 2'b00;
            aoe   <= 1'b0;
            ois_q <= 4'h0;
            lock  <= 1'b0;
        end else if (brk_we & ~lock) begin
            bke   <= wdata[0];
            bkp   <= wdata[1];
            bksel <= wdata[3:2];
            aoe   <= wdata[4];
            ois_q <= wdata[11:8];
            lock  <= wdata[15];
        end
    end

    wire _unused_ok = &{1'b0, wdata[7:5], wdata[14:12], 1'b0};

    // break input
    reg  brk_in;

    always @* begin
        case (bksel)
            2'b00:   brk_in = flt[0];
            2'b01:   brk_in = flt[1];
            2'b10:   brk_in = flt[2];
            default: brk_in = flt[3];
        endcase
    end

    wire brk_act = bke & (brk_in == bkp);

    assign brk_ev = brk_act | bg;

    // safe state: a break request wins over both ways of leaving it
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            safe_q <= 1'b0;
        end else if (brk_ev) begin
            safe_q <= 1'b1;
        end else if ((uev & aoe) | oen) begin
            safe_q <= 1'b0;
        end
    end

    assign safe   = safe_q;
    assign ois    = ois_q;
    assign brk_rd = {15'h0000, safe_q, lock, 3'b000, ois_q, 3'b000,
                     aoe, bksel, bkp, bke};

endmodule


//------------------------------------------------------------------------------
// gen_timer_flags
//
// STAT (sticky flags), IEN (interrupt enables), MIS and the interrupt
// request.  A flag that is set and cleared on the same clock stays set.
//------------------------------------------------------------------------------
module gen_timer_flags (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        stat_we,   // APB write to STAT
    input  wire        ien_we,    // APB write to IEN
    input  wire        w_u,       // write data bit 0
    input  wire        w_t,       // write data bit 1
    input  wire        w_b,       // write data bit 2
    input  wire        w_e,       // write data bit 3
    input  wire [3:0]  w_cc,      // write data bits 7:4
    input  wire [3:0]  w_ov,      // write data bits 11:8
    input  wire        uf_set,    // set request for UF
    input  wire        tf_set,    // set request for TF
    input  wire        bf_set,    // set request for BF
    input  wire        ef_set,    // set request for EF
    input  wire [3:0]  ccf_set,   // set requests for CCF3..CCF0
    input  wire [3:0]  ovf_set,   // set requests for OVF3..OVF0
    input  wire [3:0]  rd_clr,    // CCRn reads that clear CCF3..CCF0
    output wire [31:0] stat,      // STAT read value
    output wire [31:0] ien,       // IEN read value
    output wire [31:0] mis,       // MIS read value
    output wire        irq        // interrupt request
);

    reg        uf;                // update flag
    reg        tf;                // trigger flag
    reg        bf;                // break flag
    reg        ef;                // encoder error flag
    reg [3:0]  ccf;               // capture/compare flags
    reg [3:0]  ovf;               // overcapture flags

    reg        uie;               // interrupt enables
    reg        tie;
    reg        bie;
    reg        eie;
    reg [3:0]  ccie;
    reg [3:0]  ovie;

    reg        irq_q;

    wire       uf_clr  = stat_we & w_u;
    wire       tf_clr  = stat_we & w_t;
    wire       bf_clr  = stat_we & w_b;
    wire       ef_clr  = stat_we & w_e;
    wire [3:0] ccf_clr = ({4{stat_we}} & w_cc) | rd_clr;
    wire [3:0] ovf_clr = {4{stat_we}} & w_ov;

    // flags: set wins over clear
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            uf  <= 1'b0;
            tf  <= 1'b0;
            bf  <= 1'b0;
            ef  <= 1'b0;
            ccf <= 4'h0;
            ovf <= 4'h0;
        end else begin
            uf  <= uf_set  | (uf  & ~uf_clr);
            tf  <= tf_set  | (tf  & ~tf_clr);
            bf  <= bf_set  | (bf  & ~bf_clr);
            ef  <= ef_set  | (ef  & ~ef_clr);
            ccf <= ccf_set | (ccf & ~ccf_clr);
            ovf <= ovf_set | (ovf & ~ovf_clr);
        end
    end

    // interrupt enables
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            uie  <= 1'b0;
            tie  <= 1'b0;
            bie  <= 1'b0;
            eie  <= 1'b0;
            ccie <= 4'h0;
            ovie <= 4'h0;
        end else if (ien_we) begin
            uie  <= w_u;
            tie  <= w_t;
            bie  <= w_b;
            eie  <= w_e;
            ccie <= w_cc;
            ovie <= w_ov;
        end
    end

    assign stat = {20'h00000, ovf,  ccf,  ef,  bf,  tf,  uf};
    assign ien  = {20'h00000, ovie, ccie, eie, bie, tie, uie};
    assign mis  = stat & ien;

    // registered interrupt request
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            irq_q <= 1'b0;
        end else begin
            irq_q <= |mis;
        end
    end

    assign irq = irq_q;

endmodule


//------------------------------------------------------------------------------
// gen_timer (top)
//------------------------------------------------------------------------------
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
    output wire        IRQ
);

    // ------------------------------------------------------------ APB decode
    // Only PADDR[7:2] is decoded.
    wire [5:0] addr   = PADDR[7:2];
    wire       apb_wr = PSEL & PENABLE & PWRITE;
    wire       apb_rd = PSEL & PENABLE & ~PWRITE;

    wire       _unused_ok = &{1'b0, PADDR[31:8], PADDR[1:0], 1'b0};

    assign PREADY = 1'b1;

    wire       sel_ctrl = (addr == 6'h00);          // 0x00
    wire       sel_smcr = (addr == 6'h01);          // 0x04
    wire       sel_stat = (addr == 6'h02);          // 0x08
    wire       sel_ien  = (addr == 6'h03);          // 0x0C
    wire       sel_cmd  = (addr == 6'h05);          // 0x14
    wire       sel_psc  = (addr == 6'h06);          // 0x18
    wire       sel_arr  = (addr == 6'h07);          // 0x1C
    wire       sel_cnt  = (addr == 6'h08);          // 0x20
    wire       sel_rcr  = (addr == 6'h09);          // 0x24
    wire       sel_brk  = (addr == 6'h0A);          // 0x28
    wire       sel_fdiv = (addr == 6'h0B);          // 0x2C
    wire       sel_cfg  = (addr[5:2] == 4'h3);      // 0x30 .. 0x3C
    wire       sel_ccr  = (addr[5:2] == 4'h4);      // 0x40 .. 0x4C

    wire [3:0] ch_sel   = 4'b0001 << addr[1:0];     // one-hot channel index

    wire       wr_ctrl  = apb_wr & sel_ctrl;
    wire       wr_smcr  = apb_wr & sel_smcr;
    wire       wr_stat  = apb_wr & sel_stat;
    wire       wr_ien   = apb_wr & sel_ien;
    wire       wr_cmd   = apb_wr & sel_cmd;
    wire       wr_psc   = apb_wr & sel_psc;
    wire       wr_arr   = apb_wr & sel_arr;
    wire       wr_cnt   = apb_wr & sel_cnt;
    wire       wr_rcr   = apb_wr & sel_rcr;
    wire       wr_brk   = apb_wr & sel_brk;
    wire       wr_fdiv  = apb_wr & sel_fdiv;
    wire [3:0] wr_cfg   = {4{apb_wr & sel_cfg}} & ch_sel;
    wire [3:0] wr_ccr   = {4{apb_wr & sel_ccr}} & ch_sel;
    wire [3:0] rd_ccr   = {4{apb_rd & sel_ccr}} & ch_sel;

    // commands (CMD is write-only, nothing is stored)
    wire       ug       = wr_cmd & PWDATA[0];       // software update
    wire       tg       = wr_cmd & PWDATA[1];       // software trigger
    wire       bg       = wr_cmd & PWDATA[2];       // software break
    wire       oen      = wr_cmd & PWDATA[3];       // re-arm the outputs
    wire [3:0] ccg      = {4{wr_cmd}} & PWDATA[7:4];

    // ------------------------------------------------------------- registers
    reg        en;                // CTRL[0]
    reg        dir;               // CTRL[1]
    reg [1:0]  cms;               // CTRL[3:2]
    reg        opm;               // CTRL[4]
    reg        arpe;              // CTRL[5]
    reg        udis;              // CTRL[6]
    reg        urs;               // CTRL[7]
    reg [2:0]  sms;               // SMCR[2:0]
    reg [1:0]  tsel;              // SMCR[5:4]
    reg [1:0]  tpsc;              // SMCR[9:8]
    reg [15:0] psc;               // PSC
    reg [31:0] arr;               // ARR
    reg [7:0]  rcr;               // RCR[7:0]
    reg [7:0]  fdiv;              // FDIV

    // ------------------------------------------------------------- timebase
    wire        tick;             // count tick
    wire        wrap;             // limit tick
    wire        cnt_uev;          // counter update event
    wire        uev;              // update event
    wire [31:0] cnt;
    wire [7:0]  rep;

    wire [3:0]  in_lvl;           // selected input level, per channel
    wire [3:0]  in_pol;           // EDGE[0], per channel
    wire [3:0]  any_ev;           // any input edge seen, per channel
    wire [3:0]  sel_ev;           // selected input edge seen, per channel

    wire        trg_reset;
    wire        trg_start;
    wire        tf_set;
    wire        ef_set;
    wire        enc;
    wire        ce;
    wire        down;

    gen_timer_slave u_slave (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .sms       (sms),
        .tsel      (tsel),
        .tpsc      (tpsc),
        .en        (en),
        .dir       (dir),
        .tg        (tg),
        .in_lvl    (in_lvl),
        .in_pol    (in_pol),
        .any_ev    (any_ev),
        .sel_ev    (sel_ev),
        .trg_reset (trg_reset),
        .trg_start (trg_start),
        .tf_set    (tf_set),
        .ef_set    (ef_set),
        .enc       (enc),
        .ce        (ce),
        .down      (down)
    );

    // center-aligned counting: selected by CMS, not available to the encoder
    wire        center  = (cms != 2'b00) & ~enc;

    // forced update: software command or trigger in a reset mode
    wire        fupd    = ug | trg_reset;

    wire        uf_set  = cnt_uev | (fupd & ~udis & ~urs);
    wire        opm_end = cnt_uev & opm;

    // CTRL.EN: a trigger start wins over the one-pulse stop, which wins
    // over an APB write
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            en <= 1'b0;
        end else if (trg_start) begin
            en <= 1'b1;
        end else if (opm_end) begin
            en <= 1'b0;
        end else if (wr_ctrl) begin
            en <= PWDATA[0];
        end
    end

    // CTRL.DIR: owned by the quadrature decoder in encoder mode, by the
    // counter in center-aligned mode, by software otherwise
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            dir <= 1'b0;
        end else if (enc) begin
            if (ce) begin
                dir <= down;
            end
        end else if (cms != 2'b00) begin
            if (fupd) begin
                dir <= 1'b0;
            end else if (wrap) begin
                dir <= ~dir;
            end
        end else if (wr_ctrl) begin
            dir <= PWDATA[1];
        end
    end

    // remaining CTRL fields
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            cms  <= 2'b00;
            opm  <= 1'b0;
            arpe <= 1'b0;
            udis <= 1'b0;
            urs  <= 1'b0;
        end else if (wr_ctrl) begin
            cms  <= PWDATA[3:2];
            opm  <= PWDATA[4];
            arpe <= PWDATA[5];
            udis <= PWDATA[6];
            urs  <= PWDATA[7];
        end
    end

    // SMCR
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            sms  <= 3'b000;
            tsel <= 2'b00;
            tpsc <= 2'b00;
        end else if (wr_smcr) begin
            sms  <= PWDATA[2:0];
            tsel <= PWDATA[5:4];
            tpsc <= PWDATA[9:8];
        end
    end

    // PSC
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            psc <= 16'h0000;
        end else if (wr_psc) begin
            psc <= PWDATA[15:0];
        end
    end

    // ARR
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            arr <= 32'hFFFF_FFFF;
        end else if (wr_arr) begin
            arr <= PWDATA;
        end
    end

    // RCR
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            rcr <= 8'h00;
        end else if (wr_rcr) begin
            rcr <= PWDATA[7:0];
        end
    end

    // FDIV
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            fdiv <= 8'h00;
        end else if (wr_fdiv) begin
            fdiv <= PWDATA[7:0];
        end
    end

    gen_timer_presc u_presc (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .ce     (ce),
        .fupd   (fupd),
        .uev    (uev),
        .psc    (psc),
        .tick   (tick)
    );

    gen_timer_count u_count (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .tick    (tick),
        .fupd    (fupd),
        .cnt_we  (wr_cnt),
        .wdata   (PWDATA),
        .center  (center),
        .down    (down),
        .dir     (dir),
        .arpe    (arpe),
        .udis    (udis),
        .arr     (arr),
        .rcr     (rcr),
        .cnt     (cnt),
        .rep     (rep),
        .wrap    (wrap),
        .cnt_uev (cnt_uev),
        .uev     (uev)
    );

    // -------------------------------------------------------- capture inputs
    wire       ftick;             // filter tick
    wire [3:0] flt;               // filtered capture pins
    wire [3:0] filt0;
    wire [3:0] filt1;
    wire [3:0] filt2;
    wire [3:0] filt3;

    gen_timer_fdiv u_fdiv (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .fdiv   (fdiv),
        .ftick  (ftick)
    );

    gen_timer_filter u_filter0 (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .pin    (cap_i[0]),
        .ftick  (ftick),
        .filt   (filt0),
        .level  (flt[0])
    );

    gen_timer_filter u_filter1 (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .pin    (cap_i[1]),
        .ftick  (ftick),
        .filt   (filt1),
        .level  (flt[1])
    );

    gen_timer_filter u_filter2 (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .pin    (cap_i[2]),
        .ftick  (ftick),
        .filt   (filt2),
        .level  (flt[2])
    );

    gen_timer_filter u_filter3 (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .pin    (cap_i[3]),
        .ftick  (ftick),
        .filt   (filt3),
        .level  (flt[3])
    );

    // ----------------------------------------------------- output protection
    wire [31:0] brk_rd;
    wire        safe;
    wire [3:0]  ois;
    wire        brk_ev;

    gen_timer_brk u_brk (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .brk_we (wr_brk),
        .wdata  (PWDATA[15:0]),
        .bg     (bg),
        .oen    (oen),
        .uev    (uev),
        .flt    (flt),
        .brk_rd (brk_rd),
        .safe   (safe),
        .ois    (ois),
        .brk_ev (brk_ev)
    );

    // -------------------------------------------------------------- channels
    wire [31:0] cfg0;
    wire [31:0] cfg1;
    wire [31:0] cfg2;
    wire [31:0] cfg3;
    wire [31:0] ccr0;
    wire [31:0] ccr1;
    wire [31:0] ccr2;
    wire [31:0] ccr3;
    wire [3:0]  flag_set;
    wire [3:0]  flag_clr;
    wire [3:0]  ovf_set;

    // channels 0 and 1 form a pair, channels 2 and 3 form a pair: the
    // alternate input of a channel is the filtered pin of its partner
    gen_timer_chan u_chan0 (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .cfg_we   (wr_cfg[0]),
        .ccr_we   (wr_ccr[0]),
        .ccr_re   (rd_ccr[0]),
        .wdata    (PWDATA),
        .ccg      (ccg[0]),
        .tick     (tick),
        .uev      (uev),
        .dir      (dir),
        .down     (down),
        .cms      (cms),
        .cnt      (cnt),
        .f_own    (flt[0]),
        .f_alt    (flt[1]),
        .safe     (safe),
        .ois      (ois[0]),
        .cfg_rd   (cfg0),
        .ccr_rd   (ccr0),
        .filt     (filt0),
        .in_lvl   (in_lvl[0]),
        .in_pol   (in_pol[0]),
        .any_ev   (any_ev[0]),
        .sel_ev   (sel_ev[0]),
        .flag_set (flag_set[0]),
        .flag_clr (flag_clr[0]),
        .ovf_set  (ovf_set[0]),
        .pwm      (pwm_o[0])
    );

    gen_timer_chan u_chan1 (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .cfg_we   (wr_cfg[1]),
        .ccr_we   (wr_ccr[1]),
        .ccr_re   (rd_ccr[1]),
        .wdata    (PWDATA),
        .ccg      (ccg[1]),
        .tick     (tick),
        .uev      (uev),
        .dir      (dir),
        .down     (down),
        .cms      (cms),
        .cnt      (cnt),
        .f_own    (flt[1]),
        .f_alt    (flt[0]),
        .safe     (safe),
        .ois      (ois[1]),
        .cfg_rd   (cfg1),
        .ccr_rd   (ccr1),
        .filt     (filt1),
        .in_lvl   (in_lvl[1]),
        .in_pol   (in_pol[1]),
        .any_ev   (any_ev[1]),
        .sel_ev   (sel_ev[1]),
        .flag_set (flag_set[1]),
        .flag_clr (flag_clr[1]),
        .ovf_set  (ovf_set[1]),
        .pwm      (pwm_o[1])
    );

    gen_timer_chan u_chan2 (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .cfg_we   (wr_cfg[2]),
        .ccr_we   (wr_ccr[2]),
        .ccr_re   (rd_ccr[2]),
        .wdata    (PWDATA),
        .ccg      (ccg[2]),
        .tick     (tick),
        .uev      (uev),
        .dir      (dir),
        .down     (down),
        .cms      (cms),
        .cnt      (cnt),
        .f_own    (flt[2]),
        .f_alt    (flt[3]),
        .safe     (safe),
        .ois      (ois[2]),
        .cfg_rd   (cfg2),
        .ccr_rd   (ccr2),
        .filt     (filt2),
        .in_lvl   (in_lvl[2]),
        .in_pol   (in_pol[2]),
        .any_ev   (any_ev[2]),
        .sel_ev   (sel_ev[2]),
        .flag_set (flag_set[2]),
        .flag_clr (flag_clr[2]),
        .ovf_set  (ovf_set[2]),
        .pwm      (pwm_o[2])
    );

    gen_timer_chan u_chan3 (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .cfg_we   (wr_cfg[3]),
        .ccr_we   (wr_ccr[3]),
        .ccr_re   (rd_ccr[3]),
        .wdata    (PWDATA),
        .ccg      (ccg[3]),
        .tick     (tick),
        .uev      (uev),
        .dir      (dir),
        .down     (down),
        .cms      (cms),
        .cnt      (cnt),
        .f_own    (flt[3]),
        .f_alt    (flt[2]),
        .safe     (safe),
        .ois      (ois[3]),
        .cfg_rd   (cfg3),
        .ccr_rd   (ccr3),
        .filt     (filt3),
        .in_lvl   (in_lvl[3]),
        .in_pol   (in_pol[3]),
        .any_ev   (any_ev[3]),
        .sel_ev   (sel_ev[3]),
        .flag_set (flag_set[3]),
        .flag_clr (flag_clr[3]),
        .ovf_set  (ovf_set[3]),
        .pwm      (pwm_o[3])
    );

    // ------------------------------------------------- flags and interrupt
    wire [31:0] stat;
    wire [31:0] ien;
    wire [31:0] mis;

    gen_timer_flags u_flags (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .stat_we (wr_stat),
        .ien_we  (wr_ien),
        .w_u     (PWDATA[0]),
        .w_t     (PWDATA[1]),
        .w_b     (PWDATA[2]),
        .w_e     (PWDATA[3]),
        .w_cc    (PWDATA[7:4]),
        .w_ov    (PWDATA[11:8]),
        .uf_set  (uf_set),
        .tf_set  (tf_set),
        .bf_set  (brk_ev),
        .ef_set  (ef_set),
        .ccf_set (flag_set),
        .ovf_set (ovf_set),
        .rd_clr  (flag_clr),
        .stat    (stat),
        .ien     (ien),
        .mis     (mis),
        .irq     (IRQ)
    );

    // -------------------------------------------------------------- read mux
    // Combinational, selected by PADDR[7:2] alone.
    wire [31:0] ctrl_rd = {24'h000000, urs, udis, arpe, opm, cms, dir, en};
    wire [31:0] smcr_rd = {22'h000000, tpsc, 2'b00, tsel, 1'b0, sms};

    always @* begin
        case (addr)
            6'h00:   PRDATA = ctrl_rd;              // CTRL
            6'h01:   PRDATA = smcr_rd;              // SMCR
            6'h02:   PRDATA = stat;                 // STAT
            6'h03:   PRDATA = ien;                  // IEN
            6'h04:   PRDATA = mis;                  // MIS
            6'h06:   PRDATA = {16'h0000, psc};      // PSC
            6'h07:   PRDATA = arr;                  // ARR
            6'h08:   PRDATA = cnt;                  // CNT
            6'h09:   PRDATA = {16'h0000, rep, rcr}; // RCR
            6'h0A:   PRDATA = brk_rd;               // BRK
            6'h0B:   PRDATA = {24'h000000, fdiv};   // FDIV
            6'h0C:   PRDATA = cfg0;                 // CHCFG0
            6'h0D:   PRDATA = cfg1;                 // CHCFG1
            6'h0E:   PRDATA = cfg2;                 // CHCFG2
            6'h0F:   PRDATA = cfg3;                 // CHCFG3
            6'h10:   PRDATA = ccr0;                 // CCR0
            6'h11:   PRDATA = ccr1;                 // CCR1
            6'h12:   PRDATA = ccr2;                 // CCR2
            6'h13:   PRDATA = ccr3;                 // CCR3
            default: PRDATA = 32'h0000_0000;        // CMD and unmapped
        endcase
    end

endmodule
