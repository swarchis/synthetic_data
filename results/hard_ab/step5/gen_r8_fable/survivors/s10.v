//==============================================================================
// gen_r8_fable.v
//
// SPI target (slave) controller with an APB3 register port.
//
// Everything runs on PCLK. The three SPI inputs are oversampled through
// two-flop synchronizers, so SCK must be no faster than PCLK/8.
//
// Modules in this file:
//   gen_spi_tgt        top level: APB decode, configuration registers, read mux
//   gen_spi_tgt_sync   two-flop synchronizer for one input pin
//   gen_spi_tgt_pins   the three synchronizers plus the edge-history flops
//   gen_spi_tgt_fifo   4-entry, 32-bit FIFO with flush
//   gen_spi_tgt_frame  frame tracking, SCK edge classification, shifters
//   gen_spi_tgt_idle   CS-inactive timeout timer
//   gen_spi_tgt_irq    sticky event flags and the interrupt output
//
// Register map (PADDR[11:2] selects, everything else in PADDR is ignored):
//   0x00 CTRL     0x04 CFG      0x08 STATUS   0x0C TXDATA   0x10 RXDATA
//   0x14 UDRPAT   0x18 FIFOCTL  0x1C TMOCFG   0x20 TMOCNT   0x24 FSTAT
//   0x28 IE       0x2C RIS      0x30 MIS
//==============================================================================


//------------------------------------------------------------------------------
// Two-flop synchronizer. Both flops reset to RST_VAL so that an idle pin level
// produces no event when reset is released.
//------------------------------------------------------------------------------
module gen_spi_tgt_sync #(
    parameter RST_VAL = 1'b0
) (
    input  wire clk,
    input  wire rst_n,
    input  wire d,
    output wire q
);

    reg stage1;
    reg stage2;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            stage2 <= RST_VAL;
            stage2 <= RST_VAL;
        end else begin
            stage1 <= d;
            stage2 <= stage1;
        end
    end

    assign q = stage2;

endmodule


//------------------------------------------------------------------------------
// Pin front end: synchronizes SCK, CS and MOSI and keeps a one-clock history of
// the synchronized SCK and CS so that the frame engine can detect edges.
//
//   xxx_s : synchronized value (second synchronizer flop)
//   xxx_d : xxx_s one clock earlier
//
// CS is active low and resets to the inactive level (1). SCK and MOSI reset
// to 0.
//------------------------------------------------------------------------------
module gen_spi_tgt_pins (
    input  wire clk,
    input  wire rst_n,
    input  wire sck_i,
    input  wire cs_n_i,
    input  wire mosi_i,
    output wire sck_s,
    output wire sck_d,
    output wire cs_s,
    output wire cs_d,
    output wire mosi_s
);

    reg sck_hist;
    reg cs_hist;

    gen_spi_tgt_sync #(
        .RST_VAL (1'b0)
    ) u_sync_sck (
        .clk   (clk),
        .rst_n (rst_n),
        .d     (sck_i),
        .q     (sck_s)
    );

    gen_spi_tgt_sync #(
        .RST_VAL (1'b1)
    ) u_sync_cs (
        .clk   (clk),
        .rst_n (rst_n),
        .d     (cs_n_i),
        .q     (cs_s)
    );

    gen_spi_tgt_sync #(
        .RST_VAL (1'b0)
    ) u_sync_mosi (
        .clk   (clk),
        .rst_n (rst_n),
        .d     (mosi_i),
        .q     (mosi_s)
    );

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sck_hist <= 1'b0;
            cs_hist  <= 1'b1;
        end else begin
            sck_hist <= sck_s;
            cs_hist  <= cs_s;
        end
    end

    assign sck_d = sck_hist;
    assign cs_d  = cs_hist;

endmodule


//------------------------------------------------------------------------------
// 4-entry, 32-bit synchronous FIFO.
//
//   * push is accepted only when the FIFO is not full (level before the edge)
//   * pop  is accepted only when the FIFO is not empty (level before the edge)
//   * an accepted push together with an accepted pop leaves the level unchanged
//   * flush wins over push and pop: the FIFO is empty after the edge and a
//     word pushed on that edge is not stored
//
// head is the oldest entry. It is not gated: when the FIFO is empty it shows
// whatever the storage at the read pointer holds.
//------------------------------------------------------------------------------
module gen_spi_tgt_fifo (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        flush,
    input  wire        push,
    input  wire [31:0] din,
    input  wire        pop,
    output wire [31:0] head,
    output wire [2:0]  level,
    output wire        empty,
    output wire        full
);

    reg [31:0] mem0;
    reg [31:0] mem1;
    reg [31:0] mem2;
    reg [31:0] mem3;
    reg [1:0]  wptr;
    reg [1:0]  rptr;
    reg [2:0]  count;
    reg [31:0] head_mux;

    wire do_push;
    wire do_pop;

    assign empty   = (count == 3'd0);
    assign full    = (count == 3'd4);
    assign level   = count;
    assign do_push = push & ~full;
    assign do_pop  = pop & ~empty;

    // Pointers and level.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wptr  <= 2'd0;
            rptr  <= 2'd0;
            count <= 3'd0;
        end else if (flush) begin
            wptr  <= 2'd0;
            rptr  <= 2'd0;
            count <= 3'd0;
        end else begin
            if (do_push) begin
                wptr <= wptr + 2'd1;
            end
            if (do_pop) begin
                rptr <= rptr + 2'd1;
            end
            if (do_push && !do_pop) begin
                count <= count + 3'd1;
            end else if (do_pop && !do_push) begin
                count <= count - 3'd1;
            end
        end
    end

    // Storage.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            mem0 <= 32'd0;
            mem1 <= 32'd0;
            mem2 <= 32'd0;
            mem3 <= 32'd0;
        end else if (do_push && !flush) begin
            case (wptr)
                2'd0:    mem0 <= din;
                2'd1:    mem1 <= din;
                2'd2:    mem2 <= din;
                default: mem3 <= din;
            endcase
        end
    end

    // Oldest entry.
    always @(*) begin
        case (rptr)
            2'd0:    head_mux = mem0;
            2'd1:    head_mux = mem1;
            2'd2:    head_mux = mem2;
            default: head_mux = mem3;
        endcase
    end

    assign head = head_mux;

endmodule


//------------------------------------------------------------------------------
// Frame engine.
//
// A frame starts when the synchronized CS falls while the block is enabled and
// ends when the synchronized CS is seen high again. At frame start the frame
// configuration (clock mode, word size, bit order, underrun source) and the
// transmit-arm bit are captured and stay fixed for the whole frame.
//
// SCK edges are numbered inside a frame, starting at 0. Edge 0 is the first
// edge on which SCK leaves its idle level (CPOL); an edge back to the idle
// level that arrives before it is ignored. Because edges alternate, even
// edges are the ones that leave the idle level (leading) and odd edges the
// ones that return to it (trailing).
//   CPHA = 0 : even edges sample MOSI, odd edges advance MISO
//   CPHA = 1 : even edges advance MISO, odd edges sample MOSI
//
// Receive: every sample edge shifts in MOSI. After N sample edges the word is
// handed to the RX FIFO, unless reception is disabled or the overflow flag is
// still pending.
//
// Transmit (armed frames only): the output word is loaded at frame start when
// CPHA = 0, and on every drive edge that arrives while no bit of the current
// word has been sampled yet. Loading only looks at the TX FIFO. The FIFO
// entry is removed (or the underrun is reported) on the first sample edge of
// the word. While the underrun flag is pending, loads ignore the TX FIFO.
//------------------------------------------------------------------------------
module gen_spi_tgt_frame (
    input  wire        clk,
    input  wire        rst_n,

    // Synchronized pins.
    input  wire        cs_s,
    input  wire        cs_d,
    input  wire        sck_s,
    input  wire        sck_d,
    input  wire        mosi_s,

    // Control and configuration registers.
    input  wire        en,
    input  wire        txarm,
    input  wire        rxdis,
    input  wire        cfg_cpha,
    input  wire        cfg_cpol,
    input  wire [1:0]  cfg_wsize,
    input  wire        cfg_lsbf,
    input  wire        cfg_udrrep,
    input  wire [31:0] udrpat,

    // Pending error flags that hold the data paths.
    input  wire        ovf_lock,
    input  wire        udr_lock,

    // TX FIFO.
    input  wire [31:0] tx_head,
    input  wire        tx_empty,
    output wire        tx_pop,

    // RX FIFO.
    input  wire        rx_full,
    output wire        rx_push,
    output wire [31:0] rx_word,

    // Events (one clock each).
    output wire        frame_start,
    output wire        frame_end,
    output wire        ev_ovf,
    output wire        ev_udr,
    output wire        ev_abort,

    // Status.
    output wire        busy,
    output wire        armed,
    output wire        act_cpha,
    output wire        act_cpol,
    output wire [1:0]  act_wsize,
    output wire        act_lsbf,
    output wire        act_udrrep,
    output wire [5:0]  bitcnt,
    output wire [7:0]  wcnt,
    output wire [5:0]  abits,

    // Serial output.
    output wire        miso_o,
    output wire        miso_oe
);

    //--------------------------------------------------------------------------
    // State.
    //--------------------------------------------------------------------------
    reg        busy_r;        // a frame is in progress
    reg        armed_r;       // TXARM captured at frame start
    reg        cpha_r;        // CFG captured at frame start
    reg        cpol_r;
    reg [1:0]  wsize_r;
    reg        lsbf_r;
    reg        udrrep_r;
    reg        started_r;     // edge 0 of this frame has been seen
    reg [5:0]  bitcnt_r;      // bits sampled so far in the current word
    reg [7:0]  wcnt_r;        // words completed in the current/last frame
    reg [5:0]  abits_r;       // bitcnt captured at the last frame end
    reg [31:0] rx_sh;         // receive shift register
    reg [31:0] tx_sh;         // transmit shift register
    reg [31:0] tx_word;       // word loaded into tx_sh, right aligned
    reg        tx_from_fifo;  // tx_sh was loaded from the TX FIFO
    reg [31:0] last_tx;       // last FIFO word that was committed

    //--------------------------------------------------------------------------
    // Frame events.
    //--------------------------------------------------------------------------
    wire cs_fall;
    wire sck_edge;
    wire lead_edge;
    wire trail_edge;
    wire sample_edge;
    wire drive_edge;

    assign cs_fall     = cs_d & ~cs_s;
    assign frame_start = en & cs_fall;
    assign frame_end   = en & busy_r & cs_s;

    // SCK edges count only inside a frame, while CS is still low.
    assign sck_edge    = en & busy_r & ~cs_s & (sck_s ^ sck_d);

    // Leading (even) edge: SCK leaves the idle level. Trailing (odd) edge:
    // SCK returns to it; it counts only once edge 0 has been seen.
    assign lead_edge   = sck_edge & (sck_s != cpol_r);
    assign trail_edge  = sck_edge & (sck_s == cpol_r) & started_r;

    assign sample_edge = cpha_r ? trail_edge : lead_edge;
    assign drive_edge  = cpha_r ? lead_edge  : trail_edge;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            started_r <= 1'b0;
        end else if (frame_start) begin
            started_r <= 1'b0;
        end else if (lead_edge) begin
            started_r <= 1'b1;
        end
    end

    //--------------------------------------------------------------------------
    // Word geometry of the running frame.
    //--------------------------------------------------------------------------
    reg [5:0]  act_last;      // index of the last bit of a word
    reg [31:0] act_mask;      // mask of the valid data bits

    always @(*) begin
        case (wsize_r)
            2'd0: begin
                act_last = 6'd7;
                act_mask = 32'h0000_00FF;
            end
            2'd1: begin
                act_last = 6'd15;
                act_mask = 32'h0000_FFFF;
            end
            default: begin
                act_last = 6'd31;
                act_mask = 32'hFFFF_FFFF;
            end
        endcase
    end

    wire first_bit;
    wire word_done;

    assign first_bit = (bitcnt_r == 6'd0);
    assign word_done = sample_edge & (bitcnt_r == act_last);

    //--------------------------------------------------------------------------
    // Frame state and captured configuration.
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            busy_r <= 1'b0;
        end else if (!en) begin
            busy_r <= 1'b0;
        end else if (frame_start) begin
            busy_r <= 1'b1;
        end else if (frame_end) begin
            busy_r <= 1'b0;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            armed_r  <= 1'b0;
            cpha_r   <= 1'b0;
            cpol_r   <= 1'b0;
            wsize_r  <= 2'd0;
            lsbf_r   <= 1'b0;
            udrrep_r <= 1'b0;
        end else if (frame_start) begin
            armed_r  <= txarm;
            cpha_r   <= cfg_cpha;
            cpol_r   <= cfg_cpol;
            wsize_r  <= cfg_wsize;
            lsbf_r   <= cfg_lsbf;
            udrrep_r <= cfg_udrrep;
        end
    end

    //--------------------------------------------------------------------------
    // Bit and word counters.
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            bitcnt_r <= 6'd0;
        end else if (!en) begin
            bitcnt_r <= 6'd0;
        end else if (frame_start || frame_end) begin
            bitcnt_r <= 6'd0;
        end else if (sample_edge) begin
            if (word_done) begin
                bitcnt_r <= 6'd0;
            end else begin
                bitcnt_r <= bitcnt_r + 6'd1;
            end
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wcnt_r <= 8'd0;
        end else if (frame_start) begin
            wcnt_r <= 8'd0;
        end else if (word_done) begin
            wcnt_r <= wcnt_r + 8'd1;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            abits_r <= 6'd0;
        end else if (frame_end) begin
            abits_r <= bitcnt_r;
        end
    end

    assign ev_abort = frame_end & (bitcnt_r != 6'd0);

    //--------------------------------------------------------------------------
    // Receive path.
    //
    // MSB first: bits enter at bit 0 and move up, the word is the low N bits.
    // LSB first: bits enter at bit 31 and move down, the word is the top N
    // bits moved down to bit 0.
    //--------------------------------------------------------------------------
    wire [31:0] rx_next;
    reg  [31:0] rx_aligned;

    assign rx_next = lsbf_r ? {mosi_s, rx_sh[31:1]} : {rx_sh[30:0], mosi_s};

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rx_sh <= 32'd0;
        end else if (sample_edge) begin
            rx_sh <= rx_next;
        end
    end

    always @(*) begin
        if (lsbf_r) begin
            case (wsize_r)
                2'd0:    rx_aligned = {24'd0, rx_next[31:24]};
                2'd1:    rx_aligned = {16'd0, rx_next[31:16]};
                default: rx_aligned = rx_next;
            endcase
        end else begin
            rx_aligned = rx_next & act_mask;
        end
    end

    // A completed word is stored only if reception is enabled, the overflow
    // flag is not pending and the FIFO has room (the FIFO itself refuses a
    // push when full). A word that is dropped for either of the last two
    // reasons raises the overflow event.
    assign rx_push = word_done & ~rxdis & ~ovf_lock;
    assign rx_word = rx_aligned;
    assign ev_ovf  = word_done & ~rxdis & (rx_full | ovf_lock);

    //--------------------------------------------------------------------------
    // Transmit path.
    //
    // A load at frame start uses the configuration that is being captured on
    // that same edge; a load on a drive edge uses the captured configuration.
    //--------------------------------------------------------------------------
    wire        ld_start;
    wire        ld_edge;
    wire        tx_load;
    wire        tx_shift;
    wire        tx_commit;
    wire [1:0]  ld_wsize;
    wire        ld_lsbf;
    wire        ld_udrrep;
    wire        ld_fifo;
    wire [31:0] ld_src;
    reg  [31:0] ld_mask;
    wire [31:0] ld_word;
    reg  [31:0] ld_sh;

    // With CPHA = 0 the first bit must be on MISO before edge 0, so the
    // first word is loaded at frame start. With CPHA = 1 it is loaded by
    // edge 0 itself.
    assign ld_start  = frame_start & txarm & ~cfg_cpha;
    assign ld_edge   = drive_edge & armed_r & first_bit;
    assign tx_load   = ld_start | ld_edge;
    assign tx_shift  = drive_edge & armed_r & ~first_bit;
    assign tx_commit = sample_edge & armed_r & first_bit;

    assign ld_wsize  = frame_start ? cfg_wsize  : wsize_r;
    assign ld_lsbf   = frame_start ? cfg_lsbf   : lsbf_r;
    assign ld_udrrep = frame_start ? cfg_udrrep : udrrep_r;

    // Word source: the TX FIFO head, or the underrun word when the FIFO is
    // empty or the underrun flag is still pending.
    assign ld_fifo = ~tx_empty & ~udr_lock;
    assign ld_src  = ld_fifo ? tx_head : (ld_udrrep ? last_tx : udrpat);

    always @(*) begin
        case (ld_wsize)
            2'd0:    ld_mask = 32'h0000_00FF;
            2'd1:    ld_mask = 32'h0000_FFFF;
            default: ld_mask = 32'hFFFF_FFFF;
        endcase
    end

    assign ld_word = ld_src & ld_mask;

    // MSB first shifts left out of bit 31, LSB first shifts right out of bit 0.
    always @(*) begin
        if (ld_lsbf) begin
            ld_sh = ld_word;
        end else begin
            case (ld_wsize)
                2'd0:    ld_sh = {ld_word[7:0], 24'd0};
                2'd1:    ld_sh = {ld_word[15:0], 16'd0};
                default: ld_sh = ld_word;
            endcase
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tx_sh        <= 32'd0;
            tx_word      <= 32'd0;
            tx_from_fifo <= 1'b0;
        end else if (tx_load) begin
            tx_sh        <= ld_sh;
            tx_word      <= ld_word;
            tx_from_fifo <= ld_fifo;
        end else if (frame_start) begin
            // No word yet: MISO shows 0 until the first load.
            tx_sh        <= 32'd0;
        end else if (tx_shift) begin
            if (lsbf_r) begin
                tx_sh <= {1'b0, tx_sh[31:1]};
            end else begin
                tx_sh <= {tx_sh[30:0], 1'b0};
            end
        end
    end

    // Commit: the first sample edge of a word consumes the FIFO entry the
    // word was loaded from, or reports the underrun.
    assign tx_pop = tx_commit & tx_from_fifo;
    assign ev_udr = tx_commit & ~tx_from_fifo;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            last_tx <= 32'd0;
        end else if (tx_commit && tx_from_fifo) begin
            last_tx <= tx_word;
        end
    end

    //--------------------------------------------------------------------------
    // Serial output. MISO is driven only during armed frames.
    //--------------------------------------------------------------------------
    wire tx_bit;

    assign tx_bit  = lsbf_r ? tx_sh[0] : tx_sh[31];
    assign miso_oe = busy_r & armed_r;
    assign miso_o  = miso_oe & tx_bit;

    //--------------------------------------------------------------------------
    // Status outputs.
    //--------------------------------------------------------------------------
    assign busy       = busy_r;
    assign armed      = armed_r;
    assign act_cpha   = cpha_r;
    assign act_cpol   = cpol_r;
    assign act_wsize  = wsize_r;
    assign act_lsbf   = lsbf_r;
    assign act_udrrep = udrrep_r;
    assign bitcnt     = bitcnt_r;
    assign wcnt       = wcnt_r;
    assign abits      = abits_r;

endmodule


//------------------------------------------------------------------------------
// CS-inactive timeout timer.
//
// The timer is started by a frame end (if enabled) and stopped by a frame
// start. While it runs, an 8-bit prescaler counts down from PSC; each time it
// is found at 0 (a tick) it reloads from the current PSC and the 16-bit
// timeout counter moves: a tick that finds the timeout counter at 0 fires the
// timeout and stops the timer, any other tick decrements it. The timeout
// counter is loaded from TMOVAL only when the timer is started.
//
// With TMORX set the timer only counts in clocks where the RX FIFO holds
// data; in the other clocks both counters keep their values.
//------------------------------------------------------------------------------
module gen_spi_tgt_idle (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        en,
    input  wire        tmoen,
    input  wire        tmorx,
    input  wire        rx_empty,
    input  wire        frame_start,
    input  wire        frame_end,
    input  wire [7:0]  psc,
    input  wire [15:0] tmoval,
    output wire        run,
    output wire [7:0]  pcnt,
    output wire [15:0] cnt,
    output wire        fire
);

    reg        run_r;
    reg [7:0]  pcnt_r;
    reg [15:0] cnt_r;

    wire paused;
    wire counting;
    wire tick;

    assign paused   = tmorx & rx_empty;
    assign counting = run_r & ~paused;
    assign tick     = counting & (pcnt_r == 8'd0);
    assign fire     = en & tmoen & ~frame_start & tick & (cnt_r == 16'd0);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            run_r  <= 1'b0;
            pcnt_r <= 8'd0;
            cnt_r  <= 16'd0;
        end else if (!en || !tmoen) begin
            // Disabled: stop, keep the counters.
            run_r  <= 1'b0;
        end else if (frame_start) begin
            // A new frame wins over a tick in the same clock.
            run_r  <= 1'b0;
        end else if (frame_end) begin
            run_r  <= 1'b1;
            pcnt_r <= psc;
            cnt_r  <= tmoval;
        end else if (counting) begin
            if (pcnt_r == 8'd0) begin
                pcnt_r <= psc;
                if (cnt_r == 16'd0) begin
                    run_r <= 1'b0;
                end else begin
                    cnt_r <= cnt_r - 16'd1;
                end
            end else begin
                pcnt_r <= pcnt_r - 8'd1;
            end
        end
    end

    assign run  = run_r;
    assign pcnt = pcnt_r;
    assign cnt  = cnt_r;

endmodule


//------------------------------------------------------------------------------
// Interrupt block.
//
// RIS[1:0] are live levels, RIS[7:2] are sticky event flags. A sticky flag is
// set by its event and cleared by writing 1 to it; when both happen on the
// same edge the flag ends up set. IRQ is a flop that follows OR(RIS & IE) one
// clock later. RIS[2] (overflow) and RIS[3] (underrun) also hold the receive
// and transmit data paths while they are set.
//------------------------------------------------------------------------------
module gen_spi_tgt_irq (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       lvl_txlow,
    input  wire       lvl_rxrdy,
    input  wire       ev_ovf,
    input  wire       ev_udr,
    input  wire       ev_abort,
    input  wire       ev_tmo,
    input  wire       ev_fend,
    input  wire       ev_fstart,
    input  wire       clr_wr,
    input  wire [5:0] clr_bits,
    input  wire [7:0] ie,
    output wire [7:0] ris,
    output wire [7:0] mis,
    output wire       irq
);

    reg [5:0] sticky;
    reg       irq_r;

    wire [5:0] set_bits;
    wire [5:0] clr_mask;

    assign set_bits = {ev_fstart, ev_fend, ev_tmo, ev_abort, ev_udr, ev_ovf};
    assign clr_mask = clr_wr ? clr_bits : 6'd0;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sticky <= 6'd0;
        end else begin
            sticky <= (sticky & ~clr_mask) | set_bits;
        end
    end

    assign ris = {sticky, lvl_rxrdy, lvl_txlow};
    assign mis = ris & ie;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            irq_r <= 1'b0;
        end else begin
            irq_r <= |mis;
        end
    end

    assign irq = irq_r;

endmodule


//------------------------------------------------------------------------------
// Top level.
//------------------------------------------------------------------------------
module gen_spi_tgt (
    input  wire        PCLK,
    input  wire        PRESETn,

    // APB3 slave.
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    input  wire [31:0] PADDR,
    input  wire [31:0] PWDATA,
    output wire [31:0] PRDATA,
    output wire        PREADY,

    // Interrupt.
    output wire        IRQ,

    // SPI pins.
    input  wire        sck_i,
    input  wire        cs_n_i,
    input  wire        mosi_i,
    output wire        miso_o,
    output wire        miso_oe
);

    //--------------------------------------------------------------------------
    // Register indices (PADDR[11:2]).
    //--------------------------------------------------------------------------
    localparam [9:0] IDX_CTRL    = 10'h000;
    localparam [9:0] IDX_CFG     = 10'h001;
    localparam [9:0] IDX_STATUS  = 10'h002;
    localparam [9:0] IDX_TXDATA  = 10'h003;
    localparam [9:0] IDX_RXDATA  = 10'h004;
    localparam [9:0] IDX_UDRPAT  = 10'h005;
    localparam [9:0] IDX_FIFOCTL = 10'h006;
    localparam [9:0] IDX_TMOCFG  = 10'h007;
    localparam [9:0] IDX_TMOCNT  = 10'h008;
    localparam [9:0] IDX_FSTAT   = 10'h009;
    localparam [9:0] IDX_IE      = 10'h00A;
    localparam [9:0] IDX_RIS     = 10'h00B;
    localparam [9:0] IDX_MIS     = 10'h00C;

    //--------------------------------------------------------------------------
    // APB decode. Every transfer completes in its access cycle.
    //--------------------------------------------------------------------------
    wire       apb_wr;
    wire       apb_rd;
    wire [9:0] reg_idx;

    assign apb_wr  = PSEL & PENABLE & PWRITE;
    assign apb_rd  = PSEL & PENABLE & ~PWRITE;
    assign reg_idx = PADDR[11:2];
    assign PREADY  = 1'b1;

    wire wr_ctrl;
    wire wr_cfg;
    wire wr_txdata;
    wire wr_udrpat;
    wire wr_fifoctl;
    wire wr_tmocfg;
    wire wr_ie;
    wire wr_ris;
    wire rd_rxdata;

    assign wr_ctrl    = apb_wr & (reg_idx == IDX_CTRL);
    assign wr_cfg     = apb_wr & (reg_idx == IDX_CFG);
    assign wr_txdata  = apb_wr & (reg_idx == IDX_TXDATA);
    assign wr_udrpat  = apb_wr & (reg_idx == IDX_UDRPAT);
    assign wr_fifoctl = apb_wr & (reg_idx == IDX_FIFOCTL);
    assign wr_tmocfg  = apb_wr & (reg_idx == IDX_TMOCFG);
    assign wr_ie      = apb_wr & (reg_idx == IDX_IE);
    assign wr_ris     = apb_wr & (reg_idx == IDX_RIS);
    assign rd_rxdata  = apb_rd & (reg_idx == IDX_RXDATA);

    // Address bits outside [11:2] are not decoded.
    wire unused_addr;
    assign unused_addr = &{1'b0, PADDR[31:12], PADDR[1:0]};

    //--------------------------------------------------------------------------
    // Internal connections.
    //--------------------------------------------------------------------------
    wire        sck_s;
    wire        sck_d;
    wire        cs_s;
    wire        cs_d;
    wire        mosi_s;

    wire [31:0] tx_head;
    wire [2:0]  tx_level;
    wire        tx_empty;
    wire        tx_full;
    wire        tx_pop;
    wire        tx_flush;

    wire [31:0] rx_head;
    wire [2:0]  rx_level;
    wire        rx_empty;
    wire        rx_full;
    wire        rx_push;
    wire [31:0] rx_word;
    wire        rx_flush;

    wire        frame_start;
    wire        frame_end;
    wire        ev_ovf;
    wire        ev_udr;
    wire        ev_abort;
    wire        ev_tmo;

    wire        busy;
    wire        armed;
    wire        act_cpha;
    wire        act_cpol;
    wire [1:0]  act_wsize;
    wire        act_lsbf;
    wire        act_udrrep;
    wire [5:0]  bitcnt;
    wire [7:0]  wcnt;
    wire [5:0]  abits;

    wire        tmo_run;
    wire [7:0]  tmo_pcnt;
    wire [15:0] tmo_cnt;

    wire [7:0]  ris;
    wire [7:0]  mis;

    //--------------------------------------------------------------------------
    // CTRL (0x00).
    //   [0] EN  [1] TXARM  [2] ONESHOT  [3] RXDIS  [4] TMOEN  [5] TMORX
    //
    // With ONESHOT set, hardware clears TXARM on the frame start that captures
    // it. A write to CTRL on that same edge wins.
    //--------------------------------------------------------------------------
    reg r_en;
    reg r_txarm;
    reg r_oneshot;
    reg r_rxdis;
    reg r_tmoen;
    reg r_tmorx;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            r_en      <= 1'b0;
            r_txarm   <= 1'b0;
            r_oneshot <= 1'b0;
            r_rxdis   <= 1'b0;
            r_tmoen   <= 1'b0;
            r_tmorx   <= 1'b0;
        end else if (wr_ctrl) begin
            r_en      <= PWDATA[0];
            r_txarm   <= PWDATA[1];
            r_oneshot <= PWDATA[2];
            r_rxdis   <= PWDATA[3];
            r_tmoen   <= PWDATA[4];
            r_tmorx   <= PWDATA[5];
        end else if (frame_start && r_oneshot) begin
            r_txarm   <= 1'b0;
        end
    end

    //--------------------------------------------------------------------------
    // CFG (0x04).
    //   [0] CPHA  [1] CPOL  [3:2] WSIZE  [4] LSBF  [5] UDRREP
    //--------------------------------------------------------------------------
    reg       r_cpha;
    reg       r_cpol;
    reg [1:0] r_wsize;
    reg       r_lsbf;
    reg       r_udrrep;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            r_cpha   <= 1'b0;
            r_cpol   <= 1'b0;
            r_wsize  <= 2'd0;
            r_lsbf   <= 1'b0;
            r_udrrep <= 1'b0;
        end else if (wr_cfg) begin
            r_cpha   <= PWDATA[0];
            r_cpol   <= PWDATA[1];
            r_wsize  <= PWDATA[3:2];
            r_lsbf   <= PWDATA[4];
            r_udrrep <= PWDATA[5];
        end
    end

    //--------------------------------------------------------------------------
    // UDRPAT (0x14): underrun pattern. Resets to all ones.
    //--------------------------------------------------------------------------
    reg [31:0] r_udrpat;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            r_udrpat <= 32'hFFFF_FFFF;
        end else if (wr_udrpat) begin
            r_udrpat <= PWDATA;
        end
    end

    //--------------------------------------------------------------------------
    // FIFOCTL (0x18).
    //   [2:0] TXTH  [6:4] RXTH  [8] TXFLUSH (write 1)  [9] RXFLUSH (write 1)
    // The flush bits are not stored: they act on the write edge itself.
    //--------------------------------------------------------------------------
    reg [2:0] r_txth;
    reg [2:0] r_rxth;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            r_txth <= 3'd0;
            r_rxth <= 3'd0;
        end else if (wr_fifoctl) begin
            r_txth <= PWDATA[2:0];
            r_rxth <= PWDATA[6:4];
        end
    end

    assign tx_flush = wr_fifoctl & PWDATA[8];
    assign rx_flush = wr_fifoctl & PWDATA[9];

    //--------------------------------------------------------------------------
    // TMOCFG (0x1C).
    //   [15:0] TMOVAL  [23:16] PSC
    //--------------------------------------------------------------------------
    reg [15:0] r_tmoval;
    reg [7:0]  r_psc;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            r_tmoval <= 16'd0;
            r_psc    <= 8'd0;
        end else if (wr_tmocfg) begin
            r_tmoval <= PWDATA[15:0];
            r_psc    <= PWDATA[23:16];
        end
    end

    //--------------------------------------------------------------------------
    // IE (0x28): interrupt enables.
    //--------------------------------------------------------------------------
    reg [7:0] r_ie;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            r_ie <= 8'd0;
        end else if (wr_ie) begin
            r_ie <= PWDATA[7:0];
        end
    end

    //--------------------------------------------------------------------------
    // Pin synchronizers.
    //--------------------------------------------------------------------------
    gen_spi_tgt_pins u_pins (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .sck_i  (sck_i),
        .cs_n_i (cs_n_i),
        .mosi_i (mosi_i),
        .sck_s  (sck_s),
        .sck_d  (sck_d),
        .cs_s   (cs_s),
        .cs_d   (cs_d),
        .mosi_s (mosi_s)
    );

    //--------------------------------------------------------------------------
    // FIFOs.
    //--------------------------------------------------------------------------
    gen_spi_tgt_fifo u_tx_fifo (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .flush (tx_flush),
        .push  (wr_txdata),
        .din   (PWDATA),
        .pop   (tx_pop),
        .head  (tx_head),
        .level (tx_level),
        .empty (tx_empty),
        .full  (tx_full)
    );

    gen_spi_tgt_fifo u_rx_fifo (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .flush (rx_flush),
        .push  (rx_push),
        .din   (rx_word),
        .pop   (rd_rxdata),
        .head  (rx_head),
        .level (rx_level),
        .empty (rx_empty),
        .full  (rx_full)
    );

    //--------------------------------------------------------------------------
    // Frame engine.
    //--------------------------------------------------------------------------
    gen_spi_tgt_frame u_frame (
        .clk         (PCLK),
        .rst_n       (PRESETn),
        .cs_s        (cs_s),
        .cs_d        (cs_d),
        .sck_s       (sck_s),
        .sck_d       (sck_d),
        .mosi_s      (mosi_s),
        .en          (r_en),
        .txarm       (r_txarm),
        .rxdis       (r_rxdis),
        .cfg_cpha    (r_cpha),
        .cfg_cpol    (r_cpol),
        .cfg_wsize   (r_wsize),
        .cfg_lsbf    (r_lsbf),
        .cfg_udrrep  (r_udrrep),
        .udrpat      (r_udrpat),
        .ovf_lock    (ris[2]),
        .udr_lock    (ris[3]),
        .tx_head     (tx_head),
        .tx_empty    (tx_empty),
        .tx_pop      (tx_pop),
        .rx_full     (rx_full),
        .rx_push     (rx_push),
        .rx_word     (rx_word),
        .frame_start (frame_start),
        .frame_end   (frame_end),
        .ev_ovf      (ev_ovf),
        .ev_udr      (ev_udr),
        .ev_abort    (ev_abort),
        .busy        (busy),
        .armed       (armed),
        .act_cpha    (act_cpha),
        .act_cpol    (act_cpol),
        .act_wsize   (act_wsize),
        .act_lsbf    (act_lsbf),
        .act_udrrep  (act_udrrep),
        .bitcnt      (bitcnt),
        .wcnt        (wcnt),
        .abits       (abits),
        .miso_o      (miso_o),
        .miso_oe     (miso_oe)
    );

    //--------------------------------------------------------------------------
    // CS-inactive timeout.
    //--------------------------------------------------------------------------
    gen_spi_tgt_idle u_idle (
        .clk         (PCLK),
        .rst_n       (PRESETn),
        .en          (r_en),
        .tmoen       (r_tmoen),
        .tmorx       (r_tmorx),
        .rx_empty    (rx_empty),
        .frame_start (frame_start),
        .frame_end   (frame_end),
        .psc         (r_psc),
        .tmoval      (r_tmoval),
        .run         (tmo_run),
        .pcnt        (tmo_pcnt),
        .cnt         (tmo_cnt),
        .fire        (ev_tmo)
    );

    //--------------------------------------------------------------------------
    // Interrupts.
    //   RIS[0] TXLOW  : TX level <= TXTH          (live)
    //   RIS[1] RXRDY  : RX level >  RXTH          (live)
    //   RIS[2] RXOVF  RIS[3] TXUDR  RIS[4] CSABT
    //   RIS[5] TMO    RIS[6] FEND   RIS[7] FSTART (sticky, write 1 to clear)
    //--------------------------------------------------------------------------
    wire lvl_txlow;
    wire lvl_rxrdy;

    assign lvl_txlow = (tx_level <= r_txth);
    assign lvl_rxrdy = (rx_level > r_rxth);

    gen_spi_tgt_irq u_irq (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .lvl_txlow (lvl_txlow),
        .lvl_rxrdy (lvl_rxrdy),
        .ev_ovf    (ev_ovf),
        .ev_udr    (ev_udr),
        .ev_abort  (ev_abort),
        .ev_tmo    (ev_tmo),
        .ev_fend   (frame_end),
        .ev_fstart (frame_start),
        .clr_wr    (wr_ris),
        .clr_bits  (PWDATA[7:2]),
        .ie        (r_ie),
        .ris       (ris),
        .mis       (mis),
        .irq       (IRQ)
    );

    //--------------------------------------------------------------------------
    // Read-only register images.
    //--------------------------------------------------------------------------
    wire [31:0] ctrl_rd;
    wire [31:0] cfg_rd;
    wire [31:0] status_rd;
    wire [31:0] rxdata_rd;
    wire [31:0] fifoctl_rd;
    wire [31:0] tmocfg_rd;
    wire [31:0] tmocnt_rd;
    wire [31:0] fstat_rd;

    assign ctrl_rd    = {26'd0, r_tmorx, r_tmoen, r_rxdis, r_oneshot, r_txarm,
                         r_en};

    assign cfg_rd     = {26'd0, r_udrrep, r_lsbf, r_wsize, r_cpol, r_cpha};

    // STATUS (0x08):
    //   [0] BUSY  [1] TMORUN  [2] CSS  [3] SCKS  [4] MOSIS
    //   [8] TXE   [9] TXF     [10] RXE [11] RXF
    //   [14:12] TXLVL  [18:16] RXLVL  [29:24] BITCNT
    assign status_rd  = {2'd0, bitcnt,
                         5'd0, rx_level,
                         1'b0, tx_level,
                         rx_full, rx_empty, tx_full, tx_empty,
                         3'd0, mosi_s, sck_s, cs_s, tmo_run, busy};

    // RXDATA reads 0 while the RX FIFO is empty.
    assign rxdata_rd  = rx_empty ? 32'd0 : rx_head;

    assign fifoctl_rd = {25'd0, r_rxth, 1'b0, r_txth};

    assign tmocfg_rd  = {8'd0, r_psc, r_tmoval};

    assign tmocnt_rd  = {8'd0, tmo_pcnt, tmo_cnt};

    // FSTAT (0x24):
    //   [7:0] WCNT  [13:8] ABITS  [16] ARMED  [17] ACPHA  [18] ACPOL
    //   [20:19] AWSIZE  [21] ALSBF  [22] AUDRREP
    assign fstat_rd   = {9'd0, act_udrrep, act_lsbf, act_wsize, act_cpol,
                         act_cpha, armed, 2'd0, abits, wcnt};

    //--------------------------------------------------------------------------
    // Read mux. PRDATA is combinational and is driven only while the block is
    // selected for a read; otherwise it is 0.
    //--------------------------------------------------------------------------
    reg [31:0] rdata;

    always @(*) begin
        case (reg_idx)
            IDX_CTRL:    rdata = ctrl_rd;
            IDX_CFG:     rdata = cfg_rd;
            IDX_STATUS:  rdata = status_rd;
            IDX_TXDATA:  rdata = 32'd0;
            IDX_RXDATA:  rdata = rxdata_rd;
            IDX_UDRPAT:  rdata = r_udrpat;
            IDX_FIFOCTL: rdata = fifoctl_rd;
            IDX_TMOCFG:  rdata = tmocfg_rd;
            IDX_TMOCNT:  rdata = tmocnt_rd;
            IDX_FSTAT:   rdata = fstat_rd;
            IDX_IE:      rdata = {24'd0, r_ie};
            IDX_RIS:     rdata = {24'd0, ris};
            IDX_MIS:     rdata = {24'd0, mis};
            default:     rdata = 32'd0;
        endcase
    end

    assign PRDATA = (PSEL & ~PWRITE) ? rdata : 32'd0;

endmodule
