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
  // TODO: implement the module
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
// =============================================================================
module gtm_slave (
    input  wire       clk,
    input  wire       rst_n,

    // register access
    input  wire [5:0] wdata,
    input  wire       wr_smcr,
    input  wire       sw_tg,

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
  // TODO: implement the module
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
//   wrap   : a step with an overflow or an underflow
//   last   : a wrap with the repetition counter at 0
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

    // events
    output wire        uev,       // update event on the edge ending this cycle
    output wire        uif_set,   // UIF sets on the edge ending this cycle
    output reg         moved,     // the edge that began this cycle was a step
    output wire        smp_en     // sample edge (filters, dead time)
);
  // TODO: implement the module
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
  // TODO: implement the module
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
    output wire        ccs_o,
    output wire        ocref_o,
    output wire        cap_rst
);
  // TODO: implement the module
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
  // TODO: implement the module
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
  // TODO: implement the module
endmodule
