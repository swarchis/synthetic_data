// ============================================================================
// gen_r4_opus.v
// Dual-channel classical CAN 2.0B controller with an APB3 slave interface.
//
// Modules:
//   gen_can     top level: APB decode, shared wired-AND bus model, bus
//               synchronizer, global registers, interrupt output
//   can_sync2   two-flop synchronizer (reset value 1 = recessive)
//   can_btl     bit timing logic: prescaler, segments, hard and re-sync
//   can_rxfifo  4-entry receive FIFO
//   can_chan    one CAN channel: registers, frame logic, error handling
//
// Verilog-2005, single clock PCLK, asynchronous active-low reset PRESETn.
// ============================================================================

// ----------------------------------------------------------------------------
// Two-flop synchronizer. Both flops reset to 1 (recessive).
// ----------------------------------------------------------------------------
module can_sync2 (
    input  wire clk,
    input  wire rst_n,
    input  wire d,
    output wire q
);
    reg s1;
    reg s2;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            s1 <= 1'b1;
            s2 <= 1'b1;
        end else begin
            s1 <= d;
            s2 <= s1;
        end
    end

    assign q = s2;
endmodule

// ----------------------------------------------------------------------------
// Bit timing logic.
//
// A time quantum is BRP+1 clock cycles. The prescaler counter pc runs from 0
// to brp; the cycle with pc == brp is the last cycle of a quantum ("tick").
// All bit timing decisions are made on the rising edge that ends a tick cycle,
// using the bus view (rxv) of that cycle as the quantum's value.
//
// A bit is SYNC (1 quantum), TSEG1 (tseg1 = PROP_SEG + PHASE_SEG1 quanta) and
// TSEG2 (ps2 quanta). The sample point is the end of the last TSEG1 quantum.
//
//   sp : asserted in the tick cycle whose ending edge is a sample point
//   bs : asserted in the tick cycle whose ending edge starts a new bit
//        (the transmit output takes the new bit's value at that edge)
// ----------------------------------------------------------------------------
module can_btl (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       run,       // channel active (not in reset mode)
    input  wire [5:0] brp,
    input  wire [4:0] tseg1,     // PROP_SEG + PHASE_SEG1, 2..16
    input  wire [3:0] ps2,       // PHASE_SEG2, 2..8
    input  wire [2:0] sjw,       // 1..4
    input  wire       rxv,       // bus view
    input  wire       hard_en,   // hard synchronization enabled
    input  wire       tx_dom,    // channel is sending a dominant bit
    output wire       sp,
    output wire       bs
);
    localparam [1:0] SG_SYNC = 2'd0;
    localparam [1:0] SG_T1   = 2'd1;
    localparam [1:0] SG_T2   = 2'd2;

    reg [5:0] pc;        // prescaler counter
    reg [1:0] seg;       // current segment
    reg [4:0] k;         // quantum index inside TSEG1 / TSEG2 (1-based)
    reg [4:0] t1len;     // current TSEG1 length (may be lengthened)
    reg [3:0] t2len;     // current TSEG2 length (may be shortened)
    reg       prev_q;    // value of the previous quantum
    reg       last_sp;   // value taken at the last sample point
    reg       synced;    // a synchronization happened since the last sample point

    wire tick   = run & (pc == brp);
    wire in_t1  = (seg == SG_T1);
    wire in_t2  = (seg == SG_T2);

    // a recessive-to-dominant edge that may be used for synchronization
    wire edge_c = prev_q & ~rxv & last_sp & ~synced;

    // magnitude of a negative phase error (edge in TSEG2 quantum k)
    wire [3:0] eneg    = ps2 - k[3:0] + 4'd1;
    wire [3:0] t2short = ps2 - {1'b0, sjw};

    wire do_hard = tick & edge_c & hard_en;
    wire do_res  = tick & edge_c & ~hard_en & ~(tx_dom & in_t1);

    wire pos_small = ({2'b00, sjw} >= k);          // positive error <= SJW
    wire neg_small = ({1'b0, sjw} >= eneg);         // |negative error| <= SJW

    assign sp = tick & in_t1 & (k >= t1len) & ~do_hard & ~do_res;

    assign bs = tick & in_t2 & ( do_hard
                               | (do_res & (neg_small | (k[3:0] == t2short)))
                               | (~do_hard & ~do_res & (k[3:0] >= t2len)) );

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pc      <= 6'd0;
            seg     <= SG_SYNC;
            k       <= 5'd0;
            t1len   <= 5'd2;
            t2len   <= 4'd2;
            prev_q  <= 1'b1;
            last_sp <= 1'b1;
            synced  <= 1'b0;
        end else if (!run) begin
            pc      <= 6'd0;
            seg     <= SG_SYNC;
            k       <= 5'd0;
            t1len   <= tseg1;
            t2len   <= ps2;
            prev_q  <= 1'b1;
            last_sp <= 1'b1;
            synced  <= 1'b0;
        end else begin
            pc <= tick ? 6'd0 : (pc + 6'd1);
            if (tick) begin
                prev_q <= rxv;
                if (do_hard | do_res)
                    synced <= 1'b1;
                else if (sp)
                    synced <= 1'b0;
                if (sp)
                    last_sp <= rxv;
                case (seg)
                    SG_SYNC: begin
                        // phase error 0: no adjustment
                        seg <= SG_T1;
                        k   <= 5'd1;
                    end
                    SG_T1: begin
                        if (do_hard | (do_res & pos_small)) begin
                            // restart the current bit: the quantum just
                            // ended becomes its SYNC_SEG
                            k     <= 5'd1;
                            t1len <= tseg1;
                        end else if (do_res) begin
                            // lengthen PHASE_SEG1 by SJW
                            t1len <= tseg1 + {2'b00, sjw};
                            k     <= k + 5'd1;
                        end else if (k >= t1len) begin
                            // sample point
                            seg <= SG_T2;
                            k   <= 5'd1;
                        end else begin
                            k <= k + 5'd1;
                        end
                    end
                    default: begin
                        if (bs) begin
                            if (do_hard | (do_res & neg_small)) begin
                                // the quantum just ended is the SYNC_SEG of
                                // the new bit
                                seg <= SG_T1;
                                k   <= 5'd1;
                            end else begin
                                seg <= SG_SYNC;
                                k   <= 5'd0;
                            end
                            t1len <= tseg1;
                            t2len <= ps2;
                        end else if (do_res) begin
                            // shorten PHASE_SEG2 by SJW
                            t2len <= t2short;
                            k     <= k + 5'd1;
                        end else begin
                            k <= k + 5'd1;
                        end
                    end
                endcase
            end
        end
    end
endmodule

// ----------------------------------------------------------------------------
// Receive FIFO: 4 entries of 100 bits
//   [99:68] identifier word, [67:64] DLC, [63:0] data (byte 0 in [7:0])
// A pop of an empty FIFO does nothing. A push into a full FIFO is accepted
// only if a pop happens in the same cycle. dout is 0 while the FIFO is empty.
// ----------------------------------------------------------------------------
module can_rxfifo (
    input  wire         clk,
    input  wire         rst_n,
    input  wire         push,
    input  wire         pop,
    input  wire [99:0]  din,
    output wire [99:0]  dout,
    output wire [2:0]   count,
    output wire         push_ok,
    output wire         pop_ok
);
    reg [99:0] m0;
    reg [99:0] m1;
    reg [99:0] m2;
    reg [99:0] m3;
    reg [1:0]  rp;
    reg [1:0]  wp;
    reg [2:0]  cnt;
    reg [99:0] head;

    assign pop_ok  = pop & (cnt != 3'd0);
    assign push_ok = push & ((cnt != 3'd4) | pop_ok);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            m0  <= 100'd0;
            m1  <= 100'd0;
            m2  <= 100'd0;
            m3  <= 100'd0;
            rp  <= 2'd0;
            wp  <= 2'd0;
            cnt <= 3'd0;
        end else begin
            if (push_ok) begin
                case (wp)
                    2'd0:    m0 <= din;
                    2'd1:    m1 <= din;
                    2'd2:    m2 <= din;
                    default: m3 <= din;
                endcase
                wp <= wp + 2'd1;
            end
            if (pop_ok)
                rp <= rp + 2'd1;
            if (push_ok & ~pop_ok)
                cnt <= cnt + 3'd1;
            else if (pop_ok & ~push_ok)
                cnt <= cnt - 3'd1;
        end
    end

    always @* begin
        case (rp)
            2'd0:    head = m0;
            2'd1:    head = m1;
            2'd2:    head = m2;
            default: head = m3;
        endcase
    end

    assign dout  = (cnt == 3'd0) ? 100'd0 : head;
    assign count = cnt;
endmodule

// ----------------------------------------------------------------------------
// One CAN channel.
// ----------------------------------------------------------------------------
module can_chan (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        wr,          // APB write strobe for this channel
    input  wire [5:0]  waddr,       // word offset of the write
    input  wire [31:0] wdata,
    input  wire [5:0]  raddr,       // word offset of the read
    output reg  [31:0] prdata_o,
    input  wire        bus_view,    // synchronized shared bus level
    output wire        tx_o,        // channel pin (1 = recessive)
    output wire        irq
);
    // ------------------------------------------------------------------
    // frame states
    // ------------------------------------------------------------------
    localparam [4:0] S_OFF  = 5'd0;   // reset mode
    localparam [4:0] S_INTEG= 5'd1;   // bus integration (11 recessive bits)
    localparam [4:0] S_IDLE = 5'd2;   // bus idle
    localparam [4:0] S_SUSP = 5'd3;   // suspend transmission
    localparam [4:0] S_SOF  = 5'd4;   // start of frame sent by this channel
    localparam [4:0] S_IDA  = 5'd5;   // base identifier (11 bits)
    localparam [4:0] S_B12  = 5'd6;   // RTR (standard) or SRR (extended)
    localparam [4:0] S_IDE  = 5'd7;   // IDE
    localparam [4:0] S_IDB  = 5'd8;   // identifier extension (18 bits)
    localparam [4:0] S_RTRE = 5'd9;   // RTR of an extended frame
    localparam [4:0] S_R1   = 5'd10;  // r1 (extended)
    localparam [4:0] S_R0   = 5'd11;  // r0
    localparam [4:0] S_DLC  = 5'd12;  // DLC (4 bits)
    localparam [4:0] S_DATA = 5'd13;  // data field
    localparam [4:0] S_CRC  = 5'd14;  // CRC sequence (15 bits)
    localparam [4:0] S_CRCD = 5'd15;  // CRC delimiter
    localparam [4:0] S_ACK  = 5'd16;  // ACK slot
    localparam [4:0] S_ACKD = 5'd17;  // ACK delimiter
    localparam [4:0] S_EOF  = 5'd18;  // end of frame (7 bits)
    localparam [4:0] S_INT  = 5'd19;  // intermission (3 bits)
    localparam [4:0] S_EFLG = 5'd20;  // error flag
    localparam [4:0] S_EWT  = 5'd21;  // waiting for recessive after error flag
    localparam [4:0] S_EDL  = 5'd22;  // error delimiter
    localparam [4:0] S_OFLG = 5'd23;  // overload flag
    localparam [4:0] S_OWT  = 5'd24;  // waiting for recessive after overload flag
    localparam [4:0] S_ODL  = 5'd25;  // overload delimiter
    localparam [4:0] S_BOFF = 5'd26;  // bus off

    localparam [2:0] E_BIT   = 3'd1;
    localparam [2:0] E_STUFF = 3'd2;
    localparam [2:0] E_FORM  = 3'd3;
    localparam [2:0] E_ACK   = 3'd4;
    localparam [2:0] E_CRC   = 3'd5;

    // ------------------------------------------------------------------
    // register write strobes
    // ------------------------------------------------------------------
    wire wr_mode  = wr & (waddr == 6'd0);
    wire wr_cmd   = wr & (waddr == 6'd1);
    wire wr_btr   = wr & (waddr == 6'd3);
    wire wr_err   = wr & (waddr == 6'd4);
    wire wr_irqst = wr & (waddr == 6'd8);
    wire wr_irqen = wr & (waddr == 6'd9);
    wire wr_acode = wr & (waddr == 6'd10);
    wire wr_amask = wr & (waddr == 6'd11);
    wire wr_txid  = wr & (waddr == 6'd12);
    wire wr_txdlc = wr & (waddr == 6'd13);
    wire wr_txd0  = wr & (waddr == 6'd14);
    wire wr_txd1  = wr & (waddr == 6'd15);

    // ------------------------------------------------------------------
    // MODE
    // ------------------------------------------------------------------
    reg mode_reset;
    reg mode_listen;
    reg mode_lb;

    wire enter_reset = wr_mode &  wdata[0] & ~mode_reset;
    wire leave_reset = wr_mode & ~wdata[0] &  mode_reset;
    // the bus logic acts only at edges where the channel is out of reset
    // mode and is not entering it
    wire run = ~mode_reset & ~enter_reset;
    // listen-only is effective only without loopback
    wire lom = mode_listen & ~mode_lb;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            mode_reset  <= 1'b1;
            mode_listen <= 1'b0;
            mode_lb     <= 1'b0;
        end else if (wr_mode) begin
            mode_reset <= wdata[0];
            if (mode_reset) begin
                mode_listen <= wdata[1];
                mode_lb     <= wdata[2];
            end
        end
    end

    // ------------------------------------------------------------------
    // BTR (writable in reset mode only)
    // ------------------------------------------------------------------
    reg [5:0] brp;
    reg [2:0] f_prop;
    reg [2:0] f_ps1;
    reg [2:0] f_ps2;
    reg [1:0] f_sjw;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            brp    <= 6'd1;
            f_prop <= 3'd2;
            f_ps1  <= 3'd1;
            f_ps2  <= 3'd2;
            f_sjw  <= 2'd0;
        end else if (wr_btr & mode_reset) begin
            brp    <= wdata[5:0];
            f_prop <= wdata[8:6];
            f_ps1  <= wdata[11:9];
            f_ps2  <= wdata[14:12];
            f_sjw  <= wdata[17:16];
        end
    end

    wire [4:0] tseg1 = {2'b00, f_prop} + {2'b00, f_ps1} + 5'd2;
    wire [3:0] ps2e  = (f_ps2 == 3'd0) ? 4'd2 : ({1'b0, f_ps2} + 4'd1);
    wire [2:0] sjwe  = {1'b0, f_sjw} + 3'd1;

    // ------------------------------------------------------------------
    // acceptance filter, interrupt enable (writable any time)
    // ------------------------------------------------------------------
    reg [31:0] acode;
    reg [31:0] amask;
    reg [9:0]  irq_en;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            acode  <= 32'd0;
            amask  <= 32'd0;
            irq_en <= 10'd0;
        end else begin
            if (wr_acode) acode  <= wdata;
            if (wr_amask) amask  <= wdata;
            if (wr_irqen) irq_en <= wdata[9:0];
        end
    end

    // ------------------------------------------------------------------
    // transmit buffer (writes ignored while a request is pending)
    // ------------------------------------------------------------------
    reg [30:0] txid;
    reg [3:0]  txdlc;
    reg [31:0] txd0;
    reg [31:0] txd1;
    reg        txreq;
    reg        abort_pend;
    reg        txbusy;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            txid  <= 31'd0;
            txdlc <= 4'd0;
            txd0  <= 32'd0;
            txd1  <= 32'd0;
        end else if (~txreq) begin
            if (wr_txid)  txid  <= wdata[30:0];
            if (wr_txdlc) txdlc <= wdata[3:0];
            if (wr_txd0)  txd0  <= wdata;
            if (wr_txd1)  txd1  <= wdata;
        end
    end

    wire [63:0] txdata = {txd1, txd0};
    wire        tx_ide = txid[30];
    wire        tx_rtr = txid[29];

    // ------------------------------------------------------------------
    // error counters and derived error state
    // ------------------------------------------------------------------
    reg [8:0] tec;
    reg [7:0] rec;

    wire bo      = tec[8];                               // TEC >= 256
    wire passive = ~tec[8] & (tec[7] | rec[7]);          // error passive
    wire ew      = (tec >= 9'd96) | (rec >= 8'd96);      // error warning
    wire [8:0] tec_p8 = tec + 9'd8;

    // ------------------------------------------------------------------
    // bus view and transmit output
    // ------------------------------------------------------------------
    reg  tx_int;          // the bit this channel is sending (1 = recessive)
    wire lb_view;

    can_sync2 u_lbsync (
        .clk   (clk),
        .rst_n (rst_n),
        .d     (tx_int),
        .q     (lb_view)
    );

    wire b = mode_lb ? lb_view : bus_view;
    assign tx_o = mode_lb ? 1'b1 : tx_int;

    // ------------------------------------------------------------------
    // frame logic registers
    // ------------------------------------------------------------------
    reg [4:0]  state;
    reg [6:0]  bcnt;
    reg        role_tx;      // channel is the transmitter
    reg        flag_pass;    // current error flag is passive
    reg        ackp;         // deferred ACK-error TEC increment (passive)
    reg [2:0]  dcnt;         // dominant bits after a flag, modulo 8
    reg        fwait;        // first bit after an error flag
    reg [2:0]  eqrun;        // equal-bit run inside a passive error flag
    reg        eqval;
    reg        stuff_en;
    reg [2:0]  srun;
    reg        slast;
    reg [14:0] crc;
    reg        crc_err;
    reg [10:0] rid_a;
    reg        rb12;
    reg        ride;
    reg [17:0] rid_b;
    reg        rrtr;
    reg [3:0]  rdlc;
    reg [63:0] rxd;
    reg [3:0]  nbytes;
    reg        in_arb;
    reg [3:0]  run11;
    reg [6:0]  boffcnt;

    wire sp;
    wire bs;

    // hard synchronization is enabled in bus integration, bus idle, suspend
    // transmission, bus off, the 3rd intermission bit, and while a decided
    // start of frame has not yet been put on the pin
    wire hard_en = (state == S_INTEG) | (state == S_IDLE) | (state == S_SUSP) |
                   (state == S_BOFF) | ((state == S_INT) & (bcnt == 7'd2)) |
                   ((state == S_SOF) & tx_int);

    can_btl u_btl (
        .clk     (clk),
        .rst_n   (rst_n),
        .run     (run),
        .brp     (brp),
        .tseg1   (tseg1),
        .ps2     (ps2e),
        .sjw     (sjwe),
        .rxv     (b),
        .hard_en (hard_en),
        .tx_dom  (~tx_int),
        .sp      (sp),
        .bs      (bs)
    );

    // ------------------------------------------------------------------
    // helper values for the frame logic
    // ------------------------------------------------------------------
    wire is_stuff = stuff_en & (srun == 3'd5);
    wire start_ok = txreq & ~abort_pend;
    wire frtr     = ride ? rrtr : rb12;

    // DLC including the bit being sampled (used at the 4th DLC bit)
    wire [3:0] dlc_full = {rdlc[2:0], b};
    wire [3:0] nb_last  = frtr ? 4'd0 : (dlc_full[3] ? 4'd8 : dlc_full);
    wire [3:0] nbm1     = nbytes - 4'd1;
    wire [5:0] dlast    = {nbm1[2:0], 3'b111};

    // CRC register updated with the sampled bit
    wire [14:0] crc_upd = {crc[13:0], 1'b0} ^ ((b ^ crc[14]) ? 15'h4599 : 15'h0000);

    // transmitter bit checks
    wire arb_bit   = (state == S_IDA) | (state == S_B12) |
                     (tx_ide & ((state == S_IDE) | (state == S_IDB) | (state == S_RTRE)));
    wire mis_rd    = role_tx &  tx_int & ~b;   // sent recessive, saw dominant
    wire mis_dr    = role_tx & ~tx_int &  b;   // sent dominant, saw recessive
    wire tx_berr   = mis_dr | (mis_rd & ~arb_bit);
    wire tx_alost  = mis_rd & arb_bit;

    // arbitration field position of the current bit
    reg [4:0] alc_pos;
    always @* begin
        case (state)
            S_IDA:   alc_pos = bcnt[4:0];
            S_B12:   alc_pos = 5'd11;
            S_IDE:   alc_pos = 5'd12;
            S_IDB:   alc_pos = 5'd13 + bcnt[4:0];
            default: alc_pos = 5'd31;
        endcase
    end

    // ------------------------------------------------------------------
    // bit to transmit in the bit that follows the last sample point
    // ------------------------------------------------------------------
    wire [4:0] ida_idx = 5'd28 - bcnt[4:0];
    wire [4:0] idb_idx = 5'd17 - bcnt[4:0];
    wire [1:0] dlc_idx = 2'd3 - bcnt[1:0];
    wire [5:0] dat_idx = {bcnt[5:3], ~bcnt[2:0]};

    reg txbit;
    always @* begin
        txbit = 1'b1;
        if (~lom) begin
            case (state)
                S_SOF:  txbit = 1'b0;
                S_IDA, S_B12, S_IDE, S_IDB, S_RTRE, S_R1, S_R0,
                S_DLC, S_DATA, S_CRC, S_CRCD: begin
                    if (role_tx) begin
                        if (is_stuff)
                            txbit = ~slast;
                        else begin
                            case (state)
                                S_IDA:   txbit = txid[ida_idx];
                                S_B12:   txbit = tx_ide | tx_rtr;
                                S_IDE:   txbit = tx_ide;
                                S_IDB:   txbit = txid[idb_idx];
                                S_RTRE:  txbit = tx_rtr;
                                S_R1:    txbit = 1'b0;
                                S_R0:    txbit = 1'b0;
                                S_DLC:   txbit = txdlc[dlc_idx];
                                S_DATA:  txbit = txdata[dat_idx];
                                S_CRC:   txbit = crc[14];
                                default: txbit = 1'b1;
                            endcase
                        end
                    end
                end
                S_ACK:   txbit = role_tx ? ~mode_lb : crc_err;
                S_EFLG:  txbit = flag_pass;
                S_OFLG:  txbit = 1'b0;
                default: txbit = 1'b1;
            endcase
        end
    end

    // ------------------------------------------------------------------
    // next-state logic, evaluated at sample points
    // ------------------------------------------------------------------
    reg [4:0]  n_state;
    reg [6:0]  n_bcnt;
    reg        n_role_tx;
    reg        n_txbusy;
    reg        n_flag_pass;
    reg        n_ackp;
    reg [2:0]  n_dcnt;
    reg        n_fwait;
    reg [2:0]  n_eqrun;
    reg        n_eqval;
    reg        n_stuff_en;
    reg [2:0]  n_srun;
    reg        n_slast;
    reg [14:0] n_crc;
    reg        n_crc_err;
    reg [10:0] n_rid_a;
    reg        n_rb12;
    reg        n_ride;
    reg [17:0] n_rid_b;
    reg        n_rrtr;
    reg [3:0]  n_rdlc;
    reg [63:0] n_rxd;
    reg [3:0]  n_nbytes;
    reg        n_in_arb;
    reg [3:0]  n_run11;
    reg [6:0]  n_boffcnt;

    reg        ev_err;
    reg [2:0]  etype;
    reg        ev_arb;
    reg        ev_txok;
    reg        ev_store;
    reg        ev_ovl;
    reg        ev_tec8;
    reg        ev_rec1;
    reg        ev_rec8;
    reg        ev_recok;
    reg        ev_recov;
    reg        ev_boff;
    reg        stuff_exempt;
    reg        go_idle;
    reg        sof_rx;
    reg        join_tx;
    reg        ovl;

    always @* begin
        n_state     = state;
        n_bcnt      = bcnt;
        n_role_tx   = role_tx;
        n_txbusy    = txbusy;
        n_flag_pass = flag_pass;
        n_ackp      = ackp;
        n_dcnt      = dcnt;
        n_fwait     = fwait;
        n_eqrun     = eqrun;
        n_eqval     = eqval;
        n_stuff_en  = stuff_en;
        n_srun      = srun;
        n_slast     = slast;
        n_crc       = crc;
        n_crc_err   = crc_err;
        n_rid_a     = rid_a;
        n_rb12      = rb12;
        n_ride      = ride;
        n_rid_b     = rid_b;
        n_rrtr      = rrtr;
        n_rdlc      = rdlc;
        n_rxd       = rxd;
        n_nbytes    = nbytes;
        n_in_arb    = in_arb;
        n_run11     = run11;
        n_boffcnt   = boffcnt;

        ev_err       = 1'b0;
        etype        = 3'd0;
        ev_arb       = 1'b0;
        ev_txok      = 1'b0;
        ev_store     = 1'b0;
        ev_ovl       = 1'b0;
        ev_tec8      = 1'b0;
        ev_rec1      = 1'b0;
        ev_rec8      = 1'b0;
        ev_recok     = 1'b0;
        ev_recov     = 1'b0;
        ev_boff      = 1'b0;
        stuff_exempt = 1'b0;
        go_idle      = 1'b0;
        sof_rx       = 1'b0;
        join_tx      = 1'b0;
        ovl          = 1'b0;

        if (sp) begin
            if (is_stuff) begin
                // ---------------- stuff bit ----------------
                if (b == slast) begin
                    ev_err       = 1'b1;
                    etype        = E_STUFF;
                    stuff_exempt = role_tx & in_arb & tx_int & ~b;
                end else begin
                    n_srun  = 3'd1;
                    n_slast = b;
                end
            end else begin
                if (stuff_en) begin
                    n_srun  = (b == slast) ? (srun + 3'd1) : 3'd1;
                    n_slast = b;
                end
                case (state)
                    // ---------------- outside frames ----------------
                    S_INTEG: begin
                        if (b) begin
                            if (run11 == 4'd10)
                                go_idle = 1'b1;
                            else
                                n_run11 = run11 + 4'd1;
                        end else begin
                            n_run11 = 4'd0;
                        end
                    end
                    S_IDLE: begin
                        if (~b) begin
                            sof_rx  = 1'b1;
                            join_tx = start_ok;
                        end else if (start_ok) begin
                            go_idle = 1'b1;
                        end
                    end
                    S_SUSP: begin
                        if (~b) begin
                            sof_rx  = 1'b1;
                            join_tx = 1'b0;
                        end else if (bcnt[2:0] == 3'd7) begin
                            go_idle = 1'b1;
                        end else begin
                            n_bcnt = bcnt + 7'd1;
                        end
                    end
                    S_SOF: begin
                        if (~b) begin
                            sof_rx  = 1'b1;
                            join_tx = 1'b1;
                        end else begin
                            ev_err = 1'b1;
                            etype  = E_BIT;
                        end
                    end
                    // ---------------- stuffed frame fields ----------------
                    S_IDA, S_B12, S_IDE, S_IDB, S_RTRE, S_R1, S_R0,
                    S_DLC, S_DATA, S_CRC: begin
                        if (tx_berr) begin
                            ev_err = 1'b1;
                            etype  = E_BIT;
                        end else begin
                            if (tx_alost) begin
                                ev_arb    = 1'b1;
                                n_role_tx = 1'b0;
                                n_txbusy  = 1'b0;
                            end
                            if (state != S_CRC)
                                n_crc = crc_upd;
                            case (state)
                                S_IDA: begin
                                    n_rid_a  = {rid_a[9:0], b};
                                    n_in_arb = 1'b1;
                                    if (bcnt == 7'd10) begin
                                        n_state = S_B12;
                                        n_bcnt  = 7'd0;
                                    end else begin
                                        n_bcnt = bcnt + 7'd1;
                                    end
                                end
                                S_B12: begin
                                    n_rb12   = b;
                                    n_in_arb = 1'b1;
                                    n_state  = S_IDE;
                                end
                                S_IDE: begin
                                    n_ride   = b;
                                    n_in_arb = tx_ide;
                                    n_bcnt   = 7'd0;
                                    n_state  = b ? S_IDB : S_R0;
                                end
                                S_IDB: begin
                                    n_rid_b  = {rid_b[16:0], b};
                                    n_in_arb = tx_ide;
                                    if (bcnt == 7'd17) begin
                                        n_state = S_RTRE;
                                        n_bcnt  = 7'd0;
                                    end else begin
                                        n_bcnt = bcnt + 7'd1;
                                    end
                                end
                                S_RTRE: begin
                                    n_rrtr   = b;
                                    n_in_arb = tx_ide;
                                    n_state  = S_R1;
                                end
                                S_R1: begin
                                    n_in_arb = 1'b0;
                                    n_state  = S_R0;
                                end
                                S_R0: begin
                                    n_in_arb = 1'b0;
                                    n_state  = S_DLC;
                                    n_bcnt   = 7'd0;
                                end
                                S_DLC: begin
                                    n_in_arb = 1'b0;
                                    n_rdlc   = {rdlc[2:0], b};
                                    if (bcnt == 7'd3) begin
                                        n_nbytes = nb_last;
                                        n_bcnt   = 7'd0;
                                        n_state  = (nb_last == 4'd0) ? S_CRC : S_DATA;
                                    end else begin
                                        n_bcnt = bcnt + 7'd1;
                                    end
                                end
                                S_DATA: begin
                                    n_in_arb       = 1'b0;
                                    n_rxd[dat_idx] = b;
                                    if (bcnt[5:0] == dlast) begin
                                        n_state = S_CRC;
                                        n_bcnt  = 7'd0;
                                    end else begin
                                        n_bcnt = bcnt + 7'd1;
                                    end
                                end
                                default: begin   // S_CRC
                                    n_in_arb = 1'b0;
                                    n_crc    = {crc[13:0], 1'b0};
                                    if (b != crc[14])
                                        n_crc_err = 1'b1;
                                    if (bcnt == 7'd14) begin
                                        n_state = S_CRCD;
                                        n_bcnt  = 7'd0;
                                    end else begin
                                        n_bcnt = bcnt + 7'd1;
                                    end
                                end
                            endcase
                        end
                    end
                    // ---------------- fixed-form frame fields ----------------
                    S_CRCD: begin
                        if (~b) begin
                            ev_err = 1'b1;
                            etype  = E_FORM;
                        end else begin
                            n_stuff_en = 1'b0;
                            n_state    = S_ACK;
                        end
                    end
                    S_ACK: begin
                        if (role_tx) begin
                            if (b) begin
                                ev_err = 1'b1;
                                etype  = E_ACK;
                            end else begin
                                n_state = S_ACKD;
                            end
                        end else begin
                            if (~tx_int & b) begin
                                ev_err = 1'b1;
                                etype  = E_BIT;
                            end else begin
                                if (~tx_int)
                                    ev_recok = 1'b1;
                                n_state = S_ACKD;
                            end
                        end
                    end
                    S_ACKD: begin
                        if (~b) begin
                            ev_err = 1'b1;
                            etype  = E_FORM;
                        end else if (~role_tx & crc_err) begin
                            ev_err = 1'b1;
                            etype  = E_CRC;
                        end else begin
                            n_state = S_EOF;
                            n_bcnt  = 7'd0;
                        end
                    end
                    S_EOF: begin
                        if (bcnt != 7'd6) begin
                            if (~b) begin
                                ev_err = 1'b1;
                                etype  = E_FORM;
                            end else begin
                                if ((bcnt == 7'd5) & (~role_tx | mode_lb))
                                    ev_store = 1'b1;
                                n_bcnt = bcnt + 7'd1;
                            end
                        end else if (role_tx) begin
                            if (~b) begin
                                ev_err = 1'b1;
                                etype  = E_FORM;
                            end else begin
                                ev_txok  = 1'b1;
                                n_txbusy = 1'b0;
                                n_state  = S_INT;
                                n_bcnt   = 7'd0;
                            end
                        end else begin
                            if (~b) begin
                                ovl = 1'b1;
                            end else begin
                                n_state = S_INT;
                                n_bcnt  = 7'd0;
                            end
                        end
                    end
                    // ---------------- interframe space ----------------
                    S_INT: begin
                        if (bcnt != 7'd2) begin
                            if (~b)
                                ovl = 1'b1;
                            else
                                n_bcnt = bcnt + 7'd1;
                        end else begin
                            if (~b) begin
                                sof_rx  = 1'b1;
                                join_tx = start_ok & ~(role_tx & passive);
                            end else if (role_tx & passive) begin
                                n_state   = S_SUSP;
                                n_bcnt    = 7'd0;
                                n_role_tx = 1'b0;
                            end else begin
                                go_idle = 1'b1;
                            end
                        end
                    end
                    // ---------------- error frame ----------------
                    S_EFLG: begin
                        if (~flag_pass) begin
                            if (~tx_int & b) begin
                                ev_err = 1'b1;
                                etype  = E_BIT;
                            end else if (bcnt == 7'd5) begin
                                n_state = S_EWT;
                                n_dcnt  = 3'd0;
                                n_fwait = 1'b1;
                            end else begin
                                n_bcnt = bcnt + 7'd1;
                            end
                        end else begin
                            if ((eqrun != 3'd0) & (b == eqval))
                                n_eqrun = eqrun + 3'd1;
                            else
                                n_eqrun = 3'd1;
                            n_eqval = b;
                            if (ackp & ~b) begin
                                ev_tec8 = 1'b1;
                                n_ackp  = 1'b0;
                            end
                            if ((eqrun == 3'd5) & (b == eqval)) begin
                                n_state = S_EWT;
                                n_dcnt  = 3'd0;
                                n_fwait = 1'b1;
                                n_ackp  = 1'b0;
                            end
                        end
                    end
                    S_EWT, S_OWT: begin
                        if (b) begin
                            n_state = (state == S_EWT) ? S_EDL : S_ODL;
                            n_bcnt  = 7'd1;
                        end else begin
                            if ((state == S_EWT) & fwait & ~role_tx)
                                ev_rec8 = 1'b1;
                            if (dcnt == 3'd7) begin
                                if (role_tx)
                                    ev_tec8 = 1'b1;
                                else
                                    ev_rec8 = 1'b1;
                            end
                            n_dcnt = dcnt + 3'd1;
                        end
                        n_fwait = 1'b0;
                    end
                    S_EDL, S_ODL: begin
                        if (bcnt != 7'd7) begin
                            if (~b) begin
                                ev_err = 1'b1;
                                etype  = E_FORM;
                            end else begin
                                n_bcnt = bcnt + 7'd1;
                            end
                        end else begin
                            if (~b) begin
                                ovl = 1'b1;
                            end else begin
                                n_state = S_INT;
                                n_bcnt  = 7'd0;
                            end
                        end
                    end
                    // ---------------- overload frame ----------------
                    S_OFLG: begin
                        if (~tx_int & b) begin
                            ev_err = 1'b1;
                            etype  = E_BIT;
                        end else if (bcnt == 7'd5) begin
                            n_state = S_OWT;
                            n_dcnt  = 3'd0;
                        end else begin
                            n_bcnt = bcnt + 7'd1;
                        end
                    end
                    // ---------------- bus off ----------------
                    S_BOFF: begin
                        if (b) begin
                            if (run11 == 4'd10) begin
                                n_run11 = 4'd0;
                                if (boffcnt == 7'd127) begin
                                    ev_recov = 1'b1;
                                    go_idle  = 1'b1;
                                end else begin
                                    n_boffcnt = boffcnt + 7'd1;
                                end
                            end else begin
                                n_run11 = run11 + 4'd1;
                            end
                        end else begin
                            n_run11 = 4'd0;
                        end
                    end
                    default: begin
                    end
                endcase
            end

            // ---------------- common outcomes ----------------
            if (go_idle) begin
                n_bcnt    = 7'd0;
                n_run11   = 4'd0;
                n_boffcnt = 7'd0;
                if (start_ok) begin
                    n_state   = S_SOF;
                    n_role_tx = 1'b1;
                    n_txbusy  = 1'b1;
                end else begin
                    n_state   = S_IDLE;
                    n_role_tx = 1'b0;
                end
            end

            if (sof_rx) begin
                n_state    = S_IDA;
                n_bcnt     = 7'd0;
                n_role_tx  = join_tx;
                n_txbusy   = join_tx;
                n_stuff_en = 1'b1;
                n_srun     = 3'd1;
                n_slast    = 1'b0;
                n_crc      = 15'd0;
                n_crc_err  = 1'b0;
                n_rid_a    = 11'd0;
                n_rb12     = 1'b0;
                n_ride     = 1'b0;
                n_rid_b    = 18'd0;
                n_rrtr     = 1'b0;
                n_rdlc     = 4'd0;
                n_rxd      = 64'd0;
                n_nbytes   = 4'd0;
                n_in_arb   = 1'b0;
            end

            if (ovl) begin
                n_state = S_OFLG;
                n_bcnt  = 7'd0;
                ev_ovl  = 1'b1;
            end

            if (ev_err) begin
                n_state     = S_EFLG;
                n_bcnt      = 7'd0;
                n_flag_pass = passive | lom;
                n_eqrun     = 3'd0;
                n_eqval     = 1'b0;
                n_txbusy    = 1'b0;
                n_stuff_en  = 1'b0;
                n_ackp      = 1'b0;
                if ((etype == E_BIT) & ((state == S_EFLG) | (state == S_OFLG))) begin
                    if (role_tx)
                        ev_tec8 = 1'b1;
                    else
                        ev_rec8 = 1'b1;
                end else if (role_tx) begin
                    if ((etype == E_ACK) & passive)
                        n_ackp = 1'b1;
                    else if (~stuff_exempt)
                        ev_tec8 = 1'b1;
                end else begin
                    ev_rec1 = 1'b1;
                end
            end

            // TEC reaching 256 or more: bus off, no error flag
            if (ev_tec8 & ~lom & tec_p8[8]) begin
                ev_boff    = 1'b1;
                n_state    = S_BOFF;
                n_bcnt     = 7'd0;
                n_role_tx  = 1'b0;
                n_txbusy   = 1'b0;
                n_stuff_en = 1'b0;
                n_ackp     = 1'b0;
                n_run11    = 4'd0;
                n_boffcnt  = 7'd0;
            end
        end
    end

    // ------------------------------------------------------------------
    // frame logic registers
    // ------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state     <= S_OFF;
            bcnt      <= 7'd0;
            role_tx   <= 1'b0;
            txbusy    <= 1'b0;
            flag_pass <= 1'b0;
            ackp      <= 1'b0;
            dcnt      <= 3'd0;
            fwait     <= 1'b0;
            eqrun     <= 3'd0;
            eqval     <= 1'b0;
            stuff_en  <= 1'b0;
            srun      <= 3'd0;
            slast     <= 1'b0;
            crc       <= 15'd0;
            crc_err   <= 1'b0;
            rid_a     <= 11'd0;
            rb12      <= 1'b0;
            ride      <= 1'b0;
            rid_b     <= 18'd0;
            rrtr      <= 1'b0;
            rdlc      <= 4'd0;
            rxd       <= 64'd0;
            nbytes    <= 4'd0;
            in_arb    <= 1'b0;
            run11     <= 4'd0;
            boffcnt   <= 7'd0;
        end else if (enter_reset) begin
            state     <= S_OFF;
            bcnt      <= 7'd0;
            role_tx   <= 1'b0;
            txbusy    <= 1'b0;
            ackp      <= 1'b0;
            stuff_en  <= 1'b0;
            run11     <= 4'd0;
            boffcnt   <= 7'd0;
        end else if (leave_reset) begin
            state     <= bo ? S_BOFF : S_INTEG;
            bcnt      <= 7'd0;
            run11     <= 4'd0;
            boffcnt   <= 7'd0;
        end else if (sp) begin
            state     <= n_state;
            bcnt      <= n_bcnt;
            role_tx   <= n_role_tx;
            txbusy    <= n_txbusy;
            flag_pass <= n_flag_pass;
            ackp      <= n_ackp;
            dcnt      <= n_dcnt;
            fwait     <= n_fwait;
            eqrun     <= n_eqrun;
            eqval     <= n_eqval;
            stuff_en  <= n_stuff_en;
            srun      <= n_srun;
            slast     <= n_slast;
            crc       <= n_crc;
            crc_err   <= n_crc_err;
            rid_a     <= n_rid_a;
            rb12      <= n_rb12;
            ride      <= n_ride;
            rid_b     <= n_rid_b;
            rrtr      <= n_rrtr;
            rdlc      <= n_rdlc;
            rxd       <= n_rxd;
            nbytes    <= n_nbytes;
            in_arb    <= n_in_arb;
            run11     <= n_run11;
            boffcnt   <= n_boffcnt;
        end
    end

    // ------------------------------------------------------------------
    // transmit output: takes the next bit's value when a bit starts
    // ------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            tx_int <= 1'b1;
        else if (~run)
            tx_int <= 1'b1;
        else if (bs)
            tx_int <= txbit;
    end

    // ------------------------------------------------------------------
    // transmit request, abort
    // ------------------------------------------------------------------
    wire cmd_txreq = wr_cmd & wdata[0];
    wire cmd_abort = wr_cmd & wdata[1];
    wire cmd_pop   = wr_cmd & wdata[2];
    wire cancel    = abort_pend & ~txbusy;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            txreq      <= 1'b0;
            abort_pend <= 1'b0;
        end else if (enter_reset) begin
            txreq      <= 1'b0;
            abort_pend <= 1'b0;
        end else begin
            if (cancel | ev_txok)
                txreq <= 1'b0;
            else if (cmd_txreq & ~txreq & ~mode_reset & ~lom)
                txreq <= 1'b1;
            if (cancel | ev_txok)
                abort_pend <= 1'b0;
            else if (cmd_abort & txreq)
                abort_pend <= 1'b1;
        end
    end

    // ------------------------------------------------------------------
    // error counters
    // Each counter moves by a signed step at the edge: TEC +8 or -1, REC
    // +8, +1 or -1. REC saturates at 255. On a successful reception an
    // error passive receiver goes back to 120 (its REC is still above 126
    // after the decrement).
    // ------------------------------------------------------------------
    wire [9:0] tec_step = ev_tec8 ? 10'd8 :
                          ((ev_txok & (tec != 9'd0)) ? 10'h3ff : 10'd0);
    wire [9:0] rec_step = ev_rec8 ? 10'd8 : ev_rec1 ? 10'd1 :
                          ((ev_recok & (rec != 8'd0)) ? 10'h3ff : 10'd0);
    wire [9:0] tec_sum  = {1'b0, tec} + tec_step;
    wire [9:0] rec_sum  = {2'b00, rec} + rec_step;

    // REC after the step, saturated at 255
    wire [7:0] rec_sat  = (rec_sum > 10'd255) ? 8'd255 : rec_sum[7:0];

    // counter values after this edge
    reg [8:0] tec_nx;
    reg [7:0] rec_nx;

    always @* begin
        tec_nx = tec;
        rec_nx = rec;
        if (wr_err & mode_reset) begin
            tec_nx = wdata[8:0];
            rec_nx = wdata[23:16];
        end else if (ev_recov) begin
            tec_nx = 9'd0;
            rec_nx = 8'd0;
        end else if (~lom) begin
            tec_nx = tec_sum[8:0];
            if (ev_recok & ~ev_rec8 & ~ev_rec1 & (rec_sat > 8'd126))
                rec_nx = 8'd120;
            else
                rec_nx = rec_sat;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tec <= 9'd0;
            rec <= 8'd0;
        end else begin
            tec <= tec_nx;
            rec <= rec_nx;
        end
    end

    // ------------------------------------------------------------------
    // error code and arbitration lost capture
    // ------------------------------------------------------------------
    reg [3:0] ecc;
    reg [4:0] alc;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ecc <= 4'd0;
            alc <= 5'd0;
        end else begin
            if (ev_err)
                ecc <= {role_tx, etype};
            if (ev_arb)
                alc <= alc_pos;
        end
    end

    // ------------------------------------------------------------------
    // receive FIFO and acceptance filter
    // ------------------------------------------------------------------
    wire [31:0] rx_idword = {1'b0, ride, frtr, rid_a, rid_b};
    wire        acc_match = (((rx_idword ^ acode) & ~amask) == 32'd0);
    wire        fifo_push = ev_store & acc_match;
    wire [99:0] fifo_dout;
    wire [2:0]  fifo_cnt;
    wire        push_ok;
    wire        pop_ok;
    wire        overrun   = fifo_push & ~push_ok;

    can_rxfifo u_fifo (
        .clk     (clk),
        .rst_n   (rst_n),
        .push    (fifo_push),
        .pop     (cmd_pop),
        .din     ({rx_idword, rdlc, rxd}),
        .dout    (fifo_dout),
        .count   (fifo_cnt),
        .push_ok (push_ok),
        .pop_ok  (pop_ok)
    );

    // ------------------------------------------------------------------
    // interrupts
    // ------------------------------------------------------------------
    reg [9:0] irq_st;
    reg       ew_chg;    // error state changed at the last edge
    reg       ep_chg;
    reg       bo_chg;

    // error level after this edge, from the larger of the two counters:
    // 0 error active, 1 warning, 2 error passive, 3 bus off
    wire [8:0] emax_nx = (tec_nx > {1'b0, rec_nx}) ? tec_nx : {1'b0, rec_nx};
    wire [1:0] elvl_nx = (emax_nx >= 9'd256) ? 2'd3 :
                         (emax_nx >= 9'd128) ? 2'd2 :
                         (emax_nx >= 9'd96)  ? 2'd1 : 2'd0;
    wire       bo_nx   = (elvl_nx == 2'd3);
    wire       ep_nx   = (elvl_nx == 2'd2);
    wire       ew_nx   = (elvl_nx != 2'd0);

    wire [9:0] irq_set = { ev_ovl,          // 9 OVI
                           bo_chg,          // 8 BOI
                           ep_chg,          // 7 EPI
                           ew_chg,          // 6 EWI
                           ev_err,          // 5 BEI
                           ev_arb,          // 4 ALI
                           overrun,         // 3 DOI
                           cancel,          // 2 ABI
                           ev_txok,         // 1 TXI
                           push_ok };       // 0 RXI

    wire [9:0] irq_clr = wr_irqst ? wdata[9:0] : 10'd0;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            irq_st <= 10'd0;
            ew_chg <= 1'b0;
            ep_chg <= 1'b0;
            bo_chg <= 1'b0;
        end else begin
            irq_st <= (irq_st & ~irq_clr) | irq_set;
            ew_chg <= ew_nx ^ ew;
            ep_chg <= ep_nx ^ passive;
            bo_chg <= bo_nx ^ bo;
        end
    end

    assign irq = |(irq_st & irq_en);

    // ------------------------------------------------------------------
    // status and register read
    // ------------------------------------------------------------------
    reg [3:0] stcode;
    always @* begin
        case (state)
            S_OFF:   stcode = 4'd0;
            S_INTEG: stcode = 4'd1;
            S_IDLE:  stcode = 4'd2;
            S_SUSP:  stcode = 4'd3;
            S_SOF:   stcode = 4'd4;
            S_INT:   stcode = 4'd6;
            S_EFLG, S_EWT, S_EDL: stcode = 4'd7;
            S_OFLG, S_OWT, S_ODL: stcode = 4'd8;
            S_BOFF:  stcode = 4'd9;
            default: stcode = 4'd5;
        endcase
    end

    wire [31:0] status = {17'd0, fifo_cnt, stcode, 1'b0, bo, passive, ew,
                          role_tx, abort_pend, txbusy, txreq};

    always @* begin
        case (raddr)
            6'd0:    prdata_o = {29'd0, mode_lb, mode_listen, mode_reset};
            6'd2:    prdata_o = status;
            6'd3:    prdata_o = {14'd0, f_sjw, 1'b0, f_ps2, f_ps1, f_prop, brp};
            6'd4:    prdata_o = {8'd0, rec, 7'd0, tec};
            6'd5:    prdata_o = {28'd0, ecc};
            6'd6:    prdata_o = {27'd0, alc};
            6'd7:    prdata_o = {17'd0, boffcnt, 4'd0, run11};
            6'd8:    prdata_o = {22'd0, irq_st};
            6'd9:    prdata_o = {22'd0, irq_en};
            6'd10:   prdata_o = acode;
            6'd11:   prdata_o = amask;
            6'd12:   prdata_o = {1'b0, txid};
            6'd13:   prdata_o = {28'd0, txdlc};
            6'd14:   prdata_o = txd0;
            6'd15:   prdata_o = txd1;
            6'd16:   prdata_o = fifo_dout[99:68];
            6'd17:   prdata_o = {28'd0, fifo_dout[67:64]};
            6'd18:   prdata_o = fifo_dout[31:0];
            6'd19:   prdata_o = fifo_dout[63:32];
            default: prdata_o = 32'd0;
        endcase
    end
endmodule

// ----------------------------------------------------------------------------
// Top level
// ----------------------------------------------------------------------------
module gen_can (
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    input  wire [31:0] PADDR,
    input  wire [31:0] PWDATA,
    output reg  [31:0] PRDATA,
    output wire        PREADY,
    output wire        IRQ,
    output wire        can0_tx_o,
    output wire        can1_tx_o,
    input  wire        can_rx_i
);
    localparam [31:0] VERSION = 32'h4341_4E02;

    assign PREADY = 1'b1;

    // APB decode: PADDR[15:8] selects the block, PADDR[7:2] the register
    wire       apb_wr = PSEL & PENABLE & PWRITE;
    wire [7:0] blk    = PADDR[15:8];
    wire [5:0] word   = PADDR[7:2];

    wire wr_ch0 = apb_wr & (blk == 8'h00);
    wire wr_ch1 = apb_wr & (blk == 8'h01);

    // shared wired-AND bus and its synchronizer
    wire bus_level = can0_tx_o & can1_tx_o & can_rx_i;
    wire bus_view;

    can_sync2 u_bussync (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .d     (bus_level),
        .q     (bus_view)
    );

    wire [31:0] rd_ch0;
    wire [31:0] rd_ch1;
    wire        irq0;
    wire        irq1;

    can_chan u_ch0 (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .wr       (wr_ch0),
        .waddr    (word),
        .wdata    (PWDATA),
        .raddr    (word),
        .prdata_o (rd_ch0),
        .bus_view (bus_view),
        .tx_o     (can0_tx_o),
        .irq      (irq0)
    );

    can_chan u_ch1 (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .wr       (wr_ch1),
        .waddr    (word),
        .wdata    (PWDATA),
        .raddr    (word),
        .prdata_o (rd_ch1),
        .bus_view (bus_view),
        .tx_o     (can1_tx_o),
        .irq      (irq1)
    );

    assign IRQ = irq0 | irq1;

    always @* begin
        case (blk)
            8'h00:   PRDATA = rd_ch0;
            8'h01:   PRDATA = rd_ch1;
            8'h02: begin
                case (word)
                    6'd0:    PRDATA = VERSION;
                    6'd1:    PRDATA = {30'd0, irq1, irq0};
                    default: PRDATA = 32'd0;
                endcase
            end
            default: PRDATA = 32'd0;
        endcase
    end
endmodule
