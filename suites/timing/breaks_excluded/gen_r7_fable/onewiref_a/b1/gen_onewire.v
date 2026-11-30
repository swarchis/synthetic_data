// =============================================================================
//  gen_r7_fable.v
//
//  gen_onewire : 1-Wire bus master with an APB3 slave interface.
//
//  Modules in this file
//    ow_input     open-drain wire model, 2-flop synchronizer, run-length filter
//    ow_fifo      4-entry, 8-bit synchronous FIFO (instantiated for TX and RX)
//    ow_crc8      one bit-step of the Dallas CRC-8 (x^8 + x^5 + x^4 + 1)
//    ow_slot      slot engine: prescaler, tick counter, write / read slots,
//                 bus reset sequence, recovery wait, stuck-low timeout and
//                 active pullup
//    ow_cmd       command sequencer: reset / bit / byte / triplet / block
//                 commands, receive shift register, CRC, result bits, strong
//                 pullup and event pulses
//    ow_regs      APB register block, interrupt flags, interrupt request
//    gen_onewire  top level
//
//  One clock (PCLK), one asynchronous active-low reset (PRESETn).  Every
//  register has a reset value.  All timing on the wire is counted in ticks of
//  (divisor + 1) PCLK cycles.
// =============================================================================


// =============================================================================
//  ow_input : wire model, synchronizer and glitch filter
// -----------------------------------------------------------------------------
//  The open-drain wire is modelled inside the block.  It is low when another
//  device pulls it low (ow_i = 0) or when the master's own pulldown is on, so
//  the master always sees its own low pulses, whether or not the testbench
//  loops the pins back.
//
//  The wire level is captured by two flip-flops.  The filter then keeps a run
//  counter: while the synchronized level differs from the filtered level the
//  counter counts, and when it has reached filt_len the filtered level takes
//  the synchronized level.  A synchronized level equal to the filtered level
//  clears the counter.  Every decision in the block is made on line_f.
// =============================================================================
module ow_input (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       ow_i,        // level driven by the other devices, 1 = released
    input  wire       pd,          // the master's own pulldown is on
    input  wire [3:0] filt_len,    // FILT register
    output wire       line_f       // filtered wire level
);

    // the wire: wired-AND of every device on it
    wire bus = ow_i & ~pd;

    // ------------------------------------------------------------------
    // two-flop synchronizer (idle level of the wire is 1)
    // ------------------------------------------------------------------
    reg sync1;
    reg sync2;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sync1 <= 1'b1;
            sync2 <= 1'b1;
        end else begin
            sync1 <= bus;
            sync2 <= sync1;
        end
    end

    // ------------------------------------------------------------------
    // run-length filter
    // ------------------------------------------------------------------
    reg       filt_q;
    reg [3:0] run_q;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            filt_q <= 1'b1;
            run_q  <= 4'd0;
        end else if (sync2 == filt_q) begin
            // no pending change
            run_q <= 4'd0;
        end else if (run_q >= filt_len) begin
            // the new level has been stable long enough
            filt_q <= sync2;
            run_q  <= 4'd0;
        end else begin
            run_q <= run_q + 4'd1;
        end
    end

    assign line_f = filt_q;

endmodule


// =============================================================================
//  ow_fifo : 4-entry byte FIFO
// -----------------------------------------------------------------------------
//  Push and pop are judged on the level before the clock edge: a push into a
//  full FIFO is dropped even when a pop happens on the same edge, and a pop of
//  an empty FIFO does nothing even when a push happens on the same edge.
//  flush empties the FIFO and wins over a push or pop on the same edge.
// =============================================================================
module ow_fifo (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       flush,
    input  wire       push,
    input  wire [7:0] din,
    input  wire       pop,
    output wire [7:0] head,
    output wire [2:0] level,
    output wire       empty,
    output wire       full
);

    reg [7:0] mem0;
    reg [7:0] mem1;
    reg [7:0] mem2;
    reg [7:0] mem3;
    reg [1:0] wptr;
    reg [1:0] rptr;
    reg [2:0] cnt;

    assign empty = (cnt == 3'd0);
    assign full  = (cnt == 3'd4);
    assign level = cnt;

    wire do_push = push & ~full;
    wire do_pop  = pop & ~empty;

    // ------------------------------------------------------------------
    // storage
    // ------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            mem0 <= 8'h00;
            mem1 <= 8'h00;
            mem2 <= 8'h00;
            mem3 <= 8'h00;
        end else if (do_push) begin
            case (wptr)
                2'd0:    mem0 <= din;
                2'd1:    mem1 <= din;
                2'd2:    mem2 <= din;
                default: mem3 <= din;
            endcase
        end
    end

    // ------------------------------------------------------------------
    // pointers and level
    // ------------------------------------------------------------------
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
            if (do_push) begin
                wptr <= wptr + 2'd1;
            end
            if (do_pop) begin
                rptr <= rptr + 2'd1;
            end
            if (do_push & ~do_pop) begin
                cnt <= cnt + 3'd1;
            end else if (do_pop & ~do_push) begin
                cnt <= cnt - 3'd1;
            end
        end
    end

    // ------------------------------------------------------------------
    // oldest entry
    // ------------------------------------------------------------------
    reg [7:0] head_r;

    always @(*) begin
        case (rptr)
            2'd0:    head_r = mem0;
            2'd1:    head_r = mem1;
            2'd2:    head_r = mem2;
            default: head_r = mem3;
        endcase
    end

    assign head = head_r;

endmodule


// =============================================================================
//  ow_crc8 : one bit-step of the Dallas / Maxim CRC-8
// -----------------------------------------------------------------------------
//  Polynomial x^8 + x^5 + x^4 + 1, bit-serial, data LSB first.  In the usual
//  right-shifting form the reflected polynomial is 0x8C.
// =============================================================================
module ow_crc8 (
    input  wire [7:0] crc_in,
    input  wire       bit_in,
    output wire [7:0] crc_out
);

    wire mix = crc_in[0] ^ bit_in;

    assign crc_out = {1'b0, crc_in[7:1]} ^ (mix ? 8'h8C : 8'h00);

endmodule


// =============================================================================
//  ow_slot : slot engine
// -----------------------------------------------------------------------------
//  Generates one write / read slot or one bus reset per request and reports
//  the events of it with combinational strobes.  A strobe is 1 in the cycle
//  before the clock edge at which its event happens, so the sequencer acts on
//  the same edge.
//
//  Prescaler: an 8-bit up-counter compared for equality with the divisor of
//  the selected speed.  It is cleared when a slot, a recovery wait or a reset
//  starts, and counts while one of them is running.
//
//  Slot kinds
//    K_W0   pull low for C ticks, slot length C + D
//    K_W1   pull low for A ticks, slot length A + B
//    K_RD   pull low for A ticks, slot length A + E + F
//  Every slot samples the filtered level at the end of tick A + E - 1.
//
//  Recovery wait: a slot is requested with go.  If the filtered level is 1 on
//  the request edge the slot starts on that edge.  Otherwise the engine waits
//  and starts the slot on the first later edge at which the filtered level is
//  1.  While waiting it counts ticks; when a tick ends with the filtered level
//  still 0 and the tick number has reached tmo, the engine gives up.
//
//  Reset: wait G, pull low for H, release, sample for a short SI ticks after
//  the release, sample for presence I ticks after the release, end I + J
//  ticks after the release.  A short ends the reset at the short sample.
//
//  Active pullup: one tick per slot, starting at the first tick end after the
//  release at which the filtered level is 1 (never in the last tick end).
// =============================================================================
module ow_slot (
    input  wire       clk,
    input  wire       rst_n,
    // requests from the command sequencer
    input  wire       go,          // start a slot or a reset on this edge
    input  wire [1:0] go_kind,     // what to start
    input  wire       abort,       // drop everything on this edge
    // configuration
    input  wire       od,          // 1 = overdrive speed
    input  wire [7:0] div_std,     // standard speed divisor
    input  wire [7:0] div_od,      // overdrive speed divisor
    input  wire [7:0] tmo,         // stuck-low timeout in ticks
    input  wire       apu_en,      // active pullup enable
    // filtered wire level
    input  wire       line_f,
    // event strobes
    output wire       sample_stb,  // slot sample point
    output wire       slot_end,    // last tick of a slot ends
    output wire       short_stb,   // reset: short check point
    output wire       pres_stb,    // reset: presence sample point
    output wire       rst_end,     // reset sequence ends
    output wire       tmo_stb,     // recovery wait timed out
    // state
    output wire       waiting,     // recovery wait in progress
    output reg        pd,          // pulldown on
    output reg        apu          // active pullup on
);

    // ------------------------------------------------------------------
    // slot kinds
    // ------------------------------------------------------------------
    localparam [1:0] K_W0  = 2'd0;
    localparam [1:0] K_W1  = 2'd1;
    localparam [1:0] K_RST = 2'd3;

    // ------------------------------------------------------------------
    // timing parameters in ticks (standard, overdrive)
    // ------------------------------------------------------------------
    localparam [9:0] T_A_STD  = 10'd6;
    localparam [9:0] T_A_OD   = 10'd4;
    localparam [9:0] T_B_STD  = 10'd64;
    localparam [9:0] T_B_OD   = 10'd30;
    localparam [9:0] T_C_STD  = 10'd60;
    localparam [9:0] T_C_OD   = 10'd30;
    localparam [9:0] T_D_STD  = 10'd10;
    localparam [9:0] T_D_OD   = 10'd10;
    localparam [9:0] T_E_STD  = 10'd9;
    localparam [9:0] T_E_OD   = 10'd4;
    localparam [9:0] T_F_STD  = 10'd55;
    localparam [9:0] T_F_OD   = 10'd28;
    localparam [9:0] T_G_STD  = 10'd0;
    localparam [9:0] T_G_OD   = 10'd10;
    localparam [9:0] T_H_STD  = 10'd480;
    localparam [9:0] T_H_OD   = 10'd280;
    localparam [9:0] T_I_STD  = 10'd70;
    localparam [9:0] T_I_OD   = 10'd34;
    localparam [9:0] T_J_STD  = 10'd410;
    localparam [9:0] T_J_OD   = 10'd160;
    localparam [9:0] T_SI_STD = 10'd8;
    localparam [9:0] T_SI_OD  = 10'd3;

    wire [9:0] t_a  = od ? T_A_OD  : T_A_STD;
    wire [9:0] t_b  = od ? T_B_OD  : T_B_STD;
    wire [9:0] t_c  = od ? T_C_OD  : T_C_STD;
    wire [9:0] t_d  = od ? T_D_OD  : T_D_STD;
    wire [9:0] t_e  = od ? T_E_OD  : T_E_STD;
    wire [9:0] t_f  = od ? T_F_OD  : T_F_STD;
    wire [9:0] t_g  = od ? T_G_OD  : T_G_STD;
    wire [9:0] t_h  = od ? T_H_OD  : T_H_STD;
    wire [9:0] t_i  = od ? T_I_OD  : T_I_STD;
    wire [9:0] t_j  = od ? T_J_OD  : T_J_STD;
    wire [9:0] t_si = od ? T_SI_OD : T_SI_STD;

    // ------------------------------------------------------------------
    // state
    // ------------------------------------------------------------------
    localparam [1:0] S_IDLE = 2'd0;
    localparam [1:0] S_WAIT = 2'd1;
    localparam [1:0] S_SLOT = 2'd2;
    localparam [1:0] S_RST  = 2'd3;

    reg [1:0] state;
    reg [1:0] kind;       // kind of the slot in progress or waited for
    reg [7:0] pre;        // prescaler
    reg [9:0] tcnt;       // ticks completed in the current slot, wait or reset
    reg       apu_done;   // the active pullup tick of this slot has been used

    wire in_wait = (state == S_WAIT);
    wire in_slot = (state == S_SLOT);
    wire in_rst  = (state == S_RST);

    assign waiting = in_wait;

    // ------------------------------------------------------------------
    // tick generation
    // ------------------------------------------------------------------
    wire [7:0] div_sel = od ? div_od : div_std;
    wire       tick    = (pre == div_sel);      // terminal count: a tick ends
    wire [9:0] tdone   = tcnt + 10'd1;          // ticks completed at this tick end

    // ------------------------------------------------------------------
    // slot event points, in completed ticks
    // ------------------------------------------------------------------
    wire [9:0] low_len  = (kind == K_W0) ? t_c : t_a;
    wire [9:0] smp_at   = t_a + t_e;
    wire [9:0] slot_len = (kind == K_W0) ? (t_c + t_d) :
                          (kind == K_W1) ? (t_a + t_b) :
                                           (t_a + t_e + t_f);

    wire slot_tick = in_slot & tick;

    // the low phase is timed in PCLK cycles (a tick is div_sel + 1 cycles)
    wire [8:0]  tick_cyc = {1'b0, div_sel} + 9'd1;
    wire [18:0] slot_cyc = tcnt * tick_cyc + pre + 19'd1;   // cycles of the slot done at this edge
    wire [18:0] low_cyc  = low_len * tick_cyc;
    wire        slot_rel = slot_tick & (slot_cyc == low_cyc);

    assign sample_stb = slot_tick & (tdone == smp_at);
    assign slot_end   = slot_tick & (tdone == slot_len);

    // ------------------------------------------------------------------
    // reset event points, in completed ticks
    // ------------------------------------------------------------------
    wire [9:0] rst_low_at = t_g;
    wire [9:0] rst_rel_at = t_g + t_h;
    wire [9:0] rst_sht_at = t_g + t_h + t_si;
    wire [9:0] rst_prs_at = t_g + t_h + t_i;
    wire [9:0] rst_len    = t_g + t_h + t_i + t_j;

    wire rst_tick = in_rst & tick;
    wire rst_full = rst_tick & (tdone == rst_len);

    assign short_stb = rst_tick & (tdone == rst_sht_at);
    assign pres_stb  = rst_tick & (tdone == rst_prs_at);
    assign rst_end   = rst_full | (short_stb & ~line_f);

    // ------------------------------------------------------------------
    // recovery wait timeout
    // ------------------------------------------------------------------
    wire wait_exp = (tcnt >= {2'b00, tmo});

    assign tmo_stb = in_wait & ~line_f & tick & wait_exp;

    // ------------------------------------------------------------------
    // active pullup: starts at a tick end after the release
    // ------------------------------------------------------------------
    wire apu_start = apu_en & ~pd & line_f & ~apu_done & ~slot_end;

    // ------------------------------------------------------------------
    // sequential part
    // ------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state    <= S_IDLE;
            kind     <= K_W0;
            pre      <= 8'd0;
            tcnt     <= 10'd0;
            pd       <= 1'b0;
            apu      <= 1'b0;
            apu_done <= 1'b0;
        end else if (abort) begin
            // the wire is released at once; the counters are cleared by
            // the next request
            state <= S_IDLE;
            pd    <= 1'b0;
            apu   <= 1'b0;
        end else begin
            case (state)
                // ----------------------------------------------------
                // recovery wait
                // ----------------------------------------------------
                S_WAIT: begin
                    if (line_f) begin
                        // the wire is high: the slot starts on this edge
                        state <= S_SLOT;
                        pd    <= 1'b1;
                        pre   <= 8'd0;
                        tcnt  <= 10'd0;
                    end else if (tick) begin
                        pre <= 8'd0;
                        if (wait_exp) begin
                            state <= S_IDLE;
                        end else begin
                            tcnt <= tdone;
                        end
                    end else begin
                        pre <= pre + 8'd1;
                    end
                end
                // ----------------------------------------------------
                // write / read slot
                // ----------------------------------------------------
                S_SLOT: begin
                    if (tick) begin
                        pre  <= 8'd0;
                        tcnt <= tdone;
                        apu  <= apu_start;
                        if (apu_start) begin
                            apu_done <= 1'b1;
                        end
                        if (slot_rel) begin
                            pd <= 1'b0;
                        end
                        if (slot_end) begin
                            state <= S_IDLE;
                        end
                    end else begin
                        pre <= pre + 8'd1;
                    end
                end
                // ----------------------------------------------------
                // bus reset
                // ----------------------------------------------------
                S_RST: begin
                    if (tick) begin
                        pre  <= 8'd0;
                        tcnt <= tdone;
                        if (tdone == rst_low_at) begin
                            pd <= 1'b1;
                        end
                        if (tdone == rst_rel_at) begin
                            pd <= 1'b0;
                        end
                        if (rst_end) begin
                            state <= S_IDLE;
                        end
                    end else begin
                        pre <= pre + 8'd1;
                    end
                end
                // ----------------------------------------------------
                // idle: nothing counts
                // ----------------------------------------------------
                default: ;
            endcase

            // --------------------------------------------------------
            // a new slot or reset is requested on this edge (from idle or
            // at the end of the previous slot); the prescaler and the tick
            // counter restart here
            // --------------------------------------------------------
            if (go) begin
                kind     <= go_kind;
                pre      <= 8'd0;
                tcnt     <= 10'd0;
                apu      <= 1'b0;
                apu_done <= 1'b0;
                if (go_kind == K_RST) begin
                    state <= S_RST;
                    pd    <= (rst_low_at == 10'd0);
                end else if (line_f) begin
                    state <= S_SLOT;
                    pd    <= 1'b1;
                end else begin
                    state <= S_WAIT;
                    pd    <= 1'b0;
                end
            end
        end
    end

endmodule


// =============================================================================
//  ow_cmd : command sequencer
// -----------------------------------------------------------------------------
//  Decodes writes to the command register, runs the accepted command as a
//  series of slots (or one reset) on the slot engine, and keeps the results.
//
//  Commands (opcode in CMD[3:0], argument in CMD[15:8])
//    1 RESET    bus reset with short and presence detect
//    2 BIT      one slot; argument bit 0 is the bit (1 = read slot)
//    3 WBYTE    eight write slots, argument is the byte, LSB first
//    4 RBYTE    eight read slots, the byte goes to the RX FIFO
//    5 TRIPLET  two read slots and one write slot; argument bit 0 is the
//               direction used when both reads are 0
//    6 BLOCK    BLEN bytes; argument bit 0 = send 0xFF instead of TX FIFO
//               bytes, argument bit 1 = do not store the received bytes
//    A ABORT    end the running command, end the strong pullup
//
//  Every slot is sampled.  The sample shifts into the receive shift register
//  (first bit ends up in bit 0 after eight slots).  Byte commands also feed
//  the sample to the CRC.
//
//  Events are reported to the register block with pulses that are registered
//  here, so a flag sets one clock after the edge of its event.
// =============================================================================
module ow_cmd (
    input  wire       clk,
    input  wire       rst_n,
    // command register write strobe and data
    input  wire       cmd_wr,
    input  wire [3:0] cmd_op,
    input  wire [7:0] cmd_arg,
    // configuration and register strobes
    input  wire       cfg_spu,       // strong pullup bit of CFG
    input  wire       spu_kill,      // software clears the strong pullup bit on this edge
    input  wire [4:0] blen,          // block byte count
    input  wire       crc_clr,       // software clears the CRC on this edge
    // TX FIFO
    input  wire       tx_empty,
    input  wire [7:0] tx_head,
    output wire       tx_pop,
    // RX FIFO
    input  wire       rx_full,
    output wire       rx_push,
    output wire [7:0] rx_data,
    // slot engine
    output wire       go,
    output wire [1:0] go_kind,
    output wire       abort,
    input  wire       sample_stb,
    input  wire       slot_end,
    input  wire       short_stb,
    input  wire       pres_stb,
    input  wire       rst_end,
    input  wire       tmo_stb,
    input  wire       line_f,
    // status
    output wire       busy,
    output wire       stall,
    output reg        spu_on,
    output reg        sbr,
    output reg        tsb,
    output reg        dir,
    output reg        pres,
    output reg        shrt,
    output reg  [7:0] rsr,
    output reg  [7:0] crc,
    output reg  [3:0] op_q,
    output reg  [7:0] arg_q,
    output reg  [2:0] bitn,
    // to the register block
    output wire       spu_end,       // strong pullup bit must clear on this edge
    output wire       blk_byte_end,  // a block byte ends on this edge
    output reg        ev_done,
    output reg        ev_pres,
    output reg        ev_short,
    output reg        ev_tmo,
    output reg        ev_abort,
    output reg        ev_rej,
    output reg        ev_rxovf,
    output reg        ev_txstall
);

    // ------------------------------------------------------------------
    // opcodes
    // ------------------------------------------------------------------
    localparam [3:0] OP_RESET   = 4'h1;
    localparam [3:0] OP_BIT     = 4'h2;
    localparam [3:0] OP_WBYTE   = 4'h3;
    localparam [3:0] OP_RBYTE   = 4'h4;
    localparam [3:0] OP_TRIPLET = 4'h5;
    localparam [3:0] OP_BLOCK   = 4'h6;
    localparam [3:0] OP_ABORT   = 4'hA;

    // slot kinds (same encoding as in ow_slot)
    localparam [1:0] K_W0  = 2'd0;
    localparam [1:0] K_W1  = 2'd1;
    localparam [1:0] K_RD  = 2'd2;
    localparam [1:0] K_RST = 2'd3;

    // sequencer state
    localparam [1:0] C_IDLE  = 2'd0;
    localparam [1:0] C_RUN   = 2'd1;
    localparam [1:0] C_STALL = 2'd2;

    reg [1:0] cstate;
    reg [6:0] tsr;        // bits of the byte still to be sent, next bit in bit 0

    assign busy  = (cstate != C_IDLE);
    assign stall = (cstate == C_STALL);

    // ------------------------------------------------------------------
    // decode of the command register write
    // ------------------------------------------------------------------
    wire wr_op_abort = (cmd_op == OP_ABORT);
    wire wr_op_bus   = (cmd_op >= OP_RESET) & (cmd_op <= OP_BLOCK);
    wire wr_op_block = (cmd_op == OP_BLOCK);
    wire wr_blk_zero = wr_op_block & (blen == 5'd0);

    wire accept = cmd_wr & ~busy & wr_op_bus & ~wr_blk_zero;
    wire reject = cmd_wr & ~wr_op_abort & ~accept;

    assign abort = cmd_wr & wr_op_abort;

    // ------------------------------------------------------------------
    // first slot of an accepted command
    // ------------------------------------------------------------------
    wire acc_blk_tx = wr_op_block & ~cmd_arg[0];        // block that uses the TX FIFO
    wire acc_stall  = accept & acc_blk_tx & tx_empty;
    wire acc_pop    = accept & acc_blk_tx & ~tx_empty;
    wire acc_go     = accept & ~acc_stall;

    reg [1:0] acc_kind;

    always @(*) begin
        case (cmd_op)
            OP_RESET:   acc_kind = K_RST;
            OP_BIT:     acc_kind = cmd_arg[0] ? K_RD : K_W0;
            OP_WBYTE:   acc_kind = cmd_arg[0] ? K_W1 : K_W0;
            OP_BLOCK:   acc_kind = (cmd_arg[0] | tx_head[0]) ? K_RD : K_W0;
            default:    acc_kind = K_RD;                 // RBYTE, TRIPLET
        endcase
    end

    // ------------------------------------------------------------------
    // running command
    // ------------------------------------------------------------------
    wire is_bit     = (op_q == OP_BIT);
    wire is_wbyte   = (op_q == OP_WBYTE);
    wire is_rbyte   = (op_q == OP_RBYTE);
    wire is_triplet = (op_q == OP_TRIPLET);
    wire is_block   = (op_q == OP_BLOCK);

    wire m_notx     = arg_q[0];             // block: send 0xFF, TX FIFO not used
    wire m_norx     = arg_q[1];             // block: received bytes not stored
    wire byte_last  = (bitn == 3'd7);       // the eighth slot of a byte is in progress
    wire blk_last   = (blen <= 5'd1);       // the byte in progress is the last one

    // ------------------------------------------------------------------
    // what follows the slot that ends on this edge
    // ------------------------------------------------------------------
    reg       nx_go;      // another slot is requested on this edge
    reg       nx_stall;   // block transfer has to wait for a TX byte
    reg       nx_pop;     // the next byte is taken from the TX FIFO
    reg [1:0] nx_kind;

    always @(*) begin
        nx_go    = 1'b0;
        nx_stall = 1'b0;
        nx_pop   = 1'b0;
        nx_kind  = K_RD;
        case (op_q)
            OP_WBYTE: begin
                nx_go   = ~byte_last;
                nx_kind = tsr[0] ? K_W1 : K_W0;
            end
            OP_RBYTE: begin
                nx_go   = ~byte_last;
                nx_kind = K_RD;
            end
            OP_TRIPLET: begin
                nx_go   = (bitn != 3'd2);
                nx_kind = (bitn == 3'd0) ? K_RD : (dir ? K_W1 : K_W0);
            end
            OP_BLOCK: begin
                if (~byte_last) begin
                    nx_go   = 1'b1;
                    nx_kind = tsr[0] ? K_RD : K_W0;
                end else if (blk_last) begin
                    nx_go   = 1'b0;
                end else if (m_notx) begin
                    nx_go   = 1'b1;
                    nx_kind = K_RD;
                end else if (tx_empty) begin
                    nx_stall = 1'b1;
                end else begin
                    nx_go   = 1'b1;
                    nx_pop  = 1'b1;
                    nx_kind = tx_head[0] ? K_RD : K_W0;
                end
            end
            default: begin
                nx_go = 1'b0;                // BIT: one slot only
            end
        endcase
    end

    // a stalled block transfer resumes when the TX FIFO has a byte
    wire stl_go = stall & ~tx_empty;

    // ------------------------------------------------------------------
    // requests to the slot engine and to the FIFOs
    // ------------------------------------------------------------------
    assign go      = ~abort & (acc_go | (slot_end & nx_go) | stl_go);
    assign go_kind = acc_go ? acc_kind :
                     stl_go ? (tx_head[0] ? K_RD : K_W0) :
                              nx_kind;

    assign tx_pop  = ~abort & (acc_pop | (slot_end & nx_pop) | stl_go);

    wire byte_done = slot_end & byte_last;

    assign rx_push      = ~abort & byte_done & (is_rbyte | (is_block & ~m_norx));
    assign rx_data      = rsr;
    assign blk_byte_end = ~abort & byte_done & is_block;

    // ------------------------------------------------------------------
    // ways a command ends
    // ------------------------------------------------------------------
    wire finish  = ~abort & ((slot_end & ~nx_go & ~nx_stall) | rst_end);
    wire timeout = ~abort & tmo_stb;

    // ------------------------------------------------------------------
    // sequencer state
    // ------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cstate <= C_IDLE;
        end else if (abort) begin
            cstate <= C_IDLE;
        end else if (accept) begin
            cstate <= acc_stall ? C_STALL : C_RUN;
        end else if (stl_go) begin
            cstate <= C_RUN;
        end else if (finish | timeout) begin
            cstate <= C_IDLE;
        end else if (slot_end & nx_stall) begin
            cstate <= C_STALL;
        end
    end

    // last accepted command (also the command in progress)
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            op_q  <= 4'h0;
            arg_q <= 8'h00;
        end else if (abort | accept) begin
            op_q  <= cmd_op;
            arg_q <= cmd_arg;
        end
    end

    // slots completed in the current byte or triplet
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            bitn <= 3'd0;
        end else if (accept) begin
            bitn <= 3'd0;
        end else if (slot_end & ~abort) begin
            bitn <= bitn + 3'd1;
        end
    end

    // transmit shift register: loaded with bits 7:1 of a byte when its first
    // slot is requested (bit 0 goes straight to that request), shifted right
    // at every slot end
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tsr <= 7'h7F;
        end else if (accept) begin
            if (wr_op_block) begin
                tsr <= cmd_arg[0] ? 7'h7F : tx_head[7:1];
            end else begin
                tsr <= cmd_arg[7:1];
            end
        end else if (stl_go) begin
            tsr <= tx_head[7:1];
        end else if (slot_end) begin
            if (is_block & byte_last) begin
                tsr <= m_notx ? 7'h7F : tx_head[7:1];
            end else begin
                tsr <= {1'b1, tsr[6:1]};
            end
        end
    end

    // ------------------------------------------------------------------
    // strong pullup
    // ------------------------------------------------------------------
    wire spu_elig = is_bit | is_wbyte;

    assign spu_end = abort | (accept & spu_on);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            spu_on <= 1'b0;
        end else if (abort | accept | spu_kill) begin
            spu_on <= 1'b0;
        end else if (finish & spu_elig & cfg_spu) begin
            spu_on <= 1'b1;
        end
    end

    // ------------------------------------------------------------------
    // samples: receive shift register, single-bit and triplet results
    // ------------------------------------------------------------------
    wire smp = sample_stb & ~abort;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rsr <= 8'h00;
            sbr <= 1'b0;
            tsb <= 1'b0;
            dir <= 1'b0;
        end else if (smp) begin
            rsr <= {line_f, rsr[7:1]};
            if (is_bit) begin
                sbr <= line_f;
            end
            if (is_triplet & (bitn == 3'd0)) begin
                sbr <= line_f;
            end
            if (is_triplet & (bitn == 3'd1)) begin
                tsb <= line_f;
                dir <= sbr | (~line_f & arg_q[0]);
            end
        end
    end

    // ------------------------------------------------------------------
    // reset results
    // ------------------------------------------------------------------
    wire short_hit = short_stb & ~line_f & ~abort;
    wire pres_hit  = pres_stb & ~line_f & ~abort;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            shrt <= 1'b0;
            pres <= 1'b0;
        end else if (!abort) begin
            if (short_stb) begin
                shrt <= ~line_f;
                if (~line_f) begin
                    pres <= 1'b0;
                end
            end
            if (pres_stb) begin
                pres <= ~line_f;
            end
        end
    end

    // ------------------------------------------------------------------
    // CRC over the sampled bits of byte commands
    // ------------------------------------------------------------------
    wire [7:0] crc_nxt;

    ow_crc8 u_crc8 (
        .crc_in  (crc),
        .bit_in  (line_f),
        .crc_out (crc_nxt)
    );

    wire crc_en = smp & (is_wbyte | is_rbyte | is_block);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            crc <= 8'h00;
        end else if (crc_clr) begin
            crc <= 8'h00;
        end else if (crc_en) begin
            crc <= crc_nxt;
        end
    end

    // ------------------------------------------------------------------
    // event pulses (one clock wide, one clock after the event edge)
    // ------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ev_done    <= 1'b0;
            ev_pres    <= 1'b0;
            ev_short   <= 1'b0;
            ev_tmo     <= 1'b0;
            ev_abort   <= 1'b0;
            ev_rej     <= 1'b0;
            ev_rxovf   <= 1'b0;
            ev_txstall <= 1'b0;
        end else begin
            ev_done    <= finish;
            ev_pres    <= pres_hit;
            ev_short   <= short_hit;
            ev_tmo     <= timeout;
            ev_abort   <= abort & busy;
            ev_rej     <= reject;
            ev_rxovf   <= rx_push & rx_full;
            ev_txstall <= acc_stall | (~abort & slot_end & nx_stall);
        end
    end

endmodule


// =============================================================================
//  ow_regs : APB register block
// -----------------------------------------------------------------------------
//  Word offsets (PADDR[7:2]); PADDR[31:8] and PADDR[1:0] are not decoded.
//    0x00 CMD      command write, reads the last accepted command
//    0x04 STATUS   live status
//    0x08 CFG      configuration nibble, complement-protected
//    0x0C IFLAG    interrupt flags, write 1 to clear
//    0x10 IEN      interrupt enables
//    0x14 DIVSTD   tick divisor at standard speed
//    0x18 DIVOD    tick divisor at overdrive speed
//    0x1C FILT     glitch filter length
//    0x20 TMO      stuck-low timeout in ticks
//    0x24 BLEN     block transfer byte count
//    0x28 FCTRL    FIFO thresholds and flush
//    0x2C TXDATA   push into the TX FIFO
//    0x30 RXDATA   pop from the RX FIFO
//    0x34 RSR      receive shift register
//    0x38 CRC      CRC accumulator, any write clears it
//    0x3C ID       identification constant
//
//  A write happens on the clock edge that ends the access phase.  Read data
//  is combinational from the address.
// =============================================================================
module ow_regs (
    input  wire        clk,
    input  wire        rst_n,
    // APB
    input  wire        psel,
    input  wire        penable,
    input  wire        pwrite,
    input  wire [5:0]  paddr,        // PADDR[7:2]
    input  wire [15:0] pwdata,       // PWDATA[15:0]
    output wire [31:0] prdata,
    output reg         irq,
    // command write
    output wire        cmd_wr,
    output wire [3:0]  cmd_op,
    output wire [7:0]  cmd_arg,
    // configuration
    output wire        cfg_od,
    output wire        cfg_apu,
    output wire        cfg_spu,
    output wire        cfg_fow,
    output wire        spu_kill,
    output reg  [7:0]  div_std,
    output reg  [7:0]  div_od,
    output reg  [3:0]  filt_len,
    output reg  [7:0]  tmo,
    output reg  [4:0]  blen,
    output wire        crc_clr,
    // TX FIFO
    output wire        tx_push,
    output wire [7:0]  tx_din,
    output wire        tx_flush,
    input  wire        tx_full,
    input  wire [2:0]  tx_level,
    // RX FIFO
    output wire        rx_pop,
    output wire        rx_flush,
    input  wire        rx_empty,
    input  wire [7:0]  rx_head,
    input  wire [2:0]  rx_level,
    // status
    input  wire        busy,
    input  wire        waiting,
    input  wire        stall,
    input  wire        spu_on,
    input  wire        line_f,
    input  wire        pres,
    input  wire        shrt,
    input  wire        sbr,
    input  wire        tsb,
    input  wire        dir,
    input  wire [2:0]  bitn,
    input  wire [7:0]  rsr,
    input  wire [7:0]  crc,
    input  wire [3:0]  op_q,
    input  wire [7:0]  arg_q,
    // strobes and events from the sequencer
    input  wire        spu_end,
    input  wire        blk_byte_end,
    input  wire        ev_done,
    input  wire        ev_pres,
    input  wire        ev_short,
    input  wire        ev_tmo,
    input  wire        ev_abort,
    input  wire        ev_rej,
    input  wire        ev_rxovf,
    input  wire        ev_txstall
);

    // ------------------------------------------------------------------
    // word addresses
    // ------------------------------------------------------------------
    localparam [5:0] A_CMD    = 6'h00;
    localparam [5:0] A_STATUS = 6'h01;
    localparam [5:0] A_CFG    = 6'h02;
    localparam [5:0] A_IFLAG  = 6'h03;
    localparam [5:0] A_IEN    = 6'h04;
    localparam [5:0] A_DIVSTD = 6'h05;
    localparam [5:0] A_DIVOD  = 6'h06;
    localparam [5:0] A_FILT   = 6'h07;
    localparam [5:0] A_TMO    = 6'h08;
    localparam [5:0] A_BLEN   = 6'h09;
    localparam [5:0] A_FCTRL  = 6'h0A;
    localparam [5:0] A_TXDATA = 6'h0B;
    localparam [5:0] A_RXDATA = 6'h0C;
    localparam [5:0] A_RSR    = 6'h0D;
    localparam [5:0] A_CRC    = 6'h0E;
    localparam [5:0] A_ID     = 6'h0F;

    localparam [31:0] ID_VALUE = 32'h4F57_4D31;

    // ------------------------------------------------------------------
    // access strobes
    // ------------------------------------------------------------------
    wire wr_en = psel & penable & pwrite;
    wire rd_en = psel & penable & ~pwrite;

    wire wr_cmd    = wr_en & (paddr == A_CMD);
    wire wr_cfg    = wr_en & (paddr == A_CFG);
    wire wr_iflag  = wr_en & (paddr == A_IFLAG);
    wire wr_ien    = wr_en & (paddr == A_IEN);
    wire wr_divstd = wr_en & (paddr == A_DIVSTD);
    wire wr_divod  = wr_en & (paddr == A_DIVOD);
    wire wr_filt   = wr_en & (paddr == A_FILT);
    wire wr_tmo    = wr_en & (paddr == A_TMO);
    wire wr_blen   = wr_en & (paddr == A_BLEN);
    wire wr_fctrl  = wr_en & (paddr == A_FCTRL);
    wire wr_txdata = wr_en & (paddr == A_TXDATA);
    wire wr_crc    = wr_en & (paddr == A_CRC);
    wire rd_rxdata = rd_en & (paddr == A_RXDATA);

    // ------------------------------------------------------------------
    // command register: decoded by the sequencer
    // ------------------------------------------------------------------
    assign cmd_wr  = wr_cmd;
    assign cmd_op  = pwdata[3:0];
    assign cmd_arg = pwdata[15:8];

    // ------------------------------------------------------------------
    // configuration nibble: {FOW, SPU, APU, OD}
    //   accepted only while no command is running and only when the
    //   upper nibble of the written byte is the complement of the lower
    // ------------------------------------------------------------------
    reg  [3:0] cfg;

    wire cfg_chk = (pwdata[7:4] == ~pwdata[3:0]);
    wire cfg_ok  = wr_cfg & cfg_chk & ~busy;
    wire cfg_bad = wr_cfg & ~(cfg_chk & ~busy);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cfg <= 4'h0;
        end else if (cfg_ok) begin
            cfg <= pwdata[3:0];
        end else if (spu_end) begin
            cfg[2] <= 1'b0;
        end
    end

    assign cfg_od   = cfg[0];
    assign cfg_apu  = cfg[1];
    assign cfg_spu  = cfg[2];
    assign cfg_fow  = cfg[3];
    assign spu_kill = cfg_ok & ~pwdata[2];

    // ------------------------------------------------------------------
    // plain read / write registers
    // ------------------------------------------------------------------
    reg [12:0] ien;
    reg [2:0]  txth;
    reg [2:0]  rxth;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ien      <= 13'd0;
            div_std  <= 8'd3;
            div_od   <= 8'd0;
            filt_len <= 4'd0;
            tmo      <= 8'hFF;
            txth     <= 3'd0;
            rxth     <= 3'd0;
        end else begin
            if (wr_ien) begin
                ien <= pwdata[12:0];
            end
            if (wr_divstd) begin
                div_std <= pwdata[7:0];
            end
            if (wr_divod) begin
                div_od <= pwdata[7:0];
            end
            if (wr_filt) begin
                filt_len <= pwdata[3:0];
            end
            if (wr_tmo) begin
                tmo <= pwdata[7:0];
            end
            if (wr_fctrl) begin
                txth <= pwdata[2:0];
                rxth <= pwdata[6:4];
            end
        end
    end

    // ------------------------------------------------------------------
    // block byte count: counts down at the end of every block byte,
    // a write on the same edge wins
    // ------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            blen <= 5'd0;
        end else if (wr_blen) begin
            blen <= pwdata[4:0];
        end else if (blk_byte_end & (blen != 5'd0)) begin
            blen <= blen - 5'd1;
        end
    end

    // ------------------------------------------------------------------
    // FIFO access
    // ------------------------------------------------------------------
    assign tx_push  = wr_txdata;
    assign tx_din   = pwdata[7:0];
    assign tx_flush = wr_fctrl & pwdata[8];
    assign rx_flush = wr_fctrl & pwdata[9];
    assign rx_pop   = rd_rxdata;
    assign crc_clr  = wr_crc;

    // ------------------------------------------------------------------
    // interrupt flags: set wins over write-1-to-clear
    // ------------------------------------------------------------------
    reg  [12:0] iflag;

    wire        txlow = (tx_level < txth);
    wire        rxrdy = (rx_level > rxth);

    wire [12:0] flag_set = {
        ev_txstall,              // 12 TXSTL
        rxrdy,                   // 11 RXRDY
        txlow,                   // 10 TXLOW
        rd_rxdata & rx_empty,    //  9 RXUNF
        ev_rxovf,                //  8 RXOVF
        wr_txdata & tx_full,     //  7 TXOVF
        cfg_bad,                 //  6 CFGREJ
        ev_rej,                  //  5 CMDREJ
        ev_abort,                //  4 ABORTED
        ev_tmo,                  //  3 TIMEOUT
        ev_short,                //  2 SHORT
        ev_pres,                 //  1 PRESENCE
        ev_done                  //  0 DONE
    };

    wire [12:0] flag_clr = wr_iflag ? pwdata[12:0] : 13'd0;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            iflag <= 13'd0;
        end else begin
            iflag <= (iflag & ~flag_clr) | flag_set;
        end
    end

    // interrupt request, registered
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            irq <= 1'b0;
        end else begin
            irq <= |(iflag & ien);
        end
    end

    // ------------------------------------------------------------------
    // read data
    // ------------------------------------------------------------------
    wire [31:0] status_w = {
        9'd0,
        bitn,                    // 22:20 BITN
        1'b0,
        rx_level,                // 18:16 RXLVL
        1'b0,
        tx_level,                // 14:12 TXLVL
        2'b00,
        dir,                     //  9 DIR
        tsb,                     //  8 TSB
        sbr,                     //  7 SBR
        shrt,                    //  6 SHORT
        pres,                    //  5 PRES
        line_f,                  //  4 LINE
        spu_on,                  //  3 SPUON
        stall,                   //  2 STALL
        waiting,                 //  1 RCV
        busy                     //  0 BUSY
    };

    reg [31:0] rdata;

    always @(*) begin
        case (paddr)
            A_CMD:    rdata = {16'd0, arg_q, 4'd0, op_q};
            A_STATUS: rdata = status_w;
            A_CFG:    rdata = {28'd0, cfg};
            A_IFLAG:  rdata = {19'd0, iflag};
            A_IEN:    rdata = {19'd0, ien};
            A_DIVSTD: rdata = {24'd0, div_std};
            A_DIVOD:  rdata = {24'd0, div_od};
            A_FILT:   rdata = {28'd0, filt_len};
            A_TMO:    rdata = {24'd0, tmo};
            A_BLEN:   rdata = {27'd0, blen};
            A_FCTRL:  rdata = {25'd0, rxth, 1'b0, txth};
            A_TXDATA: rdata = 32'd0;
            A_RXDATA: rdata = {24'd0, (rx_empty ? 8'h00 : rx_head)};
            A_RSR:    rdata = {24'd0, rsr};
            A_CRC:    rdata = {24'd0, crc};
            A_ID:     rdata = ID_VALUE;
            default:  rdata = 32'd0;
        endcase
    end

    assign prdata = rdata;

endmodule


// =============================================================================
//  gen_onewire : top level
// -----------------------------------------------------------------------------
//  Pins
//    ow_o / ow_oe   pad output and output enable.  Pulldown: ow_oe = 1 and
//                   ow_o = 0.  Active pullup: ow_oe = 1 and ow_o = 1.
//                   Released: ow_oe = 0 (ow_o = 1).
//    ow_i           level driven by the other devices on the wire.
//    spu_o          strong pullup is on.
// =============================================================================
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

    // ------------------------------------------------------------------
    // register block <-> sequencer
    // ------------------------------------------------------------------
    wire        cmd_wr;
    wire [3:0]  cmd_op;
    wire [7:0]  cmd_arg;
    wire        cfg_od;
    wire        cfg_apu;
    wire        cfg_spu;
    wire        cfg_fow;
    wire        spu_kill;
    wire [7:0]  div_std;
    wire [7:0]  div_od;
    wire [3:0]  filt_len;
    wire [7:0]  tmo;
    wire [4:0]  blen;
    wire        crc_clr;

    wire        busy;
    wire        stall;
    wire        waiting;
    wire        spu_on;
    wire        sbr;
    wire        tsb;
    wire        dir;
    wire        pres;
    wire        shrt;
    wire [7:0]  rsr;
    wire [7:0]  crc;
    wire [3:0]  op_q;
    wire [7:0]  arg_q;
    wire [2:0]  bitn;

    wire        spu_end;
    wire        blk_byte_end;
    wire        ev_done;
    wire        ev_pres;
    wire        ev_short;
    wire        ev_tmo;
    wire        ev_abort;
    wire        ev_rej;
    wire        ev_rxovf;
    wire        ev_txstall;

    // ------------------------------------------------------------------
    // FIFOs
    // ------------------------------------------------------------------
    wire        tx_push;
    wire [7:0]  tx_din;
    wire        tx_flush;
    wire        tx_pop;
    wire [7:0]  tx_head;
    wire [2:0]  tx_level;
    wire        tx_empty;
    wire        tx_full;

    wire        rx_push;
    wire [7:0]  rx_data;
    wire        rx_flush;
    wire        rx_pop;
    wire [7:0]  rx_head;
    wire [2:0]  rx_level;
    wire        rx_empty;
    wire        rx_full;

    // ------------------------------------------------------------------
    // sequencer <-> slot engine
    // ------------------------------------------------------------------
    wire        go;
    wire [1:0]  go_kind;
    wire        abort;
    wire        sample_stb;
    wire        slot_end;
    wire        short_stb;
    wire        pres_stb;
    wire        rst_end;
    wire        tmo_stb;
    wire        slot_pd;
    wire        slot_apu;

    // ------------------------------------------------------------------
    // wire
    // ------------------------------------------------------------------
    wire        line_f;

    // The pulldown is on during the low phase of a slot or reset.  With
    // CFG.FOW set it is also on whenever no command is running and the
    // strong pullup is off.
    wire        pd_pin = slot_pd | (cfg_fow & ~busy & ~spu_on);

    assign ow_o   = ~pd_pin;
    assign ow_oe  = pd_pin | slot_apu;
    assign spu_o  = spu_on;
    assign PREADY = 1'b1;

    // ------------------------------------------------------------------
    // input path
    // ------------------------------------------------------------------
    ow_input u_input (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .ow_i     (ow_i),
        .pd       (pd_pin),
        .filt_len (filt_len),
        .line_f   (line_f)
    );

    // ------------------------------------------------------------------
    // slot engine
    // ------------------------------------------------------------------
    ow_slot u_slot (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .go         (go),
        .go_kind    (go_kind),
        .abort      (abort),
        .od         (cfg_od),
        .div_std    (div_std),
        .div_od     (div_od),
        .tmo        (tmo),
        .apu_en     (cfg_apu),
        .line_f     (line_f),
        .sample_stb (sample_stb),
        .slot_end   (slot_end),
        .short_stb  (short_stb),
        .pres_stb   (pres_stb),
        .rst_end    (rst_end),
        .tmo_stb    (tmo_stb),
        .waiting    (waiting),
        .pd         (slot_pd),
        .apu        (slot_apu)
    );

    // ------------------------------------------------------------------
    // command sequencer
    // ------------------------------------------------------------------
    ow_cmd u_cmd (
        .clk          (PCLK),
        .rst_n        (PRESETn),
        .cmd_wr       (cmd_wr),
        .cmd_op       (cmd_op),
        .cmd_arg      (cmd_arg),
        .cfg_spu      (cfg_spu),
        .spu_kill     (spu_kill),
        .blen         (blen),
        .crc_clr      (crc_clr),
        .tx_empty     (tx_empty),
        .tx_head      (tx_head),
        .tx_pop       (tx_pop),
        .rx_full      (rx_full),
        .rx_push      (rx_push),
        .rx_data      (rx_data),
        .go           (go),
        .go_kind      (go_kind),
        .abort        (abort),
        .sample_stb   (sample_stb),
        .slot_end     (slot_end),
        .short_stb    (short_stb),
        .pres_stb     (pres_stb),
        .rst_end      (rst_end),
        .tmo_stb      (tmo_stb),
        .line_f       (line_f),
        .busy         (busy),
        .stall        (stall),
        .spu_on       (spu_on),
        .sbr          (sbr),
        .tsb          (tsb),
        .dir          (dir),
        .pres         (pres),
        .shrt         (shrt),
        .rsr          (rsr),
        .crc          (crc),
        .op_q         (op_q),
        .arg_q        (arg_q),
        .bitn         (bitn),
        .spu_end      (spu_end),
        .blk_byte_end (blk_byte_end),
        .ev_done      (ev_done),
        .ev_pres      (ev_pres),
        .ev_short     (ev_short),
        .ev_tmo       (ev_tmo),
        .ev_abort     (ev_abort),
        .ev_rej       (ev_rej),
        .ev_rxovf     (ev_rxovf),
        .ev_txstall   (ev_txstall)
    );

    // ------------------------------------------------------------------
    // TX FIFO: written by software, read by the sequencer
    // ------------------------------------------------------------------
    ow_fifo u_txfifo (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .flush (tx_flush),
        .push  (tx_push),
        .din   (tx_din),
        .pop   (tx_pop),
        .head  (tx_head),
        .level (tx_level),
        .empty (tx_empty),
        .full  (tx_full)
    );

    // ------------------------------------------------------------------
    // RX FIFO: written by the sequencer, read by software
    // ------------------------------------------------------------------
    ow_fifo u_rxfifo (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .flush (rx_flush),
        .push  (rx_push),
        .din   (rx_data),
        .pop   (rx_pop),
        .head  (rx_head),
        .level (rx_level),
        .empty (rx_empty),
        .full  (rx_full)
    );

    // ------------------------------------------------------------------
    // APB register block
    // ------------------------------------------------------------------
    ow_regs u_regs (
        .clk          (PCLK),
        .rst_n        (PRESETn),
        .psel         (PSEL),
        .penable      (PENABLE),
        .pwrite       (PWRITE),
        .paddr        (PADDR[7:2]),
        .pwdata       (PWDATA[15:0]),
        .prdata       (PRDATA),
        .irq          (IRQ),
        .cmd_wr       (cmd_wr),
        .cmd_op       (cmd_op),
        .cmd_arg      (cmd_arg),
        .cfg_od       (cfg_od),
        .cfg_apu      (cfg_apu),
        .cfg_spu      (cfg_spu),
        .cfg_fow      (cfg_fow),
        .spu_kill     (spu_kill),
        .div_std      (div_std),
        .div_od       (div_od),
        .filt_len     (filt_len),
        .tmo          (tmo),
        .blen         (blen),
        .crc_clr      (crc_clr),
        .tx_push      (tx_push),
        .tx_din       (tx_din),
        .tx_flush     (tx_flush),
        .tx_full      (tx_full),
        .tx_level     (tx_level),
        .rx_pop       (rx_pop),
        .rx_flush     (rx_flush),
        .rx_empty     (rx_empty),
        .rx_head      (rx_head),
        .rx_level     (rx_level),
        .busy         (busy),
        .waiting      (waiting),
        .stall        (stall),
        .spu_on       (spu_on),
        .line_f       (line_f),
        .pres         (pres),
        .shrt         (shrt),
        .sbr          (sbr),
        .tsb          (tsb),
        .dir          (dir),
        .bitn         (bitn),
        .rsr          (rsr),
        .crc          (crc),
        .op_q         (op_q),
        .arg_q        (arg_q),
        .spu_end      (spu_end),
        .blk_byte_end (blk_byte_end),
        .ev_done      (ev_done),
        .ev_pres      (ev_pres),
        .ev_short     (ev_short),
        .ev_tmo       (ev_tmo),
        .ev_abort     (ev_abort),
        .ev_rej       (ev_rej),
        .ev_rxovf     (ev_rxovf),
        .ev_txstall   (ev_txstall)
    );

endmodule
