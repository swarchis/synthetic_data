// ============================================================================
// gen_r8_opus.v
//
// SPI target (slave) controller with an APB3 register interface.
//
// The external SPI controller drives sck_i, cs_n_i and mosi_i.  All three are
// sampled on PCLK through two-stage synchronizers; SCK must be at most
// PCLK / 8.  The block numbers the SCK edges of each transaction, samples
// MOSI and drives MISO according to one of four clock modes (CPOL / CPHA),
// moves 8-, 16- or 32-bit words MSB or LSB first through 4-entry TX and RX
// FIFOs, and reports overflow, underrun, CS-abort, CS-start, CS-end and
// CS-inactive timeout events through a sticky interrupt status register.
//
// Modules in this file:
//   gen_spi_tgt     top level: APB register file, FIFOs, interrupt logic
//   spi_tgt_sync    two-stage input synchronizer
//   spi_tgt_fifo    4-entry x 32-bit FIFO with level and flush
//   spi_tgt_engine  CS / SCK event decoding, shift registers, MISO driver
//   spi_tgt_tmo     CS-inactive timeout (free-running prescaler + timer)
//
// Register map (PADDR[7:2] selects the word, other address bits ignored):
//   0x00 CTRL     RW   [0] EN
//   0x04 CMD      WO   [0] ARM, [1] DISARM
//   0x08 CFG      RW   [0] CPHA, [1] CPOL, [3:2] WSIZE, [4] LSBF
//   0x0C STATUS   RO   [2:0] RXLVL, [6:4] TXLVL, [8] ACTIVE, [9] TXARM,
//                      [20:16] BITCNT, [31:24] WCNT
//   0x10 TXDATA   WO   push into the TX FIFO
//   0x14 RXDATA   RO   head of the RX FIFO, read pops
//   0x18 UNDR     RW   underrun pattern
//   0x1C TOCFG    RW   [11:0] TOVAL, [23:16] TOPRE
//   0x20 FIFOCTL  RW   [2:0] RXWM, [6:4] TXWM, [8] TXFLUSH (W), [9] RXFLUSH (W)
//   0x24 ISTAT    RW1C interrupt status
//   0x28 IEN      RW   interrupt enable
//   0x2C IPEND    RO   ISTAT & IEN
//   0x30 ID       RO   0x53540100
// ============================================================================


// ----------------------------------------------------------------------------
// spi_tgt_sync: two-stage synchronizer with a configurable reset value.
// The output is the input as it was sampled two rising edges earlier.
// ----------------------------------------------------------------------------
module spi_tgt_sync #(
    parameter RST_VAL = 1'b0
) (
    input  wire PCLK,
    input  wire PRESETn,
    input  wire d_i,
    output wire q_o
);

    reg stage1;
    reg stage2;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            stage1 <= RST_VAL;
            stage2 <= RST_VAL;
        end else begin
            stage1 <= d_i;
            stage2 <= stage1;
        end
    end

    assign q_o = stage2;

endmodule


// ----------------------------------------------------------------------------
// spi_tgt_fifo: 4-entry x 32-bit FIFO.
//
// * A push is accepted only when the level (before the edge) is below 4.
// * A pop is performed only when the level (before the edge) is above 0.
// * Accepted push and pop in the same cycle: the level is unchanged.
// * Flush empties the FIFO at the edge, overriding any push or pop.
// * head_o is the oldest entry, or 0 when the FIFO is empty.
// ----------------------------------------------------------------------------
module spi_tgt_fifo (
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        push_i,
    input  wire [31:0] wdata_i,
    input  wire        pop_i,
    input  wire        flush_i,
    output wire [31:0] head_o,
    output wire [2:0]  level_o,
    output wire        full_o,
    output wire        empty_o
);

    reg [31:0] mem0;
    reg [31:0] mem1;
    reg [31:0] mem2;
    reg [31:0] mem3;
    reg [1:0]  rptr;
    reg [1:0]  wptr;
    reg [2:0]  level;

    wire do_push = push_i & ~full_o;
    wire do_pop  = pop_i & ~empty_o;

    assign full_o  = (level == 3'd4);
    assign empty_o = (level == 3'd0);
    assign level_o = level;

    reg [31:0] head_mux;
    always @(*) begin
        case (rptr)
            2'd0:    head_mux = mem0;
            2'd1:    head_mux = mem1;
            2'd2:    head_mux = mem2;
            default: head_mux = mem3;
        endcase
    end

    assign head_o = empty_o ? 32'h0000_0000 : head_mux;

    // storage
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            mem0 <= 32'h0000_0000;
            mem1 <= 32'h0000_0000;
            mem2 <= 32'h0000_0000;
            mem3 <= 32'h0000_0000;
        end else if (do_push && !flush_i) begin
            case (wptr)
                2'd0:    mem0 <= wdata_i;
                2'd1:    mem1 <= wdata_i;
                2'd2:    mem2 <= wdata_i;
                default: mem3 <= wdata_i;
            endcase
        end
    end

    // pointers and level
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            rptr  <= 2'd0;
            wptr  <= 2'd0;
            level <= 3'd0;
        end else if (flush_i) begin
            rptr  <= 2'd0;
            wptr  <= 2'd0;
            level <= 3'd0;
        end else begin
            if (do_push)
                wptr <= wptr + 2'd1;
            if (do_pop)
                rptr <= rptr + 2'd1;
            if (do_push && !do_pop)
                level <= level + 3'd1;
            else if (do_pop && !do_push)
                level <= level - 3'd1;
        end
    end

endmodule


// ----------------------------------------------------------------------------
// spi_tgt_engine: transaction engine.
//
// Works on the synchronized pins.  A CS assertion is seen when the current
// synchronized CS is 0 and the previous one is 1; a deassertion ends an
// active transaction when the current synchronized CS is 1.  SCK changes are
// processed only while a transaction is active and CS is still low.
//
// Edge numbering: edge 1 is the first processed SCK change to the level
// opposite the latched CPOL; every later processed change is the next edge.
// Within a word of N bits there are 2N edges.  With CPHA = 0 odd edges
// sample and even edges drive (the last even edge loads the next word).
// With CPHA = 1 odd edges drive (the first one loads the word) and even
// edges sample.  CPHA = 0 also loads the first word at the CS assertion.
// ----------------------------------------------------------------------------
module spi_tgt_engine (
    input  wire        PCLK,
    input  wire        PRESETn,
    // live configuration
    input  wire        en_i,
    input  wire        txarm_i,
    input  wire        cpha_i,
    input  wire        cpol_i,
    input  wire [1:0]  wsz_i,
    input  wire        lsbf_i,
    // synchronized pins
    input  wire        sck_s_i,
    input  wire        cs_s_i,
    input  wire        mosi_s_i,
    // transmit data source
    input  wire [31:0] tx_head_i,
    input  wire        tx_empty_i,
    input  wire [31:0] undr_i,
    output wire        tx_pop_o,
    output wire        tx_unf_o,
    // receive data sink
    output wire        rx_push_o,
    output wire [31:0] rx_word_o,
    // transaction events and status
    output wire        cs_start_o,
    output wire        cs_end_o,
    output wire        cs_abort_o,
    output wire        active_o,
    output wire [4:0]  bitcnt_o,
    output wire [7:0]  wcnt_o,
    // MISO pin
    output wire        miso_o,
    output wire        miso_oe
);

    // ------------------------------------------------------------------
    // previous synchronized values (edge detection)
    // ------------------------------------------------------------------
    reg sck_p;
    reg cs_p;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            sck_p <= 1'b0;
            cs_p  <= 1'b1;
        end else begin
            sck_p <= sck_s_i;
            cs_p  <= cs_s_i;
        end
    end

    // ------------------------------------------------------------------
    // transaction state
    // ------------------------------------------------------------------
    reg        act;       // transaction in progress
    reg        started;   // edge 1 has been seen
    reg        arm_l;     // TXARM latched at CS assertion
    reg        cpha_l;    // CFG latched at CS assertion
    reg        cpol_l;
    reg [1:0]  wsz_l;
    reg        lsbf_l;
    reg [5:0]  epos;      // edge position inside the current word (0..2N-1)
    reg [4:0]  rbits;     // bits sampled in the current word
    reg [31:0] rxsh;      // receive assembly register
    reg [31:0] txsh;      // word being transmitted
    reg        dout;      // MISO data register
    reg        doe;       // MISO output enable register
    reg [7:0]  wcnt;      // words completed in this transaction

    // index of the last bit of a word for a WSIZE code
    function [5:0] last_bit;
        input [1:0] wsz;
        begin
            case (wsz)
                2'd0:    last_bit = 5'd7;
                2'd1:    last_bit = 5'd15;
                default: last_bit = 5'd31;
            endcase
        end
    endfunction

    wire [4:0] lb_l   = last_bit(wsz_l);   // latched word size
    wire [4:0] lb_c   = last_bit(wsz_i);   // live CFG word size
    wire [5:0] lpos_l = {lb_l, 1'b1};      // last edge position 2N-1

    // ------------------------------------------------------------------
    // events
    // ------------------------------------------------------------------
    wire cs_start = en_i & ~cs_s_i & cs_p;
    wire cs_end   = en_i & act & cs_s_i;
    wire sck_chg  = en_i & act & ~cs_s_i & (sck_s_i ^ sck_p);

    // before edge 1 only a leading change (away from CPOL) is counted
    wire edge_ok  = started | (sck_s_i ^ cpol_l);
    wire cnt_edge = sck_chg & edge_ok;

    // sampling positions: even positions for CPHA=0, odd for CPHA=1
    wire samp_pos = (epos[0] == cpha_l);
    wire samp     = cnt_edge & samp_pos;
    wire drv      = cnt_edge & ~samp_pos & arm_l;
    wire last_rx  = (rbits == lb_l);

    // word loads
    wire load_pos   = cpha_l ? (epos == 6'd0) : (epos == lpos_l);
    wire load_start = cs_start & txarm_i & ~cpha_i;
    wire load_edge  = drv & load_pos;
    wire tx_load    = load_start | load_edge;

    wire [31:0] new_word = tx_empty_i ? undr_i : tx_head_i;

    // position (in the data word) of the first transmitted bit
    wire [4:0] first_idx = cs_start ? (lsbf_i ? 5'd0 : lb_c)
                                    : (lsbf_l ? 5'd0 : lb_l);

    // transmitted bit number for a non-load drive edge: (epos + 1) / 2
    wire [5:0] kpos   = (epos + 6'd1) >> 1;
    wire [4:0] tx_k   = kpos[4:0];
    wire [4:0] tx_idx = lsbf_l ? tx_k : (lb_l - tx_k);

    // receive bit position in the data word
    wire [4:0] rx_idx = lsbf_l ? rbits : (lb_l - rbits);

    // ------------------------------------------------------------------
    // state update
    // ------------------------------------------------------------------
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            act     <= 1'b0;
            started <= 1'b0;
            arm_l   <= 1'b0;
            cpha_l  <= 1'b0;
            cpol_l  <= 1'b0;
            wsz_l   <= 2'd0;
            lsbf_l  <= 1'b0;
            epos    <= 6'd0;
            rbits   <= 5'd0;
            rxsh    <= 32'h0000_0000;
            txsh    <= 32'h0000_0000;
            dout    <= 1'b0;
            doe     <= 1'b0;
            wcnt    <= 8'd0;
        end else if (!en_i) begin
            // disabled: the engine is held idle
            act     <= 1'b0;
            started <= 1'b0;
            epos    <= 6'd0;
            rbits   <= 5'd0;
            rxsh    <= 32'h0000_0000;
            dout    <= 1'b0;
            doe     <= 1'b0;
        end else if (cs_start) begin
            // CS assertion: latch configuration and arm state
            act     <= 1'b1;
            started <= 1'b0;
            epos    <= 6'd0;
            rbits   <= 5'd0;
            rxsh    <= 32'h0000_0000;
            wcnt    <= 8'd0;
            cpha_l  <= cpha_i;
            cpol_l  <= cpol_i;
            wsz_l   <= wsz_i;
            lsbf_l  <= lsbf_i;
            arm_l   <= txarm_i;
            doe     <= txarm_i;
            if (load_start) begin
                txsh <= new_word;
                dout <= new_word[first_idx];
            end else begin
                dout <= 1'b0;
            end
        end else if (cs_end) begin
            // CS deassertion: end the transaction, drop any partial word
            act     <= 1'b0;
            started <= 1'b0;
            epos    <= 6'd0;
            rbits   <= 5'd0;
            rxsh    <= 32'h0000_0000;
            dout    <= 1'b0;
            doe     <= 1'b0;
        end else if (cnt_edge) begin
            started <= 1'b1;
            if (epos == lpos_l)
                epos <= 6'd0;
            else
                epos <= epos + 6'd1;

            if (samp) begin
                if (last_rx) begin
                    rbits <= 5'd0;
                    rxsh  <= 32'h0000_0000;
                    wcnt  <= wcnt + 8'd1;
                end else begin
                    rbits        <= rbits + 5'd1;
                    rxsh[rx_idx] <= mosi_s_i;
                end
            end

            if (drv) begin
                if (load_pos) begin
                    txsh <= new_word;
                    dout <= new_word[first_idx];
                end else begin
                    dout <= txsh[tx_idx];
                end
            end
        end
    end

    // ------------------------------------------------------------------
    // outputs
    // ------------------------------------------------------------------
    assign tx_pop_o   = tx_load & ~tx_empty_i;
    assign tx_unf_o   = tx_load & tx_empty_i;
    assign rx_push_o  = samp & last_rx;
    assign rx_word_o  = rxsh | ({31'd0, mosi_s_i} << rx_idx);
    assign cs_start_o = cs_start;
    assign cs_end_o   = cs_end;
    assign cs_abort_o = cs_end & (rbits != 5'd0);
    assign active_o   = act;
    assign bitcnt_o   = rbits;
    assign wcnt_o     = wcnt;
    assign miso_o     = dout;
    assign miso_oe    = doe;

endmodule


// ----------------------------------------------------------------------------
// spi_tgt_tmo: CS-inactive timeout.
//
// A free-running 8-bit prescaler produces a tick in every cycle where it
// equals TOPRE, then restarts from 0.  The timer is armed by the end of a
// transaction, counts ticks (saturating at 4095) and fires once when it is
// at or above a non-zero TOVAL.  A CS assertion or EN = 0 disarms it.
// ----------------------------------------------------------------------------
module spi_tgt_tmo (
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        en_i,
    input  wire        start_i,     // CS assertion processed
    input  wire        end_i,       // CS deassertion processed
    input  wire [11:0] toval_i,
    input  wire [7:0]  topre_i,
    output wire        fire_o
);

    reg [7:0]  pcnt;
    reg [11:0] tcnt;
    reg        armed;

    wire tick = (pcnt == topre_i);

    assign fire_o = en_i & armed & ~start_i & (toval_i != 12'd0) &
                    (tcnt >= toval_i);

    // free-running prescaler
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            pcnt <= 8'd0;
        else if (tick)
            pcnt <= 8'd0;
        else
            pcnt <= pcnt + 8'd1;
    end

    // timer
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            armed <= 1'b0;
            tcnt  <= 12'd0;
        end else if (!en_i) begin
            armed <= 1'b0;
            tcnt  <= 12'd0;
        end else if (start_i) begin
            armed <= 1'b0;
            tcnt  <= 12'd0;
        end else if (end_i) begin
            armed <= 1'b1;
            tcnt  <= 12'd0;
        end else if (fire_o) begin
            armed <= 1'b0;
        end else if (armed && tick && (tcnt != 12'hFFF)) begin
            tcnt  <= tcnt + 12'd1;
        end
    end

endmodule


// ----------------------------------------------------------------------------
// gen_spi_tgt: top level.
// ----------------------------------------------------------------------------
module gen_spi_tgt (
    input  wire        PCLK,
    input  wire        PRESETn,
    // APB3 slave
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    input  wire [31:0] PADDR,
    input  wire [31:0] PWDATA,
    output reg  [31:0] PRDATA,
    output wire        PREADY,
    // interrupt
    output wire        IRQ,
    // SPI pins
    input  wire        sck_i,
    input  wire        cs_n_i,
    input  wire        mosi_i,
    output wire        miso_o,
    output wire        miso_oe
);

    // ------------------------------------------------------------------
    // register word indexes (PADDR[7:2])
    // ------------------------------------------------------------------
    localparam [5:0] R_CTRL    = 6'h00;
    localparam [5:0] R_CMD     = 6'h01;
    localparam [5:0] R_CFG     = 6'h02;
    localparam [5:0] R_STATUS  = 6'h03;
    localparam [5:0] R_TXDATA  = 6'h04;
    localparam [5:0] R_RXDATA  = 6'h05;
    localparam [5:0] R_UNDR    = 6'h06;
    localparam [5:0] R_TOCFG   = 6'h07;
    localparam [5:0] R_FIFOCTL = 6'h08;
    localparam [5:0] R_ISTAT   = 6'h09;
    localparam [5:0] R_IEN     = 6'h0A;
    localparam [5:0] R_IPEND   = 6'h0B;
    localparam [5:0] R_ID      = 6'h0C;

    localparam [31:0] ID_VALUE = 32'h5354_0100;

    // interrupt bit positions
    localparam I_RXWM  = 0;
    localparam I_TXWM  = 1;
    localparam I_RXOVF = 2;
    localparam I_TXUNF = 3;
    localparam I_TXOVF = 4;
    localparam I_ABORT = 5;
    localparam I_TMO   = 6;
    localparam I_START = 7;
    localparam I_END   = 8;

    // ------------------------------------------------------------------
    // APB decode
    // ------------------------------------------------------------------
    wire [5:0] widx   = PADDR[7:2];
    wire       access = PSEL & PENABLE;
    wire       wr     = access & PWRITE;
    wire       rd     = access & ~PWRITE;

    wire wr_ctrl    = wr & (widx == R_CTRL);
    wire wr_cmd     = wr & (widx == R_CMD);
    wire wr_cfg     = wr & (widx == R_CFG);
    wire wr_txdata  = wr & (widx == R_TXDATA);
    wire wr_undr    = wr & (widx == R_UNDR);
    wire wr_tocfg   = wr & (widx == R_TOCFG);
    wire wr_fifoctl = wr & (widx == R_FIFOCTL);
    wire wr_istat   = wr & (widx == R_ISTAT);
    wire wr_ien     = wr & (widx == R_IEN);
    wire rd_rxdata  = rd & (widx == R_RXDATA);

    assign PREADY = 1'b1;

    // ------------------------------------------------------------------
    // configuration registers
    // ------------------------------------------------------------------
    reg        ctrl_en;
    reg        ctrl_txarm;
    reg        cfg_cpha;
    reg        cfg_cpol;
    reg [1:0]  cfg_wsz;
    reg        cfg_lsbf;
    reg [31:0] undr;
    reg [11:0] toval;
    reg [7:0]  topre;
    reg [2:0]  rxwm;
    reg [2:0]  txwm;
    reg [8:0]  ien;

    // engine events
    wire        cs_start;
    wire        cs_end;
    wire        cs_abort;
    wire        tx_pop;
    wire        tx_unf;
    wire        rx_push;
    wire [31:0] rx_word;
    wire        eng_active;
    wire [4:0]  eng_bitcnt;
    wire [7:0]  eng_wcnt;
    wire        tmo_fire;

    // FIFO flush pulses: take effect at the edge of the FIFOCTL write
    wire tx_flush = wr_fifoctl & PWDATA[8];
    wire rx_flush = wr_fifoctl & PWDATA[9];

    // CMD strobes
    wire cmd_arm    = wr_cmd & PWDATA[0];
    wire cmd_disarm = wr_cmd & PWDATA[1];

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            ctrl_en <= 1'b0;
        else if (wr_ctrl)
            ctrl_en <= PWDATA[0];
    end

    // TXARM: DISARM wins over ARM, and both win over the clear at CS
    // assertion (the transaction itself latches the value before the edge)
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            ctrl_txarm <= 1'b0;
        else if (cmd_disarm)
            ctrl_txarm <= 1'b0;
        else if (cmd_arm)
            ctrl_txarm <= 1'b1;
        else if (cs_start)
            ctrl_txarm <= 1'b0;
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            cfg_cpha <= 1'b0;
            cfg_cpol <= 1'b0;
            cfg_wsz  <= 2'd0;
            cfg_lsbf <= 1'b0;
        end else if (wr_cfg) begin
            cfg_cpha <= PWDATA[0];
            cfg_cpol <= PWDATA[1];
            cfg_wsz  <= PWDATA[3:2];
            cfg_lsbf <= PWDATA[4];
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            undr <= 32'hFFFF_FFFF;
        else if (wr_undr)
            undr <= PWDATA;
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            toval <= 12'd0;
            topre <= 8'd0;
        end else if (wr_tocfg) begin
            toval <= PWDATA[11:0];
            topre <= PWDATA[23:16];
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            rxwm <= 3'd1;
            txwm <= 3'd0;
        end else if (wr_fifoctl) begin
            rxwm <= PWDATA[2:0];
            txwm <= PWDATA[6:4];
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            ien <= 9'd0;
        else if (wr_ien)
            ien <= PWDATA[8:0];
    end

    // ------------------------------------------------------------------
    // pin synchronizers
    // ------------------------------------------------------------------
    wire sck_s;
    wire cs_s;
    wire mosi_s;

    spi_tgt_sync #(.RST_VAL(1'b0)) u_sync_sck (
        .PCLK    (PCLK),
        .PRESETn (PRESETn),
        .d_i     (sck_i),
        .q_o     (sck_s)
    );

    spi_tgt_sync #(.RST_VAL(1'b1)) u_sync_cs (
        .PCLK    (PCLK),
        .PRESETn (PRESETn),
        .d_i     (cs_n_i),
        .q_o     (cs_s)
    );

    spi_tgt_sync #(.RST_VAL(1'b0)) u_sync_mosi (
        .PCLK    (PCLK),
        .PRESETn (PRESETn),
        .d_i     (mosi_i),
        .q_o     (mosi_s)
    );

    // ------------------------------------------------------------------
    // FIFOs
    // ------------------------------------------------------------------
    wire [31:0] tx_head;
    wire [2:0]  tx_level;
    wire        tx_full;
    wire        tx_empty;
    wire [31:0] rx_head;
    wire [2:0]  rx_level;
    wire        rx_full;
    wire        rx_empty;

    spi_tgt_fifo u_txfifo (
        .PCLK    (PCLK),
        .PRESETn (PRESETn),
        .push_i  (wr_txdata),
        .wdata_i (PWDATA),
        .pop_i   (tx_pop),
        .flush_i (tx_flush),
        .head_o  (tx_head),
        .level_o (tx_level),
        .full_o  (tx_full),
        .empty_o (tx_empty)
    );

    spi_tgt_fifo u_rxfifo (
        .PCLK    (PCLK),
        .PRESETn (PRESETn),
        .push_i  (rx_push),
        .wdata_i (rx_word),
        .pop_i   (rd_rxdata),
        .flush_i (rx_flush),
        .head_o  (rx_head),
        .level_o (rx_level),
        .full_o  (rx_full),
        .empty_o (rx_empty)
    );

    // ------------------------------------------------------------------
    // transaction engine
    // ------------------------------------------------------------------
    spi_tgt_engine u_engine (
        .PCLK       (PCLK),
        .PRESETn    (PRESETn),
        .en_i       (ctrl_en),
        .txarm_i    (ctrl_txarm),
        .cpha_i     (cfg_cpha),
        .cpol_i     (cfg_cpol),
        .wsz_i      (cfg_wsz),
        .lsbf_i     (cfg_lsbf),
        .sck_s_i    (sck_s),
        .cs_s_i     (cs_s),
        .mosi_s_i   (mosi_s),
        .tx_head_i  (tx_head),
        .tx_empty_i (tx_empty),
        .undr_i     (undr),
        .tx_pop_o   (tx_pop),
        .tx_unf_o   (tx_unf),
        .rx_push_o  (rx_push),
        .rx_word_o  (rx_word),
        .cs_start_o (cs_start),
        .cs_end_o   (cs_end),
        .cs_abort_o (cs_abort),
        .active_o   (eng_active),
        .bitcnt_o   (eng_bitcnt),
        .wcnt_o     (eng_wcnt),
        .miso_o     (miso_o),
        .miso_oe    (miso_oe)
    );

    // ------------------------------------------------------------------
    // CS-inactive timeout
    // ------------------------------------------------------------------
    spi_tgt_tmo u_tmo (
        .PCLK    (PCLK),
        .PRESETn (PRESETn),
        .en_i    (ctrl_en),
        .start_i (cs_start),
        .end_i   (cs_end),
        .toval_i (toval),
        .topre_i (topre),
        .fire_o  (tmo_fire)
    );

    // ------------------------------------------------------------------
    // interrupt status
    // ------------------------------------------------------------------
    reg  [8:2] istat_q;     // sticky bits
    reg        irq_q;

    wire rx_ovf = rx_push & rx_full;
    wire tx_ovf = wr_txdata & tx_full;

    wire lvl_rxwm = (rx_level >= rxwm);
    wire lvl_txwm = (tx_level <= txwm);

    wire [8:2] istat_set;
    assign istat_set[I_RXOVF] = rx_ovf;
    assign istat_set[I_TXUNF] = tx_unf;
    assign istat_set[I_TXOVF] = tx_ovf;
    assign istat_set[I_ABORT] = cs_abort;
    assign istat_set[I_TMO]   = tmo_fire;
    assign istat_set[I_START] = cs_start;
    assign istat_set[I_END]   = cs_end;

    wire [8:2] istat_clr = wr_istat ? PWDATA[8:2] : 7'd0;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            istat_q <= 7'd0;
        else
            istat_q <= (istat_q & ~istat_clr) | istat_set;
    end

    // full status word: two level bits below the sticky bits
    wire [8:0] istat;
    assign istat[I_RXWM]  = lvl_rxwm;
    assign istat[I_TXWM]  = lvl_txwm;
    assign istat[I_END:I_RXOVF] = istat_q;

    wire [8:0] ipend = istat & ien;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            irq_q <= 1'b0;
        else
            irq_q <= |ipend;
    end

    assign IRQ = irq_q;

    // ------------------------------------------------------------------
    // read mux (combinational, follows PADDR every cycle)
    // ------------------------------------------------------------------
    always @(*) begin
        case (widx)
            R_CTRL:    PRDATA = {31'd0, ctrl_en};
            R_CMD:     PRDATA = 32'h0000_0000;
            R_CFG:     PRDATA = {27'd0, cfg_lsbf, cfg_wsz, cfg_cpol, cfg_cpha};
            R_STATUS:  PRDATA = {eng_wcnt, 3'd0, eng_bitcnt, 6'd0, ctrl_txarm,
                                 eng_active, 1'b0, tx_level, 1'b0, rx_level};
            R_TXDATA:  PRDATA = 32'h0000_0000;
            R_RXDATA:  PRDATA = rx_head;
            R_UNDR:    PRDATA = undr;
            R_TOCFG:   PRDATA = {8'd0, topre, 4'd0, toval};
            R_FIFOCTL: PRDATA = {25'd0, txwm, 1'b0, rxwm};
            R_ISTAT:   PRDATA = {23'd0, istat};
            R_IEN:     PRDATA = {23'd0, ien};
            R_IPEND:   PRDATA = {23'd0, ipend};
            R_ID:      PRDATA = ID_VALUE;
            default:   PRDATA = 32'h0000_0000;
        endcase
    end

endmodule
