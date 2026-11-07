`timescale 1ns/10ps
// Side check: does the CRAC write data (slot 2 bits 19:4 on sdata_pad_o) survive an ordinary reset?
// Spec: "All registers below reset to 0" (CRAC included). Decode slot 2 from sdata_pad_o before and after.
module tb;
`include "../rev2_wb/tb_common.vh"
task hook_ack; begin end endtask
reg [19:0] slot2; integer nb; reg grab; integer frames_seen;
// bit j of a frame is on sdata_pad_o while the frame counter = 2 + j; slot 2 = bits 36..55 -> cnt 38..57
always @(posedge clk_i) if (grab) begin
  if (dut.u2.cnt >= 38 && dut.u2.cnt <= 57 && dut.u2.cnt - 38 == nb) begin
    slot2 = {slot2[18:0], sdata_pad_o}; nb = nb + 1;
  end
end
task get_slot2; begin
  @(negedge clk_i); wait (dut.u2.cnt == 8'd0); @(negedge clk_i);
  slot2 = 0; nb = 0; grab = 1; wait (nb == 20); grab = 0;
end endtask
initial begin
  grab = 0; bhalf = 2; bclk_run = 1; sdata_pad_i = 0;
  rst_i = 0; repeat (4) @(negedge clk_i); rst_i = 1;
  idle(300, 0);
  xfer(1, 32'h10, 32'h0005ABCD);            // CRAC: codec register write, address 5, data 0xABCD
  idle(1500, 0);
  get_slot2; $display("before reset: slot 2 = %05h (bits 19:4 = %04h); crac_dout_r = %04h", slot2, slot2[19:4], dut.u13.crac_dout_r);
  @(negedge clk_i); rst_i = 0; repeat (4) @(negedge clk_i); rst_i = 1;
  idle(50, 0);
  get_slot2; $display("after reset:  slot 2 = %05h (bits 19:4 = %04h); crac_dout_r = %04h; CRAC read = %08h", slot2, slot2[19:4], dut.u13.crac_dout_r, dut.u13.crac);
  $finish;
end
endmodule
