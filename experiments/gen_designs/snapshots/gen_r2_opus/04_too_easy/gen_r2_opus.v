//============================================================================
// gen_r2_opus.v
//
// SPI NOR flash controller with an APB3 slave interface.
//
// Modules in this file:
//   gen_spiflash : top level - APB register file, command queue (one active
//                  and one pending command), error and interrupt logic
//   spif_engine  : SPI transaction sequencer - chip-select timing, SCK
//                  generation, bit shifting, write-enable prefix, data
//                  backpressure or drop handling, stall watchdog, automatic
//                  status polling and abort
//   spif_rxcap   : MISO capture - programmable sample delay pipeline and
//                  receive byte assembly
//   spif_tbase   : free-running timebase prescaler for the poll interval and
//                  the stall watchdog
//   spif_fifo    : 8-entry x 8-bit synchronous FIFO (instantiated for TX and
//                  for RX)
//
// Clock PCLK, reset PRESETn (active low, asynchronous). Every flip-flop in
// the design has an asynchronous reset value.
//============================================================================

//----------------------------------------------------------------------------
// spif_fifo : 8 x 8-bit FIFO
//
// - A push is accepted only when the level is below 8 before the edge.
// - A pop is accepted only when the level is above 0 before the edge.
// - Accepted push and pop on the same edge leave the level unchanged.
// - flush empties the FIFO on its edge and overrides push/pop bookkeeping.
// - rdata is the entry at the read pointer (combinational).
//----------------------------------------------------------------------------
module spif_fifo (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       flush,
    input  wire       push,
    input  wire [7:0] wdata,
    input  wire       pop,
    output wire [7:0] rdata,
    output wire [3:0] level
);

    reg [63:0] mem;
    reg [2:0]  wptr;
    reg [2:0]  rptr;
    reg [3:0]  lvl;

    wire do_push = push & (lvl != 4'd8);
    wire do_pop  = pop  & (lvl != 4'd0);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            mem  <= 64'd0;
            wptr <= 3'd0;
            rptr <= 3'd0;
            lvl  <= 4'd0;
        end else begin
            if (do_push)
                mem[{wptr, 3'b000} +: 8] <= wdata;

            if (flush) begin
                wptr <= 3'd0;
                rptr <= 3'd0;
                lvl  <= 4'd0;
            end else begin
                if (do_push)
                    wptr <= wptr + 3'd1;
                if (do_pop)
                    rptr <= rptr + 3'd1;
                case ({do_push, do_pop})
                    2'b10:   lvl <= lvl + 4'd1;
                    2'b01:   lvl <= lvl - 4'd1;
                    default: lvl <= lvl;
                endcase
            end
        end
    end

    assign rdata = mem[{rptr, 3'b000} +: 8];
    assign level = lvl;

endmodule

//----------------------------------------------------------------------------
// spif_tbase : timebase
//
// A down-counter that runs at all times. When it is 0 it reloads from div,
// otherwise it decrements. tick is high in every cycle in which the counter
// is 0, so ticks are div+1 cycles apart; a new div is used at the next
// reload.
//----------------------------------------------------------------------------
module spif_tbase (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [7:0] div,
    output wire       tick
);

    reg [7:0] cnt;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            cnt <= 8'd0;
        else if (cnt == 8'd0)
            cnt <= div;
        else
            cnt <= cnt - 8'd1;
    end

    assign tick = (cnt == 8'd0);

endmodule

//----------------------------------------------------------------------------
// spif_rxcap : MISO capture with programmable sample delay
//
// The sequencer raises nom at the nominal sample point of every received
// bit. With dly = 0 the bit is sampled on that edge; with dly = 1..3 the
// sample request travels through a 3-slot delay line and the bit is sampled
// dly edges later. Each request carries two tags: last (bit 0 of its byte)
// and stat (status byte rather than read data byte). The sample of a request
// tagged last completes the byte: done is high on that edge and byte_o is
// the assembled byte (the seven earlier samples and the current MISO level).
//
// cancel drops every request still in the delay line and suppresses the
// sample of the current edge.
//
// dat_open is high when a read data byte has had its last nominal sample
// point on or before this edge but has not completed before this edge.
//----------------------------------------------------------------------------
module spif_rxcap (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [1:0] dly,
    input  wire       nom,
    input  wire       nom_last,
    input  wire       nom_stat,
    input  wire       cancel,
    input  wire       miso,
    output wire       done,
    output wire       done_stat,
    output wire [7:0] byte_o,
    output wire       dat_open
);

    reg [2:0] pv;     // request valid, slot 0 fires on the next edge
    reg [2:0] pl;     // request is the last bit of its byte
    reg [2:0] ps;     // request belongs to a status byte
    reg [6:0] asm_q;  // the samples taken so far, newest in bit 0

    wire now0 = nom & (dly == 2'd0);
    wire ins1 = nom & (dly == 2'd1);
    wire ins2 = nom & (dly == 2'd2);
    wire ins3 = nom & (dly == 2'd3);

    wire fire   = (now0 | pv[0]) & (~cancel);
    wire f_last = now0 ? nom_last : pl[0];
    wire f_stat = now0 ? nom_stat : ps[0];

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pv    <= 3'd0;
            pl    <= 3'd0;
            ps    <= 3'd0;
            asm_q <= 7'd0;
        end else begin
            if (cancel) begin
                pv <= 3'd0;
                pl <= 3'd0;
                ps <= 3'd0;
            end else begin
                pv[0] <= pv[1] | ins1;
                pl[0] <= ins1 ? nom_last : pl[1];
                ps[0] <= ins1 ? nom_stat : ps[1];
                pv[1] <= pv[2] | ins2;
                pl[1] <= ins2 ? nom_last : pl[2];
                ps[1] <= ins2 ? nom_stat : ps[2];
                pv[2] <= ins3;
                pl[2] <= ins3 & nom_last;
                ps[2] <= ins3 & nom_stat;
            end
            if (fire)
                asm_q <= {asm_q[5:0], miso};
        end
    end

    assign done      = fire & f_last;
    assign done_stat = f_stat;
    assign byte_o    = {asm_q, miso};
    assign dat_open  = (pv[0] & pl[0] & ~ps[0]) |
                       (pv[1] & pl[1] & ~ps[1]) |
                       (pv[2] & pl[2] & ~ps[2]) |
                       (nom & nom_last & ~nom_stat);

endmodule

//----------------------------------------------------------------------------
// spif_engine : SPI transaction sequencer
//
// A transaction is one chip-select low period:
//   setup -> opcode (8) -> address (0/24/32) -> dummy (0..15) -> data bytes
//   -> hold
// Each bit is a low half-period followed by a high half-period; each
// half-period lasts DIV+1 PCLK cycles, DIV being reloaded at the start of
// every half-period.
//
// A command consists of an optional write-enable transaction (opcode only),
// its main transaction and, when its POLL bit is 1, a sequence of
// status-read transactions that ends when the selected status bit reaches
// the target value (done, or fail if an error-mask bit is set) or the read
// count reaches PMAX (timeout). The command descriptor is latched when the
// command starts; the poll compare settings are latched when the polling
// phase starts.
//
// In stall mode a stalled data phase is watched: after STO timebase ticks of
// stall the transaction is closed and the command times out. The main
// transaction of a write command starts only when the TX FIFO holds the
// transfer start level (min of TXST, LEN + 1 and 8).
//----------------------------------------------------------------------------
module spif_engine (
    input  wire        clk,
    input  wire        rst_n,

    // live configuration
    input  wire        cfg_mode3,
    input  wire        cfg_smpl,
    input  wire        cfg_drop,
    input  wire [1:0]  cfg_rsd,
    input  wire [7:0]  cfg_div,
    input  wire [3:0]  cfg_css,
    input  wire [3:0]  cfg_csh,
    input  wire [7:0]  cfg_csd,
    input  wire [7:0]  cfg_pop,
    input  wire [2:0]  cfg_pbit,
    input  wire        cfg_pval,
    input  wire [7:0]  cfg_pmax,
    input  wire [7:0]  cfg_emask,
    input  wire [15:0] cfg_pint,
    input  wire [7:0]  cfg_wrop,
    input  wire [7:0]  cfg_sto,
    input  wire [3:0]  cfg_txst,
    input  wire        tb_tick,

    // command interface
    input  wire        start,
    input  wire [29:0] start_cmd,
    input  wire [31:0] start_addr,
    input  wire        abort,

    // TX FIFO
    input  wire [3:0]  tx_level,
    input  wire [7:0]  tx_data,
    output wire        tx_pop,

    // RX FIFO
    input  wire [3:0]  rx_level,
    output wire        rx_push,
    output wire [7:0]  rx_data,

    // status and events
    output wire        busy,
    output wire        polling,
    output wire        stalled,
    output reg  [7:0]  poll_sr,
    output reg  [7:0]  poll_cnt,
    output wire        ev_done,
    output wire        ev_tmo,
    output wire        ev_fail,
    output wire        ev_txunf,
    output wire        ev_wdog,
    output wire        ev_ainc,
    output wire [31:0] ainc_val,

    // SPI pins
    output reg         sck_o,
    output reg         cs_n_o,
    output reg         mosi_o,
    input  wire        miso_i
);

    //------------------------------------------------------------------
    // encodings
    //------------------------------------------------------------------
    localparam [2:0] ST_IDLE  = 3'd0;   // no active command
    localparam [2:0] ST_WAIT  = 3'd1;   // command active, CS high
    localparam [2:0] ST_SETUP = 3'd2;   // CS low, before first bit
    localparam [2:0] ST_SHIFT = 3'd3;   // inside a bit
    localparam [2:0] ST_STALL = 3'd4;   // waiting for TX data / RX room
    localparam [2:0] ST_HOLD  = 3'd5;   // CS low, after last bit

    localparam [1:0] SG_OPC = 2'd0;
    localparam [1:0] SG_ADR = 2'd1;
    localparam [1:0] SG_DMY = 2'd2;
    localparam [1:0] SG_DAT = 2'd3;

    localparam [1:0] NX_ADR  = 2'd0;
    localparam [1:0] NX_DMY  = 2'd1;
    localparam [1:0] NX_DAT  = 2'd2;
    localparam [1:0] NX_HOLD = 2'd3;

    //------------------------------------------------------------------
    // state
    //------------------------------------------------------------------
    reg [2:0]  st;        // sequencer state
    reg [1:0]  seg;       // current segment of the transaction
    reg [7:0]  cnt;       // half-period / setup / hold down-counter
    reg        ph;        // 0: low half-period, 1: high half-period
    reg [5:0]  bits;      // bits left in the segment, current one included
    reg [11:0] bytes;     // data bytes left after the current one
    reg [31:0] sh;        // outgoing shift register (MSB first)
    reg [7:0]  dcnt;      // deselect counter
    reg [15:0] icnt;      // poll interval counter (timebase ticks)
    reg [7:0]  scnt;      // stall watchdog count (timebase ticks)
    reg        wph;       // current/next transaction is the write enable
    reg        srd;       // current/next transaction is a status read
    reg        abt;       // abort seen during this transaction
    reg        wdt;       // this transaction was closed by the watchdog
    reg        pph;       // polling phase of the command
    reg        m3;        // captured MODE3 for this transaction
    reg        sm;        // captured SMPL for this transaction
    reg        dr;        // captured DROP for this transaction
    reg [1:0]  rd;        // captured RSD for this transaction
    reg [31:0] acap;      // address captured when the command started

    // active command descriptor (latched at start)
    reg [7:0]  c_op;
    reg [1:0]  c_amode;
    reg [3:0]  c_dummy;
    reg [1:0]  c_dir;
    reg [11:0] c_len;
    reg        c_poll;

    // poll compare settings (latched when the polling phase starts)
    reg [2:0]  q_pbit;
    reg        q_pval;
    reg [7:0]  q_pmax;
    reg [7:0]  q_emask;

    //------------------------------------------------------------------
    // decode of the active command
    //------------------------------------------------------------------
    wire has_addr = (c_amode == 2'd1) | (c_amode == 2'd2);
    wire has_dmy  = (c_dummy != 4'd0);
    wire has_dat  = (c_dir == 2'd1) | (c_dir == 2'd2);
    wire is_rd    = srd | (c_dir == 2'd1);
    wire is_wr    = (~srd) & (c_dir == 2'd2);

    wire [31:0] aval = (c_amode == 2'd1) ? {acap[23:0], 8'd0} : acap;

    //------------------------------------------------------------------
    // bit timing
    //------------------------------------------------------------------
    wire cz       = (cnt == 8'd0);
    wire in_shift = (st == ST_SHIFT);
    wire in_stall = (st == ST_STALL);
    wire bit_end  = in_shift & cz & ph;
    wire seg_end  = bit_end & (bits == 6'd1);

    // nominal MISO sample point: end of the low half-period (SMPL = 0) or
    // end of the high half-period (SMPL = 1) of every bit of a read byte
    wire nom_smp  = in_shift & cz & (seg == SG_DAT) & is_rd & (ph == sm);
    wire nom_last = (bits == 6'd1);

    //------------------------------------------------------------------
    // next segment after the current one ends
    //------------------------------------------------------------------
    reg [1:0] nxt;
    always @* begin
        case (seg)
            SG_OPC: begin
                if (srd)
                    nxt = NX_DAT;
                else if (wph)
                    nxt = NX_HOLD;
                else if (has_addr)
                    nxt = NX_ADR;
                else if (has_dmy)
                    nxt = NX_DMY;
                else if (has_dat)
                    nxt = NX_DAT;
                else
                    nxt = NX_HOLD;
            end
            SG_ADR: begin
                if (has_dmy)
                    nxt = NX_DMY;
                else if (has_dat)
                    nxt = NX_DAT;
                else
                    nxt = NX_HOLD;
            end
            SG_DMY: begin
                if (has_dat)
                    nxt = NX_DAT;
                else
                    nxt = NX_HOLD;
            end
            default: begin
                if (bytes != 12'd0)
                    nxt = NX_DAT;
                else
                    nxt = NX_HOLD;
            end
        endcase
    end

    //------------------------------------------------------------------
    // abort classification
    //------------------------------------------------------------------
    wire busy_i    = (st != ST_IDLE);
    wire cs_active = (st == ST_SETUP) | in_shift | in_stall;
    wire abort_cs  = abort & cs_active;
    wire cancel    = abort & busy_i;

    //------------------------------------------------------------------
    // MISO capture
    //------------------------------------------------------------------
    wire       cap_done;
    wire       cap_stat;
    wire [7:0] cap_byte;
    wire       dat_open;

    spif_rxcap u_rxcap (
        .clk       (clk),
        .rst_n     (rst_n),
        .dly       (rd),
        .nom       (nom_smp),
        .nom_last  (nom_last),
        .nom_stat  (srd),
        .cancel    (cancel),
        .miso      (miso_i),
        .done      (cap_done),
        .done_stat (cap_stat),
        .byte_o    (cap_byte),
        .dat_open  (dat_open)
    );

    wire stat_done = cap_done & cap_stat;

    //------------------------------------------------------------------
    // data phase: backpressure (DROP = 0) or drop handling (DROP = 1)
    //------------------------------------------------------------------
    // RX room: a read data byte that has not completed before this edge is
    // counted, APB pops are not.
    wire rx_room  = srd | (dat_open ? (rx_level <= 4'd6) : (rx_level <= 4'd7));
    wire tx_avail = (tx_level != 4'd0);
    wire dat_ok   = dr | (is_wr ? tx_avail : rx_room);
    wire want_dat = (seg_end & (nxt == NX_DAT)) | in_stall;
    wire dat_go   = want_dat & dat_ok & (~abort);
    // byte sent for a write: the TX FIFO head, or 0xFF on underrun
    wire [7:0] tx_byte = tx_avail ? tx_data : 8'hFF;

    assign tx_pop   = dat_go & is_wr & tx_avail;
    assign ev_txunf = dat_go & is_wr & (~tx_avail);
    assign rx_push  = cap_done & (~cap_stat);
    assign rx_data  = cap_byte;

    //------------------------------------------------------------------
    // transfer start level: the main transaction of a write command waits
    // for min(TXST, LEN + 1, 8) bytes in the TX FIFO
    //------------------------------------------------------------------
    wire [3:0]  ts_cap   = (cfg_txst > 4'd8) ? 4'd8 : cfg_txst;
    wire [12:0] len_p1   = {1'b0, c_len} + 13'd1;
    wire [3:0]  tx_need  = (len_p1 < {9'd0, ts_cap}) ? len_p1[3:0] : ts_cap;
    wire        tx_gate  = (~srd) & (~wph) & (c_dir == 2'd2);
    wire        tx_ready = (~tx_gate) | (tx_level >= tx_need);

    //------------------------------------------------------------------
    // stall watchdog
    //------------------------------------------------------------------
    wire [8:0] sc_inc  = {1'b0, scnt} + 9'd1;
    wire       wd_fire = in_stall & (~dat_ok) & (~abort) & tb_tick &
                         (cfg_sto != 8'd0) & (sc_inc >= {1'b0, cfg_sto});

    assign ev_wdog = wd_fire;

    //------------------------------------------------------------------
    // end of transaction (edge on which cs_n_o rises)
    //------------------------------------------------------------------
    wire hold_end = (st == ST_HOLD) & cz;
    wire ab_now   = abt | abort;
    wire match    = (poll_sr[q_pbit] == q_pval);
    wire efail    = ((poll_sr & q_emask) != 8'd0);
    wire tmo_hit  = (q_pmax != 8'd0) & (poll_cnt == q_pmax);
    wire main_end = hold_end & (~ab_now) & (~srd) & (~wph) & (~wdt);
    wire poll_end = hold_end & (~ab_now) & srd;
    wire wd_end   = hold_end & (~ab_now) & wdt;

    assign ev_done  = (main_end & (~c_poll)) | (poll_end & match & (~efail));
    assign ev_fail  = poll_end & match & efail;
    assign ev_tmo   = (poll_end & (~match) & tmo_hit) | wd_end;
    assign ev_ainc  = main_end & has_dat;
    assign ainc_val = acap + {20'd0, c_len} + 32'd1;

    assign busy    = busy_i;
    assign polling = pph;
    assign stalled = in_stall;

    //------------------------------------------------------------------
    // sequencer
    //------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            st       <= ST_IDLE;
            seg      <= SG_OPC;
            cnt      <= 8'd0;
            ph       <= 1'b0;
            bits     <= 6'd0;
            bytes    <= 12'd0;
            sh       <= 32'd0;
            dcnt     <= 8'd0;
            icnt     <= 16'd0;
            scnt     <= 8'd0;
            wph      <= 1'b0;
            srd      <= 1'b0;
            abt      <= 1'b0;
            wdt      <= 1'b0;
            pph      <= 1'b0;
            m3       <= 1'b0;
            sm       <= 1'b0;
            dr       <= 1'b0;
            rd       <= 2'd0;
            acap     <= 32'd0;
            c_op     <= 8'd0;
            c_amode  <= 2'd0;
            c_dummy  <= 4'd0;
            c_dir    <= 2'd0;
            c_len    <= 12'd0;
            c_poll   <= 1'b0;
            q_pbit   <= 3'd0;
            q_pval   <= 1'b0;
            q_pmax   <= 8'd0;
            q_emask  <= 8'd0;
            poll_sr  <= 8'd0;
            poll_cnt <= 8'd0;
            sck_o    <= 1'b0;
            cs_n_o   <= 1'b1;
            mosi_o   <= 1'b0;
        end else begin
            // background down-counters: deselect every edge, interval
            // only after timebase tick cycles
            if (dcnt != 8'd0)
                dcnt <= dcnt - 8'd1;
            if (tb_tick && (icnt != 16'd0))
                icnt <= icnt - 16'd1;

            // stall watchdog: count tick cycles while stalled (saturating)
            if (in_stall && tb_tick && (scnt != 8'hFF))
                scnt <= scnt + 8'd1;

            // while deselected the SCK level follows CTRL.MODE3
            if (cs_n_o)
                sck_o <= cfg_mode3;

            // status byte completion; a starting poll command clears CNT
            if (stat_done)
                poll_sr <= cap_byte;
            if (start && start_cmd[28])
                poll_cnt <= 8'd0;
            else if (stat_done)
                poll_cnt <= poll_cnt + 8'd1;

            if (abort_cs) begin
                //------------------------------------------------------
                // abort while CS is low and the hold period has not
                // started: go straight to the hold period
                //------------------------------------------------------
                st     <= ST_HOLD;
                abt    <= 1'b1;
                cnt    <= {4'd0, cfg_csh};
                sck_o  <= m3;
                mosi_o <= 1'b0;
            end else begin
                case (st)
                    //--------------------------------------------------
                    ST_IDLE: begin
                        if (start) begin
                            st      <= ST_WAIT;
                            wph     <= start_cmd[29];
                            srd     <= 1'b0;
                            abt     <= 1'b0;
                            wdt     <= 1'b0;
                            pph     <= 1'b0;
                            icnt    <= 16'd0;
                            acap    <= start_addr;
                            c_op    <= start_cmd[7:0];
                            c_amode <= start_cmd[9:8];
                            c_dummy <= start_cmd[13:10];
                            c_dir   <= start_cmd[15:14];
                            c_len   <= start_cmd[27:16];
                            c_poll  <= start_cmd[28];
                        end
                    end

                    //--------------------------------------------------
                    ST_WAIT: begin
                        if (abort) begin
                            st  <= ST_IDLE;
                            pph <= 1'b0;
                        end else if ((dcnt == 8'd0) && (icnt == 16'd0) && tx_ready) begin
                            st     <= ST_SETUP;
                            cs_n_o <= 1'b0;
                            cnt    <= {4'd0, cfg_css};
                            m3     <= cfg_mode3;
                            sm     <= cfg_smpl;
                            dr     <= cfg_drop;
                            rd     <= cfg_rsd;
                            if (wph)
                                sh <= {cfg_wrop, 24'd0};
                            else if (srd)
                                sh <= {cfg_pop, 24'd0};
                            else
                                sh <= {c_op, 24'd0};
                            seg    <= SG_OPC;
                            bits   <= 6'd8;
                            bytes  <= (srd | wph) ? 12'd0 : c_len;
                        end
                    end

                    //--------------------------------------------------
                    ST_SETUP: begin
                        if (cz) begin
                            // first bit (opcode bit 7) starts
                            st     <= ST_SHIFT;
                            ph     <= 1'b0;
                            cnt    <= cfg_div;
                            sck_o  <= 1'b0;
                            mosi_o <= sh[31];
                            sh     <= {sh[30:0], 1'b0};
                        end else begin
                            cnt <= cnt - 8'd1;
                        end
                    end

                    //--------------------------------------------------
                    ST_SHIFT: begin
                        if (!cz) begin
                            cnt <= cnt - 8'd1;
                        end else if (!ph) begin
                            // low half-period ends: SCK rises
                            ph    <= 1'b1;
                            sck_o <= 1'b1;
                            cnt   <= cfg_div;
                        end else if (bits != 6'd1) begin
                            // next bit of the same segment
                            bits   <= bits - 6'd1;
                            ph     <= 1'b0;
                            cnt    <= cfg_div;
                            sck_o  <= 1'b0;
                            mosi_o <= sh[31];
                            sh     <= {sh[30:0], 1'b0};
                        end else begin
                            // last bit of the segment ends
                            if ((seg == SG_DAT) && (nxt == NX_DAT))
                                bytes <= bytes - 12'd1;

                            case (nxt)
                                NX_ADR: begin
                                    seg    <= SG_ADR;
                                    bits   <= (c_amode == 2'd1) ? 6'd24 : 6'd32;
                                    ph     <= 1'b0;
                                    cnt    <= cfg_div;
                                    sck_o  <= 1'b0;
                                    mosi_o <= aval[31];
                                    sh     <= {aval[30:0], 1'b0};
                                end
                                NX_DMY: begin
                                    seg    <= SG_DMY;
                                    bits   <= {2'b00, c_dummy};
                                    ph     <= 1'b0;
                                    cnt    <= cfg_div;
                                    sck_o  <= 1'b0;
                                    mosi_o <= 1'b0;
                                    sh     <= 32'd0;
                                end
                                NX_DAT: begin
                                    seg   <= SG_DAT;
                                    sck_o <= 1'b0;
                                    if (dat_ok) begin
                                        bits <= 6'd8;
                                        ph   <= 1'b0;
                                        cnt  <= cfg_div;
                                        if (is_wr) begin
                                            mosi_o <= tx_byte[7];
                                            sh     <= {tx_byte[6:0], 25'd0};
                                        end else begin
                                            mosi_o <= 1'b0;
                                            sh     <= 32'd0;
                                        end
                                    end else begin
                                        st   <= ST_STALL;
                                        scnt <= 8'd0;
                                    end
                                end
                                default: begin
                                    st     <= ST_HOLD;
                                    cnt    <= {4'd0, cfg_csh};
                                    sck_o  <= m3;
                                    mosi_o <= 1'b0;
                                end
                            endcase
                        end
                    end

                    //--------------------------------------------------
                    ST_STALL: begin
                        if (dat_ok) begin
                            st    <= ST_SHIFT;
                            bits  <= 6'd8;
                            ph    <= 1'b0;
                            cnt   <= cfg_div;
                            sck_o <= 1'b0;
                            if (is_wr) begin
                                mosi_o <= tx_byte[7];
                                sh     <= {tx_byte[6:0], 25'd0};
                            end else begin
                                mosi_o <= 1'b0;
                                sh     <= 32'd0;
                            end
                        end else if (wd_fire) begin
                            // watchdog: close the transaction
                            st     <= ST_HOLD;
                            wdt    <= 1'b1;
                            cnt    <= {4'd0, cfg_csh};
                            sck_o  <= m3;
                            mosi_o <= 1'b0;
                        end
                    end

                    //--------------------------------------------------
                    ST_HOLD: begin
                        if (abort)
                            abt <= 1'b1;
                        if (!cz) begin
                            cnt <= cnt - 8'd1;
                        end else begin
                            // chip select rises: transaction ends
                            cs_n_o <= 1'b1;
                            dcnt   <= cfg_csd;
                            if (ab_now) begin
                                st  <= ST_IDLE;
                                pph <= 1'b0;
                            end else if (wdt) begin
                                st  <= ST_IDLE;
                            end else if (wph) begin
                                // write enable done: main transaction next
                                st  <= ST_WAIT;
                                wph <= 1'b0;
                            end else if (!srd) begin
                                if (c_poll) begin
                                    st      <= ST_WAIT;
                                    srd     <= 1'b1;
                                    pph     <= 1'b1;
                                    icnt    <= cfg_pint;
                                    q_pbit  <= cfg_pbit;
                                    q_pval  <= cfg_pval;
                                    q_pmax  <= cfg_pmax;
                                    q_emask <= cfg_emask;
                                end else begin
                                    st <= ST_IDLE;
                                end
                            end else if (match | tmo_hit) begin
                                st  <= ST_IDLE;
                                pph <= 1'b0;
                            end else begin
                                st   <= ST_WAIT;
                                icnt <= cfg_pint;
                            end
                        end
                    end

                    //--------------------------------------------------
                    default: begin
                        st <= ST_IDLE;
                    end
                endcase
            end
        end
    end

endmodule

//----------------------------------------------------------------------------
// gen_spiflash : top level
//----------------------------------------------------------------------------
module gen_spiflash (
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    input  wire [31:0] PADDR,
    input  wire [31:0] PWDATA,
    output reg  [31:0] PRDATA,
    output wire        PREADY,
    output wire        sck_o,
    output wire        cs_n_o,
    output wire        mosi_o,
    input  wire        miso_i,
    output reg         IRQ
);

    localparam [31:0] ID_VALUE = 32'h5346_0302;

    // word offsets (PADDR[11:2])
    localparam [9:0] A_CTRL     = 10'd0;    // 0x00
    localparam [9:0] A_DIV      = 10'd1;    // 0x04
    localparam [9:0] A_CSTIM    = 10'd2;    // 0x08
    localparam [9:0] A_ADDR     = 10'd3;    // 0x0C
    localparam [9:0] A_CMD      = 10'd4;    // 0x10
    localparam [9:0] A_STATUS   = 10'd5;    // 0x14
    localparam [9:0] A_TXDATA   = 10'd6;    // 0x18
    localparam [9:0] A_RXDATA   = 10'd7;    // 0x1C
    localparam [9:0] A_FIFOCFG  = 10'd8;    // 0x20
    localparam [9:0] A_POLLCFG  = 10'd9;    // 0x24
    localparam [9:0] A_POLLINT  = 10'd10;   // 0x28
    localparam [9:0] A_POLLSTAT = 10'd11;   // 0x2C
    localparam [9:0] A_INTEN    = 10'd12;   // 0x30
    localparam [9:0] A_INTSTAT  = 10'd13;   // 0x34
    localparam [9:0] A_ERRSRC   = 10'd14;   // 0x38
    localparam [9:0] A_ID       = 10'd15;   // 0x3C
    localparam [9:0] A_SEQCFG   = 10'd16;   // 0x40

    //------------------------------------------------------------------
    // APB decode
    //------------------------------------------------------------------
    wire [9:0] widx   = PADDR[11:2];
    wire       acc_wr = PSEL & PENABLE & PWRITE;
    wire       acc_rd = PSEL & PENABLE & (~PWRITE);

    wire wr_ctrl     = acc_wr & (widx == A_CTRL);
    wire wr_div      = acc_wr & (widx == A_DIV);
    wire wr_cstim    = acc_wr & (widx == A_CSTIM);
    wire wr_addr     = acc_wr & (widx == A_ADDR);
    wire wr_cmd      = acc_wr & (widx == A_CMD);
    wire wr_txdata   = acc_wr & (widx == A_TXDATA);
    wire wr_fifocfg  = acc_wr & (widx == A_FIFOCFG);
    wire wr_pollcfg  = acc_wr & (widx == A_POLLCFG);
    wire wr_pollint  = acc_wr & (widx == A_POLLINT);
    wire wr_inten    = acc_wr & (widx == A_INTEN);
    wire wr_intstat  = acc_wr & (widx == A_INTSTAT);
    wire wr_errsrc   = acc_wr & (widx == A_ERRSRC);
    wire wr_seqcfg   = acc_wr & (widx == A_SEQCFG);
    wire rd_rxdata   = acc_rd & (widx == A_RXDATA);

    // upper and lower address bits are not decoded
    wire _unused_addr = &{1'b0, PADDR[31:12], PADDR[1:0]};

    assign PREADY = 1'b1;

    //------------------------------------------------------------------
    // registers
    //------------------------------------------------------------------
    reg        mode3_q;
    reg        smpl_q;
    reg        ainc_q;
    reg        drop_q;
    reg [1:0]  rsd_q;
    reg [7:0]  div_q;
    reg [3:0]  css_q;
    reg [3:0]  csh_q;
    reg [7:0]  csd_q;
    reg [31:0] addr_q;
    reg [29:0] cmd_q;     // CMD readback: last stored value
    reg        pend_q;    // a command is pending
    reg [29:0] pcmd_q;    // pending command descriptor
    reg [3:0]  txwm_q;
    reg [3:0]  rxwm_q;
    reg [3:0]  txst_q;
    reg [7:0]  pop_q;
    reg [2:0]  pbit_q;
    reg        pval_q;
    reg [7:0]  pmax_q;
    reg [7:0]  emask_q;
    reg [15:0] pint_q;
    reg [7:0]  tbdiv_q;
    reg [7:0]  wrop_q;
    reg [7:0]  sto_q;
    reg [4:0]  inten_q;
    reg        done_q;
    reg        tmo_q;
    reg [8:0]  err_q;
    reg [3:0]  first_q;   // ERRSRC.FIRST: 1 + number of the first flag

    //------------------------------------------------------------------
    // engine / FIFO / timebase interconnect
    //------------------------------------------------------------------
    wire        busy;
    wire        polling;
    wire        stalled;
    wire [7:0]  poll_sr;
    wire [7:0]  poll_cnt;
    wire        ev_done;
    wire        ev_tmo;
    wire        ev_fail;
    wire        ev_txunf;
    wire        ev_wdog;
    wire        ev_ainc;
    wire [31:0] ainc_val;
    wire        tx_pop;
    wire        rx_push;
    wire [7:0]  tx_head;
    wire [7:0]  rx_head;
    wire [7:0]  rx_wdata;
    wire [3:0]  tx_level;
    wire [3:0]  rx_level;
    wire        tb_tick;

    //------------------------------------------------------------------
    // command queue: start, queue, discard; abort and flush requests
    //------------------------------------------------------------------
    wire cmd_bad   = (PWDATA[9:8] == 2'b11) | (PWDATA[15:14] == 2'b11);
    wire cmd_store = wr_cmd & (~pend_q);
    wire cmd_good  = cmd_store & (~cmd_bad);
    wire start_wr  = cmd_good & (~busy);
    wire queue_wr  = cmd_good & busy;
    wire abort_req = wr_ctrl & PWDATA[6];
    wire start_pq  = pend_q & (~busy) & (~abort_req);
    wire cmd_start = start_wr | start_pq;
    wire [29:0] start_cmd = pend_q ? pcmd_q : PWDATA[29:0];
    wire discard   = abort_req | ev_tmo | ev_fail;
    wire tx_flush  = wr_ctrl & PWDATA[4];
    wire rx_flush  = wr_ctrl & PWDATA[5];

    wire tx_full   = (tx_level == 4'd8);
    wire rx_full   = (rx_level == 4'd8);
    wire rx_empty  = (rx_level == 4'd0);

    //------------------------------------------------------------------
    // error sources
    //------------------------------------------------------------------
    wire [8:0] err_set;
    assign err_set[0] = wr_cmd & pend_q;             // BUSYERR
    assign err_set[1] = wr_txdata & tx_full;         // TXOVF
    assign err_set[2] = rd_rxdata & rx_empty;        // RXUNF
    assign err_set[3] = cmd_store & cmd_bad;         // BADCMD
    assign err_set[4] = abort_req & (busy | pend_q); // ABORT
    assign err_set[5] = ev_txunf;                    // TXUNF
    assign err_set[6] = rx_push & rx_full;           // RXOVF
    assign err_set[7] = ev_fail;                     // PFAIL
    assign err_set[8] = ev_wdog;                     // STALLTO

    // flags still set after this edge's write-1-to-clear, and next value
    wire [8:0] err_kept = err_q & ~({9{wr_errsrc}} & PWDATA[8:0]);
    wire [8:0] err_next = err_set | err_kept;

    // first-error capture: lowest-numbered flag setting on this edge
    reg [3:0] first_new;
    always @* begin
        first_new = 4'd0;
        if (err_set[8]) first_new = 4'd9;
        if (err_set[7]) first_new = 4'd8;
        if (err_set[6]) first_new = 4'd7;
        if (err_set[5]) first_new = 4'd6;
        if (err_set[4]) first_new = 4'd5;
        if (err_set[3]) first_new = 4'd4;
        if (err_set[2]) first_new = 4'd3;
        if (err_set[1]) first_new = 4'd2;
        if (err_set[0]) first_new = 4'd1;
    end

    //------------------------------------------------------------------
    // interrupt status
    //------------------------------------------------------------------
    wire       txwm_lvl = (tx_level <= txwm_q);
    wire       rxwm_lvl = (rx_level >= rxwm_q);
    wire       err_sum  = |err_q;
    wire [4:0] int_stat = {rxwm_lvl, txwm_lvl, tmo_q, err_sum, done_q};

    //------------------------------------------------------------------
    // register file
    //------------------------------------------------------------------
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            mode3_q <= 1'b0;
            smpl_q  <= 1'b0;
            ainc_q  <= 1'b0;
            drop_q  <= 1'b0;
            rsd_q   <= 2'd0;
            div_q   <= 8'h03;
            css_q   <= 4'h1;
            csh_q   <= 4'h1;
            csd_q   <= 8'h03;
            addr_q  <= 32'd0;
            cmd_q   <= 30'd0;
            pend_q  <= 1'b0;
            pcmd_q  <= 30'd0;
            txwm_q  <= 4'h0;
            rxwm_q  <= 4'h1;
            txst_q  <= 4'h0;
            pop_q   <= 8'h05;
            pbit_q  <= 3'd0;
            pval_q  <= 1'b0;
            pmax_q  <= 8'h00;
            emask_q <= 8'h00;
            pint_q  <= 16'h0010;
            tbdiv_q <= 8'h00;
            wrop_q  <= 8'h06;
            sto_q   <= 8'h00;
            inten_q <= 5'd0;
            done_q  <= 1'b0;
            tmo_q   <= 1'b0;
            err_q   <= 9'd0;
            first_q <= 4'd0;
            IRQ     <= 1'b0;
        end else begin
            if (wr_ctrl) begin
                mode3_q <= PWDATA[0];
                smpl_q  <= PWDATA[1];
                ainc_q  <= PWDATA[2];
                drop_q  <= PWDATA[3];
                rsd_q   <= PWDATA[9:8];
            end
            if (wr_div)
                div_q <= PWDATA[7:0];
            if (wr_cstim) begin
                css_q <= PWDATA[3:0];
                csh_q <= PWDATA[11:8];
                csd_q <= PWDATA[23:16];
            end
            if (wr_addr)
                addr_q <= PWDATA;
            else if (ev_ainc & ainc_q)
                addr_q <= ainc_val;
            if (cmd_store)
                cmd_q <= PWDATA[29:0];

            // pending command slot: a queue write wins over a discard
            if (queue_wr) begin
                pend_q <= 1'b1;
                pcmd_q <= PWDATA[29:0];
            end else if (start_pq | discard) begin
                pend_q <= 1'b0;
            end

            if (wr_fifocfg) begin
                txwm_q <= PWDATA[3:0];
                rxwm_q <= PWDATA[11:8];
                txst_q <= PWDATA[19:16];
            end
            if (wr_pollcfg) begin
                pop_q   <= PWDATA[7:0];
                pbit_q  <= PWDATA[10:8];
                pval_q  <= PWDATA[11];
                pmax_q  <= PWDATA[23:16];
                emask_q <= PWDATA[31:24];
            end
            if (wr_pollint) begin
                pint_q  <= PWDATA[15:0];
                tbdiv_q <= PWDATA[23:16];
            end
            if (wr_seqcfg) begin
                wrop_q <= PWDATA[7:0];
                sto_q  <= PWDATA[15:8];
            end
            if (wr_inten)
                inten_q <= PWDATA[4:0];

            // sticky flags: hardware set wins over write-1-to-clear
            done_q <= ev_done | (done_q & ~(wr_intstat & PWDATA[0]));
            tmo_q  <= ev_tmo  | (tmo_q  & ~(wr_intstat & PWDATA[2]));
            err_q  <= err_next;

            // first error: cleared when no flag is left, captured when
            // flags set while none is kept from before
            if (err_next == 9'd0)
                first_q <= 4'd0;
            else if (err_kept == 9'd0)
                first_q <= first_new;

            // registered interrupt output
            IRQ <= |(int_stat & inten_q);
        end
    end

    //------------------------------------------------------------------
    // read mux (combinational, depends on PADDR only)
    //------------------------------------------------------------------
    always @* begin
        case (widx)
            A_CTRL:     PRDATA = {22'd0, rsd_q, 4'd0, drop_q, ainc_q, smpl_q, mode3_q};
            A_DIV:      PRDATA = {24'd0, div_q};
            A_CSTIM:    PRDATA = {8'd0, csd_q, 4'd0, csh_q, 4'd0, css_q};
            A_ADDR:     PRDATA = addr_q;
            A_CMD:      PRDATA = {2'd0, cmd_q};
            A_STATUS:   PRDATA = {12'd0, rx_level, 4'd0, tx_level,
                                  4'd0, pend_q, stalled, polling, busy};
            A_TXDATA:   PRDATA = 32'd0;
            A_RXDATA:   PRDATA = {24'd0, (rx_empty ? 8'd0 : rx_head)};
            A_FIFOCFG:  PRDATA = {12'd0, txst_q, 4'd0, rxwm_q, 4'd0, txwm_q};
            A_POLLCFG:  PRDATA = {emask_q, pmax_q, 4'd0, pval_q, pbit_q, pop_q};
            A_POLLINT:  PRDATA = {8'd0, tbdiv_q, pint_q};
            A_POLLSTAT: PRDATA = {16'd0, poll_cnt, poll_sr};
            A_INTEN:    PRDATA = {27'd0, inten_q};
            A_INTSTAT:  PRDATA = {27'd0, int_stat};
            A_ERRSRC:   PRDATA = {16'd0, first_q, 3'd0, err_q};
            A_ID:       PRDATA = ID_VALUE;
            A_SEQCFG:   PRDATA = {16'd0, sto_q, wrop_q};
            default:    PRDATA = 32'd0;
        endcase
    end

    //------------------------------------------------------------------
    // FIFOs
    //------------------------------------------------------------------
    spif_fifo u_txfifo (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .flush (tx_flush),
        .push  (wr_txdata),
        .wdata (PWDATA[7:0]),
        .pop   (tx_pop),
        .rdata (tx_head),
        .level (tx_level)
    );

    spif_fifo u_rxfifo (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .flush (rx_flush),
        .push  (rx_push),
        .wdata (rx_wdata),
        .pop   (rd_rxdata),
        .rdata (rx_head),
        .level (rx_level)
    );

    //------------------------------------------------------------------
    // timebase
    //------------------------------------------------------------------
    spif_tbase u_tbase (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .div   (tbdiv_q),
        .tick  (tb_tick)
    );

    //------------------------------------------------------------------
    // SPI engine
    //------------------------------------------------------------------
    spif_engine u_engine (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .cfg_mode3  (mode3_q),
        .cfg_smpl   (smpl_q),
        .cfg_drop   (drop_q),
        .cfg_rsd    (rsd_q),
        .cfg_div    (div_q),
        .cfg_css    (css_q),
        .cfg_csh    (csh_q),
        .cfg_csd    (csd_q),
        .cfg_pop    (pop_q),
        .cfg_pbit   (pbit_q),
        .cfg_pval   (pval_q),
        .cfg_pmax   (pmax_q),
        .cfg_emask  (emask_q),
        .cfg_pint   (pint_q),
        .cfg_wrop   (wrop_q),
        .cfg_sto    (sto_q),
        .cfg_txst   (txst_q),
        .tb_tick    (tb_tick),
        .start      (cmd_start),
        .start_cmd  (start_cmd),
        .start_addr (addr_q),
        .abort      (abort_req),
        .tx_level   (tx_level),
        .tx_data    (tx_head),
        .tx_pop     (tx_pop),
        .rx_level   (rx_level),
        .rx_push    (rx_push),
        .rx_data    (rx_wdata),
        .busy       (busy),
        .polling    (polling),
        .stalled    (stalled),
        .poll_sr    (poll_sr),
        .poll_cnt   (poll_cnt),
        .ev_done    (ev_done),
        .ev_tmo     (ev_tmo),
        .ev_fail    (ev_fail),
        .ev_txunf   (ev_txunf),
        .ev_wdog    (ev_wdog),
        .ev_ainc    (ev_ainc),
        .ainc_val   (ainc_val),
        .sck_o      (sck_o),
        .cs_n_o     (cs_n_o),
        .mosi_o     (mosi_o),
        .miso_i     (miso_i)
    );

endmodule
