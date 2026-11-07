`define	AC97_250_PS	6'h31
`define	AC97_RST_DEL	3'h4
module ac97_rst_g(clk, rst, rst_force, ps_ce, ac97_rst_, cnt_o, ps_cnt_o);
output [2:0] cnt_o;
output [5:0] ps_cnt_o;
input		clk, rst;
input		rst_force;
output		ps_ce;
output		ac97_rst_;

reg		ac97_rst_;
reg	[2:0]	cnt;
wire		ce;
wire		to;
reg	[5:0]	ps_cnt;
wire		ps_ce;

always @(posedge clk or negedge rst)
	if(!rst)	ac97_rst_ <= 0;
	else
	if(rst_force)	ac97_rst_ <= 0;
	else
	if(to)		ac97_rst_ <= 1;

assign to = (cnt == `AC97_RST_DEL);

always @(posedge clk or negedge rst)
	if(!rst)	cnt <= 0;
	else
	if(rst_force)	cnt <= 0;
	else
	if(ce)		cnt <= cnt + 1;

assign ce = ps_ce & (cnt != `AC97_RST_DEL);

always @(posedge clk or negedge rst)
	if(!rst)		ps_cnt <= 0;
	else
	if(ps_ce | rst_force)	ps_cnt <= 0;
	else			ps_cnt <= ps_cnt + 1;

assign ps_ce = (ps_cnt == `AC97_250_PS);

assign cnt_o = cnt;
assign ps_cnt_o = ps_cnt;
endmodule
module ac97_rst_m(clk, rst, rst_force, ps_ce, ac97_rst_, cnt_o, ps_cnt_o);
output [2:0] cnt_o;
output [5:0] ps_cnt_o;
input		clk, rst;
input		rst_force;
output		ps_ce;
output		ac97_rst_;

reg		ac97_rst_;
reg	[2:0]	cnt;
wire		ce;
wire		to;
reg	[5:0]	ps_cnt;
wire		ps_ce;

always @(posedge clk or negedge rst)
	if(!rst)	ac97_rst_ <= 0;
	else
	if(rst_force)	ac97_rst_ <= 0;
	else
	if(to)		ac97_rst_ <= 1;

assign to = (cnt == `AC97_RST_DEL);

always @(posedge clk or negedge rst)
	if(!rst)	cnt <= 0;
	else
	if(rst_force)	cnt <= 0;
	else
	if(ce)		cnt <= cnt - 1;

assign ce = ps_ce & (cnt != `AC97_RST_DEL);

always @(posedge clk or negedge rst)
	if(!rst)		ps_cnt <= 0;
	else
	if(ps_ce | rst_force)	ps_cnt <= 0;
	else			ps_cnt <= ps_cnt + 1;

assign ps_ce = (ps_cnt == `AC97_250_PS);

assign cnt_o = cnt;
assign ps_cnt_o = ps_cnt;
endmodule
module miter(input clk, input rst, input rst_force, output ok, output inv);
  wire psg, psm, rg, rm;
  wire [2:0] cg, cm;
  wire [5:0] pg, pm;
  ac97_rst_g g(.clk(clk), .rst(rst), .rst_force(rst_force), .ps_ce(psg), .ac97_rst_(rg), .cnt_o(cg), .ps_cnt_o(pg));
  ac97_rst_m m(.clk(clk), .rst(rst), .rst_force(rst_force), .ps_ce(psm), .ac97_rst_(rm), .cnt_o(cm), .ps_cnt_o(pm));
  assign ok  = (psg == psm) && (rg == rm);
  assign inv = ok && (cm == 3'd0 - cg) && (pm == pg);
endmodule
