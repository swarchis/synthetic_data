// ============================================================================
// gen_r1_opus.v
//
// gen_uart : 16550-style UART with an APB3 slave interface.
//
//   * 16-entry TX FIFO and 16-entry RX FIFO (1-entry holding registers with
//     16450 overwrite behaviour when the FIFOs are disabled)
//   * 16-bit baud divisor plus 4-bit fractional divisor, 16 ticks per bit
//   * 5 to 8 data bits, none / odd / even / stick parity, 1, 1.5 or 2 stop bits
//   * receive pin synchronizer, programmable glitch filter, 3-sample majority
//     with noise detection
//   * framing error resynchronization (the bad stop bit is taken as the next
//     start bit), break detection with wait-for-mark
//   * receive holding stage between the receiver and the RX FIFO
//   * per-character parity / framing / break / noise flags stored with the
//     data and latched into status when the character reaches the FIFO head
//   * latched character timeout measured in character times
//   * programmable RX FIFO trigger level, overrun detection
//   * programmable THRE interrupt mode with a TX FIFO empty trigger
//   * send-break request, transmit halt
//   * RS-485 multidrop auto address detection
//   * modem status register driven from MCR in loopback
//   * line control protection with busy-detect interrupt
//   * 16550 interrupt identification with fixed priorities, registered IRQ
//   * internal loopback
//
// Modules in this file:
//   gen_uart          top level: APB registers, line status, interrupts
//   gen_uart_baud     baud tick generator with fractional divisor
//   gen_uart_fifo     16-entry FIFO with per-entry flags
//   gen_uart_tx       transmitter
//   gen_uart_rxfilt   receive pin synchronizer and glitch filter
//   gen_uart_rx       receiver and receive holding stage
//   gen_uart_msr      modem status register
// ============================================================================


// ----------------------------------------------------------------------------
// Baud tick generator.
//
// A 17-bit down counter. When the counter is 0 it loads the divisor. When it
// is 1 (a tick) it reloads the divisor, plus one extra cycle whenever adding
// the fraction to a 4-bit accumulator carries out. Otherwise it decrements.
// A divisor of 0 holds the counter and the accumulator at 0 and stops all
// ticks. A new divisor or fraction is used at the next reload.
// ----------------------------------------------------------------------------
module gen_uart_baud (
  input  wire        clk,
  input  wire        rst_n,
  input  wire [15:0] divisor,
  input  wire [3:0]  frac,
  output wire        tick
);

  reg [16:0] cnt;
  reg [3:0]  acc;

  wire [4:0]  sum    = {1'b0, acc} + {1'b0, frac};
  wire [16:0] reload = {1'b0, divisor} + {16'd0, sum[4]};

  assign tick = (divisor != 16'd0) && (cnt == 17'd1);

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      cnt <= 17'd0;
      acc <= 4'd0;
    end else if (divisor == 16'd0) begin
      cnt <= 17'd0;
      acc <= 4'd0;
    end else if (cnt == 17'd0) begin
      cnt <= {1'b0, divisor};
    end else if (cnt == 17'd1) begin
      cnt <= reload;
      acc <= sum[3:0];
    end else begin
      cnt <= cnt - 17'd1;
    end
  end

endmodule


// ----------------------------------------------------------------------------
// 16-entry FIFO with per-entry flag bits.
//
//   clr       empties the FIFO; wins over push and pop in the same cycle
//   one_deep  limits the capacity to 1 entry; a push into the full 1-entry
//             FIFO without a pop replaces the stored entry (16450 holding
//             register behaviour)
//   push      stored at the tail if the FIFO is not full, or if a pop
//             happens in the same cycle; otherwise lost (16 deep) or
//             replaces the entry (1 deep)
//   pop       ignored when the FIFO is empty
//
// new_head pulses in a cycle at whose end a different entry becomes the head
// entry; new_head_flags are that entry's flags. Flag bits of an entry are
// cleared when the entry is popped or the FIFO is cleared, so flag_or (the
// OR of each flag bit over all slots) only covers stored entries.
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
  output wire [DW-1:0] head_data,
  output wire [4:0]    count,
  output wire          full,
  output wire          push_ok,
  output wire          ovw,
  output wire          going_empty,
  output reg  [FW-1:0] flag_or,
  output wire          new_head,
  output wire [FW-1:0] new_head_flags
);

  reg [DW-1:0]    mem [0:15];
  reg [16*FW-1:0] flg;
  reg [3:0]       rp;
  reg [3:0]       wp;
  reg [4:0]       cnt;
  integer         i;
  integer         j;

  wire       empty  = (cnt == 5'd0);
  wire [3:0] rp_nxt = rp + 4'd1;
  wire       pop_ok = pop && !empty && !clr;

  assign full        = one_deep ? !empty : (cnt == 5'd16);
  assign push_ok     = push && !clr && (!full || pop_ok);
  assign ovw         = push && !clr && one_deep && full && !pop_ok;
  assign count       = cnt;
  assign head_data   = empty ? {DW{1'b0}} : mem[rp];
  assign going_empty = !empty && (clr || ((cnt == 5'd1) && pop_ok && !push_ok));

  always @(*) begin
    flag_or = {FW{1'b0}};
    for (j = 0; j < 16; j = j + 1)
      flag_or = flag_or | flg[j*FW +: FW];
  end

  // The entry behind the head moves up when the head is popped from a FIFO
  // holding two or more entries; otherwise a stored or replacing push lands
  // at the head when the FIFO is (or becomes) empty.
  wire pop_reveals = pop_ok && (cnt != 5'd1);

  assign new_head       = pop_reveals || ovw ||
                          (push_ok && (empty || (pop_ok && (cnt == 5'd1))));
  assign new_head_flags = pop_reveals ? flg[rp_nxt*FW +: FW] : push_flags;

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
      // Pop: the entry leaves the FIFO and its flags are cleared.
      if (pop_ok) begin
        flg[rp*FW +: FW] <= {FW{1'b0}};
        rp <= rp_nxt;
      end
      // Push: written after the pop so that a push into the slot being
      // popped wins.
      if (push_ok) begin
        mem[wp]          <= push_data;
        flg[wp*FW +: FW] <= push_flags;
        wp <= wp + 4'd1;
      end
      // Replace the only entry of a full 1-entry FIFO.
      if (ovw) begin
        mem[rp]          <= push_data;
        flg[rp*FW +: FW] <= push_flags;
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
// Advances only on baud ticks. A frame can start on a tick where the
// transmitter is idle or on the last tick of its current frame, provided it
// is not halted. A pending break request wins over the TX FIFO: it sends a
// break frame (all zero up to the end of the stop period, then 32 ticks of
// mark) without popping the FIFO. Otherwise the head entry is taken. tn is
// the number of the current tick within the frame (the start tick is 0).
// Every bit lasts 16 ticks; the stop period lasts 16, 24 (1.5 stop bits,
// 5-bit characters) or 32 ticks. The frame format is captured at the start.
// ----------------------------------------------------------------------------
module gen_uart_tx (
  input  wire       clk,
  input  wire       rst_n,
  input  wire       tick,
  input  wire       halt,
  input  wire       brk_req,
  input  wire       fifo_ne,
  input  wire [7:0] fifo_head,
  input  wire [1:0] wls,
  input  wire       stb,
  input  wire       pen,
  input  wire       eps,
  input  wire       stick,
  output wire       start,
  output wire       load,
  output wire       busy,
  output reg        line
);

  reg       act;
  reg [7:0] tn;
  reg [7:0] sh;
  reg       pbit;
  reg       f_brk;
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

  // Frame layout from the captured format, in ticks from the start tick.
  wire [3:0] f_w    = 4'd5 + {2'b00, f_wls};
  wire [7:0] t_par  = {f_w + 4'd1, 4'b0000};
  wire [7:0] t_stop = t_par + {3'b000, f_pen, 4'b0000};
  wire [7:0] s_len  = (!f_stb)        ? 8'd16 :
                      (f_wls == 2'd0) ? 8'd24 : 8'd32;
  wire [7:0] t_mark = t_stop + s_len;
  wire [7:0] t_end  = t_mark + (f_brk ? 8'd32 : 8'd0);

  wire data_tick = (tn[3:0] == 4'd0) && (tn[7:4] != 4'd0) && (tn[7:4] <= f_w);
  wire fr_end    = act && (tn == t_end);
  wire slot      = tick && !halt && (!act || fr_end);

  assign start = slot && (brk_req || fifo_ne);
  assign load  = slot && !brk_req && fifo_ne;
  assign busy  = act;

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      act   <= 1'b0;
      tn    <= 8'd0;
      sh    <= 8'd0;
      pbit  <= 1'b0;
      f_brk <= 1'b0;
      f_wls <= 2'd0;
      f_stb <= 1'b0;
      f_pen <= 1'b0;
      line  <= 1'b1;
    end else if (start) begin
      act   <= 1'b1;
      tn    <= 8'd1;
      sh    <= brk_req ? 8'd0 : dnew;
      pbit  <= brk_req ? 1'b0 : dpar;
      f_brk <= brk_req;
      f_wls <= wls;
      f_stb <= stb;
      f_pen <= pen;
      line  <= 1'b0;
    end else if (tick && act) begin
      if (fr_end) begin
        act <= 1'b0;
        tn  <= 8'd0;
      end else begin
        tn <= tn + 8'd1;
        // t_mark is below t_end only in a break frame.
        if (tn == t_mark)
          line <= 1'b1;
        else if (tn == t_stop)
          line <= ~f_brk;
        else if (f_pen && (tn == t_par))
          line <= pbit;
        else if (data_tick) begin
          line <= sh[0];
          sh   <= {1'b0, sh[7:1]};
        end
      end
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
// the three samples, decided at phase 9; samples that are not all equal mark
// the character as noisy. A start bit that votes 1 is rejected. The frame
// completes when the first stop bit is decided. The receiver then returns to
// idle; after a break it waits for a tick that sees 1; after any other
// framing error it resynchronizes, taking the stop bit as the start bit of a
// new frame. The frame format is captured at the start tick (or at the
// resynchronization).
//
// The completed character goes into a holding stage (cv and the c* outputs)
// for exactly one clock cycle, the transfer cycle, in which the top level
// decides whether to store it.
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
  output reg        cv,
  output reg  [7:0] cdata,
  output reg        cpe,
  output reg        cfe,
  output reg        cbi,
  output reg        cne,
  output reg        caddr,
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
  reg       nacc;
  reg [1:0] f_wls;
  reg       f_pen;
  reg       f_eps;
  reg       f_stick;

  // Majority of the samples at phases 7, 8 and the current input (phase 9).
  wire maj   = (s7 & s8) | (s7 & rin) | (s8 & rin);
  wire noisy = (s7 != s8) | (s8 != rin);

  // Bit positions: 0 start, 1..nb data, nb+1 parity (if enabled), then stop.
  wire [3:0] nb       = 4'd5 + {2'b00, f_wls};
  wire [3:0] par_pos  = nb + 4'd1;
  wire [3:0] stop_pos = nb + 4'd1 + {3'b000, f_pen};
  wire [2:0] didx     = bpos[2:0] - 3'd1;

  wire at_start = (bpos == 4'd0);
  wire at_par   = f_pen && (bpos == par_pos);
  wire at_stop  = (bpos == stop_pos);

  wire dx      = ^sh;
  wire exp_par = f_stick ? ~f_eps : (f_eps ? dx : ~dx);
  wire brk     = ~maj && (sh == 8'd0) && (!f_pen || !pbit);
  wire perr    = f_pen && !brk && (pbit != exp_par);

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
      nacc    <= 1'b0;
      f_wls   <= 2'd0;
      f_pen   <= 1'b0;
      f_eps   <= 1'b0;
      f_stick <= 1'b0;
      cv      <= 1'b0;
      cdata   <= 8'd0;
      cpe     <= 1'b0;
      cfe     <= 1'b0;
      cbi     <= 1'b0;
      cne     <= 1'b0;
      caddr   <= 1'b0;
    end else begin
      // The holding stage is valid for one cycle only.
      cv <= 1'b0;
      if (tick) begin
        case (st)
          R_IDLE: begin
            if (!rin) begin
              st      <= R_BUSY;
              ph      <= 4'd1;
              bpos    <= 4'd0;
              sh      <= 8'd0;
              pbit    <= 1'b0;
              nacc    <= 1'b0;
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
              nacc <= nacc | noisy;
              if (at_start) begin
                if (maj)
                  st <= R_IDLE;
              end else if (at_stop) begin
                cv    <= 1'b1;
                cdata <= sh;
                cpe   <= perr;
                cfe   <= ~maj;
                cbi   <= brk;
                cne   <= nacc | noisy;
                caddr <= f_pen & pbit;
                if (brk) begin
                  st <= R_MARK;
                end else if (maj) begin
                  st <= R_IDLE;
                end else begin
                  // Framing error: this tick is phase 9 of a valid start
                  // bit of the next frame.
                  bpos    <= 4'd0;
                  sh      <= 8'd0;
                  pbit    <= 1'b0;
                  nacc    <= 1'b0;
                  f_wls   <= wls;
                  f_pen   <= pen;
                  f_eps   <= eps;
                  f_stick <= stick;
                end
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
  end

endmodule


// ----------------------------------------------------------------------------
// Modem status register.
//
// The UART has no modem pins: CTS, DSR, RI and DCD are inactive (0) unless
// loopback is on, in which case they follow RTS, DTR, OUT1 and OUT2. The
// status bits are registered once; the delta bits latch every change of the
// registered status (RI only on its 1-to-0 trailing edge) and are cleared by
// a read of the register. A change at the same edge as the read wins.
// ----------------------------------------------------------------------------
module gen_uart_msr (
  input  wire       clk,
  input  wire       rst_n,
  input  wire       loop_en,
  input  wire       dtr,
  input  wire       rts,
  input  wire       out1,
  input  wire       out2,
  input  wire       rd_clr,
  output wire [7:0] msr
);

  // Order in both nibbles: {DCD, RI, DSR, CTS}.
  reg  [3:0] stat;
  reg  [3:0] dlt;

  wire [3:0] src = loop_en ? {out2, out1, dtr, rts} : 4'b0000;
  wire [3:0] chg = {src[3] ^ stat[3], stat[2] & ~src[2],
                    src[1] ^ stat[1], src[0] ^ stat[0]};

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      stat <= 4'b0000;
      dlt  <= 4'b0000;
    end else begin
      stat <= src;
      dlt  <= chg | (rd_clr ? 4'b0000 : dlt);
    end
  end

  assign msr = {stat, dlt};

endmodule


// ----------------------------------------------------------------------------
// Top level: APB3 slave, register file, line status and interrupt logic.
//
// Word offsets (PADDR[11:2]); PADDR[1:0] and PADDR[31:12] are ignored.
//   0x00  RBR (R) / THR (W)        DLL when LCR.DLAB = 1
//   0x04  IER                      DLM when LCR.DLAB = 1
//   0x08  IIR (R) / FCR (W)
//   0x0C  LCR
//   0x10  MCR
//   0x14  LSR
//   0x18  MSR
//   0x1C  SCR
//   0x20  TFL   TX FIFO level
//   0x24  RFL   RX FIFO level
//   0x28  GLF   glitch filter length
//   0x2C  RTO   receive timeout in character times
//   0x30  USR   UART status
//   0x34  DLF   fractional divisor
//   0x38  CTL   transmit halt, line control protection, send break,
//               auto address detection
//   0x3C  ADR   RS-485 station address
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
  output reg         IRQ
);
  // TODO: missing logic
endmodule
