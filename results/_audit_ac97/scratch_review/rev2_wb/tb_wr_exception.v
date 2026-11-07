`timescale 1ns/10ps
// Test B: write after an UNSELECTED write that was accepted through the "write right after a write's ACK" exception.
module tb;
`include "tb_common.vh"

task show(input [8*24-1:0] name);
  begin
    if (last_ack < 0) $display("%0s: started cycle %0d, NO ACK within %0d steps", name, last_start, MAXH);
    else $display("%0s: started cycle %0d, ACK in cycle %0d -> transfer cycle #%0d", name, last_start, last_ack, last_ack - last_start + 1);
  end
endtask

initial begin
  bclk_run = 0;
  rst_i = 0;
  repeat (4) @(negedge clk_i);
  rst_i = 1;
  idle(3, 0);

  $display("--- sequence 1: W1 selected, W2 unselected (accepted), W3 unselected, all back to back");
  xfer(1, 32'h0000_0014, 32'h0);       show("W1 sel   INTM");
  xfer(1, 32'h2000_0014, 32'h0);       show("W2 unsel INTM");
  xfer(1, 32'h2000_0014, 32'h0);       show("W3 unsel INTM");
  idle(3, 0);

  $display("--- sequence 2: W1 selected, W2 unselected (accepted), W3 selected, all back to back");
  xfer(1, 32'h0000_0014, 32'h0);       show("W1 sel   INTM");
  xfer(1, 32'h2000_0014, 32'h0);       show("W2 unsel INTM");
  xfer(1, 32'h0000_0014, 32'h0);       show("W3 sel   INTM");
  idle(3, 0);

  $display("--- sequence 3 (reference): W1 selected, W2 selected, W3 selected, back to back");
  xfer(1, 32'h0000_0014, 32'h0);       show("W1 sel");
  xfer(1, 32'h0000_0014, 32'h0);       show("W2 sel");
  xfer(1, 32'h2000_0014, 32'h0);       show("W3 unsel");
  idle(3, 0);
  $finish;
end
task hook_ack; begin end endtask
endmodule
