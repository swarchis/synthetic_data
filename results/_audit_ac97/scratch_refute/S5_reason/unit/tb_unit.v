// Unit-level golden vs mutant check of ac97_cra (mutant S5: rdd1 reset branch assigns crac_wr).
// All ac97_cra inputs are free (superset of what ac97_top can drive). Inputs, including rst,
// change only at clk falling edges. Outputs compared every half cycle after the first reset.
// Targeted mode: assert reset while golden rdd1 == 1 (so mutant rdd1 stays 1 through reset),
// and on the last reset cycle force valid=0 / crac_we=1 then valid=1 at release, so the first
// posedge after release (E1) sees valid_pe=1 and possibly crac_we_r & crac_out[31] = 1.
`timescale 1ns/1ps
module tb_unit;
  reg clk = 0;
  always #5 clk = ~clk;

  reg rst = 1'bz, crac_we = 0, valid = 0;
  reg [31:0] crac_out = 0;
  reg [19:0] in_slt2 = 0;

  wire [15:0] g_din, m_din;
  wire g_wrd, m_wrd, g_rdd, m_rdd, g_cv, m_cv, g_wr, m_wr;
  wire [19:0] g_s1, m_s1, g_s2, m_s2;

  ac97_cra G(.clk(clk), .rst(rst), .crac_we(crac_we), .crac_din(g_din), .crac_out(crac_out),
             .crac_wr_done(g_wrd), .crac_rd_done(g_rdd), .valid(valid), .out_slt1(g_s1),
             .out_slt2(g_s2), .in_slt2(in_slt2), .crac_valid(g_cv), .crac_wr(g_wr));
  ac97_cra_mut M(.clk(clk), .rst(rst), .crac_we(crac_we), .crac_din(m_din), .crac_out(crac_out),
             .crac_wr_done(m_wrd), .crac_rd_done(m_rdd), .valid(valid), .out_slt1(m_s1),
             .out_slt2(m_s2), .in_slt2(in_slt2), .crac_valid(m_cv), .crac_wr(m_wr));

  integer seed, cycles, cyc, mism, rst_left, targeted;
  reg started, first_rst_done, e1_next, was_in_rst;
  integer c_rst, c_rst_rdd1, c_e1, c_e1_mrdd1, c_e1_mrdd1_vpe, c_e1_mrdd1_vpe_set, c_e1_mrdd1x,
          c_state_diff_after_e1, c_rd_done, c_wr_done, c_rd_clr, c_rdd1_diff_in_rst;

  wire [127:0] g_out = {g_din, g_wrd, g_rdd, g_s1, g_s2, g_cv, g_wr};
  wire [127:0] m_out = {m_din, m_wrd, m_rdd, m_s1, m_s2, m_cv, m_wr};
  // internal state other than rdd1 must always match; rdd1 must match once E1 has passed
  wire [63:0] g_st = {G.crac_wr, G.crac_rd, G.crac_rd_done, G.crac_din, G.crac_we_r, G.valid_r, G.rdd2, G.rdd3};
  wire [63:0] m_st = {M.crac_wr, M.crac_rd, M.crac_rd_done, M.crac_din, M.crac_we_r, M.valid_r, M.rdd2, M.rdd3};

  task check(input [8*8-1:0] where);
    begin
      if (started && (g_out !== m_out)) begin
        mism = mism + 1;
        if (mism <= 10)
          $display("MISMATCH t=%0t cyc=%0d (%0s) golden=%h mutant=%h rst=%b", $time, cyc, where, g_out, m_out, rst);
      end
    end
  endtask
  always @(posedge clk) begin #1 check("pos+1"); end
  always @(negedge clk) begin #1 check("neg+1"); end

  // Coverage sampled at posedge, before this edge's NBA updates land.
  always @(posedge clk) begin
    if (rst === 1'b0) begin
      if (!started) started <= 1'b1;
      if (G.rdd1 !== M.rdd1) c_rdd1_diff_in_rst = c_rdd1_diff_in_rst + 1;
    end
    if (e1_next && rst === 1'b1) begin
      c_e1 = c_e1 + 1;
      if (M.rdd1 === 1'b1) c_e1_mrdd1 = c_e1_mrdd1 + 1;
      if (M.rdd1 === 1'bx) c_e1_mrdd1x = c_e1_mrdd1x + 1;
      if (M.rdd1 === 1'b1 && M.valid_pe === 1'b1) c_e1_mrdd1_vpe = c_e1_mrdd1_vpe + 1;
      if (M.rdd1 === 1'b1 && M.valid_pe === 1'b1 && (M.crac_we_r & M.crac_out[31]) === 1'b1)
        c_e1_mrdd1_vpe_set = c_e1_mrdd1_vpe_set + 1;
      e1_next <= 1'b0;
    end else if (rst === 1'b1 && started && !e1_next) begin
      // any posedge after E1 (while out of reset): internal state must be identical
      if ((g_st !== m_st) || (G.rdd1 !== M.rdd1)) begin
        c_state_diff_after_e1 = c_state_diff_after_e1 + 1;
        if (c_state_diff_after_e1 <= 5)
          $display("STATE DIFF after E1 t=%0t g_st=%h m_st=%h g_rdd1=%b m_rdd1=%b", $time, g_st, m_st, G.rdd1, M.rdd1);
      end
    end
    if (rst === 1'b1 && started) begin
      if (G.crac_rd_done) c_rd_done = c_rd_done + 1;
      if (G.crac_wr_done) c_wr_done = c_wr_done + 1;
      if (G.crac_rd && G.rdd1 && G.valid_pe && !(G.crac_we_r & G.crac_out[31])) c_rd_clr = c_rd_clr + 1;
    end
  end

  initial begin
    if (!$value$plusargs("seed=%d", seed)) seed = 1;
    if (!$value$plusargs("cycles=%d", cycles)) cycles = 200000;
    if (!$value$plusargs("targeted=%d", targeted)) targeted = 1;
    mism = 0; rst_left = 0; started = 0; e1_next = 0; was_in_rst = 0;
    c_rst = 0; c_rst_rdd1 = 0; c_e1 = 0; c_e1_mrdd1 = 0; c_e1_mrdd1_vpe = 0; c_e1_mrdd1_vpe_set = 0;
    c_e1_mrdd1x = 0; c_state_diff_after_e1 = 0; c_rd_done = 0; c_wr_done = 0; c_rd_clr = 0; c_rdd1_diff_in_rst = 0;
    @(negedge clk);
    rst = 0; rst_left = 3;           // first reset: 4 cycles
    for (cyc = 0; cyc < cycles; cyc = cyc + 1) begin
      // ---- reset ----
      if (rst_left > 0) begin
        rst = 0; rst_left = rst_left - 1;
      end else if (rst === 1'b0) begin
        rst = 1; e1_next = 1;        // release at this falling edge; the next posedge is E1
      end else if (($random(seed) & 63) == 0 ||
                   (targeted && G.rdd1 === 1'b1 && ($random(seed) & 3) == 0)) begin
        rst = 0; rst_left = ($random(seed) & 1) ? 1 : (($random(seed) & 3) == 0 ? 2 : 0);
        c_rst = c_rst + 1;
        if (G.rdd1 === 1'b1) c_rst_rdd1 = c_rst_rdd1 + 1;
      end
      // ---- data inputs ----
      in_slt2 = $random(seed);
      crac_out = $random(seed);
      crac_we = (($random(seed) & 7) == 0);
      if (($random(seed) % 3) == 0) valid = ~valid;
      if (targeted && rst === 1'b0 && rst_left == 0 && ($random(seed) & 1)) begin
        // last reset cycle: make valid_r=0 at the last in-reset posedge, request a crac op
        valid = 0;
        crac_we = $random(seed);
        crac_out[31] = $random(seed);
      end
      if (targeted && rst === 1'b1 && e1_next && ($random(seed) & 3) != 0) begin
        valid = 1;                    // release cycle: valid_pe at E1 when valid_r was 0
      end
      @(negedge clk);
    end
    $display("SUMMARY seed=%0d cycles=%0d targeted=%0d mismatches=%0d", seed, cycles, targeted, mism);
    $display("COVER resets=%0d resets_with_rdd1=1:%0d posedges_in_reset_with_rdd1_diff=%0d", c_rst, c_rst_rdd1, c_rdd1_diff_in_rst);
    $display("COVER E1=%0d E1_mut_rdd1=1:%0d E1_mut_rdd1=X:%0d E1_mut_rdd1&valid_pe:%0d E1_mut_rdd1&valid_pe&rd_set:%0d",
             c_e1, c_e1_mrdd1, c_e1_mrdd1x, c_e1_mrdd1_vpe, c_e1_mrdd1_vpe_set);
    $display("COVER rd_done=%0d wr_done=%0d golden_rdd1_clears_crac_rd=%0d state_diffs_after_E1=%0d",
             c_rd_done, c_wr_done, c_rd_clr, c_state_diff_after_e1);
    $finish;
  end
endmodule
