`timescale 1ns/10ps
// S5 random-search testbench: golden (ac97_top_G) and mutant (ac97_top_M) side by side,
// identical legal stimulus, every top-level output compared after every clk_i edge.
// Coverage counters track the S5 infection (reset asserted while rdd1=1, so the mutant's
// rdd1 survives reset) and the propagation attempt (first clk_i edge after release with
// stale rdd1=1 and valid_pe=1, where the mutant takes the "crac_rd <= 0" branch).
module tb;
reg clk_i = 1'b0;
reg rst_i = 1'b0;
reg [31:0] wb_data_i = 0, wb_addr_i = 0;
reg [3:0]  wb_sel_i = 0;
reg wb_we_i = 0, wb_cyc_i = 0, wb_stb_i = 0;
reg [8:0]  dma_ack_i = 0;
reg bit_clk_pad_i = 1'b0;
reg sdata_pad_i = 1'b0;

wire [31:0] g_wb_data_o, m_wb_data_o;
wire g_wb_ack_o, m_wb_ack_o, g_wb_err_o, m_wb_err_o, g_int_o, m_int_o;
wire [8:0] g_dma_req_o, m_dma_req_o;
wire g_susp, m_susp, g_sync, m_sync, g_sdo, m_sdo, g_arst, m_arst;

ac97_top_G g(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(g_wb_data_o),
  .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
  .wb_stb_i(wb_stb_i), .wb_ack_o(g_wb_ack_o), .wb_err_o(g_wb_err_o), .int_o(g_int_o),
  .dma_req_o(g_dma_req_o), .dma_ack_i(dma_ack_i), .suspended_o(g_susp),
  .bit_clk_pad_i(bit_clk_pad_i), .sync_pad_o(g_sync), .sdata_pad_o(g_sdo),
  .sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(g_arst));
ac97_top_M m(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(m_wb_data_o),
  .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
  .wb_stb_i(wb_stb_i), .wb_ack_o(m_wb_ack_o), .wb_err_o(m_wb_err_o), .int_o(m_int_o),
  .dma_req_o(m_dma_req_o), .dma_ack_i(dma_ack_i), .suspended_o(m_susp),
  .bit_clk_pad_i(bit_clk_pad_i), .sync_pad_o(m_sync), .sdata_pad_o(m_sdo),
  .sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(m_arst));

always #5 clk_i = ~clk_i;

// ---------------- knobs (plusargs) ----------------
integer SEED, NCYC, INIT_RST;
integer RST_PPM, RST_MAX, TGT_PPM, SMART_PCT, SMART_CAP;
integer HLO, HHI, RETIME_PPM, STOP_PPM, STOP_LO, STOP_HI;
integer SD_PPM, DMA_PPM, IDLE_PPM, MAXHOLD, UNSEL_W, ABANDON;
integer W_RDCMD, W_WRCMD, W_INTS, W_CRACRD, W_INTM, W_CSR, W_CFG, W_PUSH, W_POP, W_RDANY, W_IGN;
integer STOPFIRST, VERBOSE;

// ---------------- PRNG ----------------
reg [63:0] rs;
reg [31:0] rv;
task rnd; begin
  rs = rs ^ (rs >> 12); rs = rs ^ (rs << 25); rs = rs ^ (rs >> 27);
  rv = (rs * 64'h2545F4914F6CDD1D) >> 32;
end endtask
reg hit;
task chance(input integer ppm); begin rnd; hit = ((rv % 1000000) < ppm); end endtask
integer uv;
task urange(input integer lo, input integer hi); begin rnd; uv = lo + (rv % (hi - lo + 1)); end endtask

// ---------------- state ----------------
integer cyc;
reg started = 1'b0;
reg in_rst; integer rst_age, rst_len; reg smart; reg first_after_rel = 1'b0;
integer bc_half, bc_left, bc_stopped;
reg wb_active; integer wb_held;

// counters
integer n_rst = 0, n_rst_tgt = 0, n_rst_rdd1 = 0, n_rst_crac_rd = 0, n_rst_rdd23 = 0;
integer n_rel = 0, n_rel_inf = 0, n_prop = 0, n_prop_set = 0, n_rel_vpe = 0;
integer n_persist = 0, n_int_diff = 0, n_mis = 0;
integer n_rdcmd = 0, n_rd_done = 0, n_wr_done = 0, n_ack = 0, n_susp_cyc = 0, n_rel_crac_rd = 0;

task fix_cfg_byte(inout [7:0] b); begin if (b[3:2] == 2'b11) b[3] = 1'b0; end endtask

reg [31:0] d; reg [7:0] b0, b1, b2, b3; integer tot, pick;
task new_transfer; begin
  wb_cyc_i = 1; wb_stb_i = 1; wb_active = 1; wb_held = 0;
  rnd; d = rv;
  tot = W_RDCMD + W_WRCMD + W_INTS + W_CRACRD + W_INTM + W_CSR + W_CFG + W_PUSH + W_POP + W_RDANY + W_IGN + UNSEL_W;
  rnd; pick = rv % tot;
  if (pick < W_RDCMD) begin                      // codec register READ command
    wb_we_i = 1; wb_addr_i = 32'h10; d[31] = 1'b1; wb_data_i = d; n_rdcmd = n_rdcmd + 1;
  end else if (pick < W_RDCMD + W_WRCMD) begin   // codec register WRITE command
    wb_we_i = 1; wb_addr_i = 32'h10; d[31] = 1'b0; wb_data_i = d;
  end else if (pick < W_RDCMD + W_WRCMD + W_INTS) begin   // read INTS (clears it)
    wb_we_i = 0; wb_addr_i = 32'h18; wb_data_i = d;
  end else if (pick < W_RDCMD + W_WRCMD + W_INTS + W_CRACRD) begin  // read CRAC
    wb_we_i = 0; wb_addr_i = 32'h10; wb_data_i = d;
  end else if (pick < W_RDCMD + W_WRCMD + W_INTS + W_CRACRD + W_INTM) begin  // write INTM
    wb_we_i = 1; wb_addr_i = 32'h14; wb_data_i = d;
  end else if (pick < W_RDCMD + W_WRCMD + W_INTS + W_CRACRD + W_INTM + W_CSR) begin  // write CSR
    wb_we_i = 1; wb_addr_i = 32'h00; rnd; wb_data_i = {d[31:2], rv[1:0]};
  end else if (pick < W_RDCMD + W_WRCMD + W_INTS + W_CRACRD + W_INTM + W_CSR + W_CFG) begin  // channel config, never MODE=3
    wb_we_i = 1; rnd;
    {b3, b2, b1, b0} = d;
    fix_cfg_byte(b0); fix_cfg_byte(b1); fix_cfg_byte(b2); fix_cfg_byte(b3);
    wb_data_i = {b3, b2, b1, b0};
    wb_addr_i = (rv % 3 == 0) ? 32'h04 : (rv % 3 == 1) ? 32'h08 : 32'h0c;
  end else if (pick < W_RDCMD + W_WRCMD + W_INTS + W_CRACRD + W_INTM + W_CSR + W_CFG + W_PUSH) begin  // output FIFO push
    wb_we_i = 1; rnd; wb_addr_i = 32'h20 + 4 * (rv % 6); wb_data_i = d;
  end else if (pick < W_RDCMD + W_WRCMD + W_INTS + W_CRACRD + W_INTM + W_CSR + W_CFG + W_PUSH + W_POP) begin  // input FIFO pop
    wb_we_i = 0; rnd; wb_addr_i = 32'h38 + 4 * (rv % 3); wb_data_i = d;
  end else if (pick < W_RDCMD + W_WRCMD + W_INTS + W_CRACRD + W_INTM + W_CSR + W_CFG + W_PUSH + W_POP + W_RDANY) begin  // read any word
    wb_we_i = 0; rnd; wb_addr_i = 4 * (rv % 32); wb_data_i = d;
  end else if (pick < W_RDCMD + W_WRCMD + W_INTS + W_CRACRD + W_INTM + W_CSR + W_CFG + W_PUSH + W_POP + W_RDANY + W_IGN) begin  // ignored words
    wb_we_i = 1; rnd; wb_addr_i = (rv[0]) ? 32'h18 + 4 * (rv[4:1] % 2) : 32'h44 + 4 * (rv[8:4] % 15); wb_data_i = d;
  end else begin                                  // unselected (never ACKed; aborted at MAXHOLD)
    wb_we_i = d[0]; rnd; wb_addr_i = {rv[31:29] | 3'b001, rv[28:2], 2'b00}; wb_data_i = d;
  end
  // ignored address bits [28:7] and [1:0] sometimes set
  rnd; if (rv[3:0] == 0) begin wb_addr_i[28:7] = rv[31:10]; end
  rnd; if (rv[3:0] == 0) begin wb_addr_i[1:0] = rv[1:0]; end
end endtask

task drive_wb; begin
  if (wb_active) begin
    wb_held = wb_held + 1;
    if (g_wb_ack_o === 1'b1 || wb_held >= MAXHOLD) wb_active = 0;   // ACK cycle: hold this cycle, done after
  end else begin
    chance(IDLE_PPM);
    if (hit) begin
      rnd; wb_cyc_i = rv[0]; wb_stb_i = rv[0] ? 1'b0 : rv[1]; wb_we_i = rv[2];
      rnd; wb_addr_i = 4 * (rv % 32); rnd; wb_data_i = rv;
    end else new_transfer;
  end
end endtask

task drive_bitclk; begin
  if (bc_stopped > 0) bc_stopped = bc_stopped - 1;
  else begin
    chance(STOP_PPM);
    if (hit) begin urange(STOP_LO, STOP_HI); bc_stopped = uv; end
    else begin
      chance(RETIME_PPM);
      if (hit) begin urange(HLO, HHI); bc_half = uv; end
      bc_left = bc_left - 1;
      if (bc_left <= 0) begin bit_clk_pad_i = ~bit_clk_pad_i; bc_left = bc_half; end
    end
  end
end endtask

task drive_rst; begin
  if (in_rst) begin
    rst_age = rst_age + 1;
    if ((!smart && rst_age >= rst_len) ||
        (smart && ((g.u15.valid_pe === 1'b1) || rst_age >= SMART_CAP))) begin
      in_rst = 0; rst_i = 1'b1; first_after_rel = 1'b1; n_rel = n_rel + 1;
      if (VERBOSE) $display("RST_RELEASE cyc=%0d age=%0d smart=%b valid_pe=%b m.rdd1=%b", cyc, rst_age, smart, g.u15.valid_pe, m.u15.rdd1);
      if (smart && g.u15.valid_pe === 1'b1) n_rel_vpe = n_rel_vpe + 1;
    end
  end else if (started) begin
    chance(RST_PPM);
    if (!hit && g.u15.rdd1 === 1'b1) begin chance(TGT_PPM); if (hit) n_rst_tgt = n_rst_tgt + 1; end
    if (hit) begin
      n_rst = n_rst + 1;
      if (g.u15.rdd1 === 1'b1) n_rst_rdd1 = n_rst_rdd1 + 1;
      if (g.u15.crac_rd === 1'b1) n_rst_crac_rd = n_rst_crac_rd + 1;
      if (g.u15.rdd2 === 1'b1 || g.u15.rdd3 === 1'b1) n_rst_rdd23 = n_rst_rdd23 + 1;
      if (VERBOSE) $display("RST_ASSERT cyc=%0d rdd1=%b crac_rd=%b rdd2=%b rdd3=%b valid_s=%b", cyc, g.u15.rdd1, g.u15.crac_rd, g.u15.rdd2, g.u15.rdd3, g.u15.valid);
      in_rst = 1; rst_i = 1'b0; rst_age = 0;
      rnd; smart = ((rv % 100) < SMART_PCT);
      rnd; rst_len = (rv[1:0] != 0) ? 1 + rv[2] : 1 + ((rv >> 3) % RST_MAX);
      if (ABANDON) wb_active = 0;
    end
  end
end endtask

task cmpv(input [31:0] gv, input [31:0] mv, input [127:0] name); begin
  if ((gv !== mv) && ((^gv) !== 1'bx)) begin
    n_mis = n_mis + 1;
    if (n_mis <= 5) $display("MISMATCH t=%0t cyc=%0d %0s: mutant=%h golden=%h rst_i=%b", $time, cyc, name, mv, gv, rst_i);
    if (STOPFIRST) begin report; $finish; end
  end
end endtask
task compare_outputs; begin
  if (started) begin
    cmpv(g_wb_data_o, m_wb_data_o, "wb_data_o");
    cmpv({31'b0, g_wb_ack_o}, {31'b0, m_wb_ack_o}, "wb_ack_o");
    cmpv({31'b0, g_wb_err_o}, {31'b0, m_wb_err_o}, "wb_err_o");
    cmpv({31'b0, g_int_o}, {31'b0, m_int_o}, "int_o");
    cmpv({23'b0, g_dma_req_o}, {23'b0, m_dma_req_o}, "dma_req_o");
    cmpv({31'b0, g_susp}, {31'b0, m_susp}, "suspended_o");
    cmpv({31'b0, g_sync}, {31'b0, m_sync}, "sync_pad_o");
    cmpv({31'b0, g_sdo}, {31'b0, m_sdo}, "sdata_pad_o");
    cmpv({31'b0, g_arst}, {31'b0, m_arst}, "ac97_reset_pad_o_");
  end
end endtask

task report; begin
  $display("RESULT seed=%0d cycles=%0d mismatches=%0d | resets=%0d targeted=%0d rst_while_rdd1=%0d rst_while_crac_rd=%0d rst_while_rdd2or3=%0d | releases=%0d smart_rel_on_vpe=%0d rel_with_stale_rdd1=%0d prop_attempt(rdd1&valid_pe,first edge)=%0d stale_rdd1_with_rd_set=%0d | rdd1_persist_after_first_edge=%0d internal_cra_diffs=%0d | rd_cmds=%0d rd_done=%0d wr_done=%0d acks=%0d susp_cycles=%0d",
    SEED, cyc, n_mis, n_rst, n_rst_tgt, n_rst_rdd1, n_rst_crac_rd, n_rst_rdd23,
    n_rel, n_rel_vpe, n_rel_inf, n_prop, n_prop_set, n_persist, n_int_diff,
    n_rdcmd, n_rd_done, n_wr_done, n_ack, n_susp_cyc);
end endtask

// first clk_i edge after a release: sample pre-edge values (design flops use NBAs)
always @(posedge clk_i) begin
  if (rst_i === 1'b0) started <= 1'b1;
  if (first_after_rel) begin
    first_after_rel = 1'b0;
    if (m.u15.rdd1 === 1'b1 && g.u15.rdd1 === 1'b0) begin
      n_rel_inf = n_rel_inf + 1;
      if (m.u15.valid_pe === 1'b1 && !(m.u15.crac_we_r === 1'b1 && m.u15.crac_out[31] === 1'b1)) begin
        n_prop = n_prop + 1;
        if (VERBOSE && n_prop <= 3) begin
          $display("PROP_ATTEMPT t=%0t cyc=%0d PRE-EDGE: golden rdd1=%b crac_rd=%b | mutant rdd1=%b crac_rd=%b valid_pe=%b crac_we_r=%b crac_out31=%b",
            $time, cyc, g.u15.rdd1, g.u15.crac_rd, m.u15.rdd1, m.u15.crac_rd, m.u15.valid_pe, m.u15.crac_we_r, m.u15.crac_out[31]);
          #1 $display("PROP_ATTEMPT t=%0t POST-EDGE: golden rdd1=%b crac_rd=%b rdd2=%b rdd3=%b | mutant rdd1=%b crac_rd=%b rdd2=%b rdd3=%b",
            $time, g.u15.rdd1, g.u15.crac_rd, g.u15.rdd2, g.u15.rdd3, m.u15.rdd1, m.u15.crac_rd, m.u15.rdd2, m.u15.rdd3);
        end
      end
      if (m.u15.crac_we_r === 1'b1 && m.u15.crac_out[31] === 1'b1) n_prop_set = n_prop_set + 1;
    end
    if (m.u15.crac_rd !== 1'b0) n_rel_crac_rd = n_rel_crac_rd + 1;
  end
  #1;
  compare_outputs;
  if (started && rst_i === 1'b1) begin
    if (g.u15.rdd1 !== m.u15.rdd1) n_persist = n_persist + 1;
    if (g.u15.crac_rd !== m.u15.crac_rd || g.u15.crac_wr !== m.u15.crac_wr || g.u15.rdd2 !== m.u15.rdd2 ||
        g.u15.rdd3 !== m.u15.rdd3 || g.u15.crac_rd_done !== m.u15.crac_rd_done || g.u15.crac_din !== m.u15.crac_din ||
        g.u13.ints_r !== m.u13.ints_r) n_int_diff = n_int_diff + 1;
    if (g.u15.crac_rd_done === 1'b1) n_rd_done = n_rd_done + 1;
    if (g.u15.crac_wr_done === 1'b1) n_wr_done = n_wr_done + 1;
    if (g_wb_ack_o === 1'b1) n_ack = n_ack + 1;
    if (g_susp === 1'b1) n_susp_cyc = n_susp_cyc + 1;
  end
end

initial begin
  if (!$value$plusargs("seed=%d", SEED)) SEED = 1;
  if (!$value$plusargs("cycles=%d", NCYC)) NCYC = 200000;
  if (!$value$plusargs("init_rst=%d", INIT_RST)) INIT_RST = 4;
  if (!$value$plusargs("rst_ppm=%d", RST_PPM)) RST_PPM = 300;
  if (!$value$plusargs("rst_max=%d", RST_MAX)) RST_MAX = 8;
  if (!$value$plusargs("tgt_ppm=%d", TGT_PPM)) TGT_PPM = 0;
  if (!$value$plusargs("smart_pct=%d", SMART_PCT)) SMART_PCT = 0;
  if (!$value$plusargs("smart_cap=%d", SMART_CAP)) SMART_CAP = 40;
  if (!$value$plusargs("hlo=%d", HLO)) HLO = 1;
  if (!$value$plusargs("hhi=%d", HHI)) HHI = 3;
  if (!$value$plusargs("retime_ppm=%d", RETIME_PPM)) RETIME_PPM = 300;
  if (!$value$plusargs("stop_ppm=%d", STOP_PPM)) STOP_PPM = 100;
  if (!$value$plusargs("stop_lo=%d", STOP_LO)) STOP_LO = 40;
  if (!$value$plusargs("stop_hi=%d", STOP_HI)) STOP_HI = 700;
  if (!$value$plusargs("sd_ppm=%d", SD_PPM)) SD_PPM = 600000;
  if (!$value$plusargs("dma_ppm=%d", DMA_PPM)) DMA_PPM = 50000;
  if (!$value$plusargs("idle_ppm=%d", IDLE_PPM)) IDLE_PPM = 350000;
  if (!$value$plusargs("maxhold=%d", MAXHOLD)) MAXHOLD = 8;
  if (!$value$plusargs("unsel_w=%d", UNSEL_W)) UNSEL_W = 0;
  if (!$value$plusargs("abandon=%d", ABANDON)) ABANDON = 1;
  if (!$value$plusargs("w_rdcmd=%d", W_RDCMD)) W_RDCMD = 10;
  if (!$value$plusargs("w_wrcmd=%d", W_WRCMD)) W_WRCMD = 4;
  if (!$value$plusargs("w_ints=%d", W_INTS)) W_INTS = 6;
  if (!$value$plusargs("w_cracrd=%d", W_CRACRD)) W_CRACRD = 6;
  if (!$value$plusargs("w_intm=%d", W_INTM)) W_INTM = 2;
  if (!$value$plusargs("w_csr=%d", W_CSR)) W_CSR = 1;
  if (!$value$plusargs("w_cfg=%d", W_CFG)) W_CFG = 2;
  if (!$value$plusargs("w_push=%d", W_PUSH)) W_PUSH = 2;
  if (!$value$plusargs("w_pop=%d", W_POP)) W_POP = 2;
  if (!$value$plusargs("w_rdany=%d", W_RDANY)) W_RDANY = 2;
  if (!$value$plusargs("w_ign=%d", W_IGN)) W_IGN = 1;
  if (!$value$plusargs("stopfirst=%d", STOPFIRST)) STOPFIRST = 0;
  if (!$value$plusargs("verbose=%d", VERBOSE)) VERBOSE = 0;
  rs = {32'h9E3779B9, SEED[31:0]} ^ 64'hD1B54A32D192ED03;
  rnd; rnd; rnd;
  bc_half = HLO; bc_left = 0; bc_stopped = 0; wb_active = 0; wb_held = 0;
  in_rst = 1; rst_age = 0; rst_len = INIT_RST; smart = 0;   // power-up reset
  for (cyc = 0; cyc < NCYC; cyc = cyc + 1) begin
    @(negedge clk_i);
    drive_rst;
    if (in_rst && ABANDON) wb_active = 0;
    drive_bitclk;
    chance(SD_PPM); sdata_pad_i = hit;
    begin : dma
      integer k;
      for (k = 0; k < 9; k = k + 1) begin chance(DMA_PPM); dma_ack_i[k] = hit; end
    end
    rnd; wb_sel_i = rv[3:0];
    drive_wb;
    #1 compare_outputs;
  end
  report;
  $finish;
end
endmodule
