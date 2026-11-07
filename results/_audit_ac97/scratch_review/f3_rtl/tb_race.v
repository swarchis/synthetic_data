// rst_i released at t=45ns, the same instant as a rising bit clock edge and a falling clk_i edge.
// Variants differ only in how the testbench writes the two inputs (define one of V1..V5).
`timescale 1ns/1ps
module tb;
  reg clk_i, rst_i, bclk, sdi;
  reg [31:0] wdat, wadr; reg [3:0] wsel; reg wwe, wcyc, wstb; reg [8:0] dack;
  wire [31:0] wb_data_o; wire wb_ack_o, wb_err_o, int_o, susp, sync, sdo, crst; wire [8:0] dreq;
  ac97_top dut(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wdat), .wb_data_o(wb_data_o), .wb_addr_i(wadr),
    .wb_sel_i(wsel), .wb_we_i(wwe), .wb_cyc_i(wcyc), .wb_stb_i(wstb), .wb_ack_o(wb_ack_o), .wb_err_o(wb_err_o),
    .int_o(int_o), .dma_req_o(dreq), .dma_ack_i(dack), .suspended_o(susp), .bit_clk_pad_i(bclk),
    .sync_pad_o(sync), .sdata_pad_o(sdo), .sdata_pad_i(sdi), .ac97_reset_pad_o_(crst));
  initial begin
    clk_i = 1; rst_i = 0; bclk = 0; sdi = 0; wdat = 0; wadr = 0; wsel = 0; wwe = 0; wcyc = 0; wstb = 0; dack = 0;
  end
  always #5 clk_i = ~clk_i;            // falls at 5, 15, 25, 35, 45, ...
`ifdef V1  // bit clock and reset in one negedge block, blocking, reset first
  always @(negedge clk_i) begin if ($time >= 45) rst_i = 1; bclk = ~bclk; end
`elsif V2  // one negedge block, both nonblocking (they update together in the NBA region)
  always @(negedge clk_i) begin if ($time >= 45) rst_i <= 1; bclk <= ~bclk; end
`elsif V3  // separate processes, both blocking
  always @(negedge clk_i) bclk = ~bclk;
  initial #45 rst_i = 1;
`elsif V4  // bit clock blocking, reset nonblocking (synchronous-style stimulus)
  always @(negedge clk_i) bclk = ~bclk;
  always @(negedge clk_i) if ($time >= 45) rst_i <= 1;
`elsif V5  // bit clock nonblocking, reset blocking
  always @(negedge clk_i) bclk <= ~bclk;
  always @(negedge clk_i) if ($time >= 45) rst_i = 1;
`endif
  initial begin
    #44.5 $display("t=44.5 bclk=%b rst_i=%b cnt=%0d", bclk, rst_i, dut.u2.cnt);
    #1    $display("t=45.5 bclk=%b rst_i=%b cnt=%0d   <- right after the coinciding edge", bclk, rst_i, dut.u2.cnt);
    #20   $display("t=65.5 bclk=%b rst_i=%b cnt=%0d", bclk, rst_i, dut.u2.cnt);
    $finish;
  end
endmodule
