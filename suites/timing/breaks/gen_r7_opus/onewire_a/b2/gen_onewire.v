// =============================================================================
// gen_r7_opus.v
//
// gen_onewire: 1-Wire bus master with an APB3 slave port.
//
// Standard and overdrive speed with separate tick divisors, bus reset with
// presence and short detect, single-bit / write-byte / read-byte / triplet
// commands, a block transfer through 4-entry TX and RX FIFOs, a recovery wait
// with a stuck-low timeout before every slot, strong and active pullup, a
// Dallas CRC-8 accumulator, abort, and write-1-to-clear interrupt flags.
//
// Modules (all in this file):
//   gow_inpath    open-drain wire model, 2-flop synchronizer, glitch filter
//   gow_timebase  tick prescaler
//   gow_fifo4     4-entry byte FIFO (one for TX, one for RX)
//   gow_engine    command sequencer and slot engine (drives the pins)
//   gow_regs      APB register block, flags and interrupt output
//   gen_onewire   top level
//
// Verilog-2005, one clock (PCLK), asynchronous active-low reset (PRESETn).
// =============================================================================


// -----------------------------------------------------------------------------
// gow_inpath: the wire model and the bus input path.
//
// The wire is open drain: it is low when any device pulls it low. The master
// pulls it low with ow_oe = 1, ow_o = 0; every other device is summarised by
// ow_i (1 = released). The modelled wire passes through two synchronizer flops
// and then through a filter that changes its output only after the
// synchronized level has differed from it on filt_len + 1 consecutive edges.
// -----------------------------------------------------------------------------
module gow_inpath (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       ow_i,       // level driven by the other devices
    input  wire       ow_oe,      // master output enable (registered)
    input  wire       ow_o,       // master output value (registered)
    input  wire [3:0] filt_len,   // LINE.FILT
    output reg        line        // filtered bus level
);
    // modelled wire: the master always sees its own pulldown
    wire bus = ow_i & ~(ow_oe & ~ow_o);

    reg       sync1;
    reg       sync2;
    reg [3:0] fcnt;

    // two-flop synchronizer, reset to the idle (released) level
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sync1 <= 1'b1;
            sync2 <= 1'b1;
        end else begin
            sync1 <= bus;
            sync2 <= sync1;
        end
    end

    // glitch filter: fcnt counts consecutive edges on which sync2 differs from
    // the filtered level; the level follows once the count reaches filt_len.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            line <= 1'b1;
            fcnt <= 4'd0;
        end else if (sync2 == line) begin
            fcnt <= 4'd0;
        end else if (fcnt >= filt_len) begin
            line <= sync2;
            fcnt <= 4'd0;
        end else begin
            fcnt <= fcnt + 4'd1;
        end
    end
endmodule


// -----------------------------------------------------------------------------
// gow_timebase: tick prescaler.
//
// Held at 0 while the engine is idle. While it runs, the count increments on
// every edge; an edge on which the count is >= the active divisor is a tick
// edge, and the count returns to 0 on it. A divisor change is seen by the
// compare from the cycle after the write.
// -----------------------------------------------------------------------------
module gow_timebase (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       run,        // a command is running
    input  wire       clr,        // abort: restart the count
    input  wire [7:0] div,        // active divisor (DIV_STD or DIV_OD)
    output wire       tick
);
    reg [7:0] pcnt;

    assign tick = run & (pcnt >= div);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            pcnt <= 8'd0;
        else if (clr || !run || tick)
            pcnt <= 8'd0;
        else
            pcnt <= pcnt + 8'd1;
    end
endmodule


// -----------------------------------------------------------------------------
// gow_fifo4: 4-entry, 8-bit FIFO.
//
// Push and pop are each judged against the level before the edge: a push is
// taken when the level is below 4, a pop when the level is above 0, and both
// can happen on the same edge. A flush empties the FIFO and overrides any push
// or pop on the same edge.
// -----------------------------------------------------------------------------
module gow_fifo4 (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       flush,
    input  wire       push,
    input  wire [7:0] wdata,
    input  wire       pop,
    output wire [7:0] head,
    output wire [2:0] level,
    output wire       full,
    output wire       empty
);
    reg [7:0] mem0;
    reg [7:0] mem1;
    reg [7:0] mem2;
    reg [7:0] mem3;
    reg [1:0] wptr;
    reg [1:0] rptr;
    reg [2:0] cnt;

    wire push_ok = push & (cnt != 3'd4);
    wire pop_ok  = pop  & (cnt != 3'd0);

    assign level = cnt;
    assign full  = (cnt == 3'd4);
    assign empty = (cnt == 3'd0);
    assign head  = (rptr == 2'd0) ? mem0 :
                   (rptr == 2'd1) ? mem1 :
                   (rptr == 2'd2) ? mem2 : mem3;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            mem0 <= 8'd0;
            mem1 <= 8'd0;
            mem2 <= 8'd0;
            mem3 <= 8'd0;
        end else if (push_ok) begin
            case (wptr)
                2'd0:    mem0 <= wdata;
                2'd1:    mem1 <= wdata;
                2'd2:    mem2 <= wdata;
                default: mem3 <= wdata;
            endcase
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wptr <= 2'd0;
            rptr <= 2'd0;
            cnt  <= 3'd0;
        end else if (flush) begin
            wptr <= 2'd0;
            rptr <= 2'd0;
            cnt  <= 3'd0;
        end else begin
            if (push_ok)
                wptr <= wptr + 2'd1;
            if (pop_ok)
                rptr <= rptr + 2'd1;
            cnt <= cnt + {2'b00, push_ok} - {2'b00, pop_ok};
        end
    end
endmodule


// -----------------------------------------------------------------------------
// gow_engine: command sequencer and slot engine.
//
// Every bus action happens on a tick edge. A command is taken on the APB
// access edge of its write; its first action is on the first tick edge after
// that (the lead-in tick). Bit-level commands run slots; every slot is
// preceded by a recovery wait for the filtered bus to be high. The block
// transfer moves bytes between the FIFOs at byte boundaries.
// -----------------------------------------------------------------------------
module gow_engine (
    input  wire       clk,
    input  wire       rst_n,
    // strobes, valid in the APB access-phase cycle
    input  wire       cmd_go,       // a command is accepted on this edge
    input  wire [2:0] cmd_op,
    input  wire [7:0] cmd_data,
    input  wire       abort,        // CTRL write with ABORT = 1
    input  wire       spu_cancel,   // accepted CFG write with SPU = 0
    // configuration
    input  wire       cfg_od,
    input  wire       cfg_apu,
    input  wire       cfg_spu,
    input  wire       cfg_stall,
    input  wire [7:0] div_std,
    input  wire [7:0] div_od,
    input  wire [7:0] tmo,
    input  wire [7:0] bcnt,
    input  wire       crc_we,
    input  wire [7:0] crc_wdata,
    // filtered bus level
    input  wire       line,
    // FIFOs
    input  wire       tx_empty,
    input  wire [7:0] tx_head,
    input  wire       rx_full,
    output reg        tx_pop,
    output reg        rx_push,
    output reg        bcnt_dec,
    output wire [7:0] rx_data,
    // pins
    output reg        ow_o,
    output reg        ow_oe,
    output reg        spu_o,
    // state and results
    output wire       busy,
    output wire       rwait,
    output wire       fstall,
    output reg        pres,
    output reg        shrt,
    output reg        sbr,
    output reg        tsb,
    output reg        dir,
    output reg  [7:0] rdata,
    output reg  [7:0] crc,
    // events: one-cycle pulses in the cycle after the edge of the event
    output reg        ev_done,
    output reg        ev_pdet,
    output reg        ev_short,
    output reg        ev_tmo,
    output reg        ev_txur,
    output reg        ev_rxor
);
    // command opcodes (CMD.OP)
    localparam [2:0] OP_RST = 3'd1;
    localparam [2:0] OP_BIT = 3'd2;
    localparam [2:0] OP_WRB = 3'd3;
    localparam [2:0] OP_RDB = 3'd4;
    localparam [2:0] OP_TRI = 3'd5;
    localparam [2:0] OP_BLK = 3'd6;

    // engine states
    localparam [2:0] ST_IDLE = 3'd0;   // no command
    localparam [2:0] ST_LEAD = 3'd1;   // waiting for the lead-in tick
    localparam [2:0] ST_RST  = 3'd2;   // bus reset sequence
    localparam [2:0] ST_WAIT = 3'd3;   // recovery wait before a slot
    localparam [2:0] ST_SLOT = 3'd4;   // inside a slot
    localparam [2:0] ST_TXW  = 3'd5;   // block: waiting for TX data
    localparam [2:0] ST_RXW  = 3'd6;   // block: waiting for RX space

    reg [2:0] state;
    reg [2:0] op;
    reg [9:0] tcnt;     // ticks since the phase origin (reset, slot, wait)
    reg [2:0] bitidx;   // bit of the byte (0 = first on the wire)
    reg [1:0] tph;      // triplet slot (0 = id read, 1 = cmp read, 2 = write)
    reg       dirin;    // CMD data bit 0 (BIT value, TRIPLET direction)
    reg [7:0] shreg;    // byte being written; bit 0 is the current bit
    reg       curbit;   // bit of the current or pending slot
    reg       currd;    // the slot is a read slot when curbit = 1

    // ---------------------------------------------------------------------
    // timebase
    // ---------------------------------------------------------------------
    wire [7:0] div_act = cfg_od ? div_od : div_std;
    wire       tick;

    gow_timebase u_tb (
        .clk   (clk),
        .rst_n (rst_n),
        .run   (state != ST_IDLE),
        .clr   (abort),
        .div   (div_act),
        .tick  (tick)
    );

    // ---------------------------------------------------------------------
    // 1-Wire timing in ticks (standard / overdrive)
    // ---------------------------------------------------------------------
    wire [9:0] tA  = cfg_od ? 10'd4   : 10'd6;
    wire [9:0] tB  = cfg_od ? 10'd30  : 10'd64;
    wire [9:0] tC  = cfg_od ? 10'd30  : 10'd60;
    wire [9:0] tD  = 10'd10;
    wire [9:0] tE  = cfg_od ? 10'd4   : 10'd9;
    wire [9:0] tF  = cfg_od ? 10'd28  : 10'd55;
    wire [9:0] tG  = cfg_od ? 10'd10  : 10'd0;
    wire [9:0] tH  = cfg_od ? 10'd280 : 10'd480;
    wire [9:0] tI  = cfg_od ? 10'd34  : 10'd70;
    wire [9:0] tJ  = cfg_od ? 10'd160 : 10'd410;
    wire [9:0] tSI = cfg_od ? 10'd3   : 10'd8;

    // active pullup length after a release, in ticks
    localparam [9:0] T_APU = 10'd2;

    // slot event ticks, counted from the slot start edge (tick 0)
    wire [9:0] s_rel  = curbit ? tA : tC;                 // master releases
    wire [9:0] s_apu  = s_rel + T_APU;                    // active pullup ends
    wire [9:0] s_samp = tA + tE;                          // sample point
    wire [9:0] s_end  = curbit ? (currd ? (tA + tE + tF) : (tA + tB))
                               : (tC + tD);               // slot end

    // slot timer: the slot time after this edge (it advances on tick edges
    // and holds at its top value) and the ticks left to the slot end
    wire [9:0] s_now   = (tcnt == 10'h3FF) ? tcnt : tcnt + {9'd0, tick};
    wire [9:0] s_left  = s_end - s_now;
    wire       at_rel  = (s_now == s_rel);
    wire       at_apu  = (s_now == s_apu);
    wire       at_samp = (s_now == s_samp);
    wire       at_end  = (s_left == 10'd0);

    // reset event ticks, counted from the reset's tick 0
    wire [9:0] r_low  = tG;
    wire [9:0] r_rel  = tG + tH;
    wire [9:0] r_apu  = tG + tH + T_APU;
    wire [9:0] r_si   = tG + tH + tSI;
    wire [9:0] r_pd   = tG + tH + tI;
    wire [9:0] r_end  = tG + tH + tI + tJ;

    // Dallas / Maxim CRC-8, x^8 + x^5 + x^4 + 1, LSB first
    function [7:0] crc8_step;
        input [7:0] c;
        input       b;
        reg         fb;
        begin
            fb        = c[0] ^ b;
            crc8_step = {1'b0, c[7:1]} ^ (fb ? 8'h8C : 8'h00);
        end
    endfunction

    // ---------------------------------------------------------------------
    // next-state logic
    // ---------------------------------------------------------------------
    reg [2:0] state_n;
    reg [2:0] op_n;
    reg [9:0] tcnt_n;
    reg [2:0] bitidx_n;
    reg [1:0] tph_n;
    reg       dirin_n;
    reg [7:0] shreg_n;
    reg       curbit_n;
    reg       currd_n;
    reg       oe_n;
    reg       o_n;
    reg       spu_n;
    reg       pres_n;
    reg       shrt_n;
    reg       sbr_n;
    reg       tsb_n;
    reg       dir_n;
    reg [7:0] rdata_n;
    reg [7:0] crc_n;
    reg       evd_n;
    reg       evp_n;
    reg       evs_n;
    reg       evt_n;
    reg       evu_n;
    reg       evo_n;

    // decision chain inside one tick edge: store -> load -> slot ready
    reg       do_store;
    reg       do_load;
    reg       do_ready;
    reg       rdy_bit;
    reg       rdy_rd;
    reg [9:0] nt;          // tick count after this tick edge
    reg       spu_here;    // strong pullup applies to the current slot

    always @(*) begin
        state_n  = state;
        op_n     = op;
        tcnt_n   = tcnt;
        bitidx_n = bitidx;
        tph_n    = tph;
        dirin_n  = dirin;
        shreg_n  = shreg;
        curbit_n = curbit;
        currd_n  = currd;
        oe_n     = ow_oe;
        o_n      = ow_o;
        spu_n    = spu_o;
        pres_n   = pres;
        shrt_n   = shrt;
        sbr_n    = sbr;
        tsb_n    = tsb;
        dir_n    = dir;
        rdata_n  = rdata;
        crc_n    = crc;
        evd_n    = 1'b0;
        evp_n    = 1'b0;
        evs_n    = 1'b0;
        evt_n    = 1'b0;
        evu_n    = 1'b0;
        evo_n    = 1'b0;
        tx_pop   = 1'b0;
        rx_push  = 1'b0;
        bcnt_dec = 1'b0;
        do_store = 1'b0;
        do_load  = 1'b0;
        do_ready = 1'b0;
        rdy_bit  = 1'b1;
        rdy_rd   = 1'b1;
        nt       = tcnt + 10'd1;
        spu_here = cfg_spu & ((op == OP_BIT) | ((op == OP_WRB) & (bitidx == 3'd7)));

        if (abort) begin
            // abort wins over everything else on its edge
            state_n = ST_IDLE;
            oe_n    = 1'b0;
            o_n     = 1'b0;
            spu_n   = 1'b0;
        end else if (cmd_go) begin
            // command accepted: wait for the lead-in tick
            state_n  = ST_LEAD;
            op_n     = cmd_op;
            shreg_n  = cmd_data;
            dirin_n  = cmd_data[0];
            bitidx_n = 3'd0;
            tph_n    = 2'd0;
            tcnt_n   = 10'd0;
            oe_n     = 1'b0;          // a running strong pullup ends here
            o_n      = 1'b0;
            spu_n    = 1'b0;
            if (cmd_op == OP_RST) begin
                pres_n = 1'b0;
                shrt_n = 1'b0;
            end
        end else if (spu_cancel) begin
            oe_n  = 1'b0;
            o_n   = 1'b0;
            spu_n = 1'b0;
        end else if (tick) begin
            case (state)
                // ---------------------------------------------------------
                ST_LEAD: begin
                    case (op)
                        OP_RST: begin
                            state_n = ST_RST;
                            tcnt_n  = 10'd0;
                            if (r_low == 10'd0) begin
                                oe_n = 1'b1;
                                o_n  = 1'b0;
                            end
                        end
                        OP_BLK: begin
                            do_load = 1'b1;
                        end
                        OP_BIT: begin
                            do_ready = 1'b1;
                            rdy_bit  = dirin;
                            rdy_rd   = 1'b1;
                        end
                        OP_WRB: begin
                            do_ready = 1'b1;
                            rdy_bit  = shreg[0];
                            rdy_rd   = 1'b0;
                        end
                        default: begin           // read byte, triplet
                            do_ready = 1'b1;
                            rdy_bit  = 1'b1;
                            rdy_rd   = 1'b1;
                        end
                    endcase
                end
                // ---------------------------------------------------------
                ST_RST: begin
                    tcnt_n = nt;
                    if (nt == r_low) begin
                        oe_n = 1'b1;
                        o_n  = 1'b0;
                    end
                    if (nt == r_rel) begin
                        oe_n = cfg_apu;
                        o_n  = cfg_apu;
                    end
                    if (nt == r_apu) begin
                        oe_n = 1'b0;
                        o_n  = 1'b0;
                    end
                    if (nt == r_si) begin
                        shrt_n = ~line;
                        if (!line) begin
                            evs_n   = 1'b1;
                            evd_n   = 1'b1;
                            state_n = ST_IDLE;
                        end
                    end
                    if (nt == r_pd) begin
                        pres_n = ~line;
                        evp_n  = ~line;
                    end
                    if (nt == r_end) begin
                        evd_n   = 1'b1;
                        state_n = ST_IDLE;
                    end
                end
                // ---------------------------------------------------------
                ST_WAIT: begin
                    if (line) begin
                        state_n = ST_SLOT;
                        tcnt_n  = 10'd0;
                        oe_n    = 1'b1;
                        o_n     = 1'b0;
                        spu_n   = 1'b0;
                    end else if (nt >= {2'b00, tmo}) begin
                        evt_n   = 1'b1;
                        evd_n   = 1'b1;
                        state_n = ST_IDLE;
                    end else begin
                        tcnt_n = nt;
                    end
                end
                // ---------------------------------------------------------
                ST_SLOT: begin
                    tcnt_n = s_now;
                    // release of the low drive
                    if (at_rel) begin
                        if (spu_here) begin
                            oe_n  = 1'b1;
                            o_n   = 1'b1;
                            spu_n = 1'b1;
                        end else begin
                            oe_n  = cfg_apu;
                            o_n   = cfg_apu;
                            spu_n = 1'b0;
                        end
                    end
                    // end of the active pullup
                    if (at_apu && !spu_o) begin
                        oe_n = 1'b0;
                        o_n  = 1'b0;
                    end
                    // sample point
                    if (at_samp) begin
                        case (op)
                            OP_BIT: begin
                                sbr_n = line;
                            end
                            OP_TRI: begin
                                if (tph == 2'd0) begin
                                    sbr_n = line;
                                end else if (tph == 2'd1) begin
                                    tsb_n = line;
                                    dir_n = sbr | (~line & dirin);
                                end
                            end
                            OP_WRB: begin
                                rdata_n = {line, rdata[7:1]};
                                crc_n   = crc8_step(crc, curbit);
                            end
                            default: begin       // read byte, block
                                rdata_n = {line, rdata[7:1]};
                                crc_n   = crc8_step(crc, line);
                            end
                        endcase
                    end
                    // end of the slot
                    if (at_end) begin
                        case (op)
                            OP_BIT: begin
                                evd_n   = 1'b1;
                                state_n = ST_IDLE;
                            end
                            OP_TRI: begin
                                if (tph == 2'd2) begin
                                    evd_n   = 1'b1;
                                    state_n = ST_IDLE;
                                end else begin
                                    tph_n    = tph + 2'd1;
                                    do_ready = 1'b1;
                                    rdy_bit  = (tph == 2'd0) ? 1'b1 : dir;
                                    rdy_rd   = (tph == 2'd0);
                                end
                            end
                            default: begin       // write byte, read byte, block
                                if (bitidx == 3'd7) begin
                                    if (op == OP_BLK) begin
                                        do_store = 1'b1;
                                    end else begin
                                        evd_n   = 1'b1;
                                        state_n = ST_IDLE;
                                    end
                                end else begin
                                    bitidx_n = bitidx + 3'd1;
                                    shreg_n  = {1'b0, shreg[7:1]};
                                    do_ready = 1'b1;
                                    rdy_bit  = (op == OP_RDB) ? 1'b1 : shreg[1];
                                    rdy_rd   = (op != OP_WRB);
                                end
                            end
                        endcase
                    end
                end
                // ---------------------------------------------------------
                ST_TXW: begin
                    do_load = 1'b1;
                end
                ST_RXW: begin
                    do_store = 1'b1;
                end
                default: begin
                end
            endcase

            // block: store the finished byte into the RX FIFO
            if (do_store) begin
                if (rx_full) begin
                    if (cfg_stall) begin
                        state_n = ST_RXW;
                    end else begin
                        evo_n   = 1'b1;
                        evd_n   = 1'b1;
                        state_n = ST_IDLE;
                    end
                end else begin
                    rx_push  = 1'b1;
                    bcnt_dec = 1'b1;
                    if (bcnt == 8'd1) begin
                        evd_n   = 1'b1;
                        state_n = ST_IDLE;
                    end else begin
                        do_load = 1'b1;
                    end
                end
            end

            // block: take the next byte from the TX FIFO
            if (do_load) begin
                if (tx_empty) begin
                    if (cfg_stall) begin
                        state_n = ST_TXW;
                    end else begin
                        evu_n   = 1'b1;
                        evd_n   = 1'b1;
                        state_n = ST_IDLE;
                    end
                end else begin
                    tx_pop   = 1'b1;
                    shreg_n  = tx_head;
                    bitidx_n = 3'd0;
                    do_ready = 1'b1;
                    rdy_bit  = tx_head[0];
                    rdy_rd   = 1'b1;
                end
            end

            // a slot is due: start it if the bus is high, else recovery wait
            if (do_ready) begin
                curbit_n = rdy_bit;
                currd_n  = rdy_rd;
                if (line) begin
                    state_n = ST_SLOT;
                    tcnt_n  = 10'd0;
                    oe_n    = 1'b1;
                    o_n     = 1'b0;
                    spu_n   = 1'b0;
                end else if (tmo == 8'd0) begin
                    evt_n   = 1'b1;
                    evd_n   = 1'b1;
                    state_n = ST_IDLE;
                end else begin
                    state_n = ST_WAIT;
                    tcnt_n  = 10'd0;
                end
            end
        end

        // a CRC register write wins over a CRC update on the same edge
        if (crc_we)
            crc_n = crc_wdata;
    end

    // ---------------------------------------------------------------------
    // registers
    // ---------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state    <= ST_IDLE;
            op       <= 3'd0;
            tcnt     <= 10'd0;
            bitidx   <= 3'd0;
            tph      <= 2'd0;
            dirin    <= 1'b0;
            shreg    <= 8'd0;
            curbit   <= 1'b1;
            currd    <= 1'b1;
            ow_oe    <= 1'b0;
            ow_o     <= 1'b0;
            spu_o    <= 1'b0;
            pres     <= 1'b0;
            shrt     <= 1'b0;
            sbr      <= 1'b0;
            tsb      <= 1'b0;
            dir      <= 1'b0;
            rdata    <= 8'd0;
            crc      <= 8'd0;
            ev_done  <= 1'b0;
            ev_pdet  <= 1'b0;
            ev_short <= 1'b0;
            ev_tmo   <= 1'b0;
            ev_txur  <= 1'b0;
            ev_rxor  <= 1'b0;
        end else begin
            state    <= state_n;
            op       <= op_n;
            tcnt     <= tcnt_n;
            bitidx   <= bitidx_n;
            tph      <= tph_n;
            dirin    <= dirin_n;
            shreg    <= shreg_n;
            curbit   <= curbit_n;
            currd    <= currd_n;
            ow_oe    <= oe_n;
            ow_o     <= o_n;
            spu_o    <= spu_n;
            pres     <= pres_n;
            shrt     <= shrt_n;
            sbr      <= sbr_n;
            tsb      <= tsb_n;
            dir      <= dir_n;
            rdata    <= rdata_n;
            crc      <= crc_n;
            ev_done  <= evd_n;
            ev_pdet  <= evp_n;
            ev_short <= evs_n;
            ev_tmo   <= evt_n;
            ev_txur  <= evu_n;
            ev_rxor  <= evo_n;
        end
    end

    assign busy    = (state != ST_IDLE);
    assign rwait   = (state == ST_WAIT);
    assign fstall  = (state == ST_TXW) | (state == ST_RXW);
    assign rx_data = rdata;
endmodule


// -----------------------------------------------------------------------------
// gow_regs: APB register block.
//
// Word offsets (PADDR[5:2], with PADDR[15:6] = 0):
//   0 CMD   1 CFG   2 DIV    3 LINE   4 STATUS  5 INTF  6 INTE
//   7 TXDATA  8 RXDATA  9 BCNT  10 CRC  11 RDATA  12 CTRL
// -----------------------------------------------------------------------------
module gow_regs (
    input  wire        clk,
    input  wire        rst_n,
    // APB
    input  wire        psel,
    input  wire        penable,
    input  wire        pwrite,
    input  wire [15:2] paddr,
    input  wire [15:0] pwdata,
    output reg  [31:0] prdata,
    output reg         irq,
    // to the engine
    output wire        cmd_go,
    output wire [2:0]  cmd_op,
    output wire [7:0]  cmd_data,
    output wire        abort,
    output wire        spu_cancel,
    output wire        cfg_od,
    output wire        cfg_spu,
    output wire        cfg_apu,
    output wire        cfg_stall,
    output wire [7:0]  div_std,
    output wire [7:0]  div_od,
    output wire [3:0]  filt,
    output wire [7:0]  tmo,
    output wire [7:0]  bcnt,
    output wire        crc_we,
    output wire [7:0]  crc_wdata,
    // from the engine
    input  wire        busy,
    input  wire        rwait,
    input  wire        fstall,
    input  wire        pres,
    input  wire        shrt,
    input  wire        sbr,
    input  wire        tsb,
    input  wire        dir,
    input  wire        line,
    input  wire        spu_on,
    input  wire [7:0]  rdata,
    input  wire [7:0]  crc,
    input  wire        ev_done,
    input  wire        ev_pdet,
    input  wire        ev_short,
    input  wire        ev_tmo,
    input  wire        ev_txur,
    input  wire        ev_rxor,
    input  wire        bcnt_dec,
    // FIFOs
    output wire        tx_push,
    output wire        tx_flush,
    output wire        rx_pop,
    output wire        rx_flush,
    input  wire [2:0]  tx_level,
    input  wire [2:0]  rx_level,
    input  wire [7:0]  rx_head
);
    localparam [3:0] W_CMD  = 4'd0;
    localparam [3:0] W_CFG  = 4'd1;
    localparam [3:0] W_DIV  = 4'd2;
    localparam [3:0] W_LINE = 4'd3;
    localparam [3:0] W_STAT = 4'd4;
    localparam [3:0] W_INTF = 4'd5;
    localparam [3:0] W_INTE = 4'd6;
    localparam [3:0] W_TXD  = 4'd7;
    localparam [3:0] W_RXD  = 4'd8;
    localparam [3:0] W_BCNT = 4'd9;
    localparam [3:0] W_CRC  = 4'd10;
    localparam [3:0] W_RDAT = 4'd11;
    localparam [3:0] W_CTRL = 4'd12;

    // CFG bit positions
    localparam CFG_OD    = 0;
    localparam CFG_SPU   = 1;
    localparam CFG_APU   = 2;
    localparam CFG_STALL = 3;

    // reset values
    localparam [7:0] RST_DIV_STD = 8'd99;
    localparam [7:0] RST_DIV_OD  = 8'd24;
    localparam [3:0] RST_FILT    = 4'd3;
    localparam [7:0] RST_TMO     = 8'd64;

    // ---------------------------------------------------------------------
    // decode
    // ---------------------------------------------------------------------
    wire       wr_en  = psel & penable & pwrite;
    wire       rd_en  = psel & penable & ~pwrite;
    wire       mapped = (paddr[15:6] == 10'd0);
    wire [3:0] widx   = paddr[5:2];

    wire wsel_cmd  = wr_en & mapped & (widx == W_CMD);
    wire wsel_cfg  = wr_en & mapped & (widx == W_CFG);
    wire wsel_div  = wr_en & mapped & (widx == W_DIV);
    wire wsel_line = wr_en & mapped & (widx == W_LINE);
    wire wsel_intf = wr_en & mapped & (widx == W_INTF);
    wire wsel_inte = wr_en & mapped & (widx == W_INTE);
    wire wsel_txd  = wr_en & mapped & (widx == W_TXD);
    wire wsel_bcnt = wr_en & mapped & (widx == W_BCNT);
    wire wsel_crc  = wr_en & mapped & (widx == W_CRC);
    wire wsel_ctrl = wr_en & mapped & (widx == W_CTRL);
    wire rsel_rxd  = rd_en & mapped & (widx == W_RXD);

    // ---------------------------------------------------------------------
    // registers
    // ---------------------------------------------------------------------
    reg [3:0]  cmd_op_r;
    reg [7:0]  cmd_dat_r;
    reg [3:0]  cfg_r;
    reg [7:0]  div_std_r;
    reg [7:0]  div_od_r;
    reg [3:0]  filt_r;
    reg [7:0]  tmo_r;
    reg [11:0] intf_r;
    reg [11:0] inte_r;
    reg [7:0]  bcnt_r;

    // ---------------------------------------------------------------------
    // command acceptance
    // ---------------------------------------------------------------------
    wire [3:0] wop      = pwdata[3:0];
    wire       op_valid = (wop >= 4'd1) && (wop <= 4'd6);
    wire       blk_zero = (wop == 4'd6) && (bcnt_r == 8'd0);
    wire       cmd_ok   = wsel_cmd & ~busy & op_valid & ~blk_zero;
    wire       cmd_rej  = wsel_cmd & ~cmd_ok;

    assign cmd_go   = cmd_ok;
    assign cmd_op   = wop[2:0];
    assign cmd_data = pwdata[15:8];

    // configuration write: upper nibble must be the complement of the lower
    wire cfg_cmpl = (pwdata[7:4] == ~pwdata[3:0]);
    wire cfg_ok   = wsel_cfg & ~busy & cfg_cmpl;
    wire cfg_rej  = wsel_cfg & ~cfg_ok;

    assign spu_cancel = cfg_ok & ~pwdata[CFG_SPU];

    // control strobes
    assign abort    = wsel_ctrl & pwdata[0];
    assign tx_flush = wsel_ctrl & (pwdata[0] | pwdata[1]);
    assign rx_flush = wsel_ctrl & pwdata[2];

    // FIFO access
    assign tx_push = wsel_txd;
    assign rx_pop  = rsel_rxd;
    wire   txovf   = wsel_txd & (tx_level == 3'd4);
    wire   rxuf    = rsel_rxd & (rx_level == 3'd0);

    // CRC
    assign crc_we    = wsel_crc;
    assign crc_wdata = pwdata[7:0];

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cmd_op_r  <= 4'd0;
            cmd_dat_r <= 8'd0;
        end else if (cmd_ok) begin
            cmd_op_r  <= wop;
            cmd_dat_r <= pwdata[15:8];
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cfg_r <= 4'd0;
        end else if (cfg_ok) begin
            cfg_r <= pwdata[3:0];
        end else if (abort) begin
            cfg_r[CFG_SPU] <= 1'b0;
        end else if (cmd_ok && (spu_on || (wop == 4'd1))) begin
            cfg_r[CFG_SPU] <= 1'b0;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            div_std_r <= RST_DIV_STD;
            div_od_r  <= RST_DIV_OD;
        end else if (wsel_div) begin
            div_std_r <= pwdata[7:0];
            div_od_r  <= pwdata[15:8];
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            filt_r <= RST_FILT;
            tmo_r  <= RST_TMO;
        end else if (wsel_line) begin
            filt_r <= pwdata[3:0];
            tmo_r  <= pwdata[15:8];
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            inte_r <= 12'd0;
        end else if (wsel_inte) begin
            inte_r <= pwdata[11:0];
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            bcnt_r <= 8'd0;
        end else if (wsel_bcnt && !busy) begin
            bcnt_r <= pwdata[7:0];
        end else if (bcnt_dec) begin
            bcnt_r <= bcnt_r - 8'd1;
        end
    end

    // ---------------------------------------------------------------------
    // interrupt flags: set wins over a write-1-to-clear on the same edge
    //  0 DONE   1 PDET   2 SHORT  3 TMO   4 TXUR  5 RXOR
    //  6 ABRT   7 REJ    8 TXOVF  9 RXUF  10 RXNE 11 TXE
    // ---------------------------------------------------------------------
    wire [11:0] fset = {
        (tx_level == 3'd0),     // 11 TXE  (level)
        (rx_level != 3'd0),     // 10 RXNE (level)
        rxuf,                   //  9
        txovf,                  //  8
        cmd_rej | cfg_rej,      //  7
        abort & busy,           //  6
        ev_rxor,                //  5
        ev_txur,                //  4
        ev_tmo,                 //  3
        ev_short,               //  2
        ev_pdet,                //  1
        ev_done                 //  0
    };
    wire [11:0] fclr = wsel_intf ? pwdata[11:0] : 12'd0;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            intf_r <= 12'd0;
            irq    <= 1'b0;
        end else begin
            intf_r <= (intf_r & ~fclr) | fset;
            irq    <= |(intf_r & inte_r);
        end
    end

    // ---------------------------------------------------------------------
    // read mux (combinational, follows PADDR in every cycle)
    // ---------------------------------------------------------------------
    always @(*) begin
        prdata = 32'd0;
        if (mapped) begin
            case (widx)
                W_CMD:  prdata = {16'd0, cmd_dat_r, 4'd0, cmd_op_r};
                W_CFG:  prdata = {28'd0, cfg_r};
                W_DIV:  prdata = {16'd0, div_od_r, div_std_r};
                W_LINE: prdata = {16'd0, tmo_r, 4'd0, filt_r};
                W_STAT: prdata = {14'd0, fstall, rwait,
                                  1'b0, rx_level, 1'b0, tx_level,
                                  spu_on, line, dir, tsb, sbr, shrt, pres, busy};
                W_INTF: prdata = {20'd0, intf_r};
                W_INTE: prdata = {20'd0, inte_r};
                W_RXD:  prdata = {24'd0, (rx_level != 3'd0) ? rx_head : 8'd0};
                W_BCNT: prdata = {24'd0, bcnt_r};
                W_CRC:  prdata = {24'd0, crc};
                W_RDAT: prdata = {24'd0, rdata};
                default: prdata = 32'd0;   // TXDATA, CTRL, 0x34 to 0x3C
            endcase
        end
    end

    // ---------------------------------------------------------------------
    // outputs to the engine
    // ---------------------------------------------------------------------
    assign cfg_od    = cfg_r[CFG_OD];
    assign cfg_spu   = cfg_r[CFG_SPU];
    assign cfg_apu   = cfg_r[CFG_APU];
    assign cfg_stall = cfg_r[CFG_STALL];
    assign div_std   = div_std_r;
    assign div_od    = div_od_r;
    assign filt      = filt_r;
    assign tmo       = tmo_r;
    assign bcnt      = bcnt_r;
endmodule


// -----------------------------------------------------------------------------
// gen_onewire: top level.
// -----------------------------------------------------------------------------
module gen_onewire (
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
    output wire        ow_o,
    output wire        ow_oe,
    input  wire        ow_i,
    output wire        spu_o
);
    // engine <-> registers
    wire       cmd_go;
    wire [2:0] cmd_op;
    wire [7:0] cmd_data;
    wire       abort;
    wire       spu_cancel;
    wire       cfg_od;
    wire       cfg_spu;
    wire       cfg_apu;
    wire       cfg_stall;
    wire [7:0] div_std;
    wire [7:0] div_od;
    wire [3:0] filt;
    wire [7:0] tmo;
    wire [7:0] bcnt;
    wire       bcnt_dec;
    wire       crc_we;
    wire [7:0] crc_wdata;
    wire       busy;
    wire       rwait;
    wire       fstall;
    wire       pres;
    wire       shrt;
    wire       sbr;
    wire       tsb;
    wire       dir;
    wire [7:0] rdata;
    wire [7:0] crc;
    wire       ev_done;
    wire       ev_pdet;
    wire       ev_short;
    wire       ev_tmo;
    wire       ev_txur;
    wire       ev_rxor;

    // input path
    wire       line;

    // FIFOs
    wire       tx_push;
    wire       tx_pop;
    wire       tx_flush;
    wire [7:0] tx_head;
    wire [2:0] tx_level;
    wire       tx_full;
    wire       tx_empty;
    wire       rx_push;
    wire       rx_pop;
    wire       rx_flush;
    wire [7:0] rx_data;
    wire [7:0] rx_head;
    wire [2:0] rx_level;
    wire       rx_full;
    wire       rx_empty;

    // pins
    wire       oe_w;
    wire       o_w;
    wire       spu_w;

    assign PREADY = 1'b1;
    assign ow_oe  = oe_w;
    assign ow_o   = o_w;
    assign spu_o  = spu_w;

    // bits of the APB bus the block does not decode
    wire _unused_ok = &{1'b0, PADDR[31:16], PADDR[1:0], PWDATA[31:16],
                        tx_full, rx_empty};

    gow_inpath u_inpath (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .ow_i     (ow_i),
        .ow_oe    (oe_w),
        .ow_o     (o_w),
        .filt_len (filt),
        .line     (line)
    );

    gow_fifo4 u_txfifo (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .flush (tx_flush),
        .push  (tx_push),
        .wdata (PWDATA[7:0]),
        .pop   (tx_pop),
        .head  (tx_head),
        .level (tx_level),
        .full  (tx_full),
        .empty (tx_empty)
    );

    gow_fifo4 u_rxfifo (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .flush (rx_flush),
        .push  (rx_push),
        .wdata (rx_data),
        .pop   (rx_pop),
        .head  (rx_head),
        .level (rx_level),
        .full  (rx_full),
        .empty (rx_empty)
    );

    gow_engine u_engine (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .cmd_go     (cmd_go),
        .cmd_op     (cmd_op),
        .cmd_data   (cmd_data),
        .abort      (abort),
        .spu_cancel (spu_cancel),
        .cfg_od     (cfg_od),
        .cfg_apu    (cfg_apu),
        .cfg_spu    (cfg_spu),
        .cfg_stall  (cfg_stall),
        .div_std    (div_std),
        .div_od     (div_od),
        .tmo        (tmo),
        .bcnt       (bcnt),
        .crc_we     (crc_we),
        .crc_wdata  (crc_wdata),
        .line       (line),
        .tx_empty   (tx_empty),
        .tx_head    (tx_head),
        .rx_full    (rx_full),
        .tx_pop     (tx_pop),
        .rx_push    (rx_push),
        .bcnt_dec   (bcnt_dec),
        .rx_data    (rx_data),
        .ow_o       (o_w),
        .ow_oe      (oe_w),
        .spu_o      (spu_w),
        .busy       (busy),
        .rwait      (rwait),
        .fstall     (fstall),
        .pres       (pres),
        .shrt       (shrt),
        .sbr        (sbr),
        .tsb        (tsb),
        .dir        (dir),
        .rdata      (rdata),
        .crc        (crc),
        .ev_done    (ev_done),
        .ev_pdet    (ev_pdet),
        .ev_short   (ev_short),
        .ev_tmo     (ev_tmo),
        .ev_txur    (ev_txur),
        .ev_rxor    (ev_rxor)
    );

    gow_regs u_regs (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .psel       (PSEL),
        .penable    (PENABLE),
        .pwrite     (PWRITE),
        .paddr      (PADDR[15:2]),
        .pwdata     (PWDATA[15:0]),
        .prdata     (PRDATA),
        .irq        (IRQ),
        .cmd_go     (cmd_go),
        .cmd_op     (cmd_op),
        .cmd_data   (cmd_data),
        .abort      (abort),
        .spu_cancel (spu_cancel),
        .cfg_od     (cfg_od),
        .cfg_spu    (cfg_spu),
        .cfg_apu    (cfg_apu),
        .cfg_stall  (cfg_stall),
        .div_std    (div_std),
        .div_od     (div_od),
        .filt       (filt),
        .tmo        (tmo),
        .bcnt       (bcnt),
        .crc_we     (crc_we),
        .crc_wdata  (crc_wdata),
        .busy       (busy),
        .rwait      (rwait),
        .fstall     (fstall),
        .pres       (pres),
        .shrt       (shrt),
        .sbr        (sbr),
        .tsb        (tsb),
        .dir        (dir),
        .line       (line),
        .spu_on     (spu_w),
        .rdata      (rdata),
        .crc        (crc),
        .ev_done    (ev_done),
        .ev_pdet    (ev_pdet),
        .ev_short   (ev_short),
        .ev_tmo     (ev_tmo),
        .ev_txur    (ev_txur),
        .ev_rxor    (ev_rxor),
        .bcnt_dec   (bcnt_dec),
        .tx_push    (tx_push),
        .tx_flush   (tx_flush),
        .rx_pop     (rx_pop),
        .rx_flush   (rx_flush),
        .tx_level   (tx_level),
        .rx_level   (rx_level),
        .rx_head    (rx_head)
    );
endmodule
