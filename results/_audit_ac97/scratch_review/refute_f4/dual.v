`timescale 1ns / 10ps
// Golden ac97_top (ref_*) and the reading-A mutant m_ac97_top (mut_*) on the same inputs.
module dual(
  input clk_i, input rst_i,
  input [31:0] wb_data_i, input [31:0] wb_addr_i, input [3:0] wb_sel_i,
  input wb_we_i, input wb_cyc_i, input wb_stb_i,
  input [8:0] dma_ack_i, input bit_clk_pad_i, input sdata_pad_i,
  output [31:0] ref_wb_data_o, output ref_wb_ack_o, output ref_wb_err_o, output ref_int_o,
  output [8:0] ref_dma_req_o, output ref_suspended_o, output ref_sync_pad_o, output ref_sdata_pad_o,
  output ref_ac97_reset_pad_o_,
  output [31:0] mut_wb_data_o, output mut_wb_ack_o, output mut_wb_err_o, output mut_int_o,
  output [8:0] mut_dma_req_o, output mut_suspended_o, output mut_sync_pad_o, output mut_sdata_pad_o,
  output mut_ac97_reset_pad_o_);
ac97_top g(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(ref_wb_data_o),
  .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
  .wb_stb_i(wb_stb_i), .wb_ack_o(ref_wb_ack_o), .wb_err_o(ref_wb_err_o), .int_o(ref_int_o),
  .dma_req_o(ref_dma_req_o), .dma_ack_i(dma_ack_i), .suspended_o(ref_suspended_o),
  .bit_clk_pad_i(bit_clk_pad_i), .sync_pad_o(ref_sync_pad_o), .sdata_pad_o(ref_sdata_pad_o),
  .sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(ref_ac97_reset_pad_o_));
m_ac97_top m(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(mut_wb_data_o),
  .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
  .wb_stb_i(wb_stb_i), .wb_ack_o(mut_wb_ack_o), .wb_err_o(mut_wb_err_o), .int_o(mut_int_o),
  .dma_req_o(mut_dma_req_o), .dma_ack_i(dma_ack_i), .suspended_o(mut_suspended_o),
  .bit_clk_pad_i(bit_clk_pad_i), .sync_pad_o(mut_sync_pad_o), .sdata_pad_o(mut_sdata_pad_o),
  .sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(mut_ac97_reset_pad_o_));
endmodule
