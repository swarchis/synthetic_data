// Miter: golden ac97_cra vs cra_model (semantic model of mutant S5), all inputs free, power-up
// state free. async2sync models the active-low async resets with rst constant between clk
// rising edges (legal: rst changes only at falling edges). Once any posedge has seen rst=0:
//   every register except rdd1 is equal, and rdd1 is equal or crac_rd is 0 (then rdd1 is unused);
//   all outputs are equal.
// dbg = {crac_wr, crac_rd, crac_rd_done, crac_din[15:0], crac_we_r, valid_r, rdd1, rdd2, rdd3}
module miter(input clk, input rst, input crac_we, input [31:0] crac_out, input valid, input [19:0] in_slt2);
  wire [15:0] g_din, m_din;
  wire g_wrd, m_wrd, g_rdd, m_rdd, g_cv, m_cv, g_wr, m_wr;
  wire [19:0] g_s1, m_s1, g_s2, m_s2;
  wire [23:0] gd, md;

  ac97_cra G(.clk(clk), .rst(rst), .dbg(gd), .crac_we(crac_we), .crac_din(g_din), .crac_out(crac_out),
             .crac_wr_done(g_wrd), .crac_rd_done(g_rdd), .valid(valid), .out_slt1(g_s1),
             .out_slt2(g_s2), .in_slt2(in_slt2), .crac_valid(g_cv), .crac_wr(g_wr));
  cra_model M(.clk(clk), .rst(rst), .dbg(md), .crac_we(crac_we), .crac_din(m_din), .crac_out(crac_out),
             .crac_wr_done(m_wrd), .crac_rd_done(m_rdd), .valid(valid), .out_slt1(m_s1),
             .out_slt2(m_s2), .in_slt2(in_slt2), .crac_valid(m_cv), .crac_wr(m_wr));

  wire g_rdd1 = gd[2], m_rdd1 = md[2], g_crac_rd = gd[22];
  wire [23:0] keep = 24'hFFFFFB;          // all state bits except rdd1

  reg seen = 1'b0;
  always @(posedge clk) if (!rst) seen <= 1'b1;

  always @* begin
    if (seen) begin
      assert((gd & keep) == (md & keep));
      assert((g_rdd1 == m_rdd1) || !g_crac_rd);
      assert({g_din, g_wrd, g_rdd, g_s1, g_s2, g_cv, g_wr} == {m_din, m_wrd, m_rdd, m_s1, m_s2, m_cv, m_wr});
    end
  end
endmodule
