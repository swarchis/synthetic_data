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

    wire do_push = push && !full && !flush;
    wire do_pop  = pop && !empty && !flush;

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

    // The abort is carried out on the first tick with the request pending.
    wire abort_w = abort_pend_r && tick && busy_w;

    // End of a frame, by stage.
    wire wren_end = frame_done && (stage_r == SG_WREN);
    wire wchk_end = frame_done && (stage_r == SG_WCHK);
    wire cmd_end  = frame_done && (stage_r == SG_CMD);
    wire poll_end = frame_done && (stage_r == SG_POLL);
    wire wait_end = frame_done && (stage_r == SG_WAIT);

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
    wire       poll_expired = tmo_armed_r && (tmo_r == 24'd0);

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
        else if (abort_w)
            stage_r <= SG_IDLE;
        else if (wait_ready)
            stage_r <= cmd_wren ? SG_WREN : SG_CMD;
        else if (wren_end)
            stage_r <= cmd_wchk ? SG_WCHK : SG_CMD;
        else if (wchk_end)
            stage_r <= wel_ok ? SG_CMD : SG_IDLE;
        else if (poll_start)
            stage_r <= SG_POLL;
        else if (done_w || tmo_w || cmd_fail)
            stage_r <= SG_IDLE;
        else if (cmd_accept) begin
            if (cmd_wait_in)
                stage_r <= SG_WAIT;
            else
                stage_r <= cmd_wren_in ? SG_WREN : SG_CMD;
        end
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
        else if (tick)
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
    assign ev_abt      = abort_w;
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
  // TODO: missing logic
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
  // TODO: missing logic
endmodule
