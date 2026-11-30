// ============================================================================
// gen_rtc : real-time clock with smooth digital calibration, APB3 slave
//
// Single clock (PCLK).  An internal tick divider produces the RTC tick, a
// one-PCLK enable that stands in for the 32.768 kHz oscillator.  All RTC
// timing is counted in these ticks.
//
// Modules in this file
//   rtc_bcd60_inc  : one step of a BCD seconds / minutes counter
//   rtc_hour_inc   : one step up of the BCD hour counter
//   rtc_hour_dec   : one step down of the BCD hour counter
//   rtc_date_inc   : one day forward (weekday, day, month, year)
//   rtc_sec_step   : advance time and date by one second
//   rtc_hour_adj   : add or subtract one hour
//   rtc_keylock    : two-key write-protection unlock
//   rtc_timebase   : tick divider and initialization-mode sequencer
//   rtc_smoothcal  : calibration window counter, mask / insert points,
//                    pending calibration update
//   rtc_prescaler  : async prescaler, subsecond counter, subsecond shift
//   rtc_calendar   : live time and date, hour commands
//   rtc_shadow     : shadow copies, read locks, synchronized flag
//   rtc_alarm      : alarm registers, write-allowed flag, comparator
//   rtc_wakeup     : auto-reload wakeup timer
//   gen_rtc        : top level, APB register file, interrupt
// ============================================================================

// ----------------------------------------------------------------------------
// rtc_bcd60_inc
// Two-digit BCD counter step used for seconds and for minutes.
// d_i = {tens[2:0], units[3:0]}.  59 goes to 00 and reports a wrap.  Any
// other value steps digit-wise: units 9 goes to 0 and the tens digit takes
// one more (3-bit wrap), every other units value takes one more (4-bit wrap).
// ----------------------------------------------------------------------------
module rtc_bcd60_inc (
    input  wire [6:0] d_i,
    output wire [6:0] d_o,
    output wire       wrap_o
);

    wire [2:0] tens;
    wire [3:0] units;
    wire       is_last;
    wire       units_top;
    wire [2:0] tens_nxt;
    wire [3:0] units_nxt;

    assign tens      = d_i[6:4];
    assign units     = d_i[3:0];

    assign is_last   = (d_i == 7'h59);
    assign units_top = (units == 4'd9);

    assign tens_nxt  = units_top ? (tens + 3'd1) : tens;
    assign units_nxt = units_top ? 4'd0 : (units + 4'd1);

    assign d_o    = is_last ? 7'h00 : {tens_nxt, units_nxt};
    assign wrap_o = is_last;

endmodule

// ----------------------------------------------------------------------------
// rtc_hour_inc
// BCD hour step up, 24-hour format.  h_i = {tens[1:0], units[3:0]}.
// 23 goes to 00 and reports a wrap (a day carry).
// ----------------------------------------------------------------------------
module rtc_hour_inc (
    input  wire [5:0] h_i,
    output wire [5:0] h_o,
    output wire       wrap_o
);

    wire [1:0] tens;
    wire [3:0] units;
    wire       is_last;
    wire       units_top;
    wire [1:0] tens_nxt;
    wire [3:0] units_nxt;

    assign tens      = h_i[5:4];
    assign units     = h_i[3:0];

    assign is_last   = (h_i == 6'h23);
    assign units_top = (units == 4'd9);

    assign tens_nxt  = units_top ? (tens + 2'd1) : tens;
    assign units_nxt = units_top ? 4'd0 : (units + 4'd1);

    assign h_o    = is_last ? 6'h00 : {tens_nxt, units_nxt};
    assign wrap_o = is_last;

endmodule

// ----------------------------------------------------------------------------
// rtc_hour_dec
// BCD hour step down.  00 stays 00 (no borrow into the date).
// ----------------------------------------------------------------------------
module rtc_hour_dec (
    input  wire [5:0] h_i,
    output wire [5:0] h_o
);

    wire [1:0] tens;
    wire [3:0] units;
    wire       is_zero;
    wire       units_zero;
    wire [1:0] tens_nxt;
    wire [3:0] units_nxt;

    assign tens       = h_i[5:4];
    assign units      = h_i[3:0];

    assign is_zero    = (h_i == 6'h00);
    assign units_zero = (units == 4'd0);

    assign tens_nxt   = units_zero ? (tens - 2'd1) : tens;
    assign units_nxt  = units_zero ? 4'd9 : (units - 4'd1);

    assign h_o = is_zero ? 6'h00 : {tens_nxt, units_nxt};

endmodule

// ----------------------------------------------------------------------------
// rtc_date_inc
// One day forward.  date = {wd[2:0], year[7:0], month[4:0], day[5:0]}.
//   wd    : 1..7, 7 goes to 1
//   day   : {tens[1:0], units[3:0]}, last day of the month goes to 01
//   month : {tens, units[3:0]}, 12 goes to 01
//   year  : {tens[3:0], units[3:0]}, 99 goes to 00
// Leap year: year divisible by 4, decoded from the BCD digits as
//   units[0] == 0 and units[1] == tens[0].
// ----------------------------------------------------------------------------
module rtc_date_inc (
    input  wire [21:0] date_i,
    output wire [21:0] date_o
);

    wire [5:0] day;
    wire [4:0] mon;
    wire [7:0] year;
    wire [2:0] wd;

    assign day  = date_i[5:0];
    assign mon  = date_i[10:6];
    assign year = date_i[18:11];
    assign wd   = date_i[21:19];

    // ---- length of the current month ----
    wire       leap;
    reg  [5:0] last_day;

    assign leap = (~year[0]) & (year[1] == year[4]);

    always @(*) begin
        case (mon)
            5'h02:   last_day = leap ? 6'h29 : 6'h28;
            5'h04:   last_day = 6'h30;
            5'h06:   last_day = 6'h30;
            5'h09:   last_day = 6'h30;
            5'h11:   last_day = 6'h30;
            default: last_day = 6'h31;
        endcase
    end

    // ---- weekday ----
    wire [2:0] wd_nxt;

    assign wd_nxt = (wd == 3'd7) ? 3'd1 : (wd + 3'd1);

    // ---- day of month ----
    wire       day_last;
    wire       du_top;
    wire [1:0] dt_nxt;
    wire [3:0] du_nxt;
    wire [5:0] day_nxt;

    assign day_last = (day == last_day);
    assign du_top   = (day[3:0] == 4'd9);
    assign dt_nxt   = du_top ? (day[5:4] + 2'd1) : day[5:4];
    assign du_nxt   = du_top ? 4'd0 : (day[3:0] + 4'd1);
    assign day_nxt  = day_last ? 6'h01 : {dt_nxt, du_nxt};

    // ---- month ----
    wire       mon_last;
    wire       mu_top;
    wire       mt_nxt;
    wire [3:0] mu_nxt;
    wire [4:0] mon_step;
    wire [4:0] mon_nxt;

    assign mon_last = (mon == 5'h12);
    assign mu_top   = (mon[3:0] == 4'd9);
    assign mt_nxt   = mu_top ? (~mon[4]) : mon[4];
    assign mu_nxt   = mu_top ? 4'd0 : (mon[3:0] + 4'd1);
    assign mon_step = mon_last ? 5'h01 : {mt_nxt, mu_nxt};
    assign mon_nxt  = day_last ? mon_step : mon;

    // ---- year ----
    wire       year_en;
    wire       year_last;
    wire       yu_top;
    wire [3:0] yt_nxt;
    wire [3:0] yu_nxt;
    wire [7:0] year_step;
    wire [7:0] year_nxt;

    assign year_en   = day_last & mon_last;
    assign year_last = (year == 8'h99);
    assign yu_top    = (year[3:0] == 4'd9);
    assign yt_nxt    = yu_top ? (year[7:4] + 4'd1) : year[7:4];
    assign yu_nxt    = yu_top ? 4'd0 : (year[3:0] + 4'd1);
    assign year_step = year_last ? 8'h00 : {yt_nxt, yu_nxt};
    assign year_nxt  = year_en ? year_step : year;

    assign date_o = {wd_nxt, year_nxt, mon_nxt, day_nxt};

endmodule

// ----------------------------------------------------------------------------
// rtc_sec_step
// Advance {time, date} by one second when en_i = 1, else pass through.
// tod = {hour[5:0], min[6:0], sec[6:0]}.
// ----------------------------------------------------------------------------
module rtc_sec_step (
    input  wire        en_i,
    input  wire [19:0] tod_i,
    input  wire [21:0] date_i,
    output wire [19:0] tod_o,
    output wire [21:0] date_o
);

    wire [6:0]  sec;
    wire [6:0]  min;
    wire [5:0]  hr;

    assign sec = tod_i[6:0];
    assign min = tod_i[13:7];
    assign hr  = tod_i[19:14];

    wire [6:0]  sec_inc;
    wire        sec_wrap;
    wire [6:0]  min_inc;
    wire        min_wrap;
    wire [5:0]  hr_inc;
    wire        hr_wrap;
    wire [21:0] date_inc;

    rtc_bcd60_inc u_sec (
        .d_i    (sec),
        .d_o    (sec_inc),
        .wrap_o (sec_wrap)
    );

    rtc_bcd60_inc u_min (
        .d_i    (min),
        .d_o    (min_inc),
        .wrap_o (min_wrap)
    );

    rtc_hour_inc u_hr (
        .h_i    (hr),
        .h_o    (hr_inc),
        .wrap_o (hr_wrap)
    );

    rtc_date_inc u_date (
        .date_i (date_i),
        .date_o (date_inc)
    );

    // carry chain: seconds -> minutes -> hours -> date
    wire        min_en;
    wire        hr_en;
    wire        day_en;
    wire [6:0]  min_nxt;
    wire [5:0]  hr_nxt;

    assign min_en  = sec_wrap;
    assign hr_en   = sec_wrap & min_wrap;
    assign day_en  = hr_en & hr_wrap;

    assign min_nxt = min_en ? min_inc : min;
    assign hr_nxt  = hr_en  ? hr_inc  : hr;

    assign tod_o   = en_i ? {hr_nxt, min_nxt, sec_inc} : tod_i;
    assign date_o  = (en_i & day_en) ? date_inc : date_i;

endmodule

// ----------------------------------------------------------------------------
// rtc_hour_adj
// Hour command step.  add_i: one hour forward (23 wraps to 00 and the date
// moves one day forward).  sub_i: one hour back unless the hour is 00.
// The caller never asserts both.
// ----------------------------------------------------------------------------
module rtc_hour_adj (
    input  wire        add_i,
    input  wire        sub_i,
    input  wire [19:0] tod_i,
    input  wire [21:0] date_i,
    output wire [19:0] tod_o,
    output wire [21:0] date_o
);

    wire [5:0]  hr;
    wire [5:0]  hr_inc;
    wire        hr_wrap;
    wire [5:0]  hr_dec;
    wire [21:0] date_inc;
    wire [5:0]  hr_nxt;

    assign hr = tod_i[19:14];

    rtc_hour_inc u_inc (
        .h_i    (hr),
        .h_o    (hr_inc),
        .wrap_o (hr_wrap)
    );

    rtc_hour_dec u_dec (
        .h_i    (hr),
        .h_o    (hr_dec)
    );

    rtc_date_inc u_date (
        .date_i (date_i),
        .date_o (date_inc)
    );

    assign hr_nxt = add_i ? hr_inc :
                    sub_i ? hr_dec :
                            hr;

    assign tod_o  = {hr_nxt, tod_i[13:0]};
    assign date_o = (add_i & hr_wrap) ? date_inc : date_i;

endmodule

// ----------------------------------------------------------------------------
// rtc_keylock
// Write-protection state.  Three states: LOCKED, ARMED (first key seen,
// still protected) and OPEN (protected registers accept writes).
// ----------------------------------------------------------------------------
module rtc_keylock (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        key_wr_i,     // APB write to KEY completes on this edge
    input  wire [15:0] key_i,        // PWDATA[15:0]
    output wire        open_o,       // protected registers are writable
    output wire        armed_o       // first key accepted
);

    localparam [15:0] KEY_FIRST  = 16'h3C96;
    localparam [15:0] KEY_SECOND = 16'hB14D;

    localparam [1:0] ST_LOCKED = 2'd0;
    localparam [1:0] ST_ARMED  = 2'd1;
    localparam [1:0] ST_OPEN   = 2'd2;

    reg  [1:0] state;
    wire       is_first;
    wire       is_second;

    assign is_first  = (key_i == KEY_FIRST);
    assign is_second = (key_i == KEY_SECOND);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= ST_LOCKED;
        end else if (key_wr_i) begin
            case (state)
                ST_LOCKED: begin
                    if (is_first)
                        state <= ST_ARMED;
                    else
                        state <= ST_LOCKED;
                end
                ST_ARMED: begin
                    if (is_second)
                        state <= ST_OPEN;
                    else if (is_first)
                        state <= ST_ARMED;
                    else
                        state <= ST_LOCKED;
                end
                ST_OPEN: begin
                    if (is_first | is_second)
                        state <= ST_OPEN;
                    else
                        state <= ST_LOCKED;
                end
                default: begin
                    state <= ST_LOCKED;
                end
            endcase
        end
    end

    assign open_o  = (state == ST_OPEN);
    assign armed_o = (state == ST_ARMED);

endmodule

// ----------------------------------------------------------------------------
// rtc_timebase
// Tick divider and initialization-mode sequencer.
//
// tick_o is combinational: the coming PCLK edge is a tick when the divider
// counter equals TICKDIV.  The counter then returns to 0.  restart_i clears
// the counter on the edge (TICKDIV write, or the write that requests leaving
// initialization mode).
//
// The sequencer counts ticks while the request bit differs from INITF:
// two ticks to enter, four ticks to leave.  The count returns to 0 on any
// edge that finds request and flag equal.
// ----------------------------------------------------------------------------
module rtc_timebase (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [7:0] tdiv_i,        // TICKDIV
    input  wire       restart_i,     // clear the divider counter on this edge
    input  wire       init_req_i,    // CTRL.INIT
    output wire       tick_o,        // this edge is a tick
    output reg  [7:0] tdc_o,         // divider counter
    output reg        initf_o,       // initialization mode flag
    output wire       init_exit_o    // INITF clears on this edge
);

    reg  [1:0] iseq;
    wire       init_enter;

    // ---- tick divider ----
    assign tick_o = (tdc_o == tdiv_i);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tdc_o <= 8'd0;
        end else if (restart_i) begin
            tdc_o <= 8'd0;
        end else if (tick_o) begin
            tdc_o <= 8'd0;
        end else begin
            tdc_o <= tdc_o + 8'd1;
        end
    end

    // ---- initialization-mode sequencer ----
    assign init_enter  = init_req_i & (~initf_o) & tick_o & (iseq == 2'd1);
    assign init_exit_o = (~init_req_i) & initf_o & tick_o & (iseq == 2'd3);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            initf_o <= 1'b0;
            iseq    <= 2'd0;
        end else if (init_req_i == initf_o) begin
            iseq    <= 2'd0;
        end else if (tick_o) begin
            if (init_enter) begin
                initf_o <= 1'b1;
                iseq    <= 2'd0;
            end else if (init_exit_o) begin
                initf_o <= 1'b0;
                iseq    <= 2'd0;
            end else begin
                iseq    <= iseq + 2'd1;
            end
        end
    end

endmodule

// ----------------------------------------------------------------------------
// rtc_smoothcal
// Smooth calibration.
//
// cal_cnt_o advances on every tick and wraps at the active window length.
// On a tick, the counter value before the edge decides:
//   mask_o   : the tick's own pulse is removed (a mask point of an active
//              MSK bit)
//   insert_o : one extra pulse is delivered (PLUS active, async prescaler
//              value at least 3, counter low three bits zero)
//
// TRIM layout (12 bits): [1:0] WSEL, [2] PLUS, [11:3] MSK.
// stg_o is the value software wrote (TRIM readback); act_o is the value in
// use.  Outside initialization mode a write sets pend_o and the value moves
// to act_o on the third async prescaler output after the write.  A write
// while pending replaces the staged value and leaves the count alone.  In
// initialization mode the staged value is copied to act_o on every edge.
// ----------------------------------------------------------------------------
module rtc_smoothcal (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        tick_i,
    input  wire        initf_i,
    input  wire        ap_ge3_i,     // async prescaler value >= 3
    input  wire        apre_ev_i,    // async prescaler output on this edge
    input  wire        trim_wr_i,    // accepted TRIM write on this edge
    input  wire [11:0] trim_i,       // PWDATA[11:0]
    output reg  [11:0] stg_o,        // TRIM readback
    output reg  [11:0] act_o,        // active setting
    output reg         pend_o,       // update pending
    output reg  [11:0] cal_cnt_o,    // window counter
    output wire        mask_o,
    output wire        insert_o
);

    // ---- active fields ----
    wire [1:0]  act_wsel;
    wire        act_plus;
    wire [8:0]  act_msk;
    wire        win_2k;
    wire        win_1k;
    wire [11:0] win_mask;
    wire [8:0]  eff_msk;

    assign act_wsel = act_o[1:0];
    assign act_plus = act_o[2];
    assign act_msk  = act_o[11:3];

    assign win_2k   = (act_wsel == 2'd1);
    assign win_1k   = act_wsel[1];

    assign win_mask = win_1k ? 12'h3FF :
                      win_2k ? 12'h7FF :
                               12'hFFF;

    // MSK[0] is dropped in the 2,048 and 1,024 tick windows, MSK[1] in the
    // 1,024 tick window.
    assign eff_msk  = {act_msk[8:2],
                       act_msk[1] & (~win_1k),
                       act_msk[0] & (~win_1k) & (~win_2k)};

    // ---- window counter ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cal_cnt_o <= 12'd0;
        end else if (tick_i) begin
            cal_cnt_o <= (cal_cnt_o + 12'd1) & win_mask;
        end
    end

    // ---- mask points: MSK[k] masks where cnt[11-k:0] == 1 << (11-k) ----
    wire [8:0] mask_pt;

    assign mask_pt[0] = (cal_cnt_o[11:0] == 12'h800);
    assign mask_pt[1] = (cal_cnt_o[10:0] == 11'h400);
    assign mask_pt[2] = (cal_cnt_o[9:0]  == 10'h200);
    assign mask_pt[3] = (cal_cnt_o[8:0]  == 9'h100);
    assign mask_pt[4] = (cal_cnt_o[7:0]  == 8'h80);
    assign mask_pt[5] = (cal_cnt_o[6:0]  == 7'h40);
    assign mask_pt[6] = (cal_cnt_o[5:0]  == 6'h20);
    assign mask_pt[7] = (cal_cnt_o[4:0]  == 5'h10);
    assign mask_pt[8] = (cal_cnt_o[3:0]  == 4'h8);

    assign mask_o   = |(mask_pt & eff_msk);

    // ---- insert points: one in every 8 ticks ----
    assign insert_o = act_plus & ap_ge3_i & (cal_cnt_o[2:0] == 3'd0);

    // ---- staged value, active value, pending update ----
    reg  [1:0]  pend_cnt;
    wire [11:0] stg_nxt;

    assign stg_nxt = trim_wr_i ? trim_i : stg_o;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            stg_o    <= 12'd0;
            act_o    <= 12'd0;
            pend_o   <= 1'b0;
            pend_cnt <= 2'd0;
        end else begin
            stg_o <= stg_nxt;
            if (initf_i) begin
                // initialization mode: no pending state, value used at once
                act_o    <= stg_nxt;
                pend_o   <= 1'b0;
            end else if (pend_o) begin
                if (apre_ev_i) begin
                    if (pend_cnt == 2'd2) begin
                        act_o    <= stg_nxt;
                        pend_o   <= 1'b0;
                    end else begin
                        pend_cnt <= pend_cnt + 2'd1;
                    end
                end
            end else if (trim_wr_i) begin
                pend_o   <= 1'b1;
                pend_cnt <= 2'd0;
            end
        end
    end

endmodule

// ----------------------------------------------------------------------------
// rtc_prescaler
// Async prescaler, subsecond down counter and subsecond shift.
//
// Pulses delivered to the async prescaler on a tick (never in
// initialization mode):
//   mask = 0, insert = 0 : one
//   mask = 1, insert = 0 : none
//   mask = 0, insert = 1 : two, taken one after the other on the same edge
//   mask = 1, insert = 1 : one
// A pulse that finds the counter at 0 is an async prescaler output and
// reloads the counter; any other pulse decrements it.
//
// Each async prescaler output clocks the subsecond counter: 0 reloads from
// the sync prescaler value (a sync prescaler output, one second), any other
// value decrements.  A pending shift is applied on the first async prescaler
// output after its write: the fraction is added to the counter value that
// the normal count produces (16-bit wrap).
// ----------------------------------------------------------------------------
module rtc_prescaler (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        tick_i,
    input  wire        initf_i,
    input  wire        init_exit_i,  // INITF clears on this edge
    input  wire [6:0]  ap_i,         // async prescaler value
    input  wire [14:0] sp_i,         // sync prescaler value
    input  wire        mask_i,
    input  wire        insert_i,
    input  wire        adj_wr_i,     // unlocked ADJ write on this edge
    input  wire [15:0] adj_i,        // PWDATA[15:0] = {FRAC[14:0], ADDS}
    output reg  [6:0]  apc_o,        // async prescaler counter
    output reg  [15:0] ss_o,         // live subsecond counter
    output wire        apre_ev_o,    // async prescaler output on this edge
    output wire        spre_ev_o,    // sync prescaler output on this edge
    output wire        adds_ev_o,    // shift adds one second on this edge
    output reg         adj_pend_o,   // shift pending
    output reg  [15:0] adj_val_o,    // last accepted ADJ value
    output reg         apre_o,
    output reg         spre_o
);

    // ---- pulses delivered on this edge ----
    wire run;
    wire one_pulse;
    wire two_pulse;

    assign run       = tick_i & (~initf_i);
    assign one_pulse = run & (mask_i == insert_i);
    assign two_pulse = run & (~mask_i) & insert_i;

    // ---- async prescaler ----
    wire apc_zero;
    wire apc_one;

    assign apc_zero  = (apc_o == 7'd0);
    assign apc_one   = (apc_o == 7'd1);

    assign apre_ev_o = (one_pulse & apc_zero) |
                       (two_pulse & (apc_zero | apc_one));

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            apc_o <= 7'd7;
        end else if (init_exit_i) begin
            apc_o <= ap_i;
        end else if (one_pulse) begin
            if (apc_zero)
                apc_o <= ap_i;
            else
                apc_o <= apc_o - 7'd1;
        end else if (two_pulse) begin
            if (apc_zero)
                apc_o <= ap_i - 7'd1;       // output, reload, then one count
            else if (apc_one)
                apc_o <= ap_i;              // one count, then output and reload
            else
                apc_o <= apc_o - 7'd2;
        end
    end

    // ---- subsecond counter and shift ----
    wire        ss_zero;
    wire        adj_acc;
    wire        adj_apply;
    wire [15:0] ss_base;
    wire [15:0] ss_shifted;

    assign ss_zero    = (ss_o == 16'd0);
    assign spre_ev_o  = apre_ev_o & ss_zero;

    assign adj_acc    = adj_wr_i & (~initf_i) & (~adj_pend_o);
    assign adj_apply  = adj_pend_o & apre_ev_o;
    assign adds_ev_o  = adj_apply & adj_val_o[0];

    assign ss_base    = ss_zero ? {1'b0, sp_i} : (ss_o - 16'd1);
    assign ss_shifted = ss_base + {1'b0, adj_val_o[15:1]};

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ss_o <= 16'd15;
        end else if (init_exit_i) begin
            ss_o <= {1'b0, sp_i};
        end else if (apre_ev_o) begin
            if (adj_apply)
                ss_o <= ss_shifted;
            else
                ss_o <= ss_base;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            adj_pend_o <= 1'b0;
            adj_val_o  <= 16'd0;
        end else if (initf_i) begin
            adj_pend_o <= 1'b0;             // pending shift is dropped
        end else if (adj_acc) begin
            adj_pend_o <= 1'b1;
            adj_val_o  <= adj_i;
        end else if (adj_apply) begin
            adj_pend_o <= 1'b0;
        end
    end

    // ---- output pulses: the cycle after each prescaler output ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            apre_o <= 1'b0;
            spre_o <= 1'b0;
        end else begin
            apre_o <= apre_ev_o;
            spre_o <= spre_ev_o;
        end
    end

endmodule

// ----------------------------------------------------------------------------
// rtc_calendar
// Live time and date counters and the hour commands.
//
// On one edge the calendar can take, in this order: the second of a sync
// prescaler output, the extra second of a shift, and a pending hour command
// (hour commands are taken only on a sync prescaler output; when both are
// pending they cancel).  Time and date are written directly in
// initialization mode.
// ----------------------------------------------------------------------------
module rtc_calendar (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        initf_i,
    input  wire        tod_wr_i,     // accepted TIME write on this edge
    input  wire        date_wr_i,    // accepted DATE write on this edge
    input  wire [21:0] wdata_i,      // PWDATA[21:0]
    input  wire        spre_ev_i,    // sync prescaler output on this edge
    input  wire        adds_ev_i,    // shift adds one second on this edge
    input  wire        hinc_set_i,   // accepted add-one-hour command
    input  wire        hdec_set_i,   // accepted subtract-one-hour command
    output reg  [19:0] tod_o,        // {hour, min, sec}
    output reg  [21:0] date_o,       // {wd, year, month, day}
    output reg         hinc_p_o,     // add-one-hour pending
    output reg         hdec_p_o      // subtract-one-hour pending
);

    localparam [21:0] DATE_RESET = 22'h300041;   // weekday 6, 01 January 00

    wire        h_add;
    wire        h_sub;
    wire [19:0] tod_s1;
    wire [21:0] date_s1;
    wire [19:0] tod_s2;
    wire [21:0] date_s2;
    wire [19:0] tod_s3;
    wire [21:0] date_s3;

    assign h_add = spre_ev_i & hinc_p_o & (~hdec_p_o);
    assign h_sub = spre_ev_i & hdec_p_o & (~hinc_p_o);

    // step 1: the second of the sync prescaler output
    rtc_sec_step u_step_spre (
        .en_i   (spre_ev_i),
        .tod_i  (tod_o),
        .date_i (date_o),
        .tod_o  (tod_s1),
        .date_o (date_s1)
    );

    // step 2: the extra second of a shift
    rtc_sec_step u_step_adds (
        .en_i   (adds_ev_i),
        .tod_i  (tod_s1),
        .date_i (date_s1),
        .tod_o  (tod_s2),
        .date_o (date_s2)
    );

    // step 3: hour command
    rtc_hour_adj u_hour_adj (
        .add_i  (h_add),
        .sub_i  (h_sub),
        .tod_i  (tod_s2),
        .date_i (date_s2),
        .tod_o  (tod_s3),
        .date_o (date_s3)
    );

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tod_o  <= 20'd0;
            date_o <= DATE_RESET;
        end else begin
            if (tod_wr_i)
                tod_o <= wdata_i[19:0];
            else
                tod_o <= tod_s3;
            if (date_wr_i)
                date_o <= wdata_i;
            else
                date_o <= date_s3;
        end
    end

    // ---- pending hour commands ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            hinc_p_o <= 1'b0;
            hdec_p_o <= 1'b0;
        end else if (initf_i) begin
            hinc_p_o <= 1'b0;               // pending commands are dropped
            hdec_p_o <= 1'b0;
        end else begin
            if (hinc_set_i)
                hinc_p_o <= 1'b1;
            else if (spre_ev_i)
                hinc_p_o <= 1'b0;
            if (hdec_set_i)
                hdec_p_o <= 1'b1;
            else if (spre_ev_i)
                hdec_p_o <= 1'b0;
        end
    end

endmodule

// ----------------------------------------------------------------------------
// rtc_shadow
// Shadow copies of subseconds, time and date, the read locks and the
// synchronized flag.
//
// A copy is made on every second tick outside initialization mode (the
// phase bit is held at 0 in initialization mode).  A copy always updates
// the subsecond shadow; it updates the time shadow unless the time lock is
// set or a SUBSEC read completes on the same edge, and the date shadow
// unless the date lock is set or a SUBSEC or TIME read completes on the
// same edge.  A DATE read clears both locks for later copies.
// ----------------------------------------------------------------------------
module rtc_shadow (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        tick_i,
    input  wire        initf_i,
    input  wire        byp_i,        // shadow bypass
    input  wire        adj_pend_i,   // shift pending
    input  wire        rd_ss_i,      // SUBSEC read completes on this edge
    input  wire        rd_tod_i,     // TIME read completes on this edge
    input  wire        rd_date_i,    // DATE read completes on this edge
    input  wire        sync_clr_i,   // write 1 to the synchronized flag
    input  wire [15:0] ss_i,         // live subseconds
    input  wire [19:0] tod_i,        // live time
    input  wire [21:0] date_i,       // live date
    output reg  [15:0] sh_ss_o,
    output reg  [19:0] sh_tod_o,
    output reg  [21:0] sh_date_o,
    output reg         syncf_o,      // synchronized flag
    output reg         tlk_o,        // time shadow locked
    output reg         dlk_o,        // date shadow locked
    output reg         cph_o         // copy phase
);

    localparam [21:0] DATE_RESET = 22'h300041;

    wire copy_ev;
    wire hold_tod;
    wire hold_date;

    // ---- copy phase: a copy on every second tick ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cph_o <= 1'b0;
        end else if (initf_i) begin
            cph_o <= 1'b0;
        end else if (tick_i) begin
            cph_o <= ~cph_o;
        end
    end

    assign copy_ev = tick_i & (~initf_i) & cph_o;

    // ---- read locks ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tlk_o <= 1'b0;
            dlk_o <= 1'b0;
        end else if (rd_date_i) begin
            tlk_o <= 1'b0;
            dlk_o <= 1'b0;
        end else if (rd_ss_i) begin
            tlk_o <= 1'b1;
            dlk_o <= 1'b1;
        end else if (rd_tod_i) begin
            dlk_o <= 1'b1;
        end
    end

    assign hold_tod  = tlk_o | rd_ss_i;
    assign hold_date = dlk_o | rd_ss_i | rd_tod_i;

    // ---- shadow registers ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sh_ss_o   <= 16'd15;
            sh_tod_o  <= 20'd0;
            sh_date_o <= DATE_RESET;
        end else if (copy_ev) begin
            sh_ss_o <= ss_i;
            if (!hold_tod)
                sh_tod_o <= tod_i;
            if (!hold_date)
                sh_date_o <= date_i;
        end
    end

    // ---- synchronized flag ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            syncf_o <= 1'b0;
        end else if (initf_i | byp_i | adj_pend_i) begin
            syncf_o <= 1'b0;
        end else if (copy_ev) begin
            syncf_o <= 1'b1;
        end else if (sync_clr_i) begin
            syncf_o <= 1'b0;
        end
    end

endmodule

// ----------------------------------------------------------------------------
// rtc_alarm
// Alarm registers, write-allowed flag, comparator and alarm flag.
//
// ALMT layout (31 bits): [6:0] SEC, [13:7] MIN, [19:14] HR, [25:20] DAY,
//   [26] WDS, [27] XS, [28] XM, [29] XH, [30] XD.
// ALMS: SS[14:0] compare value and SSM[3:0], the number of low subsecond
//   bits compared (15 compares bits 14:0, bit 15 is never compared).
//
// The comparator is sampled in the cycle in which apre_o is 1 (spre_o when
// SSM = 0), on the live counters, while the alarm is enabled.
// ----------------------------------------------------------------------------
module rtc_alarm (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        tick_i,
    input  wire        initf_i,
    input  wire        alme_i,       // alarm enable
    input  wire        almt_wr_i,    // unlocked ALMT write on this edge
    input  wire        alms_wr_i,    // unlocked ALMS write on this edge
    input  wire [30:0] wdata_i,      // PWDATA[30:0]
    input  wire        apre_i,       // apre_o
    input  wire        spre_i,       // spre_o
    input  wire [15:0] ss_i,         // live subseconds
    input  wire [19:0] tod_i,        // live time
    input  wire [21:0] date_i,       // live date
    input  wire        flag_clr_i,   // write 1 to the alarm flag
    output reg  [30:0] almt_o,
    output reg  [14:0] alm_ss_o,
    output reg  [3:0]  alm_ssm_o,
    output reg         almwf_o,      // write-allowed flag
    output reg         almf_o,       // alarm flag
    output reg         alarm_o       // one-cycle pulse per match
);

    // ---- write-allowed flag: second tick with the alarm disabled ----
    reg aseq;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            almwf_o <= 1'b0;
            aseq    <= 1'b0;
        end else if (alme_i | initf_i) begin
            almwf_o <= 1'b0;
            aseq    <= 1'b0;
        end else if (tick_i & (~almwf_o)) begin
            if (aseq)
                almwf_o <= 1'b1;
            else
                aseq    <= 1'b1;
        end
    end

    // ---- alarm registers ----
    wire wr_ok;

    assign wr_ok = initf_i | ((~alme_i) & almwf_o);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            almt_o    <= 31'd0;
            alm_ss_o  <= 15'd0;
            alm_ssm_o <= 4'd0;
        end else begin
            if (almt_wr_i & wr_ok) begin
                almt_o <= wdata_i;
            end
            if (alms_wr_i & wr_ok) begin
                alm_ss_o  <= wdata_i[14:0];
                alm_ssm_o <= wdata_i[19:16];
            end
        end
    end

    // ---- field compare ----
    wire [6:0] a_sec;
    wire [6:0] a_min;
    wire [5:0] a_hr;
    wire [5:0] a_day;
    wire       a_wds;
    wire       a_xs;
    wire       a_xm;
    wire       a_xh;
    wire       a_xd;

    assign a_sec = almt_o[6:0];
    assign a_min = almt_o[13:7];
    assign a_hr  = almt_o[19:14];
    assign a_day = almt_o[25:20];
    assign a_wds = almt_o[26];
    assign a_xs  = almt_o[27];
    assign a_xm  = almt_o[28];
    assign a_xh  = almt_o[29];
    assign a_xd  = almt_o[30];

    wire sec_ok;
    wire min_ok;
    wire hr_ok;
    wire dom_eq;
    wire wd_eq;
    wire day_ok;

    assign sec_ok = a_xs | (tod_i[6:0]   == a_sec);
    assign min_ok = a_xm | (tod_i[13:7]  == a_min);
    assign hr_ok  = a_xh | (tod_i[19:14] == a_hr);
    assign dom_eq = (date_i[5:0]   == a_day);
    assign wd_eq  = (date_i[21:19] == a_day[2:0]);
    assign day_ok = a_xd | (a_wds ? wd_eq : dom_eq);

    // ---- subsecond compare under SSM ----
    reg  [14:0] ss_cmp_mask;
    wire        ss_ok;

    always @(*) begin
        case (alm_ssm_o)
            4'd0:    ss_cmp_mask = 15'h0000;
            4'd1:    ss_cmp_mask = 15'h0001;
            4'd2:    ss_cmp_mask = 15'h0003;
            4'd3:    ss_cmp_mask = 15'h0007;
            4'd4:    ss_cmp_mask = 15'h000F;
            4'd5:    ss_cmp_mask = 15'h001F;
            4'd6:    ss_cmp_mask = 15'h003F;
            4'd7:    ss_cmp_mask = 15'h007F;
            4'd8:    ss_cmp_mask = 15'h00FF;
            4'd9:    ss_cmp_mask = 15'h01FF;
            4'd10:   ss_cmp_mask = 15'h03FF;
            4'd11:   ss_cmp_mask = 15'h07FF;
            4'd12:   ss_cmp_mask = 15'h0FFF;
            4'd13:   ss_cmp_mask = 15'h1FFF;
            4'd14:   ss_cmp_mask = 15'h3FFF;
            default: ss_cmp_mask = 15'h7FFF;
        endcase
    end

    assign ss_ok = (((ss_i[14:0] ^ alm_ss_o) & ss_cmp_mask) == 15'd0);

    // ---- sample point and flag ----
    wire ssm_none;
    wire sample;
    wire hit;

    assign ssm_none = (alm_ssm_o == 4'd0);
    assign sample   = alme_i & (ssm_none ? spre_i : apre_i);
    assign hit      = sample & sec_ok & min_ok & hr_ok & day_ok & ss_ok;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            almf_o  <= 1'b0;
            alarm_o <= 1'b0;
        end else begin
            alarm_o <= hit;
            if (hit)
                almf_o <= 1'b1;             // set wins over clear
            else if (flag_clr_i)
                almf_o <= 1'b0;
        end
    end

endmodule

// ----------------------------------------------------------------------------
// rtc_wakeup
// 16-bit auto-reload wakeup timer.
//
// WKSEL: 0..3 = every 2, 4, 8, 16 ticks; 4 and 6 = each spre_o pulse;
//        5 and 7 = each spre_o pulse with 65,536 added to the reload.
// While the timer is disabled the tick divider is held at 0 and the counter
// follows the reload value.  The write-allowed flag follows the inverse of
// the enable bit two ticks later.
// ----------------------------------------------------------------------------
module rtc_wakeup (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        tick_i,
    input  wire        wken_i,       // timer enable
    input  wire        wkup_wr_i,    // unlocked WKUP write on this edge
    input  wire [18:0] wdata_i,      // PWDATA[18:0]
    input  wire        spre_i,       // spre_o
    input  wire        flag_clr_i,   // write 1 to the wakeup flag
    output reg  [15:0] wk_rl_o,      // reload value
    output reg  [2:0]  wk_sel_o,     // clock select
    output reg  [16:0] wkcnt_o,      // down counter
    output reg  [3:0]  wkdiv_o,      // tick divider
    output reg         wkwf_o,       // write-allowed flag
    output reg         wkf_o         // wakeup flag
);

    // ---- write-allowed flag ----
    reg wseq;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wkwf_o <= 1'b0;
            wseq   <= 1'b0;
        end else if (wkwf_o != wken_i) begin
            wseq   <= 1'b0;                 // flag already at its target
        end else if (tick_i) begin
            if (wseq) begin
                wkwf_o <= ~wken_i;
                wseq   <= 1'b0;
            end else begin
                wseq   <= 1'b1;
            end
        end
    end

    // ---- configuration ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wk_rl_o  <= 16'd0;
            wk_sel_o <= 3'd0;
        end else if (wkup_wr_i & (~wken_i) & wkwf_o) begin
            wk_rl_o  <= wdata_i[15:0];
            wk_sel_o <= wdata_i[18:16];
        end
    end

    // ---- wakeup clock ----
    reg  [3:0]  div_mask;
    wire        div_hit;
    wire        wkclk;
    wire [16:0] wk_load;
    wire        wk_zero;
    wire        expire;

    always @(*) begin
        case (wk_sel_o[1:0])
            2'd0:    div_mask = 4'b0001;
            2'd1:    div_mask = 4'b0011;
            2'd2:    div_mask = 4'b0111;
            default: div_mask = 4'b1111;
        endcase
    end

    assign div_hit = ((wkdiv_o & div_mask) == div_mask);
    assign wkclk   = wk_sel_o[2] ? spre_i : (tick_i & div_hit);

    assign wk_load = {wk_sel_o[2] & wk_sel_o[0], wk_rl_o};
    assign wk_zero = (wkcnt_o == 17'd0);
    assign expire  = wken_i & wkclk & wk_zero;

    // ---- divider and counter ----
    // the counter steps down modulo reload + 1
    wire [17:0] wk_mod;

    assign wk_mod = {1'b0, wk_load} + 18'd1;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wkdiv_o <= 4'd0;
            wkcnt_o <= 17'd0;
        end else if (!wken_i) begin
            wkdiv_o <= 4'd0;
            wkcnt_o <= wk_load;
        end else begin
            if (tick_i)
                wkdiv_o <= wkdiv_o + 4'd1;
            if (wkclk)
                wkcnt_o <= ({1'b0, wkcnt_o} + {1'b0, wk_load}) % wk_mod;
        end
    end

    // ---- wakeup flag ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wkf_o <= 1'b0;
        end else if (expire) begin
            wkf_o <= 1'b1;                  // set wins over clear
        end else if (flag_clr_i) begin
            wkf_o <= 1'b0;
        end
    end

endmodule

// ----------------------------------------------------------------------------
// gen_rtc : top level
//
// Register map (PADDR[11:2] selects the word, PADDR[1:0] and PADDR[31:12]
// are ignored):
//   0x00 CTRL     0x04 STAT     0x08 KEY      0x0C TICKDIV
//   0x10 PRESC    0x14 TIME     0x18 DATE     0x1C SUBSEC
//   0x20 TRIM     0x24 TRIMS    0x28 ALMT     0x2C ALMS
//   0x30 WKUP     0x34 WKCNT    0x38 ADJ      0x3C LIVE
// ----------------------------------------------------------------------------
module gen_rtc (
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    input  wire [31:0] PADDR,
    input  wire [31:0] PWDATA,
    output reg  [31:0] PRDATA,
    output wire        PREADY,
    output wire        IRQ,
    output wire        apre_o,
    output wire        spre_o,
    output wire        alarm_o,
    output wire        wkup_o
);

    // word index of each register
    localparam [9:0] W_CTRL    = 10'd0;
    localparam [9:0] W_STAT    = 10'd1;
    localparam [9:0] W_KEY     = 10'd2;
    localparam [9:0] W_TICKDIV = 10'd3;
    localparam [9:0] W_PRESC   = 10'd4;
    localparam [9:0] W_TIME    = 10'd5;
    localparam [9:0] W_DATE    = 10'd6;
    localparam [9:0] W_SUBSEC  = 10'd7;
    localparam [9:0] W_TRIM    = 10'd8;
    localparam [9:0] W_TRIMS   = 10'd9;
    localparam [9:0] W_ALMT    = 10'd10;
    localparam [9:0] W_ALMS    = 10'd11;
    localparam [9:0] W_WKUP    = 10'd12;
    localparam [9:0] W_WKCNT   = 10'd13;
    localparam [9:0] W_ADJ     = 10'd14;
    localparam [9:0] W_LIVE    = 10'd15;

    // ------------------------------------------------------------------
    // APB decode
    // ------------------------------------------------------------------
    wire [9:0] widx;
    wire       apb_wr;
    wire       apb_rd;

    assign widx   = PADDR[11:2];
    assign apb_wr = PSEL & PENABLE & PWRITE;
    assign apb_rd = PSEL & PENABLE & (~PWRITE);

    assign PREADY = 1'b1;

    wire sel_ctrl;
    wire sel_stat;
    wire sel_key;
    wire sel_tdiv;
    wire sel_presc;
    wire sel_time;
    wire sel_date;
    wire sel_subsec;
    wire sel_trim;
    wire sel_almt;
    wire sel_alms;
    wire sel_wkup;
    wire sel_adj;

    assign sel_ctrl   = (widx == W_CTRL);
    assign sel_stat   = (widx == W_STAT);
    assign sel_key    = (widx == W_KEY);
    assign sel_tdiv   = (widx == W_TICKDIV);
    assign sel_presc  = (widx == W_PRESC);
    assign sel_time   = (widx == W_TIME);
    assign sel_date   = (widx == W_DATE);
    assign sel_subsec = (widx == W_SUBSEC);
    assign sel_trim   = (widx == W_TRIM);
    assign sel_almt   = (widx == W_ALMT);
    assign sel_alms   = (widx == W_ALMS);
    assign sel_wkup   = (widx == W_WKUP);
    assign sel_adj    = (widx == W_ADJ);

    // ------------------------------------------------------------------
    // Internal signals
    // ------------------------------------------------------------------
    // write protection
    wire        lock_open;
    wire        lock_armed;

    // timebase
    wire        tick;
    wire [7:0]  tdc;
    wire        initf;
    wire        init_exit;

    // calibration
    wire [11:0] trim_stg;
    wire [11:0] trim_act;
    wire        trim_pend;
    wire [11:0] cal_cnt;
    wire        cal_mask;
    wire        cal_insert;

    // prescalers
    wire [6:0]  apc;
    wire [15:0] ss;
    wire        apre_ev;
    wire        spre_ev;
    wire        adds_ev;
    wire        adj_pend;
    wire [15:0] adj_val;

    // calendar
    wire [19:0] tod;
    wire [21:0] date;
    wire        hinc_p;
    wire        hdec_p;

    // shadows
    wire [15:0] sh_ss;
    wire [19:0] sh_tod;
    wire [21:0] sh_date;
    wire        syncf;
    wire        tlk;
    wire        dlk;
    wire        cph;

    // alarm
    wire [30:0] almt;
    wire [14:0] alm_ss;
    wire [3:0]  alm_ssm;
    wire        almwf;
    wire        almf;

    // wakeup
    wire [15:0] wk_rl;
    wire [2:0]  wk_sel;
    wire [16:0] wkcnt;
    wire [3:0]  wkdiv;
    wire        wkwf;
    wire        wkf;

    // ------------------------------------------------------------------
    // Write strobes
    // ------------------------------------------------------------------
    wire wr_prot;       // write to a protected register while unlocked
    wire ctrl_wr;
    wire stat_wr;
    wire key_wr;
    wire tdiv_wr;
    wire presc_wr;
    wire tod_wr;
    wire date_wr;
    wire trim_wr;
    wire almt_wr;
    wire alms_wr;
    wire wkup_wr;
    wire adj_wr;

    assign wr_prot  = apb_wr & lock_open;

    assign key_wr   = apb_wr  & sel_key;
    assign stat_wr  = apb_wr  & sel_stat;
    assign ctrl_wr  = wr_prot & sel_ctrl;
    assign tdiv_wr  = wr_prot & sel_tdiv  & initf;
    assign presc_wr = wr_prot & sel_presc & initf;
    assign tod_wr   = wr_prot & sel_time  & initf;
    assign date_wr  = wr_prot & sel_date  & initf;
    assign trim_wr  = wr_prot & sel_trim;
    assign almt_wr  = wr_prot & sel_almt;
    assign alms_wr  = wr_prot & sel_alms;
    assign wkup_wr  = wr_prot & sel_wkup;
    assign adj_wr   = wr_prot & sel_adj;

    // read strobes with side effects
    wire rd_ss;
    wire rd_tod;
    wire rd_date;

    assign rd_ss   = apb_rd & sel_subsec;
    assign rd_tod  = apb_rd & sel_time;
    assign rd_date = apb_rd & sel_date;

    // ------------------------------------------------------------------
    // CTRL
    //   [0] INIT  [1] BYP  [2] ALME  [3] WKEN  [4] ALMIE  [5] WKIE
    //   [8] HINC (command)  [9] HDEC (command)
    // ------------------------------------------------------------------
    reg  init_req;
    reg  byp;
    reg  alme;
    reg  wken;
    reg  almie;
    reg  wkie;

    wire hinc_set;
    wire hdec_set;
    wire exit_req;
    wire tdc_restart;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            init_req <= 1'b0;
            byp      <= 1'b0;
            alme     <= 1'b0;
            wken     <= 1'b0;
            almie    <= 1'b0;
            wkie     <= 1'b0;
        end else if (ctrl_wr) begin
            init_req <= PWDATA[0];
            byp      <= PWDATA[1];
            alme     <= PWDATA[2];
            // the timer can be switched on only while its write-allowed
            // flag is set; an enabled timer stays enabled
            wken     <= PWDATA[3] & (wken | wkwf);
            almie    <= PWDATA[4];
            wkie     <= PWDATA[5];
        end
    end

    assign hinc_set = ctrl_wr & PWDATA[8] & (~initf);
    assign hdec_set = ctrl_wr & PWDATA[9] & (~initf);

    // the write that requests leaving initialization mode restarts the
    // tick divider
    assign exit_req    = ctrl_wr & (~PWDATA[0]) & init_req & initf;
    assign tdc_restart = tdiv_wr | exit_req;

    // ------------------------------------------------------------------
    // TICKDIV and PRESC (written in initialization mode only)
    // ------------------------------------------------------------------
    reg  [7:0]  tdiv;
    reg  [6:0]  ap;
    reg  [14:0] sp;
    wire        ap_ge3;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            tdiv <= 8'd3;
        end else if (tdiv_wr) begin
            tdiv <= PWDATA[7:0];
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            ap <= 7'd7;
            sp <= 15'd15;
        end else if (presc_wr) begin
            ap <= PWDATA[6:0];
            sp <= PWDATA[22:8];
        end
    end

    assign ap_ge3 = (ap >= 7'd3);

    // ------------------------------------------------------------------
    // Blocks
    // ------------------------------------------------------------------
    rtc_keylock u_keylock (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .key_wr_i (key_wr),
        .key_i    (PWDATA[15:0]),
        .open_o   (lock_open),
        .armed_o  (lock_armed)
    );

    rtc_timebase u_timebase (
        .clk         (PCLK),
        .rst_n       (PRESETn),
        .tdiv_i      (tdiv),
        .restart_i   (tdc_restart),
        .init_req_i  (init_req),
        .tick_o      (tick),
        .tdc_o       (tdc),
        .initf_o     (initf),
        .init_exit_o (init_exit)
    );

    rtc_smoothcal u_smoothcal (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .tick_i    (tick),
        .initf_i   (initf),
        .ap_ge3_i  (ap_ge3),
        .apre_ev_i (apre_ev),
        .trim_wr_i (trim_wr),
        .trim_i    (PWDATA[11:0]),
        .stg_o     (trim_stg),
        .act_o     (trim_act),
        .pend_o    (trim_pend),
        .cal_cnt_o (cal_cnt),
        .mask_o    (cal_mask),
        .insert_o  (cal_insert)
    );

    rtc_prescaler u_prescaler (
        .clk         (PCLK),
        .rst_n       (PRESETn),
        .tick_i      (tick),
        .initf_i     (initf),
        .init_exit_i (init_exit),
        .ap_i        (ap),
        .sp_i        (sp),
        .mask_i      (cal_mask),
        .insert_i    (cal_insert),
        .adj_wr_i    (adj_wr),
        .adj_i       (PWDATA[15:0]),
        .apc_o       (apc),
        .ss_o        (ss),
        .apre_ev_o   (apre_ev),
        .spre_ev_o   (spre_ev),
        .adds_ev_o   (adds_ev),
        .adj_pend_o  (adj_pend),
        .adj_val_o   (adj_val),
        .apre_o      (apre_o),
        .spre_o      (spre_o)
    );

    rtc_calendar u_calendar (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .initf_i    (initf),
        .tod_wr_i   (tod_wr),
        .date_wr_i  (date_wr),
        .wdata_i    (PWDATA[21:0]),
        .spre_ev_i  (spre_ev),
        .adds_ev_i  (adds_ev),
        .hinc_set_i (hinc_set),
        .hdec_set_i (hdec_set),
        .tod_o      (tod),
        .date_o     (date),
        .hinc_p_o   (hinc_p),
        .hdec_p_o   (hdec_p)
    );

    rtc_shadow u_shadow (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .tick_i     (tick),
        .initf_i    (initf),
        .byp_i      (byp),
        .adj_pend_i (adj_pend),
        .rd_ss_i    (rd_ss),
        .rd_tod_i   (rd_tod),
        .rd_date_i  (rd_date),
        .sync_clr_i (stat_wr & PWDATA[2]),
        .ss_i       (ss),
        .tod_i      (tod),
        .date_i     (date),
        .sh_ss_o    (sh_ss),
        .sh_tod_o   (sh_tod),
        .sh_date_o  (sh_date),
        .syncf_o    (syncf),
        .tlk_o      (tlk),
        .dlk_o      (dlk),
        .cph_o      (cph)
    );

    rtc_alarm u_alarm (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .tick_i     (tick),
        .initf_i    (initf),
        .alme_i     (alme),
        .almt_wr_i  (almt_wr),
        .alms_wr_i  (alms_wr),
        .wdata_i    (PWDATA[30:0]),
        .apre_i     (apre_o),
        .spre_i     (spre_o),
        .ss_i       (ss),
        .tod_i      (tod),
        .date_i     (date),
        .flag_clr_i (stat_wr & PWDATA[0]),
        .almt_o     (almt),
        .alm_ss_o   (alm_ss),
        .alm_ssm_o  (alm_ssm),
        .almwf_o    (almwf),
        .almf_o     (almf),
        .alarm_o    (alarm_o)
    );

    rtc_wakeup u_wakeup (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .tick_i     (tick),
        .wken_i     (wken),
        .wkup_wr_i  (wkup_wr),
        .wdata_i    (PWDATA[18:0]),
        .spre_i     (spre_o),
        .flag_clr_i (stat_wr & PWDATA[1]),
        .wk_rl_o    (wk_rl),
        .wk_sel_o   (wk_sel),
        .wkcnt_o    (wkcnt),
        .wkdiv_o    (wkdiv),
        .wkwf_o     (wkwf),
        .wkf_o      (wkf)
    );

    // ------------------------------------------------------------------
    // Outputs
    // ------------------------------------------------------------------
    assign wkup_o = wkf;
    assign IRQ    = (almf & almie) | (wkf & wkie);

    // ------------------------------------------------------------------
    // Read data
    // ------------------------------------------------------------------
    wire [31:0] rd_ctrl;
    wire [31:0] rd_stat;
    wire [31:0] rd_tickdiv;
    wire [31:0] rd_presc;
    wire [31:0] rd_time;
    wire [31:0] rd_date_v;
    wire [31:0] rd_subsec;
    wire [31:0] rd_trim;
    wire [31:0] rd_trims;
    wire [31:0] rd_almt;
    wire [31:0] rd_alms;
    wire [31:0] rd_wkup;
    wire [31:0] rd_wkcnt;
    wire [31:0] rd_adj;
    wire [31:0] rd_live;

    assign rd_ctrl    = {26'd0, wkie, almie, wken, alme, byp, init_req};

    assign rd_stat    = {18'd0,
                         lock_armed,    // [13] KARM
                         lock_open,     // [12] UNLK
                         dlk,           // [11] DLK
                         tlk,           // [10] TLK
                         wkwf,          // [9]  WKWF
                         almwf,         // [8]  ALMWF
                         hdec_p,        // [7]  HDECP
                         hinc_p,        // [6]  HINCP
                         adj_pend,      // [5]  ADJPF
                         trim_pend,     // [4]  TRIMPF
                         initf,         // [3]  INITF
                         syncf,         // [2]  SYNCF
                         wkf,           // [1]  WKF
                         almf};         // [0]  ALMF

    assign rd_tickdiv = {24'd0, tdiv};
    assign rd_presc   = {9'd0, sp, 1'b0, ap};

    // calendar reads: shadow registers, or the live counters in bypass
    assign rd_time    = {12'd0, (byp ? tod  : sh_tod)};
    assign rd_date_v  = {10'd0, (byp ? date : sh_date)};
    assign rd_subsec  = {16'd0, (byp ? ss   : sh_ss)};

    assign rd_trim    = {20'd0, trim_stg};
    assign rd_trims   = {4'd0, cal_cnt, 4'd0, trim_act};
    assign rd_almt    = {1'b0, almt};
    assign rd_alms    = {12'd0, alm_ssm, 1'b0, alm_ss};
    assign rd_wkup    = {13'd0, wk_sel, wk_rl};
    assign rd_wkcnt   = {8'd0, wkdiv, 3'd0, wkcnt};
    assign rd_adj     = {16'd0, adj_val};
    assign rd_live    = {tdc, cph, apc, ss};

    always @(*) begin
        case (widx)
            W_CTRL:    PRDATA = rd_ctrl;
            W_STAT:    PRDATA = rd_stat;
            W_KEY:     PRDATA = 32'd0;
            W_TICKDIV: PRDATA = rd_tickdiv;
            W_PRESC:   PRDATA = rd_presc;
            W_TIME:    PRDATA = rd_time;
            W_DATE:    PRDATA = rd_date_v;
            W_SUBSEC:  PRDATA = rd_subsec;
            W_TRIM:    PRDATA = rd_trim;
            W_TRIMS:   PRDATA = rd_trims;
            W_ALMT:    PRDATA = rd_almt;
            W_ALMS:    PRDATA = rd_alms;
            W_WKUP:    PRDATA = rd_wkup;
            W_WKCNT:   PRDATA = rd_wkcnt;
            W_ADJ:     PRDATA = rd_adj;
            W_LIVE:    PRDATA = rd_live;
            default:   PRDATA = 32'd0;
        endcase
    end

endmodule
