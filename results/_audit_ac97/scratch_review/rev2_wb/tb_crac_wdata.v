`timescale 1ns/10ps
// Test A: is the CRAC write data (bits [15:0], sent in output slot 2) reset by rst_i?
// Captures transmitted frames from sdata_pad_o (frame counter used only to align bit numbers).
module tb;
`include "tb_common.vh"

reg [255:0] frame; integer nframes = 0;
reg capture = 0;
// bit j of a frame is on sdata_pad_o while the frame counter equals 2 + j; sample at falling bit clock edges
always @(negedge bit_clk_pad_i) begin
  if (dut.u2.cnt >= 2 && dut.u2.cnt <= 255) frame[255 - (dut.u2.cnt - 2)] = sdata_pad_o;
  if (dut.u2.cnt == 1 && capture) begin
    // the previous frame is complete: bits 0..253 captured (counter 2..255)
    $display("t=%0t frame %0d: slot0=%04h slot1=%05h slot2=%05h (rst_i=%b)", $time, nframes,
             frame[255:240], frame[239:220], frame[219:200], rst_i);
    nframes = nframes + 1;
  end
end

initial begin
  bhalf = 2; bclk_run = 1; sdata_pad_i = 0;
  rst_i = 0;
  repeat (4) @(negedge clk_i);
  rst_i = 1;
  idle(3, 0);
  // codec register WRITE: bit31 = 0, address 0x12, data 0xABCD
  xfer(1, 32'h0000_0010, 32'h0012_ABCD);
  $display("CRAC write ACKed in cycle %0d", last_ack);
  idle(1, 0);
  capture = 1;
  idle(2500, 0);       // a couple of frames (frame = 256 bit clocks = 1024 clk cycles)
  $display("--- reset (rst_i = 0 for 2 cycles), no CRAC write afterwards");
  rst_i = 0;
  idle(2, 0);
  rst_i = 1;
  idle(3500, 0);
  // read CRAC through Wishbone too
  xfer(0, 32'h0000_0010, 0);
  $display("CRAC read after reset: wb_data_o in ACK cycle = %08h", last_rdata);
  $finish;
end
task hook_ack; begin end endtask
endmodule
