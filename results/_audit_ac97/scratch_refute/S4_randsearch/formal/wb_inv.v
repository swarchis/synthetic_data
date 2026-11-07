`define	AC97_REG_SEL		(wb_addr_i[31:29] == 3'h0)
module wb_inv(bad2, bad4, clk, rst,

		wb_data_i, wb_data_o, wb_addr_i, wb_sel_i, wb_we_i, wb_cyc_i,
		wb_stb_i, wb_ack_o, wb_err_o, 

		adr, dout, rf_din, i3_din, i4_din, i6_din,
		rf_we, rf_re, o3_we, o4_we, o6_we, o7_we, o8_we, o9_we,
		i3_re, i4_re, i6_re

		);

input		clk,rst;
output bad2, bad4;
// bad2: mutation activation in 2-valued logic. bad4: any (re, rf_we) pair for which
// re & !rf_we differs from re in 4-valued logic: (1,1), (1,x), (x,1).
assign bad2 = re & rf_we;
assign bad4 = ((re === 1'b1) && (rf_we !== 1'b0)) || ((re !== 1'b0) && (re !== 1'b1) && (rf_we === 1'b1));


// WISHBONE Interface
input	[31:0]	wb_data_i;
output	[31:0]	wb_data_o;
input	[31:0]	wb_addr_i;
input	[3:0]	wb_sel_i;
input		wb_we_i;
input		wb_cyc_i;
input		wb_stb_i;
output		wb_ack_o;
output		wb_err_o;

// Internal Interface
output	[3:0]	adr;
output	[31:0]	dout;
input	[31:0]	rf_din, i3_din, i4_din, i6_din;
output		rf_we;
output		rf_re;
output		o3_we, o4_we, o6_we, o7_we, o8_we, o9_we;
output		i3_re, i4_re, i6_re;

////////////////////////////////////////////////////////////////////
//
// Local Wires
//

reg	[31:0]	wb_data_o;
reg	[31:0]	dout;
reg		wb_ack_o;

reg		rf_we;
reg		o3_we, o4_we, o6_we, o7_we, o8_we, o9_we;
reg		i3_re, i4_re, i6_re;

reg		we1, we2;
wire		we;
reg		re2, re1;
wire		re;

////////////////////////////////////////////////////////////////////
//
// Modules
//

assign adr = wb_addr_i[5:2];

assign wb_err_o = 1'b0;

always @(posedge clk)
	dout <= wb_data_i;

always @(posedge clk)
	case(wb_addr_i[6:2])	// synopsys parallel_case full_case
	   5'he: wb_data_o <= i3_din;
	   5'hf: wb_data_o <= i4_din;
	   5'h10: wb_data_o <= i6_din;
	   default: wb_data_o <= rf_din;
	endcase

always @(posedge clk)
	re1 <= !re2 & wb_cyc_i & wb_stb_i & !wb_we_i & `AC97_REG_SEL;

always @(posedge clk)
	re2 <= re & wb_cyc_i & wb_stb_i & !wb_we_i ;

assign re = re1 & !re2 & wb_cyc_i & wb_stb_i & !wb_we_i;

assign rf_re = re & (wb_addr_i[6:2] < 5'h8);

always @(posedge clk)
	we1 <= !we & wb_cyc_i & wb_stb_i & wb_we_i & `AC97_REG_SEL;

always @(posedge clk)
	we2 <= we1 & wb_cyc_i & wb_stb_i & wb_we_i;

assign we = we1 & !we2 & wb_cyc_i & wb_stb_i & wb_we_i;

always @(posedge clk)
	wb_ack_o <= (re | we) & wb_cyc_i & wb_stb_i & ~wb_ack_o;

always @(posedge clk)
	rf_we <= we & (wb_addr_i[6:2] < 5'h8);

always @(posedge clk)
	o3_we <= we & (wb_addr_i[6:2] == 5'h8);

always @(posedge clk)
	o4_we <= we & (wb_addr_i[6:2] == 5'h9);

always @(posedge clk)
	o6_we <= we & (wb_addr_i[6:2] == 5'ha);

always @(posedge clk)
	o7_we <= we & (wb_addr_i[6:2] == 5'hb);

always @(posedge clk)
	o8_we <= we & (wb_addr_i[6:2] == 5'hc);

always @(posedge clk)
	o9_we <= we & (wb_addr_i[6:2] == 5'hd);

always @(posedge clk)
	i3_re <= re & (wb_addr_i[6:2] == 5'he);

always @(posedge clk)
	i4_re <= re & (wb_addr_i[6:2] == 5'hf);

always @(posedge clk)
	i6_re <= re & (wb_addr_i[6:2] == 5'h10);

endmodule
