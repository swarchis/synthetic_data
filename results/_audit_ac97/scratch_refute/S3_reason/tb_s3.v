// Golden (ac97_top) vs mutant S3 (ac97_top__mut) side by side, legal stimulus only.
// Inputs change only at clk_i falling edges; bit clock holds each level >= 1 clk_i period;
// Wishbone master holds CYC/STB/WE/ADR/DAT until (and through) the ACK cycle; no MODE=3.
// Plusargs: +seed= +ncyc= +init_rst= (initial reset length, clk_i cycles, bit clock half=1 during it)
//           +p_rst= +p_stop= +p_retime= +p_tgt= (per-million per cycle)
`timescale 1ns/1ps
module tb;
  integer seed, seed0, NCYC, INIT_RST, P_RST, P_STOP, P_RETIME, P_TGT, P_COINC;

  reg clk_i = 1'b1;
  reg rst_i = 1'b1;
  reg [31:0] wb_data_i = 0, wb_addr_i = 0;
  reg [3:0]  wb_sel_i = 0;
  reg        wb_we_i = 0, wb_cyc_i = 0, wb_stb_i = 0;
  reg [8:0]  dma_ack_i = 0;
  reg        bit_clk = 1'b0;
  reg        sdata_pad_i = 1'b0;

  wire [31:0] g_wb_data_o, m_wb_data_o;
  wire g_wb_ack_o, m_wb_ack_o, g_wb_err_o, m_wb_err_o, g_int_o, m_int_o;
  wire [8:0] g_dma_req_o, m_dma_req_o;
  wire g_susp, m_susp, g_sync, m_sync, g_sdo, m_sdo, g_rpad, m_rpad;

  ac97_top g(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(g_wb_data_o),
    .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
    .wb_stb_i(wb_stb_i), .wb_ack_o(g_wb_ack_o), .wb_err_o(g_wb_err_o), .int_o(g_int_o),
    .dma_req_o(g_dma_req_o), .dma_ack_i(dma_ack_i), .suspended_o(g_susp),
    .bit_clk_pad_i(bit_clk), .sync_pad_o(g_sync), .sdata_pad_o(g_sdo), .sdata_pad_i(sdata_pad_i),
    .ac97_reset_pad_o_(g_rpad));
  ac97_top__mut m(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(m_wb_data_o),
    .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
    .wb_stb_i(wb_stb_i), .wb_ack_o(m_wb_ack_o), .wb_err_o(m_wb_err_o), .int_o(m_int_o),
    .dma_req_o(m_dma_req_o), .dma_ack_i(dma_ack_i), .suspended_o(m_susp),
    .bit_clk_pad_i(bit_clk), .sync_pad_o(m_sync), .sdata_pad_o(m_sdo), .sdata_pad_i(sdata_pad_i),
    .ac97_reset_pad_o_(m_rpad));

  always #5 clk_i = ~clk_i;   // falling edges at 5, 15, 25 ... ; rising at 10, 20 ...

  function integer rnd(input integer n);
    begin rnd = ($random(seed) & 32'h7fffffff) % n; end
  endfunction
  function [31:0] r32(input integer dummy);
    begin r32 = {$random(seed)}; end
  endfunction
  // a legal channel config byte: MODE in {0,1,2}
  function [7:0] cfgbyte(input integer dummy);
    reg [7:0] b;
    begin
      b = rnd(256);
      if (b[3:2] == 2'b11) b[3:2] = rnd(3);
      if (rnd(3) == 0) b = 8'h09;       // EN, 20-bit
      cfgbyte = b;
    end
  endfunction

  // ---------------- stimulus state ----------------
  integer cycle = 0, rst_left, bc_half = 1, bc_left = 1, bc_stopped = 0;
  integer wb_state = 0, wb_held = 0;
  reg     init_phase = 1'b1;
  reg     new_rst, new_bc;
  integer k;
  // coverage counters
  integer n_resets = 0, r_ld1 = 0, r_cnt0 = 0, r_coinc = 0, r_coinc_ld1 = 0, n_tgt_stop = 0;
  integer n_o9_push = 0, n_wb_xfers = 0, n_susp_rise = 0, max_wb_held = 0;
  reg prev_susp = 1'b0;

  initial begin
    if (!$value$plusargs("seed=%d", seed)) seed = 1;
    if (!$value$plusargs("ncyc=%d", NCYC)) NCYC = 200000;
    if (!$value$plusargs("init_rst=%d", INIT_RST)) INIT_RST = 460;
    if (!$value$plusargs("p_rst=%d", P_RST)) P_RST = 300;
    if (!$value$plusargs("p_stop=%d", P_STOP)) P_STOP = 400;
    if (!$value$plusargs("p_retime=%d", P_RETIME)) P_RETIME = 3000;
    if (!$value$plusargs("p_tgt=%d", P_TGT)) P_TGT = 5000;
    if (!$value$plusargs("p_coinc=%d", P_COINC)) P_COINC = 0;
    rst_left = INIT_RST;
    seed0 = seed;
  end

  always @(negedge clk_i) begin
    // ---- bit clock (decided first so a reset can be aimed at a rising edge) ----
    new_bc = bit_clk;
    if (init_phase) begin                       // steady half = 1 during the first reset
      new_bc = ~bit_clk;
    end else if (bc_stopped > 0) begin
      bc_stopped = bc_stopped - 1;
    end else if (rnd(1000000) < P_STOP) begin
      bc_stopped = 5 + rnd(250);                // spans the 33-cycle suspend threshold
    end else if ((g.u2.ld === 1'b1 || g.u2.cnt === 8'h00) && rnd(1000000) < P_TGT) begin
      bc_stopped = 20 + rnd(150); n_tgt_stop = n_tgt_stop + 1;  // targeted: stop right at a frame start
    end else begin
      if (rnd(1000000) < P_RETIME) bc_half = 1 + rnd(4);
      bc_left = bc_left - 1;
      if (bc_left <= 0) begin new_bc = ~bit_clk; bc_left = bc_half; end
    end

    // ---- reset ----
    if (rst_left == 0 && !init_phase) begin
      if (rnd(1000000) < P_RST) rst_left = 1 + (rnd(2) ? rnd(4) : rnd(700));
      // targeted: reset falling at the same instant as a rising bit clock edge that is a load edge (ld = 1)
      else if (g.u2.ld === 1'b1 && bit_clk === 1'b0 && new_bc === 1'b1 && rnd(1000000) < P_COINC) rst_left = 1 + rnd(6);
      // targeted: reset while ld = 1 (the next bit clock rise is a load edge) or cnt = 0
      else if ((g.u2.ld === 1'b1 || g.u2.cnt === 8'h00) && rnd(1000000) < P_TGT) rst_left = 1 + rnd(6);
    end
    new_rst = (rst_left > 0) ? 1'b0 : 1'b1;
    if (rst_left > 0) rst_left = rst_left - 1;
    if (rst_left == 0 && init_phase && new_rst) init_phase = 1'b0;

    // coverage on reset starts
    if (rst_i === 1'b1 && new_rst === 1'b0) begin
      n_resets = n_resets + 1;
      if (g.u2.ld === 1'b1) r_ld1 = r_ld1 + 1;
      if (g.u2.cnt === 8'h00) r_cnt0 = r_cnt0 + 1;
      if (bit_clk === 1'b0 && new_bc === 1'b1) begin
        r_coinc = r_coinc + 1;
        if (g.u2.ld === 1'b1) r_coinc_ld1 = r_coinc_ld1 + 1;
      end
    end

    // apply reset and bit clock in random order (same time step)
    if (rnd(2)) begin rst_i = new_rst; bit_clk = new_bc; end
    else        begin bit_clk = new_bc; rst_i = new_rst; end

    // ---- other free inputs ----
    sdata_pad_i = (rnd(100) < 70);
    for (k = 0; k < 9; k = k + 1) dma_ack_i[k] = (rnd(100) < 5);
    wb_sel_i = rnd(16);

    // ---- Wishbone master (holds until and through the ACK cycle) ----
    if (wb_state == 1) begin
      wb_held = wb_held + 1;
      if (wb_held > max_wb_held) max_wb_held = wb_held;
      if (g_wb_ack_o === 1'b1) wb_state = 2;   // this cycle is the ACK cycle: keep holding
    end else begin
      if (init_phase || cycle < 8 || rnd(100) < 30) begin   // idle (always during the first reset: flushes power-up X in the no-reset handshake flags), CYC/STB not both 1
        wb_cyc_i = rnd(2); wb_stb_i = wb_cyc_i ? 1'b0 : rnd(2);
        wb_we_i = rnd(2); wb_addr_i = r32(0); wb_data_i = r32(0);
        wb_state = 0;
      end else begin
        k = rnd(100);
        wb_cyc_i = 1; wb_stb_i = 1; wb_we_i = 1;
        wb_addr_i = {3'b000, (rnd(4) == 0) ? r32(0) : 32'h0} & 32'h1FFF_FF83;  // junk in ignored bits
        if (k < 25) begin                       // o9 push
          wb_addr_i[6:2] = 5'd13; n_o9_push = n_o9_push + 1;
          case (rnd(5)) 0: wb_data_i = 32'hFFFFFFFF; 1: wb_data_i = 32'h000FFFFF;
                        2: wb_data_i = 32'h00080001; 3: wb_data_i = 32'h00000001; default: wb_data_i = r32(0); endcase
        end else if (k < 40) begin              // other output FIFO pushes
          wb_addr_i[6:2] = 8 + rnd(5); wb_data_i = rnd(2) ? 32'hFFFFFFFF : r32(0);
        end else if (k < 50) begin              // OCC0
          wb_addr_i[6:2] = 5'd1;
          wb_data_i = rnd(2) ? 32'h09090909 : {cfgbyte(0), cfgbyte(0), cfgbyte(0), cfgbyte(0)};
        end else if (k < 60) begin              // OCC1
          wb_addr_i[6:2] = 5'd2;
          wb_data_i = rnd(2) ? 32'h00000909 : {r32(0) & 32'hFFFF0000} | {cfgbyte(0), cfgbyte(0)};
        end else if (k < 65) begin              // CRAC
          wb_addr_i[6:2] = 5'd4; wb_data_i = r32(0);
        end else if (k < 67) begin              // CSR: resume request / cold reset
          wb_addr_i[6:2] = 5'd0; wb_data_i = rnd(4);
        end else if (k < 69) begin              // ICC
          wb_addr_i[6:2] = 5'd3; wb_data_i = {r32(0) & 32'hFF000000} | {cfgbyte(0), cfgbyte(0), cfgbyte(0)};
        end else if (k < 71) begin              // INTM
          wb_addr_i[6:2] = 5'd5; wb_data_i = r32(0);
        end else begin                          // reads anywhere in the selected space
          wb_we_i = 0; wb_addr_i[6:2] = rnd(32); wb_data_i = r32(0);
        end
        wb_state = 1; wb_held = 0; n_wb_xfers = n_wb_xfers + 1;
      end
    end
    cycle = cycle + 1;
    if (cycle >= NCYC) begin
      #2;
      report;
      $finish;
    end
  end

  always @(posedge clk_i) begin
    if (g_susp === 1'b1 && prev_susp !== 1'b1) n_susp_rise = n_susp_rise + 1;
    prev_susp = g_susp;
  end

  // ---------------- top-level output comparison (like diff_test: at the falling edge, after inputs) ----------------
  reg started = 1'b0;
  always @(posedge clk_i) if (rst_i === 1'b0) started <= 1'b1;
  integer def_mis = 0, gx_diff = 0, gx_diff_sdo = 0, gx_diff_sdo_after_rst = 0, mx_gdef = 0, cmp_cycles = 0;
  integer first_gx_t = -1, last_gx_t = -1, last_gx_after_rst_t = -1;

  task chk(input [8*16-1:0] name, input [31:0] gv, input [31:0] mv, input integer w);
    reg [31:0] msk;
    begin
      msk = (w == 32) ? 32'hFFFFFFFF : ((32'h1 << w) - 1);
      if ((^(gv & msk)) !== 1'bx) begin
        if ((mv & msk) !== (gv & msk)) begin
          def_mis = def_mis + 1;
          if ((^(mv & msk)) === 1'bx) mx_gdef = mx_gdef + 1;
          if (def_mis <= 10) $display("DEF_MISMATCH t=%0t cycle=%0d %0s golden=%h mutant=%h", $time, cycle, name, gv & msk, mv & msk);
        end
      end else if ((mv & msk) !== (gv & msk)) begin
        gx_diff = gx_diff + 1;
        if (name == "sdata_pad_o") begin
          gx_diff_sdo = gx_diff_sdo + 1;
          if (first_gx_t < 0) first_gx_t = $time;
          last_gx_t = $time;
          if (rst_i === 1'b1) begin gx_diff_sdo_after_rst = gx_diff_sdo_after_rst + 1; last_gx_after_rst_t = $time; end
        end
        if (gx_diff <= 3) $display("GOLDEN_X_ONLY t=%0t cycle=%0d rst_i=%b %0s golden=%h mutant=%h", $time, cycle, rst_i, name, gv & msk, mv & msk);
      end
    end
  endtask

  always @(negedge clk_i) begin
    #1;
    if (started) begin
      cmp_cycles = cmp_cycles + 1;
      chk("wb_data_o", g_wb_data_o, m_wb_data_o, 32);
      chk("wb_ack_o", {31'b0, g_wb_ack_o}, {31'b0, m_wb_ack_o}, 1);
      chk("wb_err_o", {31'b0, g_wb_err_o}, {31'b0, m_wb_err_o}, 1);
      chk("int_o", {31'b0, g_int_o}, {31'b0, m_int_o}, 1);
      chk("dma_req_o", {23'b0, g_dma_req_o}, {23'b0, m_dma_req_o}, 9);
      chk("suspended_o", {31'b0, g_susp}, {31'b0, m_susp}, 1);
      chk("sync_pad_o", {31'b0, g_sync}, {31'b0, m_sync}, 1);
      chk("sdata_pad_o", {31'b0, g_sdo}, {31'b0, m_sdo}, 1);
      chk("ac97_reset_pad_o_", {31'b0, g_rpad}, {31'b0, m_rpad}, 1);
    end
  end

  // ---------------- internal invariants at every rising bit clock edge (pre-edge values) ----------------
  reg seen_reset = 1'b0, defined_phase = 1'b0, g_loaded = 1'b0;
  reg prev_g_ld = 1'bx, prev_m_ld = 1'bx;
  reg gb, mb;
  integer consec_ld = 0, ld_x = 0, loads = 0, sh_edges = 0, sh_same = 0, sh_gx_m0 = 0, sh_gx_m1 = 0, sh_gx_mx = 0, sh_bad = 0;
  integer slt_mis = 0, g_tail_nonzero = 0, m10_diff_after_load = 0, m19_nonzero_after_load = 0, loads_s9nz = 0, loads_s9lsb = 0;
  integer posedges_in_first_reset = 0;
  always @(negedge rst_i) seen_reset = 1'b1;
  always @(posedge bit_clk) begin
    if (rst_i === 1'b0 && init_phase) posedges_in_first_reset = posedges_in_first_reset + 1;
    if (seen_reset) begin
      if (defined_phase && (g.u2.ld !== 1'b0 && g.u2.ld !== 1'b1)) ld_x = ld_x + 1;
      if (defined_phase && (m.u2.ld !== g.u2.ld)) ld_x = ld_x + 1000000;
      if (g.u2.ld === 1'b1 && prev_g_ld === 1'b1) consec_ld = consec_ld + 1;
      if (m.u2.ld === 1'b1 && prev_m_ld === 1'b1) consec_ld = consec_ld + 1;
      if (g.u2.ld !== 1'b1) begin            // slt9_r shifts in slt10_r[19] on this edge
        sh_edges = sh_edges + 1;
        gb = g.u0.slt10_r[19]; mb = m.u0.slt10_r[19];
        if (gb === mb) sh_same = sh_same + 1;
        else if (gb !== 1'b0 && gb !== 1'b1) begin
          if (mb === 1'b0) sh_gx_m0 = sh_gx_m0 + 1; else if (mb === 1'b1) sh_gx_m1 = sh_gx_m1 + 1; else sh_gx_mx = sh_gx_mx + 1;
        end else begin
          sh_bad = sh_bad + 1;
          if (sh_bad <= 5) $display("SHIFT_IN_BAD t=%0t golden=%b mutant=%b", $time, gb, mb);
        end
        if (g_loaded && mb !== 1'b0) m19_nonzero_after_load = m19_nonzero_after_load + 1;
      end
      if (g_loaded) begin
        if ({g.u0.slt0_r, g.u0.slt1_r, g.u0.slt2_r, g.u0.slt3_r, g.u0.slt4_r, g.u0.slt5_r, g.u0.slt6_r,
             g.u0.slt7_r, g.u0.slt8_r, g.u0.slt9_r} !==
            {m.u0.slt0_r, m.u0.slt1_r, m.u0.slt2_r, m.u0.slt3_r, m.u0.slt4_r, m.u0.slt5_r, m.u0.slt6_r,
             m.u0.slt7_r, m.u0.slt8_r, m.u0.slt9_r}) slt_mis = slt_mis + 1;
        if ({g.u0.slt10_r, g.u0.slt11_r, g.u0.slt12_r} !== 60'h0) g_tail_nonzero = g_tail_nonzero + 1;
        if (m.u0.slt10_r !== g.u0.slt10_r) m10_diff_after_load = m10_diff_after_load + 1;
      end
      if (g.u2.ld === 1'b1) begin
        loads = loads + 1; g_loaded = 1'b1;
        if (g.u0.slt9 !== 20'h0) loads_s9nz = loads_s9nz + 1;
        if (g.u0.slt9[0] === 1'b1) loads_s9lsb = loads_s9lsb + 1;
      end
      prev_g_ld = g.u2.ld; prev_m_ld = m.u2.ld;
      defined_phase = 1'b1;
    end
  end

  task report;
    begin
      $display("RESULT seed=%0d ncyc=%0d init_rst=%0d posedges_in_first_reset=%0d cmp_cycles=%0d", seed0, NCYC, INIT_RST, posedges_in_first_reset, cmp_cycles);
      $display("RESULT outputs: defined_mismatch=%0d (mutant_X_where_golden_defined=%0d) golden_X_only_diffs=%0d sdata_golden_X_mutant_def=%0d (after_reset_deassert=%0d) first_gx_t=%0d last_gx_t=%0d last_gx_after_rst_t=%0d",
               def_mis, mx_gdef, gx_diff, gx_diff_sdo, gx_diff_sdo_after_rst, first_gx_t, last_gx_t, last_gx_after_rst_t);
      $display("RESULT internal: loads=%0d consecutive_ld=%0d ld_X_or_differs=%0d shift_edges=%0d same=%0d goldenX_mut0=%0d goldenX_mut1=%0d goldenX_mutX=%0d BAD=%0d",
               loads, consec_ld, ld_x, sh_edges, sh_same, sh_gx_m0, sh_gx_m1, sh_gx_mx, sh_bad);
      $display("RESULT after_first_load: slt0to9_mismatch_edges=%0d golden_slt10to12_nonzero_edges=%0d mutant_slt10_differs_edges=%0d mutant_slt10[19]_nonzero_at_shift=%0d",
               slt_mis, g_tail_nonzero, m10_diff_after_load, m19_nonzero_after_load);
      $display("RESULT coverage: resets=%0d resets_with_ld1=%0d resets_with_cnt0=%0d resets_coincident_bitclk_rise=%0d coincident_and_ld1=%0d targeted_stops=%0d suspends=%0d wb_xfers=%0d o9_pushes=%0d loads_slot9_nonzero=%0d loads_slot9_lsb1=%0d max_wb_hold=%0d",
               n_resets, r_ld1, r_cnt0, r_coinc, r_coinc_ld1, n_tgt_stop, n_susp_rise, n_wb_xfers, n_o9_push, loads_s9nz, loads_s9lsb, max_wb_held);
    end
  endtask
endmodule
