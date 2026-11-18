// =============================================================================
// File    : gen_r3_opus.v
// Top     : gen_timer
// Purpose : 32-bit general-purpose timer with a 16-bit buffered prescaler,
//           edge- and center-aligned counting, an 8-bit repetition counter,
//           a slave mode controller (reset, gated, trigger, external clock
//           and three quadrature encoder modes), four capture / compare
//           channels with OCREF clear and counter reset on capture,
//           preloaded output control applied at a commutation event,
//           complementary output pairs with dead-time insertion, a break
//           input with main / automatic output enable, and an APB3 slave.
//
// Modules in this file
//   gen_timer     top level: APB decode, register read-back, CCER, IER, the
//                 update / trigger / transition-error flags, registered IRQ,
//                 instances of the blocks below
//   gtm_timebase  CTRL, CNT, PSC, ARR and RCR registers, prescaler counter,
//                 active prescaler and auto-reload values, 32-bit counter,
//                 direction, repetition counter, update event, one-pulse
//                 mode, sample divider shared by filters and dead time
//   gtm_slave     SMCR register, trigger level and its edge detector, slave
//                 mode decode, quadrature encoder interface, OCREF clear
//                 latch
//   gtm_brk       BDTR and CTRL2 registers, break detection, main output
//                 enable, commutation event, break and commutation flags
//   gtm_infilt    one per cap_i pin: two-flop synchronizer, digital filter,
//                 edge detector
//   gtm_channel   one per channel: CCMR register, CCR register and its
//                 active (shadow) copy, active output mode, output
//                 reference, capture event prescaler, channel flags
//   gtm_outstage  one per channel pair: active output enables, dead-time
//                 unit, complementary mode, idle / off-state pin levels
//
// Register map (word offsets, PADDR[11:2] decoded, PADDR[31:12] and [1:0]
// ignored):
//   0x00 CTRL   0x04 IER    0x08 SR     0x0C EGR
//   0x10 CCMR0  0x14 CCMR1  0x18 CCMR2  0x1C CCMR3
//   0x20 CCER   0x24 CNT    0x28 PSC    0x2C ARR
//   0x30 CCR0   0x34 CCR1   0x38 CCR2   0x3C CCR3
//   0x40 RCR    0x44 SMCR   0x48 BDTR   0x4C CTRL2
//   0x50 XCR    0x54 OCNT   0x58 REP
//
// Global timing convention: every register is updated on the rising edge of
// PCLK from the values present in the cycle that ends at that edge. Nothing
// written on an edge is seen by any other logic before the next cycle.
// =============================================================================


// =============================================================================
// gtm_infilt
// -----------------------------------------------------------------------------
// One capture input pin: two-flop synchronizer, digital filter and edge
// detector.
//
//   sync2 : synchronized pin value
//   filt  : filtered level. On a sample edge it takes sync2 once sync2 has
//           differed from it on icf + 1 consecutive sample edges.
//   rise / fall : one-cycle pulses in the cycle after filt changes
// =============================================================================
module gtm_infilt (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       din,
    input  wire       smp_en,
    input  wire [3:0] icf,
    output wire       lvl,
    output wire       rise,
    output wire       fall
);

    reg       sync1;
    reg       sync2;
    reg       filt;
    reg       filt_d;
    reg [3:0] fcnt;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sync1  <= 1'b0;
            sync2  <= 1'b0;
            filt   <= 1'b0;
            filt_d <= 1'b0;
            fcnt   <= 4'd0;
        end else begin
            sync1  <= din;
            sync2  <= sync1;
            filt_d <= filt;

            if (smp_en) begin
                if (sync2 == filt) begin
                    fcnt <= 4'd0;
                end else if (fcnt >= icf) begin
                    filt <= sync2;
                    fcnt <= 4'd0;
                end else begin
                    fcnt <= fcnt + 4'd1;
                end
            end
        end
    end

    assign lvl  = filt;
    assign rise =  filt & ~filt_d;
    assign fall = ~filt &  filt_d;

endmodule


// =============================================================================
// gtm_slave
// -----------------------------------------------------------------------------
// Slave mode controller.
//
// SMCR layout
//   [2:0]  SMS  000 disabled, 001 / 010 / 011 encoder modes 1 / 2 / 3,
//               100 reset, 101 gated, 110 trigger, 111 external clock
//   [4:3]  TS   trigger source pin
//   [5]    TP   trigger polarity
//
//   trl      : trigger level = filtered level of pin TS, XOR TP
//   trld     : trl one edge late; trigger edges are trl vs trld, so a change
//              of TS or TP is seen like a pin edge
//   trg      : trigger event = trigger rising edge or software TG
//   ckp      : clock pulse into the prescaler
//   encoder  : A = pin 0 level ^ CC0P, B = pin 1 level ^ CC1P
//              pin 0 edge counts up when A != B, pin 1 edge up when A == B;
//              edges on both pins in one cycle are a transition error
//   clrl     : OCREF clear latch, set by trl, released by an update event
//   retrig   : in trigger mode a trigger event also reinitializes the counter
// =============================================================================
module gtm_slave (
    input  wire       clk,
    input  wire       rst_n,

    // register access
    input  wire [5:0] wdata,
    input  wire       wr_smcr,
    input  wire       sw_tg,

    // XCR.RETRIG: a trigger event in trigger mode also reinitializes
    input  wire       retrig,

    // filtered pin levels and the edges of pins 0 and 1
    input  wire [3:0] lvl,
    input  wire       a_rise,
    input  wire       a_fall,
    input  wire       b_rise,
    input  wire       b_fall,

    // encoder input polarity (CC0P, CC1P)
    input  wire       pol_a,
    input  wire       pol_b,

    // update event from the time base
    input  wire       uev,

    // outputs
    output wire [5:0] smcr,
    output wire       enc,        // an encoder mode is selected
    output reg        ckp,        // clock pulse into the prescaler
    output wire       trg_evt,    // trigger event in this cycle
    output wire       trg_reset,  // reinitialization request (reset mode)
    output wire       trg_start,  // CEN set request (trigger mode)
    output wire       enc_pulse,  // encoder count pulse in this cycle
    output wire       enc_down,   // its direction (1 = down)
    output wire       tif_set,    // TIF sets on the edge ending this cycle
    output wire       terr_set,   // TERR sets on the edge ending this cycle
    output reg        clrl        // OCREF clear latch
);

    // -------------------------------------------------------------------------
    // SMCR fields
    // -------------------------------------------------------------------------
    reg  [2:0] sms;
    reg  [1:0] ts;
    reg        tp;

    assign smcr = {tp, ts, sms};

    // -------------------------------------------------------------------------
    // Trigger level, edge detector and trigger event
    // -------------------------------------------------------------------------
    reg        trld;

    wire       trl      = lvl[ts] ^ tp;
    wire       trl_rise =  trl & ~trld;
    wire       trl_fall = ~trl &  trld;
    wire       trg      = trl_rise | sw_tg;

    assign trg_evt = trg;

    // -------------------------------------------------------------------------
    // Slave mode decode
    // -------------------------------------------------------------------------
    wire       m_reset  = (sms == 3'b100);
    wire       m_gated  = (sms == 3'b101);
    wire       m_trig   = (sms == 3'b110);
    wire       m_ext    = (sms == 3'b111);

    assign enc       = ~sms[2] & (sms[1:0] != 2'b00);
    // reset mode, or trigger mode with retrigger: restart on the trigger
    assign trg_reset = (m_reset | (m_trig & retrig)) & trg;
    assign trg_start = m_trig  & trg;

    // gated mode reports both edges of the gate, the edge-triggered modes
    // report trigger events, every mode reports a software trigger
    assign tif_set   = sw_tg
                     | ((m_reset | m_trig | m_ext) & trl_rise)
                     | (m_gated & (trl_rise | trl_fall));

    // -------------------------------------------------------------------------
    // Quadrature encoder interface
    // -------------------------------------------------------------------------
    wire       a_edge   = a_rise | a_fall;
    wire       b_edge   = b_rise | b_fall;
    wire       both     = a_edge & b_edge;
    wire       a_lvl    = lvl[0] ^ pol_a;
    wire       b_lvl    = lvl[1] ^ pol_b;

    // SMS bit 0 selects counting on pin 0 edges, bit 1 on pin 1 edges
    wire       pulse_a  = enc & sms[0] & a_edge & ~both;
    wire       pulse_b  = enc & sms[1] & b_edge & ~both;

    assign enc_pulse = pulse_a | pulse_b;
    assign enc_down  = pulse_a ? ~(a_lvl ^ b_lvl) : (a_lvl ^ b_lvl);
    assign terr_set  = enc & both;

    // -------------------------------------------------------------------------
    // Clock pulse into the prescaler
    // -------------------------------------------------------------------------
    always @(*) begin
        case (sms)
            3'b001,
            3'b010,
            3'b011:  ckp = enc_pulse;
            3'b101:  ckp = trl;
            3'b111:  ckp = trg;
            default: ckp = 1'b1;
        endcase
    end

    // -------------------------------------------------------------------------
    // Registers
    // -------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sms  <= 3'd0;
            ts   <= 2'd0;
            tp   <= 1'b0;
            trld <= 1'b0;
            clrl <= 1'b0;
        end else begin
            if (wr_smcr) begin
                sms <= wdata[2:0];
                ts  <= wdata[4:3];
                tp  <= wdata[5];
            end

            trld <= trl;

            // OCREF clear latch: set while the trigger level is high,
            // released by the first update event with the level low
            if (trl)
                clrl <= 1'b1;
            else if (uev)
                clrl <= 1'b0;
        end
    end

endmodule


// =============================================================================
// gtm_timebase
// -----------------------------------------------------------------------------
// Holds CTRL, CNT, PSC, ARR and RCR, the prescaler counter, the active
// prescaler value, the active auto-reload value and the repetition counter.
//
//   reinit : UG, a reset-mode trigger or a capture with counter reset:
//            counter and prescaler restart
//   tick   : CEN = 1, clock pulse, prescaler counter == active prescaler
//   step   : tick, auto-reload value in use != 0, no CNT write, no reinit
//   wrap   : a step with a counted overflow or underflow (XCR OVFX / UNFX
//            exclude a kind from counting)
//   last   : a wrap with the repetition counter at 0
//   XCR    : RETRIG, OVFX, UNFX, SAT, PSCIM, RCLR, CFGLK (see the spec);
//            REP is readable and writable, a write wins over hardware
//   uev    : UDIS = 0 and (last or reinit)
// =============================================================================
module gtm_timebase (
    input  wire        clk,
    input  wire        rst_n,

    // write strobes and data from the APB decoder
    input  wire [31:0] wdata,
    input  wire        wr_ctrl,
    input  wire        wr_cnt,
    input  wire        wr_psc,
    input  wire        wr_arr,
    input  wire        wr_rcr,
    input  wire        wr_xcr,
    input  wire        wr_rep,
    input  wire        sw_ug,

    // slave mode controller
    input  wire        ckp,
    input  wire        trg_reset,
    input  wire        trg_start,
    input  wire        enc,
    input  wire        enc_pulse,
    input  wire        enc_down,

    // a capture on a channel with counter reset on capture
    input  wire        cap_reset,

    // CTRL fields
    output reg         cen,
    output reg         udis,
    output reg         urs,
    output reg         opm,
    output reg         dir,
    output reg  [1:0]  cms,
    output reg         arpe,
    output reg  [1:0]  ckd,

    // counter registers (software visible)
    output reg  [31:0] cnt,
    output reg  [15:0] psc,
    output reg  [31:0] arr,
    output reg  [7:0]  rcr,
    output reg  [7:0]  rep,

    // XCR fields
    output wire [6:0]  xcr,
    output reg         retrig,
    output reg         rclr,

    // events
    output wire        uev,       // update event on the edge ending this cycle
    output wire        uif_set,   // UIF sets on the edge ending this cycle
    output reg         moved,     // the edge that began this cycle was a step
    output wire        smp_en     // sample edge (filters, dead time)
);

    // -------------------------------------------------------------------------
    // Hidden state
    // -------------------------------------------------------------------------
    reg  [15:0] psc_cnt;      // prescaler counter
    reg  [15:0] psc_act;      // active prescaler value
    reg  [31:0] arr_act;      // active auto-reload value
    reg  [2:0]  dts;          // free-running sample divider

    // XCR fields used only here
    reg         ovfx;         // overflows are not counted wraps
    reg         unfx;         // underflows are not counted wraps
    reg         sat;          // edge-aligned counting clamps instead of wrapping
    reg         pscim;        // PSC write while stopped loads the prescaler
    reg         cfglk;        // CMS and DIR not writable while CEN = 1

    assign xcr = {cfglk, rclr, pscim, sat, unfx, ovfx, retrig};

    // -------------------------------------------------------------------------
    // Reinitialization, tick and step
    // -------------------------------------------------------------------------
    wire        reinit  = sw_ug | trg_reset | cap_reset;

    // encoder modes always count edge-aligned
    wire        center  = (cms != 2'b00) & ~enc;

    wire [31:0] arr_use = arpe ? arr_act : arr;
    wire        tick    = cen & ckp & (psc_cnt == psc_act);
    wire        step    = tick & (arr_use != 32'd0) & ~wr_cnt & ~reinit;

    // step direction: the count pulse's direction in encoder modes
    wire        sdir    = enc ? enc_down : dir;

    // limit comparisons (only meaningful when step = 1, so arr_use >= 1)
    wire        ge_top  = (cnt >= arr_use);
    wire        ge_top1 = (cnt >= (arr_use - 32'd1));
    wire        is_zero = (cnt == 32'd0);
    wire        le_one  = (cnt <= 32'd1);

    // edge-aligned: overflow leaves the top, underflow leaves zero
    // center-aligned: overflow arrives at the top, underflow arrives at zero
    wire        hit_top = center ? ge_top1 : ge_top;
    wire        hit_bot = center ? le_one  : is_zero;

    wire        ovf     = step & ~sdir & hit_top;
    wire        unf     = step &  sdir & hit_bot;
    wire        wrap    = (ovf & ~ovfx) | (unf & ~unfx);     // counted wrap
    wire        last    = wrap & (rep == 8'd0);

    // immediate prescaler load: PSC written while the counter is stopped
    wire        psc_now = wr_psc & pscim & ~cen;

    // CMS and DIR writes are blocked while running with CFGLK = 1
    wire        lk      = cfglk & cen;

    // -------------------------------------------------------------------------
    // Update event
    // -------------------------------------------------------------------------
    assign uev     = ~udis & (last | reinit);
    assign uif_set = ~udis & (last | (reinit & ~urs));

    // active auto-reload value after this edge
    wire [31:0] arr_act_nx = (~arpe | uev) ? arr : arr_act;

    // -------------------------------------------------------------------------
    // Next counter value
    // -------------------------------------------------------------------------
    reg  [31:0] cnt_nx;

    always @(*) begin
        if (wr_cnt) begin
            // software load wins over everything else
            cnt_nx = wdata;
        end else if (reinit) begin
            // restart: top when counting down edge-aligned, else zero
            cnt_nx = (~center & dir) ? arr : 32'd0;
        end else if (step) begin
            if (center) begin
                if (!sdir)
                    cnt_nx = ge_top  ? (cnt - 32'd1) : (cnt + 32'd1);
                else
                    cnt_nx = is_zero ? 32'd1 : (cnt - 32'd1);
            end else begin
                // SAT = 1: an overflow stays at the top, an underflow at 0
                if (!sdir)
                    cnt_nx = ge_top  ? (sat ? arr_use : 32'd0) : (cnt + 32'd1);
                else
                    cnt_nx = is_zero ? (sat ? 32'd0 : arr_act_nx) : (cnt - 32'd1);
            end
        end else begin
            cnt_nx = cnt;
        end
    end

    // -------------------------------------------------------------------------
    // Next direction
    // -------------------------------------------------------------------------
    reg         dir_nx;

    always @(*) begin
        dir_nx = dir;

        // center-aligned counting turns around at the limits
        if (center & reinit)
            dir_nx = 1'b0;
        else if (center & ovf)
            dir_nx = 1'b1;
        else if (center & unf)
            dir_nx = 1'b0;

        // encoder modes follow every count pulse
        if (enc_pulse)
            dir_nx = enc_down;

        // DIR is software-writable only by a CTRL write selecting edge mode,
        // outside encoder modes and not while locked; such a write wins
        if (wr_ctrl & (wdata[6:5] == 2'b00) & ~enc & ~lk)
            dir_nx = wdata[4];
    end

    // -------------------------------------------------------------------------
    // Sample divider: sample when the low CKD bits of dts are all 1
    // -------------------------------------------------------------------------
    reg  [2:0] dmask;

    always @(*) begin
        case (ckd)
            2'd0:    dmask = 3'b000;
            2'd1:    dmask = 3'b001;
            2'd2:    dmask = 3'b011;
            default: dmask = 3'b111;
        endcase
    end

    assign smp_en = ((dts & dmask) == dmask);

    // -------------------------------------------------------------------------
    // Registers
    // -------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cen     <= 1'b0;
            udis    <= 1'b0;
            urs     <= 1'b0;
            opm     <= 1'b0;
            dir     <= 1'b0;
            cms     <= 2'b00;
            arpe    <= 1'b0;
            ckd     <= 2'b00;
            cnt     <= 32'd0;
            psc     <= 16'd0;
            arr     <= 32'hFFFF_FFFF;
            rcr     <= 8'd0;
            psc_cnt <= 16'd0;
            psc_act <= 16'd0;
            arr_act <= 32'hFFFF_FFFF;
            rep     <= 8'd0;
            moved   <= 1'b0;
            dts     <= 3'd0;
            retrig  <= 1'b0;
            ovfx    <= 1'b0;
            unfx    <= 1'b0;
            sat     <= 1'b0;
            pscim   <= 1'b0;
            rclr    <= 1'b0;
            cfglk   <= 1'b0;
        end else begin
            cnt     <= cnt_nx;
            dir     <= dir_nx;
            moved   <= step;
            arr_act <= arr_act_nx;
            dts     <= dts + 3'd1;

            // active prescaler: an immediate load wins over an update event
            if (psc_now)
                psc_act <= wdata[15:0];
            else if (uev)
                psc_act <= psc;

            // prescaler counter
            if (reinit | psc_now)
                psc_cnt <= 16'd0;
            else if (cen & ckp)
                psc_cnt <= tick ? 16'd0 : (psc_cnt + 16'd1);

            // repetition counter: a REP write wins over everything else
            if (wr_rep)
                rep <= wdata[7:0];
            else if (reinit)
                rep <= rcr;
            else if (wrap)
                rep <= (rep == 8'd0) ? rcr : (rep - 8'd1);

            // CTRL: a write wins over the trigger start, which wins over
            // the one-pulse stop
            if (wr_ctrl) begin
                cen  <= wdata[0];
                udis <= wdata[1];
                urs  <= wdata[2];
                opm  <= wdata[3];
                if (!lk)
                    cms <= wdata[6:5];
                arpe <= wdata[7];
                ckd  <= wdata[9:8];
            end else if (trg_start) begin
                cen  <= 1'b1;
            end else if (opm & last) begin
                cen  <= 1'b0;
            end

            if (wr_psc)
                psc <= wdata[15:0];

            if (wr_arr)
                arr <= wdata;

            if (wr_rcr)
                rcr <= wdata[7:0];

            if (wr_xcr) begin
                retrig <= wdata[0];
                ovfx   <= wdata[1];
                unfx   <= wdata[2];
                sat    <= wdata[3];
                pscim  <= wdata[4];
                rclr   <= wdata[5];
                cfglk  <= wdata[6];
            end
        end
    end

endmodule


// =============================================================================
// gtm_brk
// -----------------------------------------------------------------------------
// Break input, main output enable and commutation control.
//
// BDTR layout
//   [7:0]   DTG    dead-time length in sample edges
//   [8]     BKE    break enable
//   [9]     BKP    break polarity
//   [11:10] BKSEL  break source pin
//   [12]    AOE    automatic output enable at the update event
//   [13]    MOE    main output enable
//   [14]    OSSI   off-state selection while MOE = 0
//   [15]    BKM    break latch: MOE cannot be set while BIF = 1
//   [19:16] OIS    idle level of pins 0 to 3 while MOE = 0
//
// CTRL2 layout
//   [0]     CCPC   output enables and output modes preloaded, applied at COM
//   [1]     CCUS   a trigger event is also a COM event
//   [3:2]   PAIR   complementary mode of pair 0 (pins 0/1), pair 1 (2/3)
//
//   brk   : break level (filtered pin BKSEL ^ BKP) with BKE, or software BG
//   com   : commutation event, software COMG or (CCUS and trigger event)
//   lock  : BKM and BIF: a latched break blocks every MOE set
//   moe   : cleared by a break, written by software, set by AOE at an
//           update event; a break wins over both
// =============================================================================
module gtm_brk (
    input  wire        clk,
    input  wire        rst_n,

    // register access
    input  wire [19:0] wdata,
    input  wire        wr_bdtr,
    input  wire        wr_ctrl2,
    input  wire        sw_bg,
    input  wire        sw_comg,
    input  wire        clr_bif,
    input  wire        clr_comif,

    // events and pin levels
    input  wire        trg_evt,
    input  wire        uev,
    input  wire [3:0]  lvl,

    // outputs
    output wire [19:0] bdtr,
    output wire [3:0]  ctrl2,
    output reg  [7:0]  dtg,
    output reg         moe,
    output reg         ossi,
    output reg  [3:0]  ois,
    output reg         ccpc,
    output reg  [1:0]  pair,
    output wire        com,
    output reg         bif,
    output reg         comif
);

    // -------------------------------------------------------------------------
    // Register fields not exported directly
    // -------------------------------------------------------------------------
    reg        bke;
    reg        bkp;
    reg  [1:0] bksel;
    reg        aoe;
    reg        bkm;
    reg        ccus;

    assign bdtr  = {ois, bkm, ossi, moe, aoe, bksel, bkp, bke, dtg};
    assign ctrl2 = {pair, ccus, ccpc};

    // -------------------------------------------------------------------------
    // Break and commutation events
    // -------------------------------------------------------------------------
    wire       brl  = lvl[bksel] ^ bkp;
    wire       brk  = (bke & brl) | sw_bg;
    wire       lock = bkm & bif;

    assign com = sw_comg | (ccus & trg_evt);

    // -------------------------------------------------------------------------
    // Registers
    // -------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            dtg   <= 8'd0;
            bke   <= 1'b0;
            bkp   <= 1'b0;
            bksel <= 2'd0;
            aoe   <= 1'b0;
            bkm   <= 1'b0;
            moe   <= 1'b0;
            ossi  <= 1'b0;
            ois   <= 4'd0;
            ccpc  <= 1'b0;
            ccus  <= 1'b0;
            pair  <= 2'd0;
            bif   <= 1'b0;
            comif <= 1'b0;
        end else begin
            if (wr_bdtr) begin
                dtg   <= wdata[7:0];
                bke   <= wdata[8];
                bkp   <= wdata[9];
                bksel <= wdata[11:10];
                aoe   <= wdata[12];
                ossi  <= wdata[14];
                bkm   <= wdata[15];
                ois   <= wdata[19:16];
            end

            // main output enable: break, then software, then AOE; while the
            // break is latched (BKM and BIF) nothing can set it
            if (brk)
                moe <= 1'b0;
            else if (wr_bdtr)
                moe <= wdata[13] & ~lock;
            else if (aoe & uev & ~lock)
                moe <= 1'b1;

            if (wr_ctrl2) begin
                ccpc <= wdata[0];
                ccus <= wdata[1];
                pair <= wdata[3:2];
            end

            // flags: hardware set wins over clear
            bif   <= brk | (bif   & ~clr_bif);
            comif <= com | (comif & ~clr_comif);
        end
    end

endmodule


// =============================================================================
// gtm_channel
// -----------------------------------------------------------------------------
// One capture / compare channel.
//
// CCMR layout
//   [0]     CCS    0 = output compare, 1 = input capture
//   [1]     ICSEL  capture source: 0 = own pin, 1 = paired pin (n XOR 1)
//   [2]     CRST   a capture also reinitializes the counter
//   [3]     OCPE   compare value preload enable
//   [6:4]   OCM    output compare mode
//   [7]     OCCE   output reference clear enable
//   [11:8]  ICF    filter length of the pin with the same number
//   [13:12] ICPSC  capture prescaler (every 1, 2, 4, 8 events)
//
// Output compare: a match is evaluated in the cycle after a counter step.
//                 OCM in use is the active copy while CCPC = 1.
// Input capture : the event counter counts selected edges, a capture copies
//                 CNT into CCR and sets the channel flag.
// Overcapture   : ocnt counts overcaptures, saturating at 15, cleared with
//                 the overcapture flag.
// =============================================================================
module gtm_channel (
    input  wire        clk,
    input  wire        rst_n,

    // register access
    input  wire [31:0] wdata,
    input  wire        wr_ccmr,
    input  wire        wr_ccr,
    input  wire        rd_ccr,
    input  wire        sw_ccg,
    input  wire        clr_if,
    input  wire        clr_of,

    // CCER bits of this channel (capture enable and edge select)
    input  wire        cce,
    input  wire        ccp,
    input  wire        ccnp,

    // time base
    input  wire [31:0] cnt,
    input  wire        dir,
    input  wire [1:0]  cms,
    input  wire        moved,
    input  wire        uev,

    // OCREF clear latch, output control preload
    input  wire        clrl,
    input  wire        ccpc,
    input  wire        com,

    // filtered pin edges
    input  wire        own_rise,
    input  wire        own_fall,
    input  wire        pair_rise,
    input  wire        pair_fall,

    // outputs
    output wire [13:0] ccmr,
    output wire [3:0]  icf,
    output reg  [31:0] ccr,
    output reg         ccif,
    output reg         ccof,
    output reg  [3:0]  ocnt,
    output wire        ccs_o,
    output wire        ocref_o,
    output wire        cap_rst
);

    // -------------------------------------------------------------------------
    // CCMR fields
    // -------------------------------------------------------------------------
    reg        ccs;
    reg        icsel;
    reg        crst;
    reg        ocpe;
    reg  [2:0] ocm;
    reg        occe;
    reg  [3:0] icf_r;
    reg  [1:0] icpsc;

    assign ccmr  = {icpsc, icf_r, occe, ocm, ocpe, crst, icsel, ccs};
    assign icf   = icf_r;
    assign ccs_o = ccs;

    // -------------------------------------------------------------------------
    // Hidden state
    // -------------------------------------------------------------------------
    reg [31:0] ccr_act;    // active compare value
    reg  [2:0] ocm_act;    // active output mode
    reg        ocref;      // output reference
    reg  [2:0] ecnt;       // capture event counter

    assign ocref_o = ocref;

    // -------------------------------------------------------------------------
    // Output compare
    // -------------------------------------------------------------------------
    wire [31:0] ccr_use = ocpe ? ccr_act : ccr;
    wire [2:0]  ocm_use = ccpc ? ocm_act : ocm;

    wire        match   = moved & ~ccs & (cnt == (ccr_use - 1));

    // center-aligned modes select which match directions raise the flag
    wire        dir_ok  = (cms == 2'b00) | (cms == 2'b11) |
                          ((cms == 2'b01) &  dir) |
                          ((cms == 2'b10) & ~dir);

    // PWM level: up-counting CNT < value, down-counting CNT <= value
    wire        pwm_lvl = dir ? (cnt <= ccr_use) : (cnt < ccr_use);

    // -------------------------------------------------------------------------
    // Input capture
    // -------------------------------------------------------------------------
    wire        sel_rise = icsel ? pair_rise : own_rise;
    wire        sel_fall = icsel ? pair_fall : own_fall;
    wire        edge_ok  = ccnp ? (sel_rise | sel_fall)
                                : (ccp ? sel_fall : sel_rise);
    wire        cap_on   = ccs & cce;
    wire        pin_evt  = cap_on & edge_ok;

    reg  [2:0]  ethr;

    always @(*) begin
        case (icpsc)
            2'd0:    ethr = 3'd0;
            2'd1:    ethr = 3'd1;
            2'd2:    ethr = 3'd3;
            default: ethr = 3'd7;
        endcase
    end

    wire        pin_cap  = pin_evt & (ecnt == ethr);
    wire        sw_cap   = sw_ccg & ccs;
    wire        capture  = pin_cap | sw_cap;

    assign cap_rst = capture & crst;

    // -------------------------------------------------------------------------
    // Flags
    // -------------------------------------------------------------------------
    wire        if_set   = capture | (match & dir_ok) | (sw_ccg & ~ccs);
    wire        of_set   = capture & ccif;
    wire        if_clr   = clr_if | (rd_ccr & ccs);

    // -------------------------------------------------------------------------
    // Registers
    // -------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ccs     <= 1'b0;
            icsel   <= 1'b0;
            crst    <= 1'b0;
            ocpe    <= 1'b0;
            ocm     <= 3'd0;
            occe    <= 1'b0;
            icf_r   <= 4'd0;
            icpsc   <= 2'd0;
            ccr     <= 32'd0;
            ccr_act <= 32'd0;
            ocm_act <= 3'd0;
            ocref   <= 1'b0;
            ecnt    <= 3'd0;
            ccif    <= 1'b0;
            ccof    <= 1'b0;
            ocnt    <= 4'd0;
        end else begin
            // mode register
            if (wr_ccmr) begin
                ccs   <= wdata[0];
                icsel <= wdata[1];
                crst  <= wdata[2];
                ocpe  <= wdata[3];
                ocm   <= wdata[6:4];
                occe  <= wdata[7];
                icf_r <= wdata[11:8];
                icpsc <= wdata[13:12];
            end

            // compare / capture register: written by software only in
            // output mode, loaded by a capture only in capture mode
            if (capture)
                ccr <= cnt;
            else if (wr_ccr & ~ccs)
                ccr <= wdata;

            // active compare value
            if (~ocpe | uev)
                ccr_act <= ccr;

            // active output mode
            if (~ccpc | com)
                ocm_act <= ocm;

            // capture event counter
            if (~cap_on)
                ecnt <= 3'd0;
            else if (pin_evt)
                ecnt <= (ecnt == ethr) ? 3'd0 : (ecnt + 3'd1);

            // flags: hardware set wins over clear
            ccif <= if_set | (ccif & ~if_clr);
            ccof <= of_set | (ccof & ~clr_of);

            // overcapture count: saturates at 15, cleared with CCnOF; an
            // overcapture on the clearing edge leaves a count of 1
            if (clr_of)
                ocnt <= {3'd0, of_set};
            else if (of_set & (ocnt != 4'd15))
                ocnt <= ocnt + 4'd1;

            // output reference
            if (ccs) begin
                ocref <= 1'b0;
            end else if (occe & clrl) begin
                ocref <= 1'b0;
            end else begin
                case (ocm_use)
                    3'd1:    if (match) ocref <= 1'b1;
                    3'd2:    if (match) ocref <= 1'b0;
                    3'd3:    if (match) ocref <= ~ocref;
                    3'd4:    ocref <= 1'b0;
                    3'd5:    ocref <= 1'b1;
                    3'd6:    ocref <= pwm_lvl;
                    3'd7:    ocref <= ~pwm_lvl;
                    default: ocref <= ocref;
                endcase
            end
        end
    end

endmodule


// =============================================================================
// gtm_outstage
// -----------------------------------------------------------------------------
// Output stage of one channel pair (lead channel 2k on bit 0, channel 2k+1
// on bit 1).
//
//   cce_act : active output enables, follow CCER while CCPC = 0, loaded at a
//             COM event while CCPC = 1
//   dtq     : lead channel's OCREF, one edge late
//   dtc     : dead-time count, loaded with DTG when dtq changes, counts down
//             on sample edges
//   pair    : complementary mode: pin 2k shows dtq, pin 2k+1 its inverse,
//             each only once the dead-time count is 0
//   moe = 0 : enabled pins show OIS if OSSI = 1, else 0
// =============================================================================
module gtm_outstage (
    input  wire       clk,
    input  wire       rst_n,

    // channel state, bit 0 = lead channel 2k, bit 1 = channel 2k+1
    input  wire [1:0] ocref,
    input  wire [1:0] ccs,
    input  wire [1:0] cce,
    input  wire [1:0] ccp,

    // output control
    input  wire       ccpc,
    input  wire       com,
    input  wire       pair,
    input  wire [7:0] dtg,
    input  wire       smp_en,
    input  wire       moe,
    input  wire       ossi,
    input  wire [1:0] ois,

    output wire [1:0] pwm
);

    reg  [1:0] cce_act;
    reg        dtq;
    reg  [7:0] dtc;

    // -------------------------------------------------------------------------
    // Output enables in use
    // -------------------------------------------------------------------------
    wire [1:0] cce_use = ccpc ? cce_act : cce;

    // -------------------------------------------------------------------------
    // Dead-time unit levels
    // -------------------------------------------------------------------------
    wire       dt_zero  = (dtc == 8'd0);
    wire       lvl_main =  dtq & dt_zero;
    wire       lvl_comp = ~dtq & dt_zero;

    // -------------------------------------------------------------------------
    // Pin levels and enables
    // -------------------------------------------------------------------------
    wire [1:0] en;
    wire [1:0] lv;

    assign en[0] = ~ccs[0] & cce_use[0];
    assign en[1] = (pair ? ~ccs[0] : ~ccs[1]) & cce_use[1];

    assign lv[0] = pair ? lvl_main : ocref[0];
    assign lv[1] = pair ? lvl_comp : ocref[1];

    assign pwm   = moe ? (en & (lv ^ ccp))
                       : ({2{ossi}} & en & ois);

    // -------------------------------------------------------------------------
    // Registers
    // -------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cce_act <= 2'b00;
            dtq     <= 1'b0;
            dtc     <= 8'd0;
        end else begin
            if (~ccpc | com)
                cce_act <= cce;

            if (ocref[0] != dtq) begin
                dtq <= ocref[0];
                dtc <= dtg;
            end else if (~dt_zero & smp_en) begin
                dtc <= dtc - 8'd1;
            end
        end
    end

endmodule


// =============================================================================
// gen_timer (top)
// =============================================================================
module gen_timer (
    input  wire        PCLK,
    input  wire        PRESETn,

    // APB3 slave
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    input  wire [31:0] PADDR,
    input  wire [31:0] PWDATA,
    output reg  [31:0] PRDATA,
    output wire        PREADY,

    // device pins
    input  wire [3:0]  cap_i,
    output wire [3:0]  pwm_o,
    output wire        IRQ
);

    // -------------------------------------------------------------------------
    // APB decode
    // -------------------------------------------------------------------------
    wire       apb_wr = PSEL & PENABLE &  PWRITE;
    wire       apb_rd = PSEL & PENABLE & ~PWRITE;
    wire [9:0] widx   = PADDR[11:2];

    // address bits outside the decoded window are ignored
    // verilator lint_off UNUSED
    wire       addr_ignored = ^{PADDR[31:12], PADDR[1:0]};
    // verilator lint_on UNUSED

    wire sel_ctrl  = (widx == 10'd0);
    wire sel_ier   = (widx == 10'd1);
    wire sel_sr    = (widx == 10'd2);
    wire sel_egr   = (widx == 10'd3);
    wire sel_ccer  = (widx == 10'd8);
    wire sel_cnt   = (widx == 10'd9);
    wire sel_psc   = (widx == 10'd10);
    wire sel_arr   = (widx == 10'd11);
    wire sel_rcr   = (widx == 10'd16);
    wire sel_smcr  = (widx == 10'd17);
    wire sel_bdtr  = (widx == 10'd18);
    wire sel_ctrl2 = (widx == 10'd19);
    wire sel_xcr   = (widx == 10'd20);
    wire sel_rep   = (widx == 10'd22);

    wire [3:0] sel_ccmr = {(widx == 10'd7),  (widx == 10'd6),
                           (widx == 10'd5),  (widx == 10'd4)};
    wire [3:0] sel_ccr  = {(widx == 10'd15), (widx == 10'd14),
                           (widx == 10'd13), (widx == 10'd12)};

    wire       wr_ctrl  = apb_wr & sel_ctrl;
    wire       wr_ier   = apb_wr & sel_ier;
    wire       wr_sr    = apb_wr & sel_sr;
    wire       wr_egr   = apb_wr & sel_egr;
    wire       wr_ccer  = apb_wr & sel_ccer;
    wire       wr_cnt   = apb_wr & sel_cnt;
    wire       wr_psc   = apb_wr & sel_psc;
    wire       wr_arr   = apb_wr & sel_arr;
    wire       wr_rcr   = apb_wr & sel_rcr;
    wire       wr_smcr  = apb_wr & sel_smcr;
    wire       wr_bdtr  = apb_wr & sel_bdtr;
    wire       wr_ctrl2 = apb_wr & sel_ctrl2;
    wire       wr_xcr   = apb_wr & sel_xcr;
    wire       wr_rep   = apb_wr & sel_rep;
    wire       rd_sr    = apb_rd & sel_sr;
    wire [3:0] wr_ccmr  = {4{apb_wr}} & sel_ccmr;
    wire [3:0] wr_ccr   = {4{apb_wr}} & sel_ccr;
    wire [3:0] rd_ccr   = {4{apb_rd}} & sel_ccr;

    // event generation (EGR) and flag clear (SR) strobes
    wire       sw_ug     = wr_egr & PWDATA[0];
    wire [3:0] sw_ccg    = {4{wr_egr}} & PWDATA[4:1];
    wire       sw_tg     = wr_egr & PWDATA[5];
    wire       sw_comg   = wr_egr & PWDATA[6];
    wire       sw_bg     = wr_egr & PWDATA[7];
    // with XCR.RCLR = 1 a read transfer of SR clears every flag
    wire        rclr;
    wire        rd_clr    = rd_sr & rclr;
    wire [12:0] sr_clr    = ({13{wr_sr}} & PWDATA[12:0]) | {13{rd_clr}};

    wire       clr_uif   = sr_clr[0];
    wire [3:0] clr_ccif  = sr_clr[4:1];
    wire       clr_tif   = sr_clr[5];
    wire       clr_terr  = sr_clr[6];
    wire       clr_comif = sr_clr[7];
    wire       clr_bif   = sr_clr[8];
    wire [3:0] clr_ccof  = sr_clr[12:9];

    assign PREADY = 1'b1;

    // -------------------------------------------------------------------------
    // CCER: per channel nibble {reserved, CCnNP, CCnP, CCnE}
    // -------------------------------------------------------------------------
    reg  [15:0] ccer;
    wire [3:0]  cce  = {ccer[12], ccer[8],  ccer[4], ccer[0]};
    wire [3:0]  ccp  = {ccer[13], ccer[9],  ccer[5], ccer[1]};
    wire [3:0]  ccnp = {ccer[14], ccer[10], ccer[6], ccer[2]};

    // -------------------------------------------------------------------------
    // Capture input pins
    // -------------------------------------------------------------------------
    wire [3:0]   pin_lvl;
    wire [3:0]   pin_rise;
    wire [3:0]   pin_fall;
    wire [15:0]  ch_icf;
    wire         smp_en;

    genvar gp;
    generate
        for (gp = 0; gp < 4; gp = gp + 1) begin : g_pin
            gtm_infilt u_flt (
                .clk    (PCLK),
                .rst_n  (PRESETn),
                .din    (cap_i[gp]),
                .smp_en (smp_en),
                .icf    (ch_icf[gp*4 +: 4]),
                .lvl    (pin_lvl[gp]),
                .rise   (pin_rise[gp]),
                .fall   (pin_fall[gp])
            );
        end
    endgenerate

    // -------------------------------------------------------------------------
    // Slave mode controller
    // -------------------------------------------------------------------------
    wire [5:0]  smcr;
    wire        enc, ckp, trg_evt, trg_reset, trg_start, enc_pulse, enc_down;
    wire        tif_set, terr_set, clrl;
    wire        uev;
    wire        retrig;

    gtm_slave u_slv (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .wdata     (PWDATA[5:0]),
        .wr_smcr   (wr_smcr),
        .sw_tg     (sw_tg),
        .retrig    (retrig),
        .lvl       (pin_lvl),
        .a_rise    (pin_rise[0]),
        .a_fall    (pin_fall[0]),
        .b_rise    (pin_rise[1]),
        .b_fall    (pin_fall[1]),
        .pol_a     (ccp[0]),
        .pol_b     (ccp[1]),
        .uev       (uev),
        .smcr      (smcr),
        .enc       (enc),
        .ckp       (ckp),
        .trg_evt   (trg_evt),
        .trg_reset (trg_reset),
        .trg_start (trg_start),
        .enc_pulse (enc_pulse),
        .enc_down  (enc_down),
        .tif_set   (tif_set),
        .terr_set  (terr_set),
        .clrl      (clrl)
    );

    // -------------------------------------------------------------------------
    // Break, main output enable and commutation control
    // -------------------------------------------------------------------------
    wire [19:0] bdtr;
    wire [3:0]  ctrl2;
    wire [7:0]  dtg;
    wire        moe, ossi, ccpc, com, bif, comif;
    wire [3:0]  ois;
    wire [1:0]  pair;

    gtm_brk u_brk (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .wdata     (PWDATA[19:0]),
        .wr_bdtr   (wr_bdtr),
        .wr_ctrl2  (wr_ctrl2),
        .sw_bg     (sw_bg),
        .sw_comg   (sw_comg),
        .clr_bif   (clr_bif),
        .clr_comif (clr_comif),
        .trg_evt   (trg_evt),
        .uev       (uev),
        .lvl       (pin_lvl),
        .bdtr      (bdtr),
        .ctrl2     (ctrl2),
        .dtg       (dtg),
        .moe       (moe),
        .ossi      (ossi),
        .ois       (ois),
        .ccpc      (ccpc),
        .pair      (pair),
        .com       (com),
        .bif       (bif),
        .comif     (comif)
    );

    // -------------------------------------------------------------------------
    // Time base
    // -------------------------------------------------------------------------
    wire        cen, udis, urs, opm, dir, arpe;
    wire [1:0]  cms, ckd;
    wire [31:0] cnt, arr;
    wire [15:0] psc;
    wire [7:0]  rcr, rep;
    wire [6:0]  xcr;
    wire        uif_set, moved;
    wire [3:0]  cap_rst;

    gtm_timebase u_tb (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .wdata     (PWDATA),
        .wr_ctrl   (wr_ctrl),
        .wr_cnt    (wr_cnt),
        .wr_psc    (wr_psc),
        .wr_arr    (wr_arr),
        .wr_rcr    (wr_rcr),
        .wr_xcr    (wr_xcr),
        .wr_rep    (wr_rep),
        .sw_ug     (sw_ug),
        .ckp       (ckp),
        .trg_reset (trg_reset),
        .trg_start (trg_start),
        .enc       (enc),
        .enc_pulse (enc_pulse),
        .enc_down  (enc_down),
        .cap_reset (|cap_rst),
        .cen       (cen),
        .udis      (udis),
        .urs       (urs),
        .opm       (opm),
        .dir       (dir),
        .cms       (cms),
        .arpe      (arpe),
        .ckd       (ckd),
        .cnt       (cnt),
        .psc       (psc),
        .arr       (arr),
        .rcr       (rcr),
        .rep       (rep),
        .xcr       (xcr),
        .retrig    (retrig),
        .rclr      (rclr),
        .uev       (uev),
        .uif_set   (uif_set),
        .moved     (moved),
        .smp_en    (smp_en)
    );

    // -------------------------------------------------------------------------
    // Capture / compare channels
    // -------------------------------------------------------------------------
    wire [55:0]  ch_ccmr;
    wire [127:0] ch_ccr;
    wire [3:0]   ccif;
    wire [3:0]   ccof;
    wire [15:0]  ocnt;
    wire [3:0]   ch_ccs;
    wire [3:0]   ocref;

    genvar gi;
    generate
        for (gi = 0; gi < 4; gi = gi + 1) begin : g_ch
            gtm_channel u_ch (
                .clk       (PCLK),
                .rst_n     (PRESETn),
                .wdata     (PWDATA),
                .wr_ccmr   (wr_ccmr[gi]),
                .wr_ccr    (wr_ccr[gi]),
                .rd_ccr    (rd_ccr[gi]),
                .sw_ccg    (sw_ccg[gi]),
                .clr_if    (clr_ccif[gi]),
                .clr_of    (clr_ccof[gi]),
                .cce       (cce[gi]),
                .ccp       (ccp[gi]),
                .ccnp      (ccnp[gi]),
                .cnt       (cnt),
                .dir       (dir),
                .cms       (cms),
                .moved     (moved),
                .uev       (uev),
                .clrl      (clrl),
                .ccpc      (ccpc),
                .com       (com),
                .own_rise  (pin_rise[gi]),
                .own_fall  (pin_fall[gi]),
                .pair_rise (pin_rise[gi ^ 1]),
                .pair_fall (pin_fall[gi ^ 1]),
                .ccmr      (ch_ccmr[gi*14 +: 14]),
                .icf       (ch_icf[gi*4 +: 4]),
                .ccr       (ch_ccr[gi*32 +: 32]),
                .ccif      (ccif[gi]),
                .ccof      (ccof[gi]),
                .ocnt      (ocnt[gi*4 +: 4]),
                .ccs_o     (ch_ccs[gi]),
                .ocref_o   (ocref[gi]),
                .cap_rst   (cap_rst[gi])
            );
        end
    endgenerate

    // -------------------------------------------------------------------------
    // Output stages, one per channel pair
    // -------------------------------------------------------------------------
    genvar gk;
    generate
        for (gk = 0; gk < 2; gk = gk + 1) begin : g_out
            gtm_outstage u_os (
                .clk    (PCLK),
                .rst_n  (PRESETn),
                .ocref  (ocref[gk*2 +: 2]),
                .ccs    (ch_ccs[gk*2 +: 2]),
                .cce    (cce[gk*2 +: 2]),
                .ccp    (ccp[gk*2 +: 2]),
                .ccpc   (ccpc),
                .com    (com),
                .pair   (pair[gk]),
                .dtg    (dtg),
                .smp_en (smp_en),
                .moe    (moe),
                .ossi   (ossi),
                .ois    (ois[gk*2 +: 2]),
                .pwm    (pwm_o[gk*2 +: 2])
            );
        end
    endgenerate

    // -------------------------------------------------------------------------
    // CCER, IER, UIF, TIF, TERR registers and interrupt output
    // -------------------------------------------------------------------------
    reg  [8:0] ier;
    reg        uif;
    reg        tif;
    reg        terr;
    reg        irq_q;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            ier   <= 9'd0;
            uif   <= 1'b0;
            tif   <= 1'b0;
            terr  <= 1'b0;
            ccer  <= 16'd0;
            irq_q <= 1'b0;
        end else begin
            if (wr_ier)
                ier <= PWDATA[8:0];

            if (wr_ccer)
                ccer <= PWDATA[15:0] & 16'h7777;

            // flags: hardware set wins over clear
            uif   <= uif_set  | (uif  & ~clr_uif);
            tif   <= tif_set  | (tif  & ~clr_tif);
            terr  <= terr_set | (terr & ~clr_terr);

            irq_q <= |({bif, comif, terr, tif, ccif, uif} & ier);
        end
    end

    assign IRQ = irq_q;

    // -------------------------------------------------------------------------
    // Read-back (combinational, follows PADDR in every cycle)
    // -------------------------------------------------------------------------
    always @(*) begin
        case (widx)
            10'd0:   PRDATA = {22'd0, ckd, arpe, cms, dir, opm, urs, udis, cen};
            10'd1:   PRDATA = {23'd0, ier};
            10'd2:   PRDATA = {19'd0, ccof, bif, comif, terr, tif, ccif, uif};
            10'd3:   PRDATA = 32'd0;
            10'd4:   PRDATA = {18'd0, ch_ccmr[13:0]};
            10'd5:   PRDATA = {18'd0, ch_ccmr[27:14]};
            10'd6:   PRDATA = {18'd0, ch_ccmr[41:28]};
            10'd7:   PRDATA = {18'd0, ch_ccmr[55:42]};
            10'd8:   PRDATA = {16'd0, ccer};
            10'd9:   PRDATA = cnt;
            10'd10:  PRDATA = {16'd0, psc};
            10'd11:  PRDATA = arr;
            10'd12:  PRDATA = ch_ccr[31:0];
            10'd13:  PRDATA = ch_ccr[63:32];
            10'd14:  PRDATA = ch_ccr[95:64];
            10'd15:  PRDATA = ch_ccr[127:96];
            10'd16:  PRDATA = {24'd0, rcr};
            10'd17:  PRDATA = {26'd0, smcr};
            10'd18:  PRDATA = {12'd0, bdtr};
            10'd19:  PRDATA = {28'd0, ctrl2};
            10'd20:  PRDATA = {25'd0, xcr};
            10'd21:  PRDATA = {16'd0, ocnt};
            10'd22:  PRDATA = {24'd0, rep};
            default: PRDATA = 32'd0;
        endcase
    end

endmodule
