//==============================================================================
// gen_r3_fable.v
//
// gen_timer : general-purpose 32-bit timer with an APB3 slave port.
//
//   * 32-bit counter, 16-bit prescaler with a preloaded divider
//   * up, down and center-aligned counting, one-pulse mode
//   * period (ARR) and compare (CCRn) shadow registers, loaded at the
//     update event; software update command
//   * four channels, each either input capture or output compare / PWM
//   * capture inputs: two-flop synchronizer, consecutive-sample filter,
//     edge select, event prescaler, alternate (paired) input select
//   * trigger: an input edge can start the counter and / or force an update
//   * sticky status flags (update, trigger, capture/compare, overcapture)
//     with write-1-to-clear, interrupt enables, registered interrupt request
//
// Modules in this file
//   gen_timer          top: APB decode, control / PSC / ARR registers, wiring
//   gen_timer_presc    prescaler: divider shadow, prescaler counter, count tick
//   gen_timer_count    counter, period shadow, limit detection
//   gen_timer_sync     two-flop synchronizer
//   gen_timer_filter   capture input filter
//   gen_timer_chan     one capture / compare channel
//   gen_timer_flags    status flags, interrupt enables, interrupt request
//
// One clock (PCLK).  Asynchronous active-low reset (PRESETn).  Every
// register has a reset value.
//==============================================================================


//------------------------------------------------------------------------------
// gen_timer_presc
//
// The prescaler counter runs while the timer is enabled.  A count tick is
// produced in every cycle in which the timer is enabled and the prescaler
// counter equals the active divider.  The active divider is a shadow of the
// PSC register and is loaded only at an update event.  A forced update
// (software command or trigger reset) restarts the prescaler counter.
//------------------------------------------------------------------------------
module gen_timer_presc (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        en,        // CTRL.EN
    input  wire        fupd,      // forced update
    input  wire        uev,       // update event: load the shadow
    input  wire [15:0] psc,       // PSC register (preload value)
    output wire        tick       // count tick
);

    reg  [15:0] div_sh;           // active divider (shadow of PSC)
    reg  [15:0] div_cnt;          // prescaler counter

    wire        div_hit = (div_cnt == div_sh);

    assign tick = en & div_hit;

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
        end else if (en) begin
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
// "wrap" marks a count tick taken at the limit of the current direction
// (counter at or above the active period when counting up, counter at zero
// when counting down).  In the edge-aligned modes the counter restarts from
// the other end; in center-aligned mode it turns around (the direction bit
// itself lives in the top module).
//------------------------------------------------------------------------------
module gen_timer_count (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        tick,      // count tick
    input  wire        fupd,      // forced update
    input  wire        uev,       // update event: load the shadow
    input  wire        cnt_we,    // APB write to CNT
    input  wire [31:0] wdata,     // APB write data
    input  wire        center,    // center-aligned mode selected
    input  wire        dir,       // direction: 0 = up, 1 = down
    input  wire        arpe,      // period preload enable
    input  wire        udis,      // update disable
    input  wire [31:0] arr,       // ARR register (preload value)
    output reg  [31:0] cnt,       // counter
    output wire        wrap       // count tick at the limit
);

    reg  [31:0] arr_sh;           // period shadow

    // active period, and the value a down-counter restarts from
    wire [31:0] period  = arpe ? arr_sh : arr;
    wire [31:0] reload  = (arpe & udis) ? arr_sh : arr;

    wire        at_top  = (cnt >= period);
    wire        at_zero = (cnt == 32'h0000_0000);
    wire        at_lim  = dir ? at_zero : at_top;

    assign wrap = tick & at_lim;

    // period shadow
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            arr_sh <= 32'hFFFF_FFFF;
        end else if (uev | ~arpe) begin
            arr_sh <= arr;
        end
    end

    // counter value after a count tick
    reg  [31:0] cnt_tick;

    always @* begin
        if (!center) begin
            // edge-aligned
            if (!dir) begin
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
            if (dir ^ at_lim) begin
                // step down
                if (at_zero) begin
                    cnt_tick = cnt;
                end else begin
                    cnt_tick = cnt - 32'h0000_0001;
                end
            end else begin
                // step up
                if (at_top) begin
                    cnt_tick = cnt;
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
// Capture input filter.  The filtered level changes only after the
// synchronized pin has differed from it on (filt + 1) consecutive clocks.
// Any clock on which the two agree restarts the count.
//------------------------------------------------------------------------------
module gen_timer_filter (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       pin,        // raw capture pin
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
        end else if (!differs) begin
            run <= 4'h0;
        end else if (run_done) begin
            f   <= s;
            run <= 4'h0;
        end else begin
            run <= run + 4'h1;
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
// the selected output mode.
//
// Capture: the selected filtered input is edge-detected; every 1st, 2nd, 4th
// or 8th selected edge copies the counter into CCRn.  A software event does
// the same without touching the event counter.
//
// The edge detector runs in both channel functions; its output is also
// offered to the top module as a trigger source.
//------------------------------------------------------------------------------
module gen_timer_chan (
    input  wire        clk,
    input  wire        rst_n,
    // register access
    input  wire        cfg_we,    // APB write to CHCFGn
    input  wire        ccr_we,    // APB write to CCRn
    input  wire [31:0] wdata,     // APB write data
    input  wire        ccg,       // CMD.CCGn written 1
    // timebase
    input  wire        tick,      // count tick
    input  wire        uev,       // update event
    input  wire        dir,       // counter direction
    input  wire [1:0]  cms,       // CTRL.CMS
    input  wire [31:0] cnt,       // counter
    // filtered capture inputs
    input  wire        f_own,     // this channel's pin
    input  wire        f_alt,     // the paired channel's pin
    // read data and status
    output wire [31:0] cfg_rd,    // CHCFGn read value
    output wire [31:0] ccr_rd,    // CCRn read value
    output wire [3:0]  filt,      // CHCFGn.FILT, for this channel's pin filter
    output wire        cap_mode,  // CHCFGn.CCS
    output wire        sel_ev,    // a selected input edge is seen
    output wire        cap_ev,    // capture event
    output wire        flag_set,  // set request for the channel flag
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

    assign cfg_rd   = {12'h000, filt_q, 2'b00, icpsc, 1'b0, xsel, esel,
                       1'b0, ocm, ple, pol, ccs, cce};
    assign filt     = filt_q;
    assign cap_mode = ccs;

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

    assign cap_ev = cap_on & ((sel_edge & ev_hit) | ccg);

    // ------------------------------------------------------ CCRn and shadow
    reg [31:0] ccr;
    reg [31:0] ccr_sh;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ccr <= 32'h0000_0000;
        end else if (cap_ev) begin
            ccr <= cnt;
        end else if (ccr_we & ~ccs) begin
            ccr <= wdata;
        end
    end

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

    // in center-aligned mode CMS selects which matches set the flag
    reg         dir_ok;

    always @* begin
        case (cms)
            2'b01:   dir_ok = dir;       // matches while counting down
            2'b10:   dir_ok = ~dir;      // matches while counting up
            default: dir_ok = 1'b1;      // every match
        endcase
    end

    assign flag_set = cap_ev | (match & dir_ok) | (ccg & ~ccs);

    // ----------------------------------------------------- output reference
    reg oref;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            oref <= 1'b0;
        end else if (!ccs) begin
            case (ocm)
                3'b000: begin                       // frozen
                    oref <= oref;
                end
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
                    oref <= cmp_lt;
                end
                default: begin                      // PWM 2
                    oref <= ~cmp_lt;
                end
            endcase
        end
    end

    assign pwm = cce & ~ccs & (oref ^ pol);

endmodule


//------------------------------------------------------------------------------
// gen_timer_flags
//
// STAT (sticky flags), IEN (interrupt enables), MIS and the interrupt
// request.  A flag that is set and cleared on the same clock stays set.
// An overcapture is a capture event that finds the channel flag already set
// and not being cleared on that clock.
//------------------------------------------------------------------------------
module gen_timer_flags (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        stat_we,   // APB write to STAT
    input  wire        ien_we,    // APB write to IEN
    input  wire        w_u,       // write data bit 0
    input  wire        w_t,       // write data bit 1
    input  wire [3:0]  w_cc,      // write data bits 7:4
    input  wire [3:0]  w_ov,      // write data bits 11:8
    input  wire        uf_set,    // set request for UF
    input  wire        tf_set,    // set request for TF
    input  wire [3:0]  ccf_set,   // set requests for CCF3..CCF0
    input  wire [3:0]  cap_ev,    // capture events
    input  wire [3:0]  rd_clr,    // CCRn read by a capture channel
    output wire [31:0] stat,      // STAT read value
    output wire [31:0] ien,       // IEN read value
    output wire [31:0] mis,       // MIS read value
    output wire        irq        // interrupt request
);

    reg        uf;                // update flag
    reg        tf;                // trigger flag
    reg [3:0]  ccf;               // capture/compare flags
    reg [3:0]  ovf;               // overcapture flags

    reg        uie;               // interrupt enables
    reg        tie;
    reg [3:0]  ccie;
    reg [3:0]  ovie;

    reg        irq_q;

    wire       uf_clr  = stat_we & w_u;
    wire       tf_clr  = stat_we & w_t;
    wire [3:0] ccf_clr = ({4{stat_we}} & w_cc) | rd_clr;
    wire [3:0] ovf_clr = {4{stat_we}} & w_ov;

    wire [3:0] ovf_set = cap_ev & ccf & ~ccf_clr;

    // flags: set wins over clear
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            uf  <= 1'b0;
            tf  <= 1'b0;
            ccf <= 4'h0;
            ovf <= 4'h0;
        end else begin
            uf  <= uf_set  | (uf  & ~uf_clr);
            tf  <= tf_set  | (tf  & ~tf_clr);
            ccf <= ccf_set | (ccf & ~ccf_clr);
            ovf <= ovf_set | (ovf & ~ovf_clr);
        end
    end

    // interrupt enables
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            uie  <= 1'b0;
            tie  <= 1'b0;
            ccie <= 4'h0;
            ovie <= 4'h0;
        end else if (ien_we) begin
            uie  <= w_u;
            tie  <= w_t;
            ccie <= w_cc;
            ovie <= w_ov;
        end
    end

    assign stat = {20'h00000, ovf,  ccf,  2'b00, tf,  uf};
    assign ien  = {20'h00000, ovie, ccie, 2'b00, tie, uie};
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
    wire       sel_stat = (addr == 6'h01);          // 0x04
    wire       sel_ien  = (addr == 6'h02);          // 0x08
    wire       sel_cmd  = (addr == 6'h04);          // 0x10
    wire       sel_psc  = (addr == 6'h05);          // 0x14
    wire       sel_arr  = (addr == 6'h06);          // 0x18
    wire       sel_cnt  = (addr == 6'h07);          // 0x1C
    wire       sel_cfg  = (addr[5:2] == 4'h2);      // 0x20 .. 0x2C
    wire       sel_ccr  = (addr[5:2] == 4'h3);      // 0x30 .. 0x3C

    wire [3:0] ch_sel   = 4'b0001 << addr[1:0];     // one-hot channel index

    wire       wr_ctrl  = apb_wr & sel_ctrl;
    wire       wr_stat  = apb_wr & sel_stat;
    wire       wr_ien   = apb_wr & sel_ien;
    wire       wr_cmd   = apb_wr & sel_cmd;
    wire       wr_psc   = apb_wr & sel_psc;
    wire       wr_arr   = apb_wr & sel_arr;
    wire       wr_cnt   = apb_wr & sel_cnt;
    wire [3:0] wr_cfg   = {4{apb_wr & sel_cfg}} & ch_sel;
    wire [3:0] wr_ccr   = {4{apb_wr & sel_ccr}} & ch_sel;
    wire [3:0] rd_ccr   = {4{apb_rd & sel_ccr}} & ch_sel;

    // commands (CMD is write-only, nothing is stored)
    wire       ug       = wr_cmd & PWDATA[0];
    wire [3:0] ccg      = {4{wr_cmd}} & PWDATA[7:4];

    // ------------------------------------------------------------- registers
    reg        en;                // CTRL[0]
    reg        dir;               // CTRL[1]
    reg [1:0]  cms;               // CTRL[3:2]
    reg        opm;               // CTRL[4]
    reg        arpe;              // CTRL[5]
    reg        udis;              // CTRL[6]
    reg        urs;               // CTRL[7]
    reg        tstart;            // CTRL[8]
    reg        treset;            // CTRL[9]
    reg [1:0]  tsel;              // CTRL[11:10]
    reg [15:0] psc;               // PSC
    reg [31:0] arr;               // ARR

    // ------------------------------------------------------------- timebase
    wire        tick;
    wire        wrap;
    wire [31:0] cnt;
    wire [3:0]  sel_ev;           // selected input edge seen, per channel

    wire        center  = (cms != 2'b00);

    // trigger: a selected input edge on the channel chosen by TSEL, while
    // at least one trigger action is enabled
    reg         trg_in;

    always @* begin
        case (tsel)
            2'b00:   trg_in = sel_ev[0];
            2'b01:   trg_in = sel_ev[1];
            2'b10:   trg_in = sel_ev[2];
            default: trg_in = sel_ev[3];
        endcase
    end

    wire        trg       = (tstart | treset) & trg_in;
    wire        trg_start = trg & tstart;
    wire        trg_reset = trg & treset;

    // forced update: software command or trigger reset
    wire        fupd    = ug | trg_reset;

    // update event: shadow registers are loaded
    wire        uev     = (wrap | fupd) & ~udis;
    // counter update event: sets UF, ends a one-pulse run
    wire        cnt_uev = wrap & ~udis;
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

    // CTRL.DIR: owned by the counter in center-aligned mode, by software
    // otherwise
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            dir <= 1'b0;
        end else if (center) begin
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
            cms    <= 2'b00;
            opm    <= 1'b0;
            arpe   <= 1'b0;
            udis   <= 1'b0;
            urs    <= 1'b0;
            tstart <= 1'b0;
            treset <= 1'b0;
            tsel   <= 2'b00;
        end else if (wr_ctrl) begin
            cms    <= PWDATA[3:2];
            opm    <= PWDATA[4];
            arpe   <= PWDATA[5];
            udis   <= PWDATA[6];
            urs    <= PWDATA[7];
            tstart <= PWDATA[8];
            treset <= PWDATA[9];
            tsel   <= PWDATA[11:10];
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

    gen_timer_presc u_presc (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .en     (en),
        .fupd   (fupd),
        .uev    (uev),
        .psc    (psc),
        .tick   (tick)
    );

    gen_timer_count u_count (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .tick   (tick),
        .fupd   (fupd),
        .uev    (uev),
        .cnt_we (wr_cnt),
        .wdata  (PWDATA),
        .center (center),
        .dir    (dir),
        .arpe   (arpe),
        .udis   (udis),
        .arr    (arr),
        .cnt    (cnt),
        .wrap   (wrap)
    );

    // -------------------------------------------------------- capture inputs
    wire [3:0] flt;               // filtered capture pins
    wire [3:0] filt0;
    wire [3:0] filt1;
    wire [3:0] filt2;
    wire [3:0] filt3;

    gen_timer_filter u_filter0 (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .pin    (cap_i[0]),
        .filt   (filt0),
        .level  (flt[0])
    );

    gen_timer_filter u_filter1 (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .pin    (cap_i[1]),
        .filt   (filt1),
        .level  (flt[1])
    );

    gen_timer_filter u_filter2 (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .pin    (cap_i[2]),
        .filt   (filt2),
        .level  (flt[2])
    );

    gen_timer_filter u_filter3 (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .pin    (cap_i[3]),
        .filt   (filt3),
        .level  (flt[3])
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
    wire [3:0]  cap_mode;
    wire [3:0]  cap_ev;
    wire [3:0]  flag_set;

    // channels 0 and 1 form a pair, channels 2 and 3 form a pair: the
    // alternate input of a channel is the filtered pin of its partner
    gen_timer_chan u_chan0 (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .cfg_we   (wr_cfg[0]),
        .ccr_we   (wr_ccr[0]),
        .wdata    (PWDATA),
        .ccg      (ccg[0]),
        .tick     (tick),
        .uev      (uev),
        .dir      (dir),
        .cms      (cms),
        .cnt      (cnt),
        .f_own    (flt[0]),
        .f_alt    (flt[1]),
        .cfg_rd   (cfg0),
        .ccr_rd   (ccr0),
        .filt     (filt0),
        .cap_mode (cap_mode[0]),
        .sel_ev   (sel_ev[0]),
        .cap_ev   (cap_ev[0]),
        .flag_set (flag_set[0]),
        .pwm      (pwm_o[0])
    );

    gen_timer_chan u_chan1 (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .cfg_we   (wr_cfg[1]),
        .ccr_we   (wr_ccr[1]),
        .wdata    (PWDATA),
        .ccg      (ccg[1]),
        .tick     (tick),
        .uev      (uev),
        .dir      (dir),
        .cms      (cms),
        .cnt      (cnt),
        .f_own    (flt[1]),
        .f_alt    (flt[0]),
        .cfg_rd   (cfg1),
        .ccr_rd   (ccr1),
        .filt     (filt1),
        .cap_mode (cap_mode[1]),
        .sel_ev   (sel_ev[1]),
        .cap_ev   (cap_ev[1]),
        .flag_set (flag_set[1]),
        .pwm      (pwm_o[1])
    );

    gen_timer_chan u_chan2 (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .cfg_we   (wr_cfg[2]),
        .ccr_we   (wr_ccr[2]),
        .wdata    (PWDATA),
        .ccg      (ccg[2]),
        .tick     (tick),
        .uev      (uev),
        .dir      (dir),
        .cms      (cms),
        .cnt      (cnt),
        .f_own    (flt[2]),
        .f_alt    (flt[3]),
        .cfg_rd   (cfg2),
        .ccr_rd   (ccr2),
        .filt     (filt2),
        .cap_mode (cap_mode[2]),
        .sel_ev   (sel_ev[2]),
        .cap_ev   (cap_ev[2]),
        .flag_set (flag_set[2]),
        .pwm      (pwm_o[2])
    );

    gen_timer_chan u_chan3 (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .cfg_we   (wr_cfg[3]),
        .ccr_we   (wr_ccr[3]),
        .wdata    (PWDATA),
        .ccg      (ccg[3]),
        .tick     (tick),
        .uev      (uev),
        .dir      (dir),
        .cms      (cms),
        .cnt      (cnt),
        .f_own    (flt[3]),
        .f_alt    (flt[2]),
        .cfg_rd   (cfg3),
        .ccr_rd   (ccr3),
        .filt     (filt3),
        .cap_mode (cap_mode[3]),
        .sel_ev   (sel_ev[3]),
        .cap_ev   (cap_ev[3]),
        .flag_set (flag_set[3]),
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
        .w_cc    (PWDATA[7:4]),
        .w_ov    (PWDATA[11:8]),
        .uf_set  (uf_set),
        .tf_set  (trg),
        .ccf_set (flag_set),
        .cap_ev  (cap_ev),
        .rd_clr  (rd_ccr & cap_mode),
        .stat    (stat),
        .ien     (ien),
        .mis     (mis),
        .irq     (IRQ)
    );

    // -------------------------------------------------------------- read mux
    // Combinational, selected by PADDR[7:2] alone.
    wire [31:0] ctrl_rd = {20'h00000, tsel, treset, tstart,
                           urs, udis, arpe, opm, cms, dir, en};

    always @* begin
        case (addr)
            6'h00:   PRDATA = ctrl_rd;              // CTRL
            6'h01:   PRDATA = stat;                 // STAT
            6'h02:   PRDATA = ien;                  // IEN
            6'h03:   PRDATA = mis;                  // MIS
            6'h05:   PRDATA = {16'h0000, psc};      // PSC
            6'h06:   PRDATA = arr;                  // ARR
            6'h07:   PRDATA = cnt;                  // CNT
            6'h08:   PRDATA = cfg0;                 // CHCFG0
            6'h09:   PRDATA = cfg1;                 // CHCFG1
            6'h0A:   PRDATA = cfg2;                 // CHCFG2
            6'h0B:   PRDATA = cfg3;                 // CHCFG3
            6'h0C:   PRDATA = ccr0;                 // CCR0
            6'h0D:   PRDATA = ccr1;                 // CCR1
            6'h0E:   PRDATA = ccr2;                 // CCR2
            6'h0F:   PRDATA = ccr3;                 // CCR3
            default: PRDATA = 32'h0000_0000;        // CMD and unmapped
        endcase
    end

endmodule
