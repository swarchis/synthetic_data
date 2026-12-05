//==============================================================================
// gen_r15_opus.v
//
// gen_timer : 32-bit general-purpose timer with an APB3 slave interface.
//
// Features
//   * 32-bit counter, four counting modes: UP, DOWN, TRI-V and TRI-PV
//     (the two TRI modes count up and down in a triangle; they differ in
//     which turnarounds are update events)
//   * 16-bit prescaler; the prescaler value is always buffered
//   * reload value and per-channel compare values with optional buffering:
//     a buffered value is copied into its active copy at the update event
//   * software update request, one-shot mode, update-flag source select
//   * four channels, each either compare (eight output actions, including two
//     PWM shapes and direction-qualified matches) or capture
//   * capture input path per channel: two-stage synchronizer, digital filter
//     with sixteen selectable lengths, rising / falling transition select
//   * per-channel flags and overcapture flags (write-1-to-clear), interrupt
//     enables, registered interrupt output
//
// Modules in this file
//   gen_timer         top level: APB decode, register read mux, IEN, IRQ
//   gen_timer_tbase   prescaler, counter, direction, update events, UPDF
//   gen_timer_chan    one compare / capture channel (instantiated four times)
//   gen_timer_infilt  capture input synchronizer and filter
//   gen_timer_sync2   two-stage synchronizer
//
// Timing convention used throughout: every register changes only on rising
// edges of PCLK (PRESETn is asynchronous).  Unless stated otherwise, every
// decision on an edge uses register values from before that edge.  The
// compare logic is the stated exception: it compares the counter value AFTER
// the edge with the active compare value AFTER the edge, so that the compare
// flag, the SET / CLEAR / FLIP actions and the LEAD / TRAIL shapes all change
// on the same edge as the counter.
//==============================================================================


//==============================================================================
// gen_timer_sync2 -- two flip-flop synchronizer, reset to 0
//
// A level first sampled by the first stage on edge S is on the output
// from edge S+1 on.
//==============================================================================
module gen_timer_sync2 (
    input  wire clk,
    input  wire rstn,
    input  wire d,
    output wire q
);

    reg stage1_q;
    reg stage2_q;

    always @(posedge clk or negedge rstn) begin
        if (!rstn) begin
            stage1_q <= 1'b0;
            stage2_q <= 1'b0;
        end else begin
            stage1_q <= d;
            stage2_q <= stage1_q;
        end
    end

    assign q = stage2_q;

endmodule


//==============================================================================
// gen_timer_infilt -- capture input synchronizer and filter
//
// The filter keeps a run count of consecutive edges on which the synchronized
// input differs from the filtered level.  On the L-th such edge the filtered
// level takes the synchronized input (a filtered transition).  An edge on which
// the synchronized input equals the filtered level returns the run count to 0.
// A write that changes the filter code restarts the run count; on that edge
// the filtered level cannot change.
//==============================================================================
module gen_timer_infilt (
    input  wire       clk,
    input  wire       rstn,
    input  wire       pin,       // raw capture input, asynchronous to clk
    input  wire [3:0] filt,      // filter length code (value before the edge)
    input  wire       restart,   // a write changes the filter code on this edge
    output reg        level,     // filtered level (TSR.INLVLn)
    output wire       rise,      // filtered level goes 0 -> 1 on this edge
    output wire       fall       // filtered level goes 1 -> 0 on this edge
);

    wire       sync_in;          // synchronized input
    reg  [5:0] run_q;            // consecutive differing samples so far
    reg  [5:0] need_m1;          // filter length L minus one

    gen_timer_sync2 u_sync (
        .clk  (clk),
        .rstn (rstn),
        .d    (pin),
        .q    (sync_in)
    );

    // Filter length table: code -> L - 1
    always @* begin
        case (filt)
            4'd0:    need_m1 = 6'd0;    // L = 1
            4'd1:    need_m1 = 6'd1;    // L = 2
            4'd2:    need_m1 = 6'd2;    // L = 3
            4'd3:    need_m1 = 6'd3;    // L = 4
            4'd4:    need_m1 = 6'd4;    // L = 5
            4'd5:    need_m1 = 6'd5;    // L = 6
            4'd6:    need_m1 = 6'd7;    // L = 8
            4'd7:    need_m1 = 6'd9;    // L = 10
            4'd8:    need_m1 = 6'd11;   // L = 12
            4'd9:    need_m1 = 6'd15;   // L = 16
            4'd10:   need_m1 = 6'd19;   // L = 20
            4'd11:   need_m1 = 6'd23;   // L = 24
            4'd12:   need_m1 = 6'd31;   // L = 32
            4'd13:   need_m1 = 6'd39;   // L = 40
            4'd14:   need_m1 = 6'd47;   // L = 48
            default: need_m1 = 6'd63;   // L = 64
        endcase
    end

    wire differ  = (sync_in != level);
    wire qualify = differ & ~restart & (run_q == need_m1);

    assign rise = qualify & ~level;
    assign fall = qualify &  level;

    always @(posedge clk or negedge rstn) begin
        if (!rstn) begin
            run_q <= 6'd0;
            level <= 1'b0;
        end else if (restart) begin
            // filter code changed: start counting again, level holds
            run_q <= 6'd0;
        end else if (!differ) begin
            run_q <= 6'd0;
        end else if (run_q == need_m1) begin
            run_q <= 6'd0;
            level <= sync_in;
        end else begin
            run_q <= run_q + 6'd1;
        end
    end

endmodule


//==============================================================================
// gen_timer_tbase -- time base
//
// Prescaler counter and active prescaler value, the counter (COUNT), the
// stored and active reload values, the counting direction, update events, the
// one-shot stop and the update flag UPDF.  It also holds the TCR fields.
//==============================================================================
module gen_timer_tbase (
    input  wire        clk,
    input  wire        rstn,
    // APB-derived strobes.  Each is high in the access phase of a transfer and
    // acts on the rising edge that ends that access phase (the write edge).
    input  wire [31:0] wdata,
    input  wire        wr_tcr,       // write to TCR
    input  wire        wr_count,     // write to COUNT
    input  wire        wr_presc,     // write to PRESC
    input  wire        wr_reload,    // write to RELOAD
    input  wire        sw_upd,       // write to SWEV with UPDREQ = 1
    input  wire        clr_updf,     // write to TFR with bit 0 = 1
    // TCR fields
    output reg         run,
    output reg         oneshot,
    output reg         ufsrc,
    output reg         rlbuf,
    output reg  [1:0]  cmode,
    // status and data registers
    output wire        dir,          // TSR.DIR
    output reg  [31:0] count,        // COUNT
    output reg  [15:0] presc,        // PRESC (stored value)
    output reg  [31:0] reload,       // RELOAD (stored value)
    output reg         updf,         // TFR.UPDF
    // per-edge information for the channels
    output wire [31:0] count_nxt,    // COUNT after this edge
    output wire        step,         // the counter steps on this edge
    output wire        step_dn,      // direction of that step (DIR before edge)
    output wire        upd_ev        // an update event happens on this edge
);

    localparam [1:0] MODE_UP     = 2'b00;
    localparam [1:0] MODE_DOWN   = 2'b01;
    localparam [1:0] MODE_TRI_V  = 2'b10;
    localparam [1:0] MODE_TRI_PV = 2'b11;

    reg  [15:0] pcnt;            // prescaler counter
    reg  [15:0] presc_act;       // active prescaler value
    reg  [31:0] reload_act;      // active reload value
    reg         tri_dir;         // stored triangle direction (0 up, 1 down)

    wire mode_up   = (cmode == MODE_UP);
    wire mode_down = (cmode == MODE_DOWN);

    // TSR.DIR: fixed by the mode in UP and DOWN, stored in the TRI modes
    assign dir = mode_up ? 1'b0 : (mode_down ? 1'b1 : tri_dir);

    //--------------------------------------------------------------------------
    // Prescaler: a count tick is an edge with RUN = 1 on which the prescaler
    // counter equals the active prescaler value.
    //--------------------------------------------------------------------------
    wire tick = run & (pcnt == presc_act);

    always @(posedge clk or negedge rstn) begin
        if (!rstn) begin
            pcnt <= 16'd0;
        end else if (sw_upd) begin
            pcnt <= 16'd0;
        end else if (tick) begin
            pcnt <= 16'd0;
        end else if (run) begin
            pcnt <= pcnt + 16'd1;
        end
    end

    //--------------------------------------------------------------------------
    // Lost ticks: a count tick does nothing to the counter when the active
    // reload value is 0, when COUNT is written on that edge, or when a software
    // update event happens on that edge.  Any other count tick is a step.
    //--------------------------------------------------------------------------
    wire blocked = (reload_act == 32'd0);
    wire live    = tick & ~blocked & ~sw_upd & ~wr_count;

    //--------------------------------------------------------------------------
    // Step value and turnaround conditions (all from values before the edge)
    //--------------------------------------------------------------------------
    wire [31:0] count_inc = count + 32'd1;
    wire [31:0] count_dec = count - 32'd1;

    reg  [31:0] step_val;
    reg         wrap_c;          // overflow (UP) or underflow (DOWN)
    reg         peak_c;          // TRI modes: peak
    reg         valley_c;        // TRI modes: valley

    always @* begin
        step_val = count;
        wrap_c   = 1'b0;
        peak_c   = 1'b0;
        valley_c = 1'b0;
        case (cmode)
            MODE_UP: begin
                if (count >= reload_act) begin
                    step_val = 32'd0;
                    wrap_c   = 1'b1;
                end else begin
                    step_val = count_inc;
                end
            end
            MODE_DOWN: begin
                if (count == 32'd0) begin
                    // underflow restarts from the stored RELOAD value
                    step_val = reload;
                    wrap_c   = 1'b1;
                end else begin
                    step_val = count_dec;
                end
            end
            MODE_TRI_V, MODE_TRI_PV: begin
                if (!tri_dir) begin
                    step_val = count_inc;
                    peak_c   = (count_inc >= reload_act);
                end else if (count <= 32'd1) begin
                    step_val = 32'd0;
                    valley_c = 1'b1;
                end else begin
                    step_val = count_dec;
                end
            end
        endcase
    end

    // Counter update events: overflow, underflow, valley, and peak in TRI-PV
    wire cnt_upd = live & (wrap_c | valley_c | (peak_c & (cmode == MODE_TRI_PV)));

    assign upd_ev = cnt_upd | sw_upd;

    //--------------------------------------------------------------------------
    // Counter
    //--------------------------------------------------------------------------
    reg [31:0] count_n;

    always @* begin
        if (sw_upd) begin
            // software update: restart the period
            count_n = mode_down ? reload : 32'd0;
        end else if (wr_count) begin
            count_n = wdata;
        end else if (live) begin
            count_n = step_val;
        end else begin
            count_n = count;
        end
    end

    always @(posedge clk or negedge rstn) begin
        if (!rstn) begin
            count <= 32'd0;
        end else begin
            count <= count_n;
        end
    end

    assign count_nxt = count_n;
    assign step      = live;
    assign step_dn   = dir;

    //--------------------------------------------------------------------------
    // Direction.  In UP and DOWN the stored direction follows the mode, so a
    // change into a TRI mode continues in the old mode's direction.
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rstn) begin
        if (!rstn) begin
            tri_dir <= 1'b0;
        end else if (mode_up) begin
            tri_dir <= 1'b0;
        end else if (mode_down) begin
            tri_dir <= 1'b1;
        end else if (sw_upd) begin
            tri_dir <= 1'b0;
        end else if (live & peak_c) begin
            tri_dir <= 1'b1;
        end else if (live & valley_c) begin
            tri_dir <= 1'b0;
        end
    end

    //--------------------------------------------------------------------------
    // TCR.  A one-shot stop clears RUN and wins over a TCR write on the same
    // edge; the other TCR fields still take the written values.
    //--------------------------------------------------------------------------
    wire oneshot_stop = oneshot & cnt_upd;

    always @(posedge clk or negedge rstn) begin
        if (!rstn) begin
            oneshot <= 1'b0;
            ufsrc   <= 1'b0;
            rlbuf   <= 1'b0;
            cmode   <= MODE_UP;
        end else if (wr_tcr) begin
            oneshot <= wdata[1];
            ufsrc   <= wdata[2];
            rlbuf   <= wdata[3];
            cmode   <= wdata[5:4];
        end
    end

    always @(posedge clk or negedge rstn) begin
        if (!rstn) begin
            run <= 1'b0;
        end else if (oneshot_stop) begin
            run <= 1'b0;
        end else if (wr_tcr) begin
            run <= wdata[0];
        end
    end

    //--------------------------------------------------------------------------
    // Prescaler value: always buffered
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rstn) begin
        if (!rstn) begin
            presc <= 16'd0;
        end else if (wr_presc) begin
            presc <= wdata[15:0];
        end
    end

    always @(posedge clk or negedge rstn) begin
        if (!rstn) begin
            presc_act <= 16'd0;
        end else if (upd_ev) begin
            presc_act <= presc;
        end
    end

    //--------------------------------------------------------------------------
    // Reload value: buffered when RLBUF = 1.  An unbuffered write wins over
    // the update-event copy on the same edge.
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rstn) begin
        if (!rstn) begin
            reload <= 32'hFFFF_FFFF;
        end else if (wr_reload) begin
            reload <= wdata;
        end
    end

    always @(posedge clk or negedge rstn) begin
        if (!rstn) begin
            reload_act <= 32'hFFFF_FFFF;
        end else if (wr_reload & ~rlbuf) begin
            reload_act <= wdata;
        end else if (upd_ev) begin
            reload_act <= reload;
        end
    end

    //--------------------------------------------------------------------------
    // Update flag.  UFSRC = 1 keeps software update events from setting it.
    // Setting wins over a write-1-to-clear on the same edge.
    //--------------------------------------------------------------------------
    wire updf_set = cnt_upd | (sw_upd & ~ufsrc);

    always @(posedge clk or negedge rstn) begin
        if (!rstn) begin
            updf <= 1'b0;
        end else if (updf_set) begin
            updf <= 1'b1;
        end else if (clr_updf) begin
            updf <= 1'b0;
        end
    end

endmodule


//==============================================================================
// gen_timer_chan -- one compare / capture channel
//
// Holds CHnCFG, CHnVAL (stored compare value, or the last captured value),
// the active compare value, the reference level, the channel flag CHFn and
// the overcapture flag CHOVFn.  The capture input path is a gen_timer_infilt.
//==============================================================================
module gen_timer_chan (
    input  wire        clk,
    input  wire        rstn,
    input  wire        pin,          // cap_i[n]
    // APB-derived strobes (act on the write / access edge)
    input  wire [31:0] wdata,
    input  wire        wr_cfg,       // write to CHnCFG
    input  wire        wr_val,       // write to CHnVAL
    input  wire        rd_val,       // read transfer of CHnVAL
    input  wire        sw_req,       // write to SWEV with CHREQn = 1
    input  wire        clr_chf,      // write to TFR with CHFn bit = 1
    input  wire        clr_chovf,    // write to TFR with CHOVFn bit = 1
    // time base
    input  wire [31:0] count,        // COUNT before the edge
    input  wire [31:0] count_nxt,    // COUNT after the edge
    input  wire        step,         // the counter steps on this edge
    input  wire        step_dn,      // that step is a down step
    input  wire        upd_ev,       // update event on this edge
    // outputs
    output wire [31:0] cfg_rd,       // CHnCFG read value
    output reg  [31:0] val,          // CHnVAL
    output wire        inlvl,        // TSR.INLVLn
    output reg         chf,          // TFR.CHFn
    output reg         chovf,        // TFR.CHOVFn
    output wire        pwm           // pwm_o[n]
);

    localparam [2:0] ACT_KEEP  = 3'd0;
    localparam [2:0] ACT_SET   = 3'd1;
    localparam [2:0] ACT_CLEAR = 3'd2;
    localparam [2:0] ACT_FLIP  = 3'd3;
    localparam [2:0] ACT_LOW   = 3'd4;
    localparam [2:0] ACT_HIGH  = 3'd5;
    localparam [2:0] ACT_LEAD  = 3'd6;
    localparam [2:0] ACT_TRAIL = 3'd7;

    // CHnCFG fields
    reg        en;               // [0]  output enable / capture enable
    reg        cap;              // [1]  0 compare, 1 capture
    reg        bufen;            // [2]  compare value buffered
    reg        inv;              // [3]  output polarity
    reg  [2:0] act;              // [6:4] output action
    reg        upm;              // [7]  up matches qualified
    reg        dnm;              // [8]  down matches qualified
    reg        rise_en;          // [9]  rising transitions capture
    reg        fall_en;          // [10] falling transitions capture
    reg  [3:0] filt;             // [15:12] filter length code

    reg [31:0] act_val;          // active compare value
    reg        ref_q;            // reference level

    assign cfg_rd = {16'd0, filt, 1'b0, fall_en, rise_en, dnm, upm,
                     act, inv, bufen, cap, en};

    //--------------------------------------------------------------------------
    // Capture input path
    //--------------------------------------------------------------------------
    wire f_rise;
    wire f_fall;
    wire filt_restart = wr_cfg & (wdata[15:12] != filt);

    gen_timer_infilt u_filt (
        .clk     (clk),
        .rstn    (rstn),
        .pin     (pin),
        .filt    (filt),
        .restart (filt_restart),
        .level   (inlvl),
        .rise    (f_rise),
        .fall    (f_fall)
    );

    //--------------------------------------------------------------------------
    // Configuration register
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rstn) begin
        if (!rstn) begin
            en      <= 1'b0;
            cap     <= 1'b0;
            bufen   <= 1'b0;
            inv     <= 1'b0;
            act     <= ACT_KEEP;
            upm     <= 1'b1;
            dnm     <= 1'b1;
            rise_en <= 1'b1;
            fall_en <= 1'b0;
            filt    <= 4'd0;
        end else if (wr_cfg) begin
            en      <= wdata[0];
            cap     <= wdata[1];
            bufen   <= wdata[2];
            inv     <= wdata[3];
            act     <= wdata[6:4];
            upm     <= wdata[7];
            dnm     <= wdata[8];
            rise_en <= wdata[9];
            fall_en <= wdata[10];
            filt    <= wdata[15:12];
        end
    end

    //--------------------------------------------------------------------------
    // Capture: an enabled filtered transition, or a channel event request,
    // while the channel is in capture mode.  Both on one edge are one capture.
    //--------------------------------------------------------------------------
    wire edge_cap = cap & en & ((f_rise & rise_en) | (f_fall & fall_en));
    wire capture  = edge_cap | (cap & sw_req);

    //--------------------------------------------------------------------------
    // Stored value CHnVAL.  Writes are ignored in capture mode.
    //--------------------------------------------------------------------------
    wire val_wr = wr_val & ~cap;

    always @(posedge clk or negedge rstn) begin
        if (!rstn) begin
            val <= 32'd0;
        end else if (capture) begin
            val <= count;
        end else if (val_wr) begin
            val <= wdata;
        end
    end

    //--------------------------------------------------------------------------
    // Active compare value.  An unbuffered write wins over the update-event
    // copy on the same edge.
    //--------------------------------------------------------------------------
    wire [31:0] act_nxt = (val_wr & ~bufen) ? wdata :
                          (upd_ev           ? val   : act_val);

    always @(posedge clk or negedge rstn) begin
        if (!rstn) begin
            act_val <= 32'd0;
        end else begin
            act_val <= act_nxt;
        end
    end

    //--------------------------------------------------------------------------
    // Compare match: the counter steps to the active compare value (both as
    // they are after the edge).  Qualified by the direction of the step.
    //--------------------------------------------------------------------------
    wire dir_ok = step_dn ? dnm : upm;
    wire match  = ~cap & step & dir_ok & (count_nxt == act_nxt);
    wire below  = (count_nxt < act_nxt);

    //--------------------------------------------------------------------------
    // Reference level
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rstn) begin
        if (!rstn) begin
            ref_q <= 1'b0;
        end else if (!cap) begin
            case (act)
                ACT_KEEP: begin
                  // TODO: missing logic
                end
                ACT_SET:   if (match) ref_q <= 1'b1;
                ACT_CLEAR: if (match) ref_q <= 1'b0;
                ACT_FLIP:  if (match) ref_q <= ~ref_q;
                ACT_LOW:   ref_q <= 1'b0;
                ACT_HIGH:  ref_q <= 1'b1;
                ACT_LEAD:  ref_q <= below;
                ACT_TRAIL: ref_q <= ~below;
            endcase
        end
    end

    assign pwm = (en & ~cap) ? (ref_q ^ inv) : 1'b0;

    //--------------------------------------------------------------------------
    // Flags.  Setting wins over clearing.  A clearing access to CHFn on the
    // capture edge acknowledges the old value, so no overcapture is recorded.
    //--------------------------------------------------------------------------
    wire chf_set   = capture | match | (sw_req & ~cap);
    wire chf_clr   = clr_chf | (rd_val & cap);
    wire overcap   = capture & chf & ~chf_clr;

    always @(posedge clk or negedge rstn) begin
        if (!rstn) begin
            chf <= 1'b0;
        end else if (chf_set) begin
            chf <= 1'b1;
        end else if (chf_clr) begin
            chf <= 1'b0;
        end
    end

    always @(posedge clk or negedge rstn) begin
        if (!rstn) begin
            chovf <= 1'b0;
        end else if (overcap) begin
            chovf <= 1'b1;
        end else if (clr_chovf) begin
            chovf <= 1'b0;
        end
    end

endmodule


//==============================================================================
// gen_timer -- top level
//
// APB3 slave (PREADY tied to 1, no wait states, no error response).  PADDR
// bits [11:2] select a 32-bit register; bits [31:12] and [1:0] are ignored.
//
//   0x00 TCR      0x04 IEN      0x08 TFR      0x0C SWEV (write only)
//   0x10 TSR      0x14 COUNT    0x18 PRESC    0x1C RELOAD
//   0x20 + 4n  CHnCFG (n = 0..3)
//   0x30 + 4n  CHnVAL (n = 0..3)
//
// PRDATA is combinational from PADDR and the register contents in every cycle.
//==============================================================================
module gen_timer (
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    /* verilator lint_off UNUSED */
    input  wire [31:0] PADDR,
    /* verilator lint_on UNUSED */
    input  wire [31:0] PWDATA,
    output reg  [31:0] PRDATA,
    output wire        PREADY,
    input  wire [3:0]  cap_i,
    output wire [3:0]  pwm_o,
    output reg         IRQ
);

    localparam [9:0] W_TCR    = 10'd0;
    localparam [9:0] W_IEN    = 10'd1;
    localparam [9:0] W_TFR    = 10'd2;
    localparam [9:0] W_SWEV   = 10'd3;
    localparam [9:0] W_TSR    = 10'd4;
    localparam [9:0] W_COUNT  = 10'd5;
    localparam [9:0] W_PRESC  = 10'd6;
    localparam [9:0] W_RELOAD = 10'd7;
    localparam [9:0] W_CFG0   = 10'd8;
    localparam [9:0] W_CFG1   = 10'd9;
    localparam [9:0] W_CFG2   = 10'd10;
    localparam [9:0] W_CFG3   = 10'd11;
    localparam [9:0] W_VAL0   = 10'd12;
    localparam [9:0] W_VAL1   = 10'd13;
    localparam [9:0] W_VAL2   = 10'd14;
    localparam [9:0] W_VAL3   = 10'd15;

    assign PREADY = 1'b1;

    //--------------------------------------------------------------------------
    // APB decode.  Only the access phase (PSEL = PENABLE = 1) has effects; it
    // completes on the rising edge at its end.
    //--------------------------------------------------------------------------
    wire [9:0] widx   = PADDR[11:2];
    wire       access = PSEL & PENABLE;
    wire       wr_acc = access &  PWRITE;
    wire       rd_acc = access & ~PWRITE;

    wire wr_tcr    = wr_acc & (widx == W_TCR);
    wire wr_ien    = wr_acc & (widx == W_IEN);
    wire wr_tfr    = wr_acc & (widx == W_TFR);
    wire wr_swev   = wr_acc & (widx == W_SWEV);
    wire wr_count  = wr_acc & (widx == W_COUNT);
    wire wr_presc  = wr_acc & (widx == W_PRESC);
    wire wr_reload = wr_acc & (widx == W_RELOAD);

    wire [3:0] wr_cfg;
    wire [3:0] wr_val;
    wire [3:0] rd_val;

    assign wr_cfg[0] = wr_acc & (widx == W_CFG0);
    assign wr_cfg[1] = wr_acc & (widx == W_CFG1);
    assign wr_cfg[2] = wr_acc & (widx == W_CFG2);
    assign wr_cfg[3] = wr_acc & (widx == W_CFG3);

    assign wr_val[0] = wr_acc & (widx == W_VAL0);
    assign wr_val[1] = wr_acc & (widx == W_VAL1);
    assign wr_val[2] = wr_acc & (widx == W_VAL2);
    assign wr_val[3] = wr_acc & (widx == W_VAL3);

    assign rd_val[0] = rd_acc & (widx == W_VAL0);
    assign rd_val[1] = rd_acc & (widx == W_VAL1);
    assign rd_val[2] = rd_acc & (widx == W_VAL2);
    assign rd_val[3] = rd_acc & (widx == W_VAL3);

    // SWEV: software update request and channel event requests
    wire       sw_upd = wr_swev & PWDATA[0];
    wire [3:0] sw_req = {4{wr_swev}} & PWDATA[4:1];

    // TFR: write-1-to-clear
    wire       clr_updf  = wr_tfr & PWDATA[0];
    wire [3:0] clr_chf   = {4{wr_tfr}} & PWDATA[4:1];
    wire [3:0] clr_chovf = {4{wr_tfr}} & PWDATA[8:5];

    //--------------------------------------------------------------------------
    // Time base
    //--------------------------------------------------------------------------
    wire        run;
    wire        oneshot;
    wire        ufsrc;
    wire        rlbuf;
    wire [1:0]  cmode;
    wire        dir;
    wire [31:0] count;
    wire [15:0] presc;
    wire [31:0] reload;
    wire        updf;
    wire [31:0] count_nxt;
    wire        step;
    wire        step_dn;
    wire        upd_ev;

    gen_timer_tbase u_tbase (
        .clk       (PCLK),
        .rstn      (PRESETn),
        .wdata     (PWDATA),
        .wr_tcr    (wr_tcr),
        .wr_count  (wr_count),
        .wr_presc  (wr_presc),
        .wr_reload (wr_reload),
        .sw_upd    (sw_upd),
        .clr_updf  (clr_updf),
        .run       (run),
        .oneshot   (oneshot),
        .ufsrc     (ufsrc),
        .rlbuf     (rlbuf),
        .cmode     (cmode),
        .dir       (dir),
        .count     (count),
        .presc     (presc),
        .reload    (reload),
        .updf      (updf),
        .count_nxt (count_nxt),
        .step      (step),
        .step_dn   (step_dn),
        .upd_ev    (upd_ev)
    );

    //--------------------------------------------------------------------------
    // Channels
    //--------------------------------------------------------------------------
    wire [31:0] cfg_rd0, cfg_rd1, cfg_rd2, cfg_rd3;
    wire [31:0] val0, val1, val2, val3;
    wire [3:0]  inlvl;
    wire [3:0]  chf;
    wire [3:0]  chovf;

    gen_timer_chan u_ch0 (
        .clk       (PCLK),
        .rstn      (PRESETn),
        .pin       (cap_i[0]),
        .wdata     (PWDATA),
        .wr_cfg    (wr_cfg[0]),
        .wr_val    (wr_val[0]),
        .rd_val    (rd_val[0]),
        .sw_req    (sw_req[0]),
        .clr_chf   (clr_chf[0]),
        .clr_chovf (clr_chovf[0]),
        .count     (count),
        .count_nxt (count_nxt),
        .step      (step),
        .step_dn   (step_dn),
        .upd_ev    (upd_ev),
        .cfg_rd    (cfg_rd0),
        .val       (val0),
        .inlvl     (inlvl[0]),
        .chf       (chf[0]),
        .chovf     (chovf[0]),
        .pwm       (pwm_o[0])
    );

    gen_timer_chan u_ch1 (
        .clk       (PCLK),
        .rstn      (PRESETn),
        .pin       (cap_i[1]),
        .wdata     (PWDATA),
        .wr_cfg    (wr_cfg[1]),
        .wr_val    (wr_val[1]),
        .rd_val    (rd_val[1]),
        .sw_req    (sw_req[1]),
        .clr_chf   (clr_chf[1]),
        .clr_chovf (clr_chovf[1]),
        .count     (count),
        .count_nxt (count_nxt),
        .step      (step),
        .step_dn   (step_dn),
        .upd_ev    (upd_ev),
        .cfg_rd    (cfg_rd1),
        .val       (val1),
        .inlvl     (inlvl[1]),
        .chf       (chf[1]),
        .chovf     (chovf[1]),
        .pwm       (pwm_o[1])
    );

    gen_timer_chan u_ch2 (
        .clk       (PCLK),
        .rstn      (PRESETn),
        .pin       (cap_i[2]),
        .wdata     (PWDATA),
        .wr_cfg    (wr_cfg[2]),
        .wr_val    (wr_val[2]),
        .rd_val    (rd_val[2]),
        .sw_req    (sw_req[2]),
        .clr_chf   (clr_chf[2]),
        .clr_chovf (clr_chovf[2]),
        .count     (count),
        .count_nxt (count_nxt),
        .step      (step),
        .step_dn   (step_dn),
        .upd_ev    (upd_ev),
        .cfg_rd    (cfg_rd2),
        .val       (val2),
        .inlvl     (inlvl[2]),
        .chf       (chf[2]),
        .chovf     (chovf[2]),
        .pwm       (pwm_o[2])
    );

    gen_timer_chan u_ch3 (
        .clk       (PCLK),
        .rstn      (PRESETn),
        .pin       (cap_i[3]),
        .wdata     (PWDATA),
        .wr_cfg    (wr_cfg[3]),
        .wr_val    (wr_val[3]),
        .rd_val    (rd_val[3]),
        .sw_req    (sw_req[3]),
        .clr_chf   (clr_chf[3]),
        .clr_chovf (clr_chovf[3]),
        .count     (count),
        .count_nxt (count_nxt),
        .step      (step),
        .step_dn   (step_dn),
        .upd_ev    (upd_ev),
        .cfg_rd    (cfg_rd3),
        .val       (val3),
        .inlvl     (inlvl[3]),
        .chf       (chf[3]),
        .chovf     (chovf[3]),
        .pwm       (pwm_o[3])
    );

    //--------------------------------------------------------------------------
    // Interrupt enables and the registered interrupt output
    //   ien[0] = UPDIE, ien[1+n] = CHIEn
    //--------------------------------------------------------------------------
    reg [4:0] ien;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            ien <= 5'd0;
        end else if (wr_ien) begin
            ien <= PWDATA[4:0];
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            IRQ <= 1'b0;
        end else begin
            IRQ <= |({chf, updf} & ien);
        end
    end

    //--------------------------------------------------------------------------
    // Read mux (combinational, every cycle)
    //--------------------------------------------------------------------------
    always @* begin
        case (widx)
            W_TCR:    PRDATA = {26'd0, cmode, rlbuf, ufsrc, oneshot, run};
            W_IEN:    PRDATA = {27'd0, ien};
            W_TFR:    PRDATA = {23'd0, chovf, chf, updf};
            W_TSR:    PRDATA = {27'd0, inlvl, dir};
            W_COUNT:  PRDATA = count;
            W_PRESC:  PRDATA = {16'd0, presc};
            W_RELOAD: PRDATA = reload;
            W_CFG0:   PRDATA = cfg_rd0;
            W_CFG1:   PRDATA = cfg_rd1;
            W_CFG2:   PRDATA = cfg_rd2;
            W_CFG3:   PRDATA = cfg_rd3;
            W_VAL0:   PRDATA = val0;
            W_VAL1:   PRDATA = val1;
            W_VAL2:   PRDATA = val2;
            W_VAL3:   PRDATA = val3;
            default:  PRDATA = 32'd0;     // SWEV and unmapped offsets
        endcase
    end

endmodule
