`timescale 1ns/10ps
// Test C: a CSR write (bit 0 = 1, cold reset request) whose ACK cycle is cut by a 1-cycle rst_i pulse.
// MODE 0: like the hidden checker's master: at the reset it switches to its first init write (word 1 = OCC0).
// MODE 1: the master keeps holding the CSR write through the ACK cycle (address 0).
// MODE 2: no CSR write at all (reference: plain 1-cycle reset at the same time).
// Prints the cycle in which ac97_reset_pad_o_ rises after the reset.
module tb;
`include "tb_common.vh"

integer MODE;
integer rst_cyc = -1, rise_cyc = -1;
reg prev_pad = 0;
always @(negedge clk_i) begin
  if (rst_cyc >= 0 && rise_cyc < 0 && ac97_reset_pad_o_ === 1'b1 && prev_pad === 1'b0) rise_cyc = cyc_n;
  prev_pad = ac97_reset_pad_o_;
end

task hook_ack;   // runs at the falling edge inside the ACK cycle
  begin
    rst_cyc = cyc_n;
    rst_i = 0;
    if (MODE == 0) begin wb_cyc_i = 1; wb_stb_i = 1; wb_we_i = 1; wb_addr_i = 32'h4; wb_data_i = 32'd84214017; end
    // MODE 1: keep holding the CSR write
    @(negedge clk_i);
    rst_i = 1;
    if (MODE == 1) begin wb_cyc_i = 0; wb_stb_i = 0; wb_we_i = 0; wb_addr_i = 0; end
  end
endtask

initial begin
  if (!$value$plusargs("MODE=%d", MODE)) MODE = 0;
  bhalf = 2; bclk_run = 1; sdata_pad_i = 0;
  rst_i = 0;
  repeat (4) @(negedge clk_i);
  rst_i = 1;
  idle(400, 0);                         // let the power-up codec reset finish
  if (MODE == 2) begin
    // same timing as the other modes: 3 cycles of idle instead of the write, then the reset pulse
    idle(2, 0);
    rst_cyc = cyc_n; rst_i = 0; @(negedge clk_i); rst_i = 1;
  end else begin
    xfer_hook(1, 32'h0000_0000, 32'h1);   // CSR write, bit 0 = 1
  end
  idle(400, 0);
  $display("MODE %0d: reset asserted at the falling edge in cycle %0d; ac97_reset_pad_o_ rose in cycle %0d (+%0d)",
           MODE, rst_cyc, rise_cyc, rise_cyc - rst_cyc);
  $finish;
end
endmodule
