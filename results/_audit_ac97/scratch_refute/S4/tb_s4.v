`timescale 1ns/1ps
// Golden ac97_top (u_g) vs mutant S4 ac97_top_m (u_m), identical inputs.
// +mode=0 legal: Wishbone master holds CYC/STB/WE/ADR/DAT until it sees ACK (ACK cycle = last cycle),
//                bit clock changes only at clk_i falling edges, >= 1 clk_i period per level, may stop;
//                rst_i asserted only at falling edges. Heavy on "write word<8, then a read right away".
// +mode=1 ILLEGAL chaos: CYC/STB/WE/ADR/DAT random every cycle (no protocol).
// +mode=2 ILLEGAL chaos plus X injected on WE/CYC/STB/ADR.
// All inputs change only at clk_i falling edges. Outputs compared (4-state !==) twice per cycle;
// u12 handshake internals compared once per cycle, just before the rising edge.
module tb;
  reg clk_i, rst_i;
  reg [31:0] wb_data_i, wb_addr_i;
  reg [3:0] wb_sel_i;
  reg wb_we_i, wb_cyc_i, wb_stb_i;
  reg [8:0] dma_ack_i;
  reg bit_clk_pad_i, sdata_pad_i;

  wire [31:0] g_wb_data_o, m_wb_data_o;
  wire g_ack, m_ack, g_err, m_err, g_int, m_int, g_susp, m_susp, g_sync, m_sync, g_sdo, m_sdo, g_rpo, m_rpo;
  wire [8:0] g_dreq, m_dreq;

  ac97_top u_g(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(g_wb_data_o),
    .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i), .wb_stb_i(wb_stb_i),
    .wb_ack_o(g_ack), .wb_err_o(g_err), .int_o(g_int), .dma_req_o(g_dreq), .dma_ack_i(dma_ack_i),
    .suspended_o(g_susp), .bit_clk_pad_i(bit_clk_pad_i), .sync_pad_o(g_sync), .sdata_pad_o(g_sdo),
    .sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(g_rpo));
  ac97_top_m u_m(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(m_wb_data_o),
    .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i), .wb_stb_i(wb_stb_i),
    .wb_ack_o(m_ack), .wb_err_o(m_err), .int_o(m_int), .dma_req_o(m_dreq), .dma_ack_i(dma_ack_i),
    .suspended_o(m_susp), .bit_clk_pad_i(bit_clk_pad_i), .sync_pad_o(m_sync), .sdata_pad_o(m_sdo),
    .sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(m_rpo));

  wire [47:0] g_outs = {g_wb_data_o, g_ack, g_err, g_int, g_dreq, g_susp, g_sync, g_sdo, g_rpo};
  wire [47:0] m_outs = {m_wb_data_o, m_ack, m_err, m_int, m_dreq, m_susp, m_sync, m_sdo, m_rpo};
  wire [6:0] g_hs = {u_g.u12.re1, u_g.u12.re2, u_g.u12.re, u_g.u12.rf_we, u_g.u12.rf_re, u_g.u12.we1, u_g.u12.we2};
  wire [6:0] m_hs = {u_m.u12.re1, u_m.u12.re2, u_m.u12.re, u_m.u12.rf_we, u_m.u12.rf_re, u_m.u12.we1, u_m.u12.we2};

  integer seed, seed0, mode, ncycles, cyc;
  integer out_mism, hs_mism, n_rfwe, n_re, n_both1, n_both_nz, min_gap, gap1, gap2, gap3, last_rfwe;
  integer n_wacc_lt8, n_racc, n_acks, n_aborts, n_wr_then_rd, n_reset_cycles, n_resets;
  integer rst_left, bc_half, bc_left, bc_stop, idle_left, init_idx, held, r, w;
  reg active, cur_we, pend_read, prev_was_wlt8;
  reg [31:0] cur_adr, cur_dat, pend_adr;

  function [31:0] urand; input integer dummy; begin urand = $random(seed); end endfunction
  function integer pct; input integer dummy; begin pct = {$random(seed)} % 100; end endfunction

  function [31:0] read_addr; input integer k;
    reg [31:0] a;
    begin
      case ({$random(seed)} % 16)
        0: a = 32'h00; 1: a = 32'h04; 2: a = 32'h08; 3: a = 32'h0c; 4: a = 32'h10; 5: a = 32'h14;
        6, 7: a = 32'h18; 8: a = 32'h1c; 9: a = 32'h20; 10: a = 32'h38; 11: a = 32'h3c; 12: a = 32'h40;
        13: a = 32'h44; 14: a = 32'h7c; default: a = 32'h18;
      endcase
      if (pct(0) < 15) a = a | ({$random(seed)} & 32'h1fffff83);   // ignored bits [28:7], [1:0]; still selected
      read_addr = a;
    end
  endfunction

  function [31:0] wdata; input integer word;
    begin
      case (word)
        0: case ({$random(seed)} % 6) 0,1,2: wdata = 0; 3,4: wdata = 2; default: wdata = 1; endcase
        1: wdata = (pct(0) < 60) ? 32'h05050101 : $random(seed);
        2: wdata = (pct(0) < 60) ? 32'h00000909 : $random(seed);
        3: wdata = (pct(0) < 60) ? 32'h00090501 : $random(seed);
        4: wdata = (pct(0) < 50) ? 32'd2154968700 : $random(seed);
        5: wdata = (pct(0) < 60) ? 32'h1fffffff : $random(seed);
        default: wdata = $random(seed);
      endcase
    end
  endfunction

  task drive_cur; begin
    wb_cyc_i = 1; wb_stb_i = 1; wb_we_i = cur_we; wb_addr_i = cur_adr; wb_data_i = cur_dat;
  end endtask

  task drive_junk; begin       // between transfers: CYC and STB never both high, junk elsewhere
    wb_cyc_i = $random(seed); wb_stb_i = wb_cyc_i ? 1'b0 : $random(seed);
    wb_we_i = $random(seed); wb_addr_i = (pct(0) < 50) ? read_addr(0) : $random(seed); wb_data_i = $random(seed);
  end endtask

  task start_transfer; begin active = 1; held = 0; drive_cur; end endtask

  initial begin
    if (!$value$plusargs("seed=%d", seed)) seed = 1;
    seed0 = seed;
    if (!$value$plusargs("mode=%d", mode)) mode = 0;
    if (!$value$plusargs("cycles=%d", ncycles)) ncycles = 100000;
    clk_i = 0; rst_i = 0; wb_data_i = 0; wb_addr_i = 0; wb_sel_i = 0; wb_we_i = 0; wb_cyc_i = 0; wb_stb_i = 0;
    dma_ack_i = 0; bit_clk_pad_i = 0; sdata_pad_i = 0;
    cyc = 0; out_mism = 0; hs_mism = 0; n_rfwe = 0; n_re = 0; n_both1 = 0; n_both_nz = 0; min_gap = 1000000;
    gap1 = 0; gap2 = 0; gap3 = 0; last_rfwe = -1000000; n_wacc_lt8 = 0; n_racc = 0; n_acks = 0; n_aborts = 0;
    n_wr_then_rd = 0; n_reset_cycles = 0; n_resets = 0;
    rst_left = 4; bc_half = 2; bc_left = 2; bc_stop = 0; idle_left = 0; init_idx = 0; held = 0;
    active = 0; cur_we = 0; pend_read = 0; prev_was_wlt8 = 0; cur_adr = 0; cur_dat = 0; pend_adr = 0;
  end

  always #5 clk_i = ~clk_i;    // rising edges at 5, 15, ...; falling edges at 10, 20, ...

  // ---------------- stimulus: everything changes at clk_i falling edges ----------------
  always @(negedge clk_i) begin
    cyc = cyc + 1;
    // reset (active low), asserted only at falling edges
    if (rst_left == 0 && cyc > 10 && ({$random(seed)} % 20000) == 0) begin rst_left = 1 + {$random(seed)} % 2; n_resets = n_resets + 1; end
    if (rst_left > 0) begin rst_i = 0; rst_left = rst_left - 1; n_reset_cycles = n_reset_cycles + 1; end
    else rst_i = 1;
    // bit clock: toggles every bc_half cycles (1..3), occasionally re-timed, occasionally stopped 40..700 cycles
    if (bc_stop > 0) bc_stop = bc_stop - 1;
    else if (({$random(seed)} % 10000) == 0) bc_stop = 40 + {$random(seed)} % 661;
    else begin
      if (({$random(seed)} % 3000) == 0) bc_half = 1 + {$random(seed)} % 3;
      bc_left = bc_left - 1;
      if (bc_left <= 0) begin bit_clk_pad_i = ~bit_clk_pad_i; bc_left = bc_half; end
    end
    sdata_pad_i = (pct(0) < 60);
    dma_ack_i = {pct(0) < 5, pct(0) < 5, pct(0) < 5, pct(0) < 5, pct(0) < 5, pct(0) < 5, pct(0) < 5, pct(0) < 5, pct(0) < 5};
    wb_sel_i = $random(seed);

    if (mode == 0) begin
      if (rst_i == 0) begin
        active = 0; pend_read = 0; init_idx = 0; idle_left = 0; drive_junk;
      end else if (active) begin
        held = held + 1;
        if (g_ack === 1'b1) begin
          active = 0; n_acks = n_acks + 1;           // this cycle is the ACK cycle: values still held
        end else if (held >= 8) begin
          active = 0; n_aborts = n_aborts + 1;       // never expected for selected addresses
        end
        drive_cur;
      end else begin
        if (init_idx < 4) begin
          cur_we = 1; cur_dat = 0;
          case (init_idx) 0: begin cur_adr = 4;  cur_dat = 32'h05050101; end
                          1: begin cur_adr = 8;  cur_dat = 32'h00000909; end
                          2: begin cur_adr = 12; cur_dat = 32'h00090501; end
                          default: begin cur_adr = 20; cur_dat = 32'h1fffffff; end endcase
          init_idx = init_idx + 1; start_transfer;
        end else if (pend_read) begin
          cur_we = 0; cur_adr = pend_adr; cur_dat = $random(seed); pend_read = 0;
          n_wr_then_rd = n_wr_then_rd + 1; start_transfer;
        end else if (idle_left > 0) begin
          idle_left = idle_left - 1; drive_junk;
        end else begin
          r = pct(0);
          if (r < 55) begin                         // write word < 8, then a read with no gap
            w = {$random(seed)} % 8;
            cur_we = 1; cur_adr = w * 4; cur_dat = wdata(w);
            if (pct(0) < 15) cur_adr = cur_adr | ({$random(seed)} & 32'h1fffff83);
            pend_read = 1; pend_adr = read_addr(0); start_transfer;
          end else if (r < 70) begin                // output FIFO pushes
            cur_we = 1; cur_adr = 32'h20 + 4 * ({$random(seed)} % 6); cur_dat = $random(seed); start_transfer;
          end else if (r < 85) begin                // plain read
            cur_we = 0; cur_adr = read_addr(0); cur_dat = $random(seed); start_transfer;
          end else begin
            idle_left = (pct(0) < 10) ? 40 + {$random(seed)} % 300 : {$random(seed)} % 3;
            drive_junk;
          end
        end
      end
    end else begin
      // ILLEGAL chaos (modes 1, 2): no protocol at all
      wb_cyc_i = (pct(0) < 85); wb_stb_i = (pct(0) < 85); wb_we_i = $random(seed);
      wb_addr_i = (pct(0) < 85) ? read_addr(0) : $random(seed); wb_data_i = $random(seed);
      if (mode == 2) begin
        if (pct(0) < 4) wb_we_i = 1'bx;
        if (pct(0) < 3) wb_cyc_i = 1'bx;
        if (pct(0) < 3) wb_stb_i = 1'bx;
        if (pct(0) < 3) wb_addr_i = 32'bx;
      end
    end
    if (cyc >= ncycles) begin
      $display("SUMMARY mode=%0d seed=%0d cycles=%0d out_mismatches=%0d handshake_mismatches=%0d", mode, seed0, cyc, out_mism, hs_mism);
      $display("SUMMARY golden: rf_we=1 cycles %0d, re=1 cycles %0d, re&rf_we==1 cycles %0d, (re!=0 && rf_we!=0) cycles %0d",
               n_rfwe, n_re, n_both1, n_both_nz);
      $display("SUMMARY min gap rf_we->re %0d cycles; gap=1: %0d, gap=2: %0d, gap=3: %0d", min_gap, gap1, gap2, gap3);
      $display("SUMMARY master: acks %0d, aborts %0d, write(word<8)->read back-to-back %0d, resets %0d (reset cycles %0d)",
               n_acks, n_aborts, n_wr_then_rd, n_resets, n_reset_cycles);
      $finish;
    end
  end

  // ---------------- checks ----------------
  always @(negedge clk_i) begin
    #2 if (g_outs !== m_outs) begin
      out_mism = out_mism + 1;
      if (out_mism <= 5) $display("OUT MISMATCH t=%0t cyc=%0d g=%h m=%h", $time, cyc, g_outs, m_outs);
    end
    #2;   // just before the rising edge: the values the edge will use
    if (g_hs !== m_hs) begin
      hs_mism = hs_mism + 1;
      if (hs_mism <= 5) $display("HS MISMATCH t=%0t cyc=%0d g=%b m=%b", $time, cyc, g_hs, m_hs);
    end
    if (u_g.u12.rf_we === 1'b1) begin n_rfwe = n_rfwe + 1; last_rfwe = cyc; end
    if (u_g.u12.re === 1'b1) begin
      n_re = n_re + 1;
      if (cyc - last_rfwe < min_gap) min_gap = cyc - last_rfwe;
      if (cyc - last_rfwe == 1) gap1 = gap1 + 1;
      if (cyc - last_rfwe == 2) gap2 = gap2 + 1;
      if (cyc - last_rfwe == 3) gap3 = gap3 + 1;
    end
    if (u_g.u12.re === 1'b1 && u_g.u12.rf_we === 1'b1) n_both1 = n_both1 + 1;
    if (u_g.u12.re !== 1'b0 && u_g.u12.rf_we !== 1'b0) n_both_nz = n_both_nz + 1;
  end
  always @(posedge clk_i) begin
    #2 if (g_outs !== m_outs) begin
      out_mism = out_mism + 1;
      if (out_mism <= 5) $display("OUT MISMATCH t=%0t cyc=%0d g=%h m=%h", $time, cyc, g_outs, m_outs);
    end
  end
endmodule
