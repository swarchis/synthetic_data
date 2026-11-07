`timescale 1ns/10ps
// rst_i rises at the same instant as a rising bit clock edge: does the frame counter (reset 255)
// increment at that edge (to 0) or stay 255?  Inputs are applied the way cocotb applies them:
// all at the same falling clk_i edge.
module tb;
  reg clk_i = 0, rst_i = 1;
  reg [31:0] wb_data_i = 0, wb_addr_i = 0;
  reg [3:0] wb_sel_i = 4'hf;
  reg wb_we_i = 0, wb_cyc_i = 0, wb_stb_i = 0;
  wire [31:0] wb_data_o; wire wb_ack_o, wb_err_o, int_o; wire [8:0] dma_req_o;
  reg [8:0] dma_ack_i = 0;
  wire suspended_o, sync_pad_o, sdata_pad_o, ac97_reset_pad_o_;
  reg bit_clk_pad_i = 0, sdata_pad_i = 0;

  ac97_top dut(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(wb_data_o),
    .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
    .wb_stb_i(wb_stb_i), .wb_ack_o(wb_ack_o), .wb_err_o(wb_err_o), .int_o(int_o),
    .dma_req_o(dma_req_o), .dma_ack_i(dma_ack_i), .suspended_o(suspended_o),
    .bit_clk_pad_i(bit_clk_pad_i), .sync_pad_o(sync_pad_o), .sdata_pad_o(sdata_pad_o),
    .sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(ac97_reset_pad_o_));

  always #5 clk_i = ~clk_i;

  integer n;
  initial begin
    // bit clock half period 2 clk_i cycles, toggled on falling clk_i edges
    for (n = 0; n < 40; n = n + 1) begin
      @(negedge clk_i);
      if (n == 3) rst_i = 0;                    // reset starts (not on a bit edge)
      if (n % 2 == 0) begin
        // rising bit clock edge on even n when bit clock is low
        
        if (n == 28 && bit_clk_pad_i == 0) begin
          rst_i = 1; bit_clk_pad_i = 1;             // release AND rising bit edge together
          #0.1 $display("t=%0t release+rise: cnt=%0d (255 = held, 0 = incremented)", $time, dut.u2.cnt);
        end else bit_clk_pad_i = ~bit_clk_pad_i;
      end
      #0.1 $display("t=%0t n=%0d rst=%b bclk=%b cnt=%0d sync=%b", $time, n, rst_i, bit_clk_pad_i, dut.u2.cnt, sync_pad_o);
    end
    $finish;
  end
endmodule
