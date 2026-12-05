// ============================================================================
// gen_r9_opus.v
//
// SPI target (slave) controller with an APB3 register interface.
//
// The external controller drives sck_i, cs_n_i and mosi_i. All three pins
// are sampled on PCLK through two-stage synchronizers; the block acts on a
// pin change two PCLK cycles after the edge that first captures it. The
// block drives miso_o / miso_oe.
//
// Modules in this file:
//   gen_spi_tgt     top level: APB decode, configuration registers,
//                   read multiplexer, instantiation of everything below
//   gst_sync2       two-stage input synchronizer
//   gst_fifo4       four-entry FIFO with same-edge push/pop and flush
//   gst_engine      serial engine: CS / SCK edge handling, word framing,
//                   transmit and receive shift registers, MISO drive
//   gst_idle_timer  CS-inactive receive timeout
//   gst_events      sticky event flags, error counters, abort capture,
//                   interrupt output register
// ============================================================================


// ----------------------------------------------------------------------------
// gst_sync2: two flip-flop synchronizer with a reset value.
// ----------------------------------------------------------------------------
module gst_sync2 #(
  parameter [0:0] RV = 1'b0
) (
  input  wire clk,
  input  wire rst_n,
  input  wire d,
  output wire q
);
  reg s1;
  reg s2;

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      s1 <= RV;
      s2 <= RV;
    end else begin
      s1 <= d;
      s2 <= s1;
    end
  end

  assign q = s2;
endmodule


// ----------------------------------------------------------------------------
// gst_fifo4: four-entry FIFO.
//
//  * flush wins over push and pop on the same edge (FIFO becomes empty);
//  * a pop of an empty FIFO does nothing;
//  * a push is accepted when the FIFO is not full, or when a pop is
//    performed on the same edge (so a full FIFO with push and pop on the
//    same edge stays full and takes the new entry);
//  * level is 0..4.
// ----------------------------------------------------------------------------
module gst_fifo4 #(
  parameter W = 32
) (
  input  wire         clk,
  input  wire         rst_n,
  input  wire         flush,
  input  wire         push,
  input  wire [W-1:0] din,
  input  wire         pop,
  output wire [W-1:0] head,
  output wire [2:0]   level
);
  reg [W-1:0] mem0;
  reg [W-1:0] mem1;
  reg [W-1:0] mem2;
  reg [W-1:0] mem3;
  reg [1:0]   rp;
  reg [1:0]   wp;
  reg [2:0]   lvl;

  wire is_empty = (lvl == 3'd0);
  wire is_full  = (lvl == 3'd4);

  wire do_pop  = pop  & ~is_empty & ~flush;
  wire do_push = push & (~is_full | do_pop) & ~flush;

  assign level = lvl;
  assign head  = (rp == 2'd0) ? mem0 :
                 (rp == 2'd1) ? mem1 :
                 (rp == 2'd2) ? mem2 : mem3;

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      mem0 <= {W{1'b0}};
      mem1 <= {W{1'b0}};
      mem2 <= {W{1'b0}};
      mem3 <= {W{1'b0}};
      rp   <= 2'd0;
      wp   <= 2'd0;
      lvl  <= 3'd0;
    end else if (flush) begin
      rp   <= 2'd0;
      wp   <= 2'd0;
      lvl  <= 3'd0;
    end else begin
      if (do_push) begin
        case (wp)
          2'd0:    mem0 <= din;
          2'd1:    mem1 <= din;
          2'd2:    mem2 <= din;
          default: mem3 <= din;
        endcase
        wp <= wp + 2'd1;
      end
      if (do_pop) begin
        rp <= rp + 2'd1;
      end
      if (do_push && !do_pop) begin
        lvl <= lvl + 3'd1;
      end else if (do_pop && !do_push) begin
        lvl <= lvl - 3'd1;
      end
    end
  end
endmodule


// ----------------------------------------------------------------------------
// gst_engine: the serial engine.
//
// Pin changes arrive here already synchronized (two stages). The engine keeps
// the previous synchronized level of CS and SCK; a difference between the
// current and previous level is a change that is acted on at this edge.
//
// Transaction: from a CS fall (taken while EN = 1) to a CS rise or EN = 0.
// The SCK format (idle level, sample on odd or even edges) and the transmit
// arm bit are captured at the CS fall. Word size and bit order are captured
// at every word start.
//
// Edge numbering: edge 1 is the first SCK change away from the captured idle
// level after the CS fall; changes before it are ignored. With LATE = 0 the
// odd edges sample MOSI and the even edges present MISO; with LATE = 1 the
// odd edges present and the even edges sample.
//
// Transmit: a word is copied at its word start (from the TX FIFO head, or
// from the underrun pattern if the TX FIFO is empty) and its first bit is
// presented. It is removed from the TX FIFO (or counted as an underrun) at
// the word's first sample edge.
//
// Receive: the N-th sample completes a word; it is handed to the RX FIFO on
// the following PCLK edge.
// ----------------------------------------------------------------------------
module gst_engine (
  input  wire        clk,
  input  wire        rst_n,
  // configuration (register values before the current edge)
  input  wire        en,
  input  wire        txarm,
  input  wire [1:0]  ckmode,
  input  wire [1:0]  wsize,
  input  wire        lsbf,
  input  wire [31:0] upat,
  // synchronized pins
  input  wire        cs_q,
  input  wire        sck_q,
  input  wire        mosi_q,
  // TX FIFO
  input  wire [2:0]  txf_level,
  input  wire [31:0] txf_head,
  input  wire        txflush,
  output wire        txf_pop,
  // received word hand-off, one cycle after the last sample
  output reg         rx_push,
  output reg  [31:0] rx_word,
  // single-edge events
  output wire        ev_unf,
  output wire        ev_abt,
  output wire        ev_eot,
  // status
  output reg         busy,
  output reg         armed,
  output reg  [5:0]  bitcnt,
  // pins
  output reg         miso_o,
  output reg         miso_oe
);

  // previous synchronized levels (edge detection)
  reg        cs_d;
  reg        sck_d;

  // captured at the CS fall
  reg        m_idle;     // SCK idle level of this transaction
  reg        m_late;     // 1: even edges sample, odd edges present
  reg        started;    // edge 1 has occurred

  // per-word state
  reg        wopen;      // a word has started in this transaction
  reg [1:0]  wn;         // word size code captured at word start
  reg        wl;         // bit order captured at word start (1 = LSB first)
  reg        src_pat;    // current word was copied from the underrun pattern
  reg        pop_pend;   // current word was copied from the TX FIFO and is
                         // still to be removed at its first sample
  reg [31:0] txsh;       // transmit shift register
  reg [31:0] rxsh;       // receive shift register

  // ---------------------------------------------------------------- edges
  wire cs_fall  = cs_d & ~cs_q;
  wire cs_rise  = ~cs_d & cs_q;
  wire sck_chg  = sck_d ^ sck_q;
  wire lead     = (sck_q != m_idle);

  // word size code -> number of bits
  function [5:0] wbits;
    input [1:0] code;
    begin
      case (code)
        2'd0:    wbits = 6'd8;
        2'd1:    wbits = 6'd16;
        default: wbits = 6'd32;
      endcase
    end
  endfunction

  wire [5:0] n_cur = wbits(wn);

  // CS events take priority over an SCK change on the same edge; SCK
  // changes count only inside a transaction and from edge 1 on.
  wire act_fall = en & cs_fall;
  wire act_rise = en & busy & cs_rise;
  wire act_sck  = en & busy & ~cs_fall & ~cs_rise & sck_chg & (started | lead);

  wire is_samp  = m_late ? ~lead : lead;
  wire samp     = act_sck & is_samp;

  wire first_s  = samp & (bitcnt == 6'd0);
  wire last_s   = samp & ((bitcnt + 6'd1) == n_cur);

  // a presenting edge starts a new word when no word is open yet in this
  // transaction, or when the open word has all its samples
  wire wstart_p = ~wopen | (bitcnt == n_cur);

  // word 1 of a sample-first format starts (and is copied) at the CS fall
  wire fall_ld  = ~ckmode[0] & txarm;

  // ------------------------------------------------------------ TX load
  wire        txf_empty = (txf_level == 3'd0);
  wire [31:0] ld_word   = txf_empty ? upat : txf_head;
  wire [31:0] ld_msb    = (wsize == 2'd0) ? {ld_word[7:0],  24'd0} :
                          (wsize == 2'd1) ? {ld_word[15:0], 16'd0} :
                                            ld_word;
  wire [31:0] ld_sh     = lsbf ? ld_word : ld_msb;
  wire        ld_bit    = lsbf ? ld_word[0] : ld_msb[31];

  // ------------------------------------------------------- RX assembly
  wire [31:0] rx_next = wl ? {mosi_q, rxsh[31:1]} : {rxsh[30:0], mosi_q};
  reg  [31:0] rx_fin;

  always @* begin
    case (wn)
      2'd0:    rx_fin = wl ? {24'd0, rx_next[31:24]} : {24'd0, rx_next[7:0]};
      2'd1:    rx_fin = wl ? {16'd0, rx_next[31:16]} : {16'd0, rx_next[15:0]};
      default: rx_fin = rx_next;
    endcase
  end

  // --------------------------------------------------------------- events
  assign txf_pop = first_s & pop_pend;
  assign ev_unf  = first_s & src_pat;
  assign ev_abt  = act_rise & (bitcnt != 6'd0) & (bitcnt != n_cur);
  assign ev_eot  = act_rise;

  // ------------------------------------------------------- state machine
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      cs_d     <= 1'b1;
      sck_d    <= 1'b0;
      busy     <= 1'b0;
      armed    <= 1'b0;
      m_idle   <= 1'b0;
      m_late   <= 1'b0;
      started  <= 1'b0;
      wopen    <= 1'b0;
      wn       <= 2'd0;
      wl       <= 1'b0;
      src_pat  <= 1'b0;
      pop_pend <= 1'b0;
      txsh     <= 32'd0;
      rxsh     <= 32'd0;
      bitcnt   <= 6'd0;
      miso_o   <= 1'b0;
      miso_oe  <= 1'b0;
      rx_push  <= 1'b0;
      rx_word  <= 32'd0;
    end else begin
      cs_d    <= cs_q;
      sck_d   <= sck_q;
      rx_push <= 1'b0;

      if (!en) begin
        // disabled: idle, nothing counted. Per-transaction state is set
        // again at the next transaction start.
        busy     <= 1'b0;
        bitcnt   <= 6'd0;
        miso_o   <= 1'b0;
        miso_oe  <= 1'b0;
      end else if (act_fall) begin
        // transaction start (BITCNT and miso_o are already 0 while idle)
        busy     <= 1'b1;
        armed    <= txarm;
        m_idle   <= ckmode[1];
        m_late   <= ckmode[0];
        started  <= 1'b0;
        miso_oe  <= txarm;
        wopen    <= ~ckmode[0];
        src_pat  <= fall_ld & txf_empty;
        pop_pend <= fall_ld & ~txf_empty;
        if (!ckmode[0]) begin
          // sample-first format: word 1 starts now
          wn <= wsize;
          wl <= lsbf;
        end
        if (fall_ld) begin
          txsh   <= ld_sh;
          miso_o <= ld_bit;
        end
      end else if (act_rise) begin
        // transaction end
        busy     <= 1'b0;
        bitcnt   <= 6'd0;
        miso_o   <= 1'b0;
        miso_oe  <= 1'b0;
      end else if (act_sck) begin
        started <= 1'b1;
        if (samp) begin
          // the TX FIFO pop of the first sample is txf_pop (combinational);
          // pop_pend is set again at the next word start
          rxsh   <= rx_next;
          bitcnt <= bitcnt + 6'd1;
          if (last_s) begin
            rx_push <= 1'b1;
            rx_word <= rx_fin;
          end
        end else if (wstart_p) begin
          // presenting edge that starts a word
          wopen  <= 1'b1;
          wn     <= wsize;
          wl     <= lsbf;
          bitcnt <= 6'd0;
          if (armed) begin
            txsh     <= ld_sh;
            miso_o   <= ld_bit;
            src_pat  <= txf_empty;
            pop_pend <= ~txf_empty;
          end
        end else if (armed) begin
          // presenting edge inside a word: next bit
          if (wl) begin
            txsh   <= {1'b0, txsh[31:1]};
            miso_o <= txsh[1];
          end else begin
            txsh   <= {txsh[30:0], 1'b0};
            miso_o <= txsh[30];
          end
        end
      end

      // a TX flush cancels the removal of a word copied from the TX FIFO
      // whose first sample has not happened yet
      if (txflush) begin
        pop_pend <= 1'b0;
      end
    end
  end
endmodule


// ----------------------------------------------------------------------------
// gst_idle_timer: CS-inactive receive timeout.
//
// Runs while 'run' is 1. While stopped, prescaler, tick count and the done
// state are cleared. While running and not done, on each edge:
//   tick count >= limit   -> fire (one-edge event), become done
//   prescaler >= P - 1    -> prescaler = 0, tick count + 1
//   otherwise             -> prescaler + 1
// ----------------------------------------------------------------------------
module gst_idle_timer (
  input  wire       clk,
  input  wire       rst_n,
  input  wire       run,
  input  wire [7:0] limit,
  input  wire [2:0] scale,
  output wire       ev_tmo
);
  reg [9:0] ps;
  reg [7:0] tc;
  reg       done;
  reg [9:0] pmax;   // P - 1

  always @* begin
    case (scale)
      3'd0:    pmax = 10'd0;      // P = 1
      3'd1:    pmax = 10'd1;      // P = 2
      3'd2:    pmax = 10'd3;      // P = 4
      3'd3:    pmax = 10'd7;      // P = 8
      3'd4:    pmax = 10'd15;     // P = 16
      3'd5: begin
        // TODO: missing logic
      end
      3'd6:    pmax = 10'd255;    // P = 256
      default: pmax = 10'd1023;   // P = 1024
    endcase
  end

  wire reach = (tc >= limit);

  assign ev_tmo = run & ~done & reach;

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      ps   <= 10'd0;
      tc   <= 8'd0;
      done <= 1'b0;
    end else if (!run) begin
      ps   <= 10'd0;
      tc   <= 8'd0;
      done <= 1'b0;
    end else if (!done) begin
      if (reach) begin
        done <= 1'b1;
      end else if (ps >= pmax) begin
        ps <= 10'd0;
        tc <= tc + 8'd1;
      end else begin
        ps <= ps + 10'd1;
      end
    end
  end
endmodule


// ----------------------------------------------------------------------------
// gst_events: sticky event flags, error counters, abort capture, IRQ.
//
// Flag order (RIS bits 2..6): OVF, UNF, ABT, TMO, EOT.
// A hardware set and a write-1-to-clear on the same edge: the flag stays 1.
// OVFCNT / UNFCNT count events since the flag was last cleared and saturate
// at 15; clearing the flag clears the counter; an event on the clearing
// edge leaves the counter at 1.
// ABTBITS holds the bit count of the first abort since ABT was last
// cleared.
// ----------------------------------------------------------------------------
module gst_events (
  input  wire       clk,
  input  wire       rst_n,
  input  wire [4:0] ev,        // {eot, tmo, abt, unf, ovf}
  input  wire [4:0] w1c,       // write-1-to-clear strobes, same order
  input  wire [5:0] abt_bits,  // bit count of the word being aborted
  input  wire [1:0] lvl_src,   // {txreq, rxrdy} level sources
  input  wire [6:0] ier,
  output wire [6:0] ris,
  output wire [6:0] mis,
  output reg  [3:0] ovfcnt,
  output reg  [3:0] unfcnt,
  output reg  [5:0] abtbits,
  output reg        irq
);
  reg [4:0] flg;

  assign ris = {flg, lvl_src};
  assign mis = ris & ier;

  wire ev_ovf  = ev[0];
  wire ev_unf  = ev[1];
  wire ev_abt  = ev[2];
  wire clr_ovf = w1c[0];
  wire clr_unf = w1c[1];
  wire clr_abt = w1c[2];

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      flg     <= 5'd0;
      ovfcnt  <= 4'd0;
      unfcnt  <= 4'd0;
      abtbits <= 6'd0;
      irq     <= 1'b0;
    end else begin
      // sticky flags: set wins over clear
      flg <= ev | (flg & ~w1c);

      // overflow counter
      if (ev_ovf) begin
        if (clr_ovf) begin
          ovfcnt <= 4'd1;
        end else if (ovfcnt != 4'd15) begin
          ovfcnt <= ovfcnt + 4'd1;
        end
      end else if (clr_ovf) begin
        ovfcnt <= 4'd0;
      end

      // underrun counter
      if (ev_unf) begin
        if (clr_unf) begin
          unfcnt <= 4'd1;
        end else if (unfcnt != 4'd15) begin
          unfcnt <= unfcnt + 4'd1;
        end
      end else if (clr_unf) begin
        unfcnt <= 4'd0;
      end

      // abort capture: first abort since ABT was cleared
      if (ev_abt && (!flg[2] || clr_abt)) begin
        abtbits <= abt_bits;
      end

      // interrupt output: registered OR of the masked status
      irq <= |mis;
    end
  end
endmodule


// ----------------------------------------------------------------------------
// gen_spi_tgt: top level.
//
// APB3 slave, PREADY tied high. PADDR[11:2] selects a register; other
// address bits are ignored. PRDATA is combinational and is driven only while
// PSEL = 1 and PWRITE = 0 (0 otherwise).
//
//   0x00 CTRL     [0] EN, [1] TXARM
//   0x04 FMT      [1:0] CKMODE, [5:4] WSIZE (3 rejected), [8] LSBF
//   0x08 STAT     [0] BUSY, [1] ARMED, [6:4] TXLVL, [10:8] RXLVL,
//                 [21:16] BITCNT                                   (RO)
//   0x0C CMD      [0] TXFLUSH, [1] RXFLUSH                         (WO)
//   0x10 TXDATA   push to TX FIFO                                  (WO)
//   0x14 RXDATA   pop from RX FIFO, 0 when empty                   (RO)
//   0x18 UPAT     underrun pattern, reset all ones
//   0x1C WMARK    [1:0] RXWM, [5:4] TXWM
//   0x20 TOCFG    [7:0] TOLIM, [10:8] TOSCALE
//   0x24 RIS      [0] RXRDY, [1] TXREQ (levels), [2] OVF, [3] UNF,
//                 [4] ABT, [5] TMO, [6] EOT (write 1 to clear)
//   0x28 IER      interrupt enables, one per RIS bit
//   0x2C MIS      RIS & IER                                        (RO)
//   0x30 ERRSTAT  [3:0] OVFCNT, [11:8] UNFCNT, [21:16] ABTBITS     (RO)
//
// Register values written on an APB write edge are used by the rest of the
// block from the following edge on. TXDATA pushes, CMD flushes, RXDATA pops
// and RIS clears act on the access edge itself.
// ----------------------------------------------------------------------------
module gen_spi_tgt (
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
  input  wire        sck_i,
  input  wire        cs_n_i,
  input  wire        mosi_i,
  output wire        miso_o,
  output wire        miso_oe
);

  // ------------------------------------------------------- register map
  localparam [9:0] A_CTRL    = 10'h000;   // 0x00
  localparam [9:0] A_FMT     = 10'h001;   // 0x04
  localparam [9:0] A_STAT    = 10'h002;   // 0x08
  localparam [9:0] A_CMD     = 10'h003;   // 0x0C
  localparam [9:0] A_TXDATA  = 10'h004;   // 0x10
  localparam [9:0] A_RXDATA  = 10'h005;   // 0x14
  localparam [9:0] A_UPAT    = 10'h006;   // 0x18
  localparam [9:0] A_WMARK   = 10'h007;   // 0x1C
  localparam [9:0] A_TOCFG   = 10'h008;   // 0x20
  localparam [9:0] A_RIS     = 10'h009;   // 0x24
  localparam [9:0] A_IER     = 10'h00A;   // 0x28
  localparam [9:0] A_MIS     = 10'h00B;   // 0x2C
  localparam [9:0] A_ERRSTAT = 10'h00C;   // 0x30

  assign PREADY = 1'b1;

  // ------------------------------------------------------- APB decode
  wire       apb_wr = PSEL & PENABLE &  PWRITE;
  wire       apb_rd = PSEL & PENABLE & ~PWRITE;
  wire [9:0] widx   = PADDR[11:2];

  wire wr_ctrl   = apb_wr & (widx == A_CTRL);
  wire wr_fmt    = apb_wr & (widx == A_FMT);
  wire wr_cmd    = apb_wr & (widx == A_CMD);
  wire wr_txdata = apb_wr & (widx == A_TXDATA);
  wire wr_upat   = apb_wr & (widx == A_UPAT);
  wire wr_wmark  = apb_wr & (widx == A_WMARK);
  wire wr_tocfg  = apb_wr & (widx == A_TOCFG);
  wire wr_ris    = apb_wr & (widx == A_RIS);
  wire wr_ier    = apb_wr & (widx == A_IER);
  wire rd_rxdata = apb_rd & (widx == A_RXDATA);

  wire cmd_txflush = wr_cmd & PWDATA[0];
  wire cmd_rxflush = wr_cmd & PWDATA[1];

  // ------------------------------------------------------- registers
  reg        ctrl_en;
  reg        ctrl_arm;
  reg [1:0]  fmt_ckmode;
  reg [1:0]  fmt_wsize;
  reg        fmt_lsbf;
  reg [31:0] upat;
  reg [1:0]  rxwm;
  reg [1:0]  txwm;
  reg [7:0]  tolim;
  reg [2:0]  toscale;
  reg [6:0]  ier;

  always @(posedge PCLK or negedge PRESETn) begin
    if (!PRESETn) begin
      ctrl_en    <= 1'b0;
      ctrl_arm   <= 1'b0;
      fmt_ckmode <= 2'd0;
      fmt_wsize  <= 2'd0;
      fmt_lsbf   <= 1'b0;
      upat       <= 32'hFFFF_FFFF;
      rxwm       <= 2'd0;
      txwm       <= 2'd0;
      tolim      <= 8'd0;
      toscale    <= 3'd0;
      ier        <= 7'd0;
    end else begin
      if (wr_ctrl) begin
        ctrl_en  <= PWDATA[0];
        ctrl_arm <= PWDATA[1];
      end
      if (wr_fmt) begin
        fmt_ckmode <= PWDATA[1:0];
        // the reserved word size code 3 is rejected; WSIZE keeps its value
        if (PWDATA[5:4] != 2'b11) begin
          fmt_wsize <= PWDATA[5:4];
        end
        fmt_lsbf <= PWDATA[8];
      end
      if (wr_upat) begin
        upat <= PWDATA;
      end
      if (wr_wmark) begin
        rxwm <= PWDATA[1:0];
        txwm <= PWDATA[5:4];
      end
      if (wr_tocfg) begin
        tolim   <= PWDATA[7:0];
        toscale <= PWDATA[10:8];
      end
      if (wr_ier) begin
        ier <= PWDATA[6:0];
      end
    end
  end

  // ------------------------------------------------------- synchronizers
  wire cs_q;
  wire sck_q;
  wire mosi_q;

  gst_sync2 #(.RV(1'b1)) u_sync_cs (
    .clk   (PCLK),
    .rst_n (PRESETn),
    .d     (cs_n_i),
    .q     (cs_q)
  );

  gst_sync2 #(.RV(1'b0)) u_sync_sck (
    .clk   (PCLK),
    .rst_n (PRESETn),
    .d     (sck_i),
    .q     (sck_q)
  );

  gst_sync2 #(.RV(1'b0)) u_sync_mosi (
    .clk   (PCLK),
    .rst_n (PRESETn),
    .d     (mosi_i),
    .q     (mosi_q)
  );

  // ------------------------------------------------------- FIFOs
  wire [31:0] txf_head;
  wire [2:0]  txlvl;
  wire        txf_pop;

  wire [31:0] rxf_head;
  wire [2:0]  rxlvl;
  wire        rx_push;
  wire [31:0] rx_word;

  gst_fifo4 #(.W(32)) u_txf (
    .clk   (PCLK),
    .rst_n (PRESETn),
    .flush (cmd_txflush),
    .push  (wr_txdata),
    .din   (PWDATA),
    .pop   (txf_pop),
    .head  (txf_head),
    .level (txlvl)
  );

  gst_fifo4 #(.W(32)) u_rxf (
    .clk   (PCLK),
    .rst_n (PRESETn),
    .flush (cmd_rxflush),
    .push  (rx_push),
    .din   (rx_word),
    .pop   (rd_rxdata),
    .head  (rxf_head),
    .level (rxlvl)
  );

  wire rxf_empty = (rxlvl == 3'd0);
  wire rxf_full  = (rxlvl == 3'd4);

  // a completed word that finds the RX FIFO full (no pop, no flush on the
  // same edge) is dropped
  wire ev_ovf = rx_push & rxf_full & ~rd_rxdata & ~cmd_rxflush;

  // ------------------------------------------------------- engine
  wire       busy;
  wire       armed;
  wire [5:0] bitcnt;
  wire       ev_unf;
  wire       ev_abt;
  wire       ev_eot;

  gst_engine u_eng (
    .clk       (PCLK),
    .rst_n     (PRESETn),
    .en        (ctrl_en),
    .txarm     (ctrl_arm),
    .ckmode    (fmt_ckmode),
    .wsize     (fmt_wsize),
    .lsbf      (fmt_lsbf),
    .upat      (upat),
    .cs_q      (cs_q),
    .sck_q     (sck_q),
    .mosi_q    (mosi_q),
    .txf_level (txlvl),
    .txf_head  (txf_head),
    .txflush   (cmd_txflush),
    .txf_pop   (txf_pop),
    .rx_push   (rx_push),
    .rx_word   (rx_word),
    .ev_unf    (ev_unf),
    .ev_abt    (ev_abt),
    .ev_eot    (ev_eot),
    .busy      (busy),
    .armed     (armed),
    .bitcnt    (bitcnt),
    .miso_o    (miso_o),
    .miso_oe   (miso_oe)
  );

  // ------------------------------------------------------- idle timeout
  wire tmr_run = ctrl_en & ~busy & ~rxf_empty & (tolim != 8'd0);
  wire ev_tmo;

  gst_idle_timer u_tmr (
    .clk    (PCLK),
    .rst_n  (PRESETn),
    .run    (tmr_run),
    .limit  (tolim),
    .scale  (toscale),
    .ev_tmo (ev_tmo)
  );

  // ------------------------------------------------------- events / IRQ
  wire rxrdy = (rxlvl >= ({1'b0, rxwm} + 3'd1));
  wire txreq = (txlvl <= {1'b0, txwm});

  wire [4:0] w1c = wr_ris ? PWDATA[6:2] : 5'd0;

  wire [6:0] ris;
  wire [6:0] mis;
  wire [3:0] ovfcnt;
  wire [3:0] unfcnt;
  wire [5:0] abtbits;
  wire       irq_q;

  gst_events u_evt (
    .clk      (PCLK),
    .rst_n    (PRESETn),
    .ev       ({ev_eot, ev_tmo, ev_abt, ev_unf, ev_ovf}),
    .w1c      (w1c),
    .abt_bits (bitcnt),
    .lvl_src  ({txreq, rxrdy}),
    .ier      (ier),
    .ris      (ris),
    .mis      (mis),
    .ovfcnt   (ovfcnt),
    .unfcnt   (unfcnt),
    .abtbits  (abtbits),
    .irq      (irq_q)
  );

  assign IRQ = irq_q;

  // ------------------------------------------------------- read mux
  reg [31:0] rdata;

  always @* begin
    case (widx)
      A_CTRL:    rdata = {30'd0, ctrl_arm, ctrl_en};
      A_FMT:     rdata = {23'd0, fmt_lsbf, 2'd0, fmt_wsize, 2'd0, fmt_ckmode};
      A_STAT:    rdata = {10'd0, bitcnt, 5'd0, rxlvl, 1'b0, txlvl, 2'd0, armed, busy};
      A_RXDATA:  rdata = rxf_empty ? 32'd0 : rxf_head;
      A_UPAT:    rdata = upat;
      A_WMARK:   rdata = {26'd0, txwm, 2'd0, rxwm};
      A_TOCFG:   rdata = {21'd0, toscale, tolim};
      A_RIS:     rdata = {25'd0, ris};
      A_IER:     rdata = {25'd0, ier};
      A_MIS:     rdata = {25'd0, mis};
      A_ERRSTAT: rdata = {10'd0, abtbits, 4'd0, unfcnt, 4'd0, ovfcnt};
      default:   rdata = 32'd0;     // CMD, TXDATA (write-only) and unmapped
    endcase
  end

  assign PRDATA = (PSEL & ~PWRITE) ? rdata : 32'd0;

endmodule
