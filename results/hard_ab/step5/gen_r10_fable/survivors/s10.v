//------------------------------------------------------------------------------
// gen_r10_fable.v
//
// gen_lin : LIN responder (slave) node controller with an APB3 register port.
//
// Modules in this file
//   gen_lin         top level: APB registers, buffers, interrupt flags
//   gen_lin_line    input synchronizer, glitch filter, dominant-time counter
//   gen_lin_rx      byte receiver (start bit, 8 data bits, stop bit)
//   gen_lin_lookup  identifier parity check and response-table lookup
//   gen_lin_csum    one step of the LIN checksum (add with end-around carry)
//   gen_lin_frame   frame sequencer: break, sync measurement, header,
//                   response transmit / receive, timeouts, sleep, wake-up
//
// One clock (PCLK), one asynchronous active-low reset (PRESETn).
// The LIN bus is a wired-AND line.  lin_rx_i is the level of the bus and
// lin_tx_o is this node's own drive (0 = dominant).  The node evaluates
// lin_rx_i AND lin_tx_o, so it always hears what it drives itself.
//------------------------------------------------------------------------------

//------------------------------------------------------------------------------
// gen_lin_line
//   Two-stage synchronizer, programmable glitch filter, falling-edge detector
//   and a counter of consecutive dominant cycles with two compare outputs
//   (break threshold and wake-up threshold).
//------------------------------------------------------------------------------
module gen_lin_line (
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        lin_rx_i,      // bus level
    input  wire        drive_i,       // own drive, 0 = dominant
    input  wire [3:0]  flt_len_i,     // glitch filter length
    input  wire [11:0] brk_len_i,     // break threshold
    input  wire [11:0] wake_len_i,    // wake-up threshold
    output wire        line_o,        // filtered line level
    output wire        fall_o,        // filtered line fell (one cycle)
    output wire        brk_hit_o,     // dominant time equals break threshold
    output wire        wake_hit_o     // dominant time equals wake-up threshold
);

    wire        bus_and;
    reg         sync1;
    reg         sync2;
    reg         line_f;
    reg         line_fd;
    reg  [3:0]  flt_cnt;
    reg  [12:0] dom_cnt;

    // The node judges the AND of the bus and its own drive.
    assign bus_and = lin_rx_i & drive_i;

    // Two-stage synchronizer, recessive after reset.
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            sync1 <= 1'b1;
            sync2 <= 1'b1;
        end else begin
            sync1 <= bus_and;
            sync2 <= sync1;
        end
    end

    // Glitch filter: the filtered level follows the synchronized level only
    // after it has been different for flt_len_i + 1 consecutive cycles.
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            line_f  <= 1'b1;
            flt_cnt <= 4'd0;
        end else if (sync2 == line_f) begin
            flt_cnt <= 4'd0;
        end else if (flt_cnt == flt_len_i) begin
            line_f  <= sync2;
            flt_cnt <= 4'd0;
        end else begin
            flt_cnt <= flt_cnt + 4'd1;
        end
    end

    // Previous filtered level and the dominant-time counter.  The counter is
    // cleared whenever the filtered line is recessive and stops at 4096.
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            line_fd <= 1'b1;
            dom_cnt <= 13'd0;
        end else begin
            line_fd <= line_f;
            if (line_f) begin
                dom_cnt <= 13'd0;
            end else if (!dom_cnt[12]) begin
                dom_cnt <= dom_cnt + 13'd1;
            end
        end
    end

    assign line_o     = line_f;
    assign fall_o     = line_fd & ~line_f;
    assign brk_hit_o  = ~line_f & (dom_cnt == {1'b0, brk_len_i});
    assign wake_hit_o = ~line_f & (dom_cnt == {1'b0, wake_len_i});

endmodule

//------------------------------------------------------------------------------
// gen_lin_rx
//   Byte receiver.  While armed and idle it waits for a falling edge of the
//   filtered line, latches the bit time, and samples the start bit, 8 data
//   bits (LSB first) and the stop bit in the middle of each bit.  The byte
//   event is raised in the cycle in which the stop bit is sampled.
//------------------------------------------------------------------------------
module gen_lin_rx (
    input  wire       PCLK,
    input  wire       PRESETn,
    input  wire       arm_i,         // receiver enabled by the frame sequencer
    input  wire       line_i,        // filtered line level
    input  wire       fall_i,        // filtered line fell
    input  wire [7:0] baud_i,        // bit time in PCLK cycles
    output wire       byte_ev_o,     // stop bit is being sampled
    output wire [7:0] byte_o,        // received data bits
    output wire       ferr_o         // stop bit is dominant
);

    reg        busy;
    reg  [7:0] bt;        // bit time latched at the start edge
    reg  [7:0] ph;        // cycle number inside the current bit
    reg  [3:0] bi;        // bit number: 0 start, 1..8 data, 9 stop
    reg  [7:0] sh;        // data shift register

    wire [7:0] bt_last;
    wire [7:0] bt_half;
    wire       at_sample;
    wire       at_end;

    assign bt_last   = bt - 8'd1;
    assign bt_half   = {1'b0, bt[7:1]};
    assign at_sample = busy & (ph == bt_half);
    assign at_end    = busy & (ph == bt_last);

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            busy <= 1'b0;
            bt   <= 8'd0;
            ph   <= 8'd0;
            bi   <= 4'd0;
            sh   <= 8'd0;
        end else if (!arm_i) begin
            busy <= 1'b0;
        end else if (!busy) begin
            if (fall_i) begin
                busy <= 1'b1;
                bt   <= baud_i;
                ph   <= 8'd0;
                bi   <= 4'd0;
            end
        end else begin
            if (at_end) begin
                ph <= 8'd0;
                bi <= bi + 4'd1;
            end else begin
                ph <= ph + 8'd1;
            end
            if (at_sample) begin
                if (bi == 4'd0) begin
                    // start bit must still be dominant, else it was a glitch
                    if (line_i) begin
                        busy <= 1'b0;
                    end
                end else if (bi == 4'd9) begin
                    busy <= 1'b0;
                end else begin
                    sh <= {line_i, sh[7:1]};
                end
            end
        end
    end

    assign byte_ev_o = arm_i & at_sample & (bi == 4'd9);
    assign byte_o    = sh;
    assign ferr_o    = ~line_i;

endmodule

//------------------------------------------------------------------------------
// gen_lin_lookup
//   Checks the two parity bits of a protected identifier and looks the 6-bit
//   identifier up in the 8-entry response table.  The lowest-numbered entry
//   that is in use (publish or subscribe) and carries the identifier wins.
//
//   Table entry layout: [5:0] identifier, [7:6] mode (01 subscribe,
//   10 publish, 00 and 11 unused), [10:8] data length - 1, [11] enhanced
//   checksum.  Identifiers 0x3C and 0x3D always use the classic checksum.
//------------------------------------------------------------------------------
module gen_lin_lookup (
    input  wire [7:0]  pid_i,
    input  wire [11:0] ent0_i,
    input  wire [11:0] ent1_i,
    input  wire [11:0] ent2_i,
    input  wire [11:0] ent3_i,
    input  wire [11:0] ent4_i,
    input  wire [11:0] ent5_i,
    input  wire [11:0] ent6_i,
    input  wire [11:0] ent7_i,
    output wire        par_ok_o,
    output wire        hit_o,
    output wire [2:0]  idx_o,
    output wire        pub_o,
    output wire [2:0]  dlen_o,
    output wire        enh_o
);

    wire        p0;
    wire        p1;
    wire [7:0]  hit;
    wire        diag_id;
    reg  [2:0]  idx;
    reg  [11:0] sel;

    // P0 = ID0 ^ ID1 ^ ID2 ^ ID4, P1 = ~(ID1 ^ ID3 ^ ID4 ^ ID5)
    assign p0 = pid_i[0] ^ pid_i[1] ^ pid_i[2] ^ pid_i[4];
    assign p1 = ~(pid_i[1] ^ pid_i[3] ^ pid_i[4] ^ pid_i[5]);
    assign par_ok_o = (pid_i[6] == p0) & (pid_i[7] == p1);

    assign hit[0] = (ent0_i[5:0] == pid_i[5:0]) & (ent0_i[7] ^ ent0_i[6]);
    assign hit[1] = (ent1_i[5:0] == pid_i[5:0]) & (ent1_i[7] ^ ent1_i[6]);
    assign hit[2] = (ent2_i[5:0] == pid_i[5:0]) & (ent2_i[7] ^ ent2_i[6]);
    assign hit[3] = (ent3_i[5:0] == pid_i[5:0]) & (ent3_i[7] ^ ent3_i[6]);
    assign hit[4] = (ent4_i[5:0] == pid_i[5:0]) & (ent4_i[7] ^ ent4_i[6]);
    assign hit[5] = (ent5_i[5:0] == pid_i[5:0]) & (ent5_i[7] ^ ent5_i[6]);
    assign hit[6] = (ent6_i[5:0] == pid_i[5:0]) & (ent6_i[7] ^ ent6_i[6]);
    assign hit[7] = (ent7_i[5:0] == pid_i[5:0]) & (ent7_i[7] ^ ent7_i[6]);

    // Priority encoder, entry 0 first.
    always @* begin
        if (hit[0]) begin
            idx = 3'd0;
            sel = ent0_i;
        end else if (hit[1]) begin
            idx = 3'd1;
            sel = ent1_i;
        end else if (hit[2]) begin
            idx = 3'd2;
            sel = ent2_i;
        end else if (hit[3]) begin
            idx = 3'd3;
            sel = ent3_i;
        end else if (hit[4]) begin
            idx = 3'd4;
            sel = ent4_i;
        end else if (hit[5]) begin
            idx = 3'd5;
            sel = ent5_i;
        end else if (hit[6]) begin
            idx = 3'd6;
            sel = ent6_i;
        end else begin
            idx = 3'd7;
            sel = ent7_i;
        end
    end

    assign diag_id = (pid_i[5:0] == 6'h3C) | (pid_i[5:0] == 6'h3D);

    assign hit_o  = (hit != 8'd0);
    assign idx_o  = idx;
    assign pub_o  = sel[7];
    assign dlen_o = sel[10:8];
    assign enh_o  = sel[11] & ~diag_id;

endmodule

//------------------------------------------------------------------------------
// gen_lin_csum
//   One checksum step: 8-bit add with the carry added back in.
//------------------------------------------------------------------------------
module gen_lin_csum (
    input  wire [7:0] acc_i,
    input  wire [7:0] byte_i,
    output wire [7:0] acc_o
);

    wire [8:0] sum;

    assign sum   = {1'b0, acc_i} + {1'b0, byte_i};
    assign acc_o = sum[7:0] + {7'd0, sum[8]};

endmodule

//------------------------------------------------------------------------------
// gen_lin_frame
//   Frame sequencer.
//
//   IDLE   -> BREAK   dominant time reaches the break threshold
//   BREAK  -> SYNC    line returns to recessive
//   SYNC   -> PID     five falling edges measured, bit time valid
//   PID    -> RXDATA  identifier matches a subscribe entry
//   PID    -> RSPACE  identifier matches a publish entry, data armed
//   RSPACE -> TXDATA -> TXCSUM -> IDLE
//   RXDATA -> RXCSUM -> IDLE (or SLEEP on a go-to-sleep command)
//   SLEEP  -> IDLE    dominant time reaches the wake-up threshold
//
//   Also holds the transmit bit engine with read-back check and the wake-up
//   pulse generator.
//------------------------------------------------------------------------------
module gen_lin_frame (
    input  wire        PCLK,
    input  wire        PRESETn,
    // configuration
    input  wire        en_i,
    input  wire        aben_i,
    input  wire        aslp_i,
    input  wire [7:0]  baud_i,
    input  wire [3:0]  rsp_i,
    input  wire [4:0]  rtob_i,
    input  wire [13:0] hto_i,
    input  wire [11:0] wuplen_i,
    // commands, valid during the APB write cycle
    input  wire        cmd_abort_i,
    input  wire        cmd_sleep_i,
    input  wire        cmd_wup_i,
    // line
    input  wire        line_i,
    input  wire        fall_i,
    input  wire        brk_hit_i,
    input  wire        wake_hit_i,
    // byte receiver
    output wire        rx_arm_o,
    input  wire        rx_ev_i,
    input  wire [7:0]  rx_byte_i,
    input  wire        rx_ferr_i,
    // table lookup of the byte on rx_byte_i
    input  wire        par_ok_i,
    input  wire        hit_i,
    input  wire [2:0]  idx_i,
    input  wire        pub_i,
    input  wire [2:0]  dlen_i,
    input  wire        enh_i,
    // transmit buffer
    input  wire        txrdy_i,
    input  wire [63:0] txbuf_i,
    // status
    output wire        lin_tx_o,
    output wire [3:0]  state_o,
    output wire        wup_act_o,
    output wire [3:0]  bcnt_o,
    output wire [2:0]  cur_ent_o,
    output wire [2:0]  cur_dlen_o,
    output wire [5:0]  cur_id_o,
    output wire [63:0] asm_o,
    // register updates
    output wire        baud_ld_o,
    output wire [7:0]  baud_val_o,
    output wire        syncm_ld_o,
    output wire [10:0] syncm_val_o,
    output wire        pid_ld_o,
    output wire        tx_start_o,
    output wire        rx_good_o,
    // events, one cycle each
    output wire        ev_brk_o,
    output wire        ev_hdr_o,
    output wire        ev_txdone_o,
    output wire        ev_syncerr_o,
    output wire        ev_parerr_o,
    output wire        ev_framerr_o,
    output wire        ev_csumerr_o,
    output wire        ev_biterr_o,
    output wire        ev_hto_o,
    output wire        ev_rto_o,
    output wire        ev_noresp_o,
    output wire        ev_txmiss_o,
    output wire        ev_slpcmd_o,
    output wire        ev_wake_o,
    output wire        ev_fabt_o
);

    localparam [3:0] S_IDLE   = 4'd0;
    localparam [3:0] S_BREAK  = 4'd1;
    localparam [3:0] S_SYNC   = 4'd2;
    localparam [3:0] S_PID    = 4'd3;
    localparam [3:0] S_RSPACE = 4'd4;
    localparam [3:0] S_TXDATA = 4'd5;
    localparam [3:0] S_TXCSUM = 4'd6;
    localparam [3:0] S_RXDATA = 4'd7;
    localparam [3:0] S_RXCSUM = 4'd8;
    localparam [3:0] S_SLEEP  = 4'd9;

    // state registers and their next values
    reg  [3:0]  st;
    reg  [3:0]  st_n;
    reg         txbit;
    reg         txbit_n;
    reg  [13:0] hto_t;
    reg  [13:0] hto_t_n;
    reg  [2:0]  ecnt;
    reg  [2:0]  ecnt_n;
    reg  [10:0] mcnt;
    reg  [10:0] mcnt_n;
    reg  [10:0] mhalf;
    reg  [10:0] mhalf_n;
    reg  [7:0]  tkph;
    reg  [7:0]  tkph_n;
    reg  [3:0]  wsp;
    reg  [3:0]  wsp_n;
    reg  [8:0]  rto_t;
    reg  [8:0]  rto_t_n;
    reg  [2:0]  cur_ent;
    reg  [2:0]  cur_ent_n;
    reg  [2:0]  cur_dlen;
    reg  [2:0]  cur_dlen_n;
    reg  [5:0]  cur_id;
    reg  [5:0]  cur_id_n;
    reg  [3:0]  bidx;
    reg  [3:0]  bidx_n;
    reg  [7:0]  acc;
    reg  [7:0]  acc_n;
    reg  [63:0] asm;
    reg  [63:0] asm_n;
    reg  [7:0]  txbt;
    reg  [7:0]  txbt_n;
    reg  [7:0]  txph;
    reg  [7:0]  txph_n;
    reg  [3:0]  txbi;
    reg  [3:0]  txbi_n;
    reg  [7:0]  txsh;
    reg  [7:0]  txsh_n;

    // wake-up pulse generator
    reg         wup_act;
    reg  [11:0] wup_cnt;

    // combinational strobes
    reg         baud_ld;
    reg         syncm_ld;
    reg         pid_ld;
    reg         tx_start;
    reg         rx_good;
    reg         ev_brk;
    reg         ev_hdr;
    reg         ev_txdone;
    reg         ev_syncerr;
    reg         ev_parerr;
    reg         ev_framerr;
    reg         ev_csumerr;
    reg         ev_biterr;
    reg         ev_hto;
    reg         ev_rto;
    reg         ev_noresp;
    reg         ev_txmiss;
    reg         ev_slpcmd;
    reg         ev_wake;
    reg         ev_fabt;

    // sync field arithmetic
    wire [11:0] m_sum;
    wire [8:0]  m_bt;
    wire [11:0] m_ext;
    wire [11:0] m_dbl;
    wire [11:0] m_diff;
    wire [11:0] m_tol;
    wire        m_valid;

    // bit-time helpers
    wire [7:0]  baud_last;
    wire        tk_tick;
    wire [7:0]  txbt_last;
    wire        tx_bit_end;
    wire        hto_run;
    wire        hto_exp;
    wire        rto_exp;

    // response helpers
    wire [3:0]  nbytes;
    wire [8:0]  rto_load;
    wire [2:0]  ld_idx;
    reg  [7:0]  tx_ld_byte;
    wire [7:0]  csum_in;
    wire [7:0]  csum_next;
    wire [7:0]  acc_inv;
    wire        last_byte;

    //--------------------------------------------------------------------------
    // Sync field: mcnt is the distance from the first falling edge, mhalf the
    // distance of the third one.  The bit time is the distance of the fifth
    // falling edge divided by 8, rounded to nearest.  The field is accepted
    // when the bit time is 8..255 and both halves agree within 1/16.
    //--------------------------------------------------------------------------
    assign m_sum   = {1'b0, mcnt} + 12'd4;
    assign m_bt    = m_sum[11:3];
    assign m_ext   = {1'b0, mcnt};
    assign m_dbl   = {mhalf, 1'b0};
    assign m_diff  = (m_ext >= m_dbl) ? (m_ext - m_dbl) : (m_dbl - m_ext);
    assign m_tol   = {5'd0, mcnt[10:4]};
    assign m_valid = (m_bt >= 9'd8) & (m_bt <= 9'd255) & (m_diff <= m_tol);

    //--------------------------------------------------------------------------
    // Timing helpers
    //--------------------------------------------------------------------------
    assign baud_last  = baud_i - 8'd1;
    assign tk_tick    = (tkph == baud_last);
    assign txbt_last  = txbt - 8'd1;
    assign tx_bit_end = (txph == txbt_last);
    assign hto_run    = (hto_t != 14'd0);
    assign hto_exp    = (hto_t == 14'd1);
    assign rto_exp    = tk_tick & (rto_t == 9'd1);

    //--------------------------------------------------------------------------
    // Response helpers
    //--------------------------------------------------------------------------
    // response time limit: rtob bit times for every byte, checksum included
    assign nbytes   = {1'b0, dlen_i} + 4'd2;
    assign rto_load = {4'd0, rtob_i} * {5'd0, nbytes};

    // transmit byte that is loaded next: byte 0 at the end of the response
    // space, otherwise the byte after the one that is finishing
    assign ld_idx = (st == S_RSPACE) ? 3'd0 : (bidx[2:0] + 3'd1);

    always @* begin
        case (ld_idx)
            3'd0:    tx_ld_byte = txbuf_i[7:0];
            3'd1:    tx_ld_byte = txbuf_i[15:8];
            3'd2:    tx_ld_byte = txbuf_i[23:16];
            3'd3:    tx_ld_byte = txbuf_i[31:24];
            3'd4:    tx_ld_byte = txbuf_i[39:32];
            3'd5:    tx_ld_byte = txbuf_i[47:40];
            3'd6:    tx_ld_byte = txbuf_i[55:48];
            default: tx_ld_byte = txbuf_i[63:56];
        endcase
    end

    assign csum_in   = (st == S_RXDATA) ? rx_byte_i : tx_ld_byte;
    assign acc_inv   = ~acc;
    assign last_byte = (bidx[2:0] == cur_dlen);

    gen_lin_csum u_csum (
        .acc_i  (acc),
        .byte_i (csum_in),
        .acc_o  (csum_next)
    );

    //--------------------------------------------------------------------------
    // Next-state logic
    //--------------------------------------------------------------------------
    always @* begin
        st_n       = st;
        txbit_n    = txbit;
        hto_t_n    = hto_t;
        ecnt_n     = ecnt;
        mcnt_n     = mcnt;
        mhalf_n    = mhalf;
        tkph_n     = tkph;
        wsp_n      = wsp;
        rto_t_n    = rto_t;
        cur_ent_n  = cur_ent;
        cur_dlen_n = cur_dlen;
        cur_id_n   = cur_id;
        bidx_n     = bidx;
        acc_n      = acc;
        asm_n      = asm;
        txbt_n     = txbt;
        txph_n     = txph;
        txbi_n     = txbi;
        txsh_n     = txsh;

        baud_ld    = 1'b0;
        syncm_ld   = 1'b0;
        pid_ld     = 1'b0;
        tx_start   = 1'b0;
        rx_good    = 1'b0;
        ev_brk     = 1'b0;
        ev_hdr     = 1'b0;
        ev_txdone  = 1'b0;
        ev_syncerr = 1'b0;
        ev_parerr  = 1'b0;
        ev_framerr = 1'b0;
        ev_csumerr = 1'b0;
        ev_biterr  = 1'b0;
        ev_hto     = 1'b0;
        ev_rto     = 1'b0;
        ev_noresp  = 1'b0;
        ev_txmiss  = 1'b0;
        ev_slpcmd  = 1'b0;
        ev_wake    = 1'b0;
        ev_fabt    = 1'b0;

        if (!en_i) begin
            // disabled: sequencer idle, line released
            st_n    = S_IDLE;
            txbit_n = 1'b1;
        end else if (st == S_SLEEP) begin
            // asleep: only a wake-up pulse is recognised
            if (wake_hit_i) begin
                st_n    = S_IDLE;
                ev_wake = 1'b1;
            end
        end else if (cmd_sleep_i) begin
            st_n    = S_SLEEP;
            txbit_n = 1'b1;
        end else if (cmd_abort_i) begin
            st_n    = S_IDLE;
            txbit_n = 1'b1;
        end else if (brk_hit_i) begin
            // a break always starts a new header
            st_n    = S_BREAK;
            txbit_n = 1'b1;
            hto_t_n = hto_i;
            ev_brk  = 1'b1;
            ev_fabt = (st != S_IDLE);
        end else begin
            case (st)
                //--------------------------------------------------------------
                S_BREAK: begin
                    if (hto_run) begin
                        hto_t_n = hto_t - 14'd1;
                    end
                    if (hto_exp) begin
                        st_n   = S_IDLE;
                        ev_hto = 1'b1;
                    end else if (line_i) begin
                        st_n   = S_SYNC;
                        ecnt_n = 3'd0;
                    end
                end
                //--------------------------------------------------------------
                S_SYNC: begin
                    if (hto_run) begin
                        hto_t_n = hto_t - 14'd1;
                    end
                    if ((ecnt != 3'd0) && (mcnt != 11'd2047)) begin
                        mcnt_n = mcnt + 11'd1;
                    end
                    if (hto_exp) begin
                        st_n   = S_IDLE;
                        ev_hto = 1'b1;
                    end else if (fall_i) begin
                        if (ecnt == 3'd0) begin
                            ecnt_n = 3'd1;
                            mcnt_n = 11'd1;
                        end else if (ecnt != 3'd4) begin
                            ecnt_n = ecnt + 3'd1;
                            if (ecnt == 3'd2) begin
                                mhalf_n = mcnt;
                            end
                        end else begin
                            // fifth falling edge: measurement complete
                            syncm_ld = 1'b1;
                            if (m_valid) begin
                                st_n    = S_PID;
                                baud_ld = aben_i;
                            end else begin
                                st_n       = S_IDLE;
                                ev_syncerr = 1'b1;
                            end
                        end
                    end
                end
                //--------------------------------------------------------------
                S_PID: begin
                    if (hto_run) begin
                        hto_t_n = hto_t - 14'd1;
                    end
                    if (hto_exp) begin
                        st_n   = S_IDLE;
                        ev_hto = 1'b1;
                    end else if (rx_ev_i) begin
                        pid_ld = 1'b1;
                        if (rx_ferr_i) begin
                            st_n       = S_IDLE;
                            ev_framerr = 1'b1;
                        end else if (!par_ok_i) begin
                            st_n      = S_IDLE;
                            ev_parerr = 1'b1;
                        end else begin
                            ev_hdr = 1'b1;
                            if (!hit_i) begin
                                st_n = S_IDLE;
                            end else begin
                                cur_ent_n  = idx_i;
                                cur_dlen_n = dlen_i;
                                cur_id_n   = rx_byte_i[5:0];
                                bidx_n     = 4'd0;
                                tkph_n     = 8'd0;
                                acc_n      = enh_i ? rx_byte_i : 8'd0;
                                if (!pub_i) begin
                                    st_n    = S_RXDATA;
                                    rto_t_n = rto_load;
                                end else if (txrdy_i) begin
                                    st_n  = S_RSPACE;
                                    wsp_n = rsp_i;
                                end else begin
                                    st_n      = S_IDLE;
                                    ev_txmiss = 1'b1;
                                end
                            end
                        end
                    end
                end
                //--------------------------------------------------------------
                S_RSPACE: begin
                    if (tk_tick) begin
                        tkph_n = 8'd0;
                        if (wsp == 4'd0) begin
                            // start bit of the first data byte
                            st_n     = S_TXDATA;
                            tx_start = 1'b1;
                            txbit_n  = 1'b0;
                            txph_n   = 8'd0;
                            txbi_n   = 4'd0;
                            txbt_n   = baud_i;
                            txsh_n   = tx_ld_byte;
                            acc_n    = csum_next;
                        end else begin
                            wsp_n = wsp - 4'd1;
                        end
                    end else begin
                        tkph_n = tkph + 8'd1;
                    end
                end
                //--------------------------------------------------------------
                S_TXDATA, S_TXCSUM: begin
                    if (tx_bit_end) begin
                        if (line_i != txbit) begin
                            // read-back differs from the driven bit
                            st_n      = S_IDLE;
                            txbit_n   = 1'b1;
                            ev_biterr = 1'b1;
                        end else if (txbi == 4'd9) begin
                            if (st == S_TXCSUM) begin
                                st_n      = S_IDLE;
                                txbit_n   = 1'b1;
                                ev_txdone = 1'b1;
                            end else begin
                                // next byte follows without a gap
                                bidx_n  = bidx + 4'd1;
                                txbit_n = 1'b0;
                                txph_n  = 8'd0;
                                txbi_n  = 4'd0;
                                txbt_n  = baud_i;
                                if (last_byte) begin
                                    st_n   = S_TXCSUM;
                                    txsh_n = acc_inv;
                                end else begin
                                    txsh_n = tx_ld_byte;
                                    acc_n  = csum_next;
                                end
                            end
                        end else begin
                            txph_n  = 8'd0;
                            txbi_n  = txbi + 4'd1;
                            txbit_n = (txbi == 4'd8) ? 1'b1 : txsh[0];
                            txsh_n  = {1'b1, txsh[7:1]};
                        end
                    end else begin
                        txph_n = txph + 8'd1;
                    end
                end
                //--------------------------------------------------------------
                S_RXDATA, S_RXCSUM: begin
                    if (tk_tick) begin
                        tkph_n = 8'd0;
                        if (rto_t != 9'd0) begin
                            rto_t_n = rto_t - 9'd1;
                        end
                    end else begin
                        tkph_n = tkph + 8'd1;
                    end
                    if (rto_exp) begin
                        st_n = S_IDLE;
                        if (bidx == 4'd0) begin
                            ev_noresp = 1'b1;
                        end else begin
                            ev_rto = 1'b1;
                        end
                    end else if (rx_ev_i) begin
                        if (rx_ferr_i) begin
                            st_n       = S_IDLE;
                            ev_framerr = 1'b1;
                        end else if (st == S_RXDATA) begin
                            case (bidx[2:0])
                                3'd0:    asm_n[7:0]   = rx_byte_i;
                                3'd1:    asm_n[15:8]  = rx_byte_i;
                                3'd2:    asm_n[23:16] = rx_byte_i;
                                3'd3:    asm_n[31:24] = rx_byte_i;
                                3'd4:    asm_n[39:32] = rx_byte_i;
                                3'd5:    asm_n[47:40] = rx_byte_i;
                                3'd6:    asm_n[55:48] = rx_byte_i;
                                default: begin
                                  // TODO: missing logic
                                end
                            endcase
                            acc_n  = csum_next;
                            bidx_n = bidx + 4'd1;
                            if (last_byte) begin
                                st_n = S_RXCSUM;
                            end
                        end else begin
                            if (rx_byte_i != acc_inv) begin
                                st_n       = S_IDLE;
                                ev_csumerr = 1'b1;
                            end else begin
                                rx_good = 1'b1;
                                if ((cur_id == 6'h3C) && (asm[7:0] == 8'h00)) begin
                                    // go-to-sleep command
                                    ev_slpcmd = 1'b1;
                                    st_n      = aslp_i ? S_SLEEP : S_IDLE;
                                end else begin
                                    st_n = S_IDLE;
                                end
                            end
                        end
                    end
                end
                //--------------------------------------------------------------
                default: begin
                    // S_IDLE: wait for a break
                end
            endcase
        end
    end

    //--------------------------------------------------------------------------
    // State registers
    //--------------------------------------------------------------------------
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            st       <= S_IDLE;
            txbit    <= 1'b1;
            hto_t    <= 14'd0;
            ecnt     <= 3'd0;
            mcnt     <= 11'd0;
            mhalf    <= 11'd0;
            tkph     <= 8'd0;
            wsp      <= 4'd0;
            rto_t    <= 9'd0;
            cur_ent  <= 3'd0;
            cur_dlen <= 3'd0;
            cur_id   <= 6'd0;
            bidx     <= 4'd0;
            acc      <= 8'd0;
            asm      <= 64'd0;
            txbt     <= 8'd0;
            txph     <= 8'd0;
            txbi     <= 4'd0;
            txsh     <= 8'd0;
        end else begin
            st       <= st_n;
            txbit    <= txbit_n;
            hto_t    <= hto_t_n;
            ecnt     <= ecnt_n;
            mcnt     <= mcnt_n;
            mhalf    <= mhalf_n;
            tkph     <= tkph_n;
            wsp      <= wsp_n;
            rto_t    <= rto_t_n;
            cur_ent  <= cur_ent_n;
            cur_dlen <= cur_dlen_n;
            cur_id   <= cur_id_n;
            bidx     <= bidx_n;
            acc      <= acc_n;
            asm      <= asm_n;
            txbt     <= txbt_n;
            txph     <= txph_n;
            txbi     <= txbi_n;
            txsh     <= txsh_n;
        end
    end

    //--------------------------------------------------------------------------
    // Wake-up pulse generator: drives the line dominant for wuplen + 1 cycles.
    // A pulse can only be started while the sequencer is idle or asleep.
    //--------------------------------------------------------------------------
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            wup_act <= 1'b0;
            wup_cnt <= 12'd0;
        end else if (!en_i) begin
            wup_act <= 1'b0;
        end else if (wup_act) begin
            if (wup_cnt == 12'd0) begin
                wup_act <= 1'b0;
            end else begin
                wup_cnt <= wup_cnt - 12'd1;
            end
        end else if (cmd_wup_i && ((st == S_IDLE) || (st == S_SLEEP))) begin
            wup_act <= 1'b1;
            wup_cnt <= wuplen_i;
        end
    end

    //--------------------------------------------------------------------------
    // Outputs
    //--------------------------------------------------------------------------
    assign lin_tx_o     = txbit & ~wup_act;
    assign rx_arm_o     = (st == S_PID) | (st == S_RXDATA) | (st == S_RXCSUM);
    assign state_o      = st;
    assign wup_act_o    = wup_act;
    assign bcnt_o       = bidx;
    assign cur_ent_o    = cur_ent;
    assign cur_dlen_o   = cur_dlen;
    assign cur_id_o     = cur_id;
    assign asm_o        = asm;

    assign baud_ld_o    = baud_ld;
    assign baud_val_o   = m_bt[7:0];
    assign syncm_ld_o   = syncm_ld;
    assign syncm_val_o  = mcnt;
    assign pid_ld_o     = pid_ld;
    assign tx_start_o   = tx_start;
    assign rx_good_o    = rx_good;

    assign ev_brk_o     = ev_brk;
    assign ev_hdr_o     = ev_hdr;
    assign ev_txdone_o  = ev_txdone;
    assign ev_syncerr_o = ev_syncerr;
    assign ev_parerr_o  = ev_parerr;
    assign ev_framerr_o = ev_framerr;
    assign ev_csumerr_o = ev_csumerr;
    assign ev_biterr_o  = ev_biterr;
    assign ev_hto_o     = ev_hto;
    assign ev_rto_o     = ev_rto;
    assign ev_noresp_o  = ev_noresp;
    assign ev_txmiss_o  = ev_txmiss;
    assign ev_slpcmd_o  = ev_slpcmd;
    assign ev_wake_o    = ev_wake;
    assign ev_fabt_o    = ev_fabt;

endmodule

//------------------------------------------------------------------------------
// gen_lin : top level
//------------------------------------------------------------------------------
module gen_lin (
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
    input  wire        lin_rx_i,
    output wire        lin_tx_o
);

    // register word addresses (PADDR[11:2])
    localparam [9:0] A_CTRL    = 10'h000;
    localparam [9:0] A_STATUS  = 10'h001;
    localparam [9:0] A_BAUD    = 10'h002;
    localparam [9:0] A_TIMING  = 10'h003;
    localparam [9:0] A_BRKLEN  = 10'h004;
    localparam [9:0] A_HTO     = 10'h005;
    localparam [9:0] A_WAKE    = 10'h006;
    localparam [9:0] A_CMD     = 10'h007;
    localparam [9:0] A_IRQSTAT = 10'h008;
    localparam [9:0] A_IRQEN   = 10'h009;
    localparam [9:0] A_IRQMASK = 10'h00A;
    localparam [9:0] A_PID     = 10'h00B;
    localparam [9:0] A_SYNCM   = 10'h00C;
    localparam [9:0] A_RXINFO  = 10'h00D;
    localparam [9:0] A_TXDATA0 = 10'h00E;
    localparam [9:0] A_TXDATA1 = 10'h00F;
    localparam [9:0] A_RXDATA0 = 10'h010;
    localparam [9:0] A_RXDATA1 = 10'h011;
    localparam [9:0] A_TBL0    = 10'h018;
    localparam [9:0] A_TBL1    = 10'h019;
    localparam [9:0] A_TBL2    = 10'h01A;
    localparam [9:0] A_TBL3    = 10'h01B;
    localparam [9:0] A_TBL4    = 10'h01C;
    localparam [9:0] A_TBL5    = 10'h01D;
    localparam [9:0] A_TBL6    = 10'h01E;
    localparam [9:0] A_TBL7    = 10'h01F;

    //--------------------------------------------------------------------------
    // Registers
    //--------------------------------------------------------------------------
    reg         ctrl_en;
    reg         ctrl_aben;
    reg         ctrl_aslp;
    reg         ctrl_lock;
    reg  [7:0]  baud;
    reg  [3:0]  flt;
    reg  [3:0]  rsp;
    reg  [4:0]  rtob;
    reg  [11:0] brklen;
    reg  [13:0] hto;
    reg  [11:0] wakelen;
    reg  [11:0] wuplen;
    reg  [16:0] ris;
    reg  [16:0] im;
    reg         irq_q;
    reg  [7:0]  pid;
    reg  [10:0] syncm;
    reg  [63:0] txbuf;
    reg  [63:0] rxbuf;
    reg  [5:0]  rxi_id;
    reg  [2:0]  rxi_dlen;
    reg  [2:0]  rxi_ent;
    reg         txrdy;
    reg         rxfull;
    reg  [11:0] tbl0;
    reg  [11:0] tbl1;
    reg  [11:0] tbl2;
    reg  [11:0] tbl3;
    reg  [11:0] tbl4;
    reg  [11:0] tbl5;
    reg  [11:0] tbl6;
    reg  [11:0] tbl7;

    reg  [31:0] prdata;

    //--------------------------------------------------------------------------
    // Wires
    //--------------------------------------------------------------------------
    wire        apb_wr;
    wire [9:0]  reg_idx;
    wire        wr_ctrl;
    wire        wr_baud;
    wire        wr_timing;
    wire        wr_brklen;
    wire        wr_hto;
    wire        wr_wake;
    wire        wr_cmd;
    wire        wr_irqstat;
    wire        wr_irqen;
    wire        wr_txdata0;
    wire        wr_txdata1;
    wire        wr_tbl0;
    wire        wr_tbl1;
    wire        wr_tbl2;
    wire        wr_tbl3;
    wire        wr_tbl4;
    wire        wr_tbl5;
    wire        wr_tbl6;
    wire        wr_tbl7;

    wire        cmd_txarm;
    wire        cmd_txcancel;
    wire        cmd_rxrel;
    wire        cmd_abort;
    wire        cmd_sleep;
    wire        cmd_wup;

    wire        line_f;
    wire        line_fall;
    wire        brk_hit;
    wire        wake_hit;

    wire        rx_arm;
    wire        rx_ev;
    wire [7:0]  rx_byte;
    wire        rx_ferr;

    wire        lk_par_ok;
    wire        lk_hit;
    wire [2:0]  lk_idx;
    wire        lk_pub;
    wire [2:0]  lk_dlen;
    wire        lk_enh;

    wire        tx_drive;
    wire [3:0]  state;
    wire        wup_act;
    wire [3:0]  bcnt;
    wire [2:0]  cur_ent;
    wire [2:0]  cur_dlen;
    wire [5:0]  cur_id;
    wire [63:0] asm;
    wire        baud_ld;
    wire [7:0]  baud_val;
    wire        syncm_ld;
    wire [10:0] syncm_val;
    wire        pid_ld;
    wire        tx_start;
    wire        rx_good;

    wire        ev_brk;
    wire        ev_hdr;
    wire        ev_txdone;
    wire        ev_syncerr;
    wire        ev_parerr;
    wire        ev_framerr;
    wire        ev_csumerr;
    wire        ev_biterr;
    wire        ev_hto;
    wire        ev_rto;
    wire        ev_noresp;
    wire        ev_txmiss;
    wire        ev_slpcmd;
    wire        ev_wake;
    wire        ev_fabt;

    wire        rxfull_eff;
    wire        rx_store;
    wire        ev_rxdone;
    wire        ev_ovr;
    wire [16:0] ris_set;
    wire [16:0] ris_clr;
    wire [16:0] ris_masked;

    //--------------------------------------------------------------------------
    // APB write decode.  Only PADDR[11:2] is decoded.
    //--------------------------------------------------------------------------
    assign apb_wr     = PSEL & PENABLE & PWRITE;
    assign reg_idx    = PADDR[11:2];

    assign wr_ctrl    = apb_wr & (reg_idx == A_CTRL);
    assign wr_baud    = apb_wr & (reg_idx == A_BAUD);
    assign wr_timing  = apb_wr & (reg_idx == A_TIMING);
    assign wr_brklen  = apb_wr & (reg_idx == A_BRKLEN);
    assign wr_hto     = apb_wr & (reg_idx == A_HTO);
    assign wr_wake    = apb_wr & (reg_idx == A_WAKE);
    assign wr_cmd     = apb_wr & (reg_idx == A_CMD);
    assign wr_irqstat = apb_wr & (reg_idx == A_IRQSTAT);
    assign wr_irqen   = apb_wr & (reg_idx == A_IRQEN);
    assign wr_txdata0 = apb_wr & (reg_idx == A_TXDATA0);
    assign wr_txdata1 = apb_wr & (reg_idx == A_TXDATA1);
    assign wr_tbl0    = apb_wr & (reg_idx == A_TBL0);
    assign wr_tbl1    = apb_wr & (reg_idx == A_TBL1);
    assign wr_tbl2    = apb_wr & (reg_idx == A_TBL2);
    assign wr_tbl3    = apb_wr & (reg_idx == A_TBL3);
    assign wr_tbl4    = apb_wr & (reg_idx == A_TBL4);
    assign wr_tbl5    = apb_wr & (reg_idx == A_TBL5);
    assign wr_tbl6    = apb_wr & (reg_idx == A_TBL6);
    assign wr_tbl7    = apb_wr & (reg_idx == A_TBL7);

    // CMD bits act during the write cycle itself
    assign cmd_txarm    = wr_cmd & PWDATA[0];
    assign cmd_txcancel = wr_cmd & PWDATA[1];
    assign cmd_rxrel    = wr_cmd & PWDATA[2];
    assign cmd_abort    = wr_cmd & PWDATA[3];
    assign cmd_sleep    = wr_cmd & PWDATA[4];
    assign cmd_wup      = wr_cmd & PWDATA[5];

    //--------------------------------------------------------------------------
    // Configuration registers
    //--------------------------------------------------------------------------
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            ctrl_en   <= 1'b0;
            ctrl_aben <= 1'b0;
            ctrl_aslp <= 1'b0;
            ctrl_lock <= 1'b0;
            flt       <= 4'd0;
            rsp       <= 4'd1;
            rtob      <= 5'd14;
            brklen    <= 12'd1144;
            hto       <= 14'd0;
            wakelen   <= 12'd500;
            wuplen    <= 12'd1000;
            im        <= 17'd0;
        end else begin
            if (wr_ctrl) begin
                ctrl_en   <= PWDATA[0];
                ctrl_aben <= PWDATA[1];
                ctrl_aslp <= PWDATA[2];
                ctrl_lock <= PWDATA[3];
            end
            if (wr_timing) begin
                flt  <= PWDATA[3:0];
                rsp  <= PWDATA[7:4];
                rtob <= PWDATA[12:8];
            end
            if (wr_brklen) begin
                brklen <= PWDATA[11:0];
            end
            if (wr_hto) begin
                hto <= PWDATA[13:0];
            end
            if (wr_wake) begin
                wakelen <= PWDATA[11:0];
                wuplen  <= PWDATA[27:16];
            end
            if (wr_irqen) begin
                im <= PWDATA[16:0];
            end
        end
    end

    // Bit time: loaded by the sync measurement, which wins over a write.
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            baud <= 8'd104;
        end else if (baud_ld) begin
            baud <= baud_val;
        end else if (wr_baud) begin
            baud <= PWDATA[7:0];
        end
    end

    // Capture registers.
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            pid   <= 8'd0;
            syncm <= 11'd0;
        end else begin
            if (pid_ld) begin
                pid <= rx_byte;
            end
            if (syncm_ld) begin
                syncm <= syncm_val;
            end
        end
    end

    // Response table.
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            tbl0 <= 12'd0;
            tbl1 <= 12'd0;
            tbl2 <= 12'd0;
            tbl3 <= 12'd0;
            tbl4 <= 12'd0;
            tbl5 <= 12'd0;
            tbl6 <= 12'd0;
            tbl7 <= 12'd0;
        end else begin
            if (wr_tbl0) begin
                tbl0 <= PWDATA[11:0];
            end
            if (wr_tbl1) begin
                tbl1 <= PWDATA[11:0];
            end
            if (wr_tbl2) begin
                tbl2 <= PWDATA[11:0];
            end
            if (wr_tbl3) begin
                tbl3 <= PWDATA[11:0];
            end
            if (wr_tbl4) begin
                tbl4 <= PWDATA[11:0];
            end
            if (wr_tbl5) begin
                tbl5 <= PWDATA[11:0];
            end
            if (wr_tbl6) begin
                tbl6 <= PWDATA[11:0];
            end
            if (wr_tbl7) begin
                tbl7 <= PWDATA[11:0];
            end
        end
    end

    //--------------------------------------------------------------------------
    // Transmit buffer and its armed flag
    //--------------------------------------------------------------------------
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            txbuf <= 64'd0;
            txrdy <= 1'b0;
        end else begin
            if (wr_txdata0) begin
                txbuf[31:0] <= PWDATA;
            end
            if (wr_txdata1) begin
                txbuf[63:32] <= PWDATA;
            end
            if (cmd_txarm) begin
                txrdy <= 1'b1;
            end else if (cmd_txcancel | tx_start) begin
                txrdy <= 1'b0;
            end
        end
    end

    //--------------------------------------------------------------------------
    // Receive buffer.  A good frame is copied from the assembly buffer unless
    // the buffer is still full and locked.  A release written in the same
    // cycle counts as already done.
    //--------------------------------------------------------------------------
    assign rxfull_eff = rxfull & ~cmd_rxrel;
    assign rx_store   = rx_good & ~(rxfull_eff & ctrl_lock);
    assign ev_rxdone  = rx_store;
    assign ev_ovr     = rx_good & rxfull_eff;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            rxbuf    <= 64'd0;
            rxi_id   <= 6'd0;
            rxi_dlen <= 3'd0;
            rxi_ent  <= 3'd0;
            rxfull   <= 1'b0;
        end else if (rx_store) begin
            rxbuf    <= asm;
            rxi_id   <= cur_id;
            rxi_dlen <= cur_dlen;
            rxi_ent  <= cur_ent;
            rxfull   <= 1'b1;
        end else if (cmd_rxrel) begin
            rxfull   <= 1'b0;
        end
    end

    //--------------------------------------------------------------------------
    // Interrupt flags: an event sets its flag, a write of 1 clears it, and the
    // event wins when both happen on the same edge.
    //--------------------------------------------------------------------------
    assign ris_set = {ev_fabt,    ev_wake,    ev_slpcmd,  ev_txmiss,
                      ev_ovr,     ev_noresp,  ev_rto,     ev_hto,
                      ev_biterr,  ev_csumerr, ev_framerr, ev_parerr,
                      ev_syncerr, ev_txdone,  ev_rxdone,  ev_hdr,
                      ev_brk};
    assign ris_clr    = wr_irqstat ? PWDATA[16:0] : 17'd0;
    assign ris_masked = ris & im;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            ris   <= 17'd0;
            irq_q <= 1'b0;
        end else begin
            ris   <= (ris & ~ris_clr) | ris_set;
            irq_q <= (ris_masked != 17'd0);
        end
    end

    //--------------------------------------------------------------------------
    // Read multiplexer: combinational on PADDR[11:2]
    //--------------------------------------------------------------------------
    always @* begin
        case (reg_idx)
            A_CTRL:    prdata = {28'd0, ctrl_lock, ctrl_aslp, ctrl_aben, ctrl_en};
            A_STATUS:  prdata = {17'd0, cur_ent, bcnt, wup_act, rxfull, txrdy, line_f, state};
            A_BAUD:    prdata = {24'd0, baud};
            A_TIMING:  prdata = {19'd0, rtob, rsp, flt};
            A_BRKLEN:  prdata = {20'd0, brklen};
            A_HTO:     prdata = {18'd0, hto};
            A_WAKE:    prdata = {4'd0, wuplen, 4'd0, wakelen};
            A_IRQSTAT: prdata = {15'd0, ris};
            A_IRQEN:   prdata = {15'd0, im};
            A_IRQMASK: prdata = {15'd0, ris_masked};
            A_PID:     prdata = {24'd0, pid};
            A_SYNCM:   prdata = {21'd0, syncm};
            A_RXINFO:  prdata = {17'd0, rxi_ent, 1'b0, rxi_dlen, 2'b00, rxi_id};
            A_TXDATA0: prdata = txbuf[31:0];
            A_TXDATA1: prdata = txbuf[63:32];
            A_RXDATA0: prdata = rxbuf[31:0];
            A_RXDATA1: prdata = rxbuf[63:32];
            A_TBL0:    prdata = {20'd0, tbl0};
            A_TBL1:    prdata = {20'd0, tbl1};
            A_TBL2:    prdata = {20'd0, tbl2};
            A_TBL3:    prdata = {20'd0, tbl3};
            A_TBL4:    prdata = {20'd0, tbl4};
            A_TBL5:    prdata = {20'd0, tbl5};
            A_TBL6:    prdata = {20'd0, tbl6};
            A_TBL7:    prdata = {20'd0, tbl7};
            default:   prdata = 32'd0;
        endcase
    end

    assign PRDATA   = prdata;
    assign PREADY   = 1'b1;
    assign IRQ      = irq_q;
    assign lin_tx_o = tx_drive;

    //--------------------------------------------------------------------------
    // Sub-blocks
    //--------------------------------------------------------------------------
    gen_lin_line u_line (
        .PCLK       (PCLK),
        .PRESETn    (PRESETn),
        .lin_rx_i   (lin_rx_i),
        .drive_i    (tx_drive),
        .flt_len_i  (flt),
        .brk_len_i  (brklen),
        .wake_len_i (wakelen),
        .line_o     (line_f),
        .fall_o     (line_fall),
        .brk_hit_o  (brk_hit),
        .wake_hit_o (wake_hit)
    );

    gen_lin_rx u_rx (
        .PCLK      (PCLK),
        .PRESETn   (PRESETn),
        .arm_i     (rx_arm),
        .line_i    (line_f),
        .fall_i    (line_fall),
        .baud_i    (baud),
        .byte_ev_o (rx_ev),
        .byte_o    (rx_byte),
        .ferr_o    (rx_ferr)
    );

    gen_lin_lookup u_lookup (
        .pid_i    (rx_byte),
        .ent0_i   (tbl0),
        .ent1_i   (tbl1),
        .ent2_i   (tbl2),
        .ent3_i   (tbl3),
        .ent4_i   (tbl4),
        .ent5_i   (tbl5),
        .ent6_i   (tbl6),
        .ent7_i   (tbl7),
        .par_ok_o (lk_par_ok),
        .hit_o    (lk_hit),
        .idx_o    (lk_idx),
        .pub_o    (lk_pub),
        .dlen_o   (lk_dlen),
        .enh_o    (lk_enh)
    );

    gen_lin_frame u_frame (
        .PCLK         (PCLK),
        .PRESETn      (PRESETn),
        .en_i         (ctrl_en),
        .aben_i       (ctrl_aben),
        .aslp_i       (ctrl_aslp),
        .baud_i       (baud),
        .rsp_i        (rsp),
        .rtob_i       (rtob),
        .hto_i        (hto),
        .wuplen_i     (wuplen),
        .cmd_abort_i  (cmd_abort),
        .cmd_sleep_i  (cmd_sleep),
        .cmd_wup_i    (cmd_wup),
        .line_i       (line_f),
        .fall_i       (line_fall),
        .brk_hit_i    (brk_hit),
        .wake_hit_i   (wake_hit),
        .rx_arm_o     (rx_arm),
        .rx_ev_i      (rx_ev),
        .rx_byte_i    (rx_byte),
        .rx_ferr_i    (rx_ferr),
        .par_ok_i     (lk_par_ok),
        .hit_i        (lk_hit),
        .idx_i        (lk_idx),
        .pub_i        (lk_pub),
        .dlen_i       (lk_dlen),
        .enh_i        (lk_enh),
        .txrdy_i      (txrdy),
        .txbuf_i      (txbuf),
        .lin_tx_o     (tx_drive),
        .state_o      (state),
        .wup_act_o    (wup_act),
        .bcnt_o       (bcnt),
        .cur_ent_o    (cur_ent),
        .cur_dlen_o   (cur_dlen),
        .cur_id_o     (cur_id),
        .asm_o        (asm),
        .baud_ld_o    (baud_ld),
        .baud_val_o   (baud_val),
        .syncm_ld_o   (syncm_ld),
        .syncm_val_o  (syncm_val),
        .pid_ld_o     (pid_ld),
        .tx_start_o   (tx_start),
        .rx_good_o    (rx_good),
        .ev_brk_o     (ev_brk),
        .ev_hdr_o     (ev_hdr),
        .ev_txdone_o  (ev_txdone),
        .ev_syncerr_o (ev_syncerr),
        .ev_parerr_o  (ev_parerr),
        .ev_framerr_o (ev_framerr),
        .ev_csumerr_o (ev_csumerr),
        .ev_biterr_o  (ev_biterr),
        .ev_hto_o     (ev_hto),
        .ev_rto_o     (ev_rto),
        .ev_noresp_o  (ev_noresp),
        .ev_txmiss_o  (ev_txmiss),
        .ev_slpcmd_o  (ev_slpcmd),
        .ev_wake_o    (ev_wake),
        .ev_fabt_o    (ev_fabt)
    );

endmodule
