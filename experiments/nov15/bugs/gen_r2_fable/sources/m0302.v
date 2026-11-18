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

    reg meta;
    reg sync;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            meta <= 1'b1;
            sync <= 1'b1;
        end else begin
            meta <= d;
            sync <= meta;
        end
    end

    assign q = sync;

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

    reg [7:0] cnt;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            cnt <= 8'd0;
        else if (!en)
            cnt <= 8'd0;
        else if (cnt == 8'd0)
            cnt <= div;
        else
            cnt <= cnt - 8'd1;
    end

    assign tick = en && (cnt == 8'd0);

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
//  In overwrite mode a push onto a full FIFO is accepted and the oldest
//  entry is discarded (the read position advances as for a pop).
// -----------------------------------------------------------------------------
module spiflash_fifo (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       flush,
    input  wire       ovw,            // overwrite the oldest entry when full
    input  wire       push,
    input  wire [7:0] wdata,
    input  wire       pop,
    output reg  [7:0] rdata,
    output wire [3:0] level,
    output wire       empty,
    output wire       full
);

    reg [7:0] m0;
    reg [7:0] m1;
    reg [7:0] m2;
    reg [7:0] m3;
    reg [7:0] m4;
    reg [7:0] m5;
    reg [7:0] m6;
    reg [7:0] m7;

    reg [2:0] wp;
    reg [2:0] rp;
    reg [3:0] cnt;

    assign empty = (cnt == 4'd0);
    assign full  = (cnt == 4'd8);
    assign level = cnt;

    wire do_push = push && (!full || ovw) && !flush;
    wire do_pop  = (pop || (push && full && ovw)) && !empty && !flush;

    // storage
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            m0 <= 8'h00;
            m1 <= 8'h00;
            m2 <= 8'h00;
            m3 <= 8'h00;
            m4 <= 8'h00;
            m5 <= 8'h00;
            m6 <= 8'h00;
            m7 <= 8'h00;
        end else if (do_push) begin
            case (wp)
                3'd0:    m0 <= wdata;
                3'd1:    m1 <= wdata;
                3'd2:    m2 <= wdata;
                3'd3:    m3 <= wdata;
                3'd4:    m4 <= wdata;
                3'd5:    m5 <= wdata;
                3'd6:    m6 <= wdata;
                default: m7 <= wdata;
            endcase
        end
    end

    // positions and level
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wp  <= 3'd0;
            rp  <= 3'd0;
            cnt <= 4'd0;
        end else if (flush) begin
            wp  <= 3'd0;
            rp  <= 3'd0;
            cnt <= 4'd0;
        end else begin
            if (do_push)
                wp <= wp + 3'd1;
            if (do_pop)
                rp <= rp + 3'd1;
            if (do_push && !do_pop)
                cnt <= cnt + 4'd1;
            else if (do_pop && !do_push)
                cnt <= cnt - 4'd1;
        end
    end

    // read data: the entry at the read position
    always @* begin
        case (rp)
            3'd0:    rdata = m0;
            3'd1:    rdata = m1;
            3'd2:    rdata = m2;
            3'd3:    rdata = m3;
            3'd4:    rdata = m4;
            3'd5:    rdata = m5;
            3'd6:    rdata = m6;
            default: rdata = m7;
        endcase
    end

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

    reg       full_r;
    reg [7:0] data_r;

    wire load = !flush && !full_r && !fifo_empty;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            full_r <= 1'b0;
            data_r <= 8'h00;
        end else if (flush) begin
            full_r <= 1'b0;
        end else if (take) begin
            full_r <= 1'b0;
        end else if (load) begin
            full_r <= 1'b1;
            data_r <= fifo_rdata;
        end
    end

    assign fifo_pop = load;
    assign full     = full_r;
    assign data     = data_r;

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

    // event = {status mark, receive mark, valid}
    wire [2:0] p0 = {mid_sr, mid_rx, mid};
    reg  [2:0] p1;
    reg  [2:0] p2;
    reg  [2:0] p3;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            p1 <= 3'b000;
            p2 <= 3'b000;
            p3 <= 3'b000;
        end else begin
            p1 <= p0;
            p2 <= p1;
            p3 <= p2;
        end
    end

    reg [2:0] tap;

    always @* begin
        case (dly)
            2'd0:    tap = p0;
            2'd1:    tap = p1;
            2'd2:    tap = p2;
            default: tap = p3;
        endcase
    end

    wire sample = tap[0];

    // the last seven samples
    reg [6:0] sh;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            sh <= 7'h00;
        else if (sample)
            sh <= {sh[5:0], miso_s};
    end

    assign rx_done = tap[1];
    assign sr_done = tap[2];
    assign rbyte   = {sh, miso_s};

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
//  A soft abort (XCTRL.SOFTABT) is not carried out inside a frame: it waits
//  for the frame end, which then ends the operation instead of advancing it.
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
    input  wire        soft_abt,       // XCTRL.SOFTABT
    input  wire        cs_n,           // chip select (1: between frames)
    // poll configuration
    input  wire [7:0]  poll_mask,
    input  wire [7:0]  poll_match,
    input  wire        poll_any,
    input  wire [15:0] poll_interval,
    input  wire [23:0] poll_timeout,
    input  wire [3:0]  poll_max,       // XCTRL.PMAX: status byte limit, 0 = none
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

    localparam [2:0] SG_IDLE = 3'd0;
    localparam [2:0] SG_WREN = 3'd1;
    localparam [2:0] SG_WCHK = 3'd2;
    localparam [2:0] SG_CMD  = 3'd3;
    localparam [2:0] SG_POLL = 3'd4;
    localparam [2:0] SG_WAIT = 3'd5;

    reg [2:0]  stage_r;
    reg        fail_r;
    reg        abort_pend_r;
    reg [15:0] remain_r;
    reg [15:0] ivl_r;
    reg [23:0] tmo_r;
    reg        tmo_armed_r;
    reg [7:0]  poll_status_r;
    reg [3:0]  poll_count_r;

    wire busy_w  = (stage_r != SG_IDLE);

    // The abort is carried out on the first tick with the request pending;
    // a soft abort only on a tick between frames, or at the frame end.
    wire abort_w  = abort_pend_r && tick && busy_w && (!soft_abt || cs_n);
    wire soft_end = abort_pend_r && soft_abt && frame_done;

    // End of a frame, by stage (not when a soft abort takes the frame end).
    wire fdone    = frame_done && !soft_end;
    wire wren_end = fdone && (stage_r == SG_WREN);
    wire wchk_end = fdone && (stage_r == SG_WCHK);
    wire cmd_end  = fdone && (stage_r == SG_CMD);
    wire poll_end = fdone && (stage_r == SG_POLL);
    wire wait_end = fdone && (stage_r == SG_WAIT);

    // The ready wait and the status polling share the interval counter, the
    // timeout counter and the evaluation of the status byte.
    wire in_poll  = (stage_r == SG_POLL) || (stage_r == SG_WAIT);
    wire eval_end = poll_end || wait_end;

    // Write-enable check: the write-enable latch is bit 1 of the status byte.
    wire wel_ok = poll_status_r[1];

    // Status evaluation at the end of a ready-wait or polling frame.
    wire [7:0] sr_diff      = poll_status_r ^ poll_match;
    wire       match_all    = ((sr_diff & poll_mask) == 8'h00);
    wire       match_any    = ((~sr_diff & poll_mask) != 8'h00);
    wire       poll_ready   = poll_any ? match_any : match_all;
    wire       poll_expired = (tmo_armed_r && (tmo_r == 24'd0)) ||
                              ((poll_max != 4'd0) && (poll_count_r >= poll_max));

    // A command frame that was cut short by a stall that ran out of time ends
    // the operation: no polling, no "done".
    wire cmd_fail   = cmd_end && fail_r;
    wire cmd_good   = cmd_end && !fail_r;

    wire wait_start = cmd_accept && cmd_wait_in;
    wire wait_ready = wait_end && poll_ready;
    wire poll_start = cmd_good && cmd_poll;
    wire done_w     = (cmd_good && !cmd_poll) || (poll_end && poll_ready);
    wire tmo_w      = eval_end && !poll_ready && poll_expired;
    wire again_w    = eval_end && !poll_ready && !poll_expired;
    wire welerr_w   = wchk_end && !wel_ok;

    // ---- stage ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            stage_r <= SG_IDLE;
        else if (!en)
            stage_r <= SG_IDLE;
        else if (abort_w || soft_end)
            stage_r <= SG_IDLE;
        else if (cmd_accept) begin
            // also on the edge where a chained operation completes
            if (cmd_wait_in)
                stage_r <= SG_WAIT;
            else
                stage_r <= cmd_wren_in ? SG_WREN : SG_CMD;
        end else if (wait_ready)
            stage_r <= cmd_wren ? SG_WREN : SG_CMD;
        else if (wren_end)
            stage_r <= cmd_wchk ? SG_WCHK : SG_CMD;
        else if (wchk_end)
            stage_r <= wel_ok ? SG_CMD : SG_IDLE;
        else if (poll_start)
            stage_r <= SG_POLL;
        else if (done_w || tmo_w || cmd_fail)
            stage_r <= SG_IDLE;
    end

    // ---- failed-frame flag: set when a stall is given up, cleared when the
    //      next command is accepted ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            fail_r <= 1'b0;
        else if (cmd_accept)
            fail_r <= 1'b0;
        else if (stall_giveup)
            fail_r <= 1'b1;
    end

    // ---- abort request ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            abort_pend_r <= 1'b0;
        else if (!en)
            abort_pend_r <= 1'b0;
        else if (abort_wr && busy_w)
            abort_pend_r <= 1'b1;
        else if (tick && (!soft_abt || cs_n || frame_done))
            abort_pend_r <= 1'b0;
    end

    // ---- remaining data bytes: counted when a byte starts ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            remain_r <= 16'd0;
        else if (cmd_accept)
            remain_r <= len;
        else if (data_start)
            remain_r <= remain_r - 16'd1;
    end

    // ---- poll interval counter ----
    //  The ready wait starts with the counter at zero (first status read at
    //  once); status polling starts with a full interval.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ivl_r <= 16'd0;
        else if (poll_start || again_w)
            ivl_r <= poll_interval;
        else if (wait_start)
            ivl_r <= 16'd0;
        else if (in_poll && (ivl_r != 16'd0))
            ivl_r <= ivl_r - 16'd1;
    end

    // ---- poll timeout counter ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tmo_r       <= 24'd0;
            tmo_armed_r <= 1'b0;
        end else if (poll_start || wait_start) begin
            tmo_r       <= poll_timeout;
            tmo_armed_r <= (poll_timeout != 24'd0);
        end else if (in_poll && (tmo_r != 24'd0)) begin
            tmo_r       <= tmo_r - 24'd1;
        end
    end

    // ---- last status byte and number of status bytes ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            poll_status_r <= 8'h00;
        else if (sr_done)
            poll_status_r <= sr_data;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            poll_count_r <= 4'd0;
        else if (poll_start || wait_start)
            poll_count_r <= 4'd0;
        else if (sr_done && (poll_count_r != 4'hF))
            poll_count_r <= poll_count_r + 4'd1;
    end

    // A frame is requested during the WREN, WCHK and CMD stages, and during
    // the WAIT and POLL stages once the interval counter has run out.
    assign go = (stage_r == SG_WREN) ||
                (stage_r == SG_WCHK) ||
                (stage_r == SG_CMD)  ||
                (in_poll && (ivl_r == 16'd0));

    assign stage       = stage_r;
    assign busy        = busy_w;
    assign fail        = fail_r;
    assign abort_pend  = abort_pend_r;
    assign abort_op    = abort_w;
    assign ev_done     = done_w;
    assign ev_tmo      = tmo_w;
    assign ev_abt      = abort_w || soft_end;
    assign ev_welerr   = welerr_w;
    assign remain      = remain_r;
    assign poll_status = poll_status_r;
    assign poll_count  = poll_count_r;
    assign poll_armed  = tmo_armed_r;
    assign poll_timer  = tmo_r;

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

    // engine state
    localparam [2:0] ST_IDLE  = 3'd0;   // chip select high
    localparam [2:0] ST_SETUP = 3'd1;   // chip select low, before the opcode
    localparam [2:0] ST_LO    = 3'd2;   // first half of a bit slot
    localparam [2:0] ST_HI    = 3'd3;   // second half of a bit slot
    localparam [2:0] ST_WAIT  = 3'd4;   // stalled before a data byte
    localparam [2:0] ST_HOLD  = 3'd5;   // after the last unit

    // unit in progress
    localparam [1:0] U_OPC   = 2'd0;
    localparam [1:0] U_ADDR  = 2'd1;
    localparam [1:0] U_DUMMY = 2'd2;
    localparam [1:0] U_DATA  = 2'd3;

    // what follows at a unit boundary
    localparam [2:0] N_OPC   = 3'd0;
    localparam [2:0] N_ADDR  = 3'd1;
    localparam [2:0] N_DUMMY = 3'd2;
    localparam [2:0] N_DATA  = 3'd3;
    localparam [2:0] N_HOLD  = 3'd4;

    // sequencer stages
    localparam [2:0] SG_WREN = 3'd1;
    localparam [2:0] SG_WCHK = 3'd2;
    localparam [2:0] SG_CMD  = 3'd3;
    localparam [2:0] SG_POLL = 3'd4;
    localparam [2:0] SG_WAIT = 3'd5;

    reg [2:0] state;
    reg [1:0] unit;
    reg [3:0] bcnt;      // bit slots left in the unit after the current one
    reg [1:0] abcnt;     // address bytes left after the current one
    reg [3:0] cnt;       // setup / hold counter
    reg [7:0] desel;     // deselect counter
    reg [7:0] stcnt;     // stall counter
    reg       stlim;     // the current stall has a time limit
    reg [7:0] txsh;      // bits still to send in the current unit
    reg       cs_n_r;
    reg       sck_r;
    reg       mosi_r;
    reg       mode3_act_r;
    reg [1:0] frame_dly_r;

    wire st_idle  = (state == ST_IDLE);
    wire st_setup = (state == ST_SETUP);
    wire st_lo    = (state == ST_LO);
    wire st_hi    = (state == ST_HI);
    wire st_wait  = (state == ST_WAIT);
    wire st_hold  = (state == ST_HOLD);

    wire is_wren  = (stage == SG_WREN);
    wire is_sr    = (stage == SG_WCHK) || (stage == SG_POLL) ||
                    (stage == SG_WAIT);
    wire is_cmd   = (stage == SG_CMD);

    // ---- what follows the current unit ----
    reg [2:0] nxt;

    always @* begin
        nxt = N_HOLD;
        if (st_setup) begin
            nxt = N_OPC;
        end else if (st_wait) begin
            nxt = N_DATA;
        end else begin
            case (unit)
                U_OPC: begin
                    if (is_wren)
                        nxt = N_HOLD;
                    else if (is_sr)
                        nxt = N_DATA;
                    else if (cmd_abytes != 2'd0)
                        nxt = N_ADDR;
                    else if (cmd_dummy != 4'd0)
                        nxt = N_DUMMY;
                    else if (remain_nz)
                        nxt = N_DATA;
                    else
                        nxt = N_HOLD;
                end
                U_ADDR: begin
                    if (abcnt != 2'd0)
                        nxt = N_ADDR;
                    else if (cmd_dummy != 4'd0)
                        nxt = N_DUMMY;
                    else if (remain_nz)
                        nxt = N_DATA;
                    else
                        nxt = N_HOLD;
                end
                U_DUMMY: begin
                    if (remain_nz)
                        nxt = N_DATA;
                    else
                        nxt = N_HOLD;
                end
                default: begin
                    // U_DATA
                    if (is_cmd && remain_nz)
                        nxt = N_DATA;
                    else
                        nxt = N_HOLD;
                end
            endcase
        end
    end

    // At the end of a unit, a command data byte needs a byte to send (in the
    // holding register) or room for a byte to receive. Once the engine has
    // stalled, the byte starts only when the resume condition of its side is
    // met: a byte in the holding register and at least TXWM more in the TX
    // FIFO for a transmit, no more than RXWM bytes (and room) in the RX FIFO
    // for a receive. The status byte of a status-read frame needs neither.
    // A stall with a time limit (STALLMAX not zero when it began) is given up
    // when it has lasted too long: the frame goes to its hold time instead.
    wire fifo_go     = cmd_dir ? hold_full : !rx_full;
    wire fifo_resume = cmd_dir ? (hold_full && tx_ready) : (!rx_high && !rx_full);
    wire data_ok     = is_sr || (st_wait ? fifo_resume : fifo_go);

    // ---- tick events ----
    wire act          = tick && !abort_op;

    wire ev_start     = act && st_idle && go && (desel == 8'd0);
    wire ev_setup_dec = act && st_setup && (cnt != 4'd0);
    wire boundary     = act && ((st_setup && (cnt == 4'd0)) ||
                                (st_hi && (bcnt == 4'd0)) ||
                                st_wait);
    wire ev_unit      = boundary && (nxt != N_HOLD) &&
                        ((nxt != N_DATA) || data_ok);
    wire ev_block     = boundary && (nxt == N_DATA) && !data_ok;
    wire ev_giveup    = ev_block && st_wait && stlim && (stcnt == 8'd0);
    wire ev_wait      = ev_block && !ev_giveup;
    wire ev_hold      = (boundary && (nxt == N_HOLD)) || ev_giveup;
    wire ev_bit       = act && st_hi && (bcnt != 4'd0);
    wire ev_mid       = act && st_lo;
    wire ev_hold_dec  = act && st_hold && (cnt != 4'd0);
    wire ev_end       = act && st_hold && (cnt == 4'd0);
    wire ev_abort_cs  = abort_op && !cs_n_r;

    // ---- byte selection for the unit that starts ----
    wire [1:0] aidx = (unit == U_ADDR) ? (abcnt - 2'd1) :
                      (cmd_abytes[1] ? 2'd3 : 2'd2);

    reg [7:0] abyte;

    always @* begin
        case (aidx)
            2'd3:    abyte = addr[31:24];
            2'd2:    abyte = addr[23:16];
            2'd1:    abyte = addr[15:8];
            default: abyte = addr[7:0];
        endcase
    end

    reg [7:0] ubyte;
    reg [3:0] ubits;

    always @* begin
        case (nxt)
            N_OPC: begin
                if (is_wren)
                    ubyte = wren_opcode;
                else if (is_sr)
                    ubyte = rdsr_opcode;
                else
                    ubyte = cmd_opcode;
                ubits = 4'd7;
            end
            N_ADDR: begin
                ubyte = abyte;
                ubits = 4'd7;
            end
            N_DUMMY: begin
                ubyte = 8'h00;
                ubits = cmd_dummy - 4'd1;
            end
            N_DATA: begin
                if (cmd_dir && is_cmd)
                    ubyte = hold_data;
                else
                    ubyte = 8'h00;
                ubits = 4'd7;
            end
            default: begin
                ubyte = 8'h00;
                ubits = 4'd7;
            end
        endcase
    end

    // ---- state ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            state <= ST_IDLE;
        else if (!en)
            state <= ST_IDLE;
        else if (abort_op)
            state <= ST_IDLE;
        else if (ev_start)
            state <= ST_SETUP;
        else if (ev_unit || ev_bit)
            state <= ST_LO;
        else if (ev_mid)
            state <= ST_HI;
        else if (ev_wait)
            state <= ST_WAIT;
        else if (ev_hold)
            state <= ST_HOLD;
        else if (ev_end)
            state <= ST_IDLE;
    end

    // ---- unit bookkeeping ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            unit  <= U_OPC;
            bcnt  <= 4'd0;
            abcnt <= 2'd0;
        end else if (ev_unit) begin
            unit  <= nxt[1:0];
            bcnt  <= ubits;
            if (nxt == N_ADDR)
                abcnt <= aidx;
        end else if (ev_bit) begin
            bcnt  <= bcnt - 4'd1;
        end
    end

    // ---- setup / hold counter ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            cnt <= 4'd0;
        else if (ev_start)
            cnt <= cs_setup;
        else if (ev_hold)
            cnt <= cs_hold;
        else if (ev_setup_dec || ev_hold_dec)
            cnt <= cnt - 4'd1;
    end

    // ---- stall counter ----
    //  Loaded when a stall begins; counts the ticks on which the stalled byte
    //  still cannot start. With a limit, the stall is given up on the first
    //  such tick that finds the counter at zero.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            stcnt <= 8'd0;
            stlim <= 1'b0;
        end else if (ev_wait && !st_wait) begin
            stcnt <= stall_max;
            stlim <= (stall_max != 8'd0);
        end else if (ev_wait && (stcnt != 8'd0)) begin
            stcnt <= stcnt - 8'd1;
        end
    end

    // ---- deselect counter ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            desel <= 8'd0;
        else if (!en)
            desel <= 8'd0;
        else if (ev_end || ev_abort_cs)
            desel <= cs_desel;
        else if (tick && (desel != 8'd0))
            desel <= desel - 8'd1;
    end

    // ---- chip select ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            cs_n_r <= 1'b1;
        else if (!en)
            cs_n_r <= 1'b1;
        else if (abort_op)
            cs_n_r <= 1'b1;
        else if (ev_start)
            cs_n_r <= 1'b0;
        else if (ev_end)
            cs_n_r <= 1'b1;
    end

    // ---- active SPI mode: follows MODE3 only while chip select is high ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            mode3_act_r <= 1'b0;
        else if (cs_n_r)
            mode3_act_r <= mode3;
    end

    // ---- sample delay of the frame: taken when the frame starts ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            frame_dly_r <= 2'd0;
        else if (ev_start)
            frame_dly_r <= rxdly;
    end

    // ---- serial clock ----
    //  slot start: 0, slot midpoint: 1, held inside a slot between ticks,
    //  level of the active mode everywhere else.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            sck_r <= 1'b0;
        else if (!en)
            sck_r <= mode3_act_r;
        else if (abort_op)
            sck_r <= mode3_act_r;
        else if (ev_unit || ev_bit)
            sck_r <= 1'b0;
        else if (ev_mid)
            sck_r <= 1'b1;
        else if (ev_wait || ev_hold || !(st_lo || st_hi))
            sck_r <= mode3_act_r;
    end

    // ---- transmit shift register and MOSI ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            mosi_r <= 1'b0;
            txsh   <= 8'h00;
        end else if (!en) begin
            mosi_r <= 1'b0;
        end else if (ev_unit) begin
            mosi_r <= ubyte[7];
            txsh   <= {ubyte[6:0], 1'b0};
        end else if (ev_bit) begin
            mosi_r <= txsh[7];
            txsh   <= {txsh[6:0], 1'b0};
        end
    end

    // ---- data bytes ----
    //  A command data byte is counted (and, for a transmit, taken from the
    //  holding register) on the edge where it starts. Its last midpoint is
    //  marked for the sample scheduler, as is that of a status byte.
    wire data_unit = ev_unit && (nxt == N_DATA);
    wire last_mid  = ev_mid && (bcnt == 4'd0) && (unit == U_DATA);

    assign data_start  = data_unit && is_cmd;
    assign tx_take     = data_unit && is_cmd && cmd_dir;

    assign mid         = ev_mid;
    assign mid_rx      = last_mid && is_cmd && !cmd_dir;
    assign mid_sr      = last_mid && is_sr;
    assign frame_dly   = frame_dly_r;

    assign frame_done   = ev_end;
    assign stall_begin  = ev_wait && !st_wait;
    assign stall_giveup = ev_giveup;

    assign cs_n      = cs_n_r;
    assign sck       = sck_r;
    assign mosi      = mosi_r;
    assign mode3_act = mode3_act_r;

    // ---- phase for the STATUS register ----
    reg [2:0] phase_r;

    always @* begin
        case (state)
            ST_IDLE:  phase_r = 3'd0;
            ST_SETUP: phase_r = 3'd1;
            ST_WAIT:  phase_r = 3'd7;
            ST_HOLD:  phase_r = 3'd6;
            default: begin
                // inside a bit slot: 2 opcode, 3 address, 4 dummy, 5 data
                case (unit)
                    U_OPC:   phase_r = 3'd2;
                    U_ADDR:  phase_r = 3'd3;
                    U_DUMMY: phase_r = 3'd4;
                    default: phase_r = 3'd5;
                endcase
            end
        endcase
    end

    assign phase = phase_r;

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

    // register word indices (offset / 4)
    localparam [5:0] IDX_CTRL     = 6'd0;    // 0x00
    localparam [5:0] IDX_CLKDIV   = 6'd1;    // 0x04
    localparam [5:0] IDX_CSTIME   = 6'd2;    // 0x08
    localparam [5:0] IDX_CMD      = 6'd3;    // 0x0C
    localparam [5:0] IDX_ADDR     = 6'd4;    // 0x10
    localparam [5:0] IDX_LEN      = 6'd5;    // 0x14
    localparam [5:0] IDX_REMAIN   = 6'd6;    // 0x18
    localparam [5:0] IDX_TXDATA   = 6'd7;    // 0x1C
    localparam [5:0] IDX_RXDATA   = 6'd8;    // 0x20
    localparam [5:0] IDX_STATUS   = 6'd9;    // 0x24
    localparam [5:0] IDX_WMARK    = 6'd10;   // 0x28
    localparam [5:0] IDX_AUXOP    = 6'd11;   // 0x2C
    localparam [5:0] IDX_POLLCFG  = 6'd12;   // 0x30
    localparam [5:0] IDX_POLLIVL  = 6'd13;   // 0x34
    localparam [5:0] IDX_POLLTMO  = 6'd14;   // 0x38
    localparam [5:0] IDX_POLLSTAT = 6'd15;   // 0x3C
    localparam [5:0] IDX_POLLTMR  = 6'd16;   // 0x40
    localparam [5:0] IDX_ERRSTAT  = 6'd17;   // 0x44
    localparam [5:0] IDX_RIS      = 6'd18;   // 0x48
    localparam [5:0] IDX_IE       = 6'd19;   // 0x4C
    localparam [5:0] IDX_MIS      = 6'd20;   // 0x50
    localparam [5:0] IDX_XCTRL    = 6'd21;   // 0x54
    localparam [5:0] IDX_XSTAT    = 6'd22;   // 0x58

    // ------------------------------------------------------------------
    //  APB decode
    // ------------------------------------------------------------------
    assign PREADY = 1'b1;

    wire       apb_write = PSEL && PENABLE && PWRITE;
    wire       apb_read  = PSEL && PENABLE && !PWRITE;
    wire [5:0] reg_idx   = PADDR[7:2];

    wire wr_ctrl    = apb_write && (reg_idx == IDX_CTRL);
    wire wr_clkdiv  = apb_write && (reg_idx == IDX_CLKDIV);
    wire wr_cstime  = apb_write && (reg_idx == IDX_CSTIME);
    wire wr_cmd     = apb_write && (reg_idx == IDX_CMD);
    wire wr_addr    = apb_write && (reg_idx == IDX_ADDR);
    wire wr_len     = apb_write && (reg_idx == IDX_LEN);
    wire wr_txdata  = apb_write && (reg_idx == IDX_TXDATA);
    wire wr_wmark   = apb_write && (reg_idx == IDX_WMARK);
    wire wr_auxop   = apb_write && (reg_idx == IDX_AUXOP);
    wire wr_pollcfg = apb_write && (reg_idx == IDX_POLLCFG);
    wire wr_pollivl = apb_write && (reg_idx == IDX_POLLIVL);
    wire wr_polltmo = apb_write && (reg_idx == IDX_POLLTMO);
    wire wr_errstat = apb_write && (reg_idx == IDX_ERRSTAT);
    wire wr_ris     = apb_write && (reg_idx == IDX_RIS);
    wire wr_ie      = apb_write && (reg_idx == IDX_IE);
    wire wr_xctrl   = apb_write && (reg_idx == IDX_XCTRL);
    wire wr_xstat   = apb_write && (reg_idx == IDX_XSTAT);
    wire rd_rxdata  = apb_read  && (reg_idx == IDX_RXDATA);
    wire rd_errstat = apb_read  && (reg_idx == IDX_ERRSTAT);

    // ------------------------------------------------------------------
    //  Configuration registers
    // ------------------------------------------------------------------
    reg        en;
    reg        mode3;
    reg        ainc;
    reg [7:0]  clkdiv;
    reg [1:0]  rxdly;
    reg [3:0]  cs_setup;
    reg [3:0]  cs_hold;
    reg [7:0]  cs_desel;
    reg [7:0]  cs_stallmax;
    reg [31:0] addr;
    reg [15:0] len;
    reg [3:0]  txwm;
    reg [3:0]  rxwm;
    reg [7:0]  rdsr_op;
    reg [7:0]  wren_op;
    reg [7:0]  poll_mask;
    reg [7:0]  poll_match;
    reg        poll_any;
    reg [15:0] poll_ivl;
    reg [23:0] poll_tmo;
    reg [6:0]  ie;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            en    <= 1'b0;
            mode3 <= 1'b0;
            ainc  <= 1'b0;
        end else if (wr_ctrl) begin
            en    <= PWDATA[0];
            mode3 <= PWDATA[1];
            ainc  <= PWDATA[2];
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            clkdiv <= 8'h01;
            rxdly  <= 2'd0;
        end else if (wr_clkdiv) begin
            clkdiv <= PWDATA[7:0];
            rxdly  <= PWDATA[9:8];
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            cs_setup    <= 4'h1;
            cs_hold     <= 4'h1;
            cs_desel    <= 8'h02;
            cs_stallmax <= 8'h00;
        end else if (wr_cstime) begin
            cs_setup    <= PWDATA[3:0];
            cs_hold     <= PWDATA[7:4];
            cs_desel    <= PWDATA[15:8];
            cs_stallmax <= PWDATA[23:16];
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            len <= 16'h0000;
        else if (wr_len)
            len <= PWDATA[15:0];
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            txwm <= 4'h0;
            rxwm <= 4'h0;
        end else if (wr_wmark) begin
            txwm <= PWDATA[3:0];
            rxwm <= PWDATA[11:8];
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            rdsr_op <= 8'h05;
            wren_op <= 8'h06;
        end else if (wr_auxop) begin
            rdsr_op <= PWDATA[7:0];
            wren_op <= PWDATA[15:8];
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            poll_mask  <= 8'h01;
            poll_match <= 8'h00;
            poll_any   <= 1'b0;
        end else if (wr_pollcfg) begin
            poll_mask  <= PWDATA[7:0];
            poll_match <= PWDATA[15:8];
            poll_any   <= PWDATA[16];
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            poll_ivl <= 16'h0010;
        else if (wr_pollivl)
            poll_ivl <= PWDATA[15:0];
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            poll_tmo <= 24'h001000;
        else if (wr_polltmo)
            poll_tmo <= PWDATA[23:0];
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            ie <= 7'h00;
        else if (wr_ie)
            ie <= PWDATA[6:0];
    end

    // Extended control. Every field resets to the behaviour without it.
    reg        x_chain;      // [0]    a CMD write may start on a completion edge
    reg        x_softabt;    // [1]    abort waits for the end of the frame
    reg        x_divlock;    // [2]    DIV changes wait for the end of the frame
    reg        x_errcor;     // [3]    reading ERRSTAT clears it
    reg        x_rxovw;      // [4]    RX overflow discards the oldest byte
    reg [1:0]  x_awrap;      // [6:5]  auto-increment wrap boundary
    reg [3:0]  x_pmax;       // [11:8] status byte limit of WAIT / POLL

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            x_chain   <= 1'b0;
            x_softabt <= 1'b0;
            x_divlock <= 1'b0;
            x_errcor  <= 1'b0;
            x_rxovw   <= 1'b0;
            x_awrap   <= 2'd0;
            x_pmax    <= 4'd0;
        end else if (wr_xctrl) begin
            x_chain   <= PWDATA[0];
            x_softabt <= PWDATA[1];
            x_divlock <= PWDATA[2];
            x_errcor  <= PWDATA[3];
            x_rxovw   <= PWDATA[4];
            x_awrap   <= PWDATA[6:5];
            x_pmax    <= PWDATA[11:8];
        end
    end

    // ------------------------------------------------------------------
    //  Command register. A write is accepted only while the block is
    //  enabled and no operation is in progress; a rejected write changes
    //  nothing and raises an error.
    // ------------------------------------------------------------------
    reg [7:0] cmd_opcode;
    reg [1:0] cmd_abytes;
    reg [3:0] cmd_dummy;
    reg       cmd_dir;
    reg       cmd_poll;
    reg       cmd_wren;
    reg       cmd_wchk;
    reg       cmd_wait;

    wire       busy;
    wire [2:0] stage;
    wire       ev_done;

    // With XCTRL.CHAIN a write on the edge where the operation completes
    // (RIS.DONE is set) starts the next operation on that same edge.
    wire cmd_free   = en && (!busy || (x_chain && ev_done));
    wire cmd_accept = wr_cmd && cmd_free;
    wire cmd_reject = wr_cmd && !cmd_free;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            cmd_opcode <= 8'h00;
            cmd_abytes <= 2'd0;
            cmd_dummy  <= 4'd0;
            cmd_dir    <= 1'b0;
            cmd_poll   <= 1'b0;
            cmd_wren   <= 1'b0;
            cmd_wchk   <= 1'b0;
            cmd_wait   <= 1'b0;
        end else if (cmd_accept) begin
            cmd_opcode <= PWDATA[7:0];
            cmd_abytes <= PWDATA[9:8];
            cmd_dummy  <= PWDATA[15:12];
            cmd_dir    <= PWDATA[16];
            cmd_poll   <= PWDATA[17];
            cmd_wren   <= PWDATA[18];
            cmd_wchk   <= PWDATA[19];
            cmd_wait   <= PWDATA[20];
        end
    end

    // ------------------------------------------------------------------
    //  Address register. With AINC set it advances by one on the edge
    //  where a data byte of the command frame starts; a write on the same
    //  edge wins. XCTRL.AWRAP limits the increment to the low 8, 12 or 16
    //  bits (the counted part), which then wrap to zero on their own.
    // ------------------------------------------------------------------
    wire data_start;

    reg [31:0] amask;

    always @* begin
        case (x_awrap)
            2'd1:    amask = 32'h0000_00FF;
            2'd2:    amask = 32'h0000_0FFF;
            2'd3:    amask = 32'h0000_FFFF;
            default: amask = 32'hFFFF_FFFF;
        endcase
    end

    wire [31:0] addr_inc = (addr & ~amask) | ((addr + 32'd1) & amask);
    wire        ainc_ev  = data_start && ainc;
    wire        ev_awrap = ainc_ev && ((addr & amask) == amask);

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            addr <= 32'h0000_0000;
        else if (wr_addr)
            addr <= PWDATA;
        else if (ainc_ev)
            addr <= addr_inc;
    end

    // ------------------------------------------------------------------
    //  Tick generator and MISO synchronizer
    // ------------------------------------------------------------------
    wire tick;
    wire miso_s;
    wire cs_n;

    // Frame divider: DIV as it was when the current frame started. With
    // XCTRL.DIVLOCK the divider reloads from it while chip select is low.
    reg [7:0] fdiv;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            fdiv <= 8'h01;
        else if (cs_n)
            fdiv <= clkdiv;
    end

    spiflash_tick u_tick (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .en    (en),
        .div   ((x_divlock && !cs_n) ? fdiv : clkdiv),
        .tick  (tick)
    );

    spiflash_sync u_sync (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .d     (miso_i),
        .q     (miso_s)
    );

    // ------------------------------------------------------------------
    //  FIFOs and the TX holding register
    // ------------------------------------------------------------------
    wire       tx_flush = wr_ctrl && PWDATA[4];
    wire       rx_flush = wr_ctrl && PWDATA[5];

    wire       tx_pop;
    wire [7:0] tx_rdata;
    wire [3:0] tx_level;
    wire       tx_empty;
    wire       tx_full;

    wire       tx_take;
    wire       hold_full;
    wire [7:0] hold_data;

    wire       rx_done;
    wire       sr_done;
    wire [7:0] rbyte;
    wire [7:0] rx_rdata;
    wire [3:0] rx_level;
    wire       rx_empty;
    wire       rx_full;

    spiflash_fifo u_txfifo (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .flush (tx_flush),
        .ovw   (1'b0),
        .push  (wr_txdata),
        .wdata (PWDATA[7:0]),
        .pop   (tx_pop),
        .rdata (tx_rdata),
        .level (tx_level),
        .empty (tx_empty),
        .full  (tx_full)
    );

    spiflash_txhold u_txhold (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .flush      (tx_flush),
        .take       (tx_take),
        .fifo_empty (tx_empty),
        .fifo_rdata (tx_rdata),
        .fifo_pop   (tx_pop),
        .full       (hold_full),
        .data       (hold_data)
    );

    spiflash_fifo u_rxfifo (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .flush (rx_flush),
        .ovw   (x_rxovw),
        .push  (rx_done),
        .wdata (rbyte),
        .pop   (rd_rxdata),
        .rdata (rx_rdata),
        .level (rx_level),
        .empty (rx_empty),
        .full  (rx_full)
    );

    // Watermark conditions. tx_low and rx_high are the two level interrupt
    // sources; tx_ready and rx_high take part in the stall resume test.
    wire       tx_low   = (tx_level <= txwm);
    wire       tx_ready = (tx_level >= txwm);
    wire       rx_high  = (rx_level > (rxwm - 1));

    // ------------------------------------------------------------------
    //  Sequencer, frame engine and sample scheduler
    // ------------------------------------------------------------------
    wire        abort_wr = wr_ctrl && PWDATA[8];

    wire        fail;
    wire        abort_pend;
    wire        abort_op;
    wire        go;
    wire        ev_tmo;
    wire        ev_abt;
    wire        ev_welerr;
    wire [15:0] remain;
    wire [7:0]  poll_status;
    wire [3:0]  poll_count;
    wire        poll_armed;
    wire [23:0] poll_timer;

    wire        frame_done;
    wire        stall_begin;
    wire        stall_giveup;
    wire        mid;
    wire        mid_rx;
    wire        mid_sr;
    wire [1:0]  frame_dly;
    wire [2:0]  phase;
    wire        mode3_act;
    wire        sck;
    wire        mosi;

    spiflash_seq u_seq (
        .clk           (PCLK),
        .rst_n         (PRESETn),
        .en            (en),
        .tick          (tick),
        .cmd_accept    (cmd_accept),
        .cmd_wren_in   (PWDATA[18]),
        .cmd_wait_in   (PWDATA[20]),
        .len           (len),
        .cmd_poll      (cmd_poll),
        .cmd_wren      (cmd_wren),
        .cmd_wchk      (cmd_wchk),
        .abort_wr      (abort_wr),
        .soft_abt      (x_softabt),
        .cs_n          (cs_n),
        .poll_mask     (poll_mask),
        .poll_match    (poll_match),
        .poll_any      (poll_any),
        .poll_interval (poll_ivl),
        .poll_timeout  (poll_tmo),
        .poll_max      (x_pmax),
        .frame_done    (frame_done),
        .data_start    (data_start),
        .stall_giveup  (stall_giveup),
        .sr_done       (sr_done),
        .sr_data       (rbyte),
        .stage         (stage),
        .busy          (busy),
        .fail          (fail),
        .abort_pend    (abort_pend),
        .abort_op      (abort_op),
        .go            (go),
        .ev_done       (ev_done),
        .ev_tmo        (ev_tmo),
        .ev_abt        (ev_abt),
        .ev_welerr     (ev_welerr),
        .remain        (remain),
        .poll_status   (poll_status),
        .poll_count    (poll_count),
        .poll_armed    (poll_armed),
        .poll_timer    (poll_timer)
    );

    spiflash_engine u_engine (
        .clk         (PCLK),
        .rst_n       (PRESETn),
        .en          (en),
        .tick        (tick),
        .go          (go),
        .abort_op    (abort_op),
        .stage       (stage),
        .remain_nz   (remain != 16'd0),
        .mode3       (mode3),
        .rxdly       (rxdly),
        .cmd_opcode  (cmd_opcode),
        .cmd_abytes  (cmd_abytes),
        .cmd_dummy   (cmd_dummy),
        .cmd_dir     (cmd_dir),
        .addr        (addr),
        .rdsr_opcode (rdsr_op),
        .wren_opcode (wren_op),
        .cs_setup    (cs_setup),
        .cs_hold     (cs_hold),
        .cs_desel    (cs_desel),
        .stall_max   (cs_stallmax),
        .hold_full   (hold_full),
        .hold_data   (hold_data),
        .tx_ready    (tx_ready),
        .rx_full     (rx_full),
        .rx_high     (rx_high),
        .tx_take     (tx_take),
        .data_start  (data_start),
        .mid         (mid),
        .mid_rx      (mid_rx),
        .mid_sr      (mid_sr),
        .frame_dly   (frame_dly),
        .cs_n        (cs_n),
        .sck         (sck),
        .mosi        (mosi),
        .frame_done  (frame_done),
        .stall_begin (stall_begin),
        .stall_giveup (stall_giveup),
        .phase       (phase),
        .mode3_act   (mode3_act)
    );

    spiflash_rxpipe u_rxpipe (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .mid     (mid),
        .mid_rx  (mid_rx),
        .mid_sr  (mid_sr),
        .dly     (frame_dly),
        .miso_s  (miso_s),
        .rx_done (rx_done),
        .sr_done (sr_done),
        .rbyte   (rbyte)
    );

    assign cs_n_o = cs_n;
    assign sck_o  = sck;
    assign mosi_o = mosi;

    // ------------------------------------------------------------------
    //  Error flags
    //    bit 0  CMDREJ  CMD written while disabled or busy
    //    bit 1  TXOVF   TXDATA written while the TX FIFO is full
    //    bit 2  RXUNF   RXDATA read while the RX FIFO is empty
    //    bit 3  RXOVF   a received byte completed while the RX FIFO is full
    //    bit 4  WELERR  the write-enable check failed
    //    bit 5  STALLTO a stalled data byte was given up
    // ------------------------------------------------------------------
    reg  [5:0] errstat;

    wire       ev_txovf = wr_txdata && tx_full;
    wire       ev_rxunf = rd_rxdata && rx_empty;
    wire       ev_rxovf = rx_done && rx_full;
    wire [5:0] err_set  = {stall_giveup, ev_welerr, ev_rxovf, ev_rxunf,
                           ev_txovf, cmd_reject};
    wire [5:0] err_clr  = wr_errstat ? PWDATA[5:0] :
                          (rd_errstat && x_errcor) ? 6'b111111 : 6'b000000;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            errstat <= 6'b000000;
        else
            errstat <= (errstat & ~err_clr) | err_set;
    end

    // ------------------------------------------------------------------
    //  Interrupts
    //    bit 0  DONE    operation completed            (sticky, W1C)
    //    bit 1  ERR     any error event                (sticky, W1C)
    //    bit 2  TMO     status polling timed out       (sticky, W1C)
    //    bit 3  ABT     operation aborted              (sticky, W1C)
    //    bit 4  STALL   a data byte had to wait        (sticky, W1C)
    //    bit 5  TXLOW   TX level <= TX watermark       (live level)
    //    bit 6  RXHIGH  RX level >  RX watermark       (live level)
    // ------------------------------------------------------------------
    reg  [4:0] ris;
    reg        irq;

    wire [4:0] ris_set = {stall_begin, ev_abt, ev_tmo,
                          (err_set != 6'b000000), ev_done};
    wire [4:0] ris_clr = wr_ris ? PWDATA[4:0] : 5'b00000;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            ris <= 5'b00000;
        else
            ris <= (ris & ~ris_clr) | ris_set;
    end

    wire [6:0] ris_all = {rx_high, tx_low, ris};
    wire [6:0] mis     = ris_all & ie;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            irq <= 1'b0;
        else
            irq <= (mis != 7'b0000000);
    end

    assign IRQ = irq;

    // ------------------------------------------------------------------
    //  Extended status
    //    bit 0     AWRAPF   the counted part of ADDR wrapped (sticky, W1C)
    //    bits 15:8 DROPCNT  bytes lost to TX or RX overflow, saturating;
    //                       a write with bit 8 set restarts it from zero
    // ------------------------------------------------------------------
    reg        awrapf;
    reg [7:0]  dropcnt;

    wire [1:0] ndrop    = {1'b0, ev_txovf} + {1'b0, ev_rxovf};
    wire [7:0] drop_b   = (wr_xstat && PWDATA[8]) ? 8'd0 : dropcnt;
    wire [8:0] drop_sum = {1'b0, drop_b} + {7'd0, ndrop};

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            awrapf  <= 1'b0;
            dropcnt <= 8'd0;
        end else begin
            awrapf  <= ev_awrap || (awrapf && !(wr_xstat && PWDATA[0]));
            dropcnt <= drop_sum[8] ? 8'hFF : drop_sum[7:0];
        end
    end

    // ------------------------------------------------------------------
    //  Read data: combinational, selected by PADDR[7:2] alone
    // ------------------------------------------------------------------
    wire [31:0] status_w = {7'd0,
                            fail,
                            rx_level,
                            tx_level,
                            rx_full,
                            rx_empty,
                            tx_full,
                            tx_empty,
                            hold_full,
                            phase,
                            mode3_act,
                            miso_s,
                            ~cs_n,
                            abort_pend,
                            stage,
                            busy};

    reg [31:0] rdata;

    always @* begin
        case (reg_idx)
            IDX_CTRL:     rdata = {29'd0, ainc, mode3, en};
            IDX_CLKDIV:   rdata = {22'd0, rxdly, clkdiv};
            IDX_CSTIME:   rdata = {8'd0, cs_stallmax, cs_desel, cs_hold, cs_setup};
            IDX_CMD:      rdata = {11'd0, cmd_wait, cmd_wchk, cmd_wren, cmd_poll,
                                   cmd_dir, cmd_dummy, 2'b00, cmd_abytes,
                                   cmd_opcode};
            IDX_ADDR:     rdata = addr;
            IDX_LEN:      rdata = {16'd0, len};
            IDX_REMAIN:   rdata = {16'd0, remain};
            IDX_RXDATA:   rdata = {24'd0, rx_rdata};
            IDX_STATUS:   rdata = status_w;
            IDX_WMARK:    rdata = {20'd0, rxwm, 4'd0, txwm};
            IDX_AUXOP:    rdata = {16'd0, wren_op, rdsr_op};
            IDX_POLLCFG:  rdata = {15'd0, poll_any, poll_match, poll_mask};
            IDX_POLLIVL:  rdata = {16'd0, poll_ivl};
            IDX_POLLTMO:  rdata = {8'd0, poll_tmo};
            IDX_POLLSTAT: rdata = {19'd0, poll_armed, poll_count, poll_status};
            IDX_POLLTMR:  rdata = {8'd0, poll_timer};
            IDX_ERRSTAT:  rdata = {26'd0, errstat};
            IDX_RIS:      rdata = {25'd0, ris_all};
            IDX_IE:       rdata = {25'd0, ie};
            IDX_MIS:      rdata = {25'd0, mis};
            IDX_XCTRL:    rdata = {20'd0, x_pmax, 1'b0, x_awrap, x_rxovw,
                                   x_errcor, x_divlock, x_softabt, x_chain};
            IDX_XSTAT:    rdata = {16'd0, dropcnt, 7'd0, awrapf};
            default:      rdata = 32'h0000_0000;
        endcase
    end

    assign PRDATA = rdata;

endmodule
