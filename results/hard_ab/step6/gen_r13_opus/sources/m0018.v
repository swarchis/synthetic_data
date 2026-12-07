//==============================================================================
// gen_r13_opus.v
//
// gen_wdt : windowed watchdog timer with a key-protected APB3 register
//           interface.
//
//   * 12-bit down-counter decremented on prescaled ticks derived from PCLK.
//   * Key register with START, UNLOCK, REFRESH and RELOCK command values;
//     every key other than UNLOCK re-engages the configuration lock.
//   * Prescaler, reload, window and early-warning fields are shadowed: an
//     accepted write lands in a readable holding value, raises a busy flag,
//     and reaches the counter (the active value) on a later transfer edge.
//   * Refreshes are judged against the window on their write edge and are
//     applied to the counter on the next tick edge (refresh pending).
//   * A violation (timeout, early refresh, optionally a double refresh)
//     raises rst_req_o, which stays high until software clears it, and
//     records a sticky cause.
//   * Early-warning, double-refresh, bad-key and rejected-write interrupt
//     flags feed a registered IRQ output.
//   * freeze_i (debug halt request) passes a two-stage synchronizer and,
//     when enabled, stops the prescaler.
//
// Modules in this file
//   gen_wdt      top level: APB port, pins, module interconnect
//   wdt_regs     APB address decode, write strobes, lock and busy checks,
//                CTRL register, read-data multiplexer
//   wdt_keyif    key command decoder, RUN and UNLK state
//   wdt_sync2    two-stage synchronizer for freeze_i
//   wdt_presc    prescaler: division count and tick generation
//   wdt_shadow   holding / active / busy triple for one shadowed field
//   wdt_counter  12-bit down-counter, refresh judgement, refresh pending,
//                timeout and early-warning detection, refresh capture
//   wdt_viol     violation recording: reset request and reset-cause bits
//   wdt_irq      interrupt flags, interrupt enables, registered IRQ
//
// Coding rules: Verilog-2005, single clock PCLK, asynchronous active-low
// reset PRESETn on every register, nonblocking assignments in every clocked
// block, no latches, no tristates.
//
// Timing convention used throughout: every combinational decision below is
// formed from register values as they are before a PCLK rising edge and from
// the APB inputs present in the cycle that ends with that edge.  Its effect
// becomes visible after that edge.
//==============================================================================


//==============================================================================
// wdt_sync2
//
// Two-stage synchronizer.  Stage 1 samples the asynchronous input on every
// rising edge; stage 2 takes stage 1 on every rising edge.  The output is
// stage 2.  Both stages reset to 0.
//==============================================================================
module wdt_sync2 (
    input  wire clk,     // PCLK
    input  wire rst_n,   // PRESETn, asynchronous, active low
    input  wire d,       // asynchronous input
    output wire q        // synchronized output (stage 2)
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


//==============================================================================
// wdt_presc
//
// Prescaler.  A 7-bit division count advances on every counting edge (RUN = 1
// and the block not halted).  When the count equals D - 1, where D is the
// active divisor, that edge is a tick edge and the count returns to 0.
// Otherwise the count increments.  On edges that are not counting edges the
// count holds.  The count is 0 from reset until RUN becomes 1, because RUN
// never returns to 0 except through PRESETn.
//
// Active divisor code PDIV to divisor D:
//   0 -> 1    1 -> 2    2 -> 4    3 -> 8
//   4 -> 16   5 -> 32   6 -> 64   7 -> 128
//==============================================================================
module wdt_presc (
    input  wire       clk,       // PCLK
    input  wire       rst_n,     // PRESETn
    input  wire       run,       // STATUS.RUN
    input  wire       halt,      // CTRL.FRZEN AND STATUS.FRZIN
    input  wire [2:0] pdiv,      // active divisor code
    output wire       tick       // 1 in a cycle whose ending edge is a tick edge
);

    // Division count.
    reg  [6:0] div_cnt;

    // Last value of the division count in one division (D - 1).
    reg  [6:0] last_cnt;

    // A counting edge: the watchdog runs and is not halted by freeze.
    wire       counting;

    //--------------------------------------------------------------------------
    // Divisor decode.
    //--------------------------------------------------------------------------
    always @(*) begin
        case (pdiv)
            3'd0:    last_cnt = 7'd0;     // divide by 1
            3'd1:    last_cnt = 7'd1;     // divide by 2
            3'd2:    last_cnt = 7'd3;     // divide by 4
            3'd3:    last_cnt = 7'd7;     // divide by 8
            3'd4:    last_cnt = 7'd15;    // divide by 16
            3'd5:    last_cnt = 7'd31;    // divide by 32
            3'd6:    last_cnt = 7'd63;    // divide by 64
            default: last_cnt = 7'd127;   // divide by 128
        endcase
    end

    assign counting = run & ~halt;
    assign tick     = counting & (div_cnt == last_cnt);

    //--------------------------------------------------------------------------
    // Division count register.
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            div_cnt <= 7'd0;
        end else if (tick) begin
            div_cnt <= 7'd0;
        end else if (counting) begin
            div_cnt <= div_cnt + 7'd1;
        end
    end

endmodule


//==============================================================================
// wdt_shadow
//
// One shadowed configuration field.
//
//   hold : the holding value.  Loaded on the edge of an accepted APB write.
//          This is what an APB read of the field returns.
//   busy : set on the edge of an accepted write; cleared on the transfer edge.
//   act  : the active value used by the prescaler / counter.  Loaded from
//          hold on the transfer edge.
//
// The transfer edge is the first edge after the accepted write on which
// xfer_ok is 1 while busy is 1.  The caller drives xfer_ok = 1 on every edge
// while RUN = 0 and on tick edges while RUN = 1.
//
// An accepted write needs busy = 0 (the caller checks this), so an accepted
// write and a transfer never fall on the same edge.
//==============================================================================
module wdt_shadow #(
    parameter         W  = 12,
    parameter [W-1:0] RV = {W{1'b1}}
) (
    input  wire         clk,       // PCLK
    input  wire         rst_n,     // PRESETn
    input  wire         wr_acc,    // accepted write on this edge
    input  wire [W-1:0] wdata,     // write data for the field
    input  wire         xfer_ok,   // a transfer may happen on this edge
    output reg  [W-1:0] hold,      // holding value (readable)
    output reg  [W-1:0] act,       // active value
    output reg          busy       // busy flag (readable in STATUS)
);

    // Transfer happens on this edge.
    wire xfer;

    assign xfer = busy & xfer_ok;

    //--------------------------------------------------------------------------
    // Holding value and busy flag.
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            hold <= (RV) ^ 1;
            busy <= 1'b0;
        end else if (wr_acc) begin
            hold <= wdata;
            busy <= 1'b1;
        end else if (xfer) begin
            busy <= 1'b0;
        end
    end

    //--------------------------------------------------------------------------
    // Active value.
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            act <= RV;
        end else if (xfer) begin
            act <= hold;
        end
    end

endmodule


//==============================================================================
// wdt_keyif
//
// Key command decoder.  A KEY write compares PWDATA[15:0] with the four key
// values.  PWDATA[31:16] is not looked at.
//
//   START   0x7A3C : RUN 0 -> 1 (no effect on RUN when RUN is already 1)
//   UNLOCK  0x51C7 : UNLK -> 1
//   REFRESH 0xB4E2 : refresh request when RUN = 1 (judged in wdt_counter)
//   RELOCK  0x2D98 : no action besides the lock rule below
//   other          : bad key (sets IFLAG.KEYERR)
//
// Lock rule: every KEY write sets UNLK to 1 if its value is UNLOCK and to 0
// otherwise.
//
// RUN is only ever cleared by PRESETn.
//==============================================================================
module wdt_keyif (
    input  wire        clk,          // PCLK
    input  wire        rst_n,        // PRESETn
    input  wire        key_wr,       // write edge of a KEY write
    input  wire [15:0] key,          // PWDATA[15:0]
    output reg         run,          // STATUS.RUN
    output reg         unlk,         // STATUS.UNLK
    output wire        start_ev,     // START written while RUN = 0
    output wire        refresh_req,  // REFRESH written while RUN = 1
    output wire        bad_key       // value is none of the four keys
);

    localparam [15:0] K_START   = 16'h7A3C;
    localparam [15:0] K_UNLOCK  = 16'h51C7;
    localparam [15:0] K_REFRESH = 16'hB4E2;
    localparam [15:0] K_RELOCK  = 16'h2D98;

    wire is_start;
    wire is_unlock;
    wire is_refresh;
    wire is_relock;

    assign is_start   = (key == K_START);
    assign is_unlock  = (key == K_UNLOCK);
    assign is_refresh = (key == K_REFRESH);
    assign is_relock  = (key == K_RELOCK);

    assign start_ev    = key_wr & is_start & ~run;
    assign refresh_req = key_wr & is_refresh & run;
    assign bad_key     = key_wr & ~(is_start | is_unlock | is_refresh | is_relock);

    //--------------------------------------------------------------------------
    // RUN: set by START, cleared only by reset.
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            run <= 1'b0;
        end else if (start_ev) begin
            run <= 1'b1;
        end
    end

    //--------------------------------------------------------------------------
    // UNLK: every KEY write decides it.
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            unlk <= 1'b0;
        end else if (key_wr) begin
            unlk <= is_unlock;
        end
    end

endmodule


//==============================================================================
// wdt_counter
//
// 12-bit down-counter with refresh judgement.
//
// START edge (RUN was 0): COUNT <= active reload value.
//
// Tick edge, first matching rule wins:
//   1. refresh pending (RFP = 1): COUNT <= active reload, RFP <= 0
//   2. COUNT = 0                : timeout violation, COUNT <= active reload
//   3. otherwise                : COUNT <= COUNT - 1, and the early-warning
//                                 event fires if COUNT - 1 equals the active
//                                 early-warning value
//
// Refresh request (REFRESH key while RUN = 1), judged on its write edge,
// first matching rule wins:
//   1. RFP = 1                     : double refresh (IFLAG.DRIF; violation
//                                    DBL when CTRL.DBLV = 1); RFP unchanged
//   2. COUNT > active window value : early refresh, violation EARLY
//   3. otherwise                   : accepted, RFP <= 1
// Every refresh request loads the refresh capture (counter value judged and
// the outcome code: 01 accepted, 10 early, 11 double).
//
// A START edge and a tick edge never coincide (tick needs RUN = 1, START is
// only an event while RUN = 0).  An accepted refresh needs RFP = 0 and the
// pending refresh is applied only with RFP = 1, so the RFP set and clear
// never coincide.
//==============================================================================
module wdt_counter (
    input  wire        clk,          // PCLK
    input  wire        rst_n,        // PRESETn
    input  wire        start_ev,     // START edge
    input  wire        tick,         // tick edge
    input  wire        refresh_req,  // REFRESH key while RUN = 1
    input  wire        dblv,         // CTRL.DBLV
    input  wire [11:0] rld_act,      // active reload value
    input  wire [11:0] win_act,      // active window value
    input  wire [11:0] ewv_act,      // active early-warning value
    output reg  [11:0] cnt,          // COUNT
    output reg         rfp,          // STATUS.RFP
    output reg  [11:0] cap_val,      // RFCAP.CVAL
    output reg  [1:0]  cap_res,      // RFCAP.RES
    output wire        rf_dbl,       // double refresh on this edge
    output wire        viol_early,   // early-refresh violation on this edge
    output wire        viol_dbl,     // double-refresh violation on this edge
    output wire        viol_tmo,     // timeout violation on this edge
    output wire        ew_ev         // early-warning event on this edge
);

    localparam [1:0] RES_ACCEPT = 2'b01;
    localparam [1:0] RES_EARLY  = 2'b10;
    localparam [1:0] RES_DOUBLE = 2'b11;

    // COUNT is 0.
    wire        zero;

    // COUNT minus one.
    wire [11:0] cnt_dec;

    // COUNT is above the active window value.
    wire        above_win;

    // Refresh request accepted on this edge.
    wire        rf_acc;

    // Outcome code of a refresh request on this edge.
    reg  [1:0]  res_now;

    assign zero      = (cnt == 12'd0);
    assign cnt_dec   = cnt - 12'd1;
    assign above_win = (cnt > win_act);

    //--------------------------------------------------------------------------
    // Refresh judgement.
    //--------------------------------------------------------------------------
    assign rf_dbl     = refresh_req & rfp;
    assign viol_dbl   = rf_dbl & dblv;
    assign viol_early = refresh_req & ~rfp & above_win;
    assign rf_acc     = refresh_req & ~rfp & ~above_win;

    always @(*) begin
        if (rfp) begin
            res_now = RES_DOUBLE;
        end else if (above_win) begin
            res_now = RES_EARLY;
        end else begin
            res_now = RES_ACCEPT;
        end
    end

    //--------------------------------------------------------------------------
    // Tick-edge events.
    //--------------------------------------------------------------------------
    assign viol_tmo = tick & ~rfp & zero;
    assign ew_ev    = tick & ~rfp & ~zero & (cnt_dec == ewv_act);

    //--------------------------------------------------------------------------
    // Counter register.
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cnt <= 12'hFFF;
        end else if (start_ev) begin
            cnt <= rld_act;
        end else if (tick) begin
            if (rfp | zero) begin
                cnt <= rld_act;
            end else begin
                cnt <= cnt_dec;
            end
        end
    end

    //--------------------------------------------------------------------------
    // Refresh pending flag.
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rfp <= 1'b0;
        end else if (tick & rfp) begin
            rfp <= 1'b0;
        end else if (rf_acc) begin
            rfp <= 1'b1;
        end
    end

    //--------------------------------------------------------------------------
    // Refresh capture.
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cap_val <= 12'd0;
            cap_res <= 2'b00;
        end else if (refresh_req) begin
            cap_val <= cnt;
            cap_res <= res_now;
        end
    end

endmodule


//==============================================================================
// wdt_viol
//
// Violation recording.
//
//   REQ   : set on every violation edge; cleared by writing 1 to RCAUSE[8].
//           Drives rst_req_o directly.
//   TMO   : set on a timeout violation;          W1C RCAUSE[0]
//   EARLY : set on an early-refresh violation;   W1C RCAUSE[1]
//   DBL   : set on a double-refresh violation;   W1C RCAUSE[2]
//   MULT  : set on a violation edge while REQ was already 1;  W1C RCAUSE[3]
//
// A hardware set wins over a software clear on the same edge.
//==============================================================================
module wdt_viol (
    input  wire       clk,         // PCLK
    input  wire       rst_n,       // PRESETn
    input  wire       viol_tmo,    // timeout violation on this edge
    input  wire       viol_early,  // early-refresh violation on this edge
    input  wire       viol_dbl,    // double-refresh violation on this edge
    input  wire       clr_wr,      // write edge of an RCAUSE write
    input  wire [8:0] clr_data,    // PWDATA[8:0] of that write
    output reg        req,         // RCAUSE.REQ, drives rst_req_o
    output reg        c_tmo,       // RCAUSE.TMO
    output reg        c_early,     // RCAUSE.EARLY
    output reg        c_dbl,       // RCAUSE.DBL
    output reg        c_mult       // RCAUSE.MULT
);

    // Any violation on this edge.
    wire viol;

    assign viol = viol_tmo | viol_early | viol_dbl;

    //--------------------------------------------------------------------------
    // Reset request.
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            req <= 1'b0;
        end else if (viol) begin
            req <= 1'b1;
        end else if (clr_wr & clr_data[8]) begin
            req <= 1'b0;
        end
    end

    //--------------------------------------------------------------------------
    // Cause bits.
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            c_tmo <= 1'b0;
        end else if (viol_tmo) begin
            c_tmo <= 1'b1;
        end else if (clr_wr & clr_data[0]) begin
            c_tmo <= 1'b0;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            c_early <= 1'b0;
        end else if (viol_early) begin
            c_early <= 1'b1;
        end else if (clr_wr & clr_data[1]) begin
            c_early <= 1'b0;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            c_dbl <= 1'b0;
        end else if (viol_dbl) begin
            c_dbl <= 1'b1;
        end else if (clr_wr & clr_data[2]) begin
            c_dbl <= 1'b0;
        end
    end

    //--------------------------------------------------------------------------
    // Multiple-violation flag: a violation while the request is still held.
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            c_mult <= 1'b0;
        end else if (viol & req) begin
            c_mult <= 1'b1;
        end else if (clr_wr & clr_data[3]) begin
            c_mult <= 1'b0;
        end
    end

endmodule


//==============================================================================
// wdt_irq
//
// Interrupt flags and the registered interrupt output.
//
//   IFLAG[0] EWIF   : early-warning event
//   IFLAG[1] DRIF   : double refresh
//   IFLAG[2] KEYERR : KEY write with a value that is none of the four keys
//   IFLAG[3] WRERR  : rejected write to a protected register
//
// Each flag sets on its event edge and clears on the write edge of an IFLAG
// write with a 1 in its position; the set wins on the same edge.  IEN is a
// plain read/write mask.  IRQ is a register that takes OR(IFLAG AND IEN) on
// every edge.
//==============================================================================
module wdt_irq (
    input  wire       clk,         // PCLK
    input  wire       rst_n,       // PRESETn
    input  wire       set_ew,      // early-warning event
    input  wire       set_dr,      // double refresh
    input  wire       set_key,     // bad key
    input  wire       set_wr,      // rejected protected write
    input  wire       flag_wr,     // write edge of an IFLAG write
    input  wire       ien_wr,      // write edge of an IEN write
    input  wire [3:0] wdata,       // PWDATA[3:0]
    output reg  [3:0] iflag,       // IFLAG
    output reg  [3:0] ien,         // IEN
    output reg        irq          // IRQ
);

    // Flags set by hardware on this edge.
    wire [3:0] set_vec;

    // Flags cleared by software on this edge.
    wire [3:0] clr_vec;

    assign set_vec = {set_wr, set_key, set_dr, set_ew};
    assign clr_vec = flag_wr ? wdata : 4'b0000;

    //--------------------------------------------------------------------------
    // Interrupt flags.
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            iflag <= 4'b0000;
        end else begin
            iflag <= set_vec | (iflag & ~clr_vec);
        end
    end

    //--------------------------------------------------------------------------
    // Interrupt enables.
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ien <= 4'b0000;
        end else if (ien_wr) begin
            ien <= wdata;
        end
    end

    //--------------------------------------------------------------------------
    // Registered interrupt output.
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            irq <= 1'b0;
        end else begin
            irq <= |(iflag & ien);
        end
    end

endmodule


//==============================================================================
// wdt_regs
//
// APB register file.
//
// Decode: PADDR[11:2] selects the word; PADDR[31:12] and PADDR[1:0] are not
// decoded.  A write happens on the edge that ends a cycle with PSEL = 1,
// PENABLE = 1 and PWRITE = 1.  PRDATA is combinational from PADDR and the
// register contents in every cycle.
//
// Word  Offset  Register
//   0   0x00    KEY     (write only, reads 0)
//   1   0x04    CTRL    protected, immediate
//   2   0x08    PRESC   protected, shadowed (PVU)
//   3   0x0C    RELOAD  protected, shadowed (RVU)
//   4   0x10    WINDOW  protected, shadowed (WVU)
//   5   0x14    EWARN   protected, shadowed (EVU)
//   6   0x18    STATUS  read only
//   7   0x1C    COUNT   read only
//   8   0x20    IFLAG   write 1 to clear
//   9   0x24    IEN     read / write
//  10   0x28    RCAUSE  write 1 to clear
//  11   0x2C    RFCAP   read only
//  12   0x30    ID      read only
//
// Protection: a write to CTRL is accepted only when UNLK = 1.  A write to
// PRESC, RELOAD, WINDOW or EWARN is accepted only when UNLK = 1 and that
// register's busy flag is 0.  Every other write to these five registers is
// rejected: it changes nothing and raises IFLAG.WRERR.
//==============================================================================
module wdt_regs (
    input  wire        clk,          // PCLK
    input  wire        rst_n,        // PRESETn
    // APB
    input  wire        psel,
    input  wire        penable,
    input  wire        pwrite,
    input  wire [9:0]  paddr_w,      // PADDR[11:2]
    input  wire [31:0] pwdata,
    output reg  [31:0] prdata,
    // State for protection checks and read-back
    input  wire        run,
    input  wire        unlk,
    input  wire        frzin,
    input  wire        pvu,
    input  wire        rvu,
    input  wire        wvu,
    input  wire        evu,
    input  wire        rfp,
    input  wire [2:0]  pdiv_hold,
    input  wire [11:0] rld_hold,
    input  wire [11:0] win_hold,
    input  wire [11:0] ewv_hold,
    input  wire [11:0] win_act,
    input  wire [11:0] cnt,
    input  wire [3:0]  iflag,
    input  wire [3:0]  ien,
    input  wire        req,
    input  wire        c_tmo,
    input  wire        c_early,
    input  wire        c_dbl,
    input  wire        c_mult,
    input  wire [11:0] cap_val,
    input  wire [1:0]  cap_res,
    // Write strobes
    output wire        key_wr,
    output wire        presc_acc,
    output wire        rld_acc,
    output wire        win_acc,
    output wire        ewv_acc,
    output wire        prot_rej,
    output wire        flag_wr,
    output wire        ien_wr,
    output wire        cause_wr,
    // CTRL fields
    output reg         frzen,
    output reg         dblv
);

    localparam [9:0] A_KEY    = 10'd0;
    localparam [9:0] A_CTRL   = 10'd1;
    localparam [9:0] A_PRESC  = 10'd2;
    localparam [9:0] A_RELOAD = 10'd3;
    localparam [9:0] A_WINDOW = 10'd4;
    localparam [9:0] A_EWARN  = 10'd5;
    localparam [9:0] A_STATUS = 10'd6;
    localparam [9:0] A_COUNT  = 10'd7;
    localparam [9:0] A_IFLAG  = 10'd8;
    localparam [9:0] A_IEN    = 10'd9;
    localparam [9:0] A_RCAUSE = 10'd10;
    localparam [9:0] A_RFCAP  = 10'd11;
    localparam [9:0] A_ID     = 10'd12;

    localparam [31:0] ID_VALUE = 32'h5744_0102;

    // APB write on this edge.
    wire wr;

    // Raw writes to the protected registers.
    wire ctrl_wr;
    wire presc_wr;
    wire rld_wr;
    wire win_wr;
    wire ewv_wr;

    // Accepted CTRL write.
    wire ctrl_acc;

    // Window open: RUN = 1 and COUNT at or below the active window value.
    wire wopen;

    assign wr       = psel & penable & pwrite;

    assign key_wr   = wr & (paddr_w == A_KEY);
    assign ctrl_wr  = wr & (paddr_w == A_CTRL);
    assign presc_wr = wr & (paddr_w == A_PRESC);
    assign rld_wr   = wr & (paddr_w == A_RELOAD);
    assign win_wr   = wr & (paddr_w == A_WINDOW);
    assign ewv_wr   = wr & (paddr_w == A_EWARN);
    assign flag_wr  = wr & (paddr_w == A_IFLAG);
    assign ien_wr   = wr & (paddr_w == A_IEN);
    assign cause_wr = wr & (paddr_w == A_RCAUSE);

    //--------------------------------------------------------------------------
    // Lock and busy checks.
    //--------------------------------------------------------------------------
    assign ctrl_acc  = ctrl_wr  & unlk;
    assign presc_acc = presc_wr & unlk & ~pvu;
    assign rld_acc   = rld_wr   & unlk & ~rvu;
    assign win_acc   = win_wr   & unlk & ~wvu;
    assign ewv_acc   = ewv_wr   & unlk & ~evu;

    assign prot_rej  = (ctrl_wr  & ~ctrl_acc)
                     | (presc_wr & ~presc_acc)
                     | (rld_wr   & ~rld_acc)
                     | (win_wr   & ~win_acc)
                     | (ewv_wr   & ~ewv_acc);

    //--------------------------------------------------------------------------
    // CTRL register (protected, takes effect from the edge after the write).
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            frzen <= 1'b0;
            dblv  <= 1'b0;
        end else if (ctrl_acc) begin
            frzen <= pwdata[0];
            dblv  <= pwdata[1];
        end
    end

    //--------------------------------------------------------------------------
    // Window-open status.
    //--------------------------------------------------------------------------
    assign wopen = run & (cnt <= win_act);

    //--------------------------------------------------------------------------
    // Read-data multiplexer.  Unmapped words and reserved bits read 0.
    //--------------------------------------------------------------------------
    always @(*) begin
        case (paddr_w)
            A_KEY:    prdata = 32'h0000_0000;
            A_CTRL:   prdata = {30'd0, dblv, frzen};
            A_PRESC:  prdata = {29'd0, pdiv_hold};
            A_RELOAD: prdata = {20'd0, rld_hold};
            A_WINDOW: prdata = {20'd0, win_hold};
            A_EWARN:  prdata = {20'd0, ewv_hold};
            A_STATUS: prdata = {23'd0, wopen, frzin, unlk, run, rfp,
                                evu, wvu, rvu, pvu};
            A_COUNT:  prdata = {20'd0, cnt};
            A_IFLAG:  prdata = {28'd0, iflag};
            A_IEN:    prdata = {28'd0, ien};
            A_RCAUSE: prdata = {23'd0, req, 4'd0, c_mult, c_dbl, c_early, c_tmo};
            A_RFCAP:  prdata = {18'd0, cap_res, cap_val};
            A_ID:     prdata = ID_VALUE;
            default:  prdata = 32'h0000_0000;
        endcase
    end

endmodule


//==============================================================================
// gen_wdt : top level
//==============================================================================
module gen_wdt (
    // APB3 slave
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    input  wire [31:0] PADDR,
    input  wire [31:0] PWDATA,
    output wire [31:0] PRDATA,
    output wire        PREADY,
    // Interrupt
    output wire        IRQ,
    // Device pins
    output wire        rst_req_o,
    input  wire        freeze_i
);

    //--------------------------------------------------------------------------
    // Interconnect.
    //--------------------------------------------------------------------------

    // Key interface.
    wire        key_wr;
    wire        run;
    wire        unlk;
    wire        start_ev;
    wire        refresh_req;
    wire        bad_key;

    // Freeze path.
    wire        frzin;
    wire        frzen;
    wire        halt;

    // CTRL.
    wire        dblv;

    // Prescaler.
    wire        tick;

    // Shadowed fields.
    wire        xfer_ok;
    wire        presc_acc;
    wire        rld_acc;
    wire        win_acc;
    wire        ewv_acc;
    wire [2:0]  pdiv_hold;
    wire [2:0]  pdiv_act;
    wire        pvu;
    wire [11:0] rld_hold;
    wire [11:0] rld_act;
    wire        rvu;
    wire [11:0] win_hold;
    wire [11:0] win_act;
    wire        wvu;
    wire [11:0] ewv_hold;
    wire [11:0] ewv_act;
    wire        evu;

    // Counter.
    wire [11:0] cnt;
    wire        rfp;
    wire [11:0] cap_val;
    wire [1:0]  cap_res;
    wire        rf_dbl;
    wire        viol_early;
    wire        viol_dbl;
    wire        viol_tmo;
    wire        ew_ev;

    // Violations.
    wire        cause_wr;
    wire        req;
    wire        c_tmo;
    wire        c_early;
    wire        c_dbl;
    wire        c_mult;

    // Interrupts.
    wire        prot_rej;
    wire        flag_wr;
    wire        ien_wr;
    wire [3:0]  iflag;
    wire [3:0]  ien;
    wire        irq;

    //--------------------------------------------------------------------------
    // Fixed outputs.
    //--------------------------------------------------------------------------
    assign PREADY    = 1'b1;
    assign IRQ       = irq;
    assign rst_req_o = req;

    //--------------------------------------------------------------------------
    // Halt condition and transfer opportunity for the shadowed fields.
    //--------------------------------------------------------------------------
    assign halt    = frzen & frzin;
    assign xfer_ok = ~run | tick;

    //--------------------------------------------------------------------------
    // APB register file.
    //--------------------------------------------------------------------------
    wdt_regs u_regs (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .psel       (PSEL),
        .penable    (PENABLE),
        .pwrite     (PWRITE),
        .paddr_w    (PADDR[11:2]),
        .pwdata     (PWDATA),
        .prdata     (PRDATA),
        .run        (run),
        .unlk       (unlk),
        .frzin      (frzin),
        .pvu        (pvu),
        .rvu        (rvu),
        .wvu        (wvu),
        .evu        (evu),
        .rfp        (rfp),
        .pdiv_hold  (pdiv_hold),
        .rld_hold   (rld_hold),
        .win_hold   (win_hold),
        .ewv_hold   (ewv_hold),
        .win_act    (win_act),
        .cnt        (cnt),
        .iflag      (iflag),
        .ien        (ien),
        .req        (req),
        .c_tmo      (c_tmo),
        .c_early    (c_early),
        .c_dbl      (c_dbl),
        .c_mult     (c_mult),
        .cap_val    (cap_val),
        .cap_res    (cap_res),
        .key_wr     (key_wr),
        .presc_acc  (presc_acc),
        .rld_acc    (rld_acc),
        .win_acc    (win_acc),
        .ewv_acc    (ewv_acc),
        .prot_rej   (prot_rej),
        .flag_wr    (flag_wr),
        .ien_wr     (ien_wr),
        .cause_wr   (cause_wr),
        .frzen      (frzen),
        .dblv       (dblv)
    );

    //--------------------------------------------------------------------------
    // Key interface.
    //--------------------------------------------------------------------------
    wdt_keyif u_keyif (
        .clk         (PCLK),
        .rst_n       (PRESETn),
        .key_wr      (key_wr),
        .key         (PWDATA[15:0]),
        .run         (run),
        .unlk        (unlk),
        .start_ev    (start_ev),
        .refresh_req (refresh_req),
        .bad_key     (bad_key)
    );

    //--------------------------------------------------------------------------
    // Freeze input synchronizer.
    //--------------------------------------------------------------------------
    wdt_sync2 u_frz_sync (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .d     (freeze_i),
        .q     (frzin)
    );

    //--------------------------------------------------------------------------
    // Prescaler.
    //--------------------------------------------------------------------------
    wdt_presc u_presc (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .run   (run),
        .halt  (halt),
        .pdiv  (pdiv_act),
        .tick  (tick)
    );

    //--------------------------------------------------------------------------
    // Shadowed configuration fields.
    //--------------------------------------------------------------------------
    wdt_shadow #(.W(3), .RV(3'd7)) u_sh_presc (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .wr_acc  (presc_acc),
        .wdata   (PWDATA[2:0]),
        .xfer_ok (xfer_ok),
        .hold    (pdiv_hold),
        .act     (pdiv_act),
        .busy    (pvu)
    );

    wdt_shadow #(.W(12), .RV(12'hFFF)) u_sh_reload (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .wr_acc  (rld_acc),
        .wdata   (PWDATA[11:0]),
        .xfer_ok (xfer_ok),
        .hold    (rld_hold),
        .act     (rld_act),
        .busy    (rvu)
    );

    wdt_shadow #(.W(12), .RV(12'hFFF)) u_sh_window (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .wr_acc  (win_acc),
        .wdata   (PWDATA[11:0]),
        .xfer_ok (xfer_ok),
        .hold    (win_hold),
        .act     (win_act),
        .busy    (wvu)
    );

    wdt_shadow #(.W(12), .RV(12'h000)) u_sh_ewarn (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .wr_acc  (ewv_acc),
        .wdata   (PWDATA[11:0]),
        .xfer_ok (xfer_ok),
        .hold    (ewv_hold),
        .act     (ewv_act),
        .busy    (evu)
    );

    //--------------------------------------------------------------------------
    // Down-counter and refresh judgement.
    //--------------------------------------------------------------------------
    wdt_counter u_counter (
        .clk         (PCLK),
        .rst_n       (PRESETn),
        .start_ev    (start_ev),
        .tick        (tick),
        .refresh_req (refresh_req),
        .dblv        (dblv),
        .rld_act     (rld_act),
        .win_act     (win_act),
        .ewv_act     (ewv_act),
        .cnt         (cnt),
        .rfp         (rfp),
        .cap_val     (cap_val),
        .cap_res     (cap_res),
        .rf_dbl      (rf_dbl),
        .viol_early  (viol_early),
        .viol_dbl    (viol_dbl),
        .viol_tmo    (viol_tmo),
        .ew_ev       (ew_ev)
    );

    //--------------------------------------------------------------------------
    // Violation recording and reset request.
    //--------------------------------------------------------------------------
    wdt_viol u_viol (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .viol_tmo   (viol_tmo),
        .viol_early (viol_early),
        .viol_dbl   (viol_dbl),
        .clr_wr     (cause_wr),
        .clr_data   (PWDATA[8:0]),
        .req        (req),
        .c_tmo      (c_tmo),
        .c_early    (c_early),
        .c_dbl      (c_dbl),
        .c_mult     (c_mult)
    );

    //--------------------------------------------------------------------------
    // Interrupt flags and IRQ.
    //--------------------------------------------------------------------------
    wdt_irq u_irq (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .set_ew  (ew_ev),
        .set_dr  (rf_dbl),
        .set_key (bad_key),
        .set_wr  (prot_rej),
        .flag_wr (flag_wr),
        .ien_wr  (ien_wr),
        .wdata   (PWDATA[3:0]),
        .iflag   (iflag),
        .ien     (ien),
        .irq     (irq)
    );

endmodule
