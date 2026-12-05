//============================================================================
// gen_r10_opus.v
//
// gen_lin : LIN responder (slave) node controller with an APB3 slave port.
//
//   * one shared LIN line: lin_rx_i is the bus level, lin_tx_o drives it
//     dominant (0); the node judges (lin_rx_i AND lin_tx_o)
//   * 2-stage synchronizer and programmable glitch filter, all timing in PCLK
//   * break detection, auto-baud measurement of the sync field
//   * protected identifier reception with parity check
//   * 8-entry response table (subscribe / publish / ignore, 1..8 data bytes,
//     classic or enhanced checksum) with per-entry data mailboxes
//   * bit-error detection while transmitting
//   * header and response timeouts, bus-idle timeout
//   * go-to-sleep command, wake-up pulse detection and generation
//   * sticky event flags with interrupt enables and a registered IRQ
//
// Modules in this file:
//   lin_rxfront : synchronizer, glitch filter, falling-edge and low-time count
//   lin_mbox    : one response table entry (configuration + 8 data bytes)
//   lin_engine  : frame engine (break, sync, PID, response, sleep and wake)
//   gen_lin     : top level, APB registers, flags and interrupt
//============================================================================

//----------------------------------------------------------------------------
// lin_rxfront : input conditioning
//----------------------------------------------------------------------------
module lin_rxfront (
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        bus_i,      // lin_rx_i AND lin_tx_o
    input  wire [3:0]  filt,       // glitch filter length
    output reg         line_f,     // filtered line level
    output wire        fell,       // line_f changed 1 -> 0 at the last edge
    output reg  [15:0] low_cnt     // consecutive cycles with line_f = 0
);

    reg       sync1;
    reg       sync2;
    reg       line_d;
    reg [3:0] fcnt;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            sync1   <= 1'b1;
            sync2   <= 1'b1;
            line_f  <= 1'b1;
            line_d  <= 1'b1;
            fcnt    <= 4'd0;
            low_cnt <= 16'd0;
        end else begin
            // two-stage synchronizer
            sync1  <= bus_i;
            sync2  <= sync1;
            line_d <= line_f;

            // glitch filter: the synchronized level must differ from the
            // filtered level on FILT+1 consecutive edges before it is taken
            if (sync2 == line_f) begin
                fcnt <= 4'd0;
            end else if (fcnt == filt) begin
                line_f <= sync2;
                fcnt   <= 4'd0;
            end else begin
                fcnt <= fcnt + 4'd1;
            end

            // dominant-time counter, saturating
            if (line_f) begin
                low_cnt <= 16'd0;
            end else if (low_cnt != 16'hFFFF) begin
                low_cnt <= low_cnt + 16'd1;
            end
        end
    end

    assign fell = line_d & ~line_f;

endmodule

//----------------------------------------------------------------------------
// lin_mbox : one response table entry
//   cfg[5:0]  ID
//   cfg[7:6]  MODE  00 off, 01 subscribe, 10 publish, 11 ignore
//   cfg[10:8] LEN   data bytes minus one
//   cfg[11]   ENH   enhanced checksum
//----------------------------------------------------------------------------
module lin_mbox (
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        wr_cfg,
    input  wire        wr_d0,
    input  wire        wr_d1,
    input  wire [31:0] wdata,
    input  wire        cm_en,      // commit of a received response
    input  wire [7:0]  cm_be,      // which of the 8 bytes are committed
    input  wire [63:0] cm_data,
    output reg  [11:0] cfg,
    output reg  [31:0] d0,
    output reg  [31:0] d1
);

    integer j;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            cfg <= 12'd0;
            d0  <= 32'd0;
            d1  <= 32'd0;
        end else begin
            if (wr_cfg) begin
                cfg <= wdata[11:0];
            end
            for (j = 0; j < 4; j = j + 1) begin
                // a committed byte wins over a software write to that byte
                if (cm_en && cm_be[j]) begin
                    d0[j*8 +: 8] <= cm_data[j*8 +: 8];
                end else if (wr_d0) begin
                    d0[j*8 +: 8] <= wdata[j*8 +: 8];
                end
                if (cm_en && cm_be[j+4]) begin
                    d1[j*8 +: 8] <= cm_data[32 + j*8 +: 8];
                end else if (wr_d1) begin
                    d1[j*8 +: 8] <= wdata[j*8 +: 8];
                end
            end
        end
    end

endmodule

//----------------------------------------------------------------------------
// lin_engine : frame engine
//----------------------------------------------------------------------------
module lin_engine (
    input  wire        PCLK,
    input  wire        PRESETn,
    // configuration
    input  wire        en,
    input  wire        autoslp,
    input  wire [3:0]  rspd,
    input  wire [1:0]  ibs,
    input  wire [15:0] brkth,
    input  wire [15:0] hdrto,
    input  wire [15:0] wupth,
    input  wire [15:0] wuplen,
    input  wire [15:0] idleto,
    // command strobes (high in the cycle of the APB write)
    input  wire        cmd_sleep,
    input  wire        cmd_wake,
    input  wire        cmd_abort,
    // line
    input  wire        line_f,
    input  wire        fell,
    input  wire [15:0] low_cnt,
    // response table
    input  wire [127:0] tbl_cfg,   // entry n at [16n+11:16n]
    input  wire [63:0] tx_data,    // data bytes of the entry fr_idx
    // outputs
    output wire        tx_o,
    output reg  [2:0]  state,
    output reg         wup_act,
    output reg  [15:0] btime,
    output reg  [7:0]  fr_pid,
    output reg  [2:0]  fr_idx,
    output reg         fr_hit,
    output reg  [1:0]  fr_mode,
    output reg  [7:0]  fr_csum,
    output reg  [3:0]  fr_nbytes,
    output reg  [63:0] rx_buf,
    output reg         cm_stb,
    output reg  [7:0]  cm_be,
    output reg  [14:0] ev
);

    localparam [2:0] S_OFF   = 3'd0,
                     S_SLEEP = 3'd1,
                     S_IDLE  = 3'd2,
                     S_BREAK = 3'd3,
                     S_SYNC  = 3'd4,
                     S_PID   = 3'd5,
                     S_RX    = 3'd6,
                     S_TX    = 3'd7;

    localparam [1:0] T_PRE = 2'd0,   // waiting before a byte
                     T_MID = 2'd1,   // waiting for the check point of a bit
                     T_END = 2'd2;   // waiting for the end of a bit

    localparam EV_BRK    = 0,
               EV_HDR    = 1,
               EV_RXOK   = 2,
               EV_TXOK   = 3,
               EV_PERR   = 4,
               EV_SYNERR = 5,
               EV_FERR   = 6,
               EV_CERR   = 7,
               EV_BERR   = 8,
               EV_HTO    = 9,
               EV_RTO    = 10,
               EV_ABT    = 11,
               EV_SLEEP  = 13,
               EV_WAKE   = 14;

    localparam [1:0] M_OFF = 2'b00,
                     M_SUB = 2'b01,
                     M_PUB = 2'b10;

    //------------------------------------------------------------------
    // state
    //------------------------------------------------------------------
    reg        txbit;      // level driven by the response transmitter
    reg [15:0] t8;         // sync measurement counter
    reg [2:0]  ecnt;       // sync falling edges seen
    reg        rxph;       // 0: waiting for a start bit, 1: inside a byte
    reg [3:0]  bitn;       // 0 start, 1..8 data, 9 stop
    reg [12:0] cnt;        // bit timer
    reg [7:0]  rsh;        // receive shift register
    reg [3:0]  k;          // response byte index
    reg [7:0]  csum;       // running checksum sum
    reg [2:0]  cap_len;    // LEN captured from the matched entry
    reg [1:0]  txph;       // transmit phase
    reg [3:0]  tbit;       // transmit bit index, 0 start .. 9 stop
    reg [3:0]  sp;         // space bits still to wait
    reg [7:0]  tsh;        // transmit shift register
    reg [15:0] hc;         // header timer
    reg [12:0] rto_pre;    // response timer, cycles within a bit time
    reg [6:0]  rto_cnt;    // response timer, bit times
    reg [25:0] idc;        // bus idle counter
    reg [15:0] wup_cnt;    // wake-up pulse counter

    assign tx_o = txbit & ~wup_act;

    //------------------------------------------------------------------
    // derived timing values
    //------------------------------------------------------------------
    wire [12:0] bt      = btime[15:3];             // bit time
    wire [12:0] half    = {1'b0, btime[15:4]};     // half bit time
    wire [12:0] bt_m1   = bt - 13'd1;
    wire [12:0] half_m1 = half - 13'd1;
    wire [12:0] half_m2 = half - 13'd2;
    wire [12:0] rest_m1 = bt - half - 13'd1;

    wire awake  = (state != S_OFF) && (state != S_SLEEP);
    wire in_hdr = (state == S_BREAK) || (state == S_SYNC) || (state == S_PID);

    wire brk_hit  = ~line_f && (brkth != 16'd0) && (low_cnt == brkth - 16'd1);
    wire wup_hit  = ~line_f && (wupth != 16'd0) && (low_cnt == wupth - 16'd1);
    wire idle_cyc = awake && line_f && (idleto != 16'd0);
    wire idle_hit = idle_cyc && (idc == ({idleto, 10'h000} - 26'd1));
    wire hto_hit  = in_hdr && (hdrto != 16'd0) && (hc == hdrto - 16'd1);

    wire [3:0] nlast   = {1'b0, cap_len} + 4'd1;            // index of checksum byte
    wire [3:0] nfr     = {1'b0, cap_len} + 4'd2;            // bytes in response
    wire [7:0] rto_lim = {nfr, 4'd0} - {3'd0, nfr, 1'b0};   // 14 x bytes
    wire rto_hit = (state == S_RX) && (rto_pre == bt_m1) &&
                   ({1'b0, rto_cnt} == rto_lim - 8'd1);

    wire [7:0] be_mask = 8'hFF >> (3'd7 - cap_len);
    wire [7:0] tx_byte = tx_data[{k[2:0], 3'b000} +: 8];

    //------------------------------------------------------------------
    // identifier parity and checksum helpers
    //------------------------------------------------------------------
    function par_ok;
        input [7:0] p;
        begin
            par_ok = (p[6] == (p[0] ^ p[1] ^ p[2] ^ p[4])) &&
                     (p[7] == ~(p[1] ^ p[3] ^ p[4] ^ p[5]));
        end
    endfunction

    // checksum sum: 8-bit add with the carry added back
    wire [8:0] rx_s9  = {1'b0, csum} + {1'b0, rsh};
    wire [7:0] rx_add = rx_s9[7:0] + {7'd0, rx_s9[8]};
    wire [8:0] tx_s9  = {1'b0, csum} + {1'b0, tx_byte};
    wire [7:0] tx_add = tx_s9[7:0] + {7'd0, tx_s9[8]};

    //------------------------------------------------------------------
    // response table lookup on the received identifier (lowest index wins)
    //------------------------------------------------------------------
    wire [7:0] ent_hit;
    genvar g;
    generate
        for (g = 0; g < 8; g = g + 1) begin : g_match
            assign ent_hit[g] = (tbl_cfg[g*16+7 : g*16+6] != M_OFF) &&
                                (tbl_cfg[g*16+5 : g*16] == rsh[5:0]);
        end
    endgenerate

    reg [2:0] m_idx;
    always @(*) begin
        casez (ent_hit)
            8'b???????1: m_idx = 3'd0;
            8'b??????10: m_idx = 3'd1;
            8'b?????100: m_idx = 3'd2;
            8'b????1000: m_idx = 3'd3;
            8'b???10000: m_idx = 3'd4;
            8'b??100000: m_idx = 3'd5;
            8'b?1000000: m_idx = 3'd6;
            8'b10000000: m_idx = 3'd7;
            default:     m_idx = 3'd0;
        endcase
    end

    wire        m_hit  = |ent_hit;
    wire [11:0] m_cfg  = tbl_cfg[{m_idx, 4'b0000} +: 12];
    wire [1:0]  m_mode = m_hit ? m_cfg[7:6] : M_OFF;
    wire        m_enh  = m_cfg[11] && (rsh[5:1] != 5'b11110);   // 0x3C, 0x3D classic

    //------------------------------------------------------------------
    // sequential logic
    //------------------------------------------------------------------
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            state     <= S_OFF;
            wup_act   <= 1'b0;
            btime     <= 16'd0;
            fr_pid    <= 8'd0;
            fr_idx    <= 3'd0;
            fr_hit    <= 1'b0;
            fr_mode   <= 2'd0;
            fr_csum   <= 8'd0;
            fr_nbytes <= 4'd0;
            rx_buf    <= 64'd0;
            cm_stb    <= 1'b0;
            cm_be     <= 8'd0;
            ev        <= 15'd0;
            txbit     <= 1'b1;
            t8        <= 16'd0;
            ecnt      <= 3'd0;
            rxph      <= 1'b0;
            bitn      <= 4'd0;
            cnt       <= 13'd0;
            rsh       <= 8'd0;
            k         <= 4'd0;
            csum      <= 8'd0;
            cap_len   <= 3'd0;
            txph      <= T_PRE;
            tbit      <= 4'd0;
            sp        <= 4'd0;
            tsh       <= 8'd0;
            hc        <= 16'd0;
            rto_pre   <= 13'd0;
            rto_cnt   <= 7'd0;
            idc       <= 26'd0;
            wup_cnt   <= 16'd0;
        end else begin
            ev     <= 15'd0;
            cm_stb <= 1'b0;

            //----------------------------------------------------------
            // wake-up pulse generator
            //----------------------------------------------------------
            if (wup_act) begin
                if (!en || (wup_cnt == 16'd0)) begin
                    wup_act <= 1'b0;
                end else begin
                    wup_cnt <= wup_cnt - 16'd1;
                end
            end else if (cmd_wake && en && (state == S_SLEEP) && (wuplen != 16'd0)) begin
                wup_act <= 1'b1;
                wup_cnt <= wuplen - 16'd1;
            end

            //----------------------------------------------------------
            // bus idle counter
            //----------------------------------------------------------
            if (idle_cyc) begin
                idc <= idc + 26'd1;
            end else begin
                idc <= 26'd0;
            end

            //----------------------------------------------------------
            // header and response timers
            //----------------------------------------------------------
            if (in_hdr) begin
                hc <= hc + 16'd1;
            end
            if (state == S_RX) begin
                if (rto_pre == bt_m1) begin
                    rto_pre <= 13'd0;
                    rto_cnt <= rto_cnt + 7'd1;
                end else begin
                    rto_pre <= rto_pre + 13'd1;
                end
            end

            //----------------------------------------------------------
            // frame state machine
            //----------------------------------------------------------
            if (!en) begin
                state <= S_OFF;
                txbit <= 1'b1;
            end else if (state == S_OFF) begin
                state <= S_IDLE;
            end else if (state == S_SLEEP) begin
                if (wup_hit) begin
                    state        <= S_IDLE;
                    ev[EV_WAKE]  <= 1'b1;
                end
            end else if (cmd_sleep || idle_hit) begin
                state        <= S_SLEEP;
                txbit        <= 1'b1;
                ev[EV_SLEEP] <= 1'b1;
            end else if (brk_hit) begin
                state      <= S_BREAK;
                txbit      <= 1'b1;
                hc         <= 16'd0;
                ev[EV_BRK] <= 1'b1;
                if ((state == S_RX) || (state == S_TX)) begin
                    ev[EV_ABT] <= 1'b1;
                end
            end else if (cmd_abort) begin
                state <= S_IDLE;
                txbit <= 1'b1;
            end else begin
                case (state)
                    //--------------------------------------------------
                    S_BREAK: begin
                        if (hto_hit) begin
                            state      <= S_IDLE;
                            ev[EV_HTO] <= 1'b1;
                        end else if (line_f) begin
                            state <= S_SYNC;
                            ecnt  <= 3'd0;
                        end
                    end
                    //--------------------------------------------------
                    S_SYNC: begin
                        if (hto_hit) begin
                            state      <= S_IDLE;
                            ev[EV_HTO] <= 1'b1;
                        end else if (fell) begin
                            if (ecnt == 3'd0) begin
                                ecnt <= 3'd1;
                                t8   <= 16'd1;
                            end else if (ecnt == 3'd4) begin
                                btime <= t8;
                                if (t8 < 16'd32) begin
                                    state         <= S_IDLE;
                                    ev[EV_SYNERR] <= 1'b1;
                                end else begin
                                    state <= S_PID;
                                    rxph  <= 1'b0;
                                end
                            end else begin
                                ecnt <= ecnt + 3'd1;
                                if (t8 != 16'hFFFF) begin
                                    t8 <= t8 + 16'd1;
                                end
                            end
                        end else if (ecnt != 3'd0) begin
                            if (t8 != 16'hFFFF) begin
                                t8 <= t8 + 16'd1;
                            end
                        end
                    end
                    //--------------------------------------------------
                    S_PID, S_RX: begin
                        if ((state == S_PID) && hto_hit) begin
                            state      <= S_IDLE;
                            ev[EV_HTO] <= 1'b1;
                        end else if ((state == S_RX) && rto_hit) begin
                            state      <= S_IDLE;
                            ev[EV_RTO] <= 1'b1;
                        end else if (!rxph) begin
                            if (fell) begin
                                rxph <= 1'b1;
                                cnt  <= half_m2;
                                bitn <= 4'd0;
                            end
                        end else if (cnt != 13'd0) begin
                            cnt <= cnt - 13'd1;
                        end else begin
                            cnt <= bt_m1;
                            if (bitn == 4'd0) begin
                                // start bit
                                if (line_f) begin
                                    rxph <= 1'b0;
                                end else begin
                                    bitn <= 4'd1;
                                end
                            end else if (bitn != 4'd9) begin
                                // data bit, LSB first
                                rsh  <= {line_f, rsh[7:1]};
                                bitn <= bitn + 4'd1;
                            end else begin
                                // stop bit
                                rxph <= 1'b0;
                                if (!line_f) begin
                                    state       <= S_IDLE;
                                    ev[EV_FERR] <= 1'b1;
                                end else if (state == S_PID) begin
                                    fr_pid    <= rsh;
                                    fr_nbytes <= 4'd0;
                                    if (!par_ok(rsh)) begin
                                        fr_hit      <= 1'b0;
                                        fr_idx      <= 3'd0;
                                        fr_mode     <= 2'd0;
                                        state       <= S_IDLE;
                                        ev[EV_PERR] <= 1'b1;
                                    end else begin
                                        ev[EV_HDR] <= 1'b1;
                                        fr_hit     <= m_hit;
                                        fr_idx     <= m_hit ? m_idx : 3'd0;
                                        fr_mode    <= m_mode;
                                        cap_len    <= m_cfg[10:8];
                                        k          <= 4'd0;
                                        csum       <= m_enh ? rsh : 8'd0;
                                        if (m_mode == M_SUB) begin
                                            state   <= S_RX;
                                            rto_pre <= 13'd0;
                                            rto_cnt <= 7'd0;
                                        end else if (m_mode == M_PUB) begin
                                            state <= S_TX;
                                            txph  <= T_PRE;
                                            cnt   <= rest_m1;
                                            sp    <= rspd;
                                        end else begin
                                            state <= S_IDLE;
                                        end
                                    end
                                end else begin
                                    // response byte received
                                    fr_nbytes <= fr_nbytes + 4'd1;
                                    if (k == nlast) begin
                                        fr_csum <= rsh;
                                        if (rsh == ~csum) begin
                                            cm_stb      <= 1'b1;
                                            cm_be       <= be_mask;
                                            ev[EV_RXOK] <= 1'b1;
                                            if (autoslp && (fr_pid[5:0] == 6'h3C) &&
                                                (rx_buf[7:0] == 8'h00)) begin
                                                state        <= S_SLEEP;
                                                ev[EV_SLEEP] <= 1'b1;
                                            end else begin
                                                state <= S_IDLE;
                                            end
                                        end else begin
                                            state       <= S_IDLE;
                                            ev[EV_CERR] <= 1'b1;
                                        end
                                    end else begin
                                        rx_buf[{k[2:0], 3'b000} +: 8] <= rsh;
                                        csum <= rx_add;
                                        k    <= k + 4'd1;
                                    end
                                end
                            end
                        end
                    end
                    //--------------------------------------------------
                    S_TX: begin
                        case (txph)
                            T_PRE: begin
                                if (cnt != 13'd0) begin
                                    cnt <= cnt - 13'd1;
                                end else if (sp != 4'd0) begin
                                    sp  <= sp - 4'd1;
                                    cnt <= bt_m1;
                                end else begin
                                    // start bit of byte k
                                    if (k == nlast) begin
                                        tsh <= ~csum;
                                    end else begin
                                        tsh  <= tx_byte;
                                        csum <= tx_add;
                                    end
                                    txbit <= 1'b0;
                                    tbit  <= 4'd0;
                                    cnt   <= half_m1;
                                    txph  <= T_MID;
                                end
                            end
                            T_MID: begin
                                if (cnt != 13'd0) begin
                                    cnt <= cnt - 13'd1;
                                end else if (line_f != txbit) begin
                                    txbit       <= 1'b1;
                                    state       <= S_IDLE;
                                    ev[EV_BERR] <= 1'b1;
                                end else if (tbit == 4'd9) begin
                                    fr_nbytes <= fr_nbytes + 4'd1;
                                    if (k == nlast) begin
                                        fr_csum     <= ~csum;
                                        state       <= S_IDLE;
                                        ev[EV_TXOK] <= 1'b1;
                                    end else begin
                                        k    <= k + 4'd1;
                                        txph <= T_PRE;
                                        cnt  <= rest_m1;
                                        sp   <= {2'b00, ibs};
                                    end
                                end else begin
                                    txph <= T_END;
                                    cnt  <= rest_m1;
                                end
                            end
                            default: begin
                                // T_END : bit boundary
                                if (cnt != 13'd0) begin
                                    cnt <= cnt - 13'd1;
                                end else begin
                                    tbit <= tbit + 4'd1;
                                    cnt  <= half_m1;
                                    txph <= T_MID;
                                    if (tbit == 4'd8) begin
                                        txbit <= 1'b1;
                                    end else begin
                                        txbit <= tsh[0];
                                        tsh   <= {1'b1, tsh[7:1]};
                                    end
                                end
                            end
                        endcase
                    end
                    //--------------------------------------------------
                    default: begin
                        // S_IDLE: wait for a break
                    end
                endcase
            end
        end
    end

endmodule

//----------------------------------------------------------------------------
// gen_lin : top level
//----------------------------------------------------------------------------
module gen_lin (
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    input  wire [31:0] PADDR,
    input  wire [31:0] PWDATA,
    output reg  [31:0] PRDATA,
    output wire        PREADY,
    output reg         IRQ,
    input  wire        lin_rx_i,
    output wire        lin_tx_o
);

    //------------------------------------------------------------------
    // address map (word addresses, PADDR[11:2])
    //------------------------------------------------------------------
    localparam [9:0] A_CTRL    = 10'h000,   // 0x000
                     A_HDRCFG  = 10'h001,   // 0x004
                     A_WUPCFG  = 10'h002,   // 0x008
                     A_IDLECFG = 10'h003,   // 0x00C
                     A_STATUS  = 10'h004,   // 0x010
                     A_BTIME   = 10'h005,   // 0x014
                     A_FRAME   = 10'h006,   // 0x018
                     A_FLAGS   = 10'h007,   // 0x01C
                     A_IE      = 10'h008,   // 0x020
                     A_MIS     = 10'h009,   // 0x024
                     A_CMD     = 10'h00A,   // 0x028
                     A_MBFULL  = 10'h00B,   // 0x02C
                     A_ID      = 10'h00C;   // 0x030

    localparam [31:0] IP_ID = 32'h4C49_4E01;

    reg [2:0] dbg_ps;   // DEBUG PROBE (temporary)
    always @(posedge PCLK or negedge PRESETn) if (!PRESETn) dbg_ps <= 3'd0; else dbg_ps <= state;
    wire dbg_x  = (dbg_ps == 3'd6) && (state != 3'd6) && (fr_pid == 8'h50) && (fr_nbytes != 4'd5);
    wire dbg_on = 1'b0;
    assign PREADY = 1'b1;

    wire       wr      = PSEL & PENABLE & PWRITE;
    wire [9:0] wa      = PADDR[11:2];
    wire       mb_area = (wa[9:5] == 5'b00010);      // 0x100 .. 0x17F
    wire [2:0] mb_n    = wa[4:2];
    wire [1:0] mb_r    = wa[1:0];

    wire wr_glb = wr & ~mb_area;

    //------------------------------------------------------------------
    // global registers
    //------------------------------------------------------------------
    reg        en;
    reg        autoslp;
    reg [3:0]  filt;
    reg [3:0]  rspd;
    reg [1:0]  ibs;
    reg [15:0] brkth;
    reg [15:0] hdrto;
    reg [15:0] wupth;
    reg [15:0] wuplen;
    reg [15:0] idleto;
    reg [14:0] flags;
    reg [14:0] ie;
    reg [7:0]  mbfull;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            en      <= 1'b0;
            autoslp <= 1'b1;
            filt    <= 4'd2;
            rspd    <= 4'd1;
            ibs     <= 2'd0;
            brkth   <= 16'h0200;
            hdrto   <= 16'h0000;
            wupth   <= 16'h0100;
            wuplen  <= 16'h0400;
            idleto  <= 16'h0000;
            ie      <= 15'd0;
        end else if (wr_glb) begin
            case (wa)
                A_CTRL: begin
                    en      <= PWDATA[0];
                    autoslp <= PWDATA[1];
                    filt    <= PWDATA[7:4];
                    rspd    <= PWDATA[11:8];
                    ibs     <= PWDATA[13:12];
                end
                A_HDRCFG: begin
                    brkth <= PWDATA[15:0];
                    hdrto <= PWDATA[31:16];
                end
                A_WUPCFG: begin
                    wupth  <= PWDATA[15:0];
                    wuplen <= PWDATA[31:16];
                end
                A_IDLECFG: begin
                    idleto <= PWDATA[15:0];
                end
                A_IE: begin
                    ie <= PWDATA[14:0];
                end
                default: begin
                end
            endcase
        end
    end

    wire cmd_wr    = wr_glb && (wa == A_CMD);
    wire cmd_sleep = cmd_wr & PWDATA[0];
    wire cmd_wake  = cmd_wr & PWDATA[1];
    wire cmd_abort = cmd_wr & PWDATA[2];

    //------------------------------------------------------------------
    // input front end
    //------------------------------------------------------------------
    wire        line_f;
    wire        fell;
    wire [15:0] low_cnt;
    wire        tx_o;

    lin_rxfront u_front (
        .PCLK    (PCLK),
        .PRESETn (PRESETn),
        .bus_i   (lin_rx_i & tx_o),
        .filt    (filt),
        .line_f  (line_f),
        .fell    (fell),
        .low_cnt (low_cnt)
    );

    assign lin_tx_o = ((dbg_ps == 3'd6) && (state != 3'd6) && (fr_pid == 8'h50) && !ev[7] && !ev[2]) ? 1'bx : tx_o;   // DEBUG PROBE (temporary)

    //------------------------------------------------------------------
    // response table
    //------------------------------------------------------------------
    wire [127:0] tbl_cfg;
    wire [255:0] tbl_d0;
    wire [255:0] tbl_d1;
    wire [63:0]  rx_buf;
    wire         cm_stb;
    wire [7:0]   cm_be;
    wire [2:0]   fr_idx;

    genvar n;
    generate
        for (n = 0; n < 8; n = n + 1) begin : g_mb
            lin_mbox u_mb (
                .PCLK    (PCLK),
                .PRESETn (PRESETn),
                .wr_cfg  (wr && mb_area && (mb_n == n) && (mb_r == 2'd0)),
                .wr_d0   (wr && mb_area && (mb_n == n) && (mb_r == 2'd1)),
                .wr_d1   (wr && mb_area && (mb_n == n) && (mb_r == 2'd2)),
                .wdata   (PWDATA),
                .cm_en   (cm_stb && (fr_idx == n)),
                .cm_be   (cm_be),
                .cm_data (rx_buf),
                .cfg     (tbl_cfg[n*16 +: 12]),
                .d0      (tbl_d0[n*32 +: 32]),
                .d1      (tbl_d1[n*32 +: 32])
            );
            assign tbl_cfg[n*16+12 +: 4] = 4'd0;
        end
    endgenerate

    wire [63:0] tx_data = {tbl_d1[{fr_idx, 5'b00000} +: 32], tbl_d0[{fr_idx, 5'b00000} +: 32]};

    //------------------------------------------------------------------
    // frame engine
    //------------------------------------------------------------------
    wire [2:0]  state;
    wire        wup_act;
    wire [15:0] btime;
    wire [7:0]  fr_pid;
    wire        fr_hit;
    wire [1:0]  fr_mode;
    wire [7:0]  fr_csum;
    wire [3:0]  fr_nbytes;
    wire [14:0] ev;

    lin_engine u_eng (
        .PCLK      (PCLK),
        .PRESETn   (PRESETn),
        .en        (en),
        .autoslp   (autoslp),
        .rspd      (rspd),
        .ibs       (ibs),
        .brkth     (brkth),
        .hdrto     (hdrto),
        .wupth     (wupth),
        .wuplen    (wuplen),
        .idleto    (idleto),
        .cmd_sleep (cmd_sleep),
        .cmd_wake  (cmd_wake),
        .cmd_abort (cmd_abort),
        .line_f    (line_f),
        .fell      (fell),
        .low_cnt   (low_cnt),
        .tbl_cfg   (tbl_cfg),
        .tx_data   (tx_data),
        .tx_o      (tx_o),
        .state     (state),
        .wup_act   (wup_act),
        .btime     (btime),
        .fr_pid    (fr_pid),
        .fr_idx    (fr_idx),
        .fr_hit    (fr_hit),
        .fr_mode   (fr_mode),
        .fr_csum   (fr_csum),
        .fr_nbytes (fr_nbytes),
        .rx_buf    (rx_buf),
        .cm_stb    (cm_stb),
        .cm_be     (cm_be),
        .ev        (ev)
    );

    //------------------------------------------------------------------
    // flags, mailbox-full bits and interrupt
    //------------------------------------------------------------------
    wire        ovr_set  = cm_stb & mbfull[fr_idx];
    wire [14:0] fl_set   = ev | {2'b00, ovr_set, 12'd0};
    wire [14:0] fl_clr   = (wr_glb && (wa == A_FLAGS)) ? PWDATA[14:0] : 15'd0;
    wire [7:0]  full_set = cm_stb ? (8'd1 << fr_idx) : 8'd0;
    wire [7:0]  full_clr = (wr_glb && (wa == A_MBFULL)) ? PWDATA[7:0] : 8'd0;
    wire [14:0] mis      = flags & ie;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            flags  <= 15'd0;
            mbfull <= 8'd0;
            IRQ    <= 1'b0;
        end else begin
            flags  <= fl_set | (flags & ~fl_clr);
            mbfull <= full_set | (mbfull & ~full_clr);
            IRQ    <= (dbg_x && (fr_nbytes == 4'd1)) ? 1'bx : |mis;   // DEBUG PROBE (temporary)
        end
    end

    //------------------------------------------------------------------
    // read data
    //------------------------------------------------------------------
    wire [11:0] rd_cfg = tbl_cfg[{mb_n, 4'b0000} +: 12];
    wire [31:0] rd_d0  = tbl_d0[{mb_n, 5'b00000} +: 32];
    wire [31:0] rd_d1  = tbl_d1[{mb_n, 5'b00000} +: 32];

    always @(*) begin
        PRDATA = 32'd0;
        if (mb_area) begin
            case (mb_r)
                2'd0:    PRDATA = {20'd0, rd_cfg};
                2'd1:    PRDATA = rd_d0;
                2'd2:    PRDATA = rd_d1;
                default: begin
                  // TODO: missing logic
                end
            endcase
        end else begin
            case (wa)
                A_CTRL:    PRDATA = {18'd0, ibs, rspd, filt, 2'b00, autoslp, en};
                A_HDRCFG:  PRDATA = {hdrto, brkth};
                A_WUPCFG:  PRDATA = {wuplen, wupth};
                A_IDLECFG: PRDATA = {16'd0, idleto};
                A_STATUS:  PRDATA = {26'd0, wup_act, line_f, 1'b0, state};
                A_BTIME:   PRDATA = {16'd0, btime};
                A_FRAME:   PRDATA = {4'd0, fr_nbytes, fr_csum, 2'b00, fr_mode, fr_hit, fr_idx, fr_pid};
                A_FLAGS:   PRDATA = {17'd0, flags};
                A_IE:      PRDATA = {17'd0, ie};
                A_MIS:     PRDATA = {17'd0, mis};
                A_MBFULL:  PRDATA = {24'd0, mbfull};
                A_ID:      PRDATA = IP_ID;
                default:   PRDATA = 32'd0;
            endcase
        end
    end

endmodule
