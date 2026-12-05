//=============================================================================
// File        : gen_r12_opus.v
// Top module  : gen_wdt
//
// Description : Windowed watchdog timer with a key-protected APB3 register
//               interface.
//
//               - 12-bit down-counter clocked by a prescaled tick derived
//                 from PCLK (divide by PR + 1, PR = 0 .. 255).
//               - KEY register with START, UNLOCK, REFRESH and RELOCK key
//                 values. Configuration registers are writable only inside
//                 a 64-cycle unlock window opened by the UNLOCK key.
//               - PR, RLR, WINR and EWR are double-buffered: a write loads
//                 a pending copy and raises a busy flag; the pending copy
//                 becomes active at the next update point (a prescaler tick
//                 while running, or the next cycle while stopped).
//               - Refreshes are window-checked against WINR and are applied
//                 at the next tick (refresh pending). A refresh outside the
//                 window and a refresh while one is already pending are
//                 faults; each fault sets an interrupt flag and, when
//                 enabled in CFG, raises a reset request.
//               - Early-warning interrupt when the counter decrements to EWR.
//               - Reset request output with a 16-cycle minimum hold that is
//                 released by software, and a sticky reset-cause register.
//               - Debug freeze input (synchronized) that suspends counting.
//
// Clocking    : one clock (PCLK), asynchronous active-low reset (PRESETn).
//
// Modules     :
//   gen_wdt          top level: APB3 slave, address decode, CFG register,
//                    read-data multiplexer, sub-block interconnect
//   gen_wdt_sync2    two-flop synchronizer for the debug freeze input
//   gen_wdt_keyctl   key decoder, unlock window timer, protection checks
//   gen_wdt_shadow   pending/active register pair with busy flag
//   gen_wdt_core     prescaler, 12-bit down-counter, refresh pending,
//                    timeout and early-warning detection
//   gen_wdt_rstctl   reset-cause register and reset-request output
//   gen_wdt_irq      interrupt flags, interrupt enables and IRQ output
//=============================================================================


//=============================================================================
// gen_wdt_sync2
//   Two-stage synchronizer. The value of d sampled at rising edge k is
//   presented on q from rising edge k+1 onward (until edge k+2).
//=============================================================================
module gen_wdt_sync2 (
  input  wire clk,
  input  wire rst_n,
  input  wire d,
  output wire q
);

  reg meta_q;
  reg sync_q;

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      meta_q <= 1'b0;
      sync_q <= 1'b0;
    end else begin
      meta_q <= d;
      sync_q <= meta_q;
    end
  end

  assign q = sync_q;

endmodule


//=============================================================================
// gen_wdt_shadow
//   Double-buffered configuration register.
//
//   A write (wr = 1) while the busy flag is clear stores wdata into the
//   pending copy and sets busy. While busy is set, further writes are
//   ignored. In a cycle where busy is set and the update point input (upd)
//   is high, the pending copy is moved to the active copy and busy clears.
//   Only the active copy is visible to software and to the counter logic.
//=============================================================================
module gen_wdt_shadow #(
  parameter         W   = 12,
  parameter [W-1:0] RST = {W{1'b1}}
) (
  input  wire         clk,
  input  wire         rst_n,
  input  wire         wr,       // accepted write strobe
  input  wire [W-1:0] wdata,    // write data
  input  wire         upd,      // update point in this cycle
  output reg  [W-1:0] active,   // value in effect
  output reg          busy      // update in progress
);

  reg [W-1:0] pend;

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      pend   <= RST;
      active <= RST;
      busy   <= 1'b0;
    end else if (busy) begin
      // Update in progress: writes are ignored until the transfer.
      if (upd) begin
        active <= pend;
        busy   <= 1'b0;
      end
    end else if (wr) begin
      pend <= wdata;
      busy <= 1'b1;
    end
  end

endmodule


//=============================================================================
// gen_wdt_keyctl
//   Key decoder and register write protection.
//
//   key_wr  : APB write to the KEY register in this cycle
//   key_val : PWDATA[15:0] of that write
//   prot_wr : APB write to one of the protected registers in this cycle
//
//   UNLOCK opens a window of UWIN_LEN cycles during which protected
//   registers can be written. RELOCK and any unrecognised key value close
//   the window immediately. When cfg_lock is set, UNLOCK is no longer a
//   recognised key value.
//=============================================================================
module gen_wdt_keyctl #(
  parameter [15:0] KEY_START   = 16'hC3C3,
  parameter [15:0] KEY_UNLOCK  = 16'h5A5A,
  parameter [15:0] KEY_REFRESH = 16'hA5A5,
  parameter [15:0] KEY_RELOCK  = 16'h3C3C,
  parameter        UWIN_W      = 6           // window = 2**UWIN_W cycles
) (
  input  wire        clk,
  input  wire        rst_n,
  input  wire        key_wr,
  input  wire [15:0] key_val,
  input  wire        prot_wr,
  input  wire        cfg_lock,
  output wire        k_start,     // START key written
  output wire        k_refresh,   // REFRESH key written
  output wire        prot_ok,     // protected write permitted (unlocked)
  output wire        viol,        // key violation in this cycle
  output reg         unlocked     // unlock window open
);

  reg  [UWIN_W-1:0] ucnt;

  wire is_start   = (key_val == KEY_START);
  wire is_unlock  = (key_val == KEY_UNLOCK) & ~cfg_lock;
  wire is_refresh = (key_val == KEY_REFRESH);
  wire is_relock  = (key_val == KEY_RELOCK);
  wire is_known   = is_start | is_unlock | is_refresh | is_relock;

  wire k_unlock   = key_wr & is_unlock;
  wire k_relock   = key_wr & is_relock;
  wire k_bad      = key_wr & ~is_known;

  assign k_start   = key_wr & is_start;
  assign k_refresh = key_wr & is_refresh;
  assign prot_ok   = prot_wr & unlocked;
  assign viol      = k_bad | (prot_wr & ~unlocked);

  // Unlock window: opened by UNLOCK for 2**UWIN_W cycles, closed early by
  // RELOCK or by an unrecognised key value.
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      unlocked <= 1'b0;
      ucnt     <= {UWIN_W{1'b0}};
    end else if (k_unlock) begin
      unlocked <= 1'b1;
      ucnt     <= {UWIN_W{1'b1}};
    end else if (k_relock | k_bad) begin
      unlocked <= 1'b0;
      ucnt     <= {UWIN_W{1'b0}};
    end else if (unlocked) begin
      if (ucnt == {UWIN_W{1'b0}})
        unlocked <= 1'b0;
      else
        ucnt <= ucnt - {{(UWIN_W-1){1'b0}}, 1'b1};
    end
  end

endmodule


//=============================================================================
// gen_wdt_core
//   Prescaler and 12-bit down-counter.
//
//   A counting cycle is a cycle with running = 1 and frozen = 0. The
//   prescaler count advances on counting cycles and wraps to zero after
//   reaching the active prescaler value; the wrap cycle is a tick. On a tick
//   the counter is reloaded (refresh pending or timeout) or decremented.
//=============================================================================
module gen_wdt_core (
  input  wire        clk,
  input  wire        rst_n,
  input  wire        start,      // accepted START (watchdog stopped)
  input  wire        refresh,    // accepted refresh: set refresh pending
  input  wire        frozen,     // counting suspended
  input  wire [7:0]  psc,        // active prescaler value
  input  wire [11:0] rld,        // active reload value
  input  wire [11:0] ewv,        // active early-warning value
  output reg         running,    // watchdog started
  output reg  [11:0] cnt,        // down-counter
  output reg         rfp,        // refresh pending
  output wire        tick,       // tick in this cycle
  output wire        timeout,    // timeout in this cycle
  output wire        ew_hit      // counter decrements to EWR in this cycle
);

  reg  [7:0]  pcnt;

  wire        counting = running & ~frozen;
  wire        pwrap    = (pcnt == psc);
  wire        cnt_zero = (cnt == 12'd0);
  wire [11:0] cnt_dec  = cnt - 12'd1;

  assign tick    = counting & pwrap;
  assign timeout = tick & ~rfp & cnt_zero;
  assign ew_hit  = tick & ~rfp & ~cnt_zero & (cnt_dec == ewv);

  // ---------------------------------------------------------------------
  // Running flag: set by START, cleared only by PRESETn.
  // ---------------------------------------------------------------------
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n)
      running <= 1'b0;
    else if (start)
      running <= 1'b1;
  end

  // ---------------------------------------------------------------------
  // Prescaler count.
  // ---------------------------------------------------------------------
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      pcnt <= 8'd0;
    end else if (start) begin
      pcnt <= 8'd0;
    end else if (counting) begin
      if (pwrap)
        pcnt <= 8'd0;
      else
        pcnt <= pcnt + 8'd1;
    end
  end

  // ---------------------------------------------------------------------
  // Down-counter.
  //   tick & refresh pending : reload
  //   tick & counter is zero : reload (timeout)
  //   tick otherwise         : decrement
  // ---------------------------------------------------------------------
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      cnt <= 12'hFFF;
    end else if (start) begin
      cnt <= rld;
    end else if (tick) begin
      if (rfp | cnt_zero)
        cnt <= rld;
      else
        cnt <= cnt_dec;
    end
  end

  // ---------------------------------------------------------------------
  // Refresh pending: set by an accepted refresh, cleared by the tick that
  // applies it. The two cannot coincide (an accepted refresh requires the
  // flag to be clear).
  // ---------------------------------------------------------------------
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n)
      rfp <= 1'b0;
    else if (tick & rfp)
      rfp <= 1'b0;
    else if (refresh)
      rfp <= 1'b1;
  end

endmodule


//=============================================================================
// gen_wdt_rstctl
//   Reset-cause register and reset-request output.
//
//   Cause bits [3:0] = {KEY, DBL, EARLY, TMO}. Each sets when its event
//   occurs and stays set until software writes 1 to it (set wins over the
//   clear). Any event raises rst_req and restarts the minimum hold time.
//   Software releases rst_req by writing 1 to the release bit once the hold
//   time has elapsed; earlier releases are ignored.
//=============================================================================
module gen_wdt_rstctl #(
  parameter [3:0] HOLD = 4'd15
) (
  input  wire       clk,
  input  wire       rst_n,
  input  wire       ev_tmo,     // counter timeout
  input  wire       ev_early,   // early refresh with ERST = 1
  input  wire       ev_dbl,     // double refresh with DRST = 1
  input  wire       ev_key,     // key violation with KRST = 1
  input  wire       wr,         // APB write to RSTSR in this cycle
  input  wire [3:0] wclr,       // PWDATA[3:0]: cause bits to clear
  input  wire       wrel,       // PWDATA[8]: release request
  output reg  [3:0] cause,      // sticky reset-cause bits
  output reg        rst_req     // reset request output
);

  reg  [3:0] hold;

  wire [3:0] cause_set = {ev_key, ev_dbl, ev_early, ev_tmo};
  wire [3:0] cause_clr = wr ? wclr : 4'b0000;
  wire       any_ev    = |cause_set;
  wire       rel_ok    = wr & wrel & (hold == 4'd0);

  // Sticky cause bits: write-1-to-clear, set has priority.
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n)
      cause <= 4'b0000;
    else
      cause <= (cause & ~cause_clr) | cause_set;
  end

  // Reset request with minimum hold time.
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      rst_req <= 1'b0;
      hold    <= 4'd0;
    end else if (any_ev) begin
      rst_req <= 1'b1;
      hold    <= HOLD;
    end else begin
      if (hold != 4'd0)
        hold <= hold - 4'd1;
      if (rel_ok)
        rst_req <= 1'b0;
    end
  end

endmodule


//=============================================================================
// gen_wdt_irq
//   Interrupt flags (write-1-to-clear, set wins), interrupt enables and the
//   registered interrupt output.
//
//   Flag bits [3:0] = {KEYF, DBLF, EARLYF, EWF}.
//=============================================================================
module gen_wdt_irq (
  input  wire       clk,
  input  wire       rst_n,
  input  wire       set_ew,     // early warning
  input  wire       set_early,  // refresh outside the window
  input  wire       set_dbl,    // refresh while a refresh is pending
  input  wire       set_key,    // key violation
  input  wire       ier_wr,     // APB write to IER
  input  wire       ifr_wr,     // APB write to IFR
  input  wire [3:0] wdata,      // PWDATA[3:0]
  output reg  [3:0] ier,
  output reg  [3:0] ifr,
  output reg        irq
);

  wire [3:0] flag_set = {set_key, set_dbl, set_early, set_ew};
  wire [3:0] flag_clr = ifr_wr ? wdata : 4'b0000;

  // Interrupt enables.
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n)
      ier <= 4'b0000;
    else if (ier_wr)
      ier <= wdata;
  end

  // Interrupt flags.
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n)
      ifr <= 4'b0000;
    else
      ifr <= (ifr & ~flag_clr) | flag_set;
  end

  // Registered interrupt output: follows the enabled flags one cycle late.
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n)
      irq <= 1'b0;
    else
      irq <= |(ifr & ier);
  end

endmodule


//=============================================================================
// gen_wdt (top)
//=============================================================================
module gen_wdt (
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
  output wire        rst_req_o,
  input  wire        freeze_i
);

  // -------------------------------------------------------------------------
  // Register map: word index PADDR[11:2]
  // -------------------------------------------------------------------------
  localparam [9:0] A_KEY   = 10'h000;   // 0x000 KEY   (W)
  localparam [9:0] A_CFG   = 10'h001;   // 0x004 CFG   (RW, protected)
  localparam [9:0] A_PR    = 10'h002;   // 0x008 PR    (RW, protected, busy)
  localparam [9:0] A_RLR   = 10'h003;   // 0x00C RLR   (RW, protected, busy)
  localparam [9:0] A_WINR  = 10'h004;   // 0x010 WINR  (RW, protected, busy)
  localparam [9:0] A_EWR   = 10'h005;   // 0x014 EWR   (RW, protected, busy)
  localparam [9:0] A_SR    = 10'h006;   // 0x018 SR    (R)
  localparam [9:0] A_CNT   = 10'h007;   // 0x01C CNT   (R)
  localparam [9:0] A_IER   = 10'h008;   // 0x020 IER   (RW)
  localparam [9:0] A_IFR   = 10'h009;   // 0x024 IFR   (R/W1C)
  localparam [9:0] A_RSTSR = 10'h00A;   // 0x028 RSTSR (R/W1C)
  localparam [9:0] A_ID    = 10'h3FF;   // 0xFFC ID    (R)

  localparam [31:0] ID_VALUE = 32'h5744_0102;

  // Reset values of the double-buffered registers.
  localparam [7:0]  PR_RST   = 8'hFF;
  localparam [11:0] RLR_RST  = 12'hFFF;
  localparam [11:0] WINR_RST = 12'hFFF;
  localparam [11:0] EWR_RST  = 12'h000;

  // CFG bit positions.
  localparam CFG_FRZEN = 0;
  localparam CFG_ERST  = 1;
  localparam CFG_DRST  = 2;
  localparam CFG_KRST  = 3;
  localparam CFG_LOCK  = 4;

  // -------------------------------------------------------------------------
  // APB decode
  // -------------------------------------------------------------------------
  wire [9:0] widx   = PADDR[11:2];
  wire       apb_wr = PSEL & PENABLE & PWRITE;
  wire       apb_rd = PSEL & ~PWRITE;

  wire sel_key   = (widx == A_KEY);
  wire sel_cfg   = (widx == A_CFG);
  wire sel_pr    = (widx == A_PR);
  wire sel_rlr   = (widx == A_RLR);
  wire sel_winr  = (widx == A_WINR);
  wire sel_ewr   = (widx == A_EWR);
  wire sel_sr    = (widx == A_SR);
  wire sel_cnt   = (widx == A_CNT);
  wire sel_ier   = (widx == A_IER);
  wire sel_ifr   = (widx == A_IFR);
  wire sel_rstsr = (widx == A_RSTSR);
  wire sel_id    = (widx == A_ID);

  wire sel_prot  = sel_cfg | sel_pr | sel_rlr | sel_winr | sel_ewr;

  // Bits of the bus that the block does not decode.
  wire unused_bus = &{1'b0, PADDR[31:12], PADDR[1:0], PWDATA[31:16]};

  // -------------------------------------------------------------------------
  // Internal interconnect
  // -------------------------------------------------------------------------
  reg  [4:0]  cfg;

  wire        k_start;
  wire        k_refresh;
  wire        prot_ok;
  wire        viol;
  wire        unlocked;

  wire        running;
  wire [11:0] cnt;
  wire        rfp;
  wire        tick;
  wire        timeout;
  wire        ew_hit;

  wire [7:0]  pr_q;
  wire [11:0] rlr_q;
  wire [11:0] winr_q;
  wire [11:0] ewr_q;
  wire        pvu;
  wire        rvu;
  wire        wvu;
  wire        evu;

  wire        frz_sync;
  wire        frozen;

  wire [3:0]  cause;
  wire        rst_req;
  wire [3:0]  ier;
  wire [3:0]  ifr;
  wire        irq;

  // -------------------------------------------------------------------------
  // Debug freeze
  // -------------------------------------------------------------------------
  gen_wdt_sync2 u_frz_sync (
    .clk   (PCLK),
    .rst_n (PRESETn),
    .d     (freeze_i),
    .q     (frz_sync)
  );

  assign frozen = frz_sync & cfg[CFG_FRZEN];

  // -------------------------------------------------------------------------
  // Key handling and protection
  // -------------------------------------------------------------------------
  gen_wdt_keyctl u_keyctl (
    .clk       (PCLK),
    .rst_n     (PRESETn),
    .key_wr    (apb_wr & sel_key),
    .key_val   (PWDATA[15:0]),
    .prot_wr   (apb_wr & sel_prot),
    .cfg_lock  (cfg[CFG_LOCK]),
    .k_start   (k_start),
    .k_refresh (k_refresh),
    .prot_ok   (prot_ok),
    .viol      (viol),
    .unlocked  (unlocked)
  );

  // -------------------------------------------------------------------------
  // CFG register (protected, takes effect at the write edge, LOCK sticky)
  // -------------------------------------------------------------------------
  always @(posedge PCLK or negedge PRESETn) begin
    if (!PRESETn) begin
      cfg <= 5'b0_0010;
    end else if (prot_ok & sel_cfg) begin
      cfg[3:0]      <= PWDATA[3:0];
      cfg[CFG_LOCK] <= cfg[CFG_LOCK] | PWDATA[4];
    end
  end

  // -------------------------------------------------------------------------
  // Double-buffered configuration registers
  //   Update point: a tick while running, any cycle while stopped.
  // -------------------------------------------------------------------------
  wire upd = tick | ~running;

  gen_wdt_shadow #(.W(8), .RST(PR_RST)) u_pr (
    .clk    (PCLK),
    .rst_n  (PRESETn),
    .wr     (prot_ok & sel_pr),
    .wdata  (PWDATA[7:0]),
    .upd    (upd),
    .active (pr_q),
    .busy   (pvu)
  );

  gen_wdt_shadow #(.W(12), .RST(RLR_RST)) u_rlr (
    .clk    (PCLK),
    .rst_n  (PRESETn),
    .wr     (prot_ok & sel_rlr),
    .wdata  (PWDATA[11:0]),
    .upd    (upd),
    .active (rlr_q),
    .busy   (rvu)
  );

  gen_wdt_shadow #(.W(12), .RST(WINR_RST)) u_winr (
    .clk    (PCLK),
    .rst_n  (PRESETn),
    .wr     (prot_ok & sel_winr),
    .wdata  (PWDATA[11:0]),
    .upd    (upd),
    .active (winr_q),
    .busy   (wvu)
  );

  gen_wdt_shadow #(.W(12), .RST(EWR_RST)) u_ewr (
    .clk    (PCLK),
    .rst_n  (PRESETn),
    .wr     (prot_ok & sel_ewr),
    .wdata  (PWDATA[11:0]),
    .upd    (upd),
    .active (ewr_q),
    .busy   (evu)
  );

  // -------------------------------------------------------------------------
  // Start and refresh evaluation
  // -------------------------------------------------------------------------
  wire start_ok  = k_start & ~running;
  wire rf_try    = k_refresh & running;
  wire rf_dbl    = rf_try & rfp;
  wire rf_early  = rf_try & ~rfp & (cnt > winr_q);
  wire rf_ok     = rf_try & ~sel_sr & ~(cnt > winr_q);

  gen_wdt_core u_core (
    .clk     (PCLK),
    .rst_n   (PRESETn),
    .start   (start_ok),
    .refresh (rf_ok),
    .frozen  (frozen),
    .psc     (pr_q),
    .rld     (rlr_q),
    .ewv     (ewr_q),
    .running (running),
    .cnt     (cnt),
    .rfp     (rfp),
    .tick    (tick),
    .timeout (timeout),
    .ew_hit  (ew_hit)
  );

  // -------------------------------------------------------------------------
  // Reset request and reset cause
  // -------------------------------------------------------------------------
  gen_wdt_rstctl u_rstctl (
    .clk      (PCLK),
    .rst_n    (PRESETn),
    .ev_tmo   (timeout),
    .ev_early (rf_early & cfg[CFG_ERST]),
    .ev_dbl   (rf_dbl & cfg[CFG_DRST]),
    .ev_key   (viol & cfg[CFG_KRST]),
    .wr       (apb_wr & sel_rstsr),
    .wclr     (PWDATA[3:0]),
    .wrel     (PWDATA[8]),
    .cause    (cause),
    .rst_req  (rst_req)
  );

  // -------------------------------------------------------------------------
  // Interrupts
  // -------------------------------------------------------------------------
  gen_wdt_irq u_irq (
    .clk       (PCLK),
    .rst_n     (PRESETn),
    .set_ew    (ew_hit),
    .set_early (rf_early),
    .set_dbl   (rf_dbl),
    .set_key   (viol),
    .ier_wr    (apb_wr & sel_ier),
    .ifr_wr    (apb_wr & sel_ifr),
    .wdata     (PWDATA[3:0]),
    .ier       (ier),
    .ifr       (ifr),
    .irq       (irq)
  );

  // -------------------------------------------------------------------------
  // Read data
  // -------------------------------------------------------------------------
  wire [31:0] sr_val = {24'd0,
                        frozen,      // [7] FRZ
                        rfp,         // [6] RFP
                        unlocked,    // [5] UNLK
                        running,     // [4] RUN
                        evu,         // [3] EVU
                        wvu,         // [2] WVU
                        rvu,         // [1] RVU
                        pvu};        // [0] PVU

  reg [31:0] rdata;

  always @(*) begin
    rdata = 32'd0;
    if (sel_cfg)   rdata = {27'd0, cfg};
    if (sel_pr)    rdata = {24'd0, pr_q};
    if (sel_rlr)   rdata = {20'd0, rlr_q};
    if (sel_winr)  rdata = {20'd0, winr_q};
    if (sel_ewr)   rdata = {20'd0, ewr_q};
    if (sel_sr)    rdata = sr_val;
    if (sel_cnt)   rdata = {20'd0, cnt};
    if (sel_ier)   rdata = {28'd0, ier};
    if (sel_ifr)   rdata = {28'd0, ifr};
    if (sel_rstsr) rdata = {23'd0, rst_req, 4'd0, cause};
    if (sel_id)    rdata = ID_VALUE;
  end

  assign PRDATA    = apb_rd ? rdata : 32'd0;
  assign PREADY    = 1'b1;
  assign IRQ       = irq;
  assign rst_req_o = rst_req;

endmodule
