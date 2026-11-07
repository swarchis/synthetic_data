// Top-level golden (ac97_top__ref) vs mutant S5 (ac97_top) with LEGAL stimulus:
//  - every input, rst_i and bit_clk_pad_i included, changes only at clk_i falling edges
//  - bit_clk_pad_i holds each level >= 1 full clk_i period; may change speed and stop (suspend)
//  - Wishbone master holds CYC/STB/WE/ADR/DAT until it has seen the golden ACK (ACK cycle is the
//    last cycle of the transfer); between transfers CYC/STB never both high, junk elsewhere
//  - no OCC0/OCC1/ICC writes at all (so no MODE=3)
// Reset policies (all assert/release at falling edges):
//  A: golden u15.rdd1==1 and valid_s1==1 && valid_s==0 -> 1-cycle reset, so the first posedge after
//     release (E1) has valid_pe==1 while the mutant still holds rdd1==1 (golden 0)
//  B: golden u15.rdd1==1 -> occasional 1..3 cycle reset at a random point of the rdd1 window
//  C: rare random 1..3 cycle resets
// Outputs compared (strict !==) every half cycle after the first reset.
`timescale 1ns/1ps
module tb_top;
  reg clk_i = 0;
  always #5 clk_i = ~clk_i;

  reg rst_i;
  reg [31:0] wb_data_i = 0, wb_addr_i = 0;
  reg [3:0] wb_sel_i = 0;
  reg wb_we_i = 0, wb_cyc_i = 0, wb_stb_i = 0;
  reg [8:0] dma_ack_i = 0;
  reg bit_clk_pad_i = 0, sdata_pad_i = 0;

  wire [31:0] d_wb_data_o, r_wb_data_o;
  wire d_wb_ack_o, r_wb_ack_o, d_wb_err_o, r_wb_err_o, d_int_o, r_int_o;
  wire [8:0] d_dma_req_o, r_dma_req_o;
  wire d_suspended_o, r_suspended_o, d_sync_pad_o, r_sync_pad_o, d_sdata_pad_o, r_sdata_pad_o;
  wire d_ac97_reset_pad_o_, r_ac97_reset_pad_o_;

  ac97_top D(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(d_wb_data_o),
    .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
    .wb_stb_i(wb_stb_i), .wb_ack_o(d_wb_ack_o), .wb_err_o(d_wb_err_o), .int_o(d_int_o),
    .dma_req_o(d_dma_req_o), .dma_ack_i(dma_ack_i), .suspended_o(d_suspended_o),
    .bit_clk_pad_i(bit_clk_pad_i), .sync_pad_o(d_sync_pad_o), .sdata_pad_o(d_sdata_pad_o),
    .sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(d_ac97_reset_pad_o_));
  ac97_top__ref R(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(r_wb_data_o),
    .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
    .wb_stb_i(wb_stb_i), .wb_ack_o(r_wb_ack_o), .wb_err_o(r_wb_err_o), .int_o(r_int_o),
    .dma_req_o(r_dma_req_o), .dma_ack_i(dma_ack_i), .suspended_o(r_suspended_o),
    .bit_clk_pad_i(bit_clk_pad_i), .sync_pad_o(r_sync_pad_o), .sdata_pad_o(r_sdata_pad_o),
    .sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(r_ac97_reset_pad_o_));

  wire [47:0] d_all = {d_wb_data_o, d_wb_ack_o, d_wb_err_o, d_int_o, d_dma_req_o, d_suspended_o,
                       d_sync_pad_o, d_sdata_pad_o, d_ac97_reset_pad_o_};
  wire [47:0] r_all = {r_wb_data_o, r_wb_ack_o, r_wb_err_o, r_int_o, r_dma_req_o, r_suspended_o,
                       r_sync_pad_o, r_sdata_pad_o, r_ac97_reset_pad_o_};

  integer seed, seed0, cycles, cyc, mism, rst_left, polA, polB, polC, quiet, pBmask;
  integer half, left, stopped, idle_left, kind, k;
  reg started, e1_next, active;
  integer cA, cB, cC, cE1, cE1_rdd1, cE1_rdd1_vpe, cE1_rdd1_diff, c_rdd1_diff_rst, c_state_diff,
          c_rd_done, c_wr_done, c_rd_clr, c_crac_rd_cmds, c_crac_wr_cmds, c_ints_rd, c_wbdata_crac_rd;

  task check(input [8*8-1:0] where);
    begin
      if (started && (d_all !== r_all)) begin
        mism = mism + 1;
        if (mism <= 10)
          $display("MISMATCH t=%0t cyc=%0d (%0s) mutant=%h golden=%h rst=%b", $time, cyc, where, d_all, r_all, rst_i);
      end
    end
  endtask
  always @(posedge clk_i) begin #1 check("pos+1"); end
  always @(negedge clk_i) begin #1 check("neg+1"); end

  // Coverage, sampled at posedges before that edge's NBA updates.
  always @(posedge clk_i) begin
    if (rst_i === 1'b0) begin
      if (!started) started <= 1'b1;
      if (D.u15.rdd1 !== R.u15.rdd1) c_rdd1_diff_rst = c_rdd1_diff_rst + 1;
    end
    if (e1_next && rst_i === 1'b1) begin
      cE1 = cE1 + 1;
      if (D.u15.rdd1 === 1'b1) cE1_rdd1 = cE1_rdd1 + 1;
      if (D.u15.rdd1 !== R.u15.rdd1) cE1_rdd1_diff = cE1_rdd1_diff + 1;
      if (D.u15.rdd1 === 1'b1 && D.u15.valid_pe === 1'b1) cE1_rdd1_vpe = cE1_rdd1_vpe + 1;
      e1_next <= 1'b0;
    end else if (started && rst_i === 1'b1) begin
      if (D.u15.rdd1 !== R.u15.rdd1 || D.u15.crac_rd !== R.u15.crac_rd || D.u15.crac_wr !== R.u15.crac_wr ||
          D.u15.rdd2 !== R.u15.rdd2 || D.u15.rdd3 !== R.u15.rdd3) begin
        c_state_diff = c_state_diff + 1;
        if (c_state_diff <= 5) $display("STATE DIFF after E1 t=%0t", $time);
      end
    end
    if (started && rst_i === 1'b1) begin
      if (R.u15.crac_rd_done === 1'b1) c_rd_done = c_rd_done + 1;
      if (R.u15.crac_wr_done === 1'b1) c_wr_done = c_wr_done + 1;
      if (R.u15.crac_rd === 1'b1 && R.u15.rdd1 === 1'b1 && R.u15.valid_pe === 1'b1) c_rd_clr = c_rd_clr + 1;
    end
  end

  task idle_junk;
    begin
      wb_cyc_i = $random(seed);
      wb_stb_i = wb_cyc_i ? 1'b0 : $random(seed);
      wb_we_i = $random(seed);
      wb_addr_i = (($random(seed) & 7) == 0) ? $random(seed) : (($random(seed) & 7) << 2);
      wb_data_i = $random(seed);
    end
  endtask

  task start_transfer;
    begin
      kind = $random(seed) & 31; if (kind < 0) kind = -kind;
      wb_cyc_i = 1; wb_stb_i = 1;
      wb_data_i = $random(seed);
      if (kind < 11) begin            // CRAC read command
        wb_we_i = 1; wb_addr_i = 32'h10; wb_data_i = 32'h8000_0000 | (wb_data_i & 32'h007F_FFFF);
        c_crac_rd_cmds = c_crac_rd_cmds + 1;
        if (quiet > 0) begin idle_left = $random(seed) % quiet; if (idle_left < 0) idle_left = -idle_left; end
      end else if (kind < 15) begin   // CRAC write command
        wb_we_i = 1; wb_addr_i = 32'h10; wb_data_i = wb_data_i & 32'h007F_FFFF;
        c_crac_wr_cmds = c_crac_wr_cmds + 1;
        if (quiet > 0) begin idle_left = $random(seed) % quiet; if (idle_left < 0) idle_left = -idle_left; end
      end else if (kind < 20) begin   // read CRAC (codec read data)
        wb_we_i = 0; wb_addr_i = 32'h10; c_wbdata_crac_rd = c_wbdata_crac_rd + 1;
      end else if (kind < 25) begin   // read INTS (clears)
        wb_we_i = 0; wb_addr_i = 32'h18; c_ints_rd = c_ints_rd + 1;
      end else if (kind < 27) begin   // write INTM
        wb_we_i = 1; wb_addr_i = 32'h14; if ($random(seed) & 1) wb_data_i = 32'h3;
      end else if (kind < 29) begin   // read CSR / INTM
        wb_we_i = 0; wb_addr_i = ($random(seed) & 1) ? 32'h0 : 32'h14;
      end else if (kind < 30) begin   // write CSR (cold reset / resume bits)
        wb_we_i = 1; wb_addr_i = 32'h0; wb_data_i = wb_data_i & 32'h3;
      end else begin                   // idle burst instead
        idle_left = 1 + (($random(seed) & 63));
        wb_cyc_i = 0; wb_stb_i = 0;
      end
      if (wb_cyc_i && wb_stb_i) active = 1;
    end
  endtask

  initial begin
    if (!$value$plusargs("seed=%d", seed)) seed = 1;
    seed0 = seed;
    if (!$value$plusargs("cycles=%d", cycles)) cycles = 200000;
    if (!$value$plusargs("polA=%d", polA)) polA = 1;
    if (!$value$plusargs("polB=%d", polB)) polB = 1;
    if (!$value$plusargs("polC=%d", polC)) polC = 1;
    if (!$value$plusargs("quiet=%d", quiet)) quiet = 0;
    if (!$value$plusargs("pBmask=%d", pBmask)) pBmask = 31;
    mism = 0; rst_left = 0; started = 0; e1_next = 0; active = 0; idle_left = 0;
    half = 1; left = 1; stopped = 0;
    cA = 0; cB = 0; cC = 0; cE1 = 0; cE1_rdd1 = 0; cE1_rdd1_vpe = 0; cE1_rdd1_diff = 0; c_rdd1_diff_rst = 0;
    c_state_diff = 0; c_rd_done = 0; c_wr_done = 0; c_rd_clr = 0; c_crac_rd_cmds = 0; c_crac_wr_cmds = 0;
    c_ints_rd = 0; c_wbdata_crac_rd = 0;
    @(negedge clk_i);
    rst_i = 0; rst_left = 3;
    for (cyc = 0; cyc < cycles; cyc = cyc + 1) begin
      // ---------------- reset ----------------
      if (rst_left > 0) begin
        rst_i = 0; rst_left = rst_left - 1;
      end else if (rst_i === 1'b0) begin
        rst_i = 1; e1_next = 1;
      end else if (polA && R.u15.rdd1 === 1'b1 && R.valid_s1 === 1'b1 && R.valid_s === 1'b0 && ($random(seed) & 1)) begin
        rst_i = 0; rst_left = 0; cA = cA + 1;              // exactly one posedge in reset
      end else if (polB && R.u15.rdd1 === 1'b1 && (($random(seed) & pBmask) == 0)) begin
        rst_i = 0; k = $random(seed) & 3; rst_left = (k == 3) ? 0 : k; cB = cB + 1;
      end else if (polC && (($random(seed) & 2047) == 0)) begin
        rst_i = 0; k = $random(seed) & 3; rst_left = (k == 3) ? 0 : k; cC = cC + 1;
      end
      // ---------------- bit clock (changes only here, at clk_i falling edges) ----------------
      if (stopped > 0) stopped = stopped - 1;
      else if (($random(seed) & 8191) == 0) begin
        stopped = 40 + ($random(seed) & 255); if (stopped < 0) stopped = -stopped;
      end else begin
        if (($random(seed) & 1023) == 0) begin k = $random(seed) & 3; half = (k == 0) ? 3 : (k == 1 ? 2 : 1); end
        left = left - 1;
        if (left <= 0) begin bit_clk_pad_i = ~bit_clk_pad_i; left = half; end
      end
      // ---------------- wishbone master ----------------
      if (active) begin
        if (r_wb_ack_o === 1'b1) active = 0;   // golden ACK seen: this cycle is the transfer's last
      end else if (idle_left > 0) begin
        idle_left = idle_left - 1; idle_junk;
      end else if (($random(seed) & 3) == 0) begin
        idle_junk;
      end else begin
        start_transfer;
        if (!active) idle_junk;
      end
      // ---------------- other inputs ----------------
      sdata_pad_i = $random(seed);
      wb_sel_i = $random(seed);
      dma_ack_i = (($random(seed) & 15) == 0) ? $random(seed) : 9'h0;
      @(negedge clk_i);
    end
    $display("SUMMARY seed=%0d cycles=%0d polA=%0d polB=%0d polC=%0d quiet=%0d pBmask=%0d mismatches=%0d", seed0, cycles, polA, polB, polC, quiet, pBmask, mism);
    $display("COVER resets A=%0d B=%0d C=%0d | posedges_in_reset_with_rdd1_diff=%0d", cA, cB, cC, c_rdd1_diff_rst);
    $display("COVER E1=%0d E1_mut_rdd1=1:%0d E1_rdd1_diff:%0d E1_mut_rdd1&valid_pe:%0d", cE1, cE1_rdd1, cE1_rdd1_diff, cE1_rdd1_vpe);
    $display("COVER crac_rd_cmds=%0d crac_wr_cmds=%0d rd_done=%0d wr_done=%0d golden_rdd1_clears_crac_rd=%0d crac_reads=%0d ints_reads=%0d state_diffs_after_E1=%0d",
             c_crac_rd_cmds, c_crac_wr_cmds, c_rd_done, c_wr_done, c_rd_clr, c_wbdata_crac_rd, c_ints_rd, c_state_diff);
    $finish;
  end
endmodule
