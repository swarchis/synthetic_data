//=============================================================================
// gen_r3_fable.v
//
// gen_timer - general-purpose 32-bit timer with an APB3 slave interface
//
//   * 32-bit up / down / center-aligned counter behind a 16-bit prescaler
//   * prescaler, auto-reload and compare values have preload registers that
//     are transferred to the working (active) registers at the update event
//   * 8-bit repetition counter: an update event every (RCR + 1) counter wraps
//   * 4 capture/compare channels
//       compare : frozen, set / clear / toggle on match, forced level,
//                 PWM mode 1 and 2, programmable polarity, registered pin
//       capture : two-flop synchroniser, consecutive-sample digital filter,
//                 own or paired input, rising / falling / both edges,
//                 /1 /2 /4 /8 event prescaler
//   * software update event and software capture/compare events
//   * trigger from the pin capture of channel 0: counter start and restart
//   * one-pulse mode
//   * sticky write-1-to-clear flags with overcapture detection, interrupt
//     enables and a registered interrupt request
//
// Module list
//   gen_timer_sync    two-flop synchroniser
//   gen_timer_filter  consecutive-sample digital filter
//   gen_timer_capin   capture input conditioning (sync, filter, edge, prescale)
//   gen_timer_base    time base: control register, prescaler, counter, update
//   gen_timer_chan    one capture/compare channel
//   gen_timer_flags   status flags, interrupt enables, interrupt request
//   gen_timer         top level: APB decode, read mux, filter sample divider
//
// Coding rules: one clock, asynchronous active-low reset on every flop,
// non-blocking assignments in clocked blocks, no latches.
//=============================================================================


//-----------------------------------------------------------------------------
// Two-flop synchroniser for an asynchronous pin.
//-----------------------------------------------------------------------------
module gen_timer_sync (
    input  wire clk,
    input  wire rst_n,
    input  wire d,
    output wire q
);
  // TODO: implement the module
endmodule


//-----------------------------------------------------------------------------
// Digital filter.
//
// The output only follows the input after the input has been seen different
// from the output on (len + 1) consecutive sample ticks.  A sample that agrees
// with the output restarts the run.
//-----------------------------------------------------------------------------
module gen_timer_filter (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       smp_tick,   // sample enable
    input  wire [3:0] len,        // required run length minus one
    input  wire       d,
    output wire       q
);
  // TODO: implement the module
endmodule


//-----------------------------------------------------------------------------
// Capture input conditioning for one channel.
//
//   pin -> synchroniser -> filter -+-> level (to PINS and the paired channel)
//                                  |
//           paired channel level --+-> select -> edge detector -> prescaler
//
// The synchroniser, filter and edge detector always run.  The event prescaler
// only counts while the channel is armed (enabled and in capture mode) and is
// cleared whenever it is not.
//-----------------------------------------------------------------------------
module gen_timer_capin (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       pin,
    input  wire       smp_tick,
    input  wire [3:0] icf,        // filter length
    input  wire       xsel,       // 1: detect edges on the paired channel input
    input  wire       level_x,    // filtered level of the paired channel
    input  wire [1:0] edge_sel,   // [0] rising edges, [1] falling edges
    input  wire [1:0] icpsc,      // capture every 1 / 2 / 4 / 8 selected edges
    input  wire       armed,
    output wire       level,      // filtered pin level
    output wire       fire        // capture request, valid before the edge
);
  // TODO: implement the module
endmodule


//-----------------------------------------------------------------------------
// Time base.
//
// Holds the control register, the prescaler (preload, active value, counter),
// the auto-reload register (preload, active value), the repetition counter
// and the 32-bit counter.  Produces the count tick and the update event for
// the channels.
//-----------------------------------------------------------------------------
module gen_timer_base (
    input  wire        clk,
    input  wire        rst_n,
    // register write strobes, taken at the clock edge
    input  wire        wr_ctrl,
    input  wire        wr_cnt,
    input  wire        wr_psc,
    input  wire        wr_arr,
    input  wire        wr_rcr,
    input  wire        sw_upd,     // software update request (EVT.UG)
    input  wire [31:0] wdata,
    // trigger: pin capture of channel 0
    input  wire        trig,
    // register read-back
    output wire [11:0] ctrl_q,
    output wire [31:0] cnt_q,
    output wire [15:0] psc_q,
    output wire [31:0] arr_q,
    output wire [7:0]  rcr_q,
    // to the channels and the flags
    output wire        tick,       // counter advances at this edge
    output wire        dir,        // current direction, 1 = down
    output wire        upd,        // update event at this edge
    output wire        uif_set,
    output wire [1:0]  fdiv
);
  // TODO: implement the module
endmodule


//-----------------------------------------------------------------------------
// One capture/compare channel.
//
// Compare mode (CCS = 0): CCR is the preload of the active compare value.  A
// match is taken on the count tick that finds the counter equal to the active
// value.  The output reference follows the output mode and is registered once
// more, after polarity and enable, to make the pin.
//
// Capture mode (CCS = 1): CCR receives the counter on a capture event (pin
// edge through the input conditioning, or software) and is read-only.
//-----------------------------------------------------------------------------
module gen_timer_chan (
    input  wire        clk,
    input  wire        rst_n,
    // register access
    input  wire        wr_ccmr,
    input  wire        wr_ccr,
    input  wire        sw_evt,     // software capture/compare event (EVT.CCG)
    input  wire [31:0] wdata,
    // time base
    input  wire [31:0] cnt,
    input  wire        dir,
    input  wire        tick,
    input  wire        upd,
    // capture input
    input  wire        smp_tick,
    input  wire        cap_pin,
    input  wire        level_x,    // filtered level of the paired channel
    // register read-back
    output wire [15:0] ccmr_q,
    output wire [31:0] ccr_q,
    // status
    output wire        level,      // filtered capture input
    output wire        pin_cap,    // pin capture taken at this edge
    output wire        cap_evt,    // capture (pin or software) at this edge
    output wire        ccf_set,    // channel flag set request
    // pin
    output wire        pwm
);
  // TODO: implement the module
endmodule


//-----------------------------------------------------------------------------
// Status flags, interrupt enables and interrupt request.
//
//   stat[3:0] CCF  channel capture/compare flags
//   stat[7:4] OVC  overcapture flags
//   stat[8]   UIF  update flag
//
// Flags are sticky.  A set request wins over a clear in the same cycle.  An
// overcapture is a capture that finds the channel flag still set and not being
// cleared in that same cycle.
//-----------------------------------------------------------------------------
module gen_timer_flags (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       wr_stat,
    input  wire       wr_ien,
    input  wire [8:0] wdata,
    input  wire [3:0] ccf_set,
    input  wire [3:0] cap_evt,
    input  wire [3:0] ccf_rdclr,   // capture register read clears the flag
    input  wire       uif_set,
    output wire [8:0] stat_q,
    output wire [8:0] ien_q,
    output wire       irq
);
  // TODO: implement the module
endmodule


//-----------------------------------------------------------------------------
// Top level.
//-----------------------------------------------------------------------------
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
    input  wire [3:0]  cap_i,
    output wire [3:0]  pwm_o,
    output wire        IRQ
);
  // TODO: implement the module
endmodule
