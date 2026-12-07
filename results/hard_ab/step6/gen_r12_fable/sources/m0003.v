//==============================================================================
// gen_r12_fable.v
//
// gen_wdt : windowed watchdog timer with a key-protected APB3 register
//           interface.
//
// Modules in this file
//   gen_wdt        top level: APB decode, control register, read multiplexer
//   wdt_sync2      two-flop synchronizer for the debug freeze input
//   wdt_keylock    key decoder, register-lock state and unlock timer
//   wdt_cfgreg     configuration register: programmed value, value in effect,
//                  busy flag
//   wdt_prescaler  divider register, PCLK prescaler, watchdog tick
//   wdt_counter    12-bit down-counter, start / refresh / window / early
//                  warning logic
//   wdt_rstctl     reset-cause flags, reset request, minimum-hold counter,
//                  first-event counter capture
//   wdt_intc       interrupt flags, interrupt enables and the IRQ register
//
// One clock (PCLK), one asynchronous active-low reset (PRESETn). Every
// register has a reset value. All next-state logic uses the values that
// registers and inputs hold before the clock edge; nothing is bypassed.
//==============================================================================


//------------------------------------------------------------------------------
// wdt_sync2
//
// Two flip-flops in series, both reset to 0. A value sampled from d at one
// rising edge is on q after the next rising edge.
//------------------------------------------------------------------------------
module wdt_sync2 (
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
            stage2 <= (1'b0) ^ 1;
        end else begin
            stage1 <= d;
            stage2 <= stage1;
        end
    end

    assign q = stage2;

endmodule


//------------------------------------------------------------------------------
// wdt_keylock
//
// Decodes writes to the KEY register and keeps the lock state of the
// protected registers.
//
//   START    0xB007   start the watchdog           (lock state unchanged)
//   UNLOCK   0x0C5A   open the lock and restart the unlock timer
//   REFRESH  0xFEED   refresh the watchdog         (lock state unchanged)
//   RELOCK   0x10CC   close the lock
//   other             invalid key: close the lock
//
// The lock also closes by itself: the unlock timer is loaded with 63 by
// every UNLOCK key and counts down to 0 on the following edges; on the edge
// after it has reached 0 the lock closes, 64 edges after the UNLOCK key.
//
// Priority on one edge: reset event (force_lock) > UNLOCK key > RELOCK key,
// invalid key, timer expiry.
//------------------------------------------------------------------------------
module wdt_keylock (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        key_wr,       // bus write to KEY in this cycle
    input  wire [15:0] key,          // write data, low 16 bits
    input  wire        force_lock,   // a reset event happens in this cycle
    output wire        k_start,      // START key written
    output wire        k_refresh,    // REFRESH key written
    output wire        k_bad,        // invalid key written
    output reg         unlocked      // 1 = protected registers are writable
);

    localparam [15:0] KEY_START   = 16'hB007;
    localparam [15:0] KEY_UNLOCK  = 16'h0C5A;
    localparam [15:0] KEY_REFRESH = 16'hFEED;
    localparam [15:0] KEY_RELOCK  = 16'h10CC;

    localparam [5:0]  TIMER_LOAD  = 6'd63;

    reg  [5:0] timer;

    wire match_start   = (key == KEY_START);
    wire match_unlock  = (key == KEY_UNLOCK);
    wire match_refresh = (key == KEY_REFRESH);
    wire match_relock  = (key == KEY_RELOCK);

    wire match_any     = match_start | match_unlock | match_refresh | match_relock;

    wire k_unlock      = key_wr & match_unlock;
    wire k_relock      = key_wr & match_relock;

    wire timer_zero    = (timer == 6'd0);

    assign k_start     = key_wr & match_start;
    assign k_refresh   = key_wr & match_refresh;
    assign k_bad       = key_wr & ~match_any;

    // ---- lock state ----------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            unlocked <= 1'b0;
        end else if (force_lock) begin
            unlocked <= 1'b0;
        end else if (k_unlock) begin
            unlocked <= 1'b1;
        end else if (k_relock | k_bad | timer_zero) begin
            unlocked <= 1'b0;
        end
    end

    // ---- unlock timer --------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            timer <= 6'd0;
        end else if (k_unlock) begin
            timer <= TIMER_LOAD;
        end else if (!timer_zero) begin
            timer <= timer - 6'd1;
        end
    end

endmodule


//------------------------------------------------------------------------------
// wdt_cfgreg
//
// One configuration register (RELOAD, WINDOW, EWARN). It keeps two copies of
// its value:
//
//   prog  the programmed value: what software wrote last (read back)
//   eff   the value in effect: what the watchdog logic uses
//
// A write request is accepted only while busy = 0. An accepted write stores
// the data in prog and sets busy. On the next "apply" event eff takes prog
// and busy clears. A write request while busy = 1 changes nothing and is
// reported on wr_reject.
//
// An apply event in the same cycle as an accepted write copies the old prog
// value (the write is not seen yet) and does not clear busy: the write wins.
//------------------------------------------------------------------------------
module wdt_cfgreg #(
    parameter               WIDTH       = 12,
    parameter [WIDTH-1:0]   RESET_VALUE = {WIDTH{1'b0}}
) (
    input  wire             clk,
    input  wire             rst_n,
    input  wire             wr_req,      // write to this register, lock open
    input  wire [WIDTH-1:0] wr_data,
    input  wire             apply,       // event at which prog takes effect
    output reg  [WIDTH-1:0] prog,
    output reg  [WIDTH-1:0] eff,
    output reg              busy,
    output wire             wr_reject    // write refused because busy
);

    wire wr_accept = wr_req & ~busy;

    assign wr_reject = wr_req & busy;

    // programmed value
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            prog <= RESET_VALUE;
        end else if (wr_accept) begin
            prog <= wr_data;
        end
    end

    // value in effect
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            eff <= RESET_VALUE;
        end else if (apply) begin
            eff <= prog;
        end
    end

    // busy flag: an accepted write wins over an apply event
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            busy <= 1'b0;
        end else if (wr_accept) begin
            busy <= 1'b1;
        end else if (apply) begin
            busy <= 1'b0;
        end
    end

endmodule


//------------------------------------------------------------------------------
// wdt_prescaler
//
// The divider register (PRESC) and the prescale counter.
//
// The prescale counter is a free-running 8-bit down-counter. A tick is a
// cycle in which the count is 0 and hold is 0. On the edge that ends a tick
// cycle the count reloads from the divider register; otherwise it counts
// down. While hold = 1 the count keeps its value and there is no tick.
// With a constant divider D there is one tick every D + 1 cycles.
//
// The divider register is written like the other configuration registers:
// only while its busy flag is 0. The busy flag sets on an accepted write and
// clears on the next tick, which is also the first reload that uses the new
// divider.
//------------------------------------------------------------------------------
module wdt_prescaler (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       hold,       // debug freeze in effect
    input  wire       wr_req,     // write to PRESC, lock open
    input  wire [7:0] wr_data,
    output reg  [7:0] div,        // divider register
    output reg        busy,
    output wire       wr_reject,  // write refused because busy
    output wire       tick
);

    localparam [7:0] DIV_RESET = 8'h03;

    reg  [7:0] count;

    wire at_zero   = (count == 8'd0);
    wire wr_accept = wr_req & ~busy;

    assign tick      = at_zero & ~hold;
    assign wr_reject = wr_req & busy;

    // divider register
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            div <= DIV_RESET;
        end else if (wr_accept) begin
            div <= wr_data;
        end
    end

    // busy flag: an accepted write wins over a tick
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            busy <= 1'b0;
        end else if (wr_accept) begin
            busy <= 1'b1;
        end else if (tick) begin
            busy <= 1'b0;
        end
    end

    // prescale counter
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            count <= 8'd0;
        end else if (!hold) begin
            if (at_zero) begin
                count <= div;
            end else begin
                count <= count - 8'd1;
            end
        end
    end

endmodule


//------------------------------------------------------------------------------
// wdt_counter
//
// The watchdog itself.
//
//   run    set by the START key, cleared only by reset
//   pend   a counter load is pending (requested by START or by an accepted
//          REFRESH); the load happens on the next tick
//   count  12-bit down-counter, changes only on ticks
//
// On a tick, in this priority:
//   1. pend = 1            : count loads the reload value in effect
//   2. run = 1, count = 0  : timeout; count loads the reload value in effect
//   3. run = 1             : count decrements
//
// A REFRESH key written while run = 1 is checked against the window in
// effect. The value checked is count, or, while a load is already pending,
// the reload value in effect (the counter is treated as already reloaded).
// A check value above the window is an early refresh: a reset event, and the
// key has no other effect. Otherwise the refresh is accepted: it sets pend
// (if pend is already set nothing changes).
//
// The early-warning event is a decrement whose result equals the early
// warning threshold in effect.
//------------------------------------------------------------------------------
module wdt_counter (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        tick,
    input  wire        k_start,       // START key written in this cycle
    input  wire        k_refresh,     // REFRESH key written in this cycle
    input  wire [11:0] reload_eff,
    input  wire [11:0] window_eff,
    input  wire [11:0] ewarn_eff,
    output reg         run,
    output reg         pend,
    output reg  [11:0] count,
    output wire        window_open,   // a REFRESH written now would be accepted
    output wire        load_ev,       // count is loaded on this edge
    output wire        timeout_ev,    // timeout on this edge
    output wire        early_ev,      // early refresh in this cycle
    output wire        ewarn_ev       // early-warning point reached on this edge
);

    // ---- key handling ------------------------------------------------------
    wire        start_ok   = k_start & ~run;
    wire        refresh_wr = k_refresh & run;

    // ---- window check ------------------------------------------------------
    wire [11:0] chk_value  = pend ? reload_eff : count;
    wire        in_window  = (chk_value <= window_eff);

    wire        rf_accept  = refresh_wr & in_window & ~pend;

    assign window_open = run & in_window;
    assign early_ev    = refresh_wr & ~in_window;

    // ---- tick actions ------------------------------------------------------
    wire        at_zero    = (count == 12'd0);
    wire        do_load    = tick & pend;
    wire        do_expire  = tick & run & ~pend & at_zero;
    wire        do_dec     = tick & run & ~pend & ~at_zero;
    wire [11:0] count_dec  = count - 12'd1;

    assign timeout_ev = do_expire;
    assign load_ev    = do_load | do_expire;
    assign ewarn_ev   = do_dec & (count_dec == ewarn_eff);

    // ---- run flag ----------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            run <= 1'b0;
        end else if (start_ok) begin
            run <= 1'b1;
        end
    end

    // ---- pending load ------------------------------------------------------
    // A request made on the same edge as a tick is not served by that tick.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pend <= 1'b0;
        end else if (start_ok | rf_accept) begin
            pend <= 1'b1;
        end else if (tick) begin
            pend <= 1'b0;
        end
    end

    // ---- down-counter ------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            count <= 12'hFFF;
        end else if (load_ev) begin
            count <= reload_eff;
        end else if (do_dec) begin
            count <= count_dec;
        end
    end

endmodule


//------------------------------------------------------------------------------
// wdt_rstctl
//
// Reset events and the reset request.
//
//   tof / winf / keyf / accf   sticky cause flags, one per kind of event
//   req                        reset request, drives rst_req_o
//   hold_cnt                   minimum-assertion counter for req
//   fcnt                       counter value captured at the first event
//                              since the cause flags were last all zero
//
// A cause flag sets on its event and clears when 1 is written to it (an
// event on the same edge wins).
//
// An event raises the request when rst_en = 1 and, in two-stage mode, the
// EVT interrupt flag of an earlier event is still set. An event that raises
// the request sets req and loads the hold counter with 4. The hold counter
// counts down on ticks; req clears when 1 is written to it while the hold
// counter is 0.
//------------------------------------------------------------------------------
module wdt_rstctl (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        tick,
    input  wire        ev_timeout,
    input  wire        ev_window,
    input  wire        ev_key,
    input  wire        ev_access,
    input  wire        rst_en,       // CTRL.RSTEN
    input  wire        two_stage,    // CTRL.TWOSTG
    input  wire        evt_flag,     // INTFLAG.EVT
    input  wire        clr_wr,       // accepted write to RSTSTAT
    input  wire [4:0]  clr_data,     // write data bits 4:0
    input  wire [11:0] count,        // watchdog counter
    output reg         tof,
    output reg         winf,
    output reg         keyf,
    output reg         accf,
    output reg         req,
    output wire        hold,
    output reg  [11:0] fcnt,
    output wire        ev_any
);

    localparam [2:0] HOLD_TICKS = 3'd4;

    reg  [2:0] hold_cnt;

    wire       none_set = ~(tof | winf | keyf | accf);
    wire       armed    = ~two_stage | evt_flag;
    wire       req_set  = ev_any & rst_en & armed;
    wire       req_clr  = clr_wr & clr_data[4] & ~hold;

    assign ev_any = ev_timeout | ev_window | ev_key | ev_access;
    assign hold   = (hold_cnt != 3'd0);

    // ---- cause flags: set wins over write-1-to-clear -------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tof <= 1'b0;
        end else if (ev_timeout) begin
            tof <= 1'b1;
        end else if (clr_wr & clr_data[0]) begin
            tof <= 1'b0;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            winf <= 1'b0;
        end else if (ev_window) begin
            winf <= 1'b1;
        end else if (clr_wr & clr_data[1]) begin
            winf <= 1'b0;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            keyf <= 1'b0;
        end else if (ev_key) begin
            keyf <= 1'b1;
        end else if (clr_wr & clr_data[2]) begin
            keyf <= 1'b0;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            accf <= 1'b0;
        end else if (ev_access) begin
            accf <= 1'b1;
        end else if (clr_wr & clr_data[3]) begin
            accf <= 1'b0;
        end
    end

    // ---- reset request -------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            req <= 1'b0;
        end else if (req_set) begin
            req <= 1'b1;
        end else if (req_clr) begin
            req <= 1'b0;
        end
    end

    // ---- minimum hold: four ticks after the latest event that raised req -----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            hold_cnt <= 3'd0;
        end else if (req_set) begin
            hold_cnt <= HOLD_TICKS;
        end else if (tick & hold) begin
            hold_cnt <= hold_cnt - 3'd1;
        end
    end

    // ---- first-event capture of the watchdog counter -------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            fcnt <= 12'd0;
        end else if (ev_any & none_set) begin
            fcnt <= count;
        end
    end

endmodule


//------------------------------------------------------------------------------
// wdt_intc
//
// Five interrupt flags, their enables and the IRQ output register.
//
//   bit 0  EWF      early-warning point reached
//   bit 1  KEYERR   invalid key written
//   bit 2  LOCKERR  write to a protected register refused (locked)
//   bit 3  BUSYERR  write to a configuration register refused (busy)
//   bit 4  EVT      reset event
//
// A flag sets on its event and clears when 1 is written to it; an event on
// the same edge wins. IRQ is a register: on every edge it takes the OR of
// (flag AND enable) as they were before that edge.
//------------------------------------------------------------------------------
module wdt_intc (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [4:0] set,        // event strobes
    input  wire       flag_wr,    // bus write to INTFLAG
    input  wire       enable_wr,  // bus write to INTEN
    input  wire [4:0] wr_data,
    output reg  [4:0] flag,
    output reg  [4:0] enable,
    output reg        irq
);

    wire [4:0] clr = {5{flag_wr}} & wr_data;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            flag <= 5'd0;
        end else begin
            flag <= set | (flag & ~clr);
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            enable <= 5'd0;
        end else if (enable_wr) begin
            enable <= wr_data;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            irq <= 1'b0;
        end else begin
            irq <= |(flag & enable);
        end
    end

endmodule


//------------------------------------------------------------------------------
// gen_wdt
//
// Register map (word offset = PADDR[11:2]; PADDR[31:12] and PADDR[1:0] are
// not decoded):
//
//   0x000 KEY      W     key register
//   0x004 CTRL     RW*   [0] FRZEN  [1] STRICT  [2] RSTEN  [3] TWOSTG
//   0x008 PRESC    RW*   [7:0]  prescaler divider
//   0x00C RELOAD   RW*   [11:0] counter reload value
//   0x010 WINDOW   RW*   [11:0] refresh window value
//   0x014 EWARN    RW*   [11:0] early-warning threshold
//   0x018 STATUS   R     state flags
//   0x01C COUNT    R     [11:0] watchdog counter
//   0x020 RSTSTAT  W1C*  cause flags, reset request, hold, first-event count
//   0x024 INTFLAG  W1C   interrupt flags
//   0x028 INTEN    RW    interrupt enables
//
//   * protected: writable only while the register lock is open
//------------------------------------------------------------------------------
module gen_wdt (
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    /* verilator lint_off UNUSEDSIGNAL */
    input  wire [31:0] PADDR,      // only bits [11:2] are decoded
    input  wire [31:0] PWDATA,     // only bits [15:0] are used
    /* verilator lint_on UNUSEDSIGNAL */
    output wire [31:0] PRDATA,
    output wire        PREADY,
    output wire        IRQ,
    input  wire        freeze_i,
    output wire        rst_req_o
);

    // ---- register word offsets ---------------------------------------------
    localparam [9:0] W_KEY     = 10'h000;
    localparam [9:0] W_CTRL    = 10'h001;
    localparam [9:0] W_PRESC   = 10'h002;
    localparam [9:0] W_RELOAD  = 10'h003;
    localparam [9:0] W_WINDOW  = 10'h004;
    localparam [9:0] W_EWARN   = 10'h005;
    localparam [9:0] W_STATUS  = 10'h006;
    localparam [9:0] W_COUNT   = 10'h007;
    localparam [9:0] W_RSTSTAT = 10'h008;
    localparam [9:0] W_INTFLAG = 10'h009;
    localparam [9:0] W_INTEN   = 10'h00A;

    // ---- internal signals --------------------------------------------------
    // key and lock
    wire        k_start;
    wire        k_refresh;
    wire        k_bad;
    wire        unlocked;

    // control register
    reg         frz_en;
    reg         strict;
    reg         rst_en;
    reg         two_stage;

    // debug freeze
    wire        freeze_sync;
    wire        frozen;

    // prescaler
    wire        tick;
    wire [7:0]  div_prog;
    wire        div_busy;
    wire        div_reject;

    // configuration registers
    wire [11:0] rld_prog;
    wire [11:0] rld_eff;
    wire        rld_busy;
    wire        rld_reject;
    wire [11:0] win_prog;
    wire [11:0] win_eff;
    wire        win_busy;
    wire        win_reject;
    wire [11:0] ewn_prog;
    wire [11:0] ewn_eff;
    wire        ewn_busy;
    wire        ewn_reject;

    // watchdog counter
    wire        run;
    wire        pend;
    wire [11:0] wcount;
    wire        window_open;
    wire        load_ev;
    wire        timeout_ev;
    wire        early_ev;
    wire        ewarn_ev;

    // reset control
    wire        tof;
    wire        winf;
    wire        keyf;
    wire        accf;
    wire        req;
    wire        hold;
    wire [11:0] fcnt;
    wire        ev_any;

    // interrupts
    wire [4:0]  int_flag;
    wire [4:0]  int_enable;

    // ---- APB write decode --------------------------------------------------
    // A write happens in a cycle with PSEL, PENABLE and PWRITE all high. The
    // strobes below are high during that cycle and act on the edge ending it.
    wire        bus_wr     = PSEL & PENABLE & PWRITE;
    wire [9:0]  word       = PADDR[11:2];

    wire        wr_key     = bus_wr & (word == W_KEY);
    wire        wr_ctrl    = bus_wr & (word == W_CTRL);
    wire        wr_presc   = bus_wr & (word == W_PRESC);
    wire        wr_reload  = bus_wr & (word == W_RELOAD);
    wire        wr_window  = bus_wr & (word == W_WINDOW);
    wire        wr_ewarn   = bus_wr & (word == W_EWARN);
    wire        wr_rststat = bus_wr & (word == W_RSTSTAT);
    wire        wr_intflag = bus_wr & (word == W_INTFLAG);
    wire        wr_inten   = bus_wr & (word == W_INTEN);

    // ---- register protection -----------------------------------------------
    wire        prot_wr    = wr_ctrl | wr_presc | wr_reload | wr_window |
                             wr_ewarn | wr_rststat;
    wire        lock_viol  = prot_wr & ~unlocked;
    wire        busy_viol  = div_reject | rld_reject | win_reject | ewn_reject;

    // strict mode: only while the watchdog runs
    wire        strict_on  = strict & run;
    wire        ev_key     = k_bad & strict_on;
    wire        ev_access  = lock_viol & strict_on;

    // ---- key decoder and lock ----------------------------------------------
    wdt_keylock u_keylock (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .key_wr     (wr_key),
        .key        (PWDATA[15:0]),
        .force_lock (ev_any),
        .k_start    (k_start),
        .k_refresh  (k_refresh),
        .k_bad      (k_bad),
        .unlocked   (unlocked)
    );

    // ---- control register ---------------------------------------------------
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            frz_en    <= 1'b0;
            strict    <= 1'b0;
            rst_en    <= 1'b1;
            two_stage <= 1'b0;
        end else if (wr_ctrl & unlocked) begin
            frz_en    <= PWDATA[0];
            strict    <= PWDATA[1];
            rst_en    <= PWDATA[2];
            two_stage <= PWDATA[3];
        end
    end

    // ---- debug freeze --------------------------------------------------------
    wdt_sync2 u_freeze_sync (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .d     (freeze_i),
        .q     (freeze_sync)
    );

    assign frozen = freeze_sync & frz_en;

    // ---- prescaler and its divider register ----------------------------------
    wdt_prescaler u_prescaler (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .hold      (frozen),
        .wr_req    (wr_presc & unlocked),
        .wr_data   (PWDATA[7:0]),
        .div       (div_prog),
        .busy      (div_busy),
        .wr_reject (div_reject),
        .tick      (tick)
    );

    // ---- configuration registers --------------------------------------------
    // RELOAD takes effect on the next tick; WINDOW and EWARN take effect on
    // the next load of the watchdog counter.
    wdt_cfgreg #(
        .WIDTH       (12),
        .RESET_VALUE (12'hFFF)
    ) u_reload (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .wr_req    (wr_reload & unlocked),
        .wr_data   (PWDATA[11:0]),
        .apply     (tick),
        .prog      (rld_prog),
        .eff       (rld_eff),
        .busy      (rld_busy),
        .wr_reject (rld_reject)
    );

    wdt_cfgreg #(
        .WIDTH       (12),
        .RESET_VALUE (12'hFFF)
    ) u_window (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .wr_req    (wr_window & unlocked),
        .wr_data   (PWDATA[11:0]),
        .apply     (load_ev),
        .prog      (win_prog),
        .eff       (win_eff),
        .busy      (win_busy),
        .wr_reject (win_reject)
    );

    wdt_cfgreg #(
        .WIDTH       (12),
        .RESET_VALUE (12'h000)
    ) u_ewarn (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .wr_req    (wr_ewarn & unlocked),
        .wr_data   (PWDATA[11:0]),
        .apply     (load_ev),
        .prog      (ewn_prog),
        .eff       (ewn_eff),
        .busy      (ewn_busy),
        .wr_reject (ewn_reject)
    );

    // ---- watchdog counter ----------------------------------------------------
    wdt_counter u_counter (
        .clk         (PCLK),
        .rst_n       (PRESETn),
        .tick        (tick),
        .k_start     (k_start),
        .k_refresh   (k_refresh),
        .reload_eff  (rld_eff),
        .window_eff  (win_eff),
        .ewarn_eff   (ewn_eff),
        .run         (run),
        .pend        (pend),
        .count       (wcount),
        .window_open (window_open),
        .load_ev     (load_ev),
        .timeout_ev  (timeout_ev),
        .early_ev    (early_ev),
        .ewarn_ev    (ewarn_ev)
    );

    // ---- reset events and reset request --------------------------------------
    wdt_rstctl u_rstctl (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .tick       (tick),
        .ev_timeout (timeout_ev),
        .ev_window  (early_ev),
        .ev_key     (ev_key),
        .ev_access  (ev_access),
        .rst_en     (rst_en),
        .two_stage  (two_stage),
        .evt_flag   (int_flag[4]),
        .clr_wr     (wr_rststat & unlocked),
        .clr_data   (PWDATA[4:0]),
        .count      (wcount),
        .tof        (tof),
        .winf       (winf),
        .keyf       (keyf),
        .accf       (accf),
        .req        (req),
        .hold       (hold),
        .fcnt       (fcnt),
        .ev_any     (ev_any)
    );

    assign rst_req_o = req;

    // ---- interrupts ------------------------------------------------------------
    wdt_intc u_intc (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .set       ({ev_any, busy_viol, lock_viol, k_bad, ewarn_ev}),
        .flag_wr   (wr_intflag),
        .enable_wr (wr_inten),
        .wr_data   (PWDATA[4:0]),
        .flag      (int_flag),
        .enable    (int_enable),
        .irq       (IRQ)
    );

    // ---- read multiplexer ------------------------------------------------------
    // Combinational on PADDR[11:2] in every cycle; no read side effects.
    // KEY and unmapped offsets read zero.
    reg [31:0] rdata;

    always @(*) begin
        case (word)
            W_CTRL:    rdata = {28'd0, two_stage, rst_en, strict, frz_en};
            W_PRESC:   rdata = {24'd0, div_prog};
            W_RELOAD:  rdata = {20'd0, rld_prog};
            W_WINDOW:  rdata = {20'd0, win_prog};
            W_EWARN:   rdata = {20'd0, ewn_prog};
            W_STATUS:  rdata = {23'd0, window_open, ewn_busy, win_busy,
                                rld_busy, div_busy, frozen, pend, unlocked,
                                run};
            W_COUNT:   rdata = {20'd0, wcount};
            W_RSTSTAT: rdata = {4'd0, fcnt, 10'd0, hold, req, accf, keyf,
                                winf, tof};
            W_INTFLAG: rdata = {27'd0, int_flag};
            W_INTEN:   rdata = {27'd0, int_enable};
            default:   rdata = 32'd0;
        endcase
    end

    assign PRDATA = rdata;
    assign PREADY = 1'b1;

endmodule
