//==============================================================================
// gen_r15_fable.v
//
// gen_timer - 32-bit general-purpose timer with an APB3 slave interface.
//
//   * 16-bit prescaler with a software-accessible prescale counter
//   * 32-bit counter: up, down and triangle (up/down) counting
//   * buffered prescale, period and compare values, loaded at update events
//   * repeat counter: one update event every REP + 1 wraps
//   * one-shot operation, start and restart triggers from a capture input
//   * four channels, each either a compare / PWM output or an input capture
//   * capture inputs: two-stage synchroniser, programmable sample filter,
//     edge select, capture divider
//   * sticky status flags (write 1 to clear) and a registered IRQ output
//
// Module list
//   gt_flag       sticky status flag (hardware set, software clear)
//   gt_insync     capture pin synchronisers and filter sample divider
//   gt_filter     capture input sample filter
//   gt_prescaler  prescaler and count tick generation
//   gt_counter    counter, direction, period, repeat counter, update events
//   gt_channel    one capture / compare channel
//   gen_timer     top level: APB decode, control registers, flags, IRQ
//
// Coding rules used throughout
//   * one clock (PCLK), asynchronous active-low reset on every register
//   * every decision on a clock edge uses the register values present before
//     that edge; all clocked assignments are nonblocking
//==============================================================================


//------------------------------------------------------------------------------
// gt_flag
//
// One sticky status bit.  A hardware event sets it, a software access clears
// it, and the hardware event wins when both arrive on the same clock edge so
// that no event is ever lost.
//------------------------------------------------------------------------------
module gt_flag (
    input  wire clk,
    input  wire rst_n,
    input  wire set,        // hardware event on this edge
    input  wire clr,        // software clear on this edge
    output wire q
);

    reg flag_r;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            flag_r <= 1'b0;
        end else if (set) begin
            flag_r <= 1'b1;
        end else if (clr) begin
            flag_r <= 1'b0;
        end
    end

    assign q = flag_r;

endmodule


//------------------------------------------------------------------------------
// gt_insync
//
// Two-stage synchronisers for the four capture pins and the free-running
// divider that provides the sample strobes of the input filters.  The divider
// is common to all channels and never stops, so the sample strobes of every
// channel are phase aligned to the release of reset.
//------------------------------------------------------------------------------
module gt_insync (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [3:0] cap_i,      // asynchronous capture pins
    output wire [3:0] syn_q,      // synchronised pin levels
    output wire       smp2,       // sample strobe, one edge in 2
    output wire       smp4,       // sample strobe, one edge in 4
    output wire       smp8        // sample strobe, one edge in 8
);

    reg [3:0] meta_r;             // first synchroniser stage
    reg [3:0] syn_r;              // second synchroniser stage
    reg [2:0] sdiv_r;             // sample divider

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            meta_r <= 4'b0000;
            syn_r  <= 4'b0000;
        end else begin
            meta_r <= cap_i;
            syn_r  <= meta_r;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sdiv_r <= 3'd0;
        end else begin
            sdiv_r <= sdiv_r + 3'd1;
        end
    end

    assign syn_q = syn_r;
    assign smp2  = sdiv_r[0];
    assign smp4  = sdiv_r[1] & sdiv_r[0];
    assign smp8  = sdiv_r[2] & sdiv_r[1] & sdiv_r[0];

endmodule


//------------------------------------------------------------------------------
// gt_filter
//
// Capture input filter.  The filtered level changes only after the input has
// been seen at the opposite level on a programmable number of consecutive
// sample strobes.  The filter setting selects both the sample period and the
// number of samples.
//------------------------------------------------------------------------------
module gt_filter (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       din,        // synchronised input level
    input  wire [3:0] filt,       // filter setting
    input  wire       smp2,       // sample strobe, one edge in 2
    input  wire       smp4,       // sample strobe, one edge in 4
    input  wire       smp8,       // sample strobe, one edge in 8
    output wire       flt_q       // filtered level
);

    reg [1:0] psel;               // sample period: 0 = 1, 1 = 2, 2 = 4, 3 = 8
    reg [2:0] need;               // consecutive samples required, minus one

    always @(*) begin
        case (filt)
            4'd0:    begin psel = 2'd0; need = 3'd0; end
            4'd1:    begin psel = 2'd0; need = 3'd1; end
            4'd2:    begin psel = 2'd0; need = 3'd2; end
            4'd3:    begin psel = 2'd0; need = 3'd3; end
            4'd4:    begin psel = 2'd0; need = 3'd5; end
            4'd5:    begin psel = 2'd0; need = 3'd7; end
            4'd6:    begin psel = 2'd1; need = 3'd1; end
            4'd7:    begin psel = 2'd1; need = 3'd2; end
            4'd8:    begin psel = 2'd1; need = 3'd3; end
            4'd9:    begin psel = 2'd1; need = 3'd5; end
            4'd10:   begin psel = 2'd2; need = 3'd1; end
            4'd11:   begin psel = 2'd2; need = 3'd2; end
            4'd12:   begin psel = 2'd2; need = 3'd4; end
            4'd13:   begin psel = 2'd3; need = 3'd1; end
            4'd14:   begin psel = 2'd3; need = 3'd3; end
            default: begin psel = 2'd3; need = 3'd7; end
        endcase
    end

    reg smp;                      // sample strobe for the selected period

    always @(*) begin
        case (psel)
            2'd0:    smp = 1'b1;
            2'd1:    smp = smp2;
            2'd2:    smp = smp4;
            default: smp = smp8;
        endcase
    end

    reg       flt_r;              // filtered level
    reg [2:0] fcnt_r;             // consecutive samples that differ from flt_r

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            flt_r  <= 1'b0;
            fcnt_r <= 3'd0;
        end else if (smp) begin
            if (din == flt_r) begin
                fcnt_r <= 3'd0;
            end else if (fcnt_r >= need) begin
                flt_r  <= din;
                fcnt_r <= 3'd0;
            end else begin
                fcnt_r <= fcnt_r + 3'd1;
            end
        end
    end

    assign flt_q = flt_r;

endmodule


//------------------------------------------------------------------------------
// gt_prescaler
//
// 16-bit prescaler.  The prescale counter runs while the timer is enabled and
// produces a count tick when it equals the active prescale value.  The active
// value is a buffered copy of the PRESC register, loaded at update events.
// Software can read and write the prescale counter itself.
//------------------------------------------------------------------------------
module gt_prescaler (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        run,         // timer enabled
    input  wire        upd_event,   // update event on this edge
    input  wire        forced_upd,  // forced update on this edge
    input  wire        presc_we,    // write strobe, PRESC
    input  wire        pscnt_we,    // write strobe, PSCNT
    input  wire [15:0] wdata,
    output wire [15:0] presc_q,     // PRESC register (buffer)
    output wire [15:0] pscnt_q,     // prescale counter
    output wire        tick         // count tick on this edge
);

    reg [15:0] presc_pre_r;         // PRESC as written by software
    reg [15:0] presc_act_r;         // active prescale value
    reg [15:0] pscnt_r;             // prescale counter

    assign tick = run & (pscnt_r == presc_act_r);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            presc_pre_r <= 16'h0000;
        end else if (presc_we) begin
            presc_pre_r <= wdata;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            presc_act_r <= 16'h0000;
        end else if (upd_event) begin
            presc_act_r <= presc_pre_r;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pscnt_r <= 16'h0000;
        end else if (pscnt_we) begin
            pscnt_r <= wdata;
        end else if (forced_upd) begin
            pscnt_r <= 16'h0000;
        end else if (run) begin
            if (tick) begin
                pscnt_r <= 16'h0000;
            end else begin
                pscnt_r <= pscnt_r + 16'h0001;
            end
        end
    end

    assign presc_q = presc_pre_r;
    assign pscnt_q = pscnt_r;

endmodule


//------------------------------------------------------------------------------
// gt_counter
//
// 32-bit counter with its direction bit, the buffered period, the repeat
// counter and the generation of wraps and update events.
//
//   up mode        0, 1, ... P, 0, 1, ...            wrap when leaving P
//   down mode      P, P-1, ... 0, P, ...             wrap when leaving 0
//   triangle mode  0, 1, ... P, P, P-1, ... 0, 0, 1  wrap at each turnaround,
//                                                    the counter holds for
//                                                    the turnaround tick
//
// The direction bit is 0 in up mode and 1 in down mode at all times, so it
// gives the direction of the next step in every mode.
//------------------------------------------------------------------------------
module gt_counter (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        tick,        // count tick on this edge
    input  wire        forced_upd,  // forced update on this edge
    input  wire [1:0]  cmode,       // count mode before this edge
    input  wire [1:0]  cmode_nxt,   // count mode after this edge
    input  wire        pbuf,        // period buffering enabled
    input  wire        period_we,   // write strobe, PERIOD
    input  wire        count_we,    // write strobe, COUNT
    input  wire        repeat_we,   // write strobe, REPEAT
    input  wire [31:0] wdata,
    output wire [31:0] period_q,    // PERIOD register (buffer)
    output wire [31:0] count_q,     // counter
    output wire [7:0]  repeat_q,    // REPEAT register
    output wire [7:0]  rcnt_q,      // repeat counter
    output wire        dir_q,       // direction: 0 = up, 1 = down
    output wire        chk_q,       // a count tick occurred on the last edge
    output wire        wrap,        // wrap on this edge
    output wire        wrap_upd,    // wrap that is also an update event
    output wire        upd_event    // update event on this edge
);

    localparam [1:0] CM_DOWN = 2'b01;
    localparam [1:0] CM_TRI  = 2'b10;

    reg [31:0] period_pre_r;        // PERIOD as written by software
    reg [31:0] period_act_r;        // active period
    reg [31:0] count_r;             // counter
    reg [7:0]  repeat_r;            // REPEAT register
    reg [7:0]  rcnt_r;              // repeat counter
    reg        dir_r;               // direction
    reg        chk_r;               // tick on the previous edge

    wire mode_down = (cmode == CM_DOWN);
    wire mode_tri  = (cmode == CM_TRI);

    //--------------------------------------------------------------------------
    // Wrap and update event
    //--------------------------------------------------------------------------
    wire at_top   = (count_r >= period_act_r);
    wire at_zero  = (count_r == 32'd0);
    wire at_limit = dir_r ? at_zero : at_top;

    assign wrap      = tick & at_limit;
    assign wrap_upd  = wrap & (rcnt_r == 8'd0);
    assign upd_event = forced_upd | wrap_upd;

    //--------------------------------------------------------------------------
    // Period: buffer and active value
    //--------------------------------------------------------------------------
    wire [31:0] period_nxt = (~pbuf | upd_event) ? period_pre_r : period_act_r;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            period_pre_r <= 32'hFFFF_FFFF;
        end else if (period_we) begin
            period_pre_r <= wdata;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            period_act_r <= 32'hFFFF_FFFF;
        end else begin
            period_act_r <= period_nxt;
        end
    end

    //--------------------------------------------------------------------------
    // Repeat register and repeat counter
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            repeat_r <= 8'h00;
        end else if (repeat_we) begin
            repeat_r <= wdata[7:0];
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rcnt_r <= 8'h00;
        end else if (upd_event) begin
            rcnt_r <= repeat_r;
        end else if (wrap) begin
            rcnt_r <= rcnt_r - 8'd1;
        end
    end

    //--------------------------------------------------------------------------
    // Counter
    //--------------------------------------------------------------------------
    reg [31:0] count_nxt;

    always @(*) begin
        count_nxt = count_r;
        if (count_we) begin
            count_nxt = wdata;
        end else if (forced_upd) begin
            count_nxt = mode_down ? period_nxt : 32'd0;
        end else if (tick) begin
            if (!at_limit) begin
                count_nxt = dir_r ? (count_r - 32'd1) : (count_r + 32'd1);
            end else if (!mode_tri) begin
                count_nxt = dir_r ? period_nxt : 32'd0;
            end
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            count_r <= 32'd0;
        end else begin
            count_r <= count_nxt;
        end
    end

    //--------------------------------------------------------------------------
    // Direction
    //--------------------------------------------------------------------------
    reg dir_ev;

    always @(*) begin
        dir_ev = dir_r;
        if (mode_tri) begin
            if (forced_upd) begin
                dir_ev = 1'b0;
            end else if (wrap) begin
                dir_ev = ~dir_r;
            end
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            dir_r <= 1'b0;
        end else if (cmode_nxt == CM_DOWN) begin
            dir_r <= 1'b1;
        end else if (cmode_nxt == CM_TRI) begin
            dir_r <= dir_ev;
        end else begin
            dir_r <= 1'b0;
        end
    end

    //--------------------------------------------------------------------------
    // Compare check strobe: the edge after every count tick
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            chk_r <= 1'b0;
        end else begin
            chk_r <= tick;
        end
    end

    assign period_q = period_pre_r;
    assign count_q  = count_r;
    assign repeat_q = repeat_r;
    assign rcnt_q   = rcnt_r;
    assign dir_q    = dir_r;
    assign chk_q    = chk_r;

endmodule


//------------------------------------------------------------------------------
// gt_channel
//
// One capture / compare channel.
//
//   compare mode : the channel value register is the compare buffer; the
//                  active compare value follows it directly or at update
//                  events; compare matches drive the channel level and flag.
//   capture mode : a selected edge of the filtered input copies the counter
//                  into the channel value register and sets the flag; a
//                  capture while the flag is still set raises the overcapture
//                  flag.
//
// The input path (source select, filter, edge detector) runs in both modes
// because its events can also be used as the timer trigger.
//------------------------------------------------------------------------------
module gt_channel (
    input  wire        clk,
    input  wire        rst_n,
    // register access
    input  wire        cfg_we,      // write strobe, CHCFG
    input  wire        val_we,      // write strobe, CHVAL
    input  wire        val_re,      // read strobe, CHVAL
    input  wire        chf_w1c,     // write-1-to-clear strobe, channel flag
    input  wire        ovc_w1c,     // write-1-to-clear strobe, overcapture
    input  wire [31:0] wdata,
    // time base
    input  wire [31:0] count,       // counter
    input  wire        dir,         // direction
    input  wire        chk,         // a count tick occurred on the last edge
    input  wire        upd_event,   // update event on this edge
    // input path
    input  wire        syn_own,     // synchronised level of the own pin
    input  wire        syn_pair,    // synchronised level of the paired pin
    input  wire        smp2,
    input  wire        smp4,
    input  wire        smp8,
    // status and outputs
    output wire [17:0] cfg_q,       // CHCFG read value
    output wire [31:0] val_q,       // CHVAL read value
    output wire        chf_q,       // channel flag
    output wire        ovc_q,       // overcapture flag
    output wire        flt_q,       // filtered input level
    output wire        lvl_q,       // channel level
    output wire        in_event,    // input event on this edge
    output wire        pwm          // output pin
);

    //--------------------------------------------------------------------------
    // Configuration register
    //--------------------------------------------------------------------------
    reg        capt_r;              // [0]     1 = capture mode
    reg [2:0]  omode_r;             // [3:1]   output mode
    reg        cbuf_r;              // [4]     compare buffering enabled
    reg        pol_r;               // [5]     output polarity
    reg        oe_r;                // [6]     output enable
    reg [1:0]  msel_r;              // [8:7]   match direction select
    reg [1:0]  esel_r;              // [10:9]  input edge select
    reg        isrc_r;              // [11]    input source select
    reg [3:0]  filt_r;              // [15:12] input filter setting
    reg [1:0]  cdiv_r;              // [17:16] capture divider

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            capt_r  <= 1'b0;
            omode_r <= 3'd0;
            cbuf_r  <= 1'b0;
            pol_r   <= 1'b0;
            oe_r    <= 1'b0;
            msel_r  <= 2'd0;
            esel_r  <= 2'd0;
            isrc_r  <= 1'b0;
            filt_r  <= 4'd0;
            cdiv_r  <= 2'd0;
        end else if (cfg_we) begin
            capt_r  <= wdata[0];
            omode_r <= wdata[3:1];
            cbuf_r  <= wdata[4];
            pol_r   <= wdata[5];
            oe_r    <= wdata[6];
            msel_r  <= wdata[8:7];
            esel_r  <= wdata[10:9];
            isrc_r  <= wdata[11];
            filt_r  <= wdata[15:12];
            cdiv_r  <= wdata[17:16];
        end
    end

    assign cfg_q = {cdiv_r, filt_r, isrc_r, esel_r, msel_r,
                    oe_r, pol_r, cbuf_r, omode_r, capt_r};

    //--------------------------------------------------------------------------
    // Input path: source select, filter, edge detector
    //--------------------------------------------------------------------------
    wire din = isrc_r ? syn_pair : syn_own;
    wire flt;

    gt_filter u_filter (
        .clk   (clk),
        .rst_n (rst_n),
        .din   (din),
        .filt  (filt_r),
        .smp2  (smp2),
        .smp4  (smp4),
        .smp8  (smp8),
        .flt_q (flt)
    );

    reg flt_d_r;                    // filtered level one cycle ago

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            flt_d_r <= 1'b0;
        end else begin
            flt_d_r <= flt;
        end
    end

    wire rise = flt & ~flt_d_r;
    wire fall = ~flt & flt_d_r;

    reg  ev;                        // selected edge seen on this edge

    always @(*) begin
        case (esel_r)
            2'd0:    ev = rise;
            2'd1:    ev = fall;
            2'd2:    ev = rise | fall;
            default: ev = 1'b0;
        endcase
    end

    assign in_event = ev;
    assign flt_q    = flt;

    //--------------------------------------------------------------------------
    // Capture divider: capture on every 1st, 2nd, 4th or 8th input event
    //--------------------------------------------------------------------------
    reg [2:0] ecnt_lim;

    always @(*) begin
        case (cdiv_r)
            2'd0:    ecnt_lim = 3'd0;
            2'd1:    ecnt_lim = 3'd1;
            2'd2:    ecnt_lim = 3'd3;
            default: ecnt_lim = 3'd7;
        endcase
    end

    reg  [2:0] ecnt_r;              // input events since the last capture
    wire       ecnt_last = (ecnt_r >= ecnt_lim);
    wire       capture   = capt_r & ev & ecnt_last;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ecnt_r <= 3'd0;
        end else if (!capt_r) begin
            ecnt_r <= 3'd0;
        end else if (ev) begin
            if (ecnt_last) begin
                ecnt_r <= 3'd0;
            end else begin
                ecnt_r <= ecnt_r + 3'd1;
            end
        end
    end

    //--------------------------------------------------------------------------
    // Channel value register and active compare value
    //--------------------------------------------------------------------------
    reg [31:0] val_r;               // compare buffer or captured value
    reg [31:0] cmp_act_r;           // active compare value

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            val_r <= 32'd0;
        end else if (capture) begin
            val_r <= count;
        end else if (val_we & ~capt_r) begin
            val_r <= wdata;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cmp_act_r <= 32'd0;
        end else if (~cbuf_r | upd_event) begin
            cmp_act_r <= val_r;
        end
    end

    assign val_q = val_r;

    //--------------------------------------------------------------------------
    // Compare match and direction qualification
    //--------------------------------------------------------------------------
    wire match = chk & ~capt_r & (count == cmp_act_r);

    reg  dir_ok;

    always @(*) begin
        case (msel_r)
            2'd1:    dir_ok = ~dir;
            2'd2:    dir_ok = dir;
            default: dir_ok = 1'b1;
        endcase
    end

    wire qual = match & dir_ok;

    //--------------------------------------------------------------------------
    // Channel level
    //--------------------------------------------------------------------------
    reg lvl_r;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            lvl_r <= 1'b0;
        end else if (capt_r) begin
            lvl_r <= 1'b0;
        end else begin
            case (omode_r)
                3'd0: begin
                  // TODO: missing logic
                end
                3'd1:    lvl_r <= lvl_r | qual;
                3'd2:    lvl_r <= lvl_r & ~qual;
                3'd3:    lvl_r <= lvl_r ^ qual;
                3'd4:    lvl_r <= 1'b0;
                3'd5:    lvl_r <= 1'b1;
                3'd6:    lvl_r <= (count < cmp_act_r);
                default: lvl_r <= qual;
            endcase
        end
    end

    assign lvl_q = lvl_r;
    assign pwm   = oe_r & (lvl_r ^ pol_r);

    //--------------------------------------------------------------------------
    // Flags
    //--------------------------------------------------------------------------
    wire chf;
    wire chf_clr = chf_w1c | (val_re & capt_r);

    gt_flag u_chf (
        .clk   (clk),
        .rst_n (rst_n),
        .set   (capture | qual),
        .clr   (chf_clr),
        .q     (chf)
    );

    gt_flag u_ovc (
        .clk   (clk),
        .rst_n (rst_n),
        .set   (capture & chf & ~chf_clr),
        .clr   (ovc_w1c),
        .q     (ovc_q)
    );

    assign chf_q = chf;

endmodule


//------------------------------------------------------------------------------
// gen_timer
//
// Top level: APB3 slave, control registers, trigger selection, time-base
// flags, interrupt output, and the instances of the time base and of the four
// channels.
//
// Register offsets (PADDR[11:2] is decoded)
//   0x000 CTRL      0x004 PRESC     0x008 PSCNT     0x00C PERIOD
//   0x010 COUNT     0x014 REPEAT    0x018 EVGEN     0x01C STATUS
//   0x020 IRQEN     0x024 IRQPEND   0x028 STATE
//   0x040 CHCFG0    0x044 CHVAL0    0x050 CHCFG1    0x054 CHVAL1
//   0x060 CHCFG2    0x064 CHVAL2    0x070 CHCFG3    0x074 CHVAL3
//------------------------------------------------------------------------------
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
    output wire        IRQ,
    input  wire [3:0]  cap_i,
    output wire [3:0]  pwm_o
);

    //--------------------------------------------------------------------------
    // APB access decode
    //--------------------------------------------------------------------------
    localparam [9:0] W_CTRL    = 10'h000;
    localparam [9:0] W_PRESC   = 10'h001;
    localparam [9:0] W_PSCNT   = 10'h002;
    localparam [9:0] W_PERIOD  = 10'h003;
    localparam [9:0] W_COUNT   = 10'h004;
    localparam [9:0] W_REPEAT  = 10'h005;
    localparam [9:0] W_EVGEN   = 10'h006;
    localparam [9:0] W_STATUS  = 10'h007;
    localparam [9:0] W_IRQEN   = 10'h008;
    localparam [9:0] W_IRQPEND = 10'h009;
    localparam [9:0] W_STATE   = 10'h00A;
    localparam [9:0] W_CHCFG0  = 10'h010;
    localparam [9:0] W_CHVAL0  = 10'h011;
    localparam [9:0] W_CHCFG1  = 10'h014;
    localparam [9:0] W_CHVAL1  = 10'h015;
    localparam [9:0] W_CHCFG2  = 10'h018;
    localparam [9:0] W_CHVAL2  = 10'h019;
    localparam [9:0] W_CHCFG3  = 10'h01C;
    localparam [9:0] W_CHVAL3  = 10'h01D;

    wire       bus_wr = PSEL & PENABLE & PWRITE;
    wire       bus_rd = PSEL & PENABLE & ~PWRITE;
    wire [9:0] widx   = PADDR[11:2];

    wire ctrl_we   = bus_wr & (widx == W_CTRL);
    wire presc_we  = bus_wr & (widx == W_PRESC);
    wire pscnt_we  = bus_wr & (widx == W_PSCNT);
    wire period_we = bus_wr & (widx == W_PERIOD);
    wire count_we  = bus_wr & (widx == W_COUNT);
    wire repeat_we = bus_wr & (widx == W_REPEAT);
    wire evgen_we  = bus_wr & (widx == W_EVGEN);
    wire status_we = bus_wr & (widx == W_STATUS);
    wire irqen_we  = bus_wr & (widx == W_IRQEN);

    wire [3:0] chcfg_we;
    wire [3:0] chval_we;
    wire [3:0] chval_re;

    assign chcfg_we[0] = bus_wr & (widx == W_CHCFG0);
    assign chcfg_we[1] = bus_wr & (widx == W_CHCFG1);
    assign chcfg_we[2] = bus_wr & (widx == W_CHCFG2);
    assign chcfg_we[3] = bus_wr & (widx == W_CHCFG3);

    assign chval_we[0] = bus_wr & (widx == W_CHVAL0);
    assign chval_we[1] = bus_wr & (widx == W_CHVAL1);
    assign chval_we[2] = bus_wr & (widx == W_CHVAL2);
    assign chval_we[3] = bus_wr & (widx == W_CHVAL3);

    assign chval_re[0] = bus_rd & (widx == W_CHVAL0);
    assign chval_re[1] = bus_rd & (widx == W_CHVAL1);
    assign chval_re[2] = bus_rd & (widx == W_CHVAL2);
    assign chval_re[3] = bus_rd & (widx == W_CHVAL3);

    //--------------------------------------------------------------------------
    // Internal connections
    //--------------------------------------------------------------------------
    wire        tick;               // count tick on this edge
    wire        wrap;               // wrap on this edge
    wire        wrap_upd;           // wrap that is also an update event
    wire        upd_event;          // update event on this edge
    wire        forced_upd;         // forced update on this edge
    wire        chk;                // a count tick occurred on the last edge
    wire        dir;                // direction

    wire [15:0] presc_q;
    wire [15:0] pscnt_q;
    wire [31:0] period_q;
    wire [31:0] count_q;
    wire [7:0]  repeat_q;
    wire [7:0]  rcnt_q;

    wire [3:0]  syn;                // synchronised capture pins
    wire        smp2;
    wire        smp4;
    wire        smp8;

    wire [17:0] chcfg0_q;
    wire [17:0] chcfg1_q;
    wire [17:0] chcfg2_q;
    wire [17:0] chcfg3_q;
    wire [31:0] chval0_q;
    wire [31:0] chval1_q;
    wire [31:0] chval2_q;
    wire [31:0] chval3_q;

    wire [3:0]  chf;                // channel flags
    wire [3:0]  ovc;                // overcapture flags
    wire [3:0]  flt;                // filtered input levels
    wire [3:0]  lvl;                // channel levels
    wire [3:0]  ch_event;           // input events

    //--------------------------------------------------------------------------
    // CTRL register
    //--------------------------------------------------------------------------
    reg        run_r;               // [0]   counter enable
    reg [1:0]  cmode_r;             // [2:1] count mode
    reg        oneshot_r;           // [3]   one-shot operation
    reg        pbuf_r;              // [4]   period buffering
    reg        tgstart_r;           // [5]   trigger starts the counter
    reg        tgrestart_r;         // [6]   trigger forces an update
    reg [1:0]  tgsrc_r;             // [8:7] trigger source channel

    wire       trig_start;
    wire       oneshot_stop;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            run_r <= 1'b0;
        end else if (ctrl_we) begin
            run_r <= PWDATA[0];
        end else if (trig_start) begin
            run_r <= 1'b1;
        end else if (oneshot_stop) begin
            run_r <= 1'b0;
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            cmode_r     <= 2'b00;
            oneshot_r   <= 1'b0;
            pbuf_r      <= 1'b0;
            tgstart_r   <= 1'b0;
            tgrestart_r <= 1'b0;
            tgsrc_r     <= 2'b00;
        end else if (ctrl_we) begin
            cmode_r     <= PWDATA[2:1];
            oneshot_r   <= PWDATA[3];
            pbuf_r      <= PWDATA[4];
            tgstart_r   <= PWDATA[5];
            tgrestart_r <= PWDATA[6];
            tgsrc_r     <= PWDATA[8:7];
        end
    end

    wire [1:0] cmode_nxt = ctrl_we ? PWDATA[2:1] : cmode_r;

    //--------------------------------------------------------------------------
    // Trigger selection, forced update, one-shot stop
    //--------------------------------------------------------------------------
    reg trig_in;

    always @(*) begin
        case (tgsrc_r)
            2'd0:    trig_in = ch_event[0];
            2'd1:    trig_in = ch_event[1];
            2'd2:    trig_in = ch_event[2];
            default: trig_in = ch_event[3];
        endcase
    end

    wire trig_restart = trig_in & tgrestart_r;
    wire trig_event   = trig_start | trig_restart;

    assign trig_start   = trig_in & tgstart_r;
    assign forced_upd   = (evgen_we & PWDATA[0]) | trig_restart;
    assign oneshot_stop = wrap_upd & oneshot_r;

    //--------------------------------------------------------------------------
    // Time base
    //--------------------------------------------------------------------------
    gt_prescaler u_prescaler (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .run        (run_r),
        .upd_event  (upd_event),
        .forced_upd (forced_upd),
        .presc_we   (presc_we),
        .pscnt_we   (pscnt_we),
        .wdata      (PWDATA[15:0]),
        .presc_q    (presc_q),
        .pscnt_q    (pscnt_q),
        .tick       (tick)
    );

    gt_counter u_counter (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .tick       (tick),
        .forced_upd (forced_upd),
        .cmode      (cmode_r),
        .cmode_nxt  (cmode_nxt),
        .pbuf       (pbuf_r),
        .period_we  (period_we),
        .count_we   (count_we),
        .repeat_we  (repeat_we),
        .wdata      (PWDATA),
        .period_q   (period_q),
        .count_q    (count_q),
        .repeat_q   (repeat_q),
        .rcnt_q     (rcnt_q),
        .dir_q      (dir),
        .chk_q      (chk),
        .wrap       (wrap),
        .wrap_upd   (wrap_upd),
        .upd_event  (upd_event)
    );

    //--------------------------------------------------------------------------
    // Capture pin synchronisers and sample divider
    //--------------------------------------------------------------------------
    gt_insync u_insync (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .cap_i (cap_i),
        .syn_q (syn),
        .smp2  (smp2),
        .smp4  (smp4),
        .smp8  (smp8)
    );

    //--------------------------------------------------------------------------
    // Channels.  Pins are paired 0 with 1 and 2 with 3.
    //--------------------------------------------------------------------------
    gt_channel u_ch0 (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .cfg_we    (chcfg_we[0]),
        .val_we    (chval_we[0]),
        .val_re    (chval_re[0]),
        .chf_w1c   (status_we & PWDATA[0]),
        .ovc_w1c   (status_we & PWDATA[4]),
        .wdata     (PWDATA),
        .count     (count_q),
        .dir       (dir),
        .chk       (chk),
        .upd_event (upd_event),
        .syn_own   (syn[0]),
        .syn_pair  (syn[1]),
        .smp2      (smp2),
        .smp4      (smp4),
        .smp8      (smp8),
        .cfg_q     (chcfg0_q),
        .val_q     (chval0_q),
        .chf_q     (chf[0]),
        .ovc_q     (ovc[0]),
        .flt_q     (flt[0]),
        .lvl_q     (lvl[0]),
        .in_event  (ch_event[0]),
        .pwm       (pwm_o[0])
    );

    gt_channel u_ch1 (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .cfg_we    (chcfg_we[1]),
        .val_we    (chval_we[1]),
        .val_re    (chval_re[1]),
        .chf_w1c   (status_we & PWDATA[1]),
        .ovc_w1c   (status_we & PWDATA[5]),
        .wdata     (PWDATA),
        .count     (count_q),
        .dir       (dir),
        .chk       (chk),
        .upd_event (upd_event),
        .syn_own   (syn[1]),
        .syn_pair  (syn[0]),
        .smp2      (smp2),
        .smp4      (smp4),
        .smp8      (smp8),
        .cfg_q     (chcfg1_q),
        .val_q     (chval1_q),
        .chf_q     (chf[1]),
        .ovc_q     (ovc[1]),
        .flt_q     (flt[1]),
        .lvl_q     (lvl[1]),
        .in_event  (ch_event[1]),
        .pwm       (pwm_o[1])
    );

    gt_channel u_ch2 (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .cfg_we    (chcfg_we[2]),
        .val_we    (chval_we[2]),
        .val_re    (chval_re[2]),
        .chf_w1c   (status_we & PWDATA[2]),
        .ovc_w1c   (status_we & PWDATA[6]),
        .wdata     (PWDATA),
        .count     (count_q),
        .dir       (dir),
        .chk       (chk),
        .upd_event (upd_event),
        .syn_own   (syn[2]),
        .syn_pair  (syn[3]),
        .smp2      (smp2),
        .smp4      (smp4),
        .smp8      (smp8),
        .cfg_q     (chcfg2_q),
        .val_q     (chval2_q),
        .chf_q     (chf[2]),
        .ovc_q     (ovc[2]),
        .flt_q     (flt[2]),
        .lvl_q     (lvl[2]),
        .in_event  (ch_event[2]),
        .pwm       (pwm_o[2])
    );

    gt_channel u_ch3 (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .cfg_we    (chcfg_we[3]),
        .val_we    (chval_we[3]),
        .val_re    (chval_re[3]),
        .chf_w1c   (status_we & PWDATA[3]),
        .ovc_w1c   (status_we & PWDATA[7]),
        .wdata     (PWDATA),
        .count     (count_q),
        .dir       (dir),
        .chk       (chk),
        .upd_event (upd_event),
        .syn_own   (syn[3]),
        .syn_pair  (syn[2]),
        .smp2      (smp2),
        .smp4      (smp4),
        .smp8      (smp8),
        .cfg_q     (chcfg3_q),
        .val_q     (chval3_q),
        .chf_q     (chf[3]),
        .ovc_q     (ovc[3]),
        .flt_q     (flt[3]),
        .lvl_q     (lvl[3]),
        .in_event  (ch_event[3]),
        .pwm       (pwm_o[3])
    );

    //--------------------------------------------------------------------------
    // Time-base status flags
    //--------------------------------------------------------------------------
    wire upf;                       // update flag
    wire wrf;                       // wrap flag
    wire trf;                       // trigger flag

    gt_flag u_upf (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .set   (upd_event),
        .clr   (status_we & PWDATA[8]),
        .q     (upf)
    );

    gt_flag u_wrf (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .set   (wrap),
        .clr   (status_we & PWDATA[9]),
        .q     (wrf)
    );

    gt_flag u_trf (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .set   (trig_event),
        .clr   (status_we & PWDATA[10]),
        .q     (trf)
    );

    wire [10:0] status = {trf, wrf, upf, ovc, chf};

    //--------------------------------------------------------------------------
    // Interrupt enable register and interrupt output
    //--------------------------------------------------------------------------
    reg [10:0] irqen_r;
    reg        irq_r;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            irqen_r <= 11'd0;
        end else if (irqen_we) begin
            irqen_r <= PWDATA[10:0];
        end
    end

    wire [10:0] irqpend = status & irqen_r;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            irq_r <= 1'b0;
        end else begin
            irq_r <= |irqpend;
        end
    end

    assign IRQ = irq_r;

    //--------------------------------------------------------------------------
    // Read data
    //--------------------------------------------------------------------------
    wire [31:0] ctrl_rd  = {23'd0, tgsrc_r, tgrestart_r, tgstart_r,
                            pbuf_r, oneshot_r, cmode_r, run_r};
    wire [31:0] state_rd = {8'd0, rcnt_q, syn, lvl, flt, 3'd0, dir};

    reg  [31:0] rdata;

    always @(*) begin
        case (widx)
            W_CTRL:    rdata = ctrl_rd;
            W_PRESC:   rdata = {16'd0, presc_q};
            W_PSCNT:   rdata = {16'd0, pscnt_q};
            W_PERIOD:  rdata = period_q;
            W_COUNT:   rdata = count_q;
            W_REPEAT:  rdata = {24'd0, repeat_q};
            W_STATUS:  rdata = {21'd0, status};
            W_IRQEN:   rdata = {21'd0, irqen_r};
            W_IRQPEND: rdata = {21'd0, irqpend};
            W_STATE:   rdata = state_rd;
            W_CHCFG0:  rdata = {14'd0, chcfg0_q};
            W_CHVAL0:  rdata = chval0_q;
            W_CHCFG1:  rdata = {14'd0, chcfg1_q};
            W_CHVAL1:  rdata = chval1_q;
            W_CHCFG2:  rdata = {14'd0, chcfg2_q};
            W_CHVAL2:  rdata = chval2_q;
            W_CHCFG3:  rdata = {14'd0, chcfg3_q};
            W_CHVAL3:  rdata = chval3_q;
            default:   rdata = 32'd0;
        endcase
    end

    assign PRDATA = (PSEL & ~PWRITE) ? rdata : 32'd0;
    assign PREADY = 1'b1;

endmodule
