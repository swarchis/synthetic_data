`timescale 1ns / 10ps
// Check: is the CRAC write data (slot 2 bits 19:4 on sdata_pad_o) reset by rst_i?
module tb;
reg clk_i = 0, rst_i = 0;
reg [31:0] wb_data_i = 0, wb_addr_i = 0;
reg [3:0] wb_sel_i = 4'hf;
reg wb_we_i = 0, wb_cyc_i = 0, wb_stb_i = 0;
wire [31:0] wb_data_o;
wire wb_ack_o, wb_err_o, int_o, suspended_o, sync_pad_o, sdata_pad_o, ac97_reset_pad_o_;
wire [8:0] dma_req_o;
reg [8:0] dma_ack_i = 0;
reg bit_clk_pad_i = 0, sdata_pad_i = 0;

ac97_top dut(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(wb_data_o),
  .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
  .wb_stb_i(wb_stb_i), .wb_ack_o(wb_ack_o), .wb_err_o(wb_err_o), .int_o(int_o),
  .dma_req_o(dma_req_o), .dma_ack_i(dma_ack_i), .suspended_o(suspended_o),
  .bit_clk_pad_i(bit_clk_pad_i), .sync_pad_o(sync_pad_o), .sdata_pad_o(sdata_pad_o),
  .sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(ac97_reset_pad_o_));

always #5 clk_i = ~clk_i;
// bit clock: toggles on clk_i falling edges every 2 clk cycles
integer bc = 0;
always @(negedge clk_i) begin bc = bc + 1; if (bc == 2) begin bc = 0; bit_clk_pad_i <= ~bit_clk_pad_i; end end

// frame alignment from ports only: frame counter value tracked from sync_pad_o rising edge
// spec: sync_beat = (c <= 15) -> sync rises when counter becomes 1; bit j on sdata while counter = 2 + j
integer cnt = -1000; reg sync_d = 0;
reg [15:0] slot2; integer frame = 0;
always @(posedge bit_clk_pad_i) begin
  #1;
  if (sync_pad_o && !sync_d) cnt = 1; else cnt = cnt + 1;
  sync_d = sync_pad_o;
end
always @(negedge bit_clk_pad_i) begin
  if (cnt >= 38 && cnt <= 53) slot2 = {slot2[14:0], sdata_pad_o};
  if (cnt == 53) begin
    frame = frame + 1;
    $display("t=%0t frame %0d: slot2[19:4] on sdata_pad_o = %h  (internal crac_dout_r=%h, rst_i=%b)", $time, frame, slot2, dut.u13.crac_dout_r, rst_i);
  end
end

task wb_write(input [31:0] a, input [31:0] d);
  begin
    @(negedge clk_i); wb_cyc_i = 1; wb_stb_i = 1; wb_we_i = 1; wb_addr_i = a; wb_data_i = d;
    @(posedge clk_i); while (!wb_ack_o) @(posedge clk_i);
    @(negedge clk_i); wb_cyc_i = 0; wb_stb_i = 0; wb_we_i = 0;
  end
endtask

initial begin
  repeat (4) @(negedge clk_i);
  rst_i = 1;
  // wait two frames after power-up reset (no CRAC write yet)
  wait (frame == 2);
  wb_write(32'h10, 32'h0012ABCD);   // CRAC write: bit31=0 (codec write), addr 0x12, data 0xABCD
  wait (frame == 4);
  // 2-cycle reset pulse
  @(negedge clk_i); rst_i = 0; repeat (2) @(negedge clk_i); rst_i = 1;
  $display("t=%0t reset pulse done; crac_r=%h crac_dout_r=%h", $time, dut.u13.crac_r, dut.u13.crac_dout_r);
  wait (frame == 7);
  $finish;
end
endmodule
