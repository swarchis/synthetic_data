// ============================================================================
// gen_r11_opus.v : LIN responder (slave) node controller with an APB3 slave
//
// Modules in this file:
//   gen_lin        top level: APB register file, event flags, error capture,
//                  interrupt, response table storage, data buffers
//   lin_line_mon   line monitor: 2-stage synchronizer, programmable glitch
//                  filter, low-run counter
//   lin_tbl_match  response table lookup (lowest matching entry wins)
//   lin_engine     protocol engine: break detection, sync measurement,
//                  identifier reception, response transmission and reception,
//                  timeouts, sleep and wake-up
//
// One clock (PCLK), one asynchronous active-low reset (PRESETn).
// lin_tx_o drives the shared line dominant (0); the block judges the AND of
// lin_rx_i and lin_tx_o.
// ============================================================================

// ----------------------------------------------------------------------------
// Line monitor
//   s1, s2   : two synchronizer stages (reset 1, recessive)
//   flv      : filtered level (reset 1)
//   fcnt     : run count of consecutive edges on which the synchronized level
//              differed from the filtered level
//   lowcnt   : low-run length, counts edges with filtered level 0 while EN=1
// The filtered level takes the synchronized level on an edge on which they
// differ and the run count is already >= FLEN.
// ----------------------------------------------------------------------------
module lin_line_mon (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        line_raw,
    input  wire [3:0]  flen,
    input  wire        en,
    output reg         flv,
    output wire        fall_now,
    output wire        rise_now,
    output wire [15:0] lowcnt_nxt
);
    reg        s1;
    reg        s2;
    reg [3:0]  fcnt;
    reg [15:0] lowcnt;

    wire differ = (s2 != flv);
    wire flip   = differ && (fcnt >= flen);

    // Edge events: true on the PCLK edge on which the filtered level changes.
    assign fall_now = flip &  flv;
    assign rise_now = flip & ~flv;

    // Low-run length after this edge. Cleared whenever the filtered level
    // seen at the edge is 1 or the block is disabled; saturates at 65535.
    assign lowcnt_nxt = (!en || flv) ? 16'd0 :
                        ((lowcnt == 16'hFFFF) ? lowcnt : (lowcnt + 16'd1));

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            s1     <= 1'b1;
            s2     <= 1'b1;
            flv    <= 1'b1;
            fcnt   <= 4'd0;
            lowcnt <= 16'd0;
        end else begin
            s1 <= line_raw;
            s2 <= s1;
            if (!differ) begin
                fcnt <= 4'd0;
            end else if (flip) begin
                flv  <= s2;
                fcnt <= 4'd0;
            end else begin
                fcnt <= fcnt + 4'd1;
            end
            lowcnt <= lowcnt_nxt;
        end
    end
endmodule

// ----------------------------------------------------------------------------
// Response table lookup
//   tbl : 8 entries x 16 bits, entry i at tbl[16*i +: 16]
//         [5:0] ID, [9:8] MODE, [14:12] LEN code, [15] CKS
//   An entry takes part only when MODE is 01 (publish) or 10 (subscribe).
//   The lowest-numbered matching entry wins.
// ----------------------------------------------------------------------------
module lin_tbl_match (
    input  wire [127:0] tbl,
    input  wire [5:0]   id,
    output reg          hit,
    output reg  [2:0]   idx,
    output reg  [1:0]   mode,
    output reg  [2:0]   len,
    output reg          cks
);
    wire [15:0] e0 = tbl[15:0];
    wire [15:0] e1 = tbl[31:16];
    wire [15:0] e2 = tbl[47:32];
    wire [15:0] e3 = tbl[63:48];
    wire [15:0] e4 = tbl[79:64];
    wire [15:0] e5 = tbl[95:80];
    wire [15:0] e6 = tbl[111:96];
    wire [15:0] e7 = tbl[127:112];

    // entry takes part in the lookup and carries the identifier
    function ent_ok;
        input [15:0] e;
        input [5:0]  i;
        begin
            ent_ok = (e[5:0] == i) && ((e[9:8] == 2'b01) || (e[9:8] == 2'b10));
        end
    endfunction

    reg [15:0] sel;

    always @* begin
        hit = 1'b1;
        if      (ent_ok(e0, id)) begin idx = 3'd0; sel = e0; end
        else if (ent_ok(e1, id)) begin idx = 3'd1; sel = e1; end
        else if (ent_ok(e2, id)) begin idx = 3'd2; sel = e2; end
        else if (ent_ok(e3, id)) begin idx = 3'd3; sel = e3; end
        else if (ent_ok(e4, id)) begin idx = 3'd4; sel = e4; end
        else if (ent_ok(e5, id)) begin idx = 3'd5; sel = e5; end
        else if (ent_ok(e6, id)) begin idx = 3'd6; sel = e6; end
        else if (ent_ok(e7, id)) begin idx = 3'd7; sel = e7; end
        else begin
            hit = 1'b0;
            idx = 3'd0;
            sel = 16'd0;
        end
        mode = sel[9:8];
        len  = sel[14:12];
        cks  = sel[15];
    end
endmodule

// ----------------------------------------------------------------------------
// Protocol engine
// ----------------------------------------------------------------------------
module lin_engine (
    input  wire        clk,
    input  wire        rst_n,
    // configuration
    input  wire        en,
    input  wire        tol,
    input  wire [2:0]  rspdly,
    input  wire [11:0] nombt,
    input  wire [7:0]  hto,
    input  wire [15:0] wupth,
    input  wire [15:0] wuptx,
    input  wire        tx_arm,
    input  wire [2:0]  tx_ent,
    input  wire [63:0] txd,
    // command strobes (one PCLK cycle)
    input  wire        cmd_sleep,
    input  wire        cmd_wake,
    input  wire        cmd_abort,
    // line monitor
    input  wire        flv,
    input  wire        fall_now,
    input  wire        rise_now,
    input  wire [15:0] lowcnt_nxt,
    // table lookup
    output wire [5:0]  m_id,
    input  wire        m_hit,
    input  wire [2:0]  m_idx,
    input  wire [1:0]  m_mode,
    input  wire [2:0]  m_len,
    input  wire        m_cks,
    // pin
    output reg         lin_tx,
    // status
    output reg  [2:0]  phase,
    output wire        wktx,
    output reg  [12:0] bt,
    output reg  [15:0] span,
    output reg  [7:0]  pid,
    output reg  [3:0]  rlen,
    output reg  [63:0] stage,
    output wire [7:0]  hdr_pid,
    // events (valid on the edge they are evaluated)
    output reg         ev_brk,
    output reg         ev_hdr,
    output reg  [2:0]  hdr_ent,
    output reg  [1:0]  hdr_act,
    output reg         hdr_diag,
    output reg         ev_commit,
    output reg         ev_txdone,
    output reg         ev_sleep,
    output reg         ev_wake,
    output reg         ev_err,
    output reg  [3:0]  err_code,
    output reg  [3:0]  err_byte
);
    // engine phases (visible in STATUS.PHASE)
    localparam [2:0] PH_IDLE = 3'd0;
    localparam [2:0] PH_BRK  = 3'd1;
    localparam [2:0] PH_SYNC = 3'd2;
    localparam [2:0] PH_PID  = 3'd3;
    localparam [2:0] PH_RSP  = 3'd4;
    localparam [2:0] PH_TX   = 3'd5;
    localparam [2:0] PH_RX   = 3'd6;
    localparam [2:0] PH_SLP  = 3'd7;

    // wake-up transmit sub-state (only while sleeping)
    localparam [1:0] WK_NONE = 2'd0;
    localparam [1:0] WK_DRV  = 2'd1;
    localparam [1:0] WK_REL  = 2'd2;

    // error codes (ERRCAP.CODE)
    localparam [3:0] E_PAR  = 4'd1;
    localparam [3:0] E_SYN  = 4'd2;
    localparam [3:0] E_FRM  = 4'd3;
    localparam [3:0] E_CKS  = 4'd4;
    localparam [3:0] E_BIT  = 4'd5;
    localparam [3:0] E_HTO  = 4'd6;
    localparam [3:0] E_RTO  = 4'd7;
    localparam [3:0] E_ABRT = 4'd8;

    // ------------------------------------------------------------------
    // state registers
    // ------------------------------------------------------------------
    reg [1:0]  wk;
    reg [15:0] btmr;     // bit timer (receive sampling, transmit bits,
                         // response space, wake-up pulse length)
    reg [3:0]  bidx;     // bit index inside a byte: 0 start, 1..8 data, 9 stop
    reg        rxact;    // byte receiver is inside a byte
    reg [7:0]  shreg;    // byte shift register (receive and transmit)
    reg [3:0]  bcnt;     // response bytes completed in this frame
    reg [7:0]  acc;      // checksum sum with end-around carry
    reg [2:0]  secnt;    // sync falling edges seen
    reg [15:0] spcnt;    // sync span counter
    reg        hton;     // header timer running
    reg [19:0] htmr;     // header timer
    reg [19:0] rtmr;     // response timer

    // ------------------------------------------------------------------
    // next-state values
    // ------------------------------------------------------------------
    reg [2:0]  n_phase;
    reg [1:0]  n_wk;
    reg        n_tx;
    reg [15:0] n_btmr;
    reg [3:0]  n_bidx;
    reg        n_rxact;
    reg [7:0]  n_shreg;
    reg [3:0]  n_bcnt;
    reg [3:0]  n_rlen;
    reg [7:0]  n_pid;
    reg [7:0]  n_acc;
    reg [2:0]  n_secnt;
    reg [15:0] n_spcnt;
    reg [12:0] n_bt;
    reg [15:0] n_span;
    reg        n_hton;
    reg [19:0] n_htmr;
    reg [19:0] n_rtmr;
    reg [63:0] n_stage;

    assign wktx    = (wk != WK_NONE);
    assign m_id    = shreg[5:0];
    assign hdr_pid = shreg;

    // ------------------------------------------------------------------
    // helper functions
    // ------------------------------------------------------------------
    // 8-bit addition with end-around carry (LIN checksum arithmetic)
    function [7:0] addc;
        input [7:0] a;
        input [7:0] b;
        reg   [8:0] s;
        begin
            s    = {1'b0, a} + {1'b0, b};
            addc = s[7:0] + {7'd0, s[8]};
        end
    endfunction

    // byte select from a 64-bit buffer (byte 0 at bits 7:0)
    function [7:0] bsel;
        input [63:0] d;
        input [2:0]  i;
        begin
            case (i)
                3'd0:    bsel = d[7:0];
                3'd1:    bsel = d[15:8];
                3'd2:    bsel = d[23:16];
                3'd3:    bsel = d[31:24];
                3'd4:    bsel = d[39:32];
                3'd5:    bsel = d[47:40];
                3'd6:    bsel = d[55:48];
                default: bsel = d[63:56];
            endcase
        end
    endfunction

    // byte insert into a 64-bit buffer
    function [63:0] bput;
        input [63:0] d;
        input [2:0]  i;
        input [7:0]  b;
        reg   [63:0] r;
        begin
            r = d;
            case (i)
                3'd0:    r[7:0]   = b;
                3'd1:    r[15:8]  = b;
                3'd2:    r[23:16] = b;
                3'd3:    r[31:24] = b;
                3'd4:    r[39:32] = b;
                3'd5:    r[47:40] = b;
                3'd6:    r[55:48] = b;
                default: r[63:56] = b;
            endcase
            bput = r;
        end
    endfunction

    // ------------------------------------------------------------------
    // derived values
    // ------------------------------------------------------------------
    wire [15:0] bt16   = {3'd0, bt};
    wire [12:0] half   = {1'b0, bt[12:1]};
    wire [15:0] half16 = {3'd0, half};

    // accepted bit-time window around NOMBT
    wire [11:0] tolv   = tol ? {4'd0, nombt[11:4]} : {3'd0, nombt[11:3]};
    wire [13:0] wlo    = {2'd0, nombt} - {2'd0, tolv};
    wire [13:0] whi    = {2'd0, nombt} + {2'd0, tolv};
    // measured bit time = (span + 4) >> 3
    wire [16:0] spr    = {1'b0, spcnt} + 17'd4;
    wire [13:0] btm    = spr[16:3];
    wire        bt_ok  = (btm >= wlo) && (btm <= whi);

    // break threshold = 11 x NOMBT
    wire [15:0] thr    = {1'b0, nombt, 3'd0} + {3'd0, nombt, 1'b0} + {4'd0, nombt};
    wire        brk_det  = (lowcnt_nxt == thr);
    wire        wake_det = rise_now && (lowcnt_nxt >= wupth);

    // sync field limit: the fifth falling edge must arrive before the span
    // count reaches 16 x NOMBT (never more than 65520, so no wrap)
    wire [15:0] slim     = {nombt, 4'd0};
    wire        sync_slow = (secnt != 3'd0) && (spcnt >= slim);

    // header timer length = HTO x NOMBT
    wire [19:0] hto_len = {12'd0, hto} * {8'd0, nombt};
    wire        hto_exp = hton && (htmr == 20'd0);
    wire        rto_exp = (rtmr == 20'd0);

    // identifier checks on the byte just received
    wire        p0     = shreg[0] ^ shreg[1] ^ shreg[2] ^ shreg[4];
    wire        p1     = ~(shreg[1] ^ shreg[3] ^ shreg[4] ^ shreg[5]);
    wire        par_ok = (shreg[6] == p0) && (shreg[7] == p1);
    wire        diag   = (shreg[5:0] == 6'h3C);
    wire        clsid  = (shreg[5:0] == 6'h3C) || (shreg[5:0] == 6'h3D);
    wire [3:0]  newlen = diag ? 4'd8 : ({1'b0, m_len} + 4'd1);
    wire        newenh = m_cks & ~clsid;

    // response timer length = 14 x (N + 1) x BT
    wire [3:0]  n1      = newlen + 4'd1;
    wire [6:0]  k14     = {3'd0, n1} * 7'd14;
    wire [19:0] rto_len = {13'd0, k14} * {7'd0, bt};

    // response space = (BT - (BT >> 1)) + RSPDLY x BT
    wire [12:0] bt_rem   = bt - half;
    wire [15:0] rsp_wait = {3'd0, bt_rem} + ({13'd0, rspdly} * bt16);

    // next transmit data byte
    wire [2:0]  nxt_idx = bcnt[2:0] + 3'd1;
    wire [7:0]  tbyte   = bsel(txd, nxt_idx);

    // ------------------------------------------------------------------
    // byte receiver proposal (used in PH_PID and PH_RX)
    // ------------------------------------------------------------------
    reg        r_stop;
    reg        r_rxact;
    reg [3:0]  r_bidx;
    reg [15:0] r_btmr;
    reg [7:0]  r_shreg;

    always @* begin
        r_stop  = 1'b0;
        r_rxact = rxact;
        r_bidx  = bidx;
        r_btmr  = btmr;
        r_shreg = shreg;
        if (!rxact) begin
            if (fall_now) begin
                r_rxact = 1'b1;
                r_bidx  = 4'd0;
                r_btmr  = half16 - 16'd1;
            end
        end else if (btmr != 16'd0) begin
            r_btmr = btmr - 16'd1;
        end else begin
            if (bidx == 4'd0) begin
                if (flv) begin
                    r_rxact = 1'b0;            // false start
                end else begin
                    r_bidx = 4'd1;
                    r_btmr = bt16 - 16'd1;
                end
            end else if (bidx != 4'd9) begin
                r_shreg = {flv, shreg[7:1]};   // LSB first
                r_bidx  = bidx + 4'd1;
                r_btmr  = bt16 - 16'd1;
            end else begin
                r_stop  = 1'b1;                // stop bit sampled
                r_rxact = 1'b0;
            end
        end
    end

    // ------------------------------------------------------------------
    // engine next-state logic
    // ------------------------------------------------------------------
    always @* begin
        n_phase = phase;
        n_wk    = wk;
        n_tx    = lin_tx;
        n_btmr  = btmr;
        n_bidx  = bidx;
        n_rxact = rxact;
        n_shreg = shreg;
        n_bcnt  = bcnt;
        n_rlen  = rlen;
        n_pid   = pid;
        n_acc   = acc;
        n_secnt = secnt;
        n_spcnt = spcnt;
        n_bt    = bt;
        n_span  = span;
        n_hton  = hton;
        n_htmr  = htmr;
        n_rtmr  = rtmr;
        n_stage = stage;

        ev_brk    = 1'b0;
        ev_hdr    = 1'b0;
        hdr_ent   = 3'd0;
        hdr_act   = 2'd0;
        hdr_diag  = 1'b0;
        ev_commit = 1'b0;
        ev_txdone = 1'b0;
        ev_sleep  = 1'b0;
        ev_wake   = 1'b0;
        ev_err    = 1'b0;
        err_code  = 4'd0;
        err_byte  = 4'd0;

        if (!en) begin
            // block disabled: engine held idle, line released
            n_phase = PH_IDLE;
            n_wk    = WK_NONE;
            n_tx    = 1'b1;
            n_rxact = 1'b0;
            n_hton  = 1'b0;
            n_secnt = 3'd0;
        end else if (phase == PH_SLP) begin
            case (wk)
                WK_NONE: begin
                    if (cmd_wake) begin
                        n_wk   = WK_DRV;
                        n_tx   = 1'b0;
                        n_btmr = wuptx - 16'd1;
                    end else if (wake_det) begin
                        ev_wake = 1'b1;
                        n_phase = PH_IDLE;
                    end
                end
                WK_DRV: begin
                    if (btmr == 16'd0) begin
                        n_tx = 1'b1;
                        n_wk = WK_REL;
                    end else begin
                        n_btmr = btmr - 16'd1;
                    end
                end
                default: begin
                    // own pulse released: leave sleep on the next filtered
                    // rising edge
                    if (rise_now) begin
                        n_wk    = WK_NONE;
                        n_phase = PH_IDLE;
                    end
                end
            endcase
        end else if (cmd_sleep) begin
            n_phase  = PH_SLP;
            n_wk     = WK_NONE;
            ev_sleep = 1'b1;
            n_tx     = 1'b1;
            n_rxact  = 1'b0;
            n_hton   = 1'b0;
            n_secnt  = 3'd0;
        end else if (cmd_abort) begin
            n_phase = PH_IDLE;
            n_tx    = 1'b1;
            n_rxact = 1'b0;
            n_hton  = 1'b0;
            n_secnt = 3'd0;
        end else if (brk_det) begin
            ev_brk = 1'b1;
            // a response in transmission or reception is cut off
            if ((phase == PH_TX) || (phase == PH_RX)) begin
                ev_err   = 1'b1;
                err_code = E_ABRT;
                err_byte = bcnt;
            end
            n_phase = PH_BRK;
            n_tx    = 1'b1;
            n_rxact = 1'b0;
            n_secnt = 3'd0;
            n_hton  = (hto != 8'd0);
            n_htmr  = hto_len - 20'd1;
        end else begin
            case (phase)
                // ------------------------------------------------------
                PH_BRK: begin
                    if (hto_exp) begin
                        ev_err   = 1'b1;
                        err_code = E_HTO;
                        err_byte = 4'hF;
                        n_phase  = PH_IDLE;
                        n_hton   = 1'b0;
                    end else begin
                        if (hton) n_htmr = htmr - 20'd1;
                        if (rise_now) begin
                            n_phase = PH_SYNC;
                            n_secnt = 3'd0;
                        end
                    end
                end
                // ------------------------------------------------------
                PH_SYNC: begin
                    if (hto_exp) begin
                        ev_err   = 1'b1;
                        err_code = E_HTO;
                        err_byte = 4'hF;
                        n_phase  = PH_IDLE;
                        n_hton   = 1'b0;
                        n_secnt  = 3'd0;
                    end else begin
                        if (hton) n_htmr = htmr - 20'd1;
                        if (secnt != 3'd0) n_spcnt = spcnt + 16'd1;
                        if (fall_now && (secnt == 3'd4)) begin
                            // fifth falling edge: measurement complete
                            n_secnt = 3'd0;
                            n_span  = spcnt;
                            if (bt_ok) begin
                                n_bt    = btm[12:0];
                                n_phase = PH_PID;
                                n_rxact = 1'b0;
                            end else begin
                                ev_err   = 1'b1;
                                err_code = E_SYN;
                                err_byte = 4'hF;
                                n_phase  = PH_IDLE;
                                n_hton   = 1'b0;
                            end
                        end else if (sync_slow) begin
                            // no fifth falling edge in time
                            ev_err   = 1'b1;
                            err_code = E_SYN;
                            err_byte = 4'hF;
                            n_phase  = PH_IDLE;
                            n_hton   = 1'b0;
                            n_secnt  = 3'd0;
                        end else if (fall_now) begin
                            if (secnt == 3'd0) begin
                                n_secnt = 3'd1;
                                n_spcnt = 16'd1;
                            end else begin
                                n_secnt = secnt + 3'd1;
                            end
                        end
                    end
                end
                // ------------------------------------------------------
                PH_PID: begin
                    n_rxact = r_rxact;
                    n_bidx  = r_bidx;
                    n_btmr  = r_btmr;
                    n_shreg = r_shreg;
                    if (r_stop) begin
                        n_hton = 1'b0;
                        if (!flv) begin
                            ev_err   = 1'b1;
                            err_code = E_FRM;
                            err_byte = 4'hF;
                            n_phase  = PH_IDLE;
                        end else if (!par_ok) begin
                            ev_err   = 1'b1;
                            err_code = E_PAR;
                            err_byte = 4'hF;
                            n_phase  = PH_IDLE;
                        end else begin
                            ev_hdr   = 1'b1;
                            hdr_diag = diag;
                            n_pid    = shreg;
                            n_rlen   = newlen;
                            n_bcnt   = 4'd0;
                            n_acc    = newenh ? shreg : 8'd0;
                            if (diag) begin
                                hdr_act = 2'd2;
                                n_phase = PH_RX;
                                n_rtmr  = rto_len - 20'd1;
                                n_stage = 64'd0;
                            end else if (m_hit && (m_mode == 2'b01)) begin
                                hdr_ent = m_idx;
                                if (tx_arm && (tx_ent == m_idx)) begin
                                    hdr_act = 2'd1;
                                    n_phase = PH_RSP;
                                    n_btmr  = rsp_wait - 16'd1;
                                end else begin
                                    hdr_act = 2'd3;
                                    n_phase = PH_IDLE;
                                end
                            end else if (m_hit) begin
                                hdr_ent = m_idx;
                                hdr_act = 2'd2;
                                n_phase = PH_RX;
                                n_rtmr  = rto_len - 20'd1;
                                n_stage = 64'd0;
                            end else begin
                                hdr_act = 2'd0;
                                n_phase = PH_IDLE;
                            end
                        end
                    end else if (hto_exp) begin
                        ev_err   = 1'b1;
                        err_code = E_HTO;
                        err_byte = 4'hF;
                        n_phase  = PH_IDLE;
                        n_hton   = 1'b0;
                        n_rxact  = 1'b0;
                    end else if (hton) begin
                        n_htmr = htmr - 20'd1;
                    end
                end
                // ------------------------------------------------------
                PH_RSP: begin
                    if (btmr != 16'd0) begin
                        n_btmr = btmr - 16'd1;
                    end else begin
                        // first start bit
                        n_phase = PH_TX;
                        n_tx    = 1'b0;
                        n_bidx  = 4'd0;
                        n_bcnt  = 4'd0;
                        n_btmr  = bt16 - 16'd1;
                        n_shreg = txd[7:0];
                        n_acc   = addc(acc, txd[7:0]);
                    end
                end
                // ------------------------------------------------------
                PH_TX: begin
                    if (btmr != 16'd0) begin
                        n_btmr = btmr - 16'd1;
                    end else if (lin_tx && !flv) begin
                        // bit error: recessive sent, dominant seen
                        ev_err   = 1'b1;
                        err_code = E_BIT;
                        err_byte = bcnt;
                        n_tx     = 1'b1;
                        n_phase  = PH_IDLE;
                    end else if (bidx == 4'd9) begin
                        if (bcnt == rlen) begin
                            ev_txdone = 1'b1;
                            n_phase   = PH_IDLE;
                        end else begin
                            n_bcnt = bcnt + 4'd1;
                            n_bidx = 4'd0;
                            n_tx   = 1'b0;
                            n_btmr = bt16 - 16'd1;
                            if ((bcnt + 4'd1) == rlen) begin
                                n_shreg = ~acc;                 // checksum byte
                            end else begin
                                n_shreg = tbyte;
                                n_acc   = addc(acc, tbyte);
                            end
                        end
                    end else begin
                        n_bidx = bidx + 4'd1;
                        n_btmr = bt16 - 16'd1;
                        n_tx   = (bidx == 4'd8) ? 1'b1 : shreg[bidx[2:0]];
                    end
                end
                // ------------------------------------------------------
                PH_RX: begin
                    n_rxact = r_rxact;
                    n_bidx  = r_bidx;
                    n_btmr  = r_btmr;
                    n_shreg = r_shreg;
                    if (!rto_exp) n_rtmr = rtmr - 20'd1;
                    if (r_stop && (bcnt == rlen)) begin
                        // checksum byte complete (wins over the timeout)
                        if (!flv) begin
                            ev_err   = 1'b1;
                            err_code = E_FRM;
                            err_byte = bcnt;
                            n_phase  = PH_IDLE;
                        end else if (shreg != ~acc) begin
                            ev_err   = 1'b1;
                            err_code = E_CKS;
                            err_byte = bcnt;
                            n_phase  = PH_IDLE;
                        end else begin
                            ev_commit = 1'b1;
                            if ((pid[5:0] == 6'h3C) && (stage[7:0] == 8'h00)) begin
                                ev_sleep = 1'b1;
                                n_phase  = PH_SLP;
                                n_wk     = WK_NONE;
                            end else begin
                                n_phase = PH_IDLE;
                            end
                        end
                    end else if (rto_exp) begin
                        ev_err   = 1'b1;
                        err_code = E_RTO;
                        err_byte = bcnt;
                        n_phase  = PH_IDLE;
                        n_rxact  = 1'b0;
                    end else if (r_stop) begin
                        if (!flv) begin
                            ev_err   = 1'b1;
                            err_code = E_FRM;
                            err_byte = bcnt;
                            n_phase  = PH_IDLE;
                        end else begin
                            n_stage = bput(stage, bcnt[2:0], shreg);
                            n_acc   = addc(acc, shreg);
                            n_bcnt  = bcnt + 4'd1;
                        end
                    end
                end
                // ------------------------------------------------------
                default: begin
                    // PH_IDLE: wait for a break
                end
            endcase
        end
    end

    // ------------------------------------------------------------------
    // state registers
    // ------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            phase  <= PH_IDLE;
            wk     <= WK_NONE;
            lin_tx <= 1'b1;
            btmr   <= 16'd0;
            bidx   <= 4'd0;
            rxact  <= 1'b0;
            shreg  <= 8'd0;
            bcnt   <= 4'd0;
            rlen   <= 4'd0;
            pid    <= 8'd0;
            acc    <= 8'd0;
            secnt  <= 3'd0;
            spcnt  <= 16'd0;
            bt     <= 13'd0;
            span   <= 16'd0;
            hton   <= 1'b0;
            htmr   <= 20'd0;
            rtmr   <= 20'd0;
            stage  <= 64'd0;
        end else begin
            phase  <= n_phase;
            wk     <= n_wk;
            lin_tx <= n_tx;
            btmr   <= n_btmr;
            bidx   <= n_bidx;
            rxact  <= n_rxact;
            shreg  <= n_shreg;
            bcnt   <= n_bcnt;
            rlen   <= n_rlen;
            pid    <= n_pid;
            acc    <= n_acc;
            secnt  <= n_secnt;
            spcnt  <= n_spcnt;
            bt     <= n_bt;
            span   <= n_span;
            hton   <= n_hton;
            htmr   <= n_htmr;
            rtmr   <= n_rtmr;
            stage  <= n_stage;
        end
    end
endmodule

// ----------------------------------------------------------------------------
// Top level: APB3 slave, registers, flags, interrupt
// ----------------------------------------------------------------------------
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
    output wire        IRQ,
    input  wire        lin_rx_i,
    output wire        lin_tx_o
);
    // word offsets (PADDR[11:2])
    localparam [9:0] A_CTRL    = 10'h000;   // 0x000
    localparam [9:0] A_NOMBT   = 10'h001;   // 0x004
    localparam [9:0] A_HTOCFG  = 10'h002;   // 0x008
    localparam [9:0] A_WAKECFG = 10'h003;   // 0x00C
    localparam [9:0] A_CMD     = 10'h004;   // 0x010
    localparam [9:0] A_STATUS  = 10'h005;   // 0x014
    localparam [9:0] A_FLAGS   = 10'h006;   // 0x018
    localparam [9:0] A_IEN     = 10'h007;   // 0x01C
    localparam [9:0] A_BTMEAS  = 10'h008;   // 0x020
    localparam [9:0] A_LASTHDR = 10'h009;   // 0x024
    localparam [9:0] A_ERRCAP  = 10'h00A;   // 0x028
    localparam [9:0] A_TXCTL   = 10'h00B;   // 0x02C
    localparam [9:0] A_TXD0    = 10'h00C;   // 0x030
    localparam [9:0] A_TXD1    = 10'h00D;   // 0x034
    localparam [9:0] A_RXD0    = 10'h00E;   // 0x038
    localparam [9:0] A_RXD1    = 10'h00F;   // 0x03C
    localparam [9:0] A_RXINFO  = 10'h010;   // 0x040
    // response table: 0x080 .. 0x09C -> word offsets 0x020 .. 0x027

    // flag bit positions
    localparam F_BRK    = 0;
    localparam F_HDR    = 1;
    localparam F_RXDONE = 2;
    localparam F_TXDONE = 3;
    localparam F_SLEEP  = 4;
    localparam F_WAKE   = 5;
    localparam F_RXOVR  = 6;

    assign PREADY = 1'b1;

    wire       apb_wr = PSEL & PENABLE &  PWRITE;
    wire       apb_rd = PSEL & PENABLE & ~PWRITE;
    wire [9:0] wa     = PADDR[11:2];

    // ------------------------------------------------------------------
    // configuration registers
    // ------------------------------------------------------------------
    reg         ctl_en;
    reg         ctl_tol;
    reg  [3:0]  ctl_flen;
    reg  [2:0]  ctl_rsp;
    reg  [11:0] nombt;
    reg  [7:0]  hto;
    reg  [15:0] wupth;
    reg  [15:0] wuptx;
    reg  [15:0] ien;
    reg         tx_arm;
    reg  [2:0]  tx_ent;
    reg  [31:0] txd0;
    reg  [31:0] txd1;
    reg  [15:0] tbl0, tbl1, tbl2, tbl3, tbl4, tbl5, tbl6, tbl7;

    // command strobes
    reg         cmd_sleep;
    reg         cmd_wake;
    reg         cmd_abort;

    // status / capture registers
    reg  [15:0] flags;
    reg  [3:0]  ec_code;
    reg  [3:0]  ec_byte;
    reg         ec_valid;
    reg         ec_mult;
    reg  [31:0] rxd0;
    reg  [31:0] rxd1;
    reg  [7:0]  rxi_pid;
    reg  [3:0]  rxi_len;
    reg  [7:0]  lh_pid;
    reg  [2:0]  lh_ent;
    reg  [1:0]  lh_act;
    reg         lh_diag;

    // ------------------------------------------------------------------
    // submodules
    // ------------------------------------------------------------------
    wire        flv;
    wire        fall_now;
    wire        rise_now;
    wire [15:0] lowcnt_nxt;
    wire        eng_tx;

    wire        line_raw = lin_rx_i & eng_tx;
    assign      lin_tx_o = eng_tx;

    lin_line_mon u_mon (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .line_raw   (line_raw),
        .flen       (ctl_flen),
        .en         (ctl_en),
        .flv        (flv),
        .fall_now   (fall_now),
        .rise_now   (rise_now),
        .lowcnt_nxt (lowcnt_nxt)
    );

    wire [127:0] tbl_flat = {tbl7, tbl6, tbl5, tbl4, tbl3, tbl2, tbl1, tbl0};
    wire [5:0]   m_id;
    wire         m_hit;
    wire [2:0]   m_idx;
    wire [1:0]   m_mode;
    wire [2:0]   m_len;
    wire         m_cks;

    lin_tbl_match u_match (
        .tbl  (tbl_flat),
        .id   (m_id),
        .hit  (m_hit),
        .idx  (m_idx),
        .mode (m_mode),
        .len  (m_len),
        .cks  (m_cks)
    );

    wire [2:0]  phase;
    wire        wktx;
    wire [12:0] bt;
    wire [15:0] span;
    wire [7:0]  pid;
    wire [3:0]  rlen;
    wire [63:0] stage;
    wire [7:0]  hdr_pid;
    wire        ev_brk;
    wire        ev_hdr;
    wire [2:0]  hdr_ent;
    wire [1:0]  hdr_act;
    wire        hdr_diag;
    wire        ev_commit;
    wire        ev_txdone;
    wire        ev_sleep;
    wire        ev_wake;
    wire        ev_err;
    wire [3:0]  err_code;
    wire [3:0]  err_byte;

    lin_engine u_eng (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .en         (ctl_en),
        .tol        (ctl_tol),
        .rspdly     (ctl_rsp),
        .nombt      (nombt),
        .hto        (hto),
        .wupth      (wupth),
        .wuptx      (wuptx),
        .tx_arm     (tx_arm),
        .tx_ent     (tx_ent),
        .txd        ({txd1, txd0}),
        .cmd_sleep  (cmd_sleep),
        .cmd_wake   (cmd_wake),
        .cmd_abort  (cmd_abort),
        .flv        (flv),
        .fall_now   (fall_now),
        .rise_now   (rise_now),
        .lowcnt_nxt (lowcnt_nxt),
        .m_id       (m_id),
        .m_hit      (m_hit),
        .m_idx      (m_idx),
        .m_mode     (m_mode),
        .m_len      (m_len),
        .m_cks      (m_cks),
        .lin_tx     (eng_tx),
        .phase      (phase),
        .wktx       (wktx),
        .bt         (bt),
        .span       (span),
        .pid        (pid),
        .rlen       (rlen),
        .stage      (stage),
        .hdr_pid    (hdr_pid),
        .ev_brk     (ev_brk),
        .ev_hdr     (ev_hdr),
        .hdr_ent    (hdr_ent),
        .hdr_act    (hdr_act),
        .hdr_diag   (hdr_diag),
        .ev_commit  (ev_commit),
        .ev_txdone  (ev_txdone),
        .ev_sleep   (ev_sleep),
        .ev_wake    (ev_wake),
        .ev_err     (ev_err),
        .err_code   (err_code),
        .err_byte   (err_byte)
    );

    // the transmit buffer and its control are locked during a published
    // response (response space and transmission)
    wire tx_lock = (phase == 3'd4) || (phase == 3'd5);

    // ------------------------------------------------------------------
    // write decode
    // ------------------------------------------------------------------
    wire wr_ctrl    = apb_wr && (wa == A_CTRL);
    wire wr_nombt   = apb_wr && (wa == A_NOMBT);
    wire wr_htocfg  = apb_wr && (wa == A_HTOCFG);
    wire wr_wakecfg = apb_wr && (wa == A_WAKECFG);
    wire wr_cmd     = apb_wr && (wa == A_CMD);
    wire wr_flags   = apb_wr && (wa == A_FLAGS);
    wire wr_ien     = apb_wr && (wa == A_IEN);
    wire wr_txctl   = apb_wr && (wa == A_TXCTL) && !tx_lock;
    wire wr_txd0    = apb_wr && (wa == A_TXD0)  && !tx_lock;
    wire wr_txd1    = apb_wr && (wa == A_TXD1)  && !tx_lock;
    wire wr_tbl     = apb_wr && (wa[9:3] == 7'h04);
    wire rd_errcap  = apb_rd && (wa == A_ERRCAP);

    wire [11:0] nombt_w = (PWDATA[11:0] < 12'd24) ? 12'd24 : PWDATA[11:0];
    wire [15:0] wuptx_w = (PWDATA[31:16] < 16'd32) ? 16'd32 : PWDATA[31:16];
    wire [15:0] tbl_w   = {PWDATA[15:12], 2'b00, PWDATA[9:8], 2'b00, PWDATA[5:0]};

    // ------------------------------------------------------------------
    // configuration register writes
    // ------------------------------------------------------------------
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            ctl_en   <= 1'b0;
            ctl_tol  <= 1'b0;
            ctl_flen <= 4'd3;
            ctl_rsp  <= 3'd1;
            nombt    <= 12'd833;
            hto      <= 8'd48;
            wupth    <= 16'd2400;
            wuptx    <= 16'd4096;
            ien      <= 16'h0000;
        end else begin
            if (wr_ctrl) begin
                ctl_en   <= PWDATA[0];
                ctl_tol  <= PWDATA[1];
                ctl_flen <= PWDATA[7:4];
                ctl_rsp  <= PWDATA[10:8];
            end
            if (wr_nombt)  nombt <= nombt_w;
            if (wr_htocfg) hto   <= PWDATA[7:0];
            if (wr_wakecfg) begin
                wupth <= PWDATA[15:0];
                wuptx <= wuptx_w;
            end
            if (wr_ien) ien <= PWDATA[15:0] & 16'hFF7F;
        end
    end

    // command strobes: one cycle after the CMD write
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            cmd_sleep <= 1'b0;
            cmd_wake  <= 1'b0;
            cmd_abort <= 1'b0;
        end else begin
            cmd_sleep <= wr_cmd & PWDATA[0];
            cmd_wake  <= wr_cmd & PWDATA[1];
            cmd_abort <= wr_cmd & PWDATA[2];
        end
    end

    // response table
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            tbl0 <= 16'd0; tbl1 <= 16'd0; tbl2 <= 16'd0; tbl3 <= 16'd0;
            tbl4 <= 16'd0; tbl5 <= 16'd0; tbl6 <= 16'd0; tbl7 <= 16'd0;
        end else if (wr_tbl) begin
            case (wa[2:0])
                3'd0:    tbl0 <= tbl_w;
                3'd1:    tbl1 <= tbl_w;
                3'd2:    tbl2 <= tbl_w;
                3'd3:    tbl3 <= tbl_w;
                3'd4:    tbl4 <= tbl_w;
                3'd5:    tbl5 <= tbl_w;
                3'd6:    tbl6 <= tbl_w;
                default: tbl7 <= tbl_w;
            endcase
        end
    end

    // transmit buffer and control
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            tx_arm <= 1'b0;
            tx_ent <= 3'd0;
            txd0   <= 32'd0;
            txd1   <= 32'd0;
        end else begin
            if (wr_txctl) begin
                tx_arm <= PWDATA[0];
                tx_ent <= PWDATA[6:4];
            end else if (ev_txdone) begin
                tx_arm <= 1'b0;
            end
            if (wr_txd0) txd0 <= PWDATA;
            if (wr_txd1) txd1 <= PWDATA;
        end
    end

    // ------------------------------------------------------------------
    // event flags (W1C, hardware set wins)
    // ------------------------------------------------------------------
    reg [15:0] fset;
    always @* begin
        fset = 16'd0;
        fset[F_BRK]    = ev_brk;
        fset[F_HDR]    = ev_hdr;
        fset[F_RXDONE] = ev_commit;
        fset[F_TXDONE] = ev_txdone;
        fset[F_SLEEP]  = ev_sleep;
        fset[F_WAKE]   = ev_wake;
        fset[F_RXOVR]  = ev_commit & flags[F_RXDONE];
        if (ev_err) begin
            case (err_code)
                4'd1:    fset[8]  = 1'b1;
                4'd2:    fset[9]  = 1'b1;
                4'd3:    fset[10] = 1'b1;
                4'd4:    fset[11] = 1'b1;
                4'd5:    fset[12] = 1'b1;
                4'd6:    fset[13] = 1'b1;
                4'd7:    fset[14] = 1'b1;
                default: begin
                  // TODO: missing logic
                end
            endcase
        end
    end

    wire [15:0] fclr = wr_flags ? (PWDATA[15:0] & 16'hFF7F) : 16'd0;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) flags <= 16'd0;
        else          flags <= (flags & ~fclr) | fset;
    end

    assign IRQ = |(flags & ien);

    // ------------------------------------------------------------------
    // error capture (first error since the last read; read clears)
    // ------------------------------------------------------------------
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            ec_code  <= 4'd0;
            ec_byte  <= 4'd0;
            ec_valid <= 1'b0;
            ec_mult  <= 1'b0;
        end else if (ev_err) begin
            if (!ec_valid || rd_errcap) begin
                ec_code  <= err_code;
                ec_byte  <= err_byte;
                ec_valid <= 1'b1;
                ec_mult  <= 1'b0;
            end else begin
                ec_mult  <= 1'b1;
            end
        end else if (rd_errcap) begin
            ec_code  <= 4'd0;
            ec_byte  <= 4'd0;
            ec_valid <= 1'b0;
            ec_mult  <= 1'b0;
        end
    end

    // ------------------------------------------------------------------
    // header and receive capture
    // ------------------------------------------------------------------
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            lh_pid  <= 8'd0;
            lh_ent  <= 3'd0;
            lh_act  <= 2'd0;
            lh_diag <= 1'b0;
            rxd0    <= 32'd0;
            rxd1    <= 32'd0;
            rxi_pid <= 8'd0;
            rxi_len <= 4'd0;
        end else begin
            if (ev_hdr) begin
                lh_pid  <= hdr_pid;
                lh_ent  <= hdr_ent;
                lh_act  <= hdr_act;
                lh_diag <= hdr_diag;
            end
            if (ev_commit) begin
                rxd0    <= stage[31:0];
                rxd1    <= stage[63:32];
                rxi_pid <= pid;
                rxi_len <= rlen;
            end
        end
    end

    // ------------------------------------------------------------------
    // read mux (combinational, follows PADDR in every cycle)
    // ------------------------------------------------------------------
    always @* begin
        PRDATA = 32'd0;
        case (wa)
            A_CTRL:    PRDATA = {21'd0, ctl_rsp, ctl_flen, 2'b00, ctl_tol, ctl_en};
            A_NOMBT:   PRDATA = {20'd0, nombt};
            A_HTOCFG:  PRDATA = {24'd0, hto};
            A_WAKECFG: PRDATA = {wuptx, wupth};
            A_CMD:     PRDATA = 32'd0;
            A_STATUS:  PRDATA = {27'd0, flv, wktx, phase};
            A_FLAGS:   PRDATA = {16'd0, flags};
            A_IEN:     PRDATA = {16'd0, ien};
            A_BTMEAS:  PRDATA = {span, 3'd0, bt};
            A_LASTHDR: PRDATA = {17'd0, lh_diag, lh_act, 1'b0, lh_ent, lh_pid};
            A_ERRCAP:  PRDATA = {14'd0, ec_mult, ec_valid, 8'd0, ec_byte, ec_code};
            A_TXCTL:   PRDATA = {25'd0, tx_ent, 3'd0, tx_arm};
            A_TXD0:    PRDATA = txd0;
            A_TXD1:    PRDATA = txd1;
            A_RXD0:    PRDATA = rxd0;
            A_RXD1:    PRDATA = rxd1;
            A_RXINFO:  PRDATA = {20'd0, rxi_len, rxi_pid};
            10'h020:   PRDATA = {16'd0, tbl0};
            10'h021:   PRDATA = {16'd0, tbl1};
            10'h022:   PRDATA = {16'd0, tbl2};
            10'h023:   PRDATA = {16'd0, tbl3};
            10'h024:   PRDATA = {16'd0, tbl4};
            10'h025:   PRDATA = {16'd0, tbl5};
            10'h026:   PRDATA = {16'd0, tbl6};
            10'h027:   PRDATA = {16'd0, tbl7};
            default:   PRDATA = 32'd0;
        endcase
    end
endmodule
