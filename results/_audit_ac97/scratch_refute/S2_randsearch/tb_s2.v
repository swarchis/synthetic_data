`timescale 1ns/10ps
// Side-by-side golden (ac97_top) vs mutant (MUT_ac97_top) bench for mutant S2.
// All inputs change only at clk_i falling edges. The Wishbone master holds CYC/STB/WE/ADR/DAT
// from the start of a transfer through the cycle in which it sees ACK (golden ACK, like the harness).
// bit_clk_pad_i toggles at clk_i falling edges, each level held HALF full clk_i periods (HALF >= 1).
// Stimulus: reset 4 cycles, write ICC = 0x100 (i4: EN=1, SRS=0, MODE=0, TH=0), INTM = 1<<25,
// then pops of word 15 (0x3C, the i4 FIFO) with optional random idle gaps. No MODE=3, no later reset.
module tb;
reg clk_i = 0;
always #5 clk_i = ~clk_i;

reg rst_i = 0;
reg [31:0] wb_data_i = 0, wb_addr_i = 0;
reg [3:0] wb_sel_i = 0;
reg wb_we_i = 0, wb_cyc_i = 0, wb_stb_i = 0;
reg [8:0] dma_ack_i = 0;
reg bit_clk_pad_i = 0, sdata_pad_i = 1;

wire [31:0] g_wb_data_o, m_wb_data_o;
wire g_wb_ack_o, m_wb_ack_o, g_wb_err_o, m_wb_err_o, g_int_o, m_int_o;
wire [8:0] g_dma_req_o, m_dma_req_o;
wire g_suspended_o, m_suspended_o, g_sync_pad_o, m_sync_pad_o, g_sdata_pad_o, m_sdata_pad_o;
wire g_ac97_reset_pad_o_, m_ac97_reset_pad_o_;

ac97_top g(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(g_wb_data_o),
	.wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
	.wb_stb_i(wb_stb_i), .wb_ack_o(g_wb_ack_o), .wb_err_o(g_wb_err_o), .int_o(g_int_o),
	.dma_req_o(g_dma_req_o), .dma_ack_i(dma_ack_i), .suspended_o(g_suspended_o),
	.bit_clk_pad_i(bit_clk_pad_i), .sync_pad_o(g_sync_pad_o), .sdata_pad_o(g_sdata_pad_o),
	.sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(g_ac97_reset_pad_o_));

MUT_ac97_top m(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(m_wb_data_o),
	.wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
	.wb_stb_i(wb_stb_i), .wb_ack_o(m_wb_ack_o), .wb_err_o(m_wb_err_o), .int_o(m_int_o),
	.dma_req_o(m_dma_req_o), .dma_ack_i(dma_ack_i), .suspended_o(m_suspended_o),
	.bit_clk_pad_i(bit_clk_pad_i), .sync_pad_o(m_sync_pad_o), .sdata_pad_o(m_sdata_pad_o),
	.sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(m_ac97_reset_pad_o_));

// ---- parameters (plusargs) ----
integer HALF, MAXCYC, IDLE_PCT, SEED, TRACE;
initial begin
	if (!$value$plusargs("HALF=%d", HALF)) HALF = 1;
	if (!$value$plusargs("MAXCYC=%d", MAXCYC)) MAXCYC = 40000;
	if (!$value$plusargs("IDLE_PCT=%d", IDLE_PCT)) IDLE_PCT = 0;
	if (!$value$plusargs("SEED=%d", SEED)) SEED = 1;
	if (!$value$plusargs("TRACE=%d", TRACE)) TRACE = 1;
	if (HALF < 1) HALF = 1;
end

// ---- output comparison (only after reset done, skip golden X/Z like the harness) ----
integer cycle = 0;
reg started = 0;
reg mismatch_seen = 0;
task cmp1(input [255:0] name, input [31:0] gv, input [31:0] mv, input integer w);
	reg [31:0] mask;
	begin
		mask = (w == 32) ? 32'hffffffff : ((32'h1 << w) - 1);
		if (((gv & mask) ^ (gv & mask)) === 0) begin   // golden fully defined
			if ((gv & mask) !== (mv & mask) && !mismatch_seen) begin
				mismatch_seen = 1;
				$display("MISMATCH cycle %0d: output %0s mutant=%h golden=%h (wb_addr_i=%0d cyc=%b stb=%b we=%b)",
					cycle, name, mv & mask, gv & mask, wb_addr_i, wb_cyc_i, wb_stb_i, wb_we_i);
			end
		end
	end
endtask

// ---- golden internal trace ring ----
reg [8*200-1:0] ring [0:63];
reg [8*200-1:0] line;
integer rp_ = 0, k, n;
reg setseen = 0;
integer set_cycle = -1;

// ---- stimulus state ----
integer bc_left = 0;
reg active = 0;
integer held = 0;
integer reset_left = 4;
integer init_idx = 0;
integer idle_left = 0;
integer pops = 0, writes4 = 0;

always @(negedge clk_i) begin
	// 1) compare outputs as they are now (state after the last rising edge)
	if (started) begin
		cmp1("wb_data_o", g_wb_data_o, m_wb_data_o, 32);
		cmp1("wb_ack_o", g_wb_ack_o, m_wb_ack_o, 1);
		cmp1("wb_err_o", g_wb_err_o, m_wb_err_o, 1);
		cmp1("int_o", g_int_o, m_int_o, 1);
		cmp1("dma_req_o", g_dma_req_o, m_dma_req_o, 9);
		cmp1("suspended_o", g_suspended_o, m_suspended_o, 1);
		cmp1("sync_pad_o", g_sync_pad_o, m_sync_pad_o, 1);
		cmp1("sdata_pad_o", g_sdata_pad_o, m_sdata_pad_o, 1);
		cmp1("ac97_reset_pad_o_", g_ac97_reset_pad_o_, m_ac97_reset_pad_o_, 1);
	end
	// 2) golden internal trace for this cycle (values valid between the last rising edge and the next)
	$sformat(line, "cyc %6d g4=%b fe_r=%b en_l=%b en_l2=%b we4=%b re4=%b wp=%2d rp=%d fill=%d full=%b empty=%b int_set=%b ints25 g/m=%b/%b int_o g/m=%b/%b adr=%0d cyc/stb/we=%b%b%b ack=%b",
		cycle, g.in_valid_s[1], g.u14.u7.full_empty_r, g.u14.u7.en_out_l, g.u14.u7.en_out_l2,
		g.i4_we, g.i4_re, g.u10.wp, g.u10.rp, (g.u10.wp[3:1] - g.u10.rp) & 3'h7, g.u10.full, g.u10.empty,
		g.u24.int_set, g.u13.ints_r[25], m.u13.ints_r[25], g_int_o, m_int_o,
		wb_addr_i, wb_cyc_i, wb_stb_i, wb_we_i, g_wb_ack_o);
	ring[rp_ % 64] = line;
	rp_ = rp_ + 1;
	if (g.i4_we === 1'b1) writes4 = writes4 + 1;
	if (g.i4_re === 1'b1) pops = pops + 1;
	if (!setseen && g.u24.int_set[2] === 1'b1) begin
		setseen = 1; set_cycle = cycle;
		$display("GOLDEN ic1_int_set[2] (i4 overrun source) is 1 at cycle %0d (writes4=%0d pops=%0d)", cycle, writes4, pops);
		if (TRACE) begin
			n = (rp_ < 40) ? rp_ : 40;
			for (k = rp_ - n; k < rp_; k = k + 1) $display("  %0s", ring[k % 64]);
		end
	end

	// 3) drive inputs for the next cycle (all changes happen here, at the falling edge)
	// bit clock
	bc_left = bc_left - 1;
	if (bc_left <= 0) begin bit_clk_pad_i = ~bit_clk_pad_i; bc_left = HALF; end
	wb_sel_i = $random(SEED);
	// reset
	if (reset_left > 0) begin
		rst_i = 0; reset_left = reset_left - 1;
		wb_cyc_i = 0; wb_stb_i = 0; active = 0;
		if (reset_left == 0) started = 1;   // compare from the cycle after the reset cycles
	end else begin
		rst_i = 1;
		// Wishbone master (hold until golden ACK seen, like the harness's "ack" mode)
		if (active) begin
			held = held + 1;
			if (g_wb_ack_o === 1'b1 || held >= 8) active = 0;   // this cycle is the ACK cycle: keep driving
		end else if (idle_left > 0) begin
			idle_left = idle_left - 1;
			wb_cyc_i = 0; wb_stb_i = 0; wb_we_i = $random(SEED); wb_addr_i = 60; wb_data_i = $random(SEED);
		end else begin
			if (init_idx == 0) begin wb_we_i = 1; wb_addr_i = 32'h0c; wb_data_i = 32'h00000100; init_idx = 1; end
			else if (init_idx == 1) begin wb_we_i = 1; wb_addr_i = 32'h14; wb_data_i = 32'h02000000; init_idx = 2; end
			else begin wb_we_i = 0; wb_addr_i = 32'h3c; wb_data_i = $random(SEED); end
			wb_cyc_i = 1; wb_stb_i = 1; active = 1; held = 0;
			if (init_idx == 2 && IDLE_PCT > 0 && ({$random(SEED)} % 100) < IDLE_PCT)
				idle_left = 1 + ({$random(SEED)} % 7);   // idle cycles after this transfer
		end
	end
	cycle = cycle + 1;
	if (cycle >= MAXCYC || (mismatch_seen && set_cycle >= 0 && cycle > set_cycle + 50)) begin
		$display("END cycle=%0d mismatch=%0d golden_set_cycle=%0d writes4=%0d pops=%0d", cycle, mismatch_seen, set_cycle, writes4, pops);
		$finish;
	end
end
endmodule
