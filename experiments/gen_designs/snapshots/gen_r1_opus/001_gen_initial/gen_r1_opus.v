// ============================================================================
// gen_r1_opus.v
//
// gen_uart : 16550-style UART with an APB3 slave interface.
//
//   * 16-entry TX FIFO and 16-entry RX FIFO (1-entry holding registers when
//     the FIFOs are disabled)
//   * 16-bit baud divisor, 16 baud ticks per bit
//   * 5 to 8 data bits, none / odd / even / stick parity, 1, 1.5 or 2 stop bits
//   * receive pin synchronizer, programmable glitch filter, 3-sample majority
//   * per-character parity / framing / break flags stored with the data
//   * programmable receive timeout measured in character times
//   * programmable RX FIFO trigger level, overrun detection
//   * 16550 interrupt identification with fixed priorities
//   * internal loopback
//
// Modules in this file:
//   gen_uart          top level: APB registers, interrupt logic
//   gen_uart_baud     baud tick generator
//   gen_uart_fifo     16-entry FIFO with per-entry flags
//   gen_uart_tx       transmitter
//   gen_uart_rxfilt   receive pin synchronizer and glitch filter
//   gen_uart_rx       receiver
// ============================================================================


// ----------------------------------------------------------------------------
// Baud tick generator.
//
// A 16-bit down counter. When the counter is 0 or 1 it reloads the divisor;
// otherwise it decrements. A tick is a cycle in which the counter equals 1
// (and the divisor is not 0). A divisor of 0 holds the counter at 0 and stops
// all ticks. A new divisor value is used at the next reload.
// ----------------------------------------------------------------------------
module gen_uart_baud (
  input  wire        clk,
  input  wire        rst_n,
  input  wire [15:0] divisor,
  output wire        tick
);

  reg [15:0] cnt;

  assign tick = (divisor != 16'd0) && (cnt == 16'd1);

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      cnt <= 16'd0;
    end else if (divisor == 16'd0) begin
      cnt <= 16'd0;
    end else if ((cnt == 16'd0) || (cnt == 16'd1)) begin
      cnt <= divisor;
    end else begin
      cnt <= cnt - 16'd1;
    end
  end

endmodule


// ----------------------------------------------------------------------------
// 16-entry FIFO with per-entry flag bits.
//
//   clr       empties the FIFO; wins over push and pop in the same cycle
//   one_deep  limits the capacity to 1 entry
//   push      accepted if the FIFO is not full, or if a pop happens in the
//             same cycle
//   pop       ignored when the FIFO is empty
//   clr_head  clears the flag bits of the head entry (if any)
//
// Flag bits of an entry are cleared when the entry is popped or the FIFO is
// cleared, so the OR of all stored flag bits only covers valid entries.
// ----------------------------------------------------------------------------
module gen_uart_fifo #(
  parameter DW = 8,
  parameter FW = 3
) (
  input  wire          clk,
  input  wire          rst_n,
  input  wire          clr,
  input  wire          one_deep,
  input  wire          push,
  input  wire [DW-1:0] push_data,
  input  wire [FW-1:0] push_flags,
  input  wire          pop,
  input  wire          clr_head,
  output wire [DW-1:0] head_data,
  output wire [FW-1:0] head_flags,
  output wire [4:0]    count,
  output wire          full,
  output wire          push_ok,
  output wire          pop_ok,
  output wire          going_empty,
  output wire          any_flag
);

  reg [DW-1:0]    mem [0:15];
  reg [16*FW-1:0] flg;
  reg [3:0]       rp;
  reg [3:0]       wp;
  reg [4:0]       cnt;
  integer         i;

  wire empty = (cnt == 5'd0);

  assign full        = one_deep ? !empty : (cnt == 5'd16);
  assign pop_ok      = pop && !empty;
  assign push_ok     = push && (!full || pop_ok);
  assign count       = cnt;
  assign head_data   = empty ? {DW{1'b0}} : mem[rp];
  assign head_flags  = empty ? {FW{1'b0}} : flg[rp*FW +: FW];
  assign any_flag    = |flg;
  assign going_empty = !empty && (clr || ((cnt == 5'd1) && pop_ok && !push_ok));

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      rp  <= 4'd0;
      wp  <= 4'd0;
      cnt <= 5'd0;
      flg <= {(16*FW){1'b0}};
      for (i = 0; i < 16; i = i + 1)
        mem[i] <= {DW{1'b0}};
    end else if (clr) begin
      rp  <= 4'd0;
      wp  <= 4'd0;
      cnt <= 5'd0;
      flg <= {(16*FW){1'b0}};
    end else begin
      // Clear the head entry's flags (status register read).
      if (clr_head && !empty)
        flg[rp*FW +: FW] <= {FW{1'b0}};
      // Pop: the entry leaves the FIFO and its flags are cleared.
      if (pop_ok) begin
        flg[rp*FW +: FW] <= {FW{1'b0}};
        rp <= rp + 4'd1;
      end
      // Push: written last so that a push into the slot being popped wins.
      if (push_ok) begin
        mem[wp]          <= push_data;
        flg[wp*FW +: FW] <= push_flags;
        wp <= wp + 4'd1;
      end
      if (push_ok && !pop_ok)
        cnt <= cnt + 5'd1;
      else if (pop_ok && !push_ok)
        cnt <= cnt - 5'd1;
    end
  end

endmodule


// ----------------------------------------------------------------------------
// Transmitter.
//
// Advances only on baud ticks. On a tick where it is idle (or where its last
// stop tick ends) and the TX FIFO is not empty, it takes the head entry and
// drives the start bit. Every bit lasts 16 ticks; stop bits last 16, 24
// (1.5 stop bits, 5-bit characters) or 32 ticks. The frame format is
// captured when the character is taken.
// ----------------------------------------------------------------------------
module gen_uart_tx (
  input  wire       clk,
  input  wire       rst_n,
  input  wire       tick,
  input  wire       fifo_ne,
  input  wire [7:0] fifo_head,
  input  wire [1:0] wls,
  input  wire       stb,
  input  wire       pen,
  input  wire       eps,
  input  wire       stick,
  output wire       load,
  output wire       busy,
  output reg        line
);

  localparam [2:0] T_IDLE  = 3'd0,
                   T_START = 3'd1,
                   T_DATA  = 3'd2,
                   T_PAR   = 3'd3,
                   T_STOP  = 3'd4;

  reg [2:0] st;
  reg [4:0] tcnt;
  reg [2:0] idx;
  reg [7:0] sh;
  reg       pbit;
  reg [1:0] f_wls;
  reg       f_stb;
  reg       f_pen;

  // Data bits beyond the configured length are not sent.
  wire [7:0] dmask = (wls == 2'd0) ? 8'h1F :
                     (wls == 2'd1) ? 8'h3F :
                     (wls == 2'd2) ? 8'h7F : 8'hFF;
  wire [7:0] dnew  = fifo_head & dmask;

  // Parity: stick parity sends NOT EPS; otherwise even (EPS=1) or odd.
  wire dpar = stick ? ~eps : (eps ? (^dnew) : ~(^dnew));

  // Last tick count of the stop period.
  wire [4:0] stop_last = (!f_stb)          ? 5'd15 :
                         (f_wls == 2'd0)   ? 5'd23 : 5'd31;

  wire bit_end  = (tcnt == 5'd15);
  wire stop_end = (st == T_STOP) && (tcnt == stop_last);

  assign load = tick && fifo_ne && ((st == T_IDLE) || stop_end);
  assign busy = (st != T_IDLE);

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      st    <= T_IDLE;
      tcnt  <= 5'd0;
      idx   <= 3'd0;
      sh    <= 8'd0;
      pbit  <= 1'b0;
      f_wls <= 2'd0;
      f_stb <= 1'b0;
      f_pen <= 1'b0;
      line  <= 1'b1;
    end else if (load) begin
      st    <= T_START;
      tcnt  <= 5'd0;
      idx   <= 3'd0;
      sh    <= dnew;
      pbit  <= dpar;
      f_wls <= wls;
      f_stb <= stb;
      f_pen <= pen;
      line  <= 1'b0;
    end else if (tick) begin
      case (st)
        T_START: begin
          if (bit_end) begin
            st   <= T_DATA;
            tcnt <= 5'd0;
            line <= sh[0];
            sh   <= {1'b0, sh[7:1]};
          end else begin
            tcnt <= tcnt + 5'd1;
          end
        end
        T_DATA: begin
          if (bit_end) begin
            tcnt <= 5'd0;
            if (idx == {1'b1, f_wls}) begin
              if (f_pen) begin
                st   <= T_PAR;
                line <= pbit;
              end else begin
                st   <= T_STOP;
                line <= 1'b1;
              end
            end else begin
              idx  <= idx + 3'd1;
              line <= sh[0];
              sh   <= {1'b0, sh[7:1]};
            end
          end else begin
            tcnt <= tcnt + 5'd1;
          end
        end
        T_PAR: begin
          if (bit_end) begin
            st   <= T_STOP;
            tcnt <= 5'd0;
            line <= 1'b1;
          end else begin
            tcnt <= tcnt + 5'd1;
          end
        end
        T_STOP: begin
          if (stop_end) begin
            st   <= T_IDLE;
            tcnt <= 5'd0;
          end else begin
            tcnt <= tcnt + 5'd1;
          end
        end
        default: begin
          st   <= T_IDLE;
          tcnt <= 5'd0;
        end
      endcase
    end
  end

endmodule


// ----------------------------------------------------------------------------
// Receive pin conditioning: two-flop synchronizer followed by a glitch filter.
//
// With glen = 0 the filter is bypassed (its output register still follows
// the synchronizer). With glen = n > 0, the filter output takes a new level
// only after the synchronized input has differed from the filter output on
// n consecutive clock edges.
// ----------------------------------------------------------------------------
module gen_uart_rxfilt (
  input  wire       clk,
  input  wire       rst_n,
  input  wire       rxd,
  input  wire [3:0] glen,
  output wire       out
);

  reg       s1;
  reg       s2;
  reg       flt;
  reg [3:0] gcnt;

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      s1   <= 1'b1;
      s2   <= 1'b1;
      flt  <= 1'b1;
      gcnt <= 4'd0;
    end else begin
      s1 <= rxd;
      s2 <= s1;
      if (glen == 4'd0) begin
        flt  <= s2;
        gcnt <= 4'd0;
      end else if (s2 == flt) begin
        gcnt <= 4'd0;
      end else if (gcnt >= (glen - 4'd1)) begin
        flt  <= s2;
        gcnt <= 4'd0;
      end else begin
        gcnt <= gcnt + 4'd1;
      end
    end
  end

  assign out = (glen == 4'd0) ? s2 : flt;

endmodule


// ----------------------------------------------------------------------------
// Receiver.
//
// Advances only on baud ticks. In idle, a tick that sees 0 starts a frame
// (that tick is phase 0 of the start bit). Each bit is 16 ticks long; the
// input is sampled at phases 7, 8 and 9 and the bit value is the majority of
// the three samples, decided at phase 9. A start bit that votes 1 is
// rejected. The frame completes when the first stop bit is decided; the
// receiver then returns to idle, or, after a break, waits for a tick that
// sees 1. The frame format is captured at the start tick.
// ----------------------------------------------------------------------------
module gen_uart_rx (
  input  wire       clk,
  input  wire       rst_n,
  input  wire       tick,
  input  wire       rin,
  input  wire [1:0] wls,
  input  wire       pen,
  input  wire       eps,
  input  wire       stick,
  output wire       done,
  output wire [7:0] data,
  output wire       pe,
  output wire       fe,
  output wire       bi,
  output wire       busy,
  output wire       brk_wait
);

  localparam [1:0] R_IDLE = 2'd0,
                   R_BUSY = 2'd1,
                   R_MARK = 2'd2;

  reg [1:0] st;
  reg [3:0] ph;
  reg [3:0] bpos;
  reg       s7;
  reg       s8;
  reg [7:0] sh;
  reg       pbit;
  reg [1:0] f_wls;
  reg       f_pen;
  reg       f_eps;
  reg       f_stick;

  // Majority of the samples at phases 7, 8 and the current input (phase 9).
  wire maj = (s7 & s8) | (s7 & rin) | (s8 & rin);

  // Bit positions: 0 start, 1..nb data, nb+1 parity (if enabled), then stop.
  wire [3:0] nb       = 4'd5 + {2'b00, f_wls};
  wire [3:0] par_pos  = nb + 4'd1;
  wire [3:0] stop_pos = nb + 4'd1 + {3'b000, f_pen};
  wire [2:0] didx     = bpos[2:0] - 3'd1;

  wire eval     = tick && (st == R_BUSY) && (ph == 4'd9);
  wire at_start = (bpos == 4'd0);
  wire at_par   = f_pen && (bpos == par_pos);
  wire at_stop  = (bpos == stop_pos);

  wire dx      = ^sh;
  wire exp_par = f_stick ? ~f_eps : (f_eps ? dx : ~dx);
  wire brk     = ~maj && (sh == 8'd0) && (!f_pen || !pbit);

  assign done     = eval && at_stop;
  assign data     = sh;
  assign fe       = ~maj;
  assign bi       = brk;
  assign pe       = f_pen && !brk && (pbit != exp_par);
  assign busy     = (st == R_BUSY);
  assign brk_wait = (st == R_MARK);

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      st      <= R_IDLE;
      ph      <= 4'd0;
      bpos    <= 4'd0;
      s7      <= 1'b1;
      s8      <= 1'b1;
      sh      <= 8'd0;
      pbit    <= 1'b0;
      f_wls   <= 2'd0;
      f_pen   <= 1'b0;
      f_eps   <= 1'b0;
      f_stick <= 1'b0;
    end else if (tick) begin
      case (st)
        R_IDLE: begin
          if (!rin) begin
            st      <= R_BUSY;
            ph      <= 4'd1;
            bpos    <= 4'd0;
            sh      <= 8'd0;
            pbit    <= 1'b0;
            f_wls   <= wls;
            f_pen   <= pen;
            f_eps   <= eps;
            f_stick <= stick;
          end
        end
        R_BUSY: begin
          ph <= ph + 4'd1;
          if (ph == 4'd15)
            bpos <= bpos + 4'd1;
          if (ph == 4'd7)
            s7 <= rin;
          if (ph == 4'd8)
            s8 <= rin;
          if (ph == 4'd9) begin
            if (at_start) begin
              if (maj)
                st <= R_IDLE;
            end else if (at_stop) begin
              st <= brk ? R_MARK : R_IDLE;
            end else if (at_par) begin
              pbit <= maj;
            end else begin
              sh[didx] <= maj;
            end
          end
        end
        R_MARK: begin
          if (rin)
            st <= R_IDLE;
        end
        default: begin
          st <= R_IDLE;
        end
      endcase
    end
  end

endmodule


// ----------------------------------------------------------------------------
// Top level: APB3 slave, register file and interrupt logic.
//
// Word offsets (PADDR[11:2]); PADDR[1:0] and PADDR[31:12] are ignored.
//   0x00  RBR (R) / THR (W)        DLL when LCR.DLAB = 1
//   0x04  IER                      DLM when LCR.DLAB = 1
//   0x08  IIR (R) / FCR (W)
//   0x0C  LCR
//   0x10  MCR
//   0x14  LSR
//   0x1C  SCR
//   0x20  TFL   TX FIFO level
//   0x24  RFL   RX FIFO level
//   0x28  GLF   glitch filter length
//   0x2C  RTO   receive timeout in character times
//   0x30  USR   UART status (busy flags, receiver input, raw timeout)
// ----------------------------------------------------------------------------
module gen_uart (
  input  wire        PCLK,
  input  wire        PRESETn,
  input  wire        PSEL,
  input  wire        PENABLE,
  input  wire        PWRITE,
  input  wire [31:0] PADDR,
  input  wire [31:0] PWDATA,
  output reg  [31:0] PRDATA,
  output wire        PREADY,
  input  wire        rxd_i,
  output wire        txd_o,
  output wire        IRQ
);

  // --------------------------------------------------------------------------
  // Registers
  // --------------------------------------------------------------------------
  reg  [7:0]  dll;
  reg  [7:0]  dlm;
  reg  [2:0]  ier;
  reg         fifoe;
  reg  [1:0]  rxtrig;
  reg  [7:0]  lcr;
  reg         loop_en;
  reg  [7:0]  scr;
  reg  [3:0]  glf;
  reg  [3:0]  rto;
  reg         oe;
  reg         thre_ip;
  reg  [11:0] tocnt;

  // --------------------------------------------------------------------------
  // APB decode
  // --------------------------------------------------------------------------
  wire [9:0] widx   = PADDR[11:2];
  wire       wr_acc = PSEL & PENABLE & PWRITE;
  wire       rd_acc = PSEL & PENABLE & ~PWRITE;
  wire       dlab   = lcr[7];

  wire a_00 = (widx == 10'd0);
  wire a_04 = (widx == 10'd1);
  wire a_08 = (widx == 10'd2);
  wire a_0c = (widx == 10'd3);
  wire a_10 = (widx == 10'd4);
  wire a_14 = (widx == 10'd5);
  wire a_1c = (widx == 10'd7);
  wire a_28 = (widx == 10'd10);
  wire a_2c = (widx == 10'd11);

  wire thr_wr = wr_acc & a_00 & ~dlab;
  wire dll_wr = wr_acc & a_00 &  dlab;
  wire ier_wr = wr_acc & a_04 & ~dlab;
  wire dlm_wr = wr_acc & a_04 &  dlab;
  wire fcr_wr = wr_acc & a_08;
  wire lcr_wr = wr_acc & a_0c;
  wire mcr_wr = wr_acc & a_10;
  wire scr_wr = wr_acc & a_1c;
  wire glf_wr = wr_acc & a_28;
  wire rto_wr = wr_acc & a_2c;

  wire rbr_rd = rd_acc & a_00 & ~dlab;
  wire iir_rd = rd_acc & a_08;
  wire lsr_rd = rd_acc & a_14;

  // --------------------------------------------------------------------------
  // FIFO control from FCR writes.
  // A write with bit 0 = 0 only changes FIFOE; bits 1, 2, 7:6 are honored
  // only when bit 0 = 1. Changing FIFOE empties both FIFOs.
  // --------------------------------------------------------------------------
  wire fifoe_chg = fcr_wr & (PWDATA[0] != fifoe);
  wire rx_clr    = fifoe_chg | (fcr_wr & PWDATA[0] & PWDATA[1]);
  wire tx_clr    = fifoe_chg | (fcr_wr & PWDATA[0] & PWDATA[2]);

  // --------------------------------------------------------------------------
  // Baud generator
  // --------------------------------------------------------------------------
  wire tick;

  gen_uart_baud u_baud (
    .clk     (PCLK),
    .rst_n   (PRESETn),
    .divisor ({dlm, dll}),
    .tick    (tick)
  );

  // --------------------------------------------------------------------------
  // TX FIFO and transmitter
  // --------------------------------------------------------------------------
  wire [7:0] tx_head;
  wire [4:0] tx_count;
  wire       tx_load;
  wire       tx_busy;
  wire       tx_line;
  wire       tx_going_empty;
  wire       tx_full_unused;
  wire       tx_push_ok_unused;
  wire       tx_pop_ok_unused;
  wire       tx_any_unused;
  wire [0:0] tx_hflag_unused;

  gen_uart_fifo #(.DW(8), .FW(1)) u_txfifo (
    .clk         (PCLK),
    .rst_n       (PRESETn),
    .clr         (tx_clr),
    .one_deep    (~fifoe),
    .push        (thr_wr),
    .push_data   (PWDATA[7:0]),
    .push_flags  (1'b0),
    .pop         (tx_load),
    .clr_head    (1'b0),
    .head_data   (tx_head),
    .head_flags  (tx_hflag_unused),
    .count       (tx_count),
    .full        (tx_full_unused),
    .push_ok     (tx_push_ok_unused),
    .pop_ok      (tx_pop_ok_unused),
    .going_empty (tx_going_empty),
    .any_flag    (tx_any_unused)
  );

  gen_uart_tx u_tx (
    .clk       (PCLK),
    .rst_n     (PRESETn),
    .tick      (tick),
    .fifo_ne   (tx_count != 5'd0),
    .fifo_head (tx_head),
    .wls       (lcr[1:0]),
    .stb       (lcr[2]),
    .pen       (lcr[3]),
    .eps       (lcr[4]),
    .stick     (lcr[5]),
    .load      (tx_load),
    .busy      (tx_busy),
    .line      (tx_line)
  );

  // Serial line after break control. Loopback holds the pin at 1 and feeds
  // this value to the receiver instead.
  wire tx_sig = tx_line & ~lcr[6];

  assign txd_o = loop_en | tx_sig;

  // --------------------------------------------------------------------------
  // Receiver input path and receiver
  // --------------------------------------------------------------------------
  wire pin_flt;
  wire rx_in = loop_en ? tx_sig : pin_flt;

  gen_uart_rxfilt u_rxfilt (
    .clk   (PCLK),
    .rst_n (PRESETn),
    .rxd   (rxd_i),
    .glen  (glf),
    .out   (pin_flt)
  );

  wire       rx_done;
  wire [7:0] rx_data;
  wire       rx_pe;
  wire       rx_fe;
  wire       rx_bi;
  wire       rx_busy;
  wire       rx_brk_wait;

  gen_uart_rx u_rx (
    .clk      (PCLK),
    .rst_n    (PRESETn),
    .tick     (tick),
    .rin      (rx_in),
    .wls      (lcr[1:0]),
    .pen      (lcr[3]),
    .eps      (lcr[4]),
    .stick    (lcr[5]),
    .done     (rx_done),
    .data     (rx_data),
    .pe       (rx_pe),
    .fe       (rx_fe),
    .bi       (rx_bi),
    .busy     (rx_busy),
    .brk_wait (rx_brk_wait)
  );

  // --------------------------------------------------------------------------
  // RX FIFO. Flags per entry: {BI, FE, PE}.
  // --------------------------------------------------------------------------
  wire [7:0] rx_head;
  wire [2:0] rx_hflags;
  wire [4:0] rx_count;
  wire       rx_full;
  wire       rx_push_ok;
  wire       rx_pop_ok;
  wire       rx_anyerr;
  wire       rx_going_empty_unused;

  gen_uart_fifo #(.DW(8), .FW(3)) u_rxfifo (
    .clk         (PCLK),
    .rst_n       (PRESETn),
    .clr         (rx_clr),
    .one_deep    (~fifoe),
    .push        (rx_done),
    .push_data   (rx_data),
    .push_flags  ({rx_bi, rx_fe, rx_pe}),
    .pop         (rbr_rd),
    .clr_head    (lsr_rd),
    .head_data   (rx_head),
    .head_flags  (rx_hflags),
    .count       (rx_count),
    .full        (rx_full),
    .push_ok     (rx_push_ok),
    .pop_ok      (rx_pop_ok),
    .going_empty (rx_going_empty_unused),
    .any_flag    (rx_anyerr)
  );

  // A completed character that finds the FIFO full (and no pop in the same
  // cycle) is lost and sets OE. A FIFO clear in the same cycle discards the
  // character without an overrun.
  wire overrun = rx_done & rx_full & ~rx_pop_ok & ~rx_clr;

  // --------------------------------------------------------------------------
  // Receive timeout: limit = RTO character times, in baud ticks.
  // Character time = 16 * (start + data + parity) + stop ticks (16/24/32).
  // --------------------------------------------------------------------------
  wire [3:0]  fr_bits    = 4'd6 + {2'b00, lcr[1:0]} + {3'b000, lcr[3]};
  wire [5:0]  stop_ticks = (!lcr[2])            ? 6'd16 :
                           (lcr[1:0] == 2'b00)  ? 6'd24 : 6'd32;
  wire [7:0]  char_ticks = {fr_bits, 4'b0000} + {2'b00, stop_ticks};
  wire [11:0] to_limit   = {4'd0, char_ticks} * {8'd0, rto};

  wire to_hold = (rx_count == 5'd0) | rx_push_ok | rbr_rd | rx_clr;

  always @(posedge PCLK or negedge PRESETn) begin
    if (!PRESETn)
      tocnt <= 12'd0;
    else if (to_hold)
      tocnt <= 12'd0;
    else if (tick && (tocnt < to_limit))
      tocnt <= tocnt + 12'd1;
  end

  // --------------------------------------------------------------------------
  // Interrupt conditions and identification
  // --------------------------------------------------------------------------
  wire [4:0] trig_lvl = (!fifoe)          ? 5'd1  :
                        (rxtrig == 2'd0)  ? 5'd1  :
                        (rxtrig == 2'd1)  ? 5'd4  :
                        (rxtrig == 2'd2)  ? 5'd8  : 5'd14;

  wire rls_cond = oe | (|rx_hflags);
  wire rda_cond = (rx_count >= trig_lvl);
  wire cti_cond = fifoe & (rto != 4'd0) & (rx_count != 5'd0) & (tocnt >= to_limit);

  wire rls_int  = ier[2] & rls_cond;
  wire rda_int  = ier[0] & rda_cond;
  wire cti_int  = ier[0] & cti_cond;
  wire thre_int = ier[1] & thre_ip;

  wire [3:0] iid = rls_int  ? 4'b0110 :
                   rda_int  ? 4'b0100 :
                   cti_int  ? 4'b1100 :
                   thre_int ? 4'b0010 : 4'b0001;

  wire [7:0] iir = {fifoe, fifoe, 2'b00, iid};

  assign IRQ    = ~iid[0];
  assign PREADY = 1'b1;

  // --------------------------------------------------------------------------
  // Line status
  // --------------------------------------------------------------------------
  wire tx_empty = (tx_count == 5'd0);
  wire rx_ne    = (rx_count != 5'd0);
  wire temt     = tx_empty & ~tx_busy;

  wire [7:0] lsr = {rx_anyerr, temt, tx_empty, rx_hflags[2], rx_hflags[1],
                    rx_hflags[0], oe, rx_ne};

  wire [7:0] usr = {3'b000, cti_cond, rx_in, rx_brk_wait, rx_busy, tx_busy};

  // --------------------------------------------------------------------------
  // Register writes and status flags
  // --------------------------------------------------------------------------
  always @(posedge PCLK or negedge PRESETn) begin
    if (!PRESETn) begin
      dll     <= 8'h00;
      dlm     <= 8'h00;
      ier     <= 3'b000;
      fifoe   <= 1'b0;
      rxtrig  <= 2'b00;
      lcr     <= 8'h00;
      loop_en <= 1'b0;
      scr     <= 8'h00;
      glf     <= 4'h0;
      rto     <= 4'h4;
    end else begin
      if (dll_wr) dll <= PWDATA[7:0];
      if (dlm_wr) dlm <= PWDATA[7:0];
      if (ier_wr) ier <= PWDATA[2:0];
      if (fcr_wr) begin
        fifoe <= PWDATA[0];
        if (PWDATA[0])
          rxtrig <= PWDATA[7:6];
      end
      if (lcr_wr) lcr     <= PWDATA[7:0];
      if (mcr_wr) loop_en <= PWDATA[4];
      if (scr_wr) scr     <= PWDATA[7:0];
      if (glf_wr) glf     <= PWDATA[3:0];
      if (rto_wr) rto     <= PWDATA[3:0];
    end
  end

  // Overrun error: set wins over the clear by an LSR read.
  always @(posedge PCLK or negedge PRESETn) begin
    if (!PRESETn)
      oe <= 1'b0;
    else if (overrun)
      oe <= 1'b1;
    else if (lsr_rd)
      oe <= 1'b0;
  end

  // THR-empty interrupt flag.
  always @(posedge PCLK or negedge PRESETn) begin
    if (!PRESETn)
      thre_ip <= 1'b0;
    else if (tx_going_empty | (ier_wr & PWDATA[1] & tx_empty))
      thre_ip <= 1'b1;
    else if (thr_wr | (iir_rd & (iid == 4'b0010)))
      thre_ip <= 1'b0;
  end

  // --------------------------------------------------------------------------
  // Read data (combinational from PADDR every cycle)
  // --------------------------------------------------------------------------
  always @(*) begin
    case (widx)
      10'd0:   PRDATA = {24'd0, (dlab ? dll : rx_head)};
      10'd1:   PRDATA = {24'd0, (dlab ? dlm : {5'd0, ier})};
      10'd2:   PRDATA = {24'd0, iir};
      10'd3:   PRDATA = {24'd0, lcr};
      10'd4:   PRDATA = {24'd0, 3'b000, loop_en, 4'b0000};
      10'd5:   PRDATA = {24'd0, lsr};
      10'd7:   PRDATA = {24'd0, scr};
      10'd8:   PRDATA = {27'd0, tx_count};
      10'd9:   PRDATA = {27'd0, rx_count};
      10'd10:  PRDATA = {28'd0, glf};
      10'd11:  PRDATA = {28'd0, rto};
      10'd12:  PRDATA = {24'd0, usr};
      // 0x18 (16550 MSR position) and 0x34 to 0xFFC are unmapped.
      default: PRDATA = 32'd0;
    endcase
  end

  // Bus bits and FIFO outputs that are intentionally not used.
  wire _unused_ok = &{1'b0, PADDR[31:12], PADDR[1:0], PWDATA[31:8],
                      tx_full_unused, tx_push_ok_unused, tx_pop_ok_unused,
                      tx_any_unused, tx_hflag_unused, rx_going_empty_unused};

endmodule
