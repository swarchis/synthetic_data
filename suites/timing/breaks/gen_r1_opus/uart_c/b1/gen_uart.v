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
  reg [7:0] dat;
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

  wire fr_end    = act && (tn == t_end);
  wire slot      = tick && !halt && (!act || fr_end);

  assign start = slot && (brk_req || fifo_ne);
  assign load  = slot && !brk_req && fifo_ne;
  assign busy  = act;

  // The line follows the frame position: its level is the one that belongs
  // to tick tn - 1 (the start tick sets the start bit). Step over the start
  // bit, the data bits, the parity bit, the first stop bit and the two half
  // stop bits of a 1.5 or 2 stop bit period in turn; fld is the field that
  // holds the tick and pos the tick's offset into it. tn is 0 while idle, so
  // tick tn - 1 (taken in 9 bits) is then past every field and the line is
  // at mark.
  localparam [2:0] F_START = 3'd0,
                   F_DATA  = 3'd1,
                   F_PAR   = 3'd2,
                   F_STOP  = 3'd3,
                   F_HALF1 = 3'd4,
                   F_HALF2 = 3'd5,
                   F_MARK  = 3'd6;

  wire [8:0] tl     = {1'b0, tn} - 9'd1;
  wire [8:0] d_len  = {1'b0, f_w, 4'b0000};
  wire [8:0] p_len  = {4'b0000, f_pen, 4'b0000};
  wire [8:0] h1_len = f_stb ? 9'd8 : 9'd0;
  wire [8:0] h2_len = (f_stb && (f_wls != 2'd0)) ? 9'd8 : 9'd0;

  reg  [2:0] fld;
  reg  [8:0] pos;

  always @(*) begin
    fld = F_START;
    pos = tl;
    if (pos >= 9'd16) begin
      fld = F_DATA;
      pos = pos - 9'd16;
      if (pos >= d_len) begin
        fld = F_PAR;
        pos = pos - d_len;
        if (pos >= p_len) begin
          fld = F_STOP;
          pos = pos - p_len;
          if (pos >= 9'd16) begin
            fld = F_HALF1;
            pos = pos - 9'd16;
            if (pos >= h1_len) begin
              fld = F_HALF2;
              pos = pos - h1_len;
              if (pos >= h2_len) begin
                fld = F_MARK;
                pos = pos - h2_len;
              end
            end
          end
        end
      end
    end
  end

  always @(*) begin
    case (fld)
      F_START: line = 1'b0;
      F_DATA:  line = dat[pos[6:4]];
      F_PAR:   line = pbit;
      F_STOP:  line = ~f_brk;
      F_HALF1: line = ~f_brk;
      F_HALF2: line = ~f_brk;
      default: line = 1'b1;
    endcase
  end

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      act   <= 1'b0;
      tn    <= 8'd0;
      dat   <= 8'd0;
      pbit  <= 1'b0;
      f_brk <= 1'b0;
      f_wls <= 2'd0;
      f_stb <= 1'b0;
      f_pen <= 1'b0;
    end else if (start) begin
      act   <= 1'b1;
      tn    <= 8'd1;
      dat   <= brk_req ? 8'd0 : dnew;
      pbit  <= brk_req ? 1'b0 : dpar;
      f_brk <= brk_req;
      f_wls <= wls;
      f_stb <= stb;
      f_pen <= pen;
    end else if (tick && act) begin
      if (fr_end) begin
        act <= 1'b0;
        tn  <= 8'd0;
      end else begin
        tn <= tn + 8'd1;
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

  // --------------------------------------------------------------------------
  // Registers
  // --------------------------------------------------------------------------
  reg  [7:0]  dll;
  reg  [7:0]  dlm;
  reg  [3:0]  dlf;
  reg  [3:0]  ier;
  reg         ptime;
  reg         fifoe;
  reg  [1:0]  rxtrig;
  reg  [1:0]  tet;
  reg  [7:0]  lcr;
  reg  [4:0]  mcr;
  reg  [7:0]  scr;
  reg  [3:0]  glf;
  reg  [3:0]  rto;
  reg         htx;
  reg         lcrp;
  reg         sbrk;
  reg         aad;
  reg  [7:0]  adr;
  reg         match;
  reg         oe;
  reg         ls_pe;
  reg         ls_fe;
  reg         ls_bi;
  reg         ne_st;
  reg         thre_ip;
  reg         bdet;
  reg         tout;
  reg  [11:0] tocnt;

  // --------------------------------------------------------------------------
  // APB decode
  // --------------------------------------------------------------------------
  wire [9:0] widx    = PADDR[11:2];
  wire       wr_acc  = PSEL & PENABLE & PWRITE;
  wire       rd_acc  = PSEL & PENABLE & ~PWRITE;
  wire       dlab    = lcr[7];
  wire       loop_en = mcr[4];

  wire a_00 = (widx == 10'd0);
  wire a_04 = (widx == 10'd1);
  wire a_08 = (widx == 10'd2);
  wire a_0c = (widx == 10'd3);
  wire a_10 = (widx == 10'd4);
  wire a_14 = (widx == 10'd5);
  wire a_18 = (widx == 10'd6);
  wire a_1c = (widx == 10'd7);
  wire a_28 = (widx == 10'd10);
  wire a_2c = (widx == 10'd11);
  wire a_30 = (widx == 10'd12);
  wire a_34 = (widx == 10'd13);
  wire a_38 = (widx == 10'd14);
  wire a_3c = (widx == 10'd15);

  wire thr_wr = wr_acc & a_00 & ~dlab;
  wire ier_wr = wr_acc & a_04 & ~dlab;
  wire fcr_wr = wr_acc & a_08;
  wire mcr_wr = wr_acc & a_10;
  wire scr_wr = wr_acc & a_1c;
  wire glf_wr = wr_acc & a_28;
  wire rto_wr = wr_acc & a_2c;
  wire ctl_wr = wr_acc & a_38;
  wire adr_wr = wr_acc & a_3c;

  // Writes subject to line control protection.
  wire dll_try = wr_acc & a_00 & dlab;
  wire dlm_try = wr_acc & a_04 & dlab;
  wire lcr_try = wr_acc & a_0c;
  wire dlf_try = wr_acc & a_34;

  wire rbr_rd = rd_acc & a_00 & ~dlab;
  wire iir_rd = rd_acc & a_08;
  wire lsr_rd = rd_acc & a_14;
  wire msr_rd = rd_acc & a_18;
  wire usr_rd = rd_acc & a_30;

  // --------------------------------------------------------------------------
  // FIFO control from FCR writes.
  // A write with bit 0 = 0 only changes FIFOE; bits 1, 2, 5:4, 7:6 are
  // honored only when bit 0 = 1. Changing FIFOE empties both FIFOs.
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
    .frac    (dlf),
    .tick    (tick)
  );

  // --------------------------------------------------------------------------
  // TX FIFO and transmitter
  // --------------------------------------------------------------------------
  wire [7:0] tx_head;
  wire [4:0] tx_count;
  wire       tx_full;
  wire       tx_start;
  wire       tx_load;
  wire       tx_busy;
  wire       tx_line;
  wire       tx_going_empty;
  wire       tx_push_ok_unused;
  wire       tx_ovw_unused;
  wire [0:0] tx_for_unused;
  wire       tx_nh_unused;
  wire [0:0] tx_nhf_unused;

  gen_uart_fifo #(.DW(8), .FW(1)) u_txfifo (
    .clk            (PCLK),
    .rst_n          (PRESETn),
    .clr            (tx_clr),
    .one_deep       (~fifoe),
    .push           (thr_wr),
    .push_data      (PWDATA[7:0]),
    .push_flags     (1'b0),
    .pop            (tx_load),
    .head_data      (tx_head),
    .count          (tx_count),
    .full           (tx_full),
    .push_ok        (tx_push_ok_unused),
    .ovw            (tx_ovw_unused),
    .going_empty    (tx_going_empty),
    .flag_or        (tx_for_unused),
    .new_head       (tx_nh_unused),
    .new_head_flags (tx_nhf_unused)
  );

  wire tx_empty = (tx_count == 5'd0);

  gen_uart_tx u_tx (
    .clk       (PCLK),
    .rst_n     (PRESETn),
    .tick      (tick),
    .halt      (htx),
    .brk_req   (sbrk),
    .fifo_ne   (~tx_empty),
    .fifo_head (tx_head),
    .wls       (lcr[1:0]),
    .stb       (lcr[2]),
    .pen       (lcr[3]),
    .eps       (lcr[4]),
    .stick     (lcr[5]),
    .start     (tx_start),
    .load      (tx_load),
    .busy      (tx_busy),
    .line      (tx_line)
  );

  // A frame that starts while a break is requested is a break frame.
  wire brk_go = tx_start & sbrk;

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

  wire       rx_cv;
  wire [7:0] rx_cdata;
  wire       rx_cpe;
  wire       rx_cfe;
  wire       rx_cbi;
  wire       rx_cne;
  wire       rx_caddr;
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
    .cv       (rx_cv),
    .cdata    (rx_cdata),
    .cpe      (rx_cpe),
    .cfe      (rx_cfe),
    .cbi      (rx_cbi),
    .cne      (rx_cne),
    .caddr    (rx_caddr),
    .busy     (rx_busy),
    .brk_wait (rx_brk_wait)
  );

  // --------------------------------------------------------------------------
  // Auto address detection (transfer cycle of a completed character).
  // With AAD set, a character whose parity bit is 1 is an address: it is
  // stored only if it equals ADR, and it sets or clears MATCH. Any other
  // character is stored only while MATCH is set.
  // --------------------------------------------------------------------------
  wire rx_adr_hit = (rx_cdata == adr);
  wire rx_accept  = ~aad | (rx_caddr ? rx_adr_hit : match);
  wire rx_push    = rx_cv & rx_accept;

  // --------------------------------------------------------------------------
  // RX FIFO. Flags per entry: {NE, BI, FE, PE}.
  // --------------------------------------------------------------------------
  wire [7:0] rx_head;
  wire [4:0] rx_count;
  wire       rx_full_unused;
  wire       rx_push_ok;
  wire       rx_ovw;
  wire [3:0] rx_flag_or;
  wire       rx_nh;
  wire [3:0] rx_nh_flags;
  wire       rx_going_empty_unused;

  gen_uart_fifo #(.DW(8), .FW(4)) u_rxfifo (
    .clk            (PCLK),
    .rst_n          (PRESETn),
    .clr            (rx_clr),
    .one_deep       (~fifoe),
    .push           (rx_push),
    .push_data      (rx_cdata),
    .push_flags     ({rx_cne, rx_cbi, rx_cfe, rx_cpe & ~aad}),
    .pop            (rbr_rd),
    .head_data      (rx_head),
    .count          (rx_count),
    .full           (rx_full_unused),
    .push_ok        (rx_push_ok),
    .ovw            (rx_ovw),
    .going_empty    (rx_going_empty_unused),
    .flag_or        (rx_flag_or),
    .new_head       (rx_nh),
    .new_head_flags (rx_nh_flags)
  );

  wire rx_ne = (rx_count != 5'd0);

  // An accepted character that is not stored at the tail is an overrun: it
  // is lost (FIFO mode) or replaces the holding register (non-FIFO mode). A
  // FIFO clear in the same cycle discards the character without an overrun.
  wire overrun = rx_push & ~rx_clr & ~rx_push_ok;

  // --------------------------------------------------------------------------
  // Receive timeout: limit = RTO character times, in baud ticks.
  // Character time = 16 * (start + data + parity) + stop ticks (16/24/32).
  // The timeout flag is latched; only an RBR read or an RX FIFO clear
  // removes it.
  // --------------------------------------------------------------------------
  wire [3:0]  fr_bits    = 4'd6 + {2'b00, lcr[1:0]} + {3'b000, lcr[3]};
  wire [5:0]  stop_ticks = (!lcr[2])            ? 6'd16 :
                           (lcr[1:0] == 2'b00)  ? 6'd24 : 6'd32;
  wire [7:0]  char_ticks = {fr_bits, 4'b0000} + {2'b00, stop_ticks};
  wire [11:0] to_limit   = {4'd0, char_ticks} * {8'd0, rto};

  wire to_zero = ~rx_ne | rx_push_ok | rx_ovw | rbr_rd | rx_clr;
  wire to_set  = fifoe & (rto != 4'd0) & rx_ne & (tocnt >= to_limit);

  always @(posedge PCLK or negedge PRESETn) begin
    if (!PRESETn)
      tocnt <= 12'd0;
    else if (to_zero)
      tocnt <= 12'd0;
    else if (tick && (tocnt < to_limit))
      tocnt <= tocnt + 12'd1;
  end

  always @(posedge PCLK or negedge PRESETn) begin
    if (!PRESETn)
      tout <= 1'b0;
    else if (rbr_rd | rx_clr)
      tout <= 1'b0;
    else if (to_set)
      tout <= 1'b1;
  end

  // --------------------------------------------------------------------------
  // Modem status
  // --------------------------------------------------------------------------
  wire [7:0] msr;

  gen_uart_msr u_msr (
    .clk     (PCLK),
    .rst_n   (PRESETn),
    .loop_en (loop_en),
    .dtr     (mcr[0]),
    .rts     (mcr[1]),
    .out1    (mcr[2]),
    .out2    (mcr[3]),
    .rd_clr  (msr_rd),
    .msr     (msr)
  );

  // --------------------------------------------------------------------------
  // Busy and line control protection. While protected and busy, writes to
  // LCR, DLL, DLM and DLF are dropped and raise the busy-detect flag.
  // --------------------------------------------------------------------------
  wire busy   = ~tx_empty | tx_busy | rx_busy | rx_brk_wait;
  wire locked = lcrp & busy;

  wire dll_wr = dll_try & ~locked;
  wire dlm_wr = dlm_try & ~locked;
  wire lcr_wr = lcr_try & ~locked;
  wire dlf_wr = dlf_try & ~locked;
  wire bd_set = locked & (dll_try | dlm_try | lcr_try | dlf_try);

  // --------------------------------------------------------------------------
  // Interrupt conditions and identification
  // --------------------------------------------------------------------------
  wire ptime_on = ptime & fifoe;

  wire [4:0] trig_lvl = (!fifoe)          ? 5'd1  :
                        (rxtrig == 2'd0)  ? 5'd1  :
                        (rxtrig == 2'd1)  ? 5'd4  :
                        (rxtrig == 2'd2)  ? 5'd8  : 5'd14;

  wire [4:0] tet_lvl  = (tet == 2'd0)     ? 5'd0  :
                        (tet == 2'd1)     ? 5'd2  :
                        (tet == 2'd2)     ? 5'd4  : 5'd8;

  wire rls_cond  = oe | ls_pe | ls_fe | ls_bi;
  wire rda_cond  = (rx_count >= trig_lvl);
  wire thre_cond = ptime_on ? (tx_count <= tet_lvl) : thre_ip;
  wire msi_cond  = |msr[3:0];

  wire rls_int  = ier[2] & rls_cond;
  wire rda_int  = ier[0] & rda_cond;
  wire cti_int  = ier[0] & tout;
  wire thre_int = ier[1] & thre_cond;
  wire msi_int  = ier[3] & msi_cond;

  wire [3:0] iid = rls_int  ? 4'b0110 :
                   rda_int  ? 4'b0100 :
                   cti_int  ? 4'b1100 :
                   thre_int ? 4'b0010 :
                   msi_int  ? 4'b0000 :
                   bdet     ? 4'b0111 : 4'b0001;

  wire [7:0] iir = {fifoe, fifoe, 2'b00, iid};

  assign PREADY = 1'b1;

  // Registered interrupt request: follows the identification one cycle late.
  always @(posedge PCLK or negedge PRESETn) begin
    if (!PRESETn)
      IRQ <= 1'b0;
    else
      IRQ <= (iid != 4'b0001);
  end

  // --------------------------------------------------------------------------
  // Line status and UART status
  // --------------------------------------------------------------------------
  wire temt = tx_empty & ~tx_busy;

  wire [7:0] lsr = {fifoe & (|rx_flag_or[2:0]), temt,
                    (ptime_on ? tx_full : tx_empty),
                    ls_bi, ls_fe, ls_pe, oe, rx_ne};

  wire [8:0] usr = {match, ne_st, bdet, tout, rx_in, rx_brk_wait, rx_busy,
                    tx_busy, busy};

  // --------------------------------------------------------------------------
  // Register writes
  // --------------------------------------------------------------------------
  always @(posedge PCLK or negedge PRESETn) begin
    if (!PRESETn) begin
      dll    <= 8'h00;
      dlm    <= 8'h00;
      dlf    <= 4'h0;
      ier    <= 4'h0;
      ptime  <= 1'b0;
      fifoe  <= 1'b0;
      rxtrig <= 2'b00;
      tet    <= 2'b00;
      lcr    <= 8'h00;
      mcr    <= 5'h00;
      scr    <= 8'h00;
      glf    <= 4'h0;
      rto    <= 4'h4;
      htx    <= 1'b0;
      lcrp   <= 1'b0;
      aad    <= 1'b0;
      adr    <= 8'h00;
    end else begin
      if (dll_wr) dll <= PWDATA[7:0];
      if (dlm_wr) dlm <= PWDATA[7:0];
      if (dlf_wr) dlf <= PWDATA[3:0];
      if (ier_wr) begin
        ier   <= PWDATA[3:0];
        ptime <= PWDATA[7];
      end
      if (fcr_wr) begin
        fifoe <= PWDATA[0];
        if (PWDATA[0]) begin
          rxtrig <= PWDATA[7:6];
          tet    <= PWDATA[5:4];
        end
      end
      if (lcr_wr) lcr <= PWDATA[7:0];
      if (mcr_wr) mcr <= PWDATA[4:0];
      if (scr_wr) scr <= PWDATA[7:0];
      if (glf_wr) glf <= PWDATA[3:0];
      if (rto_wr) rto <= PWDATA[3:0];
      if (ctl_wr) begin
        htx  <= PWDATA[0];
        lcrp <= PWDATA[1];
        aad  <= PWDATA[3];
      end
      if (adr_wr) adr <= PWDATA[7:0];
    end
  end

  // Send-break request: set by writing 1, cleared when the break frame
  // starts. A new request at the same edge wins.
  always @(posedge PCLK or negedge PRESETn) begin
    if (!PRESETn)
      sbrk <= 1'b0;
    else if (ctl_wr & PWDATA[2])
      sbrk <= 1'b1;
    else if (brk_go)
      sbrk <= 1'b0;
  end

  // Address match state: updated by every address character in its
  // transfer cycle while AAD is set.
  always @(posedge PCLK or negedge PRESETn) begin
    if (!PRESETn)
      match <= 1'b0;
    else if (rx_cv & aad & rx_caddr)
      match <= rx_adr_hit;
  end

  // --------------------------------------------------------------------------
  // Status flags
  // --------------------------------------------------------------------------

  // Overrun error: set wins over the clear by an LSR read.
  always @(posedge PCLK or negedge PRESETn) begin
    if (!PRESETn)
      oe <= 1'b0;
    else if (overrun)
      oe <= 1'b1;
    else if (lsr_rd)
      oe <= 1'b0;
  end

  // Error flags of the RX FIFO entry that becomes the head entry are latched
  // into LSR and held until an LSR read. A latch at the same edge as the
  // read wins.
  always @(posedge PCLK or negedge PRESETn) begin
    if (!PRESETn) begin
      ls_pe <= 1'b0;
      ls_fe <= 1'b0;
      ls_bi <= 1'b0;
    end else begin
      if (rx_nh & rx_nh_flags[0])
        ls_pe <= 1'b1;
      else if (lsr_rd)
        ls_pe <= 1'b0;
      if (rx_nh & rx_nh_flags[1])
        ls_fe <= 1'b1;
      else if (lsr_rd)
        ls_fe <= 1'b0;
      if (rx_nh & rx_nh_flags[2])
        ls_bi <= 1'b1;
      else if (lsr_rd)
        ls_bi <= 1'b0;
    end
  end

  // Noise flag of the entry that becomes the head, held until a USR read.
  always @(posedge PCLK or negedge PRESETn) begin
    if (!PRESETn)
      ne_st <= 1'b0;
    else if (rx_nh & rx_nh_flags[3])
      ne_st <= 1'b1;
    else if (usr_rd)
      ne_st <= 1'b0;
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

  // Busy-detect flag: set by a dropped protected write, cleared by a USR
  // read; set wins.
  always @(posedge PCLK or negedge PRESETn) begin
    if (!PRESETn)
      bdet <= 1'b0;
    else if (bd_set)
      bdet <= 1'b1;
    else if (usr_rd)
      bdet <= 1'b0;
  end

  // --------------------------------------------------------------------------
  // Read data (combinational from PADDR every cycle)
  // --------------------------------------------------------------------------
  always @(*) begin
    case (widx)
      10'd0:   PRDATA = {24'd0, (dlab ? dll : rx_head)};
      10'd1:   PRDATA = {24'd0, (dlab ? dlm : {ptime, 3'b000, ier})};
      10'd2:   PRDATA = {24'd0, iir};
      10'd3:   PRDATA = {24'd0, lcr};
      10'd4:   PRDATA = {27'd0, mcr};
      10'd5:   PRDATA = {24'd0, lsr};
      10'd6:   PRDATA = {24'd0, msr};
      10'd7:   PRDATA = {24'd0, scr};
      10'd8:   PRDATA = {27'd0, tx_count};
      10'd9:   PRDATA = {27'd0, rx_count};
      10'd10:  PRDATA = {28'd0, glf};
      10'd11:  PRDATA = {28'd0, rto};
      10'd12:  PRDATA = {23'd0, usr};
      10'd13:  PRDATA = {28'd0, dlf};
      10'd14:  PRDATA = {28'd0, aad, sbrk, lcrp, htx};
      10'd15:  PRDATA = {24'd0, adr};
      // 0x40 to 0xFFC are unmapped.
      default: PRDATA = 32'd0;
    endcase
  end

  // Bus bits and FIFO outputs that are intentionally not used.
  wire _unused_ok = &{1'b0, PADDR[31:12], PADDR[1:0], PWDATA[31:8],
                      tx_push_ok_unused, tx_ovw_unused, tx_for_unused,
                      tx_nh_unused, tx_nhf_unused, rx_full_unused,
                      rx_going_empty_unused, rx_flag_or[3]};

endmodule
