// =============================================================================
// gen_r5_opus.v
//
// Serial audio port, clock slave, I2S and TDM formats, APB3 register interface.
//
// The bit clock (bclk_i) and the frame sync (fs_i) are driven by an external
// master. The port transmits on sd_o / sd_oe and receives on sd_i. Data words
// pass through two 8-entry dual-clock FIFOs between the APB clock (PCLK) and
// the bit clock.
//
// Modules in this file:
//   gen_i2s          top level: APB slave, registers, interrupts, clock-loss
//                    detector, PCLK side of every clock-domain crossing
//   gen_i2s_engine   bit-clock domain: frame-sync tracking, slot and bit
//                    counters, transmit and receive word handling
//   gen_i2s_afifo    8 x 32 dual-clock FIFO with Gray-coded pointers
//   gen_i2s_rstsync  reset bridge: asserts asynchronously, releases on the
//                    second rising clock edge after the request ends
//   gen_i2s_sync     two-register synchronizer with asynchronous reset and
//                    synchronous clear
//
// Verilog-2005. No delays, no initial blocks.
// =============================================================================


// -----------------------------------------------------------------------------
// gen_i2s_sync: plain two-register synchronizer.
// q follows d two rising edges of clk later. rst clears both stages
// asynchronously, clr clears both stages synchronously.
// -----------------------------------------------------------------------------
module gen_i2s_sync #(
    parameter W = 1
) (
    input  wire         clk,
    input  wire         rst,
    input  wire         clr,
    input  wire [W-1:0] d,
    output wire [W-1:0] q
);
    reg [W-1:0] s1;
    reg [W-1:0] s2;

    always @(posedge clk or posedge rst) begin
        if (rst) begin
            s1 <= {W{1'b0}};
            s2 <= {W{1'b0}};
        end else if (clr) begin
            s1 <= {W{1'b0}};
            s2 <= {W{1'b0}};
        end else begin
            s1 <= d;
            s2 <= s1;
        end
    end

    assign q = s2;
endmodule


// -----------------------------------------------------------------------------
// gen_i2s_rstsync: reset bridge into a clock domain.
// rst rises as soon as arst rises (no clock needed) and falls at the second
// rising edge of clk after arst has fallen. Logic reset by rst is therefore
// still in reset at that second edge and runs normally from the third.
// -----------------------------------------------------------------------------
module gen_i2s_rstsync (
    input  wire clk,
    input  wire arst,
    output wire rst
);
    reg r1;
    reg r2;

    always @(posedge clk or posedge arst) begin
        if (arst) begin
            r1 <= 1'b1;
            r2 <= 1'b1;
        end else begin
            r1 <= 1'b0;
            r2 <= r1;
        end
    end

    assign rst = r2;
endmodule


// -----------------------------------------------------------------------------
// gen_i2s_afifo: 8-entry, 32-bit dual-clock FIFO.
//
// Each side keeps a 4-bit binary pointer and its Gray copy. Each side sees the
// other side's Gray pointer through a two-register synchronizer. Levels are
// computed on each side from its own pointer and the synchronized copy of the
// other pointer, so each side sees the other side's activity two of its own
// clock edges late.
//
// A put on a full FIFO and a get on an empty FIFO are ignored. Each side has an
// asynchronous reset and a synchronous clear; both return that side's pointer
// and its synchronizer to zero.
// -----------------------------------------------------------------------------
module gen_i2s_afifo (
    // write side
    input  wire        wclk,
    input  wire        wrst,
    input  wire        wclr,
    input  wire        wput,
    input  wire [31:0] wdata,
    output wire [3:0]  wlevel,
    output wire        wfull,
    // read side
    input  wire        rclk,
    input  wire        rrst,
    input  wire        rclr,
    input  wire        rget,
    output wire [3:0]  rlevel,
    output wire        rempty,
    output wire [31:0] rdata
);
    reg  [3:0]   wbin;
    reg  [3:0]   wgray;
    reg  [3:0]   rbin;
    reg  [3:0]   rgray;
    reg  [255:0] mem;
    wire [3:0]   rgray_w;
    wire [3:0]   wgray_r;

    // Gray-to-binary conversion of a 4-bit pointer.
    function [3:0] g2b;
        input [3:0] g;
        begin
            g2b[3] = g[3];
            g2b[2] = g[3] ^ g[2];
            g2b[1] = g[3] ^ g[2] ^ g[1];
            g2b[0] = g[3] ^ g[2] ^ g[1] ^ g[0];
        end
    endfunction

    // read pointer into the write domain
    gen_i2s_sync #(.W(4)) u_r2w (
        .clk (wclk),
        .rst (wrst),
        .clr (wclr),
        .d   (rgray),
        .q   (rgray_w)
    );

    // write pointer into the read domain
    gen_i2s_sync #(.W(4)) u_w2r (
        .clk (rclk),
        .rst (rrst),
        .clr (rclr),
        .d   (wgray),
        .q   (wgray_r)
    );

    wire [3:0] wbin_inc = wbin + 4'd1;
    wire [3:0] rbin_inc = rbin + 4'd1;

    assign wlevel = wbin - g2b(rgray_w);
    assign wfull  = (wlevel == 4'd8);
    assign rlevel = g2b(wgray_r) - rbin;
    assign rempty = (rlevel == 4'd0);
    assign rdata  = mem[{rbin[2:0], 5'd0} +: 32];

    wire do_put = wput & ~wfull;
    wire do_get = rget & ~rempty;

    // write pointer
    always @(posedge wclk or posedge wrst) begin
        if (wrst) begin
            wbin  <= 4'd0;
            wgray <= 4'd0;
        end else if (wclr) begin
            wbin  <= 4'd0;
            wgray <= 4'd0;
        end else if (do_put) begin
            wbin  <= wbin_inc;
            wgray <= wbin_inc ^ {1'b0, wbin_inc[3:1]};
        end
    end

    // storage, written in the write domain
    always @(posedge wclk or posedge wrst) begin
        if (wrst) begin
            mem <= 256'd0;
        end else if (do_put & ~wclr) begin
            mem[{wbin[2:0], 5'd0} +: 32] <= wdata;
        end
    end

    // read pointer
    always @(posedge rclk or posedge rrst) begin
        if (rrst) begin
            rbin  <= 4'd0;
            rgray <= 4'd0;
        end else if (rclr) begin
            rbin  <= 4'd0;
            rgray <= 4'd0;
        end else if (do_get) begin
            rbin  <= rbin_inc;
            rgray <= rbin_inc ^ {1'b0, rbin_inc[3:1]};
        end
    end
endmodule


// -----------------------------------------------------------------------------
// gen_i2s_engine: everything clocked by bclk_i.
//
// Two reset groups:
//   rst_core  (PRESETn, soft reset): synchronizers, mask handshake, format
//             copies, active slot masks, event toggles.
//   rst_eng   (rst_core sources plus the clock-loss hold): port state, frame
//             counters, word registers, underrun / overrun recovery state,
//             and the sd_o / sd_oe output registers.
//
// Counter convention: after each rising edge, pos / slot / sbit describe the
// bit that is driven at the next falling edge and sampled at the next rising
// edge. A rising edge therefore receives the bit described by the values
// before the edge and prepares the bit described by the values after it.
// -----------------------------------------------------------------------------
module gen_i2s_engine (
    input  wire        bclk,
    input  wire        rst_core,
    input  wire        rst_eng,
    // pins
    input  wire        fs_i,
    input  wire        sd_i,
    output reg         sd_o,
    output reg         sd_oe,
    // PCLK-domain configuration, read directly while the port is OFF
    input  wire        en_p,
    input  wire        cfg_tdm,
    input  wire        cfg_dly,
    input  wire        cfg_pol,
    input  wire        cfg_lvl,
    input  wire        cfg_lsbf,
    input  wire        cfg_sext,
    input  wire        cfg_mskz,
    input  wire [2:0]  cfg_nslot,
    input  wire [4:0]  cfg_slotw,
    input  wire [4:0]  cfg_dataw,
    input  wire [7:0]  cfg_flen,
    input  wire [31:0] cfg_mute,
    input  wire [15:0] cfg_slots,
    // slot-mask handshake
    input  wire        mreq_p,
    output reg         mack,
    // TX FIFO, read side
    input  wire        tx_empty,
    input  wire [31:0] tx_head,
    output wire        tx_pop,
    // RX FIFO, write side
    input  wire        rx_full,
    output wire        rx_push,
    output wire [31:0] rx_word,
    // status and events towards PCLK
    output wire [11:0] stat,
    output reg  [5:0]  etog
);
    localparam [1:0] S_OFF  = 2'd0;
    localparam [1:0] S_HUNT = 2'd1;
    localparam [1:0] S_LOCK = 2'd2;
    localparam [1:0] S_RUN  = 2'd3;

    // ------------------------------------------------------------------
    // synchronizers from PCLK (core reset group)
    // ------------------------------------------------------------------
    wire en_s;
    wire mreq_s;

    gen_i2s_sync #(.W(1)) u_en_sync (
        .clk (bclk),
        .rst (rst_core),
        .clr (1'b0),
        .d   (en_p),
        .q   (en_s)
    );

    gen_i2s_sync #(.W(1)) u_mreq_sync (
        .clk (bclk),
        .rst (rst_core),
        .clr (1'b0),
        .d   (mreq_p),
        .q   (mreq_s)
    );

    // ------------------------------------------------------------------
    // configuration copies (core reset group)
    // ------------------------------------------------------------------
    reg        f_tdm;
    reg        f_dly;
    reg        f_pol;
    reg        f_lvl;
    reg        f_lsbf;
    reg        f_sext;
    reg        f_mskz;
    reg [2:0]  f_nslot;
    reg [4:0]  f_slotw;
    reg [4:0]  f_dataw;
    reg [7:0]  f_flen;
    reg [31:0] f_mute;
    reg [7:0]  m_tx;
    reg [7:0]  m_rx;

    // ------------------------------------------------------------------
    // engine state (engine reset group)
    // ------------------------------------------------------------------
    reg [1:0]  st;
    reg        fly;
    reg        xfer;
    reg        fs_q;
    reg [7:0]  pos;
    reg [3:0]  slot;
    reg [7:0]  sbit;
    reg [31:0] txw;
    reg [31:0] rxw;
    reg        ur_act;
    reg [2:0]  ur_slot;
    reg        or_act;
    reg [2:0]  or_slot;

    // ------------------------------------------------------------------
    // effective format
    // I2S: two slots, WS low = left = slot 0, data delay 1, MSB first,
    //      slot boundaries at WS changes.
    // TDM: everything programmable.
    // ------------------------------------------------------------------
    wire       tdm   = f_tdm;
    wire       dly   = tdm ? f_dly : 1'b1;
    wire       pol   = tdm ? f_pol : 1'b1;
    wire       lvl   = tdm ? f_lvl : 1'b1;
    wire       lsbf  = tdm & f_lsbf;
    wire [7:0] lm1   = (f_flen < 8'd7) ? 8'd7 : f_flen;
    wire [3:0] nsl   = tdm ? ({1'b0, f_nslot} + 4'd1) : 4'd2;
    wire [7:0] wm1x  = {3'b000, f_slotw};
    wire [4:0] dm1   = (tdm && (f_dataw > f_slotw)) ? f_slotw : f_dataw;
    wire [7:0] dm1x  = {3'b000, dm1};

    // ------------------------------------------------------------------
    // frame-sync events
    // fa / fpa: frame sync at its active level now / at the previous edge
    // ------------------------------------------------------------------
    wire fa  = fs_i ^ pol;
    wire fpa = fs_q ^ pol;
    wire evt = lvl ? (fa & ~fpa) : fa;
    wire wsr = ~tdm & fpa & ~fa;          // I2S: WS rose (right slot starts)

    // ------------------------------------------------------------------
    // frame position checks (values before the edge)
    // ------------------------------------------------------------------
    wire       fend    = (pos == lm1);                 // edge samples bit L-1
    wire [7:0] pexp    = dly ? lm1 : 8'd0;
    wire       atexp   = (pos == pexp);                // sync expected here
    wire       run     = (st == S_RUN);

    wire       e_early = run & evt & ~atexp & ~fly;
    wire       e_late  = run & evt & ~atexp &  fly;
    wire       e_miss  = run & ~evt & atexp;
    wire       e_ok    = run & evt & atexp;
    wire       lv_err  = e_early | e_late | (e_miss & fly);

    // ------------------------------------------------------------------
    // next port state
    // ------------------------------------------------------------------
    reg [1:0] st_n;
    reg       align;

    always @(*) begin
        st_n  = st;
        align = 1'b0;
        case (st)
            S_OFF: begin
                if (en_s)
                    st_n = S_HUNT;
            end
            S_HUNT: begin
                if (!en_s) begin
                    st_n = S_OFF;
                end else if (evt) begin
                    st_n  = S_LOCK;
                    align = 1'b1;
                end
            end
            S_LOCK: begin
                if (!en_s) begin
                    st_n = S_OFF;
                end else if (evt) begin
                    align = 1'b1;
                    st_n  = atexp ? S_RUN : S_LOCK;
                end else if (atexp) begin
                    st_n = S_HUNT;
                end
            end
            default: begin // S_RUN
                if (!en_s && fend) begin
                    st_n = S_OFF;
                end else if (e_early | e_late) begin
                    st_n  = S_LOCK;
                    align = 1'b1;
                end else if (e_miss & fly) begin
                    st_n = S_HUNT;
                end
            end
        endcase
    end

    // ------------------------------------------------------------------
    // successor of the current bit position (no realignment)
    // ------------------------------------------------------------------
    reg [7:0] s_pos;
    reg [3:0] s_slot;
    reg [7:0] s_sbit;

    always @(*) begin
        s_pos  = pos + 8'd1;
        s_slot = slot;
        s_sbit = sbit;
        if (fend) begin
            s_pos  = 8'd0;
            s_slot = 4'd0;
            s_sbit = 8'd0;
        end else if (!tdm) begin
            if (wsr) begin
                s_slot = 4'd1;
                s_sbit = 8'd0;
            end else if (sbit != 8'hFF) begin
                s_sbit = sbit + 8'd1;
            end
        end else if (slot < nsl) begin
            if (sbit == wm1x) begin
                s_slot = slot + 4'd1;
                s_sbit = 8'd0;
            end else begin
                s_sbit = sbit + 8'd1;
            end
        end
    end

    // ------------------------------------------------------------------
    // next bit position, after realignment
    // A realigning event with delay 1 makes the next bit frame bit 0; with
    // delay 0 the event edge itself sampled bit 0, so the next bit is bit 1.
    // Slot and bit-in-slot only matter while frames are transferred, and a
    // transferred frame always starts at a frame-end edge, where both are
    // set to 0; a realignment therefore simply clears them.
    // ------------------------------------------------------------------
    wire       idle_n = (st_n == S_OFF) | (st_n == S_HUNT);
    wire [7:0] n_pos  = idle_n ? 8'd0 :
                        align  ? (dly ? 8'd0 : 8'd1) : s_pos;
    wire [3:0] n_slot = (idle_n | align) ? 4'd0 : s_slot;
    wire [7:0] n_sbit = (idle_n | align) ? 8'd0 : s_sbit;

    // frame transfer flag and flywheel flag
    wire xfer_n = (st_n == S_RUN) & (fend | xfer);
    wire fly_n  = (st_n == S_RUN) & ~e_ok & (fly | e_miss);
    wire acq    = (st == S_LOCK) & (st_n == S_RUN);

    // ------------------------------------------------------------------
    // slot-mask handshake
    // ------------------------------------------------------------------
    wire       mpend  = mreq_s ^ mack;
    wire       mapply = mpend & (~run | fend);
    wire       mcopy  = mapply | (st == S_OFF);
    wire [7:0] mtx_n  = mcopy ? cfg_slots[7:0]  : m_tx;
    wire [7:0] mrx_n  = mcopy ? cfg_slots[15:8] : m_rx;

    // recovery states as seen by this edge (an applied update clears them)
    wire       ur_a   = ur_act & ~mapply;
    wire       or_a   = or_act & ~mapply;

    // ------------------------------------------------------------------
    // transmit: word load for the slot that starts with the next bit
    // ------------------------------------------------------------------
    wire       nvalid  = ~tdm | (n_slot < nsl);
    wire       ntxen   = nvalid & mtx_n[n_slot[2:0]];
    wire       load    = xfer_n & ntxen & (n_sbit == 8'd0);
    wire       ld_hold = load & ur_a & (n_slot[2:0] != ur_slot);
    wire       ld_pop  = load & ~ld_hold & ~tx_empty;
    wire       ld_ur   = load & ~ld_hold & tx_empty & ~ur_a;

    assign tx_pop = ld_pop;

    // ------------------------------------------------------------------
    // receive: bit sampled at this edge
    // ------------------------------------------------------------------
    wire        cvalid  = ~tdm | (slot < nsl);
    wire        rx_on   = xfer & cvalid & m_rx[slot[2:0]];
    wire [4:0]  bidx    = lsbf ? sbit[4:0] : (dm1 - sbit[4:0]);
    wire        in_data = (sbit <= dm1x);
    wire        slast   = fend | (tdm ? (sbit == wm1x) : wsr);
    wire [31:0] rbase   = (sbit == 8'd0) ? 32'd0 : rxw;
    wire [31:0] rset    = rbase | ({31'd0, sd_i} << bidx);
    wire [31:0] rxw_n   = in_data ? rset : rbase;

    // sign extension from data bit DW-1
    wire [31:0] dmask   = (32'd2 << dm1) - 32'd1;
    wire        rsign   = rxw_n[dm1];
    wire [31:0] rword   = (f_sext & rsign) ? (rxw_n | ~dmask) : rxw_n;

    wire        commit  = rx_on & slast & ~lv_err;
    wire        cm_hold = commit & or_a & (slot[2:0] != or_slot);
    wire        cm_push = commit & ~cm_hold & ~rx_full;
    wire        cm_or   = commit & ~cm_hold & rx_full & ~or_a;

    assign rx_push = cm_push;
    assign rx_word = rword;

    // ------------------------------------------------------------------
    // engine registers
    // ------------------------------------------------------------------
    always @(posedge bclk or posedge rst_eng) begin
        if (rst_eng) begin
            st      <= S_OFF;
            fly     <= 1'b0;
            xfer    <= 1'b0;
            fs_q    <= 1'b0;
            pos     <= 8'd0;
            slot    <= 4'd0;
            sbit    <= 8'd0;
            txw     <= 32'd0;
            rxw     <= 32'd0;
            ur_act  <= 1'b0;
            ur_slot <= 3'd0;
            or_act  <= 1'b0;
            or_slot <= 3'd0;
        end else begin
            st   <= st_n;
            fly  <= fly_n;
            xfer <= xfer_n;
            fs_q <= fs_i;
            pos  <= n_pos;
            slot <= n_slot;
            sbit <= n_sbit;

            if (load)
                txw <= ld_pop ? tx_head : f_mute;

            if (rx_on)
                rxw <= rxw_n;

            ur_act <= (st_n != S_OFF) & ~ld_pop & (ld_ur | ur_a);
            if (ld_ur)
                ur_slot <= n_slot[2:0];

            or_act <= (st_n != S_OFF) & ~cm_push & (cm_or | or_a);
            if (cm_or)
                or_slot <= slot[2:0];
        end
    end

    // ------------------------------------------------------------------
    // core registers: handshake, configuration copies, masks, events
    // ------------------------------------------------------------------
    always @(posedge bclk or posedge rst_core) begin
        if (rst_core) begin
            mack    <= 1'b0;
            etog    <= 6'd0;
            f_tdm   <= 1'b0;
            f_dly   <= 1'b1;
            f_pol   <= 1'b0;
            f_lvl   <= 1'b0;
            f_lsbf  <= 1'b0;
            f_sext  <= 1'b0;
            f_mskz  <= 1'b0;
            f_nslot <= 3'd1;
            f_slotw <= 5'd15;
            f_dataw <= 5'd15;
            f_flen  <= 8'd31;
            f_mute  <= 32'd0;
            m_tx    <= 8'h03;
            m_rx    <= 8'h03;
        end else begin
            if (mapply)
                mack <= mreq_s;

            if (st == S_OFF) begin
                f_tdm   <= cfg_tdm;
                f_dly   <= cfg_dly;
                f_pol   <= cfg_pol;
                f_lvl   <= cfg_lvl;
                f_lsbf  <= cfg_lsbf;
                f_sext  <= cfg_sext;
                f_mskz  <= cfg_mskz;
                f_nslot <= cfg_nslot;
                f_slotw <= cfg_slotw;
                f_dataw <= cfg_dataw;
                f_flen  <= cfg_flen;
                f_mute  <= cfg_mute;
            end

            m_tx <= mtx_n;
            m_rx <= mrx_n;

            // [0] underrun [1] overrun [2] early [3] late [4] missing [5] acquired
            etog <= etog ^ {acq, e_miss, e_late, e_early, cm_or, ld_ur};
        end
    end

    // ------------------------------------------------------------------
    // serial output, falling edge
    // ------------------------------------------------------------------
    wire cur_tx = xfer & cvalid & m_tx[slot[2:0]];
    wire d_bit  = cur_tx & in_data & txw[bidx];
    wire d_oe   = xfer & (cur_tx | f_mskz);

    always @(negedge bclk or posedge rst_eng) begin
        if (rst_eng) begin
            sd_o  <= 1'b0;
            sd_oe <= 1'b0;
        end else begin
            sd_o  <= d_bit;
            sd_oe <= d_oe;
        end
    end

    // [11:9] overrun slot [8] overrun active [7:5] underrun slot
    // [4] underrun active [3] flywheel [2] transfer [1:0] state
    assign stat = {or_slot, or_act, ur_slot, ur_act, fly, xfer, st};
endmodule


// -----------------------------------------------------------------------------
// gen_i2s: top level
// -----------------------------------------------------------------------------
module gen_i2s (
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
    input  wire        bclk_i,
    input  wire        fs_i,
    input  wire        sd_i,
    output wire        sd_o,
    output wire        sd_oe
);
    // word offsets (PADDR[11:2])
    localparam [9:0] A_CTRL   = 10'h000;   // 0x00
    localparam [9:0] A_CMD    = 10'h001;   // 0x04
    localparam [9:0] A_FMT    = 10'h002;   // 0x08
    localparam [9:0] A_FRAME  = 10'h003;   // 0x0C
    localparam [9:0] A_SLOTEN = 10'h004;   // 0x10
    localparam [9:0] A_MUTE   = 10'h005;   // 0x14
    localparam [9:0] A_WMARK  = 10'h006;   // 0x18
    localparam [9:0] A_STATUS = 10'h007;   // 0x1C
    localparam [9:0] A_LEVEL  = 10'h008;   // 0x20
    localparam [9:0] A_TXDATA = 10'h009;   // 0x24
    localparam [9:0] A_RXDATA = 10'h00A;   // 0x28
    localparam [9:0] A_RIS    = 10'h00B;   // 0x2C
    localparam [9:0] A_IE     = 10'h00C;   // 0x30
    localparam [9:0] A_MIS    = 10'h00D;   // 0x34
    localparam [9:0] A_ID     = 10'h00E;   // 0x38

    localparam [31:0] ID_VALUE = 32'h4932_5331;

    wire prst = ~PRESETn;

    assign PREADY = 1'b1;

    // ------------------------------------------------------------------
    // APB decode
    // ------------------------------------------------------------------
    wire [9:0] widx = PADDR[11:2];
    wire       acc  = PSEL & PENABLE;
    wire       wr   = acc & PWRITE;
    wire       rd   = acc & ~PWRITE;

    wire w_ctrl   = wr & (widx == A_CTRL);
    wire w_cmd    = wr & (widx == A_CMD);
    wire w_fmt    = wr & (widx == A_FMT);
    wire w_frame  = wr & (widx == A_FRAME);
    wire w_sloten = wr & (widx == A_SLOTEN);
    wire w_mute   = wr & (widx == A_MUTE);
    wire w_wmark  = wr & (widx == A_WMARK);
    wire w_txdata = wr & (widx == A_TXDATA);
    wire w_ris    = wr & (widx == A_RIS);
    wire w_ie     = wr & (widx == A_IE);
    wire r_rxdata = rd & (widx == A_RXDATA);

    // commands
    wire do_srst  = w_cmd & PWDATA[2];
    wire do_txfl  = w_cmd & (PWDATA[0] | PWDATA[2]);
    wire do_rxfl  = w_cmd & (PWDATA[1] | PWDATA[2]);

    // ------------------------------------------------------------------
    // registers
    // ------------------------------------------------------------------
    reg        c_en;
    reg        c_lossrst;
    reg [7:0]  c_clkto;
    reg        g_tdm;
    reg        g_dly;
    reg        g_pol;
    reg        g_lvl;
    reg        g_lsbf;
    reg        g_sext;
    reg        g_mskz;
    reg [2:0]  g_nslot;
    reg [4:0]  g_slotw;
    reg [4:0]  g_dataw;
    reg [7:0]  g_flen;
    reg [31:0] g_mute;
    reg [15:0] r_slots;
    reg [3:0]  r_txwm;
    reg [3:0]  r_rxwm;
    reg [9:0]  r_ie;
    reg [9:2]  r_ris;
    reg        mreq;

    wire       mack_b;
    wire       mack_s;
    wire       pend = mreq ^ mack_s;

    // CTRL
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            c_en      <= 1'b0;
            c_lossrst <= 1'b0;
            c_clkto   <= 8'd32;
        end else if (do_srst) begin
            c_en      <= 1'b0;
        end else if (w_ctrl) begin
            c_en      <= PWDATA[0];
            c_lossrst <= PWDATA[1];
            c_clkto   <= PWDATA[15:8];
        end
    end

    // FMT, FRAME, MUTE: writes ignored while CTRL.EN = 1
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            g_tdm   <= 1'b0;
            g_dly   <= 1'b1;
            g_pol   <= 1'b0;
            g_lvl   <= 1'b0;
            g_lsbf  <= 1'b0;
            g_sext  <= 1'b0;
            g_mskz  <= 1'b0;
            g_nslot <= 3'd1;
            g_slotw <= 5'd15;
            g_dataw <= 5'd15;
            g_flen  <= 8'd31;
            g_mute  <= 32'd0;
        end else begin
            if (w_fmt && !c_en) begin
                g_tdm   <= PWDATA[0];
                g_dly   <= PWDATA[1];
                g_pol   <= PWDATA[2];
                g_lvl   <= PWDATA[3];
                g_lsbf  <= PWDATA[4];
                g_sext  <= PWDATA[5];
                g_mskz  <= PWDATA[6];
                g_nslot <= PWDATA[10:8];
                g_slotw <= PWDATA[20:16];
                g_dataw <= PWDATA[28:24];
            end
            if (w_frame && !c_en)
                g_flen <= PWDATA[7:0];
            if (w_mute && !c_en)
                g_mute <= PWDATA;
        end
    end

    // SLOTEN and its handshake: writes ignored while an update is pending
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            r_slots <= 16'h0303;
            mreq    <= 1'b0;
        end else if (do_srst) begin
            mreq    <= 1'b0;
        end else if (w_sloten && !pend) begin
            r_slots <= PWDATA[15:0];
            mreq    <= ~mreq;
        end
    end

    gen_i2s_sync #(.W(1)) u_mack_sync (
        .clk (PCLK),
        .rst (prst),
        .clr (do_srst),
        .d   (mack_b),
        .q   (mack_s)
    );

    // WMARK, IE
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            r_txwm <= 4'd4;
            r_rxwm <= 4'd4;
            r_ie   <= 10'd0;
        end else begin
            if (w_wmark) begin
                r_txwm <= PWDATA[3:0];
                r_rxwm <= PWDATA[11:8];
            end
            if (w_ie)
                r_ie <= PWDATA[9:0];
        end
    end

    // ------------------------------------------------------------------
    // bit-clock loss detector (PCLK)
    // ------------------------------------------------------------------
    reg       cs1;
    reg       cs2;
    reg       cs3;
    reg [7:0] ccnt;
    reg       lost;

    wire ctog   = cs2 ^ cs3;
    wire lost_n = (c_clkto != 8'd0) & ~ctog & (ccnt >= c_clkto);

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            cs1  <= 1'b0;
            cs2  <= 1'b0;
            cs3  <= 1'b0;
            ccnt <= 8'd0;
            lost <= 1'b0;
        end else begin
            cs1  <= bclk_i;
            cs2  <= cs1;
            cs3  <= cs2;
            if (ctog)
                ccnt <= 8'd0;
            else if (ccnt != 8'hFF)
                ccnt <= ccnt + 8'd1;
            lost <= lost_n;
        end
    end

    // ------------------------------------------------------------------
    // reset requests into the bit-clock domain (one register each, so the
    // asynchronous inputs of the reset bridges cannot glitch)
    // ------------------------------------------------------------------
    reg rq_core;
    reg rq_eng;
    reg rq_txf;
    reg rq_rxf;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            rq_core <= 1'b0;
            rq_eng  <= 1'b0;
            rq_txf  <= 1'b0;
            rq_rxf  <= 1'b0;
        end else begin
            rq_core <= do_srst;
            rq_eng  <= do_srst | (c_lossrst & lost);
            rq_txf  <= do_txfl;
            rq_rxf  <= do_rxfl;
        end
    end

    wire rst_core;
    wire rst_eng;
    wire rst_txf;
    wire rst_rxf;

    gen_i2s_rstsync u_rs_core (.clk(bclk_i), .arst(prst | rq_core), .rst(rst_core));
    gen_i2s_rstsync u_rs_eng  (.clk(bclk_i), .arst(prst | rq_eng),  .rst(rst_eng));
    gen_i2s_rstsync u_rs_txf  (.clk(bclk_i), .arst(prst | rq_txf),  .rst(rst_txf));
    gen_i2s_rstsync u_rs_rxf  (.clk(bclk_i), .arst(prst | rq_rxf),  .rst(rst_rxf));

    // ------------------------------------------------------------------
    // FIFOs
    // ------------------------------------------------------------------
    wire [3:0]  tx_lvl;
    wire        tx_full;
    wire [3:0]  tx_rlvl_unused;
    wire        tx_empty_b;
    wire [31:0] tx_head_b;
    wire        tx_pop_b;

    wire [3:0]  rx_wlvl_unused;
    wire        rx_full_b;
    wire        rx_push_b;
    wire [31:0] rx_word_b;
    wire [3:0]  rx_lvl;
    wire        rx_empty;
    wire [31:0] rx_head;

    gen_i2s_afifo u_txfifo (
        .wclk   (PCLK),
        .wrst   (prst),
        .wclr   (do_txfl),
        .wput   (w_txdata),
        .wdata  (PWDATA),
        .wlevel (tx_lvl),
        .wfull  (tx_full),
        .rclk   (bclk_i),
        .rrst   (rst_txf),
        .rclr   (1'b0),
        .rget   (tx_pop_b),
        .rlevel (tx_rlvl_unused),
        .rempty (tx_empty_b),
        .rdata  (tx_head_b)
    );

    gen_i2s_afifo u_rxfifo (
        .wclk   (bclk_i),
        .wrst   (rst_rxf),
        .wclr   (1'b0),
        .wput   (rx_push_b),
        .wdata  (rx_word_b),
        .wlevel (rx_wlvl_unused),
        .wfull  (rx_full_b),
        .rclk   (PCLK),
        .rrst   (prst),
        .rclr   (do_rxfl),
        .rget   (r_rxdata),
        .rlevel (rx_lvl),
        .rempty (rx_empty),
        .rdata  (rx_head)
    );

    // ------------------------------------------------------------------
    // bit-clock engine
    // ------------------------------------------------------------------
    wire [11:0] stat_b;
    wire [5:0]  etog_b;

    gen_i2s_engine u_engine (
        .bclk      (bclk_i),
        .rst_core  (rst_core),
        .rst_eng   (rst_eng),
        .fs_i      (fs_i),
        .sd_i      (sd_i),
        .sd_o      (sd_o),
        .sd_oe     (sd_oe),
        .en_p      (c_en),
        .cfg_tdm   (g_tdm),
        .cfg_dly   (g_dly),
        .cfg_pol   (g_pol),
        .cfg_lvl   (g_lvl),
        .cfg_lsbf  (g_lsbf),
        .cfg_sext  (g_sext),
        .cfg_mskz  (g_mskz),
        .cfg_nslot (g_nslot),
        .cfg_slotw (g_slotw),
        .cfg_dataw (g_dataw),
        .cfg_flen  (g_flen),
        .cfg_mute  (g_mute),
        .cfg_slots (r_slots),
        .mreq_p    (mreq),
        .mack      (mack_b),
        .tx_empty  (tx_empty_b),
        .tx_head   (tx_head_b),
        .tx_pop    (tx_pop_b),
        .rx_full   (rx_full_b),
        .rx_push   (rx_push_b),
        .rx_word   (rx_word_b),
        .stat      (stat_b),
        .etog      (etog_b)
    );

    // ------------------------------------------------------------------
    // bit-clock status and events into PCLK
    // ------------------------------------------------------------------
    wire [11:0] stat_s;
    wire [5:0]  ev_s;
    reg  [5:0]  ev_d;

    gen_i2s_sync #(.W(12)) u_stat_sync (
        .clk (PCLK),
        .rst (prst),
        .clr (do_srst),
        .d   (stat_b),
        .q   (stat_s)
    );

    gen_i2s_sync #(.W(6)) u_ev_sync (
        .clk (PCLK),
        .rst (prst),
        .clr (do_srst),
        .d   (etog_b),
        .q   (ev_s)
    );

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            ev_d <= 6'd0;
        else if (do_srst)
            ev_d <= 6'd0;
        else
            ev_d <= ev_s;
    end

    wire [5:0] ev_p = ev_s ^ ev_d;

    // ------------------------------------------------------------------
    // interrupts
    // RIS[0] TXREQ  (live)   TX level <= TXWM
    // RIS[1] RXREQ  (live)   RX level >= RXWM
    // RIS[2] TXUR   RIS[3] RXOR   RIS[4] FSEARLY   RIS[5] FSLATE
    // RIS[6] FSMISS RIS[7] FSACQ  RIS[8] CLKLOSS   RIS[9] TXOVF
    // ------------------------------------------------------------------
    wire       txreq   = (tx_lvl <= r_txwm);
    wire       rxreq   = (rx_lvl >= r_rxwm);
    wire [9:2] ris_set = {w_txdata & tx_full, lost_n & ~lost,
                          ev_p[5], ev_p[4], ev_p[3], ev_p[2], ev_p[1], ev_p[0]};
    wire [9:2] ris_clr = w_ris ? PWDATA[9:2] : 8'd0;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            r_ris <= 8'd0;
        else if (do_srst)
            r_ris <= 8'd0;
        else
            r_ris <= (r_ris & ~ris_clr) | ris_set;
    end

    wire [9:0] ris = {r_ris, rxreq, txreq};
    wire [9:0] mis = ris & r_ie;

    assign IRQ = |mis;

    // ------------------------------------------------------------------
    // read mux
    // ------------------------------------------------------------------
    reg [31:0] rmux;

    always @(*) begin
        case (widx)
            A_CTRL:   rmux = {16'd0, c_clkto, 6'd0, c_lossrst, c_en};
            A_FMT:    rmux = {3'd0, g_dataw, 3'd0, g_slotw, 5'd0, g_nslot,
                              1'b0, g_mskz, g_sext, g_lsbf, g_lvl, g_pol,
                              g_dly, g_tdm};
            A_FRAME:  rmux = {24'd0, g_flen};
            A_SLOTEN: rmux = {16'd0, r_slots};
            A_MUTE:   rmux = g_mute;
            A_WMARK:  rmux = {20'd0, r_rxwm, 4'd0, r_txwm};
            A_STATUS: rmux = {18'd0, lost, pend, stat_s};
            A_LEVEL:  rmux = {20'd0, rx_lvl, 4'd0, tx_lvl};
            A_RXDATA: rmux = rx_empty ? 32'd0 : rx_head;
            A_RIS:    rmux = {22'd0, ris};
            A_IE:     rmux = {22'd0, r_ie};
            A_MIS:    rmux = {22'd0, mis};
            A_ID:     rmux = ID_VALUE;
            default:  rmux = 32'd0;
        endcase
    end

    assign PRDATA = PSEL ? rmux : 32'd0;
endmodule
