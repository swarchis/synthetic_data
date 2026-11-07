`timescale 1ns/10ps
// Test D: register read value for bits [4:2] = 7 while the previously selected register changes.
// Read CSR (bit 1 = suspended_o = 0), move the address to word 7 and keep it there, stop the bit clock until
// suspended_o = 1 (CSR bit 1 becomes 1), then read word 7.
module tb;
`include "tb_common.vh"
task hook_ack; begin end endtask

initial begin
  bhalf = 2; bclk_run = 1; sdata_pad_i = 0;
  rst_i = 0;
  repeat (4) @(negedge clk_i);
  rst_i = 1;
  idle(50, 0);
  xfer(0, 32'h0000_0000, 0);
  $display("read word 0 (CSR): %08h  suspended_o=%b", last_rdata, suspended_o);
  idle(1, 32'h1C);                       // address moves to word 7 and stays there
  bclk_run = 0;                          // stop the bit clock
  idle(60, 32'h1C);
  $display("after stopping the bit clock: suspended_o=%b (CSR now reads %08h if selected)", suspended_o, {30'h0, suspended_o, 1'b0});
  xfer(0, 32'h0000_001C, 0);
  $display("read word 7: %08h", last_rdata);
  xfer(0, 32'h0000_0000, 0);
  $display("read word 0 (CSR): %08h", last_rdata);
  xfer(0, 32'h0000_001C, 0);
  $display("read word 7: %08h", last_rdata);
  $finish;
end
endmodule
