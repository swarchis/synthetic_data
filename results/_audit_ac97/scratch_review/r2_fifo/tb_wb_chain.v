`timescale 1ns/10ps
// Back-to-back writes, each starting in the cycle right after the previous ACK cycle.
module tb;
`include "tb_common.vh"

integer n;
// call at a falling edge = first cycle of the transfer; returns at the falling edge inside the ACK
// cycle (signals still driven), or after 8 cycles without ACK (gives up, like max_hold = 8)
task xfer(input we, input [31:0] a, input [31:0] d, output integer ncyc);
begin
  wb_cyc_i = 1; wb_stb_i = 1; wb_we_i = we; wb_addr_i = a; wb_data_i = d;
  ncyc = 1;
  @(negedge clk_i); ncyc = 2;
  while (!wb_ack_o && ncyc < 8) begin @(negedge clk_i); ncyc = ncyc + 1; end
  if (!wb_ack_o) ncyc = -1;
end
endtask

initial begin
  rst_i = 0; idle(6); rst_i = 1; idle(10);

  $display("Sequence A: selected write, unselected write, selected write (back to back)");
  @(negedge clk_i);
  xfer(1, 32'h0000_0014, 32'h1, n); $display("  W0 sel   INTM<=1 : ACK in cycle %0d", n);
  @(negedge clk_i);
  xfer(1, 32'h2000_0014, 32'h2, n); $display("  W1 unsel INTM<=2 : ACK in cycle %0d", n);
  @(negedge clk_i);
  xfer(1, 32'h0000_0014, 32'h3, n); $display("  W2 sel   INTM<=3 : ACK in cycle %0d", n);
  @(negedge clk_i); wb_cyc_i = 0; wb_stb_i = 0; idle(3);
  wb_read(32'h14); $display("  INTM now = %0h", rd_data);

  idle(5);
  $display("Sequence B: selected write, unselected write, unselected write (back to back)");
  @(negedge clk_i);
  xfer(1, 32'h0000_0014, 32'h4, n); $display("  W0 sel   INTM<=4 : ACK in cycle %0d", n);
  @(negedge clk_i);
  xfer(1, 32'h2000_0014, 32'h5, n); $display("  W1 unsel INTM<=5 : ACK in cycle %0d", n);
  @(negedge clk_i);
  xfer(1, 32'h2000_0014, 32'h6, n); $display("  W2 unsel INTM<=6 : ACK in cycle %0d (-1 = none in 8 cycles)", n);
  @(negedge clk_i); wb_cyc_i = 0; wb_stb_i = 0; idle(3);
  wb_read(32'h14); $display("  INTM now = %0h", rd_data);
  $finish;
end
endmodule
