//============================================================================
// gen_r6_opus.v
//
// gen_rtc: single-clock real-time clock with smooth digital calibration,
// BCD calendar, alarm, wakeup timer, shift and hour adjustment, and an APB3
// slave port.
//
// There is one clock (PCLK). The RTC timebase is an enable pulse ("tick")
// produced by an internal divider: one tick every TDIV + 1 PCLK cycles.
// Everything that belongs to the RTC clock domain of a real part advances on
// the PCLK edge that ends a tick cycle (the "tick edge").
//
// Modules in this file:
//   gen_rtc            top level: APB decode, configuration registers,
//                      initialization-mode control, flags, IRQ, pins
//   gen_rtc_keyguard   two-key write-protection sequencer
//   gen_rtc_timebase   tick divider, calibration window, async prescaler,
//                      subsecond counter, shift and restart delay
//   gen_rtc_calendar   BCD time and date counters and hour adjustment
//   gen_rtc_shadow     shadow copies, read locks, synchronized flag
//   gen_rtc_alarm      alarm comparator and alarm flag
//   gen_rtc_wakeup     auto-reload wakeup timer
//============================================================================


//----------------------------------------------------------------------------
// gen_rtc_keyguard
//   Write-protection sequencer. Every write to the GUARD register moves the
//   state machine:
//                  first key   second key   any other value
//     LOCKED       ARMED       LOCKED       LOCKED
//     ARMED        ARMED       OPEN         LOCKED
//     OPEN         OPEN        OPEN         LOCKED
//   Protected registers accept writes only in OPEN.
//----------------------------------------------------------------------------
module gen_rtc_keyguard (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       key_wr,
    input  wire [7:0] key_data,
    output reg  [1:0] state,
    output wire       unlocked
);
    localparam [7:0] KEY_FIRST  = 8'h96;
    localparam [7:0] KEY_SECOND = 8'h2B;

    localparam [1:0] ST_LOCKED = 2'd0;
    localparam [1:0] ST_ARMED  = 2'd1;
    localparam [1:0] ST_OPEN   = 2'd2;

    assign unlocked = (state == ST_OPEN);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= ST_LOCKED;
        end else if (key_wr) begin
            if ((key_data != KEY_FIRST) && (key_data != KEY_SECOND))
                state <= ST_LOCKED;
            else if (state == ST_OPEN)
                state <= ST_OPEN;
            else if (key_data == KEY_FIRST)
                state <= ST_ARMED;
            else if (state == ST_ARMED)
                state <= ST_OPEN;
            else
                state <= ST_LOCKED;
        end
    end
endmodule


//----------------------------------------------------------------------------
// gen_rtc_timebase
//   Tick divider, 12-bit calibration window counter, smooth calibration
//   (mask and insert), asynchronous prescaler, subsecond down counter
//   (synchronous prescaler), shift operation and the restart delay that
//   follows initialization mode.
//
//   A "counting tick" is a tick with INITF = 0 and the restart delay at 0.
//   Only counting ticks reach the asynchronous prescaler.
//----------------------------------------------------------------------------
module gen_rtc_timebase (
    input  wire        clk,
    input  wire        rst_n,
    // prescaler configuration (DIVIDE register)
    input  wire [7:0]  tdiv,
    input  wire [6:0]  adiv,
    input  wire [14:0] sdiv,
    input  wire        div_wr,        // accepted DIVIDE write on this edge
    // initialization mode
    input  wire        initf,         // INITF in this cycle
    input  wire        init_exit,     // INITF clears on this edge
    // calibration
    input  wire        cal_now,       // TRIM write in initialization mode
    input  wire        cal_pend_wr,   // TRIM write outside initialization mode
    input  wire        cal_plus_w,    // written values (already masked)
    input  wire [1:0]  cal_win_w,
    input  wire [8:0]  cal_mcnt_w,
    input  wire        trim_plus,     // stored TRIM register
    input  wire [1:0]  trim_win,
    input  wire [8:0]  trim_mcnt,
    // shift
    input  wire        shift_wr,      // accepted NUDGE write on this edge
    input  wire [14:0] shift_frac_w,
    input  wire        shift_add1s_w,
    // events (combinational, they take effect on this edge)
    output wire        tick,
    output wire        apre_ev,
    output wire        spre_ev,
    output wire        shift_ev,
    output wire        add1s_ev,
    output wire        shpf_n,
    // state
    output reg  [7:0]  tcnt,
    output reg  [6:0]  acnt,
    output reg  [11:0] wcnt,
    output reg  [2:0]  rdly,
    output reg  [15:0] ss,
    output reg         calpf,
    output reg  [1:0]  cpcnt,
    output reg         act_plus,
    output reg  [1:0]  act_win,
    output reg  [8:0]  act_mcnt,
    output reg         shpf,
    output reg         shc,
    output reg         apre_o,
    output reg         spre_o
);
    //------------------------------------------------------------------
    // Tick divider: tick in every cycle where the count equals TDIV.
    //------------------------------------------------------------------
    assign tick = (tcnt == tdiv);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            tcnt <= 8'd0;
        else if (div_wr || tick)
            tcnt <= 8'd0;
        else
            tcnt <= tcnt + 8'd1;
    end

    //------------------------------------------------------------------
    // Restart delay after initialization mode.
    //------------------------------------------------------------------
    wire cnt_tick = tick & ~initf & (rdly == 3'd0);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            rdly <= 3'd0;
        else if (init_exit)
            rdly <= 3'd4;
        else if (tick && (rdly != 3'd0))
            rdly <= rdly - 3'd1;
    end

    //------------------------------------------------------------------
    // Calibration window counter: advances on every tick, wraps at the
    // end of the active window.
    //------------------------------------------------------------------
    wire [11:0] wlast = (act_win == 2'd0) ? 12'd4095 :
                        (act_win == 2'd1) ? 12'd2047 : 12'd1023;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            wcnt <= 12'd0;
        else if (tick)
            wcnt <= (wcnt >= wlast) ? 12'd0 : (wcnt + 12'd1);
    end

    //------------------------------------------------------------------
    // Mask points: MCNT bit k masks the tick on which
    // wcnt[11-k:0] == 1 << (11-k).
    //------------------------------------------------------------------
    wire [8:0] mhit;
    assign mhit[0] = (wcnt[11:0] == 12'h800);
    assign mhit[1] = (wcnt[10:0] == 11'h400);
    assign mhit[2] = (wcnt[9:0]  == 10'h200);
    assign mhit[3] = (wcnt[8:0]  == 9'h100);
    assign mhit[4] = (wcnt[7:0]  == 8'h80);
    assign mhit[5] = (wcnt[6:0]  == 7'h40);
    assign mhit[6] = (wcnt[5:0]  == 6'h20);
    assign mhit[7] = (wcnt[4:0]  == 5'h10);
    assign mhit[8] = (wcnt[3:0]  == 4'h8);

    wire masked  = |(mhit & act_mcnt);
    // Insert points: every tick with wcnt[2:0] == 0, only with PLUS = 1
    // and ADIV >= 3.
    wire insert  = act_plus & (adiv >= 7'd3) & (wcnt[2:0] == 3'd0);

    // Pulses delivered to the async prescaler on a counting tick:
    //   masked, no insert  -> 0
    //   masked and insert  -> 1
    //   plain              -> 1
    //   insert, not masked -> 2
    wire one_pulse = ~(masked ^ insert);
    wire two_pulse = insert & ~masked;

    //------------------------------------------------------------------
    // Asynchronous prescaler: up counter 0..ADIV, one apre event per wrap.
    //------------------------------------------------------------------
    wire a_top  = (acnt >= adiv);
    wire a_near = (acnt == (adiv - 7'd1));

    assign apre_ev = cnt_tick & ((one_pulse & a_top) |
                                 (two_pulse & (a_top | a_near)));

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            acnt <= 7'd0;
        else if (init_exit)
            acnt <= 7'd0;
        else if (cnt_tick) begin
            if (one_pulse)
                acnt <= a_top ? 7'd0 : (acnt + 7'd1);
            else if (two_pulse)
                acnt <= a_top ? 7'd1 : (a_near ? 7'd0 : (acnt + 7'd2));
        end
    end

    //------------------------------------------------------------------
    // Shift request: applied on the 2nd tick edge after the write edge,
    // if that tick is a counting tick; otherwise discarded.
    //------------------------------------------------------------------
    reg [14:0] sh_frac;
    reg        sh_add1s;
    wire       shift_due = shpf & tick & shc;

    assign shift_ev = shift_due & cnt_tick;
    assign add1s_ev = shift_ev & sh_add1s;
    assign shpf_n   = shift_wr | (shpf & ~shift_due);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            shpf     <= 1'b0;
            shc      <= 1'b0;
            sh_frac  <= 15'd0;
            sh_add1s <= 1'b0;
        end else if (shift_wr) begin
            shpf     <= 1'b1;
            shc      <= 1'b0;
            sh_frac  <= shift_frac_w;
            sh_add1s <= shift_add1s_w;
        end else if (shpf && tick) begin
            if (shc) begin
                shpf <= 1'b0;
                shc  <= 1'b0;
            end else begin
                shc  <= 1'b1;
            end
        end
    end

    //------------------------------------------------------------------
    // Subsecond counter (synchronous prescaler). Counting step first,
    // then the shift amount is added (16-bit wrap).
    //------------------------------------------------------------------
    wire        ss_zero = (ss == 16'd0);
    wire [15:0] ss_cnt  = apre_ev ? (ss_zero ? {1'b0, sdiv} : (ss - 16'd1)) : ss;
    wire [15:0] ss_nxt  = shift_ev ? (ss_cnt + {1'b0, sh_frac}) : ss_cnt;

    assign spre_ev = apre_ev & ss_zero;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ss <= 16'd31;
        else if (init_exit)
            ss <= {1'b0, sdiv};
        else
            ss <= ss_nxt;
    end

    //------------------------------------------------------------------
    // Calibration setting: active copy, pending flag and the count of
    // apre events seen while pending.
    //------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            act_plus <= 1'b0;
            act_win  <= 2'd0;
            act_mcnt <= 9'd0;
            calpf    <= 1'b0;
            cpcnt    <= 2'd0;
        end else if (cal_now) begin
            act_plus <= cal_plus_w;
            act_win  <= cal_win_w;
            act_mcnt <= cal_mcnt_w;
            calpf    <= 1'b0;
            cpcnt    <= 2'd0;
        end else if (cal_pend_wr) begin
            calpf    <= 1'b1;
            cpcnt    <= 2'd0;
        end else if (calpf && apre_ev) begin
            if (cpcnt == 2'd2) begin
                act_plus <= trim_plus;
                act_win  <= trim_win;
                act_mcnt <= trim_mcnt;
                calpf    <= 1'b0;
                cpcnt    <= 2'd0;
            end else begin
                cpcnt    <= cpcnt + 2'd1;
            end
        end
    end

    //------------------------------------------------------------------
    // Prescaler output pins: one PCLK cycle after the event edge.
    //------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            apre_o <= 1'b0;
            spre_o <= 1'b0;
        end else begin
            apre_o <= apre_ev;
            spre_o <= spre_ev;
        end
    end
endmodule


//----------------------------------------------------------------------------
// gen_rtc_calendar
//   Live BCD time and date. Packed calendar vector (42 bits):
//     [6:0]   seconds     [13:7]  minutes     [19:14] hours
//     [25:20] day         [30:26] month       [38:31] year
//     [41:39] weekday
//   The date part alone (22 bits) is {weekday, year, month, day}.
//----------------------------------------------------------------------------
module gen_rtc_calendar (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        spre_ev,      // second advance from the prescaler
    input  wire        add1s_ev,     // extra second from a shift
    input  wire        initf_set,    // INITF sets on this edge
    input  wire        time_wr,      // TIME write in initialization mode
    input  wire        date_wr,      // DATE write in initialization mode
    input  wire [6:0]  w_sec,        // TIME write fields
    input  wire [6:0]  w_min,
    input  wire [5:0]  w_hour,
    input  wire [5:0]  w_day,        // DATE write fields
    input  wire [4:0]  w_mon,
    input  wire [7:0]  w_year,
    input  wire [2:0]  w_wday,
    input  wire        hadd_wr,      // add-one-hour command written
    input  wire        hsub_wr,      // subtract-one-hour command written
    output reg  [6:0]  sec,
    output reg  [6:0]  min,
    output reg  [5:0]  hour,
    output reg  [5:0]  day,
    output reg  [4:0]  mon,
    output reg  [7:0]  year,
    output reg  [2:0]  wday,
    output reg         hp_add,
    output reg         hp_sub
);
    //------------------------------------------------------------------
    // BCD helpers
    //------------------------------------------------------------------
    // Each digit counts modulo 10; the units digit carries into the tens
    // digit when it wraps.
    function [7:0] bcd_up;
        input [7:0] v;
        reg   [3:0] u;
        reg   [3:0] d;
        begin
            u = (v[3:0] + 4'd1) % 4'd10;
            d = (v[7:4] + (u == 4'd0)) % 4'd10;
            bcd_up = {d, u};
        end
    endfunction

    function [7:0] bcd_down;
        input [7:0] v;
        begin
            if (v[3:0] == 4'd0)
                bcd_down = {v[7:4] - 4'd1, 4'd9};
            else
                bcd_down = {v[7:4], v[3:0] - 4'd1};
        end
    endfunction

    // Leap year test on a BCD year: only the parity of the tens digit
    // (bit 4) and the units digit matter for divisibility by 4.
    function is_leap;
        input [4:0] y;
        begin
            if (y[4])
                is_leap = (y[3:0] == 4'd2) || (y[3:0] == 4'd6);
            else
                is_leap = (y[3:0] == 4'd0) || (y[3:0] == 4'd4) ||
                          (y[3:0] == 4'd8);
        end
    endfunction

    function [5:0] month_len;
        input [4:0] m;
        input [4:0] y;
        begin
            case (m)
                5'h01, 5'h03, 5'h05, 5'h07, 5'h08, 5'h10, 5'h12:
                    month_len = 6'h31;
                5'h04, 5'h06, 5'h09, 5'h11:
                    month_len = 6'h30;
                5'h02:
                    month_len = is_leap(y) ? 6'h29 : 6'h28;
                default:
                    month_len = 6'h31;
            endcase
        end
    endfunction

    // Advance the date part {weekday, year, month, day} by one day.
    function [21:0] step_day;
        input [21:0] d;
        reg [5:0] dd;
        reg [4:0] mm;
        reg [7:0] yy;
        reg [2:0] ww;
        reg [7:0] t;
        begin
            dd = d[5:0];
            mm = d[10:6];
            yy = d[18:11];
            ww = d[21:19];
            ww = (ww == 3'd7) ? 3'd1 : (ww + 3'd1);
            if (dd >= month_len(mm, yy[4:0])) begin
                dd = 6'h01;
                if (mm == 5'h12) begin
                    mm = 5'h01;
                    yy = (yy == 8'h99) ? 8'h00 : bcd_up(yy);
                end else begin
                    t  = bcd_up({3'd0, mm});
                    mm = t[4:0];
                end
            end else begin
                t  = bcd_up({2'd0, dd});
                dd = t[5:0];
            end
            step_day = {ww, yy, mm, dd};
        end
    endfunction

    // Advance the whole calendar by one second.
    function [41:0] step_second;
        input [41:0] c;
        reg [6:0]  s;
        reg [6:0]  m;
        reg [5:0]  h;
        reg [21:0] d;
        reg [7:0]  t;
        begin
            s = c[6:0];
            m = c[13:7];
            h = c[19:14];
            d = c[41:20];
            if (s == 7'h59) begin
                s = 7'h00;
                if (m == 7'h59) begin
                    m = 7'h00;
                    if (h == 6'h23) begin
                        h = 6'h00;
                        d = step_day(d);
                    end else begin
                        t = bcd_up({2'd0, h});
                        h = t[5:0];
                    end
                end else begin
                    t = bcd_up({1'b0, m});
                    m = t[6:0];
                end
            end else begin
                t = bcd_up({1'b0, s});
                s = t[6:0];
            end
            step_second = {d, h, m, s};
        end
    endfunction

    // Add one hour (23 wraps to 00 and advances the date).
    function [41:0] hour_up;
        input [41:0] c;
        reg [5:0]  h;
        reg [21:0] d;
        reg [7:0]  t;
        begin
            h = c[19:14];
            d = c[41:20];
            if (h == 6'h23) begin
                h = 6'h00;
                d = step_day(d);
            end else begin
                t = bcd_up({2'd0, h});
                h = t[5:0];
            end
            hour_up = {d, h, c[13:0]};
        end
    endfunction

    // Subtract one hour (no effect at hour 00).
    function [41:0] hour_down;
        input [41:0] c;
        reg [5:0] h;
        reg [7:0] t;
        begin
            h = c[19:14];
            if (h != 6'h00) begin
                t = bcd_down({2'd0, h});
                h = t[5:0];
            end
            hour_down = {c[41:20], h, c[13:0]};
        end
    endfunction

    //------------------------------------------------------------------
    // Write validation (initialization mode writes)
    //------------------------------------------------------------------
    wire [3:0] w_su = w_sec[3:0];
    wire [2:0] w_st = w_sec[6:4];
    wire [3:0] w_mu = w_min[3:0];
    wire [2:0] w_mt = w_min[6:4];
    wire [3:0] w_hu = w_hour[3:0];
    wire [1:0] w_ht = w_hour[5:4];

    wire sec_ok  = (w_st <= 3'd5) && (w_su <= 4'd9);
    wire min_ok  = (w_mt <= 3'd5) && (w_mu <= 4'd9);
    wire hour_ok = (w_hu <= 4'd9) &&
                   ((w_ht <= 2'd1) || ((w_ht == 2'd2) && (w_hu <= 4'd3)));
    wire time_ok = sec_ok && min_ok && hour_ok;

    wire [3:0] w_yu = w_year[3:0];
    wire [3:0] w_yt = w_year[7:4];
    wire [3:0] w_nu = w_mon[3:0];
    wire       w_nt = w_mon[4];
    wire [3:0] w_du = w_day[3:0];
    wire [1:0] w_dt = w_day[5:4];

    wire year_ok = (w_yt <= 4'd9) && (w_yu <= 4'd9);
    wire mon_ok  = w_nt ? (w_nu <= 4'd2) : ((w_nu != 4'd0) && (w_nu <= 4'd9));
    wire day_ok  = (w_du <= 4'd9) &&
                   (((w_dt == 2'd0) && (w_du != 4'd0)) ||
                    (w_dt == 2'd1) || (w_dt == 2'd2) ||
                    ((w_dt == 2'd3) && (w_du <= 4'd1)));
    wire wday_ok = (w_wday != 3'd0);
    wire date_ok = year_ok && mon_ok && day_ok && wday_ok;

    //------------------------------------------------------------------
    // Next calendar value: counting second, then the shift's extra
    // second, then a pending hour command (only with a counting second).
    //------------------------------------------------------------------
    wire [41:0] cal_cur = {wday, year, mon, day, hour, min, sec};
    wire [41:0] cal_a   = spre_ev  ? step_second(cal_cur) : cal_cur;
    wire [41:0] cal_b   = add1s_ev ? step_second(cal_a)   : cal_a;
    wire [41:0] cal_c   = (spre_ev && hp_add) ? hour_up(cal_b)   :
                          (spre_ev && hp_sub) ? hour_down(cal_b) : cal_b;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sec  <= 7'h00;
            min  <= 7'h00;
            hour <= 6'h00;
            day  <= 6'h01;
            mon  <= 5'h01;
            year <= 8'h00;
            wday <= 3'd6;
        end else begin
            if (time_wr && time_ok) begin
                sec  <= w_sec;
                min  <= w_min;
                hour <= w_hour;
            end else begin
                sec  <= cal_c[6:0];
                min  <= cal_c[13:7];
                hour <= cal_c[19:14];
            end
            if (date_wr && date_ok) begin
                day  <= w_day;
                mon  <= w_mon;
                year <= w_year;
                wday <= w_wday;
            end else begin
                day  <= cal_c[25:20];
                mon  <= cal_c[30:26];
                year <= cal_c[38:31];
                wday <= cal_c[41:39];
            end
        end
    end

    //------------------------------------------------------------------
    // Pending hour command
    //------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            hp_add <= 1'b0;
            hp_sub <= 1'b0;
        end else if (initf_set) begin
            hp_add <= 1'b0;
            hp_sub <= 1'b0;
        end else if (hadd_wr) begin
            hp_add <= 1'b1;
            hp_sub <= 1'b0;
        end else if (hsub_wr) begin
            hp_add <= 1'b0;
            hp_sub <= 1'b1;
        end else if (spre_ev) begin
            hp_add <= 1'b0;
            hp_sub <= 1'b0;
        end
    end
endmodule


//----------------------------------------------------------------------------
// gen_rtc_shadow
//   Shadow copies of the subsecond counter, time and date, taken on every
//   second tick, with read locks and the synchronized flag (SYNCF).
//----------------------------------------------------------------------------
module gen_rtc_shadow (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        tick,
    input  wire        initf,
    input  wire        shpf,
    input  wire        bypass,
    input  wire        rsf_hold,     // INITF, SHPF or BYPASS is 1 after this edge
    input  wire        rsf_clr,      // W1C of SYNCF on this edge
    input  wire        rd_ss,        // read transfer of SUBSEC
    input  wire        rd_time,      // read transfer of TIME
    input  wire        rd_date,      // read transfer of DATE
    input  wire [15:0] live_ss,
    input  wire [19:0] live_time,
    input  wire [21:0] live_date,
    output reg  [15:0] sh_ss,
    output reg  [19:0] sh_time,
    output reg  [21:0] sh_date,
    output reg         shph,
    output reg         tlock,
    output reg         dlock,
    output reg         rsf
);
    wire copy      = tick & shph & ~initf & ~shpf & ~bypass;
    wire lk_time   = rd_ss & ~bypass;
    wire lk_date   = (rd_ss | rd_time) & ~bypass;
    wire unlock    = rd_date & ~bypass;
    wire t_blk     = tlock | lk_time;
    wire d_blk     = dlock | lk_date;
    wire full_copy = copy & ~t_blk & ~d_blk;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            shph <= 1'b0;
        else if (tick)
            shph <= ~shph;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sh_ss   <= 16'd31;
            sh_time <= 20'd0;
            sh_date <= {3'd6, 8'h00, 5'h01, 6'h01};
        end else begin
            if (copy)
                sh_ss <= live_ss;
            if (copy && !t_blk)
                sh_time <= live_time;
            if (copy && !d_blk)
                sh_date <= live_date;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tlock <= 1'b0;
            dlock <= 1'b0;
        end else if (unlock) begin
            tlock <= 1'b0;
            dlock <= 1'b0;
        end else begin
            if (lk_time)
                tlock <= 1'b1;
            if (lk_date)
                dlock <= 1'b1;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            rsf <= 1'b0;
        else if (rsf_hold)
            rsf <= 1'b0;
        else if (full_copy)
            rsf <= 1'b1;
        else if (rsf_clr)
            rsf <= 1'b0;
    end
endmodule


//----------------------------------------------------------------------------
// gen_rtc_alarm
//   A check edge is an edge with an apre event or an applied shift. In the
//   cycle after a check edge the live values are compared; a match sets
//   the alarm flag on the following edge and pulses alarm_o.
//----------------------------------------------------------------------------
module gen_rtc_alarm (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        chk_ev,
    input  wire        sec_ev,
    input  wire        ale,
    input  wire        alf_clr,
    input  wire [14:0] ss,           // live SS[14:0]
    input  wire [6:0]  sec,
    input  wire [6:0]  min,
    input  wire [5:0]  hour,
    input  wire [5:0]  day,
    input  wire [2:0]  wday,
    input  wire [5:0]  a_hour,
    input  wire [6:0]  a_min,
    input  wire [6:0]  a_sec,
    input  wire        a_hmsk,
    input  wire        a_mmsk,
    input  wire        a_smsk,
    input  wire [5:0]  a_day,
    input  wire [2:0]  a_wday,
    input  wire        a_dsel,
    input  wire        a_dmsk,
    input  wire [14:0] a_sub,
    input  wire [3:0]  a_ssm,
    output reg         alf,
    output reg         alarm_o
);
    // chk_q: the previous edge was a check edge (this is the compare cycle)
    // sec_q: that check edge advanced the seconds
    reg         chk_q;
    reg         sec_q;
    // SSM = n compares SS[n-1:0]; SSM = 15 compares SS[14:0]. SS[15] is
    // never compared.
    wire [14:0] ss_bits = (15'd1 << a_ssm) - 15'd1;
    wire        ss_ok   = (a_ssm == 4'd0) ? sec_q :
                          (((ss ^ a_sub) & ss_bits) == 15'd0);
    wire        s_ok    = a_smsk | (sec  == a_sec);
    wire        m_ok    = a_mmsk | (min  == a_min);
    wire        h_ok    = a_hmsk | (hour == a_hour);
    wire        d_ok    = a_dmsk | (a_dsel ? (wday == a_wday) : (day == a_day));
    wire        hit     = chk_q & ale & ss_ok & s_ok & m_ok & h_ok & d_ok;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            chk_q   <= 1'b0;
            sec_q   <= 1'b0;
            alf     <= 1'b0;
            alarm_o <= 1'b0;
        end else begin
            chk_q   <= chk_ev;
            sec_q   <= sec_ev;
            alarm_o <= hit;
            if (hit)
                alf <= 1'b1;
            else if (alf_clr)
                alf <= 1'b0;
        end
    end
endmodule


//----------------------------------------------------------------------------
// gen_rtc_wakeup
//   17-bit auto-reload down counter clocked by tick/2, /4, /8, /16 or by
//   the second advance, with the write-allowed flag WKWF.
//----------------------------------------------------------------------------
module gen_rtc_wakeup (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        tick,
    input  wire        spre_ev,
    input  wire        wke,          // WKE in this cycle
    input  wire        wke_n,        // WKE after this edge
    input  wire [15:0] reload,
    input  wire [2:0]  sel,
    input  wire        wkf_clr,
    output reg  [16:0] cnt,
    output reg  [3:0]  wdiv,
    output reg  [1:0]  wkc,
    output reg         wkwf,
    output reg         wkf
);
    wire        en_edge  = ~wke & wke_n;
    wire        dis_edge = wke & ~wke_n;
    wire [16:0] rl       = {sel[2] & sel[1], reload};

    reg  [3:0]  dmask;
    always @(*) begin
        case (sel[1:0])
            2'd0:    dmask = 4'b0001;
            2'd1:    dmask = 4'b0011;
            2'd2:    dmask = 4'b0111;
            default: dmask = 4'b1111;
        endcase
    end

    wire wclk  = wke & (sel[2] ? spre_ev : (tick & ((wdiv & dmask) == dmask)));
    wire wfire = wclk & (cnt == 17'd0);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cnt  <= 17'h0FFFF;
            wdiv <= 4'd0;
        end else if (en_edge) begin
            cnt  <= rl;
            wdiv <= 4'd0;
        end else if (wke) begin
            if (tick)
                wdiv <= wdiv + 4'd1;
            if (wclk)
                cnt <= (cnt == 17'd0) ? rl : (cnt - 17'd1);
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            wkf <= 1'b0;
        else if (wfire)
            wkf <= 1'b1;
        else if (wkf_clr)
            wkf <= 1'b0;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wkc  <= 2'd2;
            wkwf <= 1'b1;
        end else if (dis_edge) begin
            wkc <= 2'd0;
            if (tick)
                wkwf <= 1'b0;
        end else if (tick) begin
            if (wke)
                wkwf <= 1'b0;
            else if (wkc != 2'd2) begin
                wkc <= wkc + 2'd1;
                if (wkc == 2'd1)
                    wkwf <= 1'b1;
            end
        end
    end
endmodule


//----------------------------------------------------------------------------
// gen_rtc (top)
//----------------------------------------------------------------------------
module gen_rtc (
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    input  wire [31:0] PADDR,
    input  wire [31:0] PWDATA,
    output wire [31:0] PRDATA,
    output wire        PREADY,
    output wire        IRQ,
    output wire        apre_o,
    output wire        spre_o,
    output wire        alarm_o,
    output wire        wkup_o
);
    //------------------------------------------------------------------
    // Register offsets (word index = PADDR[15:2])
    //------------------------------------------------------------------
    localparam [13:0] A_MODE    = 14'd0;    // 0x00
    localparam [13:0] A_FLAGS   = 14'd1;    // 0x04
    localparam [13:0] A_GUARD   = 14'd2;    // 0x08
    localparam [13:0] A_DIVIDE  = 14'd3;    // 0x0C
    localparam [13:0] A_TIME    = 14'd4;    // 0x10
    localparam [13:0] A_DATE    = 14'd5;    // 0x14
    localparam [13:0] A_SUBSEC  = 14'd6;    // 0x18
    localparam [13:0] A_TRIM    = 14'd7;    // 0x1C
    localparam [13:0] A_NUDGE   = 14'd8;    // 0x20
    localparam [13:0] A_ALMT    = 14'd9;    // 0x24
    localparam [13:0] A_ALMD    = 14'd10;   // 0x28
    localparam [13:0] A_ALMS    = 14'd11;   // 0x2C
    localparam [13:0] A_WKCFG   = 14'd12;   // 0x30
    localparam [13:0] A_WKCNT   = 14'd13;   // 0x34
    localparam [13:0] A_TBASE   = 14'd14;   // 0x38
    localparam [13:0] A_LIVE    = 14'd15;   // 0x3C
    localparam [13:0] A_TRIMACT = 14'd16;   // 0x40

    wire [13:0] widx = PADDR[15:2];
    wire        wr   = PSEL & PENABLE & PWRITE;
    wire        rd   = PSEL & PENABLE & ~PWRITE;

    //------------------------------------------------------------------
    // Forward declarations of state owned by submodules
    //------------------------------------------------------------------
    wire [1:0]  wps;
    wire        unlocked;
    wire        tick, apre_ev, spre_ev, shift_ev, add1s_ev, shpf_n;
    wire [7:0]  tcnt;
    wire [6:0]  acnt;
    wire [11:0] wcnt;
    wire [2:0]  rdly;
    wire [15:0] ss;
    wire        calpf;
    wire [1:0]  cpcnt;
    wire        act_plus;
    wire [1:0]  act_win;
    wire [8:0]  act_mcnt;
    wire        shpf, shc;
    wire [6:0]  c_sec, c_min;
    wire [5:0]  c_hour, c_day;
    wire [4:0]  c_mon;
    wire [7:0]  c_year;
    wire [2:0]  c_wday;
    wire        hp_add, hp_sub;
    wire [15:0] sh_ss;
    wire [19:0] sh_time;
    wire [21:0] sh_date;
    wire        shph, tlock, dlock, rsf;
    wire        alf;
    wire [16:0] wk_cnt;
    wire [3:0]  wdiv;
    wire [1:0]  wkc;
    wire        wkwf, wkf;

    //------------------------------------------------------------------
    // Write protection
    //------------------------------------------------------------------
    wire wr_guard = wr & (widx == A_GUARD);

    gen_rtc_keyguard u_guard (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .key_wr   (wr_guard),
        .key_data (PWDATA[7:0]),
        .state    (wps),
        .unlocked (unlocked)
    );

    //------------------------------------------------------------------
    // MODE register
    //------------------------------------------------------------------
    reg init_r, bypass_r, ale_r, alie_r, wke_r, wkie_r;

    wire wr_mode  = wr & (widx == A_MODE) & unlocked;
    wire init_n   = wr_mode ? PWDATA[0] : init_r;
    wire bypass_n = wr_mode ? PWDATA[1] : bypass_r;
    wire ale_n    = wr_mode ? PWDATA[4] : ale_r;
    wire wke_n    = wr_mode ? (PWDATA[8] & (wke_r | wkwf)) : wke_r;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            init_r   <= 1'b0;
            bypass_r <= 1'b0;
            ale_r    <= 1'b0;
            alie_r   <= 1'b0;
            wke_r    <= 1'b0;
            wkie_r   <= 1'b0;
        end else if (wr_mode) begin
            init_r   <= init_n;
            bypass_r <= bypass_n;
            ale_r    <= ale_n;
            alie_r   <= PWDATA[5];
            wke_r    <= wke_n;
            wkie_r   <= PWDATA[9];
        end
    end

    //------------------------------------------------------------------
    // Initialization mode: INITF sets on the 2nd tick edge after INIT
    // became 1; clears on the edge of the write that clears INIT.
    //------------------------------------------------------------------
    reg  initf, isc;
    wire init_seen = tick & init_r & ~initf;
    wire initf_set = init_seen & isc & init_n;
    wire init_exit = initf & ~init_n;
    wire initf_n   = init_n & (initf | initf_set);

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            initf <= 1'b0;
            isc   <= 1'b0;
        end else if (!init_n) begin
            initf <= 1'b0;
            isc   <= 1'b0;
        end else if (init_seen) begin
            if (isc) begin
                initf <= 1'b1;
                isc   <= 1'b0;
            end else begin
                isc   <= 1'b1;
            end
        end
    end

    //------------------------------------------------------------------
    // Alarm write-allowed flag: 0 while ALE or INITF is 1; sets on the
    // 2nd tick edge after both are 0.
    //------------------------------------------------------------------
    reg  [1:0] alc;
    wire       alwf = (alc == 2'd2);

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            alc <= 2'd2;
        else if (ale_n || initf_n)
            alc <= 2'd0;
        else if (tick && !ale_r && !initf && (alc != 2'd2))
            alc <= alc + 2'd1;
    end

    //------------------------------------------------------------------
    // DIVIDE register (initialization mode only)
    //------------------------------------------------------------------
    reg [7:0]  tdiv;
    reg [6:0]  adiv;
    reg [14:0] sdiv;

    wire wr_div = wr & (widx == A_DIVIDE) & unlocked & initf;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            tdiv <= 8'd1;
            adiv <= 7'd7;
            sdiv <= 15'd31;
        end else if (wr_div) begin
            tdiv <= PWDATA[7:0];
            adiv <= PWDATA[14:8];
            sdiv <= PWDATA[30:16];
        end
    end

    //------------------------------------------------------------------
    // TRIM register (calibration). MCNT bits ignored by the written
    // window select are stored as 0.
    //------------------------------------------------------------------
    reg       trim_plus;
    reg [1:0] trim_win;
    reg [8:0] trim_mcnt;

    wire [1:0] tw_win  = PWDATA[5:4];
    wire [8:0] tw_mcnt = {PWDATA[24:18],
                          PWDATA[17] & ~tw_win[1],
                          PWDATA[16] & (tw_win == 2'd0)};
    wire wr_trim  = wr & (widx == A_TRIM) & unlocked & (initf | ~calpf);
    wire cal_now  = wr_trim & initf;
    wire cal_pend = wr_trim & ~initf;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            trim_plus <= 1'b0;
            trim_win  <= 2'd0;
            trim_mcnt <= 9'd0;
        end else if (wr_trim) begin
            trim_plus <= PWDATA[0];
            trim_win  <= tw_win;
            trim_mcnt <= tw_mcnt;
        end
    end

    //------------------------------------------------------------------
    // NUDGE (shift) write
    //------------------------------------------------------------------
    wire wr_nudge = wr & (widx == A_NUDGE) & unlocked & ~initf & ~shpf;

    //------------------------------------------------------------------
    // Timebase
    //------------------------------------------------------------------
    gen_rtc_timebase u_tb (
        .clk           (PCLK),
        .rst_n         (PRESETn),
        .tdiv          (tdiv),
        .adiv          (adiv),
        .sdiv          (sdiv),
        .div_wr        (wr_div),
        .initf         (initf),
        .init_exit     (init_exit),
        .cal_now       (cal_now),
        .cal_pend_wr   (cal_pend),
        .cal_plus_w    (PWDATA[0]),
        .cal_win_w     (tw_win),
        .cal_mcnt_w    (tw_mcnt),
        .trim_plus     (trim_plus),
        .trim_win      (trim_win),
        .trim_mcnt     (trim_mcnt),
        .shift_wr      (wr_nudge),
        .shift_frac_w  (PWDATA[30:16]),
        .shift_add1s_w (PWDATA[0]),
        .tick          (tick),
        .apre_ev       (apre_ev),
        .spre_ev       (spre_ev),
        .shift_ev      (shift_ev),
        .add1s_ev      (add1s_ev),
        .shpf_n        (shpf_n),
        .tcnt          (tcnt),
        .acnt          (acnt),
        .wcnt          (wcnt),
        .rdly          (rdly),
        .ss            (ss),
        .calpf         (calpf),
        .cpcnt         (cpcnt),
        .act_plus      (act_plus),
        .act_win       (act_win),
        .act_mcnt      (act_mcnt),
        .shpf          (shpf),
        .shc           (shc),
        .apre_o        (apre_o),
        .spre_o        (spre_o)
    );

    //------------------------------------------------------------------
    // Calendar
    //------------------------------------------------------------------
    wire wr_time = wr & (widx == A_TIME) & unlocked & initf;
    wire wr_date = wr & (widx == A_DATE) & unlocked & initf;
    wire hadd_wr = wr_mode & ~initf & PWDATA[12] & ~PWDATA[13];
    wire hsub_wr = wr_mode & ~initf & PWDATA[13] & ~PWDATA[12];

    gen_rtc_calendar u_cal (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .spre_ev   (spre_ev),
        .add1s_ev  (add1s_ev),
        .initf_set (initf_set),
        .time_wr   (wr_time),
        .date_wr   (wr_date),
        .w_sec     (PWDATA[22:16]),
        .w_min     (PWDATA[14:8]),
        .w_hour    (PWDATA[5:0]),
        .w_day     (PWDATA[21:16]),
        .w_mon     (PWDATA[12:8]),
        .w_year    (PWDATA[7:0]),
        .w_wday    (PWDATA[26:24]),
        .hadd_wr   (hadd_wr),
        .hsub_wr   (hsub_wr),
        .sec       (c_sec),
        .min       (c_min),
        .hour      (c_hour),
        .day       (c_day),
        .mon       (c_mon),
        .year      (c_year),
        .wday      (c_wday),
        .hp_add    (hp_add),
        .hp_sub    (hp_sub)
    );

    wire [19:0] live_time = {c_hour, c_min, c_sec};
    wire [21:0] live_date = {c_wday, c_year, c_mon, c_day};

    //------------------------------------------------------------------
    // Shadow registers
    //------------------------------------------------------------------
    wire wr_flags = wr & (widx == A_FLAGS);
    wire rd_ss    = rd & (widx == A_SUBSEC);
    wire rd_time  = rd & (widx == A_TIME);
    wire rd_date  = rd & (widx == A_DATE);

    gen_rtc_shadow u_shadow (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .tick      (tick),
        .initf     (initf),
        .shpf      (shpf),
        .bypass    (bypass_r),
        .rsf_hold  (initf_n | shpf_n | bypass_n),
        .rsf_clr   (wr_flags & PWDATA[1]),
        .rd_ss     (rd_ss),
        .rd_time   (rd_time),
        .rd_date   (rd_date),
        .live_ss   (ss),
        .live_time (live_time),
        .live_date (live_date),
        .sh_ss     (sh_ss),
        .sh_time   (sh_time),
        .sh_date   (sh_date),
        .shph      (shph),
        .tlock     (tlock),
        .dlock     (dlock),
        .rsf       (rsf)
    );

    //------------------------------------------------------------------
    // Alarm registers (writable with ALE = 0 and ALWF = 1, or INITF = 1)
    //------------------------------------------------------------------
    reg [5:0]  al_hour;
    reg [6:0]  al_min, al_sec;
    reg        al_hmsk, al_mmsk, al_smsk;
    reg [5:0]  al_day;
    reg [2:0]  al_wday;
    reg        al_dsel, al_dmsk;
    reg [14:0] al_sub;
    reg [3:0]  al_ssm;

    wire alm_ok  = unlocked & ((~ale_r & alwf) | initf);
    wire wr_almt = wr & (widx == A_ALMT) & alm_ok;
    wire wr_almd = wr & (widx == A_ALMD) & alm_ok;
    wire wr_alms = wr & (widx == A_ALMS) & alm_ok;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            al_hour <= 6'd0;
            al_min  <= 7'd0;
            al_sec  <= 7'd0;
            al_hmsk <= 1'b0;
            al_mmsk <= 1'b0;
            al_smsk <= 1'b0;
            al_day  <= 6'd0;
            al_wday <= 3'd0;
            al_dsel <= 1'b0;
            al_dmsk <= 1'b0;
            al_sub  <= 15'd0;
            al_ssm  <= 4'd0;
        end else begin
            if (wr_almt) begin
                al_hour <= PWDATA[5:0];
                al_min  <= PWDATA[14:8];
                al_sec  <= PWDATA[22:16];
                al_hmsk <= PWDATA[24];
                al_mmsk <= PWDATA[25];
                al_smsk <= PWDATA[26];
            end
            if (wr_almd) begin
                al_day  <= PWDATA[5:0];
                al_wday <= PWDATA[10:8];
                al_dsel <= PWDATA[12];
                al_dmsk <= PWDATA[13];
            end
            if (wr_alms) begin
                al_sub  <= PWDATA[14:0];
                al_ssm  <= PWDATA[19:16];
            end
        end
    end

    gen_rtc_alarm u_alarm (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .chk_ev  (apre_ev | shift_ev),
        .sec_ev  (spre_ev | add1s_ev),
        .ale     (ale_r),
        .alf_clr (wr_flags & PWDATA[6]),
        .ss      (ss[14:0]),
        .sec     (c_sec),
        .min     (c_min),
        .hour    (c_hour),
        .day     (c_day),
        .wday    (c_wday),
        .a_hour  (al_hour),
        .a_min   (al_min),
        .a_sec   (al_sec),
        .a_hmsk  (al_hmsk),
        .a_mmsk  (al_mmsk),
        .a_smsk  (al_smsk),
        .a_day   (al_day),
        .a_wday  (al_wday),
        .a_dsel  (al_dsel),
        .a_dmsk  (al_dmsk),
        .a_sub   (al_sub),
        .a_ssm   (al_ssm),
        .alf     (alf),
        .alarm_o (alarm_o)
    );

    //------------------------------------------------------------------
    // Wakeup timer configuration (writable with WKE = 0 and WKWF = 1)
    //------------------------------------------------------------------
    reg [15:0] wk_rl;
    reg [2:0]  wk_sel;

    wire wr_wkcfg = wr & (widx == A_WKCFG) & unlocked & ~wke_r & wkwf;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            wk_rl  <= 16'hFFFF;
            wk_sel <= 3'd0;
        end else if (wr_wkcfg) begin
            wk_rl  <= PWDATA[31:16];
            wk_sel <= PWDATA[6:4];
        end
    end

    gen_rtc_wakeup u_wake (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .tick    (tick),
        .spre_ev (spre_ev),
        .wke     (wke_r),
        .wke_n   (wke_n),
        .reload  (wk_rl),
        .sel     (wk_sel),
        .wkf_clr (wr_flags & PWDATA[7]),
        .cnt     (wk_cnt),
        .wdiv    (wdiv),
        .wkc     (wkc),
        .wkwf    (wkwf),
        .wkf     (wkf)
    );

    //------------------------------------------------------------------
    // Outputs
    //------------------------------------------------------------------
    assign PREADY = 1'b1;
    assign IRQ    = (alf & alie_r) | (wkf & wkie_r);
    assign wkup_o = wkf;

    //------------------------------------------------------------------
    // Read data
    //------------------------------------------------------------------
    wire [19:0] rd_tval = bypass_r ? live_time : sh_time;
    wire [21:0] rd_dval = bypass_r ? live_date : sh_date;
    wire [15:0] rd_sval = bypass_r ? ss        : sh_ss;

    reg [31:0] rdata;
    always @(*) begin
        rdata = 32'd0;
        case (widx)
            A_MODE:
                rdata = {22'd0, wkie_r, wke_r, 2'd0, alie_r, ale_r,
                         2'd0, bypass_r, init_r};
            A_FLAGS:
                rdata = {18'd0, dlock, tlock, wps, hp_sub, hp_add,
                         wkf, alf, wkwf, alwf, calpf, shpf, rsf, initf};
            A_DIVIDE:
                rdata = {1'b0, sdiv, 1'b0, adiv, tdiv};
            A_TIME:
                rdata = {9'd0, rd_tval[6:0], 1'b0, rd_tval[13:7],
                         2'd0, rd_tval[19:14]};
            A_DATE:
                rdata = {5'd0, rd_dval[21:19], 2'd0, rd_dval[5:0],
                         3'd0, rd_dval[10:6], rd_dval[18:11]};
            A_SUBSEC:
                rdata = {16'd0, rd_sval};
            A_TRIM:
                rdata = {7'd0, trim_mcnt, 10'd0, trim_win, 3'd0, trim_plus};
            A_ALMT:
                rdata = {5'd0, al_smsk, al_mmsk, al_hmsk, 1'b0, al_sec,
                         1'b0, al_min, 2'd0, al_hour};
            A_ALMD:
                rdata = {18'd0, al_dmsk, al_dsel, 1'b0, al_wday,
                         2'd0, al_day};
            A_ALMS:
                rdata = {12'd0, al_ssm, 1'b0, al_sub};
            A_WKCFG:
                rdata = {wk_rl, 9'd0, wk_sel, 4'd0};
            A_WKCNT:
                rdata = {15'd0, wk_cnt};
            A_TBASE:
                rdata = {1'b0, rdly, wcnt, 1'b0, acnt, tcnt};
            A_LIVE:
                rdata = {3'd0, isc, wdiv, wkc, alc, shc, shph, cpcnt, ss};
            A_TRIMACT:
                rdata = {7'd0, act_mcnt, 10'd0, act_win, 3'd0, act_plus};
            default:
                rdata = 32'd0;
        endcase
    end

    assign PRDATA = (PSEL & ~PWRITE) ? rdata : 32'd0;

    // Address bits that are not decoded and the one data bit that no
    // register uses (lint only).
    wire unused_bits = &{1'b0, PADDR[31:16], PADDR[1:0], PWDATA[15]};
endmodule
