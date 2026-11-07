`timescale 1ns/10ps
// Test C2: a CRAC write whose ACK cycle is cut by a 1-cycle rst_i pulse.
// MODE 0: checker-like master switches to its init write (word 1) at the reset.
// MODE 1: master keeps holding the CRAC write (word 4) through the ACK cycle.
// Afterwards: read INTS twice, 3 frames later (bit 1 = codec register write done).
module tb;
`include "tb_common.vh"

integer MODE;
task hook_ack;
  begin
    rst_i = 0;
    if (MODE == 0) begin wb_cyc_i = 1; wb_stb_i = 1; wb_we_i = 1; wb_addr_i = 32'h4; wb_data_i = 32'd84214017; end
    @(negedge clk_i);
    rst_i = 1;
    if (MODE == 1) begin wb_cyc_i = 0; wb_stb_i = 0; wb_we_i = 0; wb_addr_i = 0; end
  end
endtask

integer crac_wr_seen = 0;
always @(posedge clk_i) if (dut.u15.crac_wr === 1'b1) crac_wr_seen = crac_wr_seen + 1;

initial begin
  if (!$value$plusargs("MODE=%d", MODE)) MODE = 0;
  bhalf = 2; bclk_run = 1; sdata_pad_i = 0;
  rst_i = 0;
  repeat (4) @(negedge clk_i);
  rst_i = 1;
  idle(300, 0);
  xfer(0, 32'h18, 0);                    // clear INTS
  idle(5, 0);
  crac_wr_seen = 0;
  xfer_hook(1, 32'h0000_0010, 32'h0005_1234);   // CRAC: codec register write, address 5, data 0x1234
  idle(3500, 0);
  xfer(0, 32'h18, 0);
  $display("MODE %0d: cycles with crac_wr=1 after the reset: %0d; INTS read 3 frames later = %08h (bit 1 = write done)",
           MODE, crac_wr_seen, last_rdata);
  $finish;
end
endmodule
