// =============================================================================
//  gen_spiflash - SPI NOR flash controller with an APB3 slave interface
// =============================================================================
//
//  File layout
//    spiflash_sync    two-flop synchronizer for the MISO pin
//    spiflash_tick    SCK half-period ("tick") generator
//    spiflash_fifo    8-entry byte FIFO (one instance for TX, one for RX)
//    spiflash_txhold  one-byte holding register between the TX FIFO and the
//                     serial shifter
//    spiflash_rxpipe  MISO sample scheduler (sample delay) and receive shifter
//    spiflash_seq     operation sequencer: stages, write-enable check,
//                     polling, timeout, abort
//    spiflash_engine  frame engine: chip-select timing, bit slots, shifting
//    gen_spiflash     top level: APB registers, FIFOs, errors, interrupts
//
//  One clock (PCLK), one asynchronous active-low reset (PRESETn).
//  Everything the frame engine does happens on "tick" edges: rising PCLK edges
//  at which the divider counter is zero while the block is enabled. MISO
//  samples are taken a programmable number of PCLK cycles after the SCK rising
//  edge they belong to.
//
// =============================================================================


// -----------------------------------------------------------------------------
//  Two-flop synchronizer. Both flops reset to 1 (the idle level of a pulled-up
//  MISO line).
// -----------------------------------------------------------------------------
module spiflash_sync (
    input  wire clk,
    input  wire rst_n,
    input  wire d,
    output wire q
);
  // TODO: implement the module
endmodule


// -----------------------------------------------------------------------------
//  Tick generator.
//
//  A down counter that is cleared while the block is disabled. While enabled
//  it reloads from the divider register whenever it is zero, and otherwise
//  counts down. A tick is a cycle in which the block is enabled and the
//  counter is zero, so ticks are DIV + 1 cycles apart and a new divider value
//  is picked up at the next reload.
// -----------------------------------------------------------------------------
module spiflash_tick (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       en,
    input  wire [7:0] div,
    output wire       tick
);
  // TODO: implement the module
endmodule


// -----------------------------------------------------------------------------
//  8-entry byte FIFO.
//
//  Circular buffer with a write position, a read position and a level.
//  A push is accepted only when the FIFO is not full, a pop only when it is
//  not empty; both are judged on the state before the clock edge. A flush
//  returns positions and level to zero, wins over a push and a pop in the same
//  cycle, and leaves the stored bytes untouched. The read data output is
//  always the entry at the read position (stale when the FIFO is empty).
// -----------------------------------------------------------------------------
module spiflash_fifo (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       flush,
    input  wire       push,
    input  wire [7:0] wdata,
    input  wire       pop,
    output reg  [7:0] rdata,
    output wire [3:0] level,
    output wire       empty,
    output wire       full
);
  // TODO: implement the module
endmodule


// -----------------------------------------------------------------------------
//  TX holding register.
//
//  One byte with a "full" flag between the TX FIFO and the serial shifter.
//  Whenever it is empty and the FIFO has a byte, it pops the FIFO and takes
//  that byte; this does not depend on the block being enabled or busy. The
//  frame engine empties it on the edge where a transmit byte starts. A TX
//  flush empties it as well. The byte itself is only overwritten by a load.
// -----------------------------------------------------------------------------
module spiflash_txhold (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       flush,          // TX flush on this edge
    input  wire       take,           // a transmit byte starts on this edge
    input  wire       fifo_empty,
    input  wire [7:0] fifo_rdata,
    output wire       fifo_pop,
    output wire       full,
    output wire [7:0] data
);
  // TODO: implement the module
endmodule


// -----------------------------------------------------------------------------
//  MISO sample scheduler and receive shifter.
//
//  Every slot midpoint (SCK rising edge) schedules one sample. The sample is
//  taken "dly" PCLK cycles later (0 to 3): the midpoint event travels through
//  a three-stage delay line and is picked up at the tap selected by the sample
//  delay of the frame. Two marks travel with the event: "this is the eighth
//  slot of a receive byte" and "this is the eighth slot of a status byte".
//  When a marked event is picked up, the byte made of the last seven samples
//  and the current one is complete.
//
//  Nothing removes an event from the line: a scheduled sample is always
//  taken, also when the frame it belongs to has ended, was aborted or was cut
//  off by disabling the block.
// -----------------------------------------------------------------------------
module spiflash_rxpipe (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       mid,            // slot midpoint on this edge
    input  wire       mid_rx,         // ... of the eighth slot of a receive byte
    input  wire       mid_sr,         // ... of the eighth slot of a status byte
    input  wire [1:0] dly,            // sample delay of the frame
    input  wire       miso_s,         // synchronized MISO
    output wire       rx_done,        // a receive byte completes on this edge
    output wire       sr_done,        // a status byte completes on this edge
    output wire [7:0] rbyte           // the completed byte
);
  // TODO: implement the module
endmodule


// -----------------------------------------------------------------------------
//  Operation sequencer.
//
//  An operation is started by an accepted write to CMD and walks through up to
//  five stages:
//      WAIT  repeated status-read frames until the    (only if CMD.WAIT)
//            flash reports ready
//      WREN  a one-byte write-enable frame           (only if CMD.WREN)
//      WCHK  one status-read frame that must show    (only if CMD.WREN and
//            the write-enable latch (bit 1) set       CMD.WCHK)
//      CMD   the command frame
//      POLL  repeated status-read frames              (only if CMD.POLL)
//  The sequencer asks the frame engine for frames ("go"), counts the remaining
//  data bytes, runs the poll interval and poll timeout counters, evaluates the
//  status byte at the end of every status-read frame, remembers that the
//  command frame was cut short by a stall, and owns the abort request.
// -----------------------------------------------------------------------------
module spiflash_seq (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        en,
    input  wire        tick,
    // command start
    input  wire        cmd_accept,     // accepted CMD write on this edge
    input  wire        cmd_wren_in,    // WREN bit of the value being written
    input  wire        cmd_wait_in,    // WAIT bit of the value being written
    input  wire [15:0] len,            // LEN register
    input  wire        cmd_poll,       // stored CMD.POLL
    input  wire        cmd_wren,       // stored CMD.WREN
    input  wire        cmd_wchk,       // stored CMD.WCHK
    // abort request (CTRL write with ABORT = 1)
    input  wire        abort_wr,
    // poll configuration
    input  wire [7:0]  poll_mask,
    input  wire [7:0]  poll_match,
    input  wire        poll_any,
    input  wire [15:0] poll_interval,
    input  wire [23:0] poll_timeout,
    // from the frame engine and the receive path
    input  wire        frame_done,     // chip select rises at a frame end
    input  wire        data_start,     // a command data byte starts
    input  wire        stall_giveup,   // a stalled data byte is given up
    input  wire        sr_done,        // a status byte completes
    input  wire [7:0]  sr_data,
    // state
    output wire [2:0]  stage,
    output wire        busy,
    output wire        fail,           // the command frame was cut short
    output wire        abort_pend,
    output wire        abort_op,       // abort is carried out on this edge
    output wire        go,             // frame request
    // events (one cycle each)
    output wire        ev_done,
    output wire        ev_tmo,
    output wire        ev_abt,
    output wire        ev_welerr,
    // readable state
    output wire [15:0] remain,
    output wire [7:0]  poll_status,
    output wire [3:0]  poll_count,
    output wire        poll_armed,
    output wire [23:0] poll_timer
);
  // TODO: implement the module
endmodule


// -----------------------------------------------------------------------------
//  Frame engine.
//
//  A frame is: chip select low, a setup time, a sequence of units, a hold
//  time, chip select high. A unit is a group of bit slots: the opcode byte,
//  one address byte, the dummy cycles, or one data byte. A bit slot is two
//  ticks long: SCK goes low and MOSI changes at the slot start, SCK goes high
//  at the midpoint. Outside bit slots SCK rests at the level of the active
//  SPI mode, which follows the MODE3 control bit only while chip select is
//  high.
//
//  Every state change happens on a tick. An abort wins over whatever else the
//  tick would have done.
// -----------------------------------------------------------------------------
module spiflash_engine (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        en,
    input  wire        tick,
    // from the sequencer
    input  wire        go,
    input  wire        abort_op,
    input  wire [2:0]  stage,
    input  wire        remain_nz,
    // configuration
    input  wire        mode3,
    input  wire [1:0]  rxdly,
    input  wire [7:0]  cmd_opcode,
    input  wire [1:0]  cmd_abytes,
    input  wire [3:0]  cmd_dummy,
    input  wire        cmd_dir,
    input  wire [31:0] addr,
    input  wire [7:0]  rdsr_opcode,
    input  wire [7:0]  wren_opcode,
    input  wire [3:0]  cs_setup,
    input  wire [3:0]  cs_hold,
    input  wire [7:0]  cs_desel,
    input  wire [7:0]  stall_max,
    // transmit and receive buffers
    input  wire        hold_full,      // TX holding register has a byte
    input  wire [7:0]  hold_data,
    input  wire        tx_ready,       // TX FIFO level >= TX watermark
    input  wire        rx_full,
    input  wire        rx_high,        // RX FIFO level >  RX watermark
    output wire        tx_take,        // a transmit byte starts
    output wire        data_start,     // a command data byte starts
    // to the sample scheduler
    output wire        mid,
    output wire        mid_rx,
    output wire        mid_sr,
    output wire [1:0]  frame_dly,
    // serial pins
    output wire        cs_n,
    output wire        sck,
    output wire        mosi,
    // to the sequencer and the interrupt logic
    output wire        frame_done,
    output wire        stall_begin,
    output wire        stall_giveup,
    // status
    output wire [2:0]  phase,
    output wire        mode3_act
);
  // TODO: implement the module
endmodule


// -----------------------------------------------------------------------------
//  Top level: APB3 slave, registers, FIFOs, error flags and interrupts.
// -----------------------------------------------------------------------------
module gen_spiflash (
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
    output wire        sck_o,
    output wire        cs_n_o,
    output wire        mosi_o,
    input  wire        miso_i
);
  // TODO: implement the module
endmodule
