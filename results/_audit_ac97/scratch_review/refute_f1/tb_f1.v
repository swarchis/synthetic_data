`timescale 1ns/1ps
// F1 refutation check: does CRAC write data [15:0] reset to 0 (spec "All registers below reset to 0")?
// clk_i: rise at 5+10k, fall at 10k. bit clock toggles at 20k (half period = 2 clk_i cycles),
// so bit clock edges fall on clk_i falling edges only. All inputs driven at clk_i falling edges.
module tb;
reg clk_i = 0, rst_i = 0;
reg [31:0] wb_data_i = 0, wb_addr_i = 0;
reg [3:0] wb_sel_i = 4'hf;
reg wb_we_i = 0, wb_cyc_i = 0, wb_stb_i = 0;
reg [8:0] dma_ack_i = 0;
reg bit_clk_pad_i = 0, sdata_pad_i = 0;
wire [31:0] wb_data_o; wire wb_ack_o, wb_err_o, int_o, suspended_o, sync_pad_o, sdata_pad_o, ac97_reset_pad_o_;
wire [8:0] dma_req_o;

ac97_top dut(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(wb_data_o),
  .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
  .wb_stb_i(wb_stb_i), .wb_ack_o(wb_ack_o), .wb_err_o(wb_err_o), .int_o(int_o),
  .dma_req_o(dma_req_o), .dma_ack_i(dma_ack_i), .suspended_o(suspended_o),
  .bit_clk_pad_i(bit_clk_pad_i), .sync_pad_o(sync_pad_o), .sdata_pad_o(sdata_pad_o),
  .sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(ac97_reset_pad_o_));

always #5 clk_i = ~clk_i;
always #20 bit_clk_pad_i = ~bit_clk_pad_i;   // rising at 20+40k, falling at 40k

// ---- port-level frame capture, aligned with sync_pad_o only
reg [255:0] fbits; integer j = -2; reg prev_sync = 0; integer nfr = 0;
always @(negedge bit_clk_pad_i) begin
  if (sync_pad_o === 1'b1 && prev_sync !== 1'b1) j = -1;          // counter = 1 now
  else if (j >= -1) begin
    j = j + 1;
    fbits[255 - j] = sdata_pad_o;                                  // bit j of the frame
    if (j == 0 && dut.u2.cnt !== 8'd2) $display("ALIGN ERROR cnt=%0d", dut.u2.cnt);
    if (j == 55) begin
      nfr = nfr + 1;
      $display("t=%0t frame%0d rst_i=%b slot0=%h slot1=%h slot2=%h  (internal crac_dout_r=%h crac_r=%h)",
        $time, nfr, rst_i, fbits[255:240], fbits[239:220], fbits[219:200],
        dut.u13.crac_dout_r, dut.u13.crac_r);
      j = -2;
    end
  end
  prev_sync = sync_pad_o;
end

task wb_write(input [31:0] a, input [31:0] d);
begin
  @(negedge clk_i);
  wb_addr_i <= a; wb_data_i <= d; wb_we_i <= 1; wb_cyc_i <= 1; wb_stb_i <= 1;
  @(negedge clk_i);
  while (wb_ack_o !== 1'b1) @(negedge clk_i);
  wb_we_i <= 0; wb_cyc_i <= 0; wb_stb_i <= 0;
end
endtask

task wb_read(input [31:0] a, output [31:0] d);
begin
  @(negedge clk_i);
  wb_addr_i <= a; wb_we_i <= 0; wb_cyc_i <= 1; wb_stb_i <= 1;
  @(negedge clk_i);
  while (wb_ack_o !== 1'b1) @(negedge clk_i);
  d = wb_data_o;
  wb_cyc_i <= 0; wb_stb_i <= 0;
end
endtask

// assert/release reset only at clk_i falling edges with no bit clock edge (t = 10 mod 20)
task safe_edge; begin @(negedge clk_i); while (($time % 20) != 10) @(negedge clk_i); end endtask

task wait_frames(input integer n); integer s; begin s = nfr; while (nfr < s + n) @(negedge clk_i); end endtask

reg [31:0] rd;
initial begin
  // (a) power-up reset, no CRAC write
  #50 rst_i = 1;                          // t=50 is a clk_i falling edge with no bit clock edge
  $display("--- (a) power-up, no CRAC write");
  wait_frames(2);
  wb_read(32'h10, rd); $display("CRAC read after power-up = %h", rd);
  // (b) write CRAC = 0x0012ABCD, then reset
  $display("--- (b) write CRAC=0x0012ABCD");
  wb_write(32'h10, 32'h0012ABCD);
  wait_frames(2);
  safe_edge; rst_i <= 0; repeat (3) @(negedge clk_i); safe_edge; rst_i <= 1;
  $display("--- reset pulse done at t=%0t", $time);
  wb_read(32'h10, rd); $display("CRAC read after reset = %h", rd);
  wait_frames(2);
  // (c) CRAC write while rst_i = 0
  $display("--- (c) CRAC write 0x00005678 while rst_i = 0");
  safe_edge; rst_i <= 0;
  wb_write(32'h10, 32'h00005678);
  repeat (2) @(negedge clk_i); safe_edge; rst_i <= 1;
  wb_read(32'h10, rd); $display("CRAC read after (c) = %h", rd);
  wait_frames(2);
  $finish;
end
initial #2000000 begin $display("TIMEOUT"); $finish; end
endmodule
