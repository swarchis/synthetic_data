`timescale 1ns/10ps
// Does the CRAC write data (slot 2 bits 19:4) reset to 0 as "All registers below reset to 0" says?
module tb;
`include "tb_common.vh"

always @(frame_done) begin
  $display("cyc %0d frame %0d: tag=%h slot1=%h slot2=%h  (rst_i=%b)", cyc, nframes, fslot0(fbits),
           fslot(fbits, 1), fslot(fbits, 2), rst_i);
end

initial begin
  rst_i = 0; idle(6); rst_i = 1;
  idle(40);
  // CRAC write command: bit31 = 0 (write), address 0x12, data 0xABCD
  wb_write(32'h10, 32'h0012ABCD);
  $display("cyc %0d: CRAC written", cyc);
  wait (nframes == 3);
  idle(10);
  rst_i = 0; $display("cyc %0d: reset asserted", cyc);
  idle(4);
  rst_i = 1; $display("cyc %0d: reset released", cyc);
  wb_read(32'h10); $display("cyc %0d: CRAC read back = %h", cyc, rd_data);
  wait (nframes == 7);
  $finish;
end
endmodule
