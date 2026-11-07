`define AC97_SURROUND		1
`define AC97_CENTER		1
`define AC97_LFE		1
`define AC97_SIN		1
`define AC97_MICIN		1
`define	AC97_REG_SEL		(wb_addr_i[31:29] == 3'h0)
`define	AC97_250_PS	6'h31
`define	AC97_RST_DEL	3'h4
`define AC97_RES_SIG	3'h5
`define AC97_SUSP_DET	6'h21
`define AC97_IN_FIFO_DEPTH_4
`define AC97_OUT_FIFO_DEPTH_4
module ac97_rst_m(clk, rst, rst_force, ps_ce, ac97_rst_, cnt_o, ps_cnt_o);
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

output [2:0] cnt_o; output [5:0] ps_cnt_o;
assign cnt_o = cnt; assign ps_cnt_o = ps_cnt;
endmodule
