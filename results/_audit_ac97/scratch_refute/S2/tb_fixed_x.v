`timescale 1ns/10ps
// Golden (ac97_top) vs mutant (ac97_top_mut) side by side, identical inputs.
// Timing mirrors scripts/diff_test.py: clk_i period 10 ns starting high, every input
// changes only at clk_i falling edges, outputs compared every cycle after reset.
// Plusargs: +H=<bit clock half period in clk_i cycles> +OFF=<start of final pop, relative
// to the predicted rise of in_valid4_s> +NPRE=<pops right after the first i4 write>
module tb;
reg clk_i = 1'b1;
reg rst_i;                       // X until iteration 0, like the cocotb harness
reg [31:0] wb_data_i = 0, wb_addr_i = 0;
reg [3:0]  wb_sel_i = 0;
reg wb_we_i = 0, wb_cyc_i = 0, wb_stb_i = 0;
reg [8:0]  dma_ack_i = 0;
reg bit_clk_pad_i = 1'b0;
reg sdata_pad_i = 1'b0;

wire [31:0] g_dat, m_dat;
wire g_ack, m_ack, g_err, m_err, g_int, m_int, g_susp, m_susp;
wire g_sync, m_sync, g_sdo, m_sdo, g_crst, m_crst;
wire [8:0] g_dreq, m_dreq;

ac97_top g(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(g_dat),
  .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
  .wb_stb_i(wb_stb_i), .wb_ack_o(g_ack), .wb_err_o(g_err), .int_o(g_int), .dma_req_o(g_dreq),
  .dma_ack_i(dma_ack_i), .suspended_o(g_susp), .bit_clk_pad_i(bit_clk_pad_i),
  .sync_pad_o(g_sync), .sdata_pad_o(g_sdo), .sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(g_crst));
ac97_top_mut m(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(m_dat),
  .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
  .wb_stb_i(wb_stb_i), .wb_ack_o(m_ack), .wb_err_o(m_err), .int_o(m_int), .dma_req_o(m_dreq),
  .dma_ack_i(dma_ack_i), .suspended_o(m_susp), .bit_clk_pad_i(bit_clk_pad_i),
  .sync_pad_o(m_sync), .sdata_pad_o(m_sdo), .sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(m_crst));

always #5 clk_i = ~clk_i;

integer it = -1;          // iteration = clk_i cycle index (inputs set at its falling edge)
integer H, OFF, NPRE, RC, half_left, k0_last, k0_first_write, mism, trace_lo, trace_hi;
reg prev_iv;

// ---- one clk_i falling edge: free-running inputs (reset, bit clock, sdata) ----
task tick;
begin
  @(negedge clk_i);
  it = it + 1;
  rst_i = (it < RC) ? 1'b0 : 1'b1;
  half_left = half_left - 1;                 // same rule as drivers.py "clock"
  if (half_left <= 0) begin bit_clk_pad_i = ~bit_clk_pad_i; half_left = H; end
  sdata_pad_i = 1'b1;                        // codec ready + all tags, every slot all ones
  wb_sel_i = 4'hf;
  if (prev_iv === 1'b0 && g.in_valid_s[1] === 1'b1) k0_last = it;
  prev_iv = g.in_valid_s[1];
end
endtask

task idle_cycle;
begin tick; wb_cyc_i = 0; wb_stb_i = 0; wb_we_i = 0; end
endtask

// a transfer held until ACK is seen (the ACK cycle is its last cycle)
task wb_xfer(input we, input [31:0] adr, input [31:0] dat, output [31:0] rdat);
  integer held;
begin
  tick; wb_cyc_i = 1; wb_stb_i = 1; wb_we_i = we; wb_addr_i = adr; wb_data_i = dat;
  held = 0;
  begin : hold
    forever begin
      tick; held = held + 1;
      if (g_ack === 1'b1) begin rdat = g_dat; disable hold; end
      if (held >= 12) begin rdat = 32'hdeadbeef; disable hold; end
    end
  end
end
endtask

// ---- compare every top-level output each cycle after reset (2 ns after the falling edge) ----
integer xcount = 0;
always @(negedge clk_i) begin
  #3;
  if (it >= 20 && ^{g.in_valid_s[1], g.u14.u7.full_empty_r, g.u14.u7.en_out_l, g.u14.u7.en_out_l2, g.i4_we, g.i4_re,
                    g.u10.wp, g.u10.rp, g.u10.full, g.u24.int_set, g.u13.ints_r, g_int, m.u24.int_set, m.u13.ints_r, m_int} === 1'bx) begin
    xcount = xcount + 1;
    if (xcount < 5) $display("X on i4 path at cycle %0d", it);
  end
  if (it >= 402 && it <= 410)
    $display("f1 cyc %0d iv4_s=%b fe_r=%b en_l=%b en_l2=%b i4_we=%b wp=%0d rp=%0d full=%b", it, g.in_valid_s[1],
      g.u14.u7.full_empty_r, g.u14.u7.en_out_l, g.u14.u7.en_out_l2, g.i4_we, g.u10.wp, g.u10.rp, g.u10.full);
  if (it == 1440) $display("X-watch: %0d cycles with X on the i4 path after cycle 20", xcount);
end
always @(negedge clk_i) begin
  #2;
  if (it >= RC && mism < 5) begin
    if ({g_dat,g_ack,g_err,g_int,g_dreq,g_susp,g_sync,g_sdo,g_crst} !==
        {m_dat,m_ack,m_err,m_int,m_dreq,m_susp,m_sync,m_sdo,m_crst}) begin
      mism = mism + 1;
      $display("MISMATCH cycle %0d: int_o g=%b m=%b  wb_data_o g=%h m=%h  wb_ack_o g=%b m=%b  dma_req g=%h m=%h",
               it, g_int, m_int, g_dat, m_dat, g_ack, m_ack, g_dreq, m_dreq);
    end
  end
  if (it >= trace_lo && it <= trace_hi)
    $display("cyc %0d bclk=%b iv4_s=%b | fe_r=%b en_l=%b en_l2=%b i4_we=%b i4_re=%b | wp=%0d rp=%0d n=%0d full=%b | ovr_src g=%b m=%b | INTS[25] g=%b m=%b | int_o g=%b m=%b",
      it, bit_clk_pad_i, g.in_valid_s[1], g.u14.u7.full_empty_r, g.u14.u7.en_out_l, g.u14.u7.en_out_l2,
      g.i4_we, g.i4_re, g.u10.wp, g.u10.rp, (g.u10.wp[3:1] - g.u10.rp) & 3'h7, g.u10.full,
      g.u24.int_set[2], m.u24.int_set[2], g.u13.ints_r[25], m.u13.ints_r[25], g_int, m_int);
end

reg [31:0] rd;
integer i, target;
// Fixed schedule, identical to the diff.json "sequences" script (which starts in iteration RC-1 = 4):
//   idle 96 | write ICC | write INTM | idle N2 | 4 pops of 0x3C | idle N3 | pop 0x3C | idle 20 | read INTS | idle
task idle_until(input integer t); begin while (it < t - 1) idle_cycle; end endtask
initial begin
  if (!$value$plusargs("H=%d", H)) H = 2;
  if (!$value$plusargs("OFF=%d", OFF)) OFF = -5;
  RC = 5; half_left = 0; mism = 0; k0_last = -1; prev_iv = 1'bx; trace_lo = 1418; trace_hi = 1440;
  idle_until(100);                                  // ICC enabled only after in_valid4_s is a known 0
  wb_xfer(1, 32'h0C, 32'h00000900, rd);             // 100..102  ICC: i4 EN=1, SRS=0, MODE=2
  wb_xfer(1, 32'h14, 32'h02000000, rd);             // 103..104  INTM: bit 25 only
  $display("config done at cycle %0d", it);
  idle_until(420);                                  // frame 1 write lands at 407 (n: 0 -> 1)
  $display("k0 of frame 1 = %0d", k0_last);
  for (i = 0; i < 4; i = i + 1) wb_xfer(0, 32'h3C, 0, rd);   // 420..431: n 1->0->7->6->5
  idle_until(1430 + OFF);
  $display("final pop starts at %0d (OFF %0d)", it + 1, OFF);
  wb_xfer(0, 32'h3C, 0, rd);
  $display("k0 of frame 2 = %0d", k0_last);
  repeat (20) idle_cycle;
  wb_xfer(0, 32'h18, 0, rd);
  $display("INTS read (golden view) = %h at cycle %0d", rd, it);
  repeat (5) idle_cycle;
  $display("END cycle %0d mismatches=%0d", it, mism);
  $finish;
end
endmodule
