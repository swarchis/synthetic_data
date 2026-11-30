// ---------------------------------------------------------------------------
// gen_can: dual-channel classical CAN 2.0B controller with APB3 interface
//
// Modules in this file:
//   gen_can       top level: APB decode, shared wired-AND bus model, IRQ
//   gen_can_chan  one CAN channel: registers, transmit request handling,
//                 acceptance filter, interrupt flags
//   gen_can_sync  two-flop input synchronizer
//   gen_can_btl   bit timing: prescaler, segments, synchronization
//   gen_can_bsp   bit stream processor: framing, stuffing, CRC, error
//                 signalling, fault confinement
//   gen_can_fifo  4-entry receive FIFO
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// Two-flop synchronizer, reset to the recessive level.
// ---------------------------------------------------------------------------
module gen_can_sync (
    clk,
    rst_n,
    d,
    q
);
    input  clk;
    input  rst_n;
    input  d;
    output q;

    reg meta_q;
    reg sync_q;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            meta_q <= 1'b1;
            sync_q <= 1'b1;
        end else begin
            meta_q <= d;
            sync_q <= meta_q;
        end
    end

    assign q = sync_q;
endmodule

// ---------------------------------------------------------------------------
// Receive FIFO: 4 entries of 99 bits {dlc, ide, rtr, id, data}.
// A push into a full FIFO and a pop of an empty FIFO are ignored here; the
// channel decides about overrun with the level before the edge.
// ---------------------------------------------------------------------------
module gen_can_fifo (
    clk,
    rst_n,
    push,
    pop,
    din,
    dout,
    level
);
    input         clk;
    input         rst_n;
    input         push;
    input         pop;
    input  [98:0] din;
    output [98:0] dout;
    output [2:0]  level;

    reg [98:0] mem0;
    reg [98:0] mem1;
    reg [98:0] mem2;
    reg [98:0] mem3;
    reg [1:0]  wr_ptr;
    reg [1:0]  rd_ptr;
    reg [2:0]  level;

    wire do_push = push & (level != 3'd4);
    wire do_pop  = pop  & (level != 3'd0);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            mem0   <= 99'd0;
            mem1   <= 99'd0;
            mem2   <= 99'd0;
            mem3   <= 99'd0;
            wr_ptr <= 2'd0;
            rd_ptr <= 2'd0;
            level  <= 3'd0;
        end else begin
            if (do_push) begin
                case (wr_ptr)
                    2'd0:    mem0 <= din;
                    2'd1:    mem1 <= din;
                    2'd2:    mem2 <= din;
                    default: mem3 <= din;
                endcase
                wr_ptr <= wr_ptr + 2'd1;
            end
            if (do_pop) begin
                rd_ptr <= rd_ptr + 2'd1;
            end
            if (do_push & ~do_pop) begin
                level <= level + 3'd1;
            end else if (do_pop & ~do_push) begin
                level <= level - 3'd1;
            end
        end
    end

    reg [98:0] head;
    always @* begin
        case (rd_ptr)
            2'd0:    head = mem0;
            2'd1:    head = mem1;
            2'd2:    head = mem2;
            default: head = mem3;
        endcase
    end

    assign dout = head;
endmodule

// ---------------------------------------------------------------------------
// Bit timing logic.
//
// A time quantum is brp+1 clocks. The bus level is examined at the last clock
// of every quantum (the quantum tick). The bit is SYNC_SEG (1 quantum), then
// TSEG1 = PROP_SEG + PHASE_SEG1 quanta, then the sample point, then
// PHASE_SEG2 quanta.
//
//   seg = 0: SYNC_SEG / TSEG1, cnt = quanta left before the sample point
//   seg = 1: PHASE_SEG2,       cnt = quanta left before the bit boundary
//
// sp and bs are combinational one-clock strobes: the sample point and the
// bit boundary happen on the clock edge that ends the cycle in which they
// are high.
// ---------------------------------------------------------------------------
module gen_can_btl (
    clk,
    rst_n,
    srst,
    brp,
    prop,
    ps1,
    ps2,
    sjw,
    rx,
    hsync_en,
    tx_dom,
    sp,
    bs
);
    input        clk;
    input        rst_n;
    input        srst;      // reset mode: hold everything at the bit start
    input  [7:0] brp;       // quantum length - 1
    input  [2:0] prop;      // PROP_SEG - 1
    input  [2:0] ps1;       // PHASE_SEG1 - 1
    input  [2:0] ps2;       // PHASE_SEG2 - 1
    input  [1:0] sjw;       // SJW - 1
    input        rx;        // synchronized bus level
    input        hsync_en;  // hard synchronization instead of resynchronization
    input        tx_dom;    // the channel is driving a dominant level
    output       sp;        // sample point strobe
    output       bs;        // bit boundary strobe

    reg [7:0] pcnt;
    reg       seg;
    reg [4:0] cnt;
    reg       rx_q;         // bus level at the previous quantum tick
    reg       smp_q;        // bus level at the previous sample point
    reg       sync_done;    // a synchronization was done since the last sample point

    wire [4:0] t1     = {2'b00, prop} + {2'b00, ps1} + 5'd2;
    wire [4:0] sjw_v  = {3'b000, sjw} + 5'd1;
    wire [4:0] ps2_m1 = {2'b00, ps2};

    wire tick = ~srst & (pcnt == brp);

    // A recessive-to-dominant edge between two quantum ticks, after a
    // recessive sample point, and no synchronization yet in this bit.
    wire edge_det = tick & ~rx & rx_q & smp_q & ~sync_done;

    // Phase error of the quantum that ends at this tick.
    wire [4:0] e_pos = t1 - cnt;        // seg = 0: 0 in SYNC_SEG, 1.. in TSEG1
    wire [4:0] e_neg = cnt + 5'd1;      // seg = 1: quanta to the bit boundary

    // A transmitter of a dominant bit ignores edges with positive phase error.
    wire ignore   = ~seg & (e_pos != 5'd0) & tx_dom;
    wire sync_use = edge_det & ~ignore;

    // TSEG1: lengthen by the phase error (hard sync) or by min(error, SJW).
    wire [4:0] adj_pos = (hsync_en | (e_pos <= sjw_v)) ? e_pos : sjw_v;
    wire [4:0] cnt_ext = sync_use ? (cnt + adj_pos) : cnt;

    // PHASE_SEG2: restart the bit (hard sync, or error within SJW) or shorten
    // by SJW.
    wire       full_neg = hsync_en | (e_neg <= sjw_v);
    wire [4:0] cnt_sh   = cnt - sjw_v;

    // last PCLK cycle of TSEG1, counted from the start of the current
    // quantum: the whole quanta still to go plus this one
    wire [13:0] sp_at = cnt_ext * ({6'd0, brp} + 14'd1) + {6'd0, brp};

    wire sp_i    = ~srst & ~seg & ({6'd0, pcnt} >= sp_at);
    wire bs_norm = tick & seg & ~sync_use & (cnt == 5'd0);
    wire bs_full = tick & seg & sync_use & full_neg;
    wire bs_part = tick & seg & sync_use & ~full_neg & (cnt_sh == 5'd0);

    assign sp = sp_i;
    assign bs = bs_norm | bs_full | bs_part;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pcnt      <= 8'd0;
            seg       <= 1'b0;
            cnt       <= 5'd6;
            rx_q      <= 1'b1;
            smp_q     <= 1'b1;
            sync_done <= 1'b0;
        end else if (srst) begin
            pcnt      <= 8'd0;
            seg       <= 1'b0;
            cnt       <= t1;
            rx_q      <= 1'b1;
            smp_q     <= 1'b1;
            sync_done <= 1'b0;
        end else begin
            if (tick) begin
                pcnt <= 8'd0;
            end else begin
                pcnt <= pcnt + 8'd1;
            end
            if (tick) begin
                rx_q <= rx;
                if (!seg) begin
                    if (sp_i) begin
                        seg       <= 1'b1;
                        cnt       <= ps2_m1;
                        smp_q     <= rx;
                        sync_done <= 1'b0;
                    end else begin
                        cnt <= cnt_ext - 5'd1;
                        if (sync_use) begin
                            sync_done <= 1'b1;
                        end
                    end
                end else begin
                    if (bs_full) begin
                        // the quantum that just ended becomes SYNC_SEG
                        seg       <= 1'b0;
                        cnt       <= t1 - 5'd1;
                        sync_done <= 1'b1;
                    end else if (bs_part) begin
                        seg       <= 1'b0;
                        cnt       <= t1;
                        sync_done <= 1'b1;
                    end else if (bs_norm) begin
                        seg <= 1'b0;
                        cnt <= t1;
                    end else if (sync_use) begin
                        cnt       <= cnt_sh - 5'd1;
                        sync_done <= 1'b1;
                    end else begin
                        cnt <= cnt - 5'd1;
                    end
                end
            end
        end
    end
endmodule

// ---------------------------------------------------------------------------
// Bit stream processor.
//
// Every protocol decision is taken at a sample point (sp); the transmit level
// for the next bit (tx_next) is decided there and driven from the following
// bit boundary (bs).
//
// Frame positions (pos) count destuffed bits with SOF = 0, on the extended
// frame layout: 1..11 base identifier, 12 RTR/SRR, 13 IDE, 14..31 identifier
// extension, 32 RTR, 33 r1, 34 r0, 35..38 DLC, 39.. data, then 15 CRC bits.
// A standard frame jumps from position 13 to position 34.
// ---------------------------------------------------------------------------
module gen_can_bsp (
    clk,
    rst_n,
    srst,
    lom,
    lbm,
    ovlen,
    sp,
    bs,
    rx,
    tx_req,
    tx_id,
    tx_dlc,
    tx_data,
    fifo_full,
    ec_wr,
    ec_tec,
    ec_rec,
    tx_int,
    hsync_en,
    fstate,
    transmitter,
    tx_act,
    tec,
    rec,
    rcv_cnt,
    ev_tx_ok,
    ev_tx_fail,
    ev_busoff,
    ev_rx_valid,
    ev_arb_lost,
    alc_pos,
    ev_err,
    err_code,
    ev_ovl,
    rx_id,
    rx_rtr,
    rx_ide,
    rx_dlc,
    rx_data
);
    input         clk;
    input         rst_n;
    input         srst;         // reset mode
    input         lom;          // listen-only mode
    input         lbm;          // loopback mode
    input         ovlen;        // overload frame request when the FIFO is full
    input         sp;           // sample point strobe
    input         bs;           // bit boundary strobe
    input         rx;           // synchronized bus level
    input         tx_req;       // a transmit request is pending
    input  [30:0] tx_id;        // {IDE, RTR, ID[28:0]}
    input  [3:0]  tx_dlc;
    input  [63:0] tx_data;      // byte 0 in [7:0]
    input         fifo_full;
    input         ec_wr;        // error counter write (reset mode only)
    input  [8:0]  ec_tec;
    input  [7:0]  ec_rec;
    output        tx_int;       // transmit level, 1 = recessive
    output        hsync_en;
    output [3:0]  fstate;
    output        transmitter;
    output        tx_act;
    output [8:0]  tec;
    output [7:0]  rec;
    output [6:0]  rcv_cnt;
    output        ev_tx_ok;
    output        ev_tx_fail;
    output        ev_busoff;
    output        ev_rx_valid;
    output        ev_arb_lost;
    output [4:0]  alc_pos;
    output        ev_err;
    output [3:0]  err_code;
    output        ev_ovl;
    output [28:0] rx_id;
    output        rx_rtr;
    output        rx_ide;
    output [3:0]  rx_dlc;
    output [63:0] rx_data;

    localparam ST_INTEG  = 4'd0;    // integration, bus-off recovery, reset mode
    localparam ST_IDLE   = 4'd1;
    localparam ST_SOF    = 4'd2;    // own start of frame
    localparam ST_FRAME  = 4'd3;    // stuffed part after SOF
    localparam ST_CRCD   = 4'd4;
    localparam ST_ACK    = 4'd5;
    localparam ST_ACKD   = 4'd6;
    localparam ST_EOF    = 4'd7;
    localparam ST_INTER  = 4'd8;
    localparam ST_SUSP   = 4'd9;
    localparam ST_EFLAG  = 4'd10;
    localparam ST_OFLAG  = 4'd11;
    localparam ST_EWAIT  = 4'd12;   // after a flag, waiting for a recessive bit
    localparam ST_EDELIM = 4'd13;   // delimiter bits 2 to 8

    localparam ERR_NONE  = 3'd0;
    localparam ERR_BIT   = 3'd1;
    localparam ERR_STUFF = 3'd2;
    localparam ERR_FORM  = 3'd3;
    localparam ERR_ACK   = 3'd4;
    localparam ERR_CRC   = 3'd5;

    reg [3:0]  state;
    reg [6:0]  pos;
    reg [3:0]  cnt;
    reg [2:0]  same_cnt;
    reg        last_bit;
    reg [14:0] crc;
    reg        crc_err;
    reg        transmitter;
    reg        tx_act;
    reg        tx_next;
    reg        tx_int;
    reg        is_ovl;
    reg        ack_pend;
    reg        first_bit;
    reg [2:0]  dom_cnt;
    reg [3:0]  integ_cnt;
    reg [6:0]  rcv_cnt;
    reg [1:0]  ovl_cnt;
    reg [8:0]  tec;
    reg [7:0]  rec;
    reg [28:0] rx_id;
    reg        rx_rtr;
    reg        rx_ide;
    reg [3:0]  rx_dlc;
    reg [63:0] rx_data;

    // ----- fault confinement state ------------------------------------------
    wire busoff       = tec[8];
    wire err_passive  = (tec >= 9'd128) | (rec >= 8'd128);
    wire flag_passive = err_passive | lom;
    wire tx_go        = tx_req & ~lom;

    // ----- stuffed part of the frame ----------------------------------------
    wire        is_stuff = (same_cnt == 3'd5);
    wire [2:0]  same_n   = (rx == last_bit) ? (same_cnt + 3'd1) : 3'd1;
    wire        crc_fb   = rx ^ crc[14];
    wire [14:0] crc_n    = {crc[13:0], 1'b0} ^ (crc_fb ? 15'h4599 : 15'h0000);

    wire [3:0]  rx_len       = rx_rtr ? 4'd0 : (rx_dlc[3] ? 4'd8 : rx_dlc);
    wire [6:0]  rx_data_end  = 7'd39 + {rx_len, 3'b000};
    wire [6:0]  rx_last      = 7'd53 + {rx_len, 3'b000};
    wire [3:0]  tx_len       = tx_id[29] ? 4'd0 : (tx_dlc[3] ? 4'd8 : tx_dlc);
    wire [6:0]  tx_crc_start = 7'd39 + {tx_len, 3'b000};

    wire        last_crc_bit = (pos >= 7'd39) & (pos == rx_last);
    wire        past_crc     = (pos >= 7'd39) & (pos == (rx_last + 7'd1));
    wire [6:0]  pos_n        = ((pos == 7'd13) & ~rx) ? 7'd34 : (pos + 7'd1);

    // arbitration field, for a regular bit and for a stuff bit (a stuff bit
    // belongs to the field of the bit before it)
    wire in_arb_r = (pos <= 7'd13) | (rx_ide & (pos <= 7'd32));
    wire in_arb_s = (pos <= 7'd13) | (rx_ide & (pos <= 7'd33));

    // next transmit bit while transmitter in the stuffed part
    wire [6:0]  pos_x      = is_stuff ? pos : pos_n;
    wire [14:0] crc_x      = is_stuff ? crc : crc_n;
    wire        stuff_next = ~is_stuff & (same_n == 3'd5);
    wire        frame_done = is_stuff ? past_crc : (last_crc_bit & ~stuff_next);

    wire [6:0]  tx_dpos = pos_x - 7'd39;
    wire [6:0]  rx_dpos = pos - 7'd39;
    reg         tx_fbit;
    always @* begin
        if (pos_x <= 7'd11) begin
            tx_fbit = tx_id[5'd29 - pos_x[4:0]];
        end else if (pos_x == 7'd12) begin
            tx_fbit = tx_id[30] | tx_id[29];
        end else if (pos_x == 7'd13) begin
            tx_fbit = tx_id[30];
        end else if (pos_x <= 7'd31) begin
            tx_fbit = tx_id[~pos_x[4:0]];
        end else if (pos_x == 7'd32) begin
            tx_fbit = tx_id[29];
        end else if (pos_x <= 7'd34) begin
            tx_fbit = 1'b0;
        end else if (pos_x <= 7'd38) begin
            tx_fbit = tx_dlc[2'd2 - pos_x[1:0]];
        end else begin
            tx_fbit = tx_data[{tx_dpos[5:3], ~tx_dpos[2:0]}];
        end
    end

    wire tx_frame_next = stuff_next ? ~rx :
                         frame_done ? 1'b1 :
                         (pos_x >= tx_crc_start) ? crc_x[14] : tx_fbit;

    // ----- error detection at the sample point ------------------------------
    reg [2:0] err;
    reg       arb_lost;
    always @* begin
        err      = ERR_NONE;
        arb_lost = 1'b0;
        case (state)
            ST_SOF: begin
                if (rx) err = ERR_BIT;
            end
            ST_FRAME: begin
                if (transmitter) begin
                    if (~tx_int & rx) begin
                        err = ERR_BIT;
                    end else if (tx_int & ~rx) begin
                        if (is_stuff) begin
                            err = in_arb_s ? ERR_STUFF : ERR_BIT;
                        end else if (in_arb_r) begin
                            arb_lost = 1'b1;
                        end else begin
                            err = ERR_BIT;
                        end
                    end
                end else if (is_stuff & (rx == last_bit)) begin
                    err = ERR_STUFF;
                end
            end
            ST_CRCD: begin
                if (~rx) err = transmitter ? ERR_BIT : ERR_FORM;
            end
            ST_ACK: begin
                if (~tx_int & rx) begin
                    err = ERR_BIT;
                end else if (transmitter & rx) begin
                    err = ERR_ACK;
                end
            end
            ST_ACKD: begin
                if (~rx) begin
                    err = transmitter ? ERR_BIT : ERR_FORM;
                end else if (~transmitter & crc_err) begin
                    err = ERR_CRC;
                end
            end
            ST_EOF: begin
                if (~rx & transmitter) begin
                    err = ERR_BIT;
                end else if (~rx & (cnt != 4'd6)) begin
                    err = ERR_FORM;
                end
            end
            ST_EFLAG, ST_OFLAG: begin
                if (~tx_int & rx) err = ERR_BIT;
            end
            ST_EDELIM: begin
                if (~rx & (cnt != 4'd7)) err = ERR_FORM;
            end
            default: begin
                err = ERR_NONE;
            end
        endcase
    end

    wire err_any  = sp & (err != ERR_NONE);
    wire in_flag  = (state == ST_EFLAG) | (state == ST_OFLAG);
    wire ack_defer    = (err == ERR_ACK) & err_passive;
    wire stuff_exempt = (err == ERR_STUFF) & transmitter;

    // ----- start of frame ---------------------------------------------------
    wire need_susp = transmitter & err_passive;
    wire sof_idle  = (state == ST_IDLE) & ~rx;
    wire sof_inter = (state == ST_INTER) & (cnt == 4'd2) & ~rx;
    wire sof_susp  = (state == ST_SUSP) & ~rx;
    wire sof_own   = (state == ST_SOF) & ~rx;
    wire sof_any   = sof_idle | sof_inter | sof_susp | sof_own;
    wire sof_join  = (sof_idle & tx_go) | (sof_inter & tx_go & ~need_susp) | sof_own;

    // ----- overload ---------------------------------------------------------
    wire last_eof  = (state == ST_EOF) & (cnt == 4'd6);
    wire last_del  = (state == ST_EDELIM) & (cnt == 4'd7);
    wire ovl_req   = ovlen & fifo_full & ~transmitter & ~lom & (ovl_cnt != 2'd2);
    wire ovl_react = (last_eof & ~rx & ~transmitter) |
                     ((state == ST_INTER) & (cnt != 4'd2) & ~rx) |
                     (last_del & ~rx);
    wire ovl_own   = (last_eof | last_del) & rx & ovl_req;

    // ----- error counter strobes --------------------------------------------
    wire tec_inc_err  = err_any & transmitter & ~ack_defer & ~stuff_exempt;
    wire tec_inc_ackp = sp & (state == ST_EFLAG) & ack_pend & ~rx;
    wire dom8         = sp & (state == ST_EWAIT) & ~rx & (dom_cnt == 3'd7);
    wire rec_first    = sp & (state == ST_EWAIT) & ~rx & first_bit & ~is_ovl & ~transmitter;
    wire tec_inc8     = (tec_inc_err | tec_inc_ackp | (dom8 & transmitter)) & ~lom;
    wire rec_inc8     = ((err_any & ~transmitter & in_flag) | rec_first | (dom8 & ~transmitter)) & ~lom;
    wire rec_inc1     = err_any & ~transmitter & ~in_flag & ~lom;
    wire tx_ok        = sp & last_eof & transmitter & rx;
    wire rec_ok       = sp & (state == ST_ACK) & ~transmitter & ~tx_int & ~rx;
    wire recovered    = sp & (state == ST_INTEG) & busoff & rx &
                        (integ_cnt == 4'd10) & (rcv_cnt == 7'd127);
    wire go_busoff    = tec_inc8 & (tec >= 9'd248);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tec <= 9'd0;
            rec <= 8'd0;
        end else if (ec_wr) begin
            tec <= ec_tec;
            rec <= ec_rec;
        end else if (recovered) begin
            tec <= 9'd0;
            rec <= 8'd0;
        end else begin
            if (tec_inc8) begin
                tec <= tec + 9'd8;
            end else if (tx_ok & (tec != 9'd0)) begin
                tec <= tec - 9'd1;
            end
            if (rec_inc8) begin
                rec <= (rec > 8'd247) ? 8'd255 : (rec + 8'd8);
            end else if (rec_inc1) begin
                rec <= (rec == 8'd255) ? 8'd255 : (rec + 8'd1);
            end else if (rec_ok) begin
                if (rec > 8'd127) begin
                    rec <= 8'd119;
                end else if (rec != 8'd0) begin
                    rec <= rec - 8'd1;
                end
            end
        end
    end

    // ----- main state machine ----------------------------------------------
    // number of consecutive equal bits seen since the start of an error flag
    wire [3:0] eq_n = ((cnt == 4'd0) | (rx != last_bit)) ? 4'd1 : (cnt + 4'd1);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state       <= ST_INTEG;
            pos         <= 7'd0;
            cnt         <= 4'd0;
            same_cnt    <= 3'd0;
            last_bit    <= 1'b1;
            crc         <= 15'd0;
            crc_err     <= 1'b0;
            transmitter <= 1'b0;
            tx_act      <= 1'b0;
            tx_next     <= 1'b1;
            tx_int      <= 1'b1;
            is_ovl      <= 1'b0;
            ack_pend    <= 1'b0;
            first_bit   <= 1'b0;
            dom_cnt     <= 3'd0;
            integ_cnt   <= 4'd0;
            rcv_cnt     <= 7'd0;
            ovl_cnt     <= 2'd0;
            rx_id       <= 29'd0;
            rx_rtr      <= 1'b0;
            rx_ide      <= 1'b0;
            rx_dlc      <= 4'd0;
            rx_data     <= 64'd0;
        end else if (srst) begin
            // reset mode: off the bus, waiting to integrate
            state       <= ST_INTEG;
            cnt         <= 4'd0;
            transmitter <= 1'b0;
            tx_act      <= 1'b0;
            tx_next     <= 1'b1;
            tx_int      <= 1'b1;
            is_ovl      <= 1'b0;
            ack_pend    <= 1'b0;
            first_bit   <= 1'b0;
            dom_cnt     <= 3'd0;
            integ_cnt   <= 4'd0;
            rcv_cnt     <= 7'd0;
            ovl_cnt     <= 2'd0;
        end else if (go_busoff) begin
            // bus off: release the bus at once and start recovery
            state       <= ST_INTEG;
            transmitter <= 1'b0;
            tx_act      <= 1'b0;
            tx_next     <= 1'b1;
            tx_int      <= 1'b1;
            ack_pend    <= 1'b0;
            integ_cnt   <= 4'd0;
            rcv_cnt     <= 7'd0;
        end else begin
            if (bs) begin
                tx_int <= tx_next;
            end
            if (sp) begin
                if (err != ERR_NONE) begin
                    // any error: the error flag starts at the next bit
                    state    <= ST_EFLAG;
                    cnt      <= 4'd0;
                    tx_next  <= flag_passive;
                    tx_act   <= 1'b0;
                    ack_pend <= ack_defer;
                end else if (sof_any) begin
                    // start of frame sampled dominant
                    state       <= ST_FRAME;
                    pos         <= 7'd1;
                    same_cnt    <= 3'd1;
                    last_bit    <= 1'b0;
                    crc         <= 15'd0;
                    crc_err     <= 1'b0;
                    rx_id       <= 29'd0;
                    rx_rtr      <= 1'b0;
                    rx_ide      <= 1'b0;
                    rx_dlc      <= 4'd0;
                    rx_data     <= 64'd0;
                    transmitter <= sof_join;
                    tx_act      <= sof_join;
                    tx_next     <= sof_join ? tx_id[28] : 1'b1;
                    ovl_cnt     <= 2'd0;
                end else begin
                    case (state)
                        ST_INTEG: begin
                            if (~rx) begin
                                integ_cnt <= 4'd0;
                            end else if (integ_cnt == 4'd10) begin
                                integ_cnt <= 4'd0;
                                if (busoff) begin
                                    rcv_cnt <= rcv_cnt + 7'd1;
                                    if (rcv_cnt == 7'd127) begin
                                        state <= ST_IDLE;
                                    end
                                end else begin
                                    state <= ST_IDLE;
                                end
                            end else begin
                                integ_cnt <= integ_cnt + 4'd1;
                            end
                        end
                        ST_IDLE: begin
                            if (tx_go) begin
                                state       <= ST_SOF;
                                transmitter <= 1'b1;
                                tx_act      <= 1'b1;
                                tx_next     <= 1'b0;
                            end
                        end
                        ST_FRAME: begin
                            if (arb_lost) begin
                                transmitter <= 1'b0;
                                tx_act      <= 1'b0;
                            end
                            last_bit <= rx;
                            if (is_stuff) begin
                                same_cnt <= 3'd1;
                                if (past_crc) begin
                                    state <= ST_CRCD;
                                end
                            end else begin
                                same_cnt <= same_n;
                                crc      <= crc_n;
                                pos      <= pos_n;
                                if (pos <= 7'd11) begin
                                    rx_id[5'd29 - pos[4:0]] <= rx;
                                end else if (pos == 7'd12) begin
                                    rx_rtr <= rx;
                                end else if (pos == 7'd13) begin
                                    rx_ide <= rx;
                                end else if (pos <= 7'd31) begin
                                    rx_id[~pos[4:0]] <= rx;
                                end else if (pos == 7'd32) begin
                                    rx_rtr <= rx;
                                end else if ((pos >= 7'd35) & (pos <= 7'd38)) begin
                                    rx_dlc[2'd2 - pos[1:0]] <= rx;
                                end else if ((pos >= 7'd39) & (pos < rx_data_end)) begin
                                    rx_data[{rx_dpos[5:3], ~rx_dpos[2:0]}] <= rx;
                                end
                                if (last_crc_bit) begin
                                    crc_err <= (crc_n != 15'd0);
                                    if (~stuff_next) begin
                                        state <= ST_CRCD;
                                    end
                                end
                            end
                            tx_next <= (transmitter & ~arb_lost) ? tx_frame_next : 1'b1;
                        end
                        ST_CRCD: begin
                            state   <= ST_ACK;
                            tx_next <= ~((~transmitter & ~crc_err & ~lom) | (transmitter & lbm));
                        end
                        ST_ACK: begin
                            state   <= ST_ACKD;
                            tx_next <= 1'b1;
                        end
                        ST_ACKD: begin
                            state <= ST_EOF;
                            cnt   <= 4'd0;
                        end
                        ST_EOF: begin
                            if (cnt == 4'd6) begin
                                cnt <= 4'd0;
                                if (~rx) begin
                                    state   <= ST_OFLAG;
                                    tx_next <= lom;
                                end else if (ovl_req) begin
                                    state   <= ST_OFLAG;
                                    tx_next <= 1'b0;
                                    ovl_cnt <= ovl_cnt + 2'd1;
                                end else begin
                                    state <= ST_INTER;
                                end
                                if (rx) begin
                                    tx_act <= 1'b0;
                                end
                            end else begin
                                cnt <= cnt + 4'd1;
                            end
                        end
                        ST_INTER: begin
                            if (~rx) begin
                                state   <= ST_OFLAG;
                                cnt     <= 4'd0;
                                tx_next <= lom;
                            end else if (cnt == 4'd2) begin
                                cnt <= 4'd0;
                                if (need_susp) begin
                                    state       <= ST_SUSP;
                                    transmitter <= 1'b0;
                                end else if (tx_go) begin
                                    state       <= ST_SOF;
                                    transmitter <= 1'b1;
                                    tx_act      <= 1'b1;
                                    tx_next     <= 1'b0;
                                end else begin
                                    state       <= ST_IDLE;
                                    transmitter <= 1'b0;
                                end
                            end else begin
                                cnt <= cnt + 4'd1;
                            end
                        end
                        ST_SUSP: begin
                            if (cnt == 4'd7) begin
                                cnt <= 4'd0;
                                if (tx_go) begin
                                    state       <= ST_SOF;
                                    transmitter <= 1'b1;
                                    tx_act      <= 1'b1;
                                    tx_next     <= 1'b0;
                                end else begin
                                    state <= ST_IDLE;
                                end
                            end else begin
                                cnt <= cnt + 4'd1;
                            end
                        end
                        ST_EFLAG: begin
                            last_bit <= rx;
                            if (~rx) begin
                                ack_pend <= 1'b0;
                            end
                            if (eq_n == 4'd6) begin
                                state     <= ST_EWAIT;
                                cnt       <= 4'd0;
                                tx_next   <= 1'b1;
                                is_ovl    <= 1'b0;
                                ack_pend  <= 1'b0;
                                first_bit <= 1'b1;
                                dom_cnt   <= 3'd0;
                            end else begin
                                cnt <= eq_n;
                            end
                        end
                        ST_OFLAG: begin
                            if (cnt == 4'd5) begin
                                state     <= ST_EWAIT;
                                cnt       <= 4'd0;
                                tx_next   <= 1'b1;
                                is_ovl    <= 1'b1;
                                first_bit <= 1'b1;
                                dom_cnt   <= 3'd0;
                            end else begin
                                cnt <= cnt + 4'd1;
                            end
                        end
                        ST_EWAIT: begin
                            first_bit <= 1'b0;
                            if (~rx) begin
                                dom_cnt <= dom_cnt + 3'd1;
                            end else begin
                                state <= ST_EDELIM;
                                cnt   <= 4'd1;
                            end
                        end
                        ST_EDELIM: begin
                            if (cnt == 4'd7) begin
                                cnt <= 4'd0;
                                if (~rx) begin
                                    state   <= ST_OFLAG;
                                    tx_next <= lom;
                                end else if (ovl_req) begin
                                    state   <= ST_OFLAG;
                                    tx_next <= 1'b0;
                                    ovl_cnt <= ovl_cnt + 2'd1;
                                end else begin
                                    state <= ST_INTER;
                                end
                            end else begin
                                cnt <= cnt + 4'd1;
                            end
                        end
                        default: begin
                            state <= ST_INTEG;
                        end
                    endcase
                end
            end
        end
    end

    // ----- outputs ---------------------------------------------------------
    assign fstate   = state;
    assign hsync_en = (state == ST_INTEG) | (state == ST_IDLE) | (state == ST_SUSP) |
                      ((state == ST_INTER) & (cnt == 4'd2)) |
                      ((state == ST_SOF) & tx_int);

    assign ev_tx_ok    = tx_ok;
    assign ev_tx_fail  = sp & tx_act & ((err != ERR_NONE) | arb_lost);
    assign ev_busoff   = go_busoff;
    assign ev_rx_valid = sp & (state == ST_EOF) & rx &
                         ((~transmitter & (cnt == 4'd5)) | (transmitter & lbm & (cnt == 4'd6)));
    assign ev_arb_lost = sp & arb_lost;
    assign alc_pos     = pos[4:0] - 5'd1;
    assign ev_err      = err_any;
    assign err_code    = {transmitter, err};
    assign ev_ovl      = sp & (ovl_react | ovl_own);
endmodule

// ---------------------------------------------------------------------------
// One CAN channel: register file, transmit request handling, acceptance
// filter, receive FIFO, interrupt flags.
// ---------------------------------------------------------------------------
module gen_can_chan (
    clk,
    rst_n,
    wr,
    rd,
    addr,
    wdata,
    rdata,
    bus_in,
    tx_pin,
    irq
);
    input         clk;
    input         rst_n;
    input         wr;       // write transfer to this channel
    input         rd;       // read transfer from this channel
    input  [5:0]  addr;     // register word index
    input  [31:0] wdata;
    output [31:0] rdata;
    input         bus_in;   // shared bus level
    output        tx_pin;   // 1 = recessive
    output        irq;

    localparam A_MODE   = 6'd0;
    localparam A_CMD    = 6'd1;
    localparam A_STATUS = 6'd2;
    localparam A_BTR    = 6'd3;
    localparam A_ERRCNT = 6'd4;
    localparam A_ALC    = 6'd5;
    localparam A_INTF   = 6'd6;
    localparam A_INTE   = 6'd7;
    localparam A_ACODE  = 6'd8;
    localparam A_AMASK  = 6'd9;
    localparam A_TXID   = 6'd10;
    localparam A_TXDLC  = 6'd11;
    localparam A_TXD0   = 6'd12;
    localparam A_TXD1   = 6'd13;
    localparam A_RXID   = 6'd14;
    localparam A_RXDLC  = 6'd15;
    localparam A_RXD0   = 6'd16;
    localparam A_RXD1   = 6'd17;
    localparam A_ERRCAP = 6'd18;

    // ----- registers -------------------------------------------------------
    reg        rm;
    reg        lom;
    reg        lbm;
    reg        ovlen;
    reg [7:0]  brp;
    reg [2:0]  prop;
    reg [2:0]  ps1;
    reg [2:0]  ps2;
    reg [1:0]  sjw;
    reg [30:0] acode;
    reg [30:0] amask;
    reg [30:0] txid;
    reg [3:0]  txdlc;
    reg [31:0] txd0;
    reg [31:0] txd1;
    reg [9:0]  intf;
    reg [9:0]  inte;
    reg        txpend;
    reg        abtpend;
    reg [4:0]  alc_pos;
    reg        alc_valid;
    reg [3:0]  errcap;
    reg        ewarn_q;
    reg        epass_q;
    reg        boff_q;

    // ----- core wires ------------------------------------------------------
    wire        rx_s;
    wire        sp;
    wire        bs;
    wire        tx_int;
    wire        hsync_en;
    wire [3:0]  fstate;
    wire        transmitter;
    wire        tx_act;
    wire [8:0]  tec;
    wire [7:0]  rec;
    wire [6:0]  rcv_cnt;
    wire        ev_tx_ok;
    wire        ev_tx_fail;
    wire        ev_busoff;
    wire        ev_rx_valid;
    wire        ev_arb_lost;
    wire [4:0]  bsp_alc;
    wire        ev_err;
    wire [3:0]  err_code;
    wire        ev_ovl;
    wire [28:0] rx_id;
    wire        rx_rtr;
    wire        rx_ide;
    wire [3:0]  rx_dlc;
    wire [63:0] rx_data;
    wire [98:0] fifo_dout;
    wire [2:0]  fifo_level;

    // ----- write decode ----------------------------------------------------
    wire wr_mode   = wr & (addr == A_MODE);
    wire wr_cmd    = wr & (addr == A_CMD);
    wire wr_btr    = wr & (addr == A_BTR);
    wire wr_errcnt = wr & (addr == A_ERRCNT);
    wire wr_intf   = wr & (addr == A_INTF);
    wire wr_inte   = wr & (addr == A_INTE);
    wire wr_acode  = wr & (addr == A_ACODE);
    wire wr_amask  = wr & (addr == A_AMASK);
    wire wr_txid   = wr & (addr == A_TXID);
    wire wr_txdlc  = wr & (addr == A_TXDLC);
    wire wr_txd0   = wr & (addr == A_TXD0);
    wire wr_txd1   = wr & (addr == A_TXD1);
    wire rd_alc    = rd & (addr == A_ALC);

    // reset mode is in force on an edge if RM was 1 before it or is being set
    wire srst = rm | (wr_mode & wdata[0]);

    wire cmd_txreq = wr_cmd & wdata[0];
    wire cmd_abort = wr_cmd & wdata[1];
    wire cmd_rxrel = wr_cmd & wdata[2];

    // ----- status ----------------------------------------------------------
    wire boff  = tec[8];
    wire epass = (tec >= 9'd128) | (rec >= 8'd128);
    wire ewarn = (tec >= 9'd96) | (rec >= 8'd96);

    // ----- mode and bit timing registers -----------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rm    <= 1'b1;
            lom   <= 1'b0;
            lbm   <= 1'b0;
            ovlen <= 1'b0;
            brp   <= 8'd0;
            prop  <= 3'd3;
            ps1   <= 3'd1;
            ps2   <= 3'd1;
            sjw   <= 2'd0;
        end else begin
            if (wr_mode) begin
                rm <= wdata[0];
                if (rm) begin
                    lom   <= wdata[1];
                    lbm   <= wdata[2];
                    ovlen <= wdata[3];
                end
            end
            if (wr_btr & rm) begin
                brp  <= wdata[7:0];
                prop <= wdata[10:8];
                ps1  <= wdata[14:12];
                ps2  <= wdata[18:16];
                sjw  <= wdata[21:20];
            end
        end
    end

    // ----- filter, transmit buffer, interrupt enable -----------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            acode <= 31'd0;
            amask <= 31'd0;
            txid  <= 31'd0;
            txdlc <= 4'd0;
            txd0  <= 32'd0;
            txd1  <= 32'd0;
            inte  <= 10'd0;
        end else begin
            if (wr_acode) acode <= wdata[30:0];
            if (wr_amask) amask <= wdata[30:0];
            if (wr_inte)  inte  <= wdata[9:0];
            if (~txpend) begin
                if (wr_txid)  txid  <= wdata[30:0];
                if (wr_txdlc) txdlc <= wdata[3:0];
                if (wr_txd0)  txd0  <= wdata;
                if (wr_txd1)  txd1  <= wdata;
            end
        end
    end

    // ----- transmit request and abort --------------------------------------
    // An abort written on the edge of a start decision wins: the core does
    // not see the request on that edge.
    wire tx_req     = txpend & ~cmd_abort;
    wire abort_fail = ev_tx_fail & (abtpend | cmd_abort);
    wire abort_imm  = cmd_abort & txpend & ~tx_act;
    wire abort_done = ~ev_busoff & (abort_fail | abort_imm);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            txpend  <= 1'b0;
            abtpend <= 1'b0;
        end else if (srst | ev_busoff | ev_tx_ok | abort_fail | abort_imm) begin
            txpend  <= 1'b0;
            abtpend <= 1'b0;
        end else begin
            if (cmd_txreq & ~txpend & ~boff) begin
                txpend <= 1'b1;
            end
            if (cmd_abort & txpend & tx_act) begin
                abtpend <= 1'b1;
            end
        end
    end

    // ----- acceptance filter and receive FIFO ------------------------------
    wire [30:0] rx_word   = {rx_ide, rx_rtr, rx_id};
    wire        accept    = (((rx_word ^ acode) & amask) == 31'd0);
    wire        store     = ev_rx_valid & accept;
    wire        fifo_full = (fifo_level == 3'd4);
    wire        fifo_push = store & ~fifo_full;
    wire        overrun   = store & fifo_full;
    wire        rx_ne     = (fifo_level != 3'd0);

    gen_can_fifo u_fifo (
        .clk   (clk),
        .rst_n (rst_n),
        .push  (fifo_push),
        .pop   (cmd_rxrel),
        .din   ({rx_dlc, rx_ide, rx_rtr, rx_id, rx_data}),
        .dout  (fifo_dout),
        .level (fifo_level)
    );

    // ----- arbitration lost capture, error capture -------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            alc_pos   <= 5'd0;
            alc_valid <= 1'b0;
            errcap    <= 4'd0;
        end else begin
            if (ev_arb_lost) begin
                alc_pos   <= bsp_alc;
                alc_valid <= 1'b1;
            end else if (rd_alc) begin
                alc_valid <= 1'b0;
            end
            if (ev_err) begin
                errcap <= err_code;
            end
        end
    end

    // ----- interrupt flags -------------------------------------------------
    wire ewi = (ewarn != ewarn_q);
    wire epi = (epass != epass_q);
    wire boi = (boff != boff_q);

    wire [9:0] intf_set = {ev_ovl, abort_done, boi, epi, ewi,
                           ev_arb_lost, overrun, ev_err, ev_tx_ok, fifo_push};
    wire [9:0] intf_clr = wr_intf ? wdata[9:0] : 10'd0;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            intf    <= 10'd0;
            ewarn_q <= 1'b0;
            epass_q <= 1'b0;
            boff_q  <= 1'b0;
        end else begin
            intf    <= (intf & ~intf_clr) | intf_set;
            ewarn_q <= ewarn;
            epass_q <= epass;
            boff_q  <= boff;
        end
    end

    assign irq = |(intf & inte);

    // ----- core ------------------------------------------------------------
    gen_can_sync u_sync (
        .clk   (clk),
        .rst_n (rst_n),
        .d     (lbm ? tx_int : bus_in),
        .q     (rx_s)
    );

    gen_can_btl u_btl (
        .clk      (clk),
        .rst_n    (rst_n),
        .srst     (srst),
        .brp      (brp),
        .prop     (prop),
        .ps1      (ps1),
        .ps2      (ps2),
        .sjw      (sjw),
        .rx       (rx_s),
        .hsync_en (hsync_en),
        .tx_dom   (~tx_int),
        .sp       (sp),
        .bs       (bs)
    );

    gen_can_bsp u_bsp (
        .clk         (clk),
        .rst_n       (rst_n),
        .srst        (srst),
        .lom         (lom),
        .lbm         (lbm),
        .ovlen       (ovlen),
        .sp          (sp),
        .bs          (bs),
        .rx          (rx_s),
        .tx_req      (tx_req),
        .tx_id       (txid),
        .tx_dlc      (txdlc),
        .tx_data     ({txd1, txd0}),
        .fifo_full   (fifo_full),
        .ec_wr       (wr_errcnt & rm),
        .ec_tec      (wdata[8:0]),
        .ec_rec      (wdata[23:16]),
        .tx_int      (tx_int),
        .hsync_en    (hsync_en),
        .fstate      (fstate),
        .transmitter (transmitter),
        .tx_act      (tx_act),
        .tec         (tec),
        .rec         (rec),
        .rcv_cnt     (rcv_cnt),
        .ev_tx_ok    (ev_tx_ok),
        .ev_tx_fail  (ev_tx_fail),
        .ev_busoff   (ev_busoff),
        .ev_rx_valid (ev_rx_valid),
        .ev_arb_lost (ev_arb_lost),
        .alc_pos     (bsp_alc),
        .ev_err      (ev_err),
        .err_code    (err_code),
        .ev_ovl      (ev_ovl),
        .rx_id       (rx_id),
        .rx_rtr      (rx_rtr),
        .rx_ide      (rx_ide),
        .rx_dlc      (rx_dlc),
        .rx_data     (rx_data)
    );

    // in loopback mode the pin stays recessive
    assign tx_pin = tx_int | lbm;

    // ----- read data -------------------------------------------------------
    wire [31:0] status = {12'd0, fstate,
                          1'b0, fifo_level,
                          1'b0, boff, epass, ewarn,
                          rx_s, (fstate == 4'd1), transmitter, tx_act,
                          abtpend, txpend, fifo_full, rx_ne};

    reg [31:0] rdata_r;
    always @* begin
        case (addr)
            A_MODE:   rdata_r = {28'd0, ovlen, lbm, lom, rm};
            A_STATUS: rdata_r = status;
            A_BTR:    rdata_r = {10'd0, sjw, 1'b0, ps2, 1'b0, ps1, 1'b0, prop, brp};
            A_ERRCNT: rdata_r = {1'b0, rcv_cnt, rec, 7'd0, tec};
            A_ALC:    rdata_r = {24'd0, alc_valid, 2'd0, alc_pos};
            A_INTF:   rdata_r = {22'd0, intf};
            A_INTE:   rdata_r = {22'd0, inte};
            A_ACODE:  rdata_r = {1'b0, acode};
            A_AMASK:  rdata_r = {1'b0, amask};
            A_TXID:   rdata_r = {1'b0, txid};
            A_TXDLC:  rdata_r = {28'd0, txdlc};
            A_TXD0:   rdata_r = txd0;
            A_TXD1:   rdata_r = txd1;
            A_RXID:   rdata_r = rx_ne ? {1'b0, fifo_dout[94:64]} : 32'd0;
            A_RXDLC:  rdata_r = rx_ne ? {28'd0, fifo_dout[98:95]} : 32'd0;
            A_RXD0:   rdata_r = rx_ne ? fifo_dout[31:0] : 32'd0;
            A_RXD1:   rdata_r = rx_ne ? fifo_dout[63:32] : 32'd0;
            A_ERRCAP: rdata_r = {28'd0, errcap};
            default:  rdata_r = 32'd0;
        endcase
    end

    assign rdata = rdata_r;
endmodule

// ---------------------------------------------------------------------------
// Top level: APB3 slave, two channels, the shared wired-AND bus.
//
// Address map (PADDR[11:0]; PADDR[31:12] and PADDR[1:0] are ignored):
//   0x000-0x0FF  channel 0
//   0x100-0x1FF  channel 1
//   0x200        GINT     per-channel interrupt request
//   0x204        VERSION
// ---------------------------------------------------------------------------
module gen_can (
    PCLK,
    PRESETn,
    PSEL,
    PENABLE,
    PWRITE,
    PADDR,
    PWDATA,
    PRDATA,
    PREADY,
    IRQ,
    can0_tx_o,
    can1_tx_o,
    can_rx_i
);
    input         PCLK;
    input         PRESETn;
    input         PSEL;
    input         PENABLE;
    input         PWRITE;
    input  [31:0] PADDR;
    input  [31:0] PWDATA;
    output [31:0] PRDATA;
    output        PREADY;
    output        IRQ;
    output        can0_tx_o;
    output        can1_tx_o;
    input         can_rx_i;

    localparam VERSION = 32'h43414E32;

    wire        xfer   = PSEL & PENABLE;
    wire        wr     = xfer & PWRITE;
    wire        rd     = xfer & ~PWRITE;
    wire [3:0]  blk    = PADDR[11:8];
    wire [5:0]  word   = PADDR[7:2];
    wire        sel_c0 = (blk == 4'd0);
    wire        sel_c1 = (blk == 4'd1);
    wire        sel_g  = (blk == 4'd2);

    wire [31:0] rdata0;
    wire [31:0] rdata1;
    wire        irq0;
    wire        irq1;
    wire        tx0;
    wire        tx1;

    // the shared bus: dominant (0) wins
    wire bus = tx0 & tx1 & can_rx_i;

    gen_can_chan u_ch0 (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .wr     (wr & sel_c0),
        .rd     (rd & sel_c0),
        .addr   (word),
        .wdata  (PWDATA),
        .rdata  (rdata0),
        .bus_in (bus),
        .tx_pin (tx0),
        .irq    (irq0)
    );

    gen_can_chan u_ch1 (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .wr     (wr & sel_c1),
        .rd     (rd & sel_c1),
        .addr   (word),
        .wdata  (PWDATA),
        .rdata  (rdata1),
        .bus_in (bus),
        .tx_pin (tx1),
        .irq    (irq1)
    );

    // global registers
    reg [31:0] rdata_g;
    always @* begin
        case (word)
            6'd0:    rdata_g = {30'd0, irq1, irq0};
            6'd1:    rdata_g = VERSION;
            default: rdata_g = 32'd0;
        endcase
    end

    reg irq_q;
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            irq_q <= 1'b0;
        end else begin
            irq_q <= irq0 | irq1;
        end
    end

    assign PRDATA    = sel_c0 ? rdata0 :
                       sel_c1 ? rdata1 :
                       sel_g  ? rdata_g : 32'd0;
    assign PREADY    = 1'b1;
    assign IRQ       = irq_q;
    assign can0_tx_o = tx0;
    assign can1_tx_o = tx1;
endmodule
