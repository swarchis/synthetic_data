// =============================================================================
//  gen_spiflash - SPI NOR flash controller with an APB3 slave interface
// =============================================================================
//
//  File layout
//    spiflash_sync    two-flop synchronizer for the MISO pin
//    spiflash_tick    SCK half-period ("tick") generator
//    spiflash_fifo    8-entry byte FIFO (one instance for TX, one for RX)
//    spiflash_seq     operation sequencer: stages, polling, timeout, abort
//    spiflash_engine  frame engine: chip-select timing, bit slots, shifting
//    gen_spiflash     top level: APB registers, FIFOs, errors, interrupts
//
//  One clock (PCLK), one asynchronous active-low reset (PRESETn).
//  Everything the serial side does happens on "tick" edges: rising PCLK edges
//  at which the divider counter is zero while the block is enabled.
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
//  Operation sequencer.
//
//  An operation is started by an accepted write to CMD and walks through up to
//  three stages:
//      PRE   a one-byte write-enable frame        (only if CMD.WREN)
//      MAIN  the command frame
//      POLL  repeated status-read frames           (only if CMD.POLL)
//  The sequencer asks the frame engine for frames ("go"), counts the remaining
//  data bytes, runs the poll interval and poll timeout counters, evaluates the
//  status byte at the end of every status frame, and owns the abort request.
// -----------------------------------------------------------------------------
module spiflash_seq (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        en,
    input  wire        tick,
    // command start
    input  wire        cmd_accept,     // accepted CMD write on this edge
    input  wire        cmd_wren_in,    // WREN bit of the value being written
    input  wire [15:0] len,            // LEN register
    input  wire        cmd_poll,       // stored CMD.POLL
    // abort request (CTRL write with ABORT = 1)
    input  wire        abort_wr,
    // poll configuration
    input  wire [2:0]  poll_bit,
    input  wire        poll_pol,
    input  wire [15:0] poll_interval,
    input  wire [23:0] poll_timeout,
    // from the frame engine
    input  wire        frame_done,     // chip select rises on this edge
    input  wire        byte_done,      // a command data byte completes
    input  wire        poll_cap,       // a status byte completes
    input  wire [7:0]  poll_data,
    // state
    output wire [1:0]  stage,
    output wire        busy,
    output wire        abort_pend,
    output wire        abort_op,       // abort is carried out on this edge
    output wire        go,             // frame request
    // events (one cycle each)
    output wire        ev_done,
    output wire        ev_tmo,
    output wire        ev_abt,
    // readable counters
    output wire [15:0] remain,
    output wire [7:0]  poll_status,
    output wire [3:0]  poll_count,
    output wire [23:0] poll_timer
);

    localparam [1:0] SG_IDLE = 2'd0;
    localparam [1:0] SG_PRE  = 2'd1;
    localparam [1:0] SG_MAIN = 2'd2;
    localparam [1:0] SG_POLL = 2'd3;

    reg [1:0]  stage_r;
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
    wire pre_end  = frame_done && (stage_r == SG_PRE);
    wire main_end = frame_done && (stage_r == SG_MAIN);
    wire poll_end = frame_done && (stage_r == SG_POLL);

    // Status evaluation at the end of a status frame.
    wire poll_ready   = (poll_status_r[poll_bit] == poll_pol);
    wire poll_expired = tmo_armed_r && (tmo_r == 24'd0);

    wire poll_start = main_end && cmd_poll;
    wire done_w     = (main_end && !cmd_poll) || (poll_end && poll_ready);
    wire tmo_w      = poll_end && !poll_ready && poll_expired;
    wire again_w    = poll_end && !poll_ready && !poll_expired;

    // ---- stage ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            stage_r <= SG_IDLE;
        else if (!en)
            stage_r <= SG_IDLE;
        else if (abort_w)
            stage_r <= SG_IDLE;
        else if (pre_end)
            stage_r <= SG_MAIN;
        else if (poll_start)
            stage_r <= SG_POLL;
        else if (done_w || tmo_w)
            stage_r <= SG_IDLE;
        else if (cmd_accept)
            stage_r <= cmd_wren_in ? SG_PRE : SG_MAIN;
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

    // ---- remaining data bytes ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            remain_r <= 16'd0;
        else if (cmd_accept)
            remain_r <= len;
        else if (byte_done)
            remain_r <= remain_r - 16'd1;
    end

    // ---- poll interval counter ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            ivl_r <= 16'd0;
        else if (poll_start || again_w)
            ivl_r <= poll_interval;
        else if ((stage_r == SG_POLL) && (ivl_r != 16'd0))
            ivl_r <= ivl_r - 16'd1;
    end

    // ---- poll timeout counter ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tmo_r       <= 24'd0;
            tmo_armed_r <= 1'b0;
        end else if (poll_start) begin
            tmo_r       <= poll_timeout;
            tmo_armed_r <= (poll_timeout != 24'd0);
        end else if ((stage_r == SG_POLL) && (tmo_r != 24'd0)) begin
            tmo_r       <= tmo_r - 24'd1;
        end
    end

    // ---- last status byte and number of status reads ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            poll_status_r <= 8'h00;
        else if (poll_cap)
            poll_status_r <= poll_data;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            poll_count_r <= 4'd0;
        else if (poll_start)
            poll_count_r <= 4'd0;
        else if (poll_cap && (poll_count_r != 4'hF))
            poll_count_r <= poll_count_r + 4'd1;
    end

    // A frame is requested during the PRE and MAIN stages, and during the POLL
    // stage once the interval counter has run out.
    assign go = (stage_r == SG_PRE) ||
                (stage_r == SG_MAIN) ||
                ((stage_r == SG_POLL) && (ivl_r == 16'd0));

    assign stage       = stage_r;
    assign busy        = busy_w;
    assign abort_pend  = abort_pend_r;
    assign abort_op    = abort_w;
    assign ev_done     = done_w;
    assign ev_tmo      = tmo_w;
    assign ev_abt      = abort_w;
    assign remain      = remain_r;
    assign poll_status = poll_status_r;
    assign poll_count  = poll_count_r;
    assign poll_timer  = tmo_r;

endmodule


// -----------------------------------------------------------------------------
//  Frame engine.
//
//  A frame is: chip select low, a setup time, a sequence of units, a hold
//  time, chip select high. A unit is a group of bit slots: the opcode byte,
//  one address byte, the dummy cycles, or one data byte. A bit slot is two
//  ticks long: SCK goes low and MOSI changes at the slot start, SCK goes high
//  and MISO is sampled at the midpoint. Outside bit slots SCK rests at the
//  level selected by MODE3.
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
    input  wire [1:0]  stage,
    input  wire        remain_nz,
    // configuration
    input  wire        mode3,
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
    // FIFOs
    input  wire        tx_empty,
    input  wire        tx_low,         // TX level <= TX watermark
    input  wire [7:0]  tx_rdata,
    input  wire        rx_full,
    input  wire        rx_high,        // RX level >  RX watermark
    output wire        tx_pop,
    output wire        rx_push,
    output wire [7:0]  rx_wdata,
    // serial pins
    input  wire        miso_s,
    output wire        cs_n,
    output wire        sck,
    output wire        mosi,
    // to the sequencer
    output wire        byte_done,
    output wire        poll_cap,
    output wire        frame_done,
    // status
    output wire [2:0]  phase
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

    // sequencer stages that change the frame layout
    localparam [1:0] SG_PRE  = 2'd1;
    localparam [1:0] SG_POLL = 2'd3;

    reg [2:0] state;
    reg [1:0] unit;
    reg [3:0] bcnt;      // bit slots left in the unit after the current one
    reg [1:0] abcnt;     // address bytes left after the current one
    reg [3:0] cnt;       // setup / hold counter
    reg [7:0] desel;     // deselect counter
    reg [7:0] txsh;      // bits still to send in the current unit
    reg [6:0] rxsh;      // the last seven received bits
    reg       cs_n_r;
    reg       sck_r;
    reg       mosi_r;

    wire st_idle  = (state == ST_IDLE);
    wire st_setup = (state == ST_SETUP);
    wire st_lo    = (state == ST_LO);
    wire st_hi    = (state == ST_HI);
    wire st_wait  = (state == ST_WAIT);
    wire st_hold  = (state == ST_HOLD);

    wire is_pre   = (stage == SG_PRE);
    wire is_poll  = (stage == SG_POLL);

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
                    if (is_pre)
                        nxt = N_HOLD;
                    else if (is_poll)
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
                    if (!is_poll && remain_nz)
                        nxt = N_DATA;
                    else
                        nxt = N_HOLD;
                end
            endcase
        end
    end

    // At the end of a unit, a command data byte needs a byte to send or room
    // for a byte to receive. Once the engine has stalled, the byte starts only
    // when the watermark condition of its FIFO has cleared: more than TXWM
    // bytes queued for a transmit, no more than RXWM bytes (and room) for a
    // receive. The status byte of a poll frame needs neither.
    wire fifo_go     = cmd_dir ? !tx_empty : !rx_full;
    wire fifo_resume = cmd_dir ? !tx_low : (!rx_high && !rx_full);
    wire data_ok     = is_poll || (st_wait ? fifo_resume : fifo_go);

    // ---- tick events ----
    wire act          = tick && !abort_op;

    wire ev_start     = act && st_idle && go && (desel == 8'd0);
    wire ev_setup_dec = act && st_setup && (cnt != 4'd0);
    wire boundary     = act && ((st_setup && (cnt == 4'd0)) ||
                                (st_hi && (bcnt == 4'd0)) ||
                                st_wait);
    wire ev_unit      = boundary && (nxt != N_HOLD) &&
                        ((nxt != N_DATA) || data_ok);
    wire ev_wait      = boundary && (nxt == N_DATA) && !data_ok;
    wire ev_hold      = boundary && (nxt == N_HOLD);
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
                if (is_pre)
                    ubyte = wren_opcode;
                else if (is_poll)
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
                if (cmd_dir && !is_poll)
                    ubyte = tx_rdata;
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

    // ---- serial clock ----
    //  slot start: 0, slot midpoint: 1, held inside a slot between ticks,
    //  MODE3 level everywhere else.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            sck_r <= 1'b0;
        else if (!en)
            sck_r <= mode3;
        else if (abort_op)
            sck_r <= mode3;
        else if (ev_unit || ev_bit)
            sck_r <= 1'b0;
        else if (ev_mid)
            sck_r <= 1'b1;
        else if (ev_wait || ev_hold || !(st_lo || st_hi))
            sck_r <= mode3;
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

    // ---- receive shift register ----
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            rxsh <= 7'h00;
        else if (ev_mid)
            rxsh <= {rxsh[5:0], miso_s};
    end

    // ---- byte completion: midpoint of the last slot of a data byte ----
    wire last_mid = ev_mid && (bcnt == 4'd0) && (unit == U_DATA);

    assign tx_pop     = ev_unit && (nxt == N_DATA) && cmd_dir && !is_poll;
    assign rx_push    = last_mid && !is_poll && !cmd_dir;
    assign rx_wdata   = {rxsh, miso_s};
    assign byte_done  = last_mid && !is_poll;
    assign poll_cap   = last_mid && is_poll;
    assign frame_done = ev_end;

    assign cs_n = cs_n_r;
    assign sck  = sck_r;
    assign mosi = mosi_r;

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
    localparam [5:0] IDX_POLLTMO  = 6'd13;   // 0x34
    localparam [5:0] IDX_POLLSTAT = 6'd14;   // 0x38
    localparam [5:0] IDX_POLLTMR  = 6'd15;   // 0x3C
    localparam [5:0] IDX_ERRSTAT  = 6'd16;   // 0x40
    localparam [5:0] IDX_RIS      = 6'd17;   // 0x44
    localparam [5:0] IDX_IE       = 6'd18;   // 0x48
    localparam [5:0] IDX_MIS      = 6'd19;   // 0x4C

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
    wire wr_polltmo = apb_write && (reg_idx == IDX_POLLTMO);
    wire wr_errstat = apb_write && (reg_idx == IDX_ERRSTAT);
    wire wr_ris     = apb_write && (reg_idx == IDX_RIS);
    wire wr_ie      = apb_write && (reg_idx == IDX_IE);
    wire rd_rxdata  = apb_read  && (reg_idx == IDX_RXDATA);

    // ------------------------------------------------------------------
    //  Configuration registers
    // ------------------------------------------------------------------
    reg        en;
    reg        mode3;
    reg [7:0]  clkdiv;
    reg [3:0]  cs_setup;
    reg [3:0]  cs_hold;
    reg [7:0]  cs_desel;
    reg [31:0] addr;
    reg [15:0] len;
    reg [3:0]  txwm;
    reg [3:0]  rxwm;
    reg [7:0]  rdsr_op;
    reg [7:0]  wren_op;
    reg [2:0]  poll_bit;
    reg        poll_pol;
    reg [15:0] poll_ivl;
    reg [23:0] poll_tmo;
    reg [5:0]  ie;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            en    <= 1'b0;
            mode3 <= 1'b0;
        end else if (wr_ctrl) begin
            en    <= PWDATA[0];
            mode3 <= PWDATA[1];
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            clkdiv <= 8'h01;
        else if (wr_clkdiv)
            clkdiv <= PWDATA[7:0];
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            cs_setup <= 4'h1;
            cs_hold  <= 4'h1;
            cs_desel <= 8'h02;
        end else if (wr_cstime) begin
            cs_setup <= PWDATA[3:0];
            cs_hold  <= PWDATA[7:4];
            cs_desel <= PWDATA[15:8];
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            addr <= 32'h0000_0000;
        else if (wr_addr)
            addr <= PWDATA;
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
            poll_bit <= 3'd0;
            poll_pol <= 1'b0;
            poll_ivl <= 16'h0010;
        end else if (wr_pollcfg) begin
            poll_bit <= PWDATA[2:0];
            poll_pol <= PWDATA[4];
            poll_ivl <= PWDATA[31:16];
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            poll_tmo <= 24'h001000;
        else if (wr_polltmo)
            poll_tmo <= PWDATA[23:0];
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            ie <= 6'h00;
        else if (wr_ie)
            ie <= PWDATA[5:0];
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

    wire       busy;
    wire [1:0] stage;

    wire cmd_accept = wr_cmd && en && !busy;
    wire cmd_reject = wr_cmd && !(en && !busy);

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            cmd_opcode <= 8'h00;
            cmd_abytes <= 2'd0;
            cmd_dummy  <= 4'd0;
            cmd_dir    <= 1'b0;
            cmd_poll   <= 1'b0;
            cmd_wren   <= 1'b0;
        end else if (cmd_accept) begin
            cmd_opcode <= PWDATA[7:0];
            cmd_abytes <= PWDATA[9:8];
            cmd_dummy  <= PWDATA[15:12];
            cmd_dir    <= PWDATA[16];
            cmd_poll   <= PWDATA[17];
            cmd_wren   <= PWDATA[18];
        end
    end

    // ------------------------------------------------------------------
    //  Tick generator and MISO synchronizer
    // ------------------------------------------------------------------
    wire tick;
    wire miso_s;

    spiflash_tick u_tick (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .en    (en),
        .div   (clkdiv),
        .tick  (tick)
    );

    spiflash_sync u_sync (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .d     (miso_i),
        .q     (miso_s)
    );

    // ------------------------------------------------------------------
    //  FIFOs
    // ------------------------------------------------------------------
    wire       tx_flush = wr_ctrl && PWDATA[4];
    wire       rx_flush = wr_ctrl && PWDATA[5];

    wire       tx_pop;
    wire [7:0] tx_rdata;
    wire [3:0] tx_level;
    wire       tx_empty;
    wire       tx_full;

    wire       rx_push;
    wire [7:0] rx_wdata;
    wire [7:0] rx_rdata;
    wire [3:0] rx_level;
    wire       rx_empty;
    wire       rx_full;

    spiflash_fifo u_txfifo (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .flush (tx_flush),
        .push  (wr_txdata),
        .wdata (PWDATA[7:0]),
        .pop   (tx_pop),
        .rdata (tx_rdata),
        .level (tx_level),
        .empty (tx_empty),
        .full  (tx_full)
    );

    spiflash_fifo u_rxfifo (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .flush (rx_flush),
        .push  (rx_push),
        .wdata (rx_wdata),
        .pop   (rd_rxdata),
        .rdata (rx_rdata),
        .level (rx_level),
        .empty (rx_empty),
        .full  (rx_full)
    );

    // Watermark conditions. They are the two level interrupt sources and
    // also decide when a stalled data byte may resume.
    wire       tx_low  = (tx_level <= txwm);
    wire       rx_high = (rx_level > rxwm);

    // ------------------------------------------------------------------
    //  Sequencer and frame engine
    // ------------------------------------------------------------------
    wire        abort_wr = wr_ctrl && PWDATA[8];

    wire        abort_pend;
    wire        abort_op;
    wire        go;
    wire        ev_done;
    wire        ev_tmo;
    wire        ev_abt;
    wire [15:0] remain;
    wire [7:0]  poll_status;
    wire [3:0]  poll_count;
    wire [23:0] poll_timer;

    wire        frame_done;
    wire        byte_done;
    wire        poll_cap;
    wire [2:0]  phase;
    wire        cs_n;
    wire        sck;
    wire        mosi;

    spiflash_seq u_seq (
        .clk           (PCLK),
        .rst_n         (PRESETn),
        .en            (en),
        .tick          (tick),
        .cmd_accept    (cmd_accept),
        .cmd_wren_in   (PWDATA[18]),
        .len           (len),
        .cmd_poll      (cmd_poll),
        .abort_wr      (abort_wr),
        .poll_bit      (poll_bit),
        .poll_pol      (poll_pol),
        .poll_interval (poll_ivl),
        .poll_timeout  (poll_tmo),
        .frame_done    (frame_done),
        .byte_done     (byte_done),
        .poll_cap      (poll_cap),
        .poll_data     (rx_wdata),
        .stage         (stage),
        .busy          (busy),
        .abort_pend    (abort_pend),
        .abort_op      (abort_op),
        .go            (go),
        .ev_done       (ev_done),
        .ev_tmo        (ev_tmo),
        .ev_abt        (ev_abt),
        .remain        (remain),
        .poll_status   (poll_status),
        .poll_count    (poll_count),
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
        .tx_empty    (tx_empty),
        .tx_low      (tx_low),
        .tx_rdata    (tx_rdata),
        .rx_full     (rx_full),
        .rx_high     (rx_high),
        .tx_pop      (tx_pop),
        .rx_push     (rx_push),
        .rx_wdata    (rx_wdata),
        .miso_s      (miso_s),
        .cs_n        (cs_n),
        .sck         (sck),
        .mosi        (mosi),
        .byte_done   (byte_done),
        .poll_cap    (poll_cap),
        .frame_done  (frame_done),
        .phase       (phase)
    );

    assign cs_n_o = cs_n;
    assign sck_o  = sck;
    assign mosi_o = mosi;

    // ------------------------------------------------------------------
    //  Error flags
    //    bit 0  CMDREJ  CMD written while disabled or busy
    //    bit 1  TXOVF   TXDATA written while the TX FIFO is full
    //    bit 2  RXUNF   RXDATA read while the RX FIFO is empty
    // ------------------------------------------------------------------
    reg  [2:0] errstat;

    wire       ev_txovf = wr_txdata && tx_full;
    wire       ev_rxunf = rd_rxdata && rx_empty;
    wire [2:0] err_set  = {ev_rxunf, ev_txovf, cmd_reject};
    wire [2:0] err_clr  = wr_errstat ? PWDATA[2:0] : 3'b000;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            errstat <= 3'b000;
        else
            errstat <= (errstat & ~err_clr) | err_set;
    end

    // ------------------------------------------------------------------
    //  Interrupts
    //    bit 0  DONE    operation completed            (sticky, W1C)
    //    bit 1  ERR     any error event                (sticky, W1C)
    //    bit 2  TMO     status polling timed out       (sticky, W1C)
    //    bit 3  ABT     operation aborted              (sticky, W1C)
    //    bit 4  TXLOW   TX level <= TX watermark       (live level)
    //    bit 5  RXHIGH  RX level >  RX watermark       (live level)
    // ------------------------------------------------------------------
    reg  [3:0] ris;
    reg        irq;

    wire [3:0] ris_set = {ev_abt, ev_tmo, (err_set != 3'b000), ev_done};
    wire [3:0] ris_clr = wr_ris ? PWDATA[3:0] : 4'b0000;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            ris <= 4'b0000;
        else
            ris <= (ris & ~ris_clr) | ris_set;
    end

    wire [5:0] ris_all = {rx_high, tx_low, ris};
    wire [5:0] mis     = ris_all & ie;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            irq <= 1'b0;
        else
            irq <= (mis != 6'b000000);
    end

    assign IRQ = irq;

    // ------------------------------------------------------------------
    //  Read data: combinational, selected by PADDR[7:2] alone
    // ------------------------------------------------------------------
    wire [31:0] status_w = {8'd0,
                            rx_level,
                            tx_level,
                            rx_full,
                            rx_empty,
                            tx_full,
                            tx_empty,
                            1'b0,
                            phase,
                            2'b00,
                            miso_s,
                            ~cs_n,
                            abort_pend,
                            stage,
                            busy};

    reg [31:0] rdata;

    always @* begin
        case (reg_idx)
            IDX_CTRL:     rdata = {30'd0, mode3, en};
            IDX_CLKDIV:   rdata = {24'd0, clkdiv};
            IDX_CSTIME:   rdata = {16'd0, cs_desel, cs_hold, cs_setup};
            IDX_CMD:      rdata = {13'd0, cmd_wren, cmd_poll, cmd_dir,
                                   cmd_dummy, 2'b00, cmd_abytes, cmd_opcode};
            IDX_ADDR:     rdata = addr;
            IDX_LEN:      rdata = {16'd0, len};
            IDX_REMAIN:   rdata = {16'd0, remain};
            IDX_RXDATA:   rdata = {24'd0, rx_rdata};
            IDX_STATUS:   rdata = status_w;
            IDX_WMARK:    rdata = {20'd0, rxwm, 4'd0, txwm};
            IDX_AUXOP:    rdata = {16'd0, wren_op, rdsr_op};
            IDX_POLLCFG:  rdata = {poll_ivl, 11'd0, poll_pol, 1'b0, poll_bit};
            IDX_POLLTMO:  rdata = {8'd0, poll_tmo};
            IDX_POLLSTAT: rdata = {20'd0, poll_count, poll_status};
            IDX_POLLTMR:  rdata = {8'd0, poll_timer};
            IDX_ERRSTAT:  rdata = {29'd0, errstat};
            IDX_RIS:      rdata = {26'd0, ris_all};
            IDX_IE:       rdata = {26'd0, ie};
            IDX_MIS:      rdata = {26'd0, mis};
            default:      rdata = 32'h0000_0000;
        endcase
    end

    assign PRDATA = rdata;

endmodule
