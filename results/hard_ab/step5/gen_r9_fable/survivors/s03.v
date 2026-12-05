//============================================================================
// gen_r9_fable.v
//
// SPI target (slave) controller with an APB3 register interface.
//
//   gen_spi_tgt    top level: APB register file, event flags, interrupt
//   gen_spi_pins   pin front end: three synchronizers and the edge detectors
//   gen_spi_sync   two-stage synchronizer for one input pin
//   gen_spi_fifo   four-entry FIFO with flush (used for TX and for RX)
//   gen_spi_shift  transaction engine: bit counters, shift paths, MISO
//   gen_spi_tmo    CS-inactive timeout: prescaler and down counter
//
// Everything is clocked by PCLK.  The SPI pins are treated as slow
// asynchronous inputs: they are synchronized, and the transaction engine
// works on one-cycle event pulses derived from the synchronized levels.
//
// Timing convention used in the comments of this file:
//   "before the edge" = the value a register holds going into a PCLK rising
//                       edge (what combinational logic sees in that cycle)
//   "event"           = a one-cycle pulse that is high in the cycle before
//                       the PCLK edge on which the block acts on it
//============================================================================


//============================================================================
// gen_spi_sync
//
// Two flip-flops in series.  Both reset to RST_LEVEL so that a pin that
// rests at its inactive level produces no event when reset is released.
//
//   pin value present at edge n   -> stage1 after edge n
//                                 -> stage2 (output q) after edge n + 1
//============================================================================
module gen_spi_sync #(
    parameter RST_LEVEL = 1'b0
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
            stage1 <= RST_LEVEL;
            stage2 <= RST_LEVEL;
        end else begin
            stage1 <= d;
            stage2 <= stage1;
        end
    end

    assign q = stage2;

endmodule


//============================================================================
// gen_spi_pins
//
// Synchronizes sck_i, cs_n_i and mosi_i and turns level changes of SCK and
// CS into event pulses.
//
// For a pin that is first sampled at its new level on edge S:
//   - the synchronizer output shows the new level after edge S + 1
//   - the event pulse is high during the cycle that ends with edge S + 2
//   - the "previous level" register (sck_q / cs_n_q) shows the new level
//     after edge S + 2
//
// mosi_s is the synchronizer output of MOSI.  In the cycle in which an SCK
// event pulse is high, mosi_s is the MOSI pin value that was sampled on the
// same edge S that first sampled the new SCK level.
//============================================================================
module gen_spi_pins (
    input  wire clk,
    input  wire rst_n,

    // raw pins
    input  wire sck_i,
    input  wire cs_n_i,
    input  wire mosi_i,

    // event pulses
    output wire sck_rise,
    output wire sck_fall,
    output wire cs_fall,
    output wire cs_rise,

    // synchronized data
    output wire mosi_s,

    // levels after the event edge (for the status register)
    output wire sel_lvl,
    output wire sck_lvl
);

    wire sck_s;
    wire cs_n_s;

    // SCK rests low in reset
    gen_spi_sync #(
        .RST_LEVEL (1'b0)
    ) u_sync_sck (
        .clk   (clk),
        .rst_n (rst_n),
        .d     (sck_i),
        .q     (sck_s)
    );

    // chip select rests inactive (high) in reset
    gen_spi_sync #(
        .RST_LEVEL (1'b1)
    ) u_sync_cs (
        .clk   (clk),
        .rst_n (rst_n),
        .d     (cs_n_i),
        .q     (cs_n_s)
    );

    // MOSI rests low in reset
    gen_spi_sync #(
        .RST_LEVEL (1'b0)
    ) u_sync_mosi (
        .clk   (clk),
        .rst_n (rst_n),
        .d     (mosi_i),
        .q     (mosi_s)
    );

    // previous synchronized levels
    reg sck_q;
    reg cs_n_q;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sck_q  <= 1'b0;
            cs_n_q <= 1'b1;
        end else begin
            sck_q  <= sck_s;
            cs_n_q <= cs_n_s;
        end
    end

    // one-cycle event pulses
    assign sck_rise = sck_s  & ~sck_q;
    assign sck_fall = ~sck_s & sck_q;
    assign cs_fall  = ~cs_n_s & cs_n_q;
    assign cs_rise  = cs_n_s  & ~cs_n_q;

    // levels as seen by software
    assign sel_lvl = ~cs_n_q;
    assign sck_lvl = sck_q;

endmodule


//============================================================================
// gen_spi_fifo
//
// Four entries of 32 bits.
//
//   push  : request to store wdata.  Accepted only when the FIFO is not
//           full before the edge.
//   pop   : request to drop the oldest entry.  Taken only when the FIFO is
//           not empty before the edge.
//   flush : empties the FIFO on this edge.  It wins over a push and a pop
//           on the same edge (the pointers and the level go to zero).
//
// Full and empty are judged on the level before the edge, so a push into a
// full FIFO is refused even when a pop frees an entry on the same edge, and
// a pop from an empty FIFO is refused even when a push fills it on the same
// edge.
//
// rdata is the oldest entry, or zero when the FIFO is empty.
//============================================================================
module gen_spi_fifo (
    input  wire        clk,
    input  wire        rst_n,

    input  wire        flush,

    input  wire        push,
    input  wire [31:0] wdata,

    input  wire        pop,
    output wire [31:0] rdata,

    output wire [2:0]  level,
    output wire        full,
    output wire        empty
);

    // storage
    reg [31:0] ent0;
    reg [31:0] ent1;
    reg [31:0] ent2;
    reg [31:0] ent3;

    // pointers and fill level
    reg [1:0]  wptr;
    reg [1:0]  rptr;
    reg [2:0]  cnt;

    assign full  = (cnt == 3'd4);
    assign empty = (cnt == 3'd0);
    assign level = cnt;

    wire do_push = push & ~full;
    wire do_pop  = pop  & ~empty;

    //------------------------------------------------------------------
    // storage write
    //------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ent0 <= 32'h0000_0000;
            ent1 <= 32'h0000_0000;
            ent2 <= 32'h0000_0000;
            ent3 <= 32'h0000_0000;
        end else if (do_push) begin
            case (wptr)
                2'd0:    ent0 <= wdata;
                2'd1:    ent1 <= wdata;
                2'd2:    ent2 <= wdata;
                default: ent3 <= wdata;
            endcase
        end
    end

    //------------------------------------------------------------------
    // pointers and level
    //------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wptr <= 2'd0;
            rptr <= 2'd0;
            cnt  <= 3'd0;
        end else if (flush) begin
            wptr <= 2'd0;
            rptr <= 2'd0;
            cnt  <= 3'd0;
        end else begin
            if (do_push) begin
                wptr <= wptr + 2'd1;
            end
            if (do_pop) begin
                rptr <= rptr + 2'd1;
            end
            if (do_push & ~do_pop) begin
                cnt <= cnt + 3'd1;
            end else if (do_pop & ~do_push) begin
                cnt <= cnt - 3'd1;
            end
        end
    end

    //------------------------------------------------------------------
    // read side: oldest entry
    //------------------------------------------------------------------
    reg [31:0] head;

    always @(*) begin
        case (rptr)
            2'd0:    head = ent0;
            2'd1:    head = ent1;
            2'd2:    head = ent2;
            default: head = ent3;
        endcase
    end

    assign rdata = empty ? 32'h0000_0000 : head;

endmodule


//============================================================================
// gen_spi_shift
//
// Transaction engine.
//
// A transaction starts on a CS falling event while the block is enabled and
// ends on the next CS rising event.  A CTRL write that clears EN (dis_now)
// wins over every pin event on the same edge and drops a running
// transaction without any flag.
//
// Priority on one edge:
//   1. dis_now
//   2. CS events (start_ev / end_ev)
//   3. SCK events (sample / drive)
//
// Receive side
//   Each sample event captures mosi_s.  rxbits counts the bits of the
//   current word.  When the last bit of a word is captured, or when the
//   transaction ends with rxbits != 0 (CS abort), the word is handed to the
//   RX FIFO through a one-cycle push stage (rx_push / rx_word): the FIFO
//   sees the push request on the edge after the event edge.
//
// Transmit side
//   txon is the TXARM bit as sampled at transaction start.  With txon = 1
//   the engine loads a word (TX FIFO head, or the fill pattern when the
//   FIFO is empty) and presents its bits on miso_o.
//     - clock modes 0 and 2: the first word is loaded at transaction start
//     - every drive event: load when txrem == 0, otherwise shift
//   txrem is the number of bits of the loaded word not yet presented.
//============================================================================
module gen_spi_shift (
    input  wire        clk,
    input  wire        rst_n,

    // configuration, values before the edge
    input  wire        en,
    input  wire        txarm,
    input  wire [1:0]  ckmode,
    input  wire [1:0]  wlen,
    input  wire        lsbf,

    // CTRL write with EN = 0 completes on this edge
    input  wire        dis_now,

    // pin events
    input  wire        sck_rise,
    input  wire        sck_fall,
    input  wire        cs_fall,
    input  wire        cs_rise,
    input  wire        mosi_s,

    // TX FIFO read side and fill pattern
    input  wire        tx_empty,
    input  wire [31:0] tx_head,
    input  wire [31:0] fill,
    output wire        tx_pop,
    output wire        udr_ev,

    // RX push stage
    output reg         rx_push,
    output reg  [31:0] rx_word,

    // status
    output reg         busy,
    output reg         txon,
    output reg  [4:0]  rxbits,
    output reg  [4:0]  txrem,

    // transaction events for the rest of the block
    output wire        start_ev,
    output wire        end_ev,
    output wire        abort_ev,

    // serial output
    output wire        miso_o,
    output wire        miso_oe
);

    //------------------------------------------------------------------
    // word length: index of the last bit of a word
    //   wlen 0 ->  8 bits
    //   wlen 1 -> 16 bits
    //   wlen 2 -> 32 bits   (wlen 3 is never stored by the register file)
    //------------------------------------------------------------------
    wire [4:0] last_bit = (wlen == 2'd0) ? 5'd7  :
                          (wlen == 2'd1) ? 5'd15 :
                                           5'd31;

    //------------------------------------------------------------------
    // clock mode decode
    //   mode 0: sample on rising,  drive on falling, first load at start
    //   mode 1: sample on falling, drive on rising,  first load on drive
    //   mode 2: sample on falling, drive on rising,  first load at start
    //   mode 3: sample on rising,  drive on falling, first load on drive
    //------------------------------------------------------------------
    wire smp_rising = ~(ckmode[1] ^ ckmode[0]);
    wire early_load = ~ckmode[0];

    wire smp_edge   = smp_rising ? sck_rise : sck_fall;
    wire drv_edge   = smp_rising ? sck_fall : sck_rise;

    //------------------------------------------------------------------
    // event qualification
    //------------------------------------------------------------------
    assign start_ev = cs_fall & en   & ~dis_now;
    assign end_ev   = cs_rise & busy & ~dis_now;

    // SCK events count only inside a transaction, and lose against a
    // disable write or a CS rising event on the same edge
    wire sck_live   = busy & ~dis_now & ~cs_rise;

    wire sample_ev  = sck_live & smp_edge;
    wire drive_ev   = sck_live & txon & drv_edge;

    // transaction end in the middle of a word
    assign abort_ev = end_ev & (rxbits != 5'd0);

    //------------------------------------------------------------------
    // transaction state
    //------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            busy <= 1'b0;
            txon <= 1'b0;
        end else if (dis_now) begin
            busy <= 1'b0;
        end else if (start_ev) begin
            busy <= 1'b1;
            txon <= txarm;
        end else if (end_ev) begin
            busy <= 1'b0;
        end
    end

    //------------------------------------------------------------------
    // receive path
    //
    // rx_sr is zero at every word start, so the bits not yet received
    // read as zero.
    //   MSB first: shift left, new bit enters at bit 0
    //   LSB first: new bit is placed at bit index rxbits
    //------------------------------------------------------------------
    reg  [31:0] rx_sr;

    wire [31:0] rx_shl  = {rx_sr[30:0], mosi_s};
    wire [31:0] rx_ins  = rx_sr | ({31'h0000_0000, mosi_s} << rxbits);
    wire [31:0] rx_next = lsbf ? rx_ins : rx_shl;

    wire        word_done = (rxbits == last_bit);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rxbits  <= 5'd0;
            rx_sr   <= 32'h0000_0000;
            rx_push <= 1'b0;
            rx_word <= 32'h0000_0000;
        end else begin
            // the push request lasts one cycle
            rx_push <= 1'b0;

            if (dis_now) begin
                // partial word is dropped
                rxbits <= 5'd0;
                rx_sr  <= 32'h0000_0000;
            end else if (end_ev) begin
                // CS abort: hand over the residual word
                if (abort_ev) begin
                    rx_push <= 1'b1;
                    rx_word <= rx_sr;
                end
                rxbits <= 5'd0;
                rx_sr  <= 32'h0000_0000;
            end else if (sample_ev) begin
                if (word_done) begin
                    rx_push <= 1'b1;
                    rx_word <= rx_next;
                    rxbits  <= 5'd0;
                    rx_sr   <= 32'h0000_0000;
                end else begin
                    rxbits <= rxbits + 5'd1;
                    rx_sr  <= rx_next;
                end
            end
        end
    end

    //------------------------------------------------------------------
    // transmit path
    //------------------------------------------------------------------
    wire first_load = start_ev & txarm & early_load;
    wire next_load  = drive_ev & (txrem == 5'd0);
    wire load_ev    = first_load | next_load;
    wire shift_ev   = drive_ev & (txrem != 5'd0);

    // the FIFO refuses the pop when it is empty; that case is an underrun
    assign tx_pop = load_ev;
    assign udr_ev = load_ev & tx_empty;

    // word to load: FIFO head, or the fill pattern on underrun
    wire [31:0] load_word = tx_empty ? fill : tx_head;

    // tx_word keeps the copy of the loaded word; the bit to present is
    // picked by index, so the copy itself never moves.
    //
    //   MSB first: bit index = number of bits still to present after it
    //   LSB first: bit index = number of bits already presented
    reg  [31:0] tx_word;
    reg         miso_r;

    wire [4:0]  txrem_dec = txrem - 5'd1;

    wire [4:0]  first_idx = lsbf ? 5'd0 : last_bit;
    wire [4:0]  next_idx  = lsbf ? (last_bit - txrem_dec) : txrem_dec;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            txrem   <= 5'd0;
            tx_word <= 32'h0000_0000;
            miso_r  <= 1'b0;
        end else if (dis_now | end_ev) begin
            txrem   <= 5'd0;
            miso_r  <= 1'b0;
        end else if (load_ev) begin
            txrem   <= last_bit;
            miso_r  <= load_word[first_idx];
            tx_word <= load_word;
        end else if (shift_ev) begin
            txrem   <= txrem_dec;
            miso_r  <= tx_word[next_idx];
        end
    end

    // miso_r is zero whenever no armed transaction is running
    assign miso_o  = miso_r;
    assign miso_oe = busy & txon;

endmodule


//============================================================================
// gen_spi_tmo
//
// CS-inactive timeout.
//
// The interval begins on begin_ev (one cycle after a transaction end) and is
// restarted by a write to the timeout configuration register while it is
// running.  It is TOCNT prescaler periods long; the prescaler period is
// selected by TOPRE:
//
//   TOPRE   0   1   2   3   4    5    6     7
//   period  1   2   4   8   16   64   256   1024   PCLK cycles
//
// TOCNT = 0 disables the timeout.
//
// Priority on one edge:
//   1. stop       (disable write or transaction start): run <= 0, no expiry
//   2. reload     (begin_ev, or configuration write while running)
//   3. count / expire
//============================================================================
module gen_spi_tmo (
    input  wire       clk,
    input  wire       rst_n,

    input  wire       stop,
    input  wire       begin_ev,
    input  wire       cfg_wr,

    // TOCNT as it will be after this edge, TOPRE as it is before this edge
    input  wire [7:0] cnt_load,
    input  wire [2:0] pre_sel,

    output reg        run,
    output wire       expire
);

    //------------------------------------------------------------------
    // prescaler terminal count: period - 1
    //------------------------------------------------------------------
    reg [9:0] ps_last;

    always @(*) begin
        case (pre_sel)
            3'd0:    ps_last = 10'd0;
            3'd1:    ps_last = 10'd1;
            3'd2:    ps_last = 10'd3;
            3'd3:    ps_last = 10'd7;
            3'd4:    ps_last = 10'd15;
            3'd5:    ps_last = 10'd63;
            3'd6:    ps_last = 10'd255;
            default: ps_last = 10'd1023;
        endcase
    end

    reg [9:0] ps;
    reg [7:0] cnt;

    wire reload = begin_ev | (cfg_wr & run);
    wire tick   = run & ~stop & ~reload & (ps == ps_last);

    assign expire = tick & (cnt == 8'd1);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            run <= 1'b0;
            ps  <= 10'd0;
            cnt <= 8'd0;
        end else if (stop) begin
            run <= 1'b0;
        end else if (reload) begin
            run <= (cnt_load != 8'd0);
            ps  <= 10'd0;
            cnt <= cnt_load;
        end else if (run) begin
            if (tick) begin
                ps  <= 10'd0;
                cnt <= cnt - 8'd1;
                if (expire) begin
                    run <= 1'b0;
                end
            end else begin
                ps <= ps + 10'd1;
            end
        end
    end

endmodule


//============================================================================
// gen_spi_tgt
//
// Top level.
//
// Register map (PADDR[7:2] selects the register):
//
//   0x00 CTRL     [0] EN  [1] TXARM  [3:2] CKMODE  [5:4] WLEN  [6] LSBF
//   0x04 STAT     [0] BUSY [1] TXON [2] SEL [3] SCKS [6:4] TXLVL
//                 [10:8] RXLVL [11] TORUN [20:16] RXBITS [28:24] TXREM
//   0x08 TXD      write: push TX FIFO
//   0x0C RXD      read: pop RX FIFO
//   0x10 FILL     underrun fill pattern
//   0x14 IDLECFG  [7:0] TOCNT  [10:8] TOPRE
//   0x18 FIFOC    [0] TXFLUSH [1] RXFLUSH [5:4] TXWM [9:8] RXWM
//   0x1C IFLG     [0] RXRDY [1] TXLOW [2] RXOVF [3] TXUDR [4] ABORT
//                 [5] TOUT [6] EOT [7] TXWERR [8] RXRERR
//   0x20 IEN      interrupt enables, same bit positions as IFLG
//   0x24 IPEND    IFLG AND IEN
//   0x28 ABTCAP   [4:0] ABITS  [11:8] ACNT
//============================================================================
module gen_spi_tgt (
    // APB3
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    /* verilator lint_off UNUSED */
    input  wire [31:0] PADDR,
    input  wire [31:0] PWDATA,
    /* verilator lint_on UNUSED */
    output wire [31:0] PRDATA,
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

    //------------------------------------------------------------------
    // register word indices
    //------------------------------------------------------------------
    localparam [5:0] A_CTRL    = 6'h00;
    localparam [5:0] A_STAT    = 6'h01;
    localparam [5:0] A_TXD     = 6'h02;
    localparam [5:0] A_RXD     = 6'h03;
    localparam [5:0] A_FILL    = 6'h04;
    localparam [5:0] A_IDLECFG = 6'h05;
    localparam [5:0] A_FIFOC   = 6'h06;
    localparam [5:0] A_IFLG    = 6'h07;
    localparam [5:0] A_IEN     = 6'h08;
    localparam [5:0] A_IPEND   = 6'h09;
    localparam [5:0] A_ABTCAP  = 6'h0A;

    //------------------------------------------------------------------
    // APB strobes
    //
    // PREADY is tied high, so a transfer completes on the first edge with
    // PSEL and PENABLE both high.
    //------------------------------------------------------------------
    assign PREADY = 1'b1;

    wire [5:0] idx    = PADDR[7:2];
    wire       acc    = PSEL & PENABLE;
    wire       wr_acc = acc & PWRITE;
    wire       rd_acc = acc & ~PWRITE;

    wire wr_ctrl    = wr_acc & (idx == A_CTRL);
    wire wr_txd     = wr_acc & (idx == A_TXD);
    wire wr_fill    = wr_acc & (idx == A_FILL);
    wire wr_idlecfg = wr_acc & (idx == A_IDLECFG);
    wire wr_fifoc   = wr_acc & (idx == A_FIFOC);
    wire wr_iflg    = wr_acc & (idx == A_IFLG);
    wire wr_ien     = wr_acc & (idx == A_IEN);
    wire rd_rxd     = rd_acc & (idx == A_RXD);

    //------------------------------------------------------------------
    // pin front end
    //------------------------------------------------------------------
    wire sck_rise;
    wire sck_fall;
    wire cs_fall;
    wire cs_rise;
    wire mosi_s;
    wire sel_lvl;
    wire sck_lvl;

    gen_spi_pins u_pins (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .sck_i    (sck_i),
        .cs_n_i   (cs_n_i),
        .mosi_i   (mosi_i),
        .sck_rise (sck_rise),
        .sck_fall (sck_fall),
        .cs_fall  (cs_fall),
        .cs_rise  (cs_rise),
        .mosi_s   (mosi_s),
        .sel_lvl  (sel_lvl),
        .sck_lvl  (sck_lvl)
    );

    //------------------------------------------------------------------
    // CTRL
    //
    // EN and TXARM are always written.  CKMODE, WLEN and LSBF are locked
    // while a transaction runs and on the edge a transaction starts.  A
    // write of WLEN = 3 leaves WLEN unchanged.
    //------------------------------------------------------------------
    reg        en;
    reg        txarm;
    reg [1:0]  ckmode;
    reg [1:0]  wlen;
    reg        lsbf;

    wire       busy;
    wire       txon;
    wire [4:0] rxbits;
    wire [4:0] txrem;
    wire       start_ev;
    wire       end_ev;
    wire       abort_ev;

    // a CTRL write that clears EN wins over the pins on the same edge
    wire dis_now  = wr_ctrl & ~PWDATA[0];

    wire cfg_lock = busy | start_ev;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            en     <= 1'b0;
            txarm  <= 1'b0;
            ckmode <= 2'd0;
            wlen   <= 2'd0;
            lsbf   <= 1'b0;
        end else if (wr_ctrl) begin
            en    <= PWDATA[0];
            txarm <= PWDATA[1];
            if (!cfg_lock) begin
                ckmode <= PWDATA[3:2];
                lsbf   <= PWDATA[6];
                if (PWDATA[5:4] != 2'd3) begin
                    wlen <= PWDATA[5:4];
                end
            end
        end
    end

    //------------------------------------------------------------------
    // FILL: underrun fill pattern
    //------------------------------------------------------------------
    reg [31:0] fill;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            fill <= 32'hFFFF_FFFF;
        end else if (wr_fill) begin
            fill <= PWDATA;
        end
    end

    //------------------------------------------------------------------
    // IDLECFG: timeout count and prescaler select
    //------------------------------------------------------------------
    reg [7:0] tocnt;
    reg [2:0] topre;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            tocnt <= 8'd0;
            topre <= 3'd0;
        end else if (wr_idlecfg) begin
            tocnt <= PWDATA[7:0];
            topre <= PWDATA[10:8];
        end
    end

    // the timeout counter always loads the value TOCNT has after the edge
    wire [7:0] tocnt_nxt = wr_idlecfg ? PWDATA[7:0] : tocnt;

    //------------------------------------------------------------------
    // FIFOC: watermarks (stored) and flush strobes (not stored)
    //------------------------------------------------------------------
    reg [1:0] txwm;
    reg [1:0] rxwm;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            txwm <= 2'd0;
            rxwm <= 2'd0;
        end else if (wr_fifoc) begin
            txwm <= PWDATA[5:4];
            rxwm <= PWDATA[10:8];
        end
    end

    wire tx_flush = wr_fifoc & PWDATA[0];
    wire rx_flush = wr_fifoc & PWDATA[1];

    //------------------------------------------------------------------
    // TX FIFO: pushed by TXD writes, popped by word loads
    //------------------------------------------------------------------
    wire [31:0] tx_head;
    wire [2:0]  tx_level;
    wire        tx_full;
    wire        tx_empty;
    wire        tx_pop;

    gen_spi_fifo u_txfifo (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .flush (tx_flush),
        .push  (wr_txd),
        .wdata (PWDATA),
        .pop   (tx_pop),
        .rdata (tx_head),
        .level (tx_level),
        .full  (tx_full),
        .empty (tx_empty)
    );

    //------------------------------------------------------------------
    // RX FIFO: pushed by the engine's push stage, popped by RXD reads
    //------------------------------------------------------------------
    wire        rx_push;
    wire [31:0] rx_word;
    wire [31:0] rx_head;
    wire [2:0]  rx_level;
    wire        rx_full;
    wire        rx_empty;

    gen_spi_fifo u_rxfifo (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .flush (rx_flush),
        .push  (rx_push),
        .wdata (rx_word),
        .pop   (rd_rxd),
        .rdata (rx_head),
        .level (rx_level),
        .full  (rx_full),
        .empty (rx_empty)
    );

    //------------------------------------------------------------------
    // transaction engine
    //------------------------------------------------------------------
    wire udr_ev;

    gen_spi_shift u_shift (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .en       (en),
        .txarm    (txarm),
        .ckmode   (ckmode),
        .wlen     (wlen),
        .lsbf     (lsbf),
        .dis_now  (dis_now),
        .sck_rise (sck_rise),
        .sck_fall (sck_fall),
        .cs_fall  (cs_fall),
        .cs_rise  (cs_rise),
        .mosi_s   (mosi_s),
        .tx_empty (tx_empty),
        .tx_head  (tx_head),
        .fill     (fill),
        .tx_pop   (tx_pop),
        .udr_ev   (udr_ev),
        .rx_push  (rx_push),
        .rx_word  (rx_word),
        .busy     (busy),
        .txon     (txon),
        .rxbits   (rxbits),
        .txrem    (txrem),
        .start_ev (start_ev),
        .end_ev   (end_ev),
        .abort_ev (abort_ev),
        .miso_o   (miso_o),
        .miso_oe  (miso_oe)
    );

    //------------------------------------------------------------------
    // CS-inactive timeout
    //
    // The interval begins one cycle after the transaction end, on the
    // same edge as the push request of a residual word.
    //------------------------------------------------------------------
    wire torun;
    wire tout_ev;

    reg  end_q;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            end_q <= 1'b0;
        end else begin
            end_q <= end_ev;
        end
    end

    gen_spi_tmo u_tmo (
        .clk      (PCLK),
        .rst_n    (PRESETn),
        .stop     (dis_now | start_ev),
        .begin_ev (end_q),
        .cfg_wr   (wr_idlecfg),
        .cnt_load (tocnt_nxt),
        .pre_sel  (topre),
        .run      (torun),
        .expire   (tout_ev)
    );

    //------------------------------------------------------------------
    // event flags (IFLG bits 8:2), write 1 to clear
    //
    // A hardware set on the same edge as a write-1-to-clear wins: the
    // flag is 1 after the edge.
    //------------------------------------------------------------------
    reg f_rxovf;
    reg f_txudr;
    reg f_abort;
    reg f_tout;
    reg f_eot;
    reg f_txwerr;
    reg f_rxrerr;

    wire set_rxovf  = rx_push & rx_full;
    wire set_txudr  = udr_ev;
    wire set_abort  = abort_ev;
    wire set_tout   = tout_ev;
    wire set_eot    = end_ev;
    wire set_txwerr = wr_txd & tx_full;
    wire set_rxrerr = rd_rxd & rx_empty;

    wire clr_rxovf  = wr_iflg & PWDATA[2];
    wire clr_txudr  = wr_iflg & PWDATA[3];
    wire clr_abort  = wr_iflg & PWDATA[4];
    wire clr_tout   = wr_iflg & PWDATA[5];
    wire clr_eot    = wr_iflg & PWDATA[6];
    wire clr_txwerr = wr_iflg & PWDATA[7];
    wire clr_rxrerr = wr_iflg & PWDATA[8];

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            f_rxovf  <= 1'b0;
            f_txudr  <= 1'b0;
            f_abort  <= 1'b0;
            f_tout   <= 1'b0;
            f_eot    <= 1'b0;
            f_txwerr <= 1'b0;
            f_rxrerr <= 1'b0;
        end else begin
            f_rxovf  <= set_rxovf  | (f_rxovf  & ~clr_rxovf);
            f_txudr  <= set_txudr  | (f_txudr  & ~clr_txudr);
            f_abort  <= set_abort  | (f_abort  & ~clr_abort);
            f_tout   <= set_tout   | (f_tout   & ~clr_tout);
            f_eot    <= set_eot    | (f_eot    & ~clr_eot);
            f_txwerr <= set_txwerr | (f_txwerr & ~clr_txwerr);
            f_rxrerr <= set_rxrerr | (f_rxrerr & ~clr_rxrerr);
        end
    end

    //------------------------------------------------------------------
    // level flags (IFLG bits 1:0): functions of the FIFO levels
    //------------------------------------------------------------------
    wire f_rxrdy = (rx_level > {1'b0, rxwm});
    wire f_txlow = (tx_level <= {1'b0, txwm});

    wire [8:0] iflg = {f_rxrerr, f_txwerr, f_eot, f_tout, f_abort,
                       f_txudr, f_rxovf, f_txlow, f_rxrdy};

    //------------------------------------------------------------------
    // ABTCAP: first-abort capture and abort counter
    //
    // An abort while ABORT is clear (or is being cleared on this edge)
    // captures the bit count and restarts the counter at 1.  An abort
    // while ABORT stays set only counts, saturating at 15.
    //------------------------------------------------------------------
    reg [4:0] abits;
    reg [3:0] acnt;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            abits <= 5'd0;
            acnt  <= 4'd0;
        end else if (abort_ev) begin
            if (!f_abort || clr_abort) begin
                abits <= rxbits;
                acnt  <= 4'd1;
            end else if (acnt != 4'd15) begin
                acnt <= acnt + 4'd1;
            end
        end
    end

    //------------------------------------------------------------------
    // IEN and the interrupt output
    //
    // IRQ is registered: it follows OR(IFLG AND IEN) one cycle late.
    //------------------------------------------------------------------
    reg [8:0] ien;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            ien <= 9'h000;
        end else if (wr_ien) begin
            ien <= PWDATA[8:0];
        end
    end

    wire [8:0] ipend = iflg & ien;

    reg irq_r;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            irq_r <= 1'b0;
        end else begin
            irq_r <= |ipend;
        end
    end

    assign IRQ = irq_r;

    //------------------------------------------------------------------
    // read multiplexer
    //
    // PRDATA is combinational and follows PADDR[7:2] in every cycle.
    //------------------------------------------------------------------
    reg [31:0] rdata;

    always @(*) begin
        case (idx)
            A_CTRL: begin
                rdata = {25'h000_0000, lsbf, wlen, ckmode, txarm, en};
            end
            A_STAT: begin
                rdata = {3'b000, txrem,
                         3'b000, rxbits,
                         4'h0, torun, rx_level,
                         1'b0, tx_level, sck_lvl, sel_lvl, txon, busy};
            end
            A_TXD: begin
                rdata = 32'h0000_0000;
            end
            A_RXD: begin
                rdata = rx_head;
            end
            A_FILL: begin
                rdata = fill;
            end
            A_IDLECFG: begin
                rdata = {21'h00_0000, topre, tocnt};
            end
            A_FIFOC: begin
                rdata = {22'h00_0000, rxwm, 2'b00, txwm, 4'h0};
            end
            A_IFLG: begin
                rdata = {23'h00_0000, iflg};
            end
            A_IEN: begin
                rdata = {23'h00_0000, ien};
            end
            A_IPEND: begin
                rdata = {23'h00_0000, ipend};
            end
            A_ABTCAP: begin
                rdata = {20'h0_0000, acnt, 3'b000, abits};
            end
            default: begin
                rdata = 32'h0000_0000;
            end
        endcase
    end

    assign PRDATA = rdata;

endmodule
