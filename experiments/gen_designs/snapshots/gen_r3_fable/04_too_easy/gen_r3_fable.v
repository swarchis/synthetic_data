//==============================================================================
// gen_r3_fable.v
//
// gen_timer : general-purpose 32-bit timer with an APB3 slave port.
//
//   * 32-bit counter, 16-bit prescaler with a preloaded divider
//   * up, down and center-aligned counting, one-pulse mode
//   * repetition counter: only every (RCR + 1)-th overflow / underflow is an
//     update event
//   * period (ARR), compare (CCRn) and slave-mode shadow registers, loaded at
//     the update event; software update command
//   * slave modes driven by a selected channel input: reset, gated, start,
//     reset + start, external clock (with a trigger prescaler), and a
//     quadrature encoder mode on channels 0 and 1; Hall-sensor input (XOR of
//     three pins) for channel 0
//   * four channels, each either input capture or output compare / PWM
//   * capture inputs: two-flop synchronizer, consecutive-sample filter that
//     samples at a programmable rate, edge select, event prescaler,
//     alternate (paired) input select, two-entry capture buffer with a drop
//     or overwrite policy
//   * compare outputs: output control (enable, polarity, mode) optionally
//     preloaded and applied at a commutation (COM) event, which comes from a
//     command, a trigger, an update event, or the first update event after
//     a trigger; combined (OR / AND) and asymmetric PWM with the paired
//     channel; circular compare buffer; reference clear input that masks a
//     channel until the next update event
//   * output protection: a break input (one of the filtered pins) or a
//     software break puts the outputs at their safe levels, and optionally
//     halts the counter, until software re-arms them (at once or at the next
//     update event) or, optionally, until the next update event; three
//     write-lock levels
//   * sticky status flags (update, trigger, break, encoder error,
//     capture/compare, overcapture, commutation, direction change) with
//     write-1-to-clear, interrupt enables, registered interrupt request
//   * APB: registered read data; commands are held in a register for one
//     clock and act on the clock after the write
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
//   gen_timer_brk      output protection (break, reference clear input, lock)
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
// detector.  "sms" is the slave mode in effect (the SMS field or its shadow).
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
//
// While the output protection halts the counter there are no clock events.
//------------------------------------------------------------------------------
module gen_timer_slave (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [2:0] sms,        // slave mode in effect
    input  wire [1:0] tsel,       // SMCR.TSEL
    input  wire [1:0] tpsc,       // SMCR.TPSC
    input  wire       en,         // CTRL.EN
    input  wire       halt,       // counter halted by the output protection
    input  wire       dir,        // CTRL.DIR
    input  wire       tg,         // software trigger command
    input  wire [3:0] in_lvl,     // selected input level, per channel
    input  wire [3:0] in_pol,     // CHCFGn.EDGE[0], per channel
    input  wire [3:0] any_ev,     // rising or falling transition seen
    input  wire [3:0] sel_ev,     // selected transition seen
    output wire       trg,        // trigger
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
    assign trg       = m_trig & ((t_sel & tev_hit) | tg);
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
    wire run = en & ~halt;
    reg  ce_r;

    always @* begin
        if (m_eclk) begin
            ce_r = run & trg;
        end else if (m_enc) begin
            ce_r = run & q_step;
        end else if (m_gate) begin
            ce_r = run & gate_on;
        end else begin
            ce_r = run;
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
// the selected output mode.  The reference clear latch masks the reference
// from the moment the clear input is active until an update event.  The
// channel output is the masked reference, optionally combined with the
// paired channel's.  The output control fields (enable, polarity, mode,
// extension) have active copies that are used instead of the fields while
// the output control preload is on; the copies are loaded at a COM event.
// The pin is a register; while the outputs are in the safe state it carries
// the channel's safe level instead.  With the buffer mode bit set, CCRn and
// its shadow change places at every update event.
//
// Capture: the selected filtered input is edge-detected; every 1st, 2nd, 4th
// or 8th selected edge is a capture event.  A software event is one too,
// without touching the event counter.  Captured counter values go into a
// two-entry buffer: CCRn is the older unread value, a second register the
// newer one.  Reading CCRn removes the older value.  A capture event that
// finds both entries in use is an overcapture: it is dropped, or with the
// buffer mode bit set it replaces the newer value.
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
    input  wire        lock2,     // write lock level 2 or 3
    input  wire        lock3,     // write lock level 3
    // timebase
    input  wire        tick,      // count tick
    input  wire        uev,       // update event
    input  wire        com,       // COM event
    input  wire        ccpc,      // output control preload enable
    input  wire        dir,       // CTRL.DIR
    input  wire        down,      // count direction of this clock
    input  wire [1:0]  cms,       // CTRL.CMS
    input  wire [31:0] cnt,       // counter
    // inputs
    input  wire        f_own,     // this channel's own input
    input  wire        f_alt,     // the paired channel's filtered pin
    input  wire        clr_act,   // reference clear input is active
    // output protection
    input  wire        safe,      // outputs are in the safe state
    input  wire        ois,       // this channel's safe level
    // paired channel
    input  wire [31:0] alt_cmp,   // its compare value
    input  wire        alt_ref,   // its masked reference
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
    output wire [31:0] cmp_o,     // compare value, for the paired channel
    output wire        ref_o,     // masked reference, for the paired channel
    output wire        pwm        // output pin
);

    // ---------------------------------------------------------------- CHCFGn
    reg        cce;               // [0]     channel enable
    reg        ccs;               // [1]     0 = compare, 1 = capture
    reg        pol;               // [2]     output polarity
    reg        ple;               // [3]     compare preload enable
    reg [2:0]  ocm;               // [6:4]   output mode
    reg        cle;               // [7]     reference clear enable
    reg [1:0]  esel;              // [9:8]   capture edge select
    reg        xsel;              // [10]    capture input select
    reg        bm;                // [11]    buffer mode
    reg [1:0]  icpsc;             // [13:12] capture event prescaler
    reg [1:0]  ocx;               // [15:14] output extension
    reg [3:0]  filt_q;            // [19:16] filter length of this pin

    // fields that are never locked
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cce    <= 1'b0;
            ccs    <= 1'b0;
            esel   <= 2'b00;
            xsel   <= 1'b0;
            icpsc  <= 2'b00;
            filt_q <= 4'h0;
        end else if (cfg_we) begin
            cce    <= wdata[0];
            ccs    <= wdata[1];
            esel   <= wdata[9:8];
            xsel   <= wdata[10];
            icpsc  <= wdata[13:12];
            filt_q <= wdata[19:16];
        end
    end

    // fields locked from level 2 on
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pol <= 1'b0;
            cle <= 1'b0;
        end else if (cfg_we & ~lock2) begin
            pol <= wdata[2];
            cle <= wdata[7];
        end
    end

    // fields locked at level 3
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ple <= 1'b0;
            ocm <= 3'b000;
            bm  <= 1'b0;
            ocx <= 2'b00;
        end else if (cfg_we & ~lock3) begin
            ple <= wdata[3];
            ocm <= wdata[6:4];
            bm  <= wdata[11];
            ocx <= wdata[15:14];
        end
    end

    reg [1:0]  clv;               // [25:24] unread captures (read only)
    reg        clr_q;             // [26]    reference clear latch (read only)

    assign cfg_rd   = {5'h00, clr_q, clv, 4'h0, filt_q, ocx, icpsc, bm, xsel,
                       esel, cle, ocm, ple, pol, ccs, cce};
    assign filt     = filt_q;

    // ------------------------------------------- output control in effect
    // active copies: they follow the fields while the preload is off and
    // are loaded at a COM event
    reg        cce_a;
    reg        pol_a;
    reg [2:0]  ocm_a;
    reg [1:0]  ocx_a;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cce_a <= 1'b0;
            pol_a <= 1'b0;
            ocm_a <= 3'b000;
            ocx_a <= 2'b00;
        end else if (com | ~ccpc) begin
            cce_a <= cce;
            pol_a <= pol;
            ocm_a <= ocm;
            ocx_a <= ocx;
        end
    end

    wire       cce_e = ccpc ? cce_a : cce;
    wire       pol_e = ccpc ? pol_a : pol;
    wire [2:0] ocm_e = ccpc ? ocm_a : ocm;
    wire [1:0] ocx_e = ccpc ? ocx_a : ocx;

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
    reg [31:0] ccr_sh;            // compare shadow

    wire       cap_rd  = ccr_re & ccs;              // CCRn read, capture mode
    wire       pop     = cap_rd & cce & (clv != 2'd0);
    wire [1:0] clv_p   = pop ? (clv - 2'd1) : clv;  // entries left by the read
    wire       full    = (clv_p == 2'd2);
    wire       store   = cap_ev & ~full;
    wire       ovcap   = cap_ev & full;             // overcapture
    wire       st_frnt = store & (clv_p == 2'd0);
    wire       st_back = (store & (clv_p == 2'd1)) | (ovcap & bm);
    wire       shift   = pop & (clv == 2'd2);

    // circular compare buffer: CCRn takes the shadow at an update event
    wire       swap    = uev & bm & ple;

    assign ovf_set  = ovcap;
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
        end else if (ccs) begin
            if (st_frnt) begin
                ccr <= cnt;
            end else if (shift) begin
                ccr <= capb;
            end
        end else if (ccr_we) begin
            ccr <= wdata;
        end else if (swap) begin
            ccr <= ccr_sh;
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

    assign cmp_o = cmp_val;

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

    // PWM: active below the PWM compare value; while the direction bit says
    // "down" the compare value itself is part of the active range.  In the
    // asymmetric extension the paired channel's compare value is used while
    // the direction bit says "down".
    wire        asym    = (ocx_e == 2'b11);
    wire [31:0] pwm_val = (asym & dir) ? alt_cmp : cmp_val;
    wire        pwm_eq  = (cnt == pwm_val);
    wire        pwm_lt  = (cnt <  pwm_val);
    wire        pwm_act = pwm_lt | (dir & pwm_eq);

    // ----------------------------------------------------- output reference
    reg oref;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            oref <= 1'b0;
        end else if (!ccs) begin
            case (ocm_e)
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

    // -------------------------------------------------- reference clear latch
    // set while the clear input is active, released by an update event
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            clr_q <= 1'b0;
        end else if (cle & clr_act) begin
            clr_q <= 1'b1;
        end else if (uev) begin
            clr_q <= 1'b0;
        end
    end

    wire mref = oref & ~clr_q;          // masked reference

    assign ref_o = mref;

    // -------------------------------------------------------- channel output
    reg  out_c;

    always @* begin
        case (ocx_e)
            2'b01:   out_c = mref | alt_ref;        // combined, OR
            2'b10:   out_c = mref & alt_ref;        // combined, AND
            default: out_c = mref;                  // own reference only
        endcase
    end

    // ------------------------------------------------------------ output pin
    reg  pwm_q;

    wire out_on  = cce_e & ~ccs;
    wire out_lvl = safe ? ois : (out_c ^ pol_e);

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
// break flag is set.  The safe state ends on a re-arm command (at once, or
// with OSYN at the next update event), or at an update event when the
// automatic output enable is on; none of these works on a clock on which
// the break is still requested.  With BKH the counter is halted for as long
// as the safe state lasts.
//
// The reference clear input (another filtered pin and its active level) is
// decoded here as well.
//
// A non-zero LOCK field makes the BRK register read-only until the next
// reset; levels 2 and 3 also protect channel configuration fields.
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
    output wire        halt,      // the counter is halted
    output wire [3:0]  ois,       // safe levels
    output wire        brk_ev,    // break request (sets the break flag)
    output wire        clr_act,   // reference clear input is active
    output wire        lock2,     // lock level 2 or 3
    output wire        lock3      // lock level 3
);

    reg        bke;               // [0]     break enable
    reg        bkp;               // [1]     active level of the break input
    reg [1:0]  bksel;             // [3:2]   pin used as the break input
    reg        aoe;               // [4]     automatic output enable
    reg        bkh;               // [5]     halt the counter while safe
    reg [1:0]  clsel;             // [7:6]   pin used as the clear input
    reg [3:0]  ois_q;             // [11:8]  safe levels
    reg        clp;               // [12]    active level of the clear input
    reg        osyn;              // [13]    re-arm at the next update event
    reg [1:0]  lock;              // [15:14] write lock level
    reg        safe_q;            // [16]    safe state
    reg        rarm;              // [17]    re-arm pending

    wire       unlocked = (lock == 2'b00);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            bke   <= 1'b0;
            bkp   <= 1'b0;
            bksel <= 2'b00;
            aoe   <= 1'b0;
            bkh   <= 1'b0;
            clsel <= 2'b00;
            ois_q <= 4'h0;
            clp   <= 1'b0;
            osyn  <= 1'b0;
            lock  <= 2'b00;
        end else if (brk_we & unlocked) begin
            bke   <= wdata[0];
            bkp   <= wdata[1];
            bksel <= wdata[3:2];
            aoe   <= wdata[4];
            bkh   <= wdata[5];
            clsel <= wdata[7:6];
            ois_q <= wdata[11:8];
            clp   <= wdata[12];
            osyn  <= wdata[13];
            lock  <= wdata[15:14];
        end
    end

    assign lock2 = lock[1];
    assign lock3 = (lock == 2'b11);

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

    // reference clear input
    reg  clr_in;

    always @* begin
        case (clsel)
            2'b00:   clr_in = flt[0];
            2'b01:   clr_in = flt[1];
            2'b10:   clr_in = flt[2];
            default: clr_in = flt[3];
        endcase
    end

    assign clr_act = (clr_in == clp);

    // pending re-arm: requested by the re-arm command while OSYN is set,
    // used up by the next update event, cancelled by a break request
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rarm <= 1'b0;
        end else if (brk_ev) begin
            rarm <= 1'b0;
        end else if (oen & osyn) begin
            rarm <= 1'b1;
        end else if (uev) begin
            rarm <= 1'b0;
        end
    end

    // safe state: the outputs start in it after reset; a break request wins
    // over every way of leaving it
    wire leave = (uev & (aoe | rarm)) | (oen & ~osyn);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            safe_q <= 1'b1;
        end else if (brk_ev) begin
            safe_q <= 1'b1;
        end else if (leave) begin
            safe_q <= 1'b0;
        end
    end

    assign safe   = safe_q;
    assign halt   = safe_q & bkh;
    assign ois    = ois_q;
    assign brk_rd = {14'h0000, rarm, safe_q, lock, osyn, clp, ois_q, clsel,
                     bkh, aoe, bksel, bkp, bke};

endmodule


//------------------------------------------------------------------------------
// gen_timer_flags
//
// STAT (sticky flags), IEN (interrupt enables), MIS and the interrupt
// request.  A flag that is set and cleared on the same clock stays set.
//
//   bit 0 UF, 1 TF, 2 BF, 3 EF, 7:4 CCF3..0, 11:8 OVF3..0, 12 COMF, 13 DIRF
//------------------------------------------------------------------------------
module gen_timer_flags (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        stat_we,   // APB write to STAT
    input  wire        ien_we,    // APB write to IEN
    input  wire [13:0] wdata,     // APB write data, low 14 bits
    input  wire        uf_set,    // set request for UF
    input  wire        tf_set,    // set request for TF
    input  wire        bf_set,    // set request for BF
    input  wire        ef_set,    // set request for EF
    input  wire [3:0]  ccf_set,   // set requests for CCF3..CCF0
    input  wire [3:0]  ovf_set,   // set requests for OVF3..OVF0
    input  wire        comf_set,  // set request for COMF
    input  wire        dirf_set,  // set request for DIRF
    input  wire [3:0]  rd_clr,    // CCRn reads that clear CCF3..CCF0
    output wire [31:0] stat,      // STAT read value
    output wire [31:0] ien,       // IEN read value
    output wire [31:0] mis,       // MIS read value
    output wire        irq        // interrupt request
);

    reg [13:0] flag;              // sticky flags
    reg [13:0] mask;              // interrupt enables
    reg        irq_q;

    wire [13:0] set_req = {dirf_set, comf_set, ovf_set, ccf_set,
                           ef_set, bf_set, tf_set, uf_set};
    wire [13:0] w1c     = {14{stat_we}} & wdata;
    wire [13:0] clr_req = w1c | {6'b000000, rd_clr, 4'b0000};

    // flags: set wins over clear
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            flag <= 14'h0000;
        end else begin
            flag <= set_req | (flag & ~clr_req);
        end
    end

    // interrupt enables
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            mask <= 14'h0000;
        end else if (ien_we) begin
            mask <= wdata;
        end
    end

    assign stat = {18'h00000, flag};
    assign ien  = {18'h00000, mask};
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

    // commands: a write to CMD stores the command bits for one clock; a
    // command acts on the clock edge that finds its bit set, and that edge
    // clears the register again unless it is another write to CMD
    reg  [8:0] cmd_q;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            cmd_q <= 9'h000;
        end else if (wr_cmd) begin
            cmd_q <= PWDATA[8:0];
        end else begin
            cmd_q <= 9'h000;
        end
    end

    wire       ug       = cmd_q[0];                 // software update
    wire       tg       = cmd_q[1];                 // software trigger
    wire       bg       = cmd_q[2];                 // software break
    wire       oen      = cmd_q[3];                 // re-arm the outputs
    wire [3:0] ccg      = cmd_q[7:4];               // software channel events
    wire       comg     = cmd_q[8];                 // software COM event

    // ------------------------------------------------------------- registers
    reg        en;                // CTRL[0]
    reg        dir;               // CTRL[1]
    reg [1:0]  cms;               // CTRL[3:2]
    reg        opm;               // CTRL[4]
    reg        arpe;              // CTRL[5]
    reg        udis;              // CTRL[6]
    reg        urs;               // CTRL[7]
    reg        ccpc;              // CTRL[8]
    reg [1:0]  ccus;              // CTRL[10:9]
    reg        comp;              // CTRL[11]  COM pending (read only)
    reg [2:0]  sms;               // SMCR[2:0]
    reg        hall;              // SMCR[3]
    reg [1:0]  tsel;              // SMCR[5:4]
    reg        smpe;              // SMCR[6]
    reg [1:0]  tpsc;              // SMCR[9:8]
    reg [2:0]  sms_sh;            // slave mode shadow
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

    wire        halt;             // counter halted by the output protection
    wire        trg;
    wire        trg_reset;
    wire        trg_start;
    wire        tf_set;
    wire        ef_set;
    wire        enc;
    wire        ce;
    wire        down;

    // slave mode in effect: the SMS field, or its shadow while the slave
    // mode preload is on
    wire [2:0]  sms_e = smpe ? sms_sh : sms;

    gen_timer_slave u_slave (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .sms       (sms_e),
        .tsel      (tsel),
        .tpsc      (tpsc),
        .en        (en),
        .halt      (halt),
        .dir       (dir),
        .tg        (tg),
        .in_lvl    (in_lvl),
        .in_pol    (in_pol),
        .any_ev    (any_ev),
        .sel_ev    (sel_ev),
        .trg       (trg),
        .trg_reset (trg_reset),
        .trg_start (trg_start),
        .tf_set    (tf_set),
        .ef_set    (ef_set),
        .enc       (enc),
        .ce        (ce),
        .down      (down)
    );

    // center-aligned counting: selected by CMS, not available to the encoder
    wire        cms_on  = (cms != 2'b00);
    wire        center  = cms_on & ~enc;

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
    // counter while CMS selects center-aligned counting, by software
    // otherwise
    reg         dir_nx;

    always @* begin
        dir_nx = dir;
        if (enc) begin
            if (ce) begin
                dir_nx = down;
            end
        end else if (cms_on) begin
            if (fupd) begin
                dir_nx = 1'b0;
            end else if (wrap) begin
                dir_nx = ~dir;
            end
        end else if (wr_ctrl) begin
            dir_nx = PWDATA[1];
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            dir <= 1'b0;
        end else begin
            dir <= dir_nx;
        end
    end

    // direction change flag: the decoder or the counter changed DIR
    wire        dirf_set = (enc | cms_on) & (dir_nx != dir);

    // remaining CTRL fields
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            cms  <= 2'b00;
            opm  <= 1'b0;
            arpe <= 1'b0;
            udis <= 1'b0;
            urs  <= 1'b0;
            ccpc <= 1'b0;
            ccus <= 2'b00;
        end else if (wr_ctrl) begin
            cms  <= PWDATA[3:2];
            opm  <= PWDATA[4];
            arpe <= PWDATA[5];
            udis <= PWDATA[6];
            urs  <= PWDATA[7];
            ccpc <= PWDATA[8];
            ccus <= PWDATA[10:9];
        end
    end

    // COM pending: armed by a trigger while CCUS = 11, used up by the next
    // update event
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            comp <= 1'b0;
        end else if (ccus != 2'b11) begin
            comp <= 1'b0;
        end else if (trg) begin
            comp <= 1'b1;
        end else if (uev) begin
            comp <= 1'b0;
        end
    end

    // COM event: the software command, or the source selected by CCUS
    reg         com_src;

    always @* begin
        case (ccus)
            2'b01:   com_src = trg;                 // every trigger
            2'b10:   com_src = uev;                 // every update event
            2'b11:   com_src = comp & uev;          // update event after a trigger
            default: com_src = 1'b0;                // command only
        endcase
    end

    wire        com     = comg | com_src;

    // SMCR
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            sms  <= 3'b000;
            hall <= 1'b0;
            tsel <= 2'b00;
            smpe <= 1'b0;
            tpsc <= 2'b00;
        end else if (wr_smcr) begin
            sms  <= PWDATA[2:0];
            hall <= PWDATA[3];
            tsel <= PWDATA[5:4];
            smpe <= PWDATA[6];
            tpsc <= PWDATA[9:8];
        end
    end

    // slave mode shadow: follows SMS while the preload is off, loaded at
    // the update event while it is on
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            sms_sh <= 3'b000;
        end else if (uev | ~smpe) begin
            sms_sh <= sms;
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
        .clk (PCLK), .rst_n (PRESETn), .pin (cap_i[0]),
        .ftick (ftick), .filt (filt0), .level (flt[0])
    );

    gen_timer_filter u_filter1 (
        .clk (PCLK), .rst_n (PRESETn), .pin (cap_i[1]),
        .ftick (ftick), .filt (filt1), .level (flt[1])
    );

    gen_timer_filter u_filter2 (
        .clk (PCLK), .rst_n (PRESETn), .pin (cap_i[2]),
        .ftick (ftick), .filt (filt2), .level (flt[2])
    );

    gen_timer_filter u_filter3 (
        .clk (PCLK), .rst_n (PRESETn), .pin (cap_i[3]),
        .ftick (ftick), .filt (filt3), .level (flt[3])
    );

    // own input of channel 0: its pin, or the XOR of pins 0, 1 and 2
    wire       in0 = hall ? (flt[0] ^ flt[1] ^ flt[2]) : flt[0];

    // ----------------------------------------------------- output protection
    wire [31:0] brk_rd;
    wire        safe;
    wire [3:0]  ois;
    wire        brk_ev;
    wire        clr_act;
    wire        lock2;
    wire        lock3;

    gen_timer_brk u_brk (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .brk_we  (wr_brk),
        .wdata   (PWDATA[15:0]),
        .bg      (bg),
        .oen     (oen),
        .uev     (uev),
        .flt     (flt),
        .brk_rd  (brk_rd),
        .safe    (safe),
        .halt    (halt),
        .ois     (ois),
        .brk_ev  (brk_ev),
        .clr_act (clr_act),
        .lock2   (lock2),
        .lock3   (lock3)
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
    wire [31:0] cmp0;             // compare values
    wire [31:0] cmp1;
    wire [31:0] cmp2;
    wire [31:0] cmp3;
    wire [3:0]  mref;             // masked references
    wire [3:0]  flag_set;
    wire [3:0]  flag_clr;
    wire [3:0]  ovf_set;

    // channels 0 and 1 form a pair, channels 2 and 3 form a pair: a channel
    // can use its partner's filtered pin, compare value and masked reference
    gen_timer_chan u_chan0 (
        .clk (PCLK), .rst_n (PRESETn),
        .cfg_we (wr_cfg[0]), .ccr_we (wr_ccr[0]), .ccr_re (rd_ccr[0]),
        .wdata (PWDATA), .ccg (ccg[0]), .lock2 (lock2), .lock3 (lock3),
        .tick (tick), .uev (uev), .com (com), .ccpc (ccpc),
        .dir (dir), .down (down), .cms (cms), .cnt (cnt),
        .f_own (in0), .f_alt (flt[1]), .clr_act (clr_act),
        .safe (safe), .ois (ois[0]),
        .alt_cmp (cmp1), .alt_ref (mref[1]),
        .cfg_rd (cfg0), .ccr_rd (ccr0), .filt (filt0),
        .in_lvl (in_lvl[0]), .in_pol (in_pol[0]),
        .any_ev (any_ev[0]), .sel_ev (sel_ev[0]),
        .flag_set (flag_set[0]), .flag_clr (flag_clr[0]),
        .ovf_set (ovf_set[0]),
        .cmp_o (cmp0), .ref_o (mref[0]), .pwm (pwm_o[0])
    );

    gen_timer_chan u_chan1 (
        .clk (PCLK), .rst_n (PRESETn),
        .cfg_we (wr_cfg[1]), .ccr_we (wr_ccr[1]), .ccr_re (rd_ccr[1]),
        .wdata (PWDATA), .ccg (ccg[1]), .lock2 (lock2), .lock3 (lock3),
        .tick (tick), .uev (uev), .com (com), .ccpc (ccpc),
        .dir (dir), .down (down), .cms (cms), .cnt (cnt),
        .f_own (flt[1]), .f_alt (flt[0]), .clr_act (clr_act),
        .safe (safe), .ois (ois[1]),
        .alt_cmp (cmp0), .alt_ref (mref[0]),
        .cfg_rd (cfg1), .ccr_rd (ccr1), .filt (filt1),
        .in_lvl (in_lvl[1]), .in_pol (in_pol[1]),
        .any_ev (any_ev[1]), .sel_ev (sel_ev[1]),
        .flag_set (flag_set[1]), .flag_clr (flag_clr[1]),
        .ovf_set (ovf_set[1]),
        .cmp_o (cmp1), .ref_o (mref[1]), .pwm (pwm_o[1])
    );

    gen_timer_chan u_chan2 (
        .clk (PCLK), .rst_n (PRESETn),
        .cfg_we (wr_cfg[2]), .ccr_we (wr_ccr[2]), .ccr_re (rd_ccr[2]),
        .wdata (PWDATA), .ccg (ccg[2]), .lock2 (lock2), .lock3 (lock3),
        .tick (tick), .uev (uev), .com (com), .ccpc (ccpc),
        .dir (dir), .down (down), .cms (cms), .cnt (cnt),
        .f_own (flt[2]), .f_alt (flt[3]), .clr_act (clr_act),
        .safe (safe), .ois (ois[2]),
        .alt_cmp (cmp3), .alt_ref (mref[3]),
        .cfg_rd (cfg2), .ccr_rd (ccr2), .filt (filt2),
        .in_lvl (in_lvl[2]), .in_pol (in_pol[2]),
        .any_ev (any_ev[2]), .sel_ev (sel_ev[2]),
        .flag_set (flag_set[2]), .flag_clr (flag_clr[2]),
        .ovf_set (ovf_set[2]),
        .cmp_o (cmp2), .ref_o (mref[2]), .pwm (pwm_o[2])
    );

    gen_timer_chan u_chan3 (
        .clk (PCLK), .rst_n (PRESETn),
        .cfg_we (wr_cfg[3]), .ccr_we (wr_ccr[3]), .ccr_re (rd_ccr[3]),
        .wdata (PWDATA), .ccg (ccg[3]), .lock2 (lock2), .lock3 (lock3),
        .tick (tick), .uev (uev), .com (com), .ccpc (ccpc),
        .dir (dir), .down (down), .cms (cms), .cnt (cnt),
        .f_own (flt[3]), .f_alt (flt[2]), .clr_act (clr_act),
        .safe (safe), .ois (ois[3]),
        .alt_cmp (cmp2), .alt_ref (mref[2]),
        .cfg_rd (cfg3), .ccr_rd (ccr3), .filt (filt3),
        .in_lvl (in_lvl[3]), .in_pol (in_pol[3]),
        .any_ev (any_ev[3]), .sel_ev (sel_ev[3]),
        .flag_set (flag_set[3]), .flag_clr (flag_clr[3]),
        .ovf_set (ovf_set[3]),
        .cmp_o (cmp3), .ref_o (mref[3]), .pwm (pwm_o[3])
    );

    // ------------------------------------------------- flags and interrupt
    wire [31:0] stat;
    wire [31:0] ien;
    wire [31:0] mis;

    gen_timer_flags u_flags (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .stat_we  (wr_stat),
        .ien_we   (wr_ien),
        .wdata    (PWDATA[13:0]),
        .uf_set   (uf_set),
        .tf_set   (tf_set),
        .bf_set   (brk_ev),
        .ef_set   (ef_set),
        .ccf_set  (flag_set),
        .ovf_set  (ovf_set),
        .comf_set (com),
        .dirf_set (dirf_set),
        .rd_clr   (flag_clr),
        .stat     (stat),
        .ien      (ien),
        .mis      (mis),
        .irq      (IRQ)
    );

    // ------------------------------------------------------------- read data
    // The register selected by PADDR[7:2] alone is copied into the read
    // data register on every clock.
    wire [31:0] ctrl_rd = {20'h00000, comp, ccus, ccpc, urs, udis, arpe, opm,
                           cms, dir, en};
    wire [31:0] smcr_rd = {22'h000000, tpsc, 1'b0, smpe, tsel, hall, sms};

    reg  [31:0] rd_mux;

    always @* begin
        case (addr)
            6'h00:   rd_mux = ctrl_rd;              // CTRL
            6'h01:   rd_mux = smcr_rd;              // SMCR
            6'h02:   rd_mux = stat;                 // STAT
            6'h03:   rd_mux = ien;                  // IEN
            6'h04:   rd_mux = mis;                  // MIS
            6'h05:   rd_mux = {23'h000000, cmd_q};  // CMD
            6'h06:   rd_mux = {16'h0000, psc};      // PSC
            6'h07:   rd_mux = arr;                  // ARR
            6'h08:   rd_mux = cnt;                  // CNT
            6'h09:   rd_mux = {16'h0000, rep, rcr}; // RCR
            6'h0A:   rd_mux = brk_rd;               // BRK
            6'h0B:   rd_mux = {24'h000000, fdiv};   // FDIV
            6'h0C:   rd_mux = cfg0;                 // CHCFG0
            6'h0D:   rd_mux = cfg1;                 // CHCFG1
            6'h0E:   rd_mux = cfg2;                 // CHCFG2
            6'h0F:   rd_mux = cfg3;                 // CHCFG3
            6'h10:   rd_mux = ccr0;                 // CCR0
            6'h11:   rd_mux = ccr1;                 // CCR1
            6'h12:   rd_mux = ccr2;                 // CCR2
            6'h13:   rd_mux = ccr3;                 // CCR3
            default: rd_mux = 32'h0000_0000;        // unmapped
        endcase
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            PRDATA <= 32'h0000_0000;
        end else begin
            PRDATA <= rd_mux;
        end
    end

endmodule
