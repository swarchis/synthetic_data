//==============================================================================
// gen_r2_fable.v
//
// gen_spiflash : SPI NOR flash controller with an APB3 slave interface.
//
//   gen_spiflash   top level: APB registers, status, error flags, interrupts
//   spif_seq       operation sequencer: command start, status polling, abort
//   spif_engine    frame engine: chip-select timing, SCK, shift registers
//   spif_fifo      8-entry byte FIFO (one instance for TX, one for RX)
//   spif_sync      two-stage synchronizer for miso_i
//
// One clock (PCLK). Asynchronous, active-low reset (PRESETn).
//==============================================================================


//------------------------------------------------------------------------------
// spif_sync : two-stage synchronizer
//------------------------------------------------------------------------------
module spif_sync (
    input  wire clk,
    input  wire rst_n,
    input  wire d,
    output wire q
);
  // TODO: implement the module
endmodule


//------------------------------------------------------------------------------
// spif_fifo : 8-entry, 8-bit synchronous FIFO
//
// push is accepted only when the FIFO is not full, pop only when it is not
// empty; both are judged on the level before the clock edge. flush empties
// the FIFO and overrides a push or pop in the same cycle. rdata shows the
// oldest entry, or zero when the FIFO is empty.
//------------------------------------------------------------------------------
module spif_fifo (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       flush,
    input  wire       push,
    input  wire [7:0] wdata,
    input  wire       pop,
    output wire [7:0] rdata,
    output wire       full,
    output wire       empty,
    output wire [3:0] level
);
  // TODO: implement the module
endmodule


//------------------------------------------------------------------------------
// spif_engine : SPI frame engine
//
// Runs one frame (one chip-select assertion) per request:
//   chip-select setup, opcode, optional address, optional dummy clocks,
//   optional data bytes (to or from the FIFOs), chip-select hold.
// After the frame a deselect counter keeps the next frame from starting
// too early.
//------------------------------------------------------------------------------
module spif_engine (
    input  wire        clk,
    input  wire        rst_n,

    // configuration (live register values)
    input  wire        cfg_cpol,
    input  wire [7:0]  cfg_div,
    input  wire [1:0]  cfg_sdly,
    input  wire [3:0]  cfg_setup,
    input  wire [3:0]  cfg_hold,
    input  wire [7:0]  cfg_desel,
    input  wire [3:0]  cfg_txstart,

    // frame request from the sequencer
    input  wire        req,
    input  wire        abort,
    input  wire        f_poll,
    input  wire [7:0]  f_opcode,
    input  wire [1:0]  f_alen,
    input  wire [31:0] f_addr,
    input  wire [3:0]  f_dummy,
    input  wire        f_dir,
    input  wire [15:0] f_len,

    // TX FIFO (read side)
    input  wire        tx_empty,
    input  wire [3:0]  tx_level,
    input  wire [7:0]  tx_data,
    output wire        tx_pop,

    // RX FIFO (write side)
    input  wire        rx_full,
    output wire        rx_push,
    output wire [7:0]  rx_data,

    // serial pins
    input  wire        miso_s,
    output wire        sck_o,
    output wire        cs_n_o,
    output wire        mosi_o,

    // status
    output wire        frame_end,
    output wire        tx_starve,
    output wire        rx_block,
    output wire [2:0]  state,
    output wire [1:0]  phase,
    output wire [15:0] remain,
    output wire        desel_act
);
  // TODO: implement the module
endmodule


//------------------------------------------------------------------------------
// spif_seq : operation sequencer
//
// Accepts a command, requests its frame from the engine and, when the command
// asks for it, repeats a status-read frame at a programmable interval until
// the selected status bit reads 0 or the timeout expires. Also owns the abort
// request and the poll time base.
//------------------------------------------------------------------------------
module spif_seq (
    input  wire        clk,
    input  wire        rst_n,

    input  wire        en,

    // command interface
    input  wire        cmd_wr,
    input  wire [16:0] cmd_wdata,
    input  wire [31:0] addr_reg,
    input  wire [15:0] len_reg,
    input  wire        abort_wr,
    input  wire        stall_abort,

    // write-enable and poll configuration (live register values)
    input  wire [7:0]  wren_opcode,
    input  wire [7:0]  poll_opcode,
    input  wire [2:0]  poll_bit,
    input  wire [7:0]  poll_interval,
    input  wire [7:0]  poll_presc,
    input  wire        poll_tosel,
    input  wire [15:0] poll_timeout,

    // engine
    input  wire        eng_idle,
    input  wire        frame_end,
    input  wire [7:0]  rx_byte,
    output wire        req,
    output wire        abort,
    output wire        f_poll,
    output wire [7:0]  f_opcode,
    output wire [1:0]  f_alen,
    output wire [31:0] f_addr,
    output wire [3:0]  f_dummy,
    output wire        f_dir,
    output wire [15:0] f_len,

    // status and events
    output wire [2:0]  seq_state,
    output wire        busy,
    output wire        texp,
    output wire        ev_done,
    output wire        ev_timeout,
    output wire        ev_abort,
    output wire        ev_cmd_busy,
    output wire        ev_cmd_dis,
    output wire [16:0] cmd_q,
    output wire [7:0]  poll_stat,
    output wire [7:0]  poll_count,
    output wire [15:0] to_count
);
  // TODO: implement the module
endmodule


//------------------------------------------------------------------------------
// gen_spiflash : top level
//------------------------------------------------------------------------------
module gen_spiflash (
    input  wire        PCLK,
    input  wire        PRESETn,

    // APB3 slave
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    input  wire [31:0] PADDR,
    input  wire [31:0] PWDATA,
    output wire [31:0] PRDATA,
    output wire        PREADY,

    // interrupt
    output wire        IRQ,

    // SPI flash pins
    output wire        sck_o,
    output wire        cs_n_o,
    output wire        mosi_o,
    input  wire        miso_i
);
  // TODO: implement the module
endmodule
