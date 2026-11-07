`default_nettype wire
module diff_top (
  input wire  clk_i,
  input wire  rst_i,
  input wire [31:0] wb_data_i,
  output wire [31:0] dut_wb_data_o,
  output wire [31:0] ref_wb_data_o,
  input wire [31:0] wb_addr_i,
  input wire [3:0] wb_sel_i,
  input wire  wb_we_i,
  input wire  wb_cyc_i,
  input wire  wb_stb_i,
  output wire  dut_wb_ack_o,
  output wire  ref_wb_ack_o,
  output wire  dut_wb_err_o,
  output wire  ref_wb_err_o,
  output wire  dut_int_o,
  output wire  ref_int_o,
  output wire [8:0] dut_dma_req_o,
  output wire [8:0] ref_dma_req_o,
  input wire [8:0] dma_ack_i,
  output wire  dut_suspended_o,
  output wire  ref_suspended_o,
  input wire  bit_clk_pad_i,
  output wire  dut_sync_pad_o,
  output wire  ref_sync_pad_o,
  output wire  dut_sdata_pad_o,
  output wire  ref_sdata_pad_o,
  input wire  sdata_pad_i,
  output wire  dut_ac97_reset_pad_o_,
  output wire  ref_ac97_reset_pad_o_
);
  ac97_top u_dut (.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(dut_wb_data_o), .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i), .wb_stb_i(wb_stb_i), .wb_ack_o(dut_wb_ack_o), .wb_err_o(dut_wb_err_o), .int_o(dut_int_o), .dma_req_o(dut_dma_req_o), .dma_ack_i(dma_ack_i), .suspended_o(dut_suspended_o), .bit_clk_pad_i(bit_clk_pad_i), .sync_pad_o(dut_sync_pad_o), .sdata_pad_o(dut_sdata_pad_o), .sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(dut_ac97_reset_pad_o_));
  ac97_top__ref u_ref (.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(ref_wb_data_o), .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i), .wb_stb_i(wb_stb_i), .wb_ack_o(ref_wb_ack_o), .wb_err_o(ref_wb_err_o), .int_o(ref_int_o), .dma_req_o(ref_dma_req_o), .dma_ack_i(dma_ack_i), .suspended_o(ref_suspended_o), .bit_clk_pad_i(bit_clk_pad_i), .sync_pad_o(ref_sync_pad_o), .sdata_pad_o(ref_sdata_pad_o), .sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(ref_ac97_reset_pad_o_));
endmodule
