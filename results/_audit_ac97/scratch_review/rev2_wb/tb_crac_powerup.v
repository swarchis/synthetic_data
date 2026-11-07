`timescale 1ns/10ps
// Test A2: CRAC write data after the power-up reset, with no CRAC write at all.
module tb;
`include "tb_common.vh"

reg [255:0] frame; integer nframes = 0;
always @(negedge bit_clk_pad_i) begin
  if (dut.u2.cnt >= 2 && dut.u2.cnt <= 255) frame[255 - (dut.u2.cnt - 2)] = sdata_pad_o;
  if (dut.u2.cnt == 1) begin
    $display("t=%0t frame %0d: slot0=%04h slot1=%05h slot2=%05h", $time, nframes,
             frame[255:240], frame[239:220], frame[219:200]);
    nframes = nframes + 1;
  end
end

initial begin
  bhalf = 2; bclk_run = 1; sdata_pad_i = 0;
  rst_i = 0;
  repeat (4) @(negedge clk_i);
  rst_i = 1;
  idle(3000, 0);
  $finish;
end
task hook_ack; begin end endtask
endmodule
