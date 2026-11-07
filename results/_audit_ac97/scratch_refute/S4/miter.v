// Formal miter: golden ac97_wb_if (g) vs mutant ac97_wb_if_m (m).
// Every input is free every cycle: no Wishbone protocol assumption, no bit-clock rule.
module miter(
  input clk, input rst,
  input [31:0] wb_data_i, input [31:0] wb_addr_i, input [3:0] wb_sel_i,
  input wb_we_i, input wb_cyc_i, input wb_stb_i,
  input [31:0] rf_din, input [31:0] i3_din, input [31:0] i4_din, input [31:0] i6_din,
  output out_diff
);
  wire [31:0] g_wb_data_o, m_wb_data_o, g_dout, m_dout;
  wire [3:0]  g_adr, m_adr;
  wire g_ack, m_ack, g_err, m_err, g_rf_we, m_rf_we, g_rf_re, m_rf_re;
  wire g_o3, m_o3, g_o4, m_o4, g_o6, m_o6, g_o7, m_o7, g_o8, m_o8, g_o9, m_o9;
  wire g_i3, m_i3, g_i4, m_i4, g_i6, m_i6;

  ac97_wb_if g(.clk(clk), .rst(rst), .wb_data_i(wb_data_i), .wb_data_o(g_wb_data_o),
    .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
    .wb_stb_i(wb_stb_i), .wb_ack_o(g_ack), .wb_err_o(g_err), .adr(g_adr), .dout(g_dout),
    .rf_din(rf_din), .i3_din(i3_din), .i4_din(i4_din), .i6_din(i6_din),
    .rf_we(g_rf_we), .rf_re(g_rf_re), .o3_we(g_o3), .o4_we(g_o4), .o6_we(g_o6), .o7_we(g_o7),
    .o8_we(g_o8), .o9_we(g_o9), .i3_re(g_i3), .i4_re(g_i4), .i6_re(g_i6));

  ac97_wb_if_m m(.clk(clk), .rst(rst), .wb_data_i(wb_data_i), .wb_data_o(m_wb_data_o),
    .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
    .wb_stb_i(wb_stb_i), .wb_ack_o(m_ack), .wb_err_o(m_err), .adr(m_adr), .dout(m_dout),
    .rf_din(rf_din), .i3_din(i3_din), .i4_din(i4_din), .i6_din(i6_din),
    .rf_we(m_rf_we), .rf_re(m_rf_re), .o3_we(m_o3), .o4_we(m_o4), .o6_we(m_o6), .o7_we(m_o7),
    .o8_we(m_o8), .o9_we(m_o9), .i3_re(m_i3), .i4_re(m_i4), .i6_re(m_i6));

  assign out_diff =
    {g_wb_data_o, g_dout, g_adr, g_ack, g_err, g_rf_we, g_rf_re, g_o3, g_o4, g_o6, g_o7, g_o8, g_o9, g_i3, g_i4, g_i6} !=
    {m_wb_data_o, m_dout, m_adr, m_ack, m_err, m_rf_we, m_rf_re, m_o3, m_o4, m_o6, m_o7, m_o8, m_o9, m_i3, m_i4, m_i6};
endmodule
