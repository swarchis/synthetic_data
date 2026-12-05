// =============================================================================
// gen_r11_fable.v
//
// LIN responder node controller with an APB3 slave interface.
//
//   gen_lin           top level: APB registers, event flags, interrupt
//   gen_lin_infilter  two-stage synchronizer and programmable glitch filter
//   gen_lin_domdet    dominant-run timer: break and wake-up detection
//   gen_lin_bittimer  fractional bit timer (bit time in 1/8 PCLK cycles)
//   gen_lin_byterx    byte field receiver
//   gen_lin_pidpar    protected identifier parity check
//   gen_lin_addc      8-bit add with end-around carry (checksum step)
//   gen_lin_entry     one response table entry
//   gen_lin_table     response table: 8 entries, lookup by identifier
//   gen_lin_frame     frame sequencer: header, response receive, response send
//
// One clock (PCLK), one asynchronous active-low reset (PRESETn).
// =============================================================================


// -----------------------------------------------------------------------------
// Input path: two-stage synchronizer followed by a mismatch-count glitch filter.
// The filtered level changes when the synchronized level has differed from it
// on FLEN + 1 consecutive edges.
// -----------------------------------------------------------------------------
module gen_lin_infilter (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       line_i,     // bus level ANDed with the block's own drive
    input  wire [2:0] flen,       // filter length
    output wire       slvl,       // synchronized level
    output wire       flvl,       // filtered level
    output wire       fall_ev,    // filtered level becomes 0 on this edge
    output wire       rise_ev     // filtered level becomes 1 on this edge
);

    reg       sync1;
    reg       sync2;
    reg       filt;
    reg [2:0] mism;

    wire differ = (sync2 != filt);
    wire flip   = differ & (mism >= flen);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sync1 <= 1'b1;
            sync2 <= 1'b1;
        end else begin
            sync1 <= line_i;
            sync2 <= sync1;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            filt <= 1'b1;
            mism <= 3'd0;
        end else if (!differ) begin
            mism <= 3'd0;
        end else if (flip) begin
            filt <= sync2;
            mism <= 3'd0;
        end else begin
            mism <= mism + 3'd1;
        end
    end

    assign slvl    = sync2;
    assign flvl    = filt;
    assign fall_ev = flip & filt;
    assign rise_ev = flip & ~filt;

endmodule


// -----------------------------------------------------------------------------
// Dominant-run timer. Counts consecutive edges with the block enabled and the
// filtered level at 0, and compares the run length against the break threshold
// (11 bit times) and the wake-up threshold.
// -----------------------------------------------------------------------------
module gen_lin_domdet (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        en,
    input  wire        flvl,
    input  wire        asleep,
    input  wire [15:0] bittime,   // bit time in 1/8 PCLK cycles
    input  wire [15:0] wupth,     // wake-up threshold in PCLK cycles
    output wire        brk_ev,
    output wire        wake_ev
);

    reg [17:0] dom;               // edges of the current run already counted
    reg        used;              // run has already produced an event
    reg        slp_run;           // run began while the block was asleep

    // 11 bit times in PCLK cycles: floor(11 * bittime / 8)
    wire [19:0] bt11  = {1'b0, bittime, 3'b000} + {3'b000, bittime, 1'b0} + {4'b0000, bittime};
    wire [17:0] brkth = {1'b0, bt11[19:3]};

    wire        active  = en & ~flvl;
    wire [17:0] run_len = dom[17] ? dom : (dom + 18'd1);

    assign brk_ev  = active & ~asleep & ~used & (run_len >= brkth);
    assign wake_ev = active & asleep & slp_run & (run_len >= {2'b00, wupth});

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            dom     <= 18'd0;
            used    <= 1'b0;
            slp_run <= 1'b0;
        end else if (!active) begin
            dom     <= 18'd0;
            used    <= 1'b0;
            slp_run <= asleep;
        end else begin
            dom <= run_len;
            if (brk_ev | wake_ev)
                used <= 1'b1;
        end
    end

endmodule


// -----------------------------------------------------------------------------
// Fractional bit timer. The phase advances by 8 per PCLK cycle and a tick is
// produced each time it reaches the bit time (given in 1/8 PCLK cycles).
// "clr" restarts the phase at 0, or at half a bit time when "half" is set.
// -----------------------------------------------------------------------------
module gen_lin_bittimer (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        clr,
    input  wire        half,
    input  wire        run,
    input  wire [15:0] bittime,
    output wire        tick
);

    reg  [16:0] phase;
    wire [16:0] step = phase + 17'd8;
    wire        wrap = (step >= {1'b0, bittime});

    assign tick = run & wrap;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            phase <= 17'd0;
        else if (clr)
            phase <= half ? {2'b00, bittime[15:1]} : 17'd0;
        else if (run)
            phase <= wrap ? (step - {1'b0, bittime}) : step;
    end

endmodule


// -----------------------------------------------------------------------------
// Byte field receiver. A falling edge of the filtered level starts a field.
// Ten samples follow, each at the middle of a bit: start bit, eight data bits
// (least significant first) and the stop bit.
// -----------------------------------------------------------------------------
module gen_lin_byterx (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        arm,       // start edges are accepted
    input  wire        kill,      // receiving ends on this edge
    input  wire        flvl,
    input  wire        fall_ev,
    input  wire [15:0] bittime,
    output wire        busy,
    output wire        done,      // stop bit sample taken on this edge
    output wire        ferr,      // valid with done: stop bit sampled as 0
    output wire [7:0]  data       // valid with done: received byte
);

    reg       active;
    reg [3:0] bitn;
    reg [7:0] shreg;

    wire start = arm & ~active & fall_ev;
    wire tick;

    gen_lin_bittimer u_tmr (
        .clk     (clk),
        .rst_n   (rst_n),
        .clr     (start),
        .half    (1'b1),
        .run     (active),
        .bittime (bittime),
        .tick    (tick)
    );

    wire sample = active & tick;

    assign busy = active;
    assign done = sample & (bitn == 4'd9);
    assign ferr = ~flvl;
    assign data = shreg;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            active <= 1'b0;
            bitn   <= 4'd0;
            shreg  <= 8'h00;
        end else if (kill) begin
            active <= 1'b0;
        end else if (!active) begin
            if (start) begin
                active <= 1'b1;
                bitn   <= 4'd0;
            end
        end else if (sample) begin
            if (bitn == 4'd0) begin
                // start bit check: a 1 here abandons the field
                if (flvl)
                    active <= 1'b0;
                else
                    bitn <= 4'd1;
            end else if (bitn == 4'd9) begin
                active <= 1'b0;
            end else begin
                shreg <= {flvl, shreg[7:1]};
                bitn  <= bitn + 4'd1;
            end
        end
    end

endmodule


// -----------------------------------------------------------------------------
// Protected identifier parity.
//   P0 (bit 6) = ID0 ^ ID1 ^ ID2 ^ ID4
//   P1 (bit 7) = ~(ID1 ^ ID3 ^ ID4 ^ ID5)
// -----------------------------------------------------------------------------
module gen_lin_pidpar (
    input  wire [7:0] pid,
    output wire       ok
);

    wire p0 = pid[0] ^ pid[1] ^ pid[2] ^ pid[4];
    wire p1 = ~(pid[1] ^ pid[3] ^ pid[4] ^ pid[5]);

    assign ok = (pid[6] == p0) & (pid[7] == p1);

endmodule


// -----------------------------------------------------------------------------
// Checksum step: 8-bit addition where a carry out of bit 7 is added back in.
// -----------------------------------------------------------------------------
module gen_lin_addc (
    input  wire [7:0] a,
    input  wire [7:0] b,
    output wire [7:0] s
);

    wire [8:0] t = {1'b0, a} + {1'b0, b};

    assign s = t[7:0] + {7'd0, t[8]};

endmodule


// -----------------------------------------------------------------------------
// One response table entry: {CKS, DLC[2:0], MODE[1:0], ID[5:0]}.
// MODE 1 (subscribe) and MODE 2 (publish) take part in the lookup.
// -----------------------------------------------------------------------------
module gen_lin_entry (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        we,
    input  wire [11:0] wdata,
    input  wire [5:0]  lk_id,
    output wire [11:0] q,
    output wire        match
);

    reg [5:0] id;
    reg [1:0] mode;
    reg [2:0] dlc;
    reg       cks;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            id   <= 6'd0;
            mode <= 2'd0;
            dlc  <= 3'd0;
            cks  <= 1'b0;
        end else if (we) begin
            id   <= wdata[5:0];
            mode <= wdata[7:6];
            dlc  <= wdata[10:8];
            cks  <= wdata[11];
        end
    end

    assign q     = {cks, dlc, mode, id};
    assign match = (id == lk_id) & ((mode == 2'd1) | (mode == 2'd2));

endmodule


// -----------------------------------------------------------------------------
// Response table: eight entries, register access and lookup by identifier.
// When several entries match, the lowest-numbered one is used.
// -----------------------------------------------------------------------------
module gen_lin_table (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        wr,
    input  wire [2:0]  widx,
    input  wire [11:0] wdata,
    input  wire [2:0]  ridx,
    output reg  [11:0] rdata,
    input  wire [5:0]  lk_id,
    output wire        lk_hit,
    output wire        lk_pub,
    output wire [2:0]  lk_idx,
    output wire [2:0]  lk_dlc,
    output wire        lk_cks
);

    wire [11:0] q0;
    wire [11:0] q1;
    wire [11:0] q2;
    wire [11:0] q3;
    wire [11:0] q4;
    wire [11:0] q5;
    wire [11:0] q6;
    wire [11:0] q7;
    wire [7:0]  match;

    gen_lin_entry u_e0 (.clk(clk), .rst_n(rst_n), .we(wr & (widx == 3'd0)),
                        .wdata(wdata), .lk_id(lk_id), .q(q0), .match(match[0]));
    gen_lin_entry u_e1 (.clk(clk), .rst_n(rst_n), .we(wr & (widx == 3'd1)),
                        .wdata(wdata), .lk_id(lk_id), .q(q1), .match(match[1]));
    gen_lin_entry u_e2 (.clk(clk), .rst_n(rst_n), .we(wr & (widx == 3'd2)),
                        .wdata(wdata), .lk_id(lk_id), .q(q2), .match(match[2]));
    gen_lin_entry u_e3 (.clk(clk), .rst_n(rst_n), .we(wr & (widx == 3'd3)),
                        .wdata(wdata), .lk_id(lk_id), .q(q3), .match(match[3]));
    gen_lin_entry u_e4 (.clk(clk), .rst_n(rst_n), .we(wr & (widx == 3'd4)),
                        .wdata(wdata), .lk_id(lk_id), .q(q4), .match(match[4]));
    gen_lin_entry u_e5 (.clk(clk), .rst_n(rst_n), .we(wr & (widx == 3'd5)),
                        .wdata(wdata), .lk_id(lk_id), .q(q5), .match(match[5]));
    gen_lin_entry u_e6 (.clk(clk), .rst_n(rst_n), .we(wr & (widx == 3'd6)),
                        .wdata(wdata), .lk_id(lk_id), .q(q6), .match(match[6]));
    gen_lin_entry u_e7 (.clk(clk), .rst_n(rst_n), .we(wr & (widx == 3'd7)),
                        .wdata(wdata), .lk_id(lk_id), .q(q7), .match(match[7]));

    // register read
    always @* begin
        case (ridx)
            3'd0:    rdata = q0;
            3'd1:    rdata = q1;
            3'd2:    rdata = q2;
            3'd3:    rdata = q3;
            3'd4:    rdata = q4;
            3'd5:    rdata = q5;
            3'd6:    rdata = q6;
            default: rdata = q7;
        endcase
    end

    // lookup: lowest matching entry
    reg [2:0]  hit_idx;
    reg [11:0] hit_q;

    always @* begin
        if (match[0]) begin
            hit_idx = 3'd0;
            hit_q   = q0;
        end else if (match[1]) begin
            hit_idx = 3'd1;
            hit_q   = q1;
        end else if (match[2]) begin
            hit_idx = 3'd2;
            hit_q   = q2;
        end else if (match[3]) begin
            hit_idx = 3'd3;
            hit_q   = q3;
        end else if (match[4]) begin
            hit_idx = 3'd4;
            hit_q   = q4;
        end else if (match[5]) begin
            hit_idx = 3'd5;
            hit_q   = q5;
        end else if (match[6]) begin
            hit_idx = 3'd6;
            hit_q   = q6;
        end else begin
            hit_idx = 3'd7;
            hit_q   = q7;
        end
    end

    assign lk_hit = |match;
    assign lk_idx = hit_idx;
    assign lk_pub = (hit_q[7:6] == 2'd2);
    assign lk_dlc = hit_q[10:8];
    assign lk_cks = hit_q[11];

endmodule


// -----------------------------------------------------------------------------
// Frame sequencer.
//
// Header:   break event -> break end -> sync field measurement (five falling
//           edges) -> identifier field -> table lookup.
// Response: receive (subscribe) with checksum check and response timeout, or
//           transmit (publish) with read-back check of every recessive bit.
// -----------------------------------------------------------------------------
module gen_lin_frame (
    input  wire        clk,
    input  wire        rst_n,
    // configuration
    input  wire        en,
    input  wire        aben,
    input  wire        slpen,
    input  wire [2:0]  txdly,
    input  wire [15:0] bittime,
    input  wire [15:0] btmin,
    input  wire [15:0] btmax,
    input  wire [15:0] hdrto,
    // commands, each valid for the edge on which the register write completes
    input  wire        cmd_arm,
    input  wire [2:0]  cmd_idx,
    input  wire        cmd_cancel,
    input  wire        cmd_sleep,
    input  wire        cmd_wake,
    // filtered line
    input  wire        flvl,
    input  wire        fall_ev,
    input  wire        rise_ev,
    // dominant-run events
    input  wire        brk_ev,
    input  wire        wake_ev,
    // response table lookup
    output wire [5:0]  lk_id,
    input  wire        lk_hit,
    input  wire        lk_pub,
    input  wire [2:0]  lk_idx,
    input  wire [2:0]  lk_dlc,
    input  wire        lk_cks,
    // transmit data buffer and receive buffer lock
    input  wire [63:0] txd,
    input  wire        rx_lock,
    // status
    output reg  [3:0]  state,
    output wire        rxbusy,
    output reg         txrdy,
    output reg  [2:0]  txsel,
    output reg         txo,
    output reg  [15:0] synccap,
    output wire        bt_load,
    output wire [15:0] bt_val,
    output reg  [7:0]  pidcap,
    output reg         mhit,
    output reg  [2:0]  midx,
    output reg  [3:0]  rxcnt,
    output reg  [3:0]  txcnt,
    output reg  [63:0] rxd,
    output reg  [7:0]  rxpid,
    output reg  [3:0]  rxlen,
    output reg  [2:0]  rxidx,
    output wire [3:0]  ebyte,
    output wire [3:0]  ebit,
    // events
    output wire        ev_hdr,
    output wire        ev_rxdone,
    output wire        ev_txdone,
    output wire        ev_sleep,
    output wire        ev_norsp,
    output wire        ev_txmiss,
    output wire        ev_rxovr,
    output wire        ev_syncerr,
    output wire        ev_parerr,
    output wire        ev_framerr,
    output wire        ev_ckserr,
    output wire        ev_biterr,
    output wire        ev_hdrto,
    output wire        ev_rspto,
    output wire        ev_fabt
);

    localparam [3:0] ST_IDLE = 4'd0;
    localparam [3:0] ST_BRK  = 4'd1;
    localparam [3:0] ST_SYN0 = 4'd2;
    localparam [3:0] ST_SYN1 = 4'd3;
    localparam [3:0] ST_PID  = 4'd4;
    localparam [3:0] ST_RXR  = 4'd5;
    localparam [3:0] ST_TXW  = 4'd6;
    localparam [3:0] ST_TXR  = 4'd7;
    localparam [3:0] ST_SLP  = 4'd8;

    wire st_idle = (state == ST_IDLE);
    wire st_brk  = (state == ST_BRK);
    wire st_syn0 = (state == ST_SYN0);
    wire st_syn1 = (state == ST_SYN1);
    wire st_pid  = (state == ST_PID);
    wire st_rxr  = (state == ST_RXR);
    wire st_txw  = (state == ST_TXW);
    wire st_txr  = (state == ST_TXR);
    wire st_slp  = (state == ST_SLP);
    wire in_hdr  = st_brk | st_syn0 | st_syn1 | st_pid;

    // Frame steps happen only when nothing of higher priority occurs.
    wire seq_run = en & ~cmd_sleep & ~brk_ev;

    // -------------------------------------------------------------------------
    // Header timer: PCLK cycles since the break event.
    // -------------------------------------------------------------------------
    reg  [15:0] htmr;
    wire [16:0] htmr_inc = {1'b0, htmr} + 17'd1;
    wire        hto_hit  = (htmr_inc >= {1'b0, hdrto});

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            htmr <= 16'd0;
        else if (brk_ev)
            htmr <= 16'd0;
        else if (in_hdr)
            htmr <= htmr_inc[15:0];
    end

    // -------------------------------------------------------------------------
    // Byte field receiver (identifier field and subscribed response fields).
    // -------------------------------------------------------------------------
    wire       rx_arm = st_pid | st_rxr;
    wire       rx_kill;
    wire       rx_done;
    wire       rx_ferr;
    wire [7:0] rx_data;

    gen_lin_byterx u_rx (
        .clk     (clk),
        .rst_n   (rst_n),
        .arm     (rx_arm),
        .kill    (rx_kill),
        .flvl    (flvl),
        .fall_ev (fall_ev),
        .bittime (bittime),
        .busy    (rxbusy),
        .done    (rx_done),
        .ferr    (rx_ferr),
        .data    (rx_data)
    );

    wire par_ok;

    gen_lin_pidpar u_par (
        .pid (rx_data),
        .ok  (par_ok)
    );

    assign lk_id = rx_data[5:0];

    // -------------------------------------------------------------------------
    // Header events.
    // -------------------------------------------------------------------------
    reg [15:0] mcnt;              // sync field measurement
    reg [2:0]  ecnt;              // falling edges seen in the sync field

    wire pid_done  = st_pid & rx_done;
    wire e_hdrto   = seq_run & in_hdr & hto_hit & ~pid_done;
    wire hdr_step  = seq_run & in_hdr & ~hto_hit;

    wire e_brkend  = hdr_step & st_brk & rise_ev;
    wire e_synst   = hdr_step & st_syn0 & fall_ev;
    wire e_synedge = hdr_step & st_syn1 & fall_ev;
    wire e_synlast = e_synedge & (ecnt == 3'd4);
    wire syn_inrng = (mcnt >= btmin) & (mcnt <= btmax);
    wire e_synok   = e_synlast & syn_inrng;
    wire e_synbad  = e_synlast & ~syn_inrng;

    wire e_pid     = seq_run & pid_done;
    wire e_pidfe   = e_pid & rx_ferr;
    wire e_pidpe   = e_pid & ~rx_ferr & ~par_ok;
    wire e_pidok   = e_pid & ~rx_ferr & par_ok;

    wire pub_rdy   = txrdy & (txsel == lk_idx);
    wire e_sub     = e_pidok & lk_hit & ~lk_pub;
    wire e_pub     = e_pidok & lk_hit & lk_pub & pub_rdy;
    wire e_txmiss  = e_pidok & lk_hit & lk_pub & ~pub_rdy;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            mcnt <= 16'd0;
            ecnt <= 3'd0;
        end else if (e_synst) begin
            mcnt <= 16'd1;
            ecnt <= 3'd1;
        end else if (st_syn1) begin
            mcnt <= mcnt + 16'd1;
            if (e_synedge)
                ecnt <= ecnt + 3'd1;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            synccap <= 16'd0;
        else if (e_synlast)
            synccap <= mcnt;
    end

    assign bt_load = e_synok & aben;
    assign bt_val  = mcnt;

    // -------------------------------------------------------------------------
    // Frame parameters, taken from the table when the identifier field ends.
    // -------------------------------------------------------------------------
    reg [7:0] cur_pid;
    reg [2:0] cur_idx;
    reg [3:0] cur_len;            // number of data bytes, 1 to 8

    // Identifiers 0x3C and 0x3D (diagnostic frames) always carry eight data
    // bytes and the classic checksum.
    wire diag = (lk_id == 6'h3C) | (lk_id == 6'h3D);
    wire enh  = lk_cks & ~diag;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cur_pid <= 8'h00;
            cur_idx <= 3'd0;
            cur_len <= 4'd1;
        end else if (e_sub | e_pub) begin
            cur_pid <= rx_data;
            cur_idx <= lk_idx;
            cur_len <= diag ? 4'd8 : ({1'b0, lk_dlc} + 4'd1);
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pidcap <= 8'h00;
            mhit   <= 1'b0;
            midx   <= 3'd0;
        end else if (e_pid) begin
            pidcap <= rx_data;
            mhit   <= e_pidok & lk_hit;
            midx   <= (e_pidok & lk_hit) ? lk_idx : 3'd0;
        end
    end

    // -------------------------------------------------------------------------
    // Response timer: bit times since the identifier field ended. Used for the
    // response timeout (subscribe) and the response space (publish).
    // -------------------------------------------------------------------------
    wire       f_clr = e_sub | e_pub;
    wire       f_run = st_rxr | st_txw;
    wire       ftick;
    reg  [7:0] rcnt;
    wire [7:0] rcnt_inc = rcnt + 8'd1;

    gen_lin_bittimer u_ftmr (
        .clk     (clk),
        .rst_n   (rst_n),
        .clr     (f_clr),
        .half    (1'b0),
        .run     (f_run),
        .bittime (bittime),
        .tick    (ftick)
    );

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            rcnt <= 8'd0;
        else if (f_clr)
            rcnt <= 8'd0;
        else if (ftick)
            rcnt <= rcnt_inc;
    end

    // response timeout limit: 14 bit times per byte field, N + 1 fields
    wire [3:0] nfld = cur_len + 4'd1;
    wire [7:0] rlim = {nfld, 4'b0000} - {3'b000, nfld, 1'b0};

    // -------------------------------------------------------------------------
    // Subscribed response events.
    // -------------------------------------------------------------------------
    reg  [7:0]  csum;
    reg  [63:0] wbuf;

    wire rto_hit   = st_rxr & ftick & (rcnt_inc == rlim);
    wire rx_last   = st_rxr & rx_done & (rxcnt == cur_len);
    wire e_rxlast  = seq_run & rx_last;
    wire e_rto     = seq_run & rto_hit & ~rx_last;
    wire e_rxbyte  = seq_run & st_rxr & rx_done & ~rx_last & ~rto_hit;
    wire cks_ok    = (rx_data == ~csum);
    wire e_rxfe    = (e_rxlast | e_rxbyte) & rx_ferr;
    wire e_rxstore = e_rxbyte & ~rx_ferr;
    wire e_rxcke   = e_rxlast & ~rx_ferr & ~cks_ok;
    wire e_rxok    = e_rxlast & ~rx_ferr & cks_ok;
    wire e_rxcopy  = e_rxok & ~rx_lock;
    wire e_rxovr   = e_rxok & rx_lock;
    wire e_gosleep = e_rxok & slpen & (cur_pid[5:0] == 6'h3C) & (wbuf[7:0] == 8'h00);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            rxcnt <= 4'd0;
        else if (e_sub)
            rxcnt <= 4'd0;
        else if (e_rxstore | (e_rxlast & ~rx_ferr))
            rxcnt <= rxcnt + 4'd1;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wbuf <= 64'd0;
        end else if (e_sub) begin
            // bytes beyond the frame length stay 0
            wbuf <= 64'd0;
        end else if (e_rxstore) begin
            case (rxcnt[2:0])
                3'd0:    wbuf[7:0]   <= rx_data;
                3'd1:    wbuf[15:8]  <= rx_data;
                3'd2:    wbuf[23:16] <= rx_data;
                3'd3:    wbuf[31:24] <= rx_data;
                3'd4:    wbuf[39:32] <= rx_data;
                3'd5:    wbuf[47:40] <= rx_data;
                3'd6:    wbuf[55:48] <= rx_data;
                default: wbuf[63:56] <= rx_data;
            endcase
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rxd   <= 64'd0;
            rxpid <= 8'h00;
            rxlen <= 4'd0;
            rxidx <= 3'd0;
        end else if (e_rxcopy) begin
            rxd   <= wbuf;
            rxpid <= cur_pid;
            rxlen <= cur_len;
            rxidx <= cur_idx;
        end
    end

    // -------------------------------------------------------------------------
    // Published response: response space, then byte fields with read-back.
    // tbit is the bit being driven: 0 start, 1 to 8 data bits, 9 stop.
    // tbyte is the field being driven: 0 to N - 1 data, N checksum.
    // -------------------------------------------------------------------------
    reg  [3:0] tbit;
    reg  [3:0] tbyte;
    reg  [7:0] tsh;
    reg        txerr;
    wire       ttick;

    wire e_txstart = seq_run & st_txw & ftick & (rcnt >= {5'd0, txdly});
    wire e_txtick  = seq_run & st_txr & ttick;
    wire e_biterr  = e_txtick & txo & ~flvl & ~txerr;
    wire e_txbord  = e_txtick & (tbit == 4'd9);
    wire tx_fail   = txerr | e_biterr;
    wire e_txstop  = e_txbord & tx_fail;
    wire e_txdone  = e_txbord & ~tx_fail & (tbyte == cur_len);
    wire e_txnext  = e_txbord & ~tx_fail & (tbyte != cur_len);

    gen_lin_bittimer u_ttmr (
        .clk     (clk),
        .rst_n   (rst_n),
        .clr     (e_txstart | e_txnext),
        .half    (1'b0),
        .run     (st_txr),
        .bittime (bittime),
        .tick    (ttick)
    );

    // transmit data byte i for i = 1 to 7 (byte 0 is loaded when the response
    // starts)
    function [7:0] byte_of;
        input [63:0] d;
        input [2:0]  i;
        begin
            case (i)
                3'd1:    byte_of = d[15:8];
                3'd2:    byte_of = d[23:16];
                3'd3:    byte_of = d[31:24];
                3'd4:    byte_of = d[39:32];
                3'd5:    byte_of = d[47:40];
                3'd6:    byte_of = d[55:48];
                default: byte_of = d[63:56];
            endcase
        end
    endfunction

    wire [3:0] tbyte_n  = tbyte + 4'd1;
    wire       nxt_cks  = (tbyte_n == cur_len);
    wire [7:0] nxt_data = byte_of(txd, tbyte_n[2:0]);
    wire [7:0] nxt_byte = nxt_cks ? ~csum : nxt_data;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            txo   <= 1'b1;
            tbit  <= 4'd0;
            tbyte <= 4'd0;
            tsh   <= 8'h00;
            txerr <= 1'b0;
        end else if (!en | cmd_sleep | brk_ev) begin
            txo   <= 1'b1;
        end else if (e_txstart) begin
            txo   <= 1'b0;
            tbit  <= 4'd0;
            tbyte <= 4'd0;
            tsh   <= txd[7:0];
            txerr <= 1'b0;
        end else if (e_txtick) begin
            if (e_biterr)
                txerr <= 1'b1;
            if (tbit == 4'd9) begin
                if (e_txnext) begin
                    txo   <= 1'b0;
                    tbit  <= 4'd0;
                    tbyte <= tbyte_n;
                    tsh   <= nxt_byte;
                end
            end else if (tbit == 4'd8) begin
                txo  <= 1'b1;
                tbit <= 4'd9;
            end else begin
                txo  <= tsh[0];
                tsh  <= {1'b0, tsh[7:1]};
                tbit <= tbit + 4'd1;
            end
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            txcnt <= 4'd0;
        else if (e_pub)
            txcnt <= 4'd0;
        else if (e_txbord)
            txcnt <= txcnt + 4'd1;
    end

    // -------------------------------------------------------------------------
    // Checksum accumulator, shared by receive and transmit.
    // -------------------------------------------------------------------------
    wire [7:0] add_b = st_rxr ? rx_data : (st_txw ? txd[7:0] : nxt_data);
    wire [7:0] add_s;

    gen_lin_addc u_addc (
        .a (csum),
        .b (add_b),
        .s (add_s)
    );

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            csum <= 8'h00;
        else if (e_sub | e_pub)
            csum <= enh ? rx_data : 8'h00;
        else if (e_rxstore | e_txstart | (e_txnext & ~nxt_cks))
            csum <= add_s;
    end

    // -------------------------------------------------------------------------
    // Pending response (armed by software, consumed by a completed transmit).
    // -------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            txrdy <= 1'b0;
            txsel <= 3'd0;
        end else if (!en) begin
            txrdy <= 1'b0;
        end else if (cmd_arm) begin
            txrdy <= 1'b1;
            txsel <= cmd_idx;
        end else if (cmd_cancel | e_txdone) begin
            txrdy <= 1'b0;
        end
    end

    // -------------------------------------------------------------------------
    // State register.
    // -------------------------------------------------------------------------
    reg [3:0] state_n;

    always @* begin
        state_n = state;
        if (!en) begin
            state_n = ST_IDLE;
        end else if (cmd_sleep) begin
            state_n = ST_SLP;
        end else if (st_slp) begin
            if (wake_ev | cmd_wake)
                state_n = ST_IDLE;
        end else if (brk_ev) begin
            state_n = rise_ev ? ST_SYN0 : ST_BRK;
        end else if (e_hdrto | e_synbad | e_pidfe | e_pidpe | e_txmiss) begin
            state_n = ST_IDLE;
        end else if (e_rto | e_rxfe | e_rxcke | e_txstop | e_txdone) begin
            state_n = ST_IDLE;
        end else if (e_brkend) begin
            state_n = ST_SYN0;
        end else if (e_synst) begin
            state_n = ST_SYN1;
        end else if (e_synok) begin
            state_n = ST_PID;
        end else if (e_pidok) begin
            if (e_sub)
                state_n = ST_RXR;
            else if (e_pub)
                state_n = ST_TXW;
            else
                state_n = ST_IDLE;
        end else if (e_rxok) begin
            state_n = e_gosleep ? ST_SLP : ST_IDLE;
        end else if (e_txstart) begin
            state_n = ST_TXR;
        end
    end

    assign rx_kill = (state_n != ST_PID) & (state_n != ST_RXR);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            state <= ST_IDLE;
        else
            state <= state_n;
    end

    // -------------------------------------------------------------------------
    // Error capture context and event outputs.
    // -------------------------------------------------------------------------
    assign ebyte = st_rxr ? rxcnt : (st_txr ? tbyte : 4'd0);
    assign ebit  = st_txr ? tbit : 4'd0;

    assign ev_hdr     = e_pidok;
    assign ev_rxdone  = e_rxcopy;
    assign ev_txdone  = e_txdone;
    assign ev_sleep   = e_gosleep;
    assign ev_norsp   = e_rto & (rxcnt == 4'd0);
    assign ev_txmiss  = e_txmiss;
    assign ev_rxovr   = e_rxovr;
    assign ev_syncerr = e_synbad;
    assign ev_parerr  = e_pidpe;
    assign ev_framerr = e_pidfe | e_rxfe;
    assign ev_ckserr  = e_rxcke;
    assign ev_biterr  = e_biterr;
    assign ev_hdrto   = e_hdrto;
    assign ev_rspto   = e_rto & (rxcnt != 4'd0);
    assign ev_fabt    = brk_ev & ~st_idle;

endmodule


// -----------------------------------------------------------------------------
// Top level: APB3 slave, registers, event flags and interrupt.
// -----------------------------------------------------------------------------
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

    // register word numbers (PADDR[7:2])
    localparam [5:0] A_CTRL    = 6'h00;
    localparam [5:0] A_CMD     = 6'h01;
    localparam [5:0] A_STATUS  = 6'h02;
    localparam [5:0] A_IFLAG   = 6'h03;
    localparam [5:0] A_IEN     = 6'h04;
    localparam [5:0] A_IPEND   = 6'h05;
    localparam [5:0] A_BITTIME = 6'h06;
    localparam [5:0] A_BTMIN   = 6'h07;
    localparam [5:0] A_BTMAX   = 6'h08;
    localparam [5:0] A_SYNCCAP = 6'h09;
    localparam [5:0] A_HDRTO   = 6'h0A;
    localparam [5:0] A_WUPTH   = 6'h0B;
    localparam [5:0] A_FRINFO  = 6'h0C;
    localparam [5:0] A_ERRCAP  = 6'h0D;
    localparam [5:0] A_ERRCNT  = 6'h0E;
    localparam [5:0] A_TXD0    = 6'h18;
    localparam [5:0] A_TXD1    = 6'h19;
    localparam [5:0] A_RXD0    = 6'h1A;
    localparam [5:0] A_RXD1    = 6'h1B;
    localparam [5:0] A_RXINFO  = 6'h1C;

    localparam [15:0] BT_FLOOR  = 16'd96;       // shortest supported bit time
    localparam [23:0] FLAG_MASK = 24'hFF03FF;   // implemented flag bits

    // -------------------------------------------------------------------------
    // APB decode
    // -------------------------------------------------------------------------
    wire       apb_wr = PSEL & PENABLE & PWRITE;
    wire [5:0] aidx   = PADDR[7:2];
    wire       a_ent  = (aidx[5:3] == 3'b010);  // 0x40 to 0x5C

    wire wr_ctrl    = apb_wr & (aidx == A_CTRL);
    wire wr_cmd     = apb_wr & (aidx == A_CMD);
    wire wr_iflag   = apb_wr & (aidx == A_IFLAG);
    wire wr_ien     = apb_wr & (aidx == A_IEN);
    wire wr_bittime = apb_wr & (aidx == A_BITTIME);
    wire wr_btmin   = apb_wr & (aidx == A_BTMIN);
    wire wr_btmax   = apb_wr & (aidx == A_BTMAX);
    wire wr_hdrto   = apb_wr & (aidx == A_HDRTO);
    wire wr_wupth   = apb_wr & (aidx == A_WUPTH);
    wire wr_errcap  = apb_wr & (aidx == A_ERRCAP);
    wire wr_errcnt  = apb_wr & (aidx == A_ERRCNT);
    wire wr_ent     = apb_wr & a_ent;
    wire wr_txd0    = apb_wr & (aidx == A_TXD0);
    wire wr_txd1    = apb_wr & (aidx == A_TXD1);

    wire unused_ok = &{1'b0, PADDR[31:8], PADDR[1:0]};

    // -------------------------------------------------------------------------
    // Configuration registers
    // -------------------------------------------------------------------------
    reg        en;
    reg        aben;
    reg        slpen;
    reg [2:0]  flen;
    reg [2:0]  txdly;
    reg [15:0] bittime;
    reg [15:0] btmin;
    reg [15:0] btmax;
    reg [15:0] hdrto;
    reg [15:0] wupth;
    reg [63:0] txd;
    reg [23:0] ien;

    // signals from the frame sequencer
    wire [3:0]  state;
    wire        rxbusy;
    wire        txrdy;
    wire [2:0]  txsel;
    wire        txo;
    wire [15:0] synccap;
    wire        bt_load;
    wire [15:0] bt_val;
    wire [7:0]  pidcap;
    wire        mhit;
    wire [2:0]  midx;
    wire [3:0]  rxcnt;
    wire [3:0]  txcnt;
    wire [63:0] rxd;
    wire [7:0]  rxpid;
    wire [3:0]  rxlen;
    wire [2:0]  rxidx;
    wire [3:0]  ebyte;
    wire [3:0]  ebit;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            en    <= 1'b0;
            aben  <= 1'b1;
            slpen <= 1'b0;
            flen  <= 3'd3;
            txdly <= 3'd1;
        end else if (wr_ctrl) begin
            en    <= PWDATA[0];
            aben  <= PWDATA[1];
            slpen <= PWDATA[2];
            flen  <= PWDATA[6:4];
            txdly <= PWDATA[10:8];
        end
    end

    // Bit time: loaded by an accepted sync field measurement, or written by
    // software while no frame is in progress. Values below the floor are
    // stored as the floor.
    wire        st_quiet = (state == 4'd0) | (state == 4'd8);
    wire [15:0] bt_wval  = (PWDATA[15:0] <= BT_FLOOR) ? BT_FLOOR : PWDATA[15:0];

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            bittime <= 16'd3333;
        else if (bt_load)
            bittime <= bt_val;
        else if (wr_bittime & st_quiet)
            bittime <= bt_wval;
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            btmin <= 16'd2866;
            btmax <= 16'd3800;
            hdrto <= 16'd15250;
            wupth <= 16'd1200;
        end else begin
            if (wr_btmin)
                btmin <= bt_wval;
            if (wr_btmax)
                btmax <= PWDATA[15:0];
            if (wr_hdrto)
                hdrto <= PWDATA[15:0];
            if (wr_wupth)
                wupth <= PWDATA[15:0];
        end
    end

    // Transmit data buffer: locked while a response is pending.
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            txd <= 64'd0;
        end else if (!txrdy) begin
            if (wr_txd0)
                txd[31:0] <= PWDATA;
            if (wr_txd1)
                txd[63:32] <= PWDATA;
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            ien <= 24'd0;
        else if (wr_ien)
            ien <= PWDATA[23:0] & FLAG_MASK;
    end

    // -------------------------------------------------------------------------
    // Commands
    // -------------------------------------------------------------------------
    wire       cmd_arm    = wr_cmd & PWDATA[0];
    wire       cmd_cancel = wr_cmd & PWDATA[1];
    wire       cmd_sleep  = wr_cmd & PWDATA[2];
    wire       cmd_wake   = wr_cmd & PWDATA[3];
    wire [2:0] cmd_idx    = PWDATA[6:4];

    // -------------------------------------------------------------------------
    // Input path
    // -------------------------------------------------------------------------
    wire line_lvl = lin_rx_i & txo;
    wire slvl;
    wire flvl;
    wire fall_ev;
    wire rise_ev;

    gen_lin_infilter u_filt (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .line_i  (line_lvl),
        .flen    (flen),
        .slvl    (slvl),
        .flvl    (flvl),
        .fall_ev (fall_ev),
        .rise_ev (rise_ev)
    );

    // -------------------------------------------------------------------------
    // Break and wake-up detection
    // -------------------------------------------------------------------------
    wire brk_ev;
    wire wake_ev;

    gen_lin_domdet u_dom (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .en      (en),
        .flvl    (flvl),
        .asleep  (state == 4'd8),
        .bittime (bittime),
        .wupth   (wupth),
        .brk_ev  (brk_ev),
        .wake_ev (wake_ev)
    );

    // -------------------------------------------------------------------------
    // Response table
    // -------------------------------------------------------------------------
    wire [11:0] ent_q;
    wire [5:0]  lk_id;
    wire        lk_hit;
    wire        lk_pub;
    wire [2:0]  lk_idx;
    wire [2:0]  lk_dlc;
    wire        lk_cks;

    gen_lin_table u_tab (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .wr     (wr_ent),
        .widx   (aidx[2:0]),
        .wdata  (PWDATA[11:0]),
        .ridx   (aidx[2:0]),
        .rdata  (ent_q),
        .lk_id  (lk_id),
        .lk_hit (lk_hit),
        .lk_pub (lk_pub),
        .lk_idx (lk_idx),
        .lk_dlc (lk_dlc),
        .lk_cks (lk_cks)
    );

    // -------------------------------------------------------------------------
    // Frame sequencer
    // -------------------------------------------------------------------------
    reg  [23:0] iflag;
    wire        ev_hdr;
    wire        ev_rxdone;
    wire        ev_txdone;
    wire        ev_sleep;
    wire        ev_norsp;
    wire        ev_txmiss;
    wire        ev_rxovr;
    wire        ev_syncerr;
    wire        ev_parerr;
    wire        ev_framerr;
    wire        ev_ckserr;
    wire        ev_biterr;
    wire        ev_hdrto;
    wire        ev_rspto;
    wire        ev_fabt;

    gen_lin_frame u_frame (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .en         (en),
        .aben       (aben),
        .slpen      (slpen),
        .txdly      (txdly),
        .bittime    (bittime),
        .btmin      (btmin),
        .btmax      (btmax),
        .hdrto      (hdrto),
        .cmd_arm    (cmd_arm),
        .cmd_idx    (cmd_idx),
        .cmd_cancel (cmd_cancel),
        .cmd_sleep  (cmd_sleep),
        .cmd_wake   (cmd_wake),
        .flvl       (flvl),
        .fall_ev    (fall_ev),
        .rise_ev    (rise_ev),
        .brk_ev     (brk_ev),
        .wake_ev    (wake_ev),
        .lk_id      (lk_id),
        .lk_hit     (lk_hit),
        .lk_pub     (lk_pub),
        .lk_idx     (lk_idx),
        .lk_dlc     (lk_dlc),
        .lk_cks     (lk_cks),
        .txd        (txd),
        .rx_lock    (iflag[2]),
        .state      (state),
        .rxbusy     (rxbusy),
        .txrdy      (txrdy),
        .txsel      (txsel),
        .txo        (txo),
        .synccap    (synccap),
        .bt_load    (bt_load),
        .bt_val     (bt_val),
        .pidcap     (pidcap),
        .mhit       (mhit),
        .midx       (midx),
        .rxcnt      (rxcnt),
        .txcnt      (txcnt),
        .rxd        (rxd),
        .rxpid      (rxpid),
        .rxlen      (rxlen),
        .rxidx      (rxidx),
        .ebyte      (ebyte),
        .ebit       (ebit),
        .ev_hdr     (ev_hdr),
        .ev_rxdone  (ev_rxdone),
        .ev_txdone  (ev_txdone),
        .ev_sleep   (ev_sleep),
        .ev_norsp   (ev_norsp),
        .ev_txmiss  (ev_txmiss),
        .ev_rxovr   (ev_rxovr),
        .ev_syncerr (ev_syncerr),
        .ev_parerr  (ev_parerr),
        .ev_framerr (ev_framerr),
        .ev_ckserr  (ev_ckserr),
        .ev_biterr  (ev_biterr),
        .ev_hdrto   (ev_hdrto),
        .ev_rspto   (ev_rspto),
        .ev_fabt    (ev_fabt)
    );

    // -------------------------------------------------------------------------
    // Error capture, error counter and event flags
    // -------------------------------------------------------------------------
    reg        errv;
    reg [3:0]  ecode;
    reg [3:0]  ebyte_r;
    reg [3:0]  ebit_r;
    reg [3:0]  estate;
    reg [7:0]  errcnt;

    wire [7:0] err_vec  = {ev_fabt, ev_rspto, ev_hdrto, ev_biterr,
                           ev_ckserr, ev_framerr, ev_parerr, ev_syncerr};
    wire       err_ev   = |err_vec;
    wire [3:0] err_code = ev_syncerr ? 4'd1 :
                          ev_parerr  ? 4'd2 :
                          ev_framerr ? 4'd3 :
                          ev_ckserr  ? 4'd4 :
                          ev_biterr  ? 4'd5 :
                          ev_hdrto   ? 4'd6 :
                          ev_rspto   ? 4'd7 : 4'd8;

    wire errv_clr  = wr_errcap & PWDATA[31];
    wire err_take  = err_ev & (~errv | errv_clr);
    wire ev_errovr = err_ev & errv & ~errv_clr;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            errv    <= 1'b0;
            ecode   <= 4'd0;
            ebyte_r <= 4'd0;
            ebit_r  <= 4'd0;
            estate  <= 4'd0;
        end else if (err_take) begin
            errv    <= 1'b1;
            ecode   <= err_code;
            ebyte_r <= ebyte;
            ebit_r  <= ebit;
            estate  <= state;
        end else if (errv_clr) begin
            errv    <= 1'b0;
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            errcnt <= 8'd0;
        else if (wr_errcnt)
            errcnt <= PWDATA[7:0];
        else if (err_ev & (errcnt != 8'hFF))
            errcnt <= errcnt + 8'd1;
    end

    wire [23:0] ev_set = {err_vec, 6'b000000,
                          ev_errovr, ev_rxovr, ev_txmiss, ev_norsp, ev_sleep,
                          wake_ev, ev_txdone, ev_rxdone, ev_hdr, brk_ev};
    wire [23:0] w1c    = wr_iflag ? PWDATA[23:0] : 24'd0;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            iflag <= 24'd0;
        else
            iflag <= (iflag & ~w1c) | ev_set;
    end

    // -------------------------------------------------------------------------
    // Read data
    // -------------------------------------------------------------------------
    reg [31:0] rdata;

    always @* begin
        if (a_ent) begin
            rdata = {20'd0, ent_q};
        end else begin
            case (aidx)
                A_CTRL:    rdata = {21'd0, txdly, 1'b0, flen, 1'b0, slpen, aben, en};
                A_STATUS:  rdata = {20'd0, txsel, txrdy, 1'b0, rxbusy, slvl, flvl, state};
                A_IFLAG:   rdata = {8'd0, iflag};
                A_IEN:     rdata = {8'd0, ien};
                A_IPEND:   rdata = {8'd0, iflag & ien};
                A_BITTIME: rdata = {16'd0, bittime};
                A_BTMIN:   rdata = {16'd0, btmin};
                A_BTMAX:   rdata = {16'd0, btmax};
                A_SYNCCAP: rdata = {16'd0, synccap};
                A_HDRTO:   rdata = {16'd0, hdrto};
                A_WUPTH:   rdata = {16'd0, wupth};
                A_FRINFO:  rdata = {12'd0, txcnt, rxcnt, mhit, midx, pidcap};
                A_ERRCAP:  rdata = {errv, 15'd0, estate, ebit_r, ebyte_r, ecode};
                A_ERRCNT:  rdata = {24'd0, errcnt};
                A_TXD0:    rdata = txd[31:0];
                A_TXD1:    rdata = txd[63:32];
                A_RXD0:    rdata = rxd[31:0];
                A_RXD1:    rdata = rxd[63:32];
                A_RXINFO:  rdata = {17'd0, rxidx, rxlen, rxpid};
                default:   rdata = 32'd0;
            endcase
        end
    end

    assign PRDATA   = rdata;
    assign PREADY   = 1'b1;
    assign IRQ      = |(iflag & ien);
    assign lin_tx_o = txo;

endmodule
