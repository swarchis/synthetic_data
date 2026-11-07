`timescale 1ns/10ps
// F5 check: golden ac97_top (G) and a copy whose input FIFO stores are gated by EN (M) run in
// lockstep on the same legal stimulus. i3 in 20-bit mode, SRS = 0, codec ready = 1, a new slot 3
// value every frame. Four samples are written and popped (wp = 8, rp = 4, word 0 = first sample).
// Then ICC is written to 0x08 (EN = 0, MODE = 2), launched OFF clk_i cycles after the falling edge
// one cycle before the rising bit clock edge whose pre-edge count is 78 (OFF = 0: the finding's timing).
module tb_f5;
  reg clk_i = 1'b0, rst_i = 1'b0;
  reg [31:0] wb_data_i = 32'h0, wb_addr_i = 32'h0;
  reg [3:0]  wb_sel_i = 4'hf;
  reg wb_we_i = 1'b0, wb_cyc_i = 1'b0, wb_stb_i = 1'b0;
  reg [8:0] dma_ack_i = 9'h0;
  reg bit_clk_pad_i = 1'b0, sdata_pad_i = 1'b0;

  wire [31:0] g_dat, m_dat; wire [8:0] g_dreq, m_dreq;
  wire g_ack, g_err, g_int, g_susp, g_sync, g_sdo, g_crst;
  wire m_ack, m_err, m_int, m_susp, m_sync, m_sdo, m_crst;

  ac97_top G(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(g_dat),
    .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
    .wb_stb_i(wb_stb_i), .wb_ack_o(g_ack), .wb_err_o(g_err), .int_o(g_int),
    .dma_req_o(g_dreq), .dma_ack_i(dma_ack_i), .suspended_o(g_susp),
    .bit_clk_pad_i(bit_clk_pad_i), .sync_pad_o(g_sync), .sdata_pad_o(g_sdo),
    .sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(g_crst));

  m_ac97_top M(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(m_dat),
    .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
    .wb_stb_i(wb_stb_i), .wb_ack_o(m_ack), .wb_err_o(m_err), .int_o(m_int),
    .dma_req_o(m_dreq), .dma_ack_i(dma_ack_i), .suspended_o(m_susp),
    .bit_clk_pad_i(bit_clk_pad_i), .sync_pad_o(m_sync), .sdata_pad_o(m_sdo),
    .sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(m_crst));

  always #5 clk_i = ~clk_i;   // rising at 5,15,25..; falling at 10,20,30..

  // codec: bit clock half period = 2 clk_i cycles, edges only on clk_i falling edges.
  // Data is changed one clk_i cycle after each rising bit edge (never at a bit clock edge).
  integer ph = 0, frame = 0;
  function [19:0] S(input integer f); S = (f * 20'h0f0f3 + 20'h12345) & 20'hfffff; endfunction
  always @(negedge clk_i) begin
    ph = ph + 1;
    if (ph % 4 == 0) bit_clk_pad_i = 1'b1;
    else if (ph % 4 == 2) bit_clk_pad_i = 1'b0;
    else if (ph % 4 == 1) begin
      // G.u2.cnt now is the count at the coming falling edge; frame bit j is sampled at count 2+j
      if (G.u2.cnt == 8'd2) frame = frame + 1;
      if (G.u2.cnt == 8'd2) sdata_pad_i = 1'b1;                          // slot 0 bit 15: codec ready
      else if (G.u2.cnt >= 8'd58 && G.u2.cnt <= 8'd77) sdata_pad_i = S(frame) >> (77 - G.u2.cnt); // slot 3
      else sdata_pad_i = 1'b0;
    end
  end

  // lockstep comparison of every top-level output, every clk_i cycle
  integer nmis = 0; reg cmp_on = 1'b0;
  always @(posedge clk_i) begin
    #2;
    if (cmp_on && ({g_dat, g_ack, g_err, g_int, g_dreq, g_susp, g_sync, g_sdo, g_crst} !==
                   {m_dat, m_ack, m_err, m_int, m_dreq, m_susp, m_sync, m_sdo, m_crst})) begin
      nmis = nmis + 1;
      if (nmis <= 3) $display("  PORT MISMATCH t=%0t adr=%h: wb_data_o G=%h M=%h  ack G=%b M=%b  int G=%b M=%b dreq G=%h M=%h",
          $time, wb_addr_i, g_dat, m_dat, g_ack, m_ack, g_int, m_int, g_dreq, m_dreq);
    end
  end

  // trace of the i3 handshake/FIFO around the EN=0 write
  reg trace = 1'b0; integer en0_pulses = 0;
  always @(posedge clk_i) begin
    #1;
    if (trace) $display("  t=%0t g=%b EN=%b en_l=%b en_l2=%b i3_we=%b | G wp=%0d rp=%0d mem0=%h dout=%h | M wp=%0d rp=%0d mem0=%h dout=%h",
      $time, G.in_valid_s[0], G.ic0_cfg[0], G.u14.u6.en_out_l, G.u14.u6.en_out_l2, G.i3_we,
      G.u9.wp, G.u9.rp, G.u9.mem[0], G.u9.dout, M.u9.wp, M.u9.rp, M.u9.mem[0], M.u9.dout);
  end
  always @(negedge clk_i) if (G.i3_we === 1'b1 && G.ic0_cfg[0] === 1'b0) en0_pulses = en0_pulses + 1;

  // hold-until-ACK master: assert after a falling edge, keep everything until the edge ending the
  // ACK cycle, drop at the next falling edge
  task xfer(input we, input [31:0] adr, input [31:0] dat, output [31:0] g_rd, output [31:0] m_rd);
    reg done;
    begin
      wb_cyc_i = 1; wb_stb_i = 1; wb_we_i = we; wb_addr_i = adr; wb_data_i = dat;
      done = 0;
      while (!done) begin
        @(posedge clk_i); #1;
        if (g_ack === 1'b1) begin done = 1; g_rd = g_dat; m_rd = m_dat; end
        @(negedge clk_i);
      end
      @(negedge clk_i);
      wb_cyc_i = 0; wb_stb_i = 0; wb_we_i = 0; wb_addr_i = 32'h0; wb_data_i = 32'h0;
    end
  endtask

  reg [31:0] gr, mr; integer i, off, n;
  initial begin
    if (!$value$plusargs("OFF=%d", off)) off = 0;
    repeat (6) @(negedge clk_i);
    rst_i = 1'b1;
    repeat (2100) @(negedge clk_i);
    cmp_on = 1'b1;
    xfer(1, 32'h0C, 32'h0000_0009, gr, mr);       // ICC: i3 EN=1, SRS=0, MODE=2
    for (i = 0; i < 4; i = i + 1) begin
      @(negedge clk_i); while (G.i3_we !== 1'b1) @(negedge clk_i);
      repeat (4) @(negedge clk_i);
      xfer(0, 32'h38, 32'h0, gr, mr);             // pop i3 (word 14)
      $display("pop %0d: G=%h M=%h (this frame's sample %h)", i, gr, mr, S(frame));
    end
    $display("before: G wp=%0d rp=%0d mem0=%h en_l=%b full=%b | M wp=%0d rp=%0d mem0=%h",
      G.u9.wp, G.u9.rp, G.u9.mem[0], G.u14.u6.en_out_l, G.u9.full, M.u9.wp, M.u9.rp, M.u9.mem[0]);
    // reference point R: falling edge with ph%4==3 and count 78 (next falling edge has the rising
    // bit edge whose pre-edge count is 78). Base point = R - 8 cycles (ph%4==3, count 76).
    @(negedge clk_i); #0.1;
    while (!(ph % 4 == 3 && G.u2.cnt == 8'd76)) begin @(negedge clk_i); #0.1; end
    for (n = 0; n < 8 + off; n = n + 1) begin @(negedge clk_i); #0.1; end
    $display("OFF=%0d launch t=%0t ph%%4=%0d cnt=%0d bclk=%b frame sample %h", off, $time, ph % 4, G.u2.cnt, bit_clk_pad_i, S(frame));
    trace = 1'b1;
    xfer(1, 32'h0C, 32'h0000_0008, gr, mr);       // ICC: i3 EN=0, MODE=2
    repeat (4) @(negedge clk_i);
    trace = 1'b0;
    repeat (3) @(negedge clk_i);
    xfer(0, 32'h38, 32'h0, gr, mr);               // read word 14 while EN = 0
    $display("RESULT OFF=%0d: EN=0 write pulses=%0d  word14 read with EN=0: G=%h M=%h  port mismatches=%0d",
      off, en0_pulses, gr, mr, nmis);
    $finish;
  end
  initial begin #3000000; $display("WATCHDOG"); $finish; end
endmodule
