
module miter_inv(input clk, input rst, input rst_force);
  wire ps_g, r_g, ps_m, r_m;
  wire [2:0] c_g, c_m;
  wire [5:0] p_g, p_m;
  ac97_rst_g g(.clk(clk), .rst(rst), .rst_force(rst_force), .ps_ce(ps_g), .ac97_rst_(r_g), .cnt_o(c_g), .ps_cnt_o(p_g));
  ac97_rst_m m(.clk(clk), .rst(rst), .rst_force(rst_force), .ps_ce(ps_m), .ac97_rst_(r_m), .cnt_o(c_m), .ps_cnt_o(p_m));
  always @* begin
    assert (ps_g == ps_m);
    assert (r_g == r_m);
    assert ((p_g == p_m) && (c_m == (3'd0 - c_g)));
  end
endmodule

module miter_out(input clk, input rst, input rst_force);
  wire ps_g, r_g, ps_m, r_m;
  wire [2:0] c_g, c_m;
  wire [5:0] p_g, p_m;
  ac97_rst_g g(.clk(clk), .rst(rst), .rst_force(rst_force), .ps_ce(ps_g), .ac97_rst_(r_g), .cnt_o(c_g), .ps_cnt_o(p_g));
  ac97_rst_m m(.clk(clk), .rst(rst), .rst_force(rst_force), .ps_ce(ps_m), .ac97_rst_(r_m), .cnt_o(c_m), .ps_cnt_o(p_m));
  always @* begin
    assert (ps_g == ps_m);
    assert (r_g == r_m);
    
  end
endmodule
