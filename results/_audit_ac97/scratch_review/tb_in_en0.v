`timescale 1ns/10ps
// i3 in 20-bit mode. Four frames write S1..S4 (each popped), leaving wp=8, rp=4, word 0 = S1.
// Then ICC is written to 0 so that its ACK cycle is the last cycle with in_valid3_s = 0: en_l is
// still 1, so the write pulse fires in the next cycle with EN = 0. Does it store S5 into word 0?
module tb;
  reg clk_i = 0, rst_i = 1;
  reg [31:0] wb_data_i = 0, wb_addr_i = 0;
  reg [3:0] wb_sel_i = 4'hf;
  reg wb_we_i = 0, wb_cyc_i = 0, wb_stb_i = 0;
  wire [31:0] wb_data_o; wire wb_ack_o, wb_err_o, int_o; wire [8:0] dma_req_o;
  reg [8:0] dma_ack_i = 0;
  wire suspended_o, sync_pad_o, sdata_pad_o, ac97_reset_pad_o_;
  reg bit_clk_pad_i = 0, sdata_pad_i = 0;

  ac97_top dut(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(wb_data_o),
    .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
    .wb_stb_i(wb_stb_i), .wb_ack_o(wb_ack_o), .wb_err_o(wb_err_o), .int_o(int_o),
    .dma_req_o(dma_req_o), .dma_ack_i(dma_ack_i), .suspended_o(suspended_o),
    .bit_clk_pad_i(bit_clk_pad_i), .sync_pad_o(sync_pad_o), .sdata_pad_o(sdata_pad_o),
    .sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(ac97_reset_pad_o_));

  always #5 clk_i = ~clk_i;

  // codec side: bit clock with half period 2 (rising on k%4==0, falling on k%4==2), and data set
  // on k%4==1 from the counter value, so the falling edge at k%4==2 samples it.
  integer k = 0, frame = 0;
  function [19:0] S(input integer f); S = (f * 20'h1357 + 20'h2468) & 20'hfffff; endfunction
  always @(negedge clk_i) begin
    k = k + 1;
    if (k % 4 == 0) bit_clk_pad_i = 1;
    if (k % 4 == 2) bit_clk_pad_i = 0;
    if (k % 4 == 1) begin
      if (dut.u2.cnt == 2) frame = frame + 1;
      if (dut.u2.cnt == 2) sdata_pad_i = 1;                                   // slot 0 bit 15: ready
      else if (dut.u2.cnt >= 58 && dut.u2.cnt <= 77) sdata_pad_i = S(frame) >> (19 - (dut.u2.cnt - 58));
      else sdata_pad_i = 0;
    end
  end

  task wb_xfer(input we, input [31:0] a, input [31:0] d, output integer ackcyc, output [31:0] rdata);
    integer n;
    begin
      wb_cyc_i = 1; wb_stb_i = 1; wb_we_i = we; wb_addr_i = a; wb_data_i = d;
      ackcyc = -1; n = 0; rdata = 32'hx;
      while (ackcyc < 0 && n < 8) begin
        n = n + 1;
        @(posedge clk_i); #1;
        if (wb_ack_o === 1'b1) begin ackcyc = n + 1; rdata = wb_data_o; end
        @(negedge clk_i);
      end
      if (ackcyc > 0) @(negedge clk_i);
      wb_cyc_i = 0; wb_stb_i = 0; wb_we_i = 0; wb_addr_i = 32'h0;
    end
  endtask

  integer c, i; reg [31:0] r;
  initial begin #400000; $display("WATCHDOG t=%0t k=%0d cnt=%0d susp=%b ready=%b g=%b EN=%b fe_r=%b en_l=%b i3_we=%b",
     $time, k, dut.u2.cnt, suspended_o, dut.in_slt0[15], dut.in_valid_s[0], dut.ic0_cfg[0], dut.u14.u6.full_empty_r, dut.u14.u6.en_out_l, dut.i3_we); $finish; end
  always @(negedge clk_i) if (k % 2000 == 0 && 0) $display("dbg t=%0t k=%0d cnt=%0d susp=%b ready=%b slt0=%h g=%b EN=%b fe_r=%b en_l=%b i3_we=%b",
     $time, k, dut.u2.cnt, suspended_o, dut.in_slt0[15], dut.in_slt0, dut.in_valid_s[0], dut.ic0_cfg[0], dut.u14.u6.full_empty_r, dut.u14.u6.en_out_l, dut.i3_we);
  initial begin
    @(negedge clk_i); rst_i = 0;
    repeat (5) @(negedge clk_i);
    rst_i = 1;
    repeat (2500) @(negedge clk_i);                      // a couple of frames
    wb_xfer(1, 32'h0C, 32'h0000_0009, c, r);             // ICC: i3 EN=1, MODE=2 (20-bit), SRS=0
    for (i = 0; i < 4; i = i + 1) begin
      @(negedge clk_i); while (dut.i3_we !== 1'b1) @(negedge clk_i);
      repeat (5) @(negedge clk_i);
      wb_xfer(0, 32'h38, 0, c, r);                       // pop i3
      $display("pop %0d: data=%h  (frame sample %h)  wp=%0d rp=%0d", i, r, S(frame), dut.u9.wp, dut.u9.rp);
    end
    $display("before: wp=%0d rp=%0d mem0=%h en_l=%b full=%b", dut.u9.wp, dut.u9.rp, dut.u9.mem[0], dut.u14.u6.en_out_l, dut.u9.full);
    // start the ICC write one clk before the rising bit edge whose pre-edge count is 78
    @(negedge clk_i); #0.1; while (!(k % 4 == 3 && dut.u2.cnt == 78)) begin @(negedge clk_i); #0.1; end
    $display("launch at t=%0t k=%0d cnt=%0d bclk=%b", $time, k, dut.u2.cnt, bit_clk_pad_i);
    fork
      wb_xfer(1, 32'h0C, 32'h0000_0008, c, r);  // EN=0, MODE stays 2
      begin
        repeat (6) begin
          @(posedge clk_i); #1;
          $display("t=%0t g=%b EN=%b en_l=%b en_l2=%b i3_we=%b wp=%0d rp=%0d mem0=%h dout=%h",
            $time, dut.in_valid_s[0], dut.ic0_cfg[0], dut.u14.u6.en_out_l, dut.u14.u6.en_out_l2,
            dut.i3_we, dut.u9.wp, dut.u9.rp, dut.u9.mem[0], dut.u9.dout);
        end
      end
    join
    $display("frame sample now (S5) = %h", S(frame));
    repeat (3) @(negedge clk_i);
    wb_xfer(0, 32'h38, 0, c, r);
    $display("read word 14 with EN=0: %h   (S1 = old word 0 = %h)", r, S(frame - 4));
    $finish;
  end
endmodule
