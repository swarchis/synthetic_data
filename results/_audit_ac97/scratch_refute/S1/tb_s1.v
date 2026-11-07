`timescale 1ns / 10ps
// Golden ac97_top vs mutant ac97_top_mut (S1: ac97_rst cnt counts down).
// All inputs change only on clk_i falling edges; bit clock toggles on falling edges with
// half period >= 1 clk_i cycle (sometimes stopped); Wishbone signals held until ACK seen.
module tb;
  reg clk_i = 1'b0;
  reg rst_i = 1'b1;
  reg [31:0] wb_data_i = 0;
  reg [31:0] wb_addr_i = 0;
  reg [3:0]  wb_sel_i = 4'hf;
  reg wb_we_i = 0, wb_cyc_i = 0, wb_stb_i = 0;
  reg [8:0] dma_ack_i = 0;
  reg bit_clk_pad_i = 0;
  reg sdata_pad_i = 0;

  wire [31:0] g_wb_data_o, m_wb_data_o;
  wire g_wb_ack_o, m_wb_ack_o, g_wb_err_o, m_wb_err_o, g_int_o, m_int_o;
  wire [8:0] g_dma_req_o, m_dma_req_o;
  wire g_suspended_o, m_suspended_o, g_sync_pad_o, m_sync_pad_o, g_sdata_pad_o, m_sdata_pad_o;
  wire g_rst_pad, m_rst_pad;

  ac97_top g(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(g_wb_data_o),
    .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
    .wb_stb_i(wb_stb_i), .wb_ack_o(g_wb_ack_o), .wb_err_o(g_wb_err_o), .int_o(g_int_o),
    .dma_req_o(g_dma_req_o), .dma_ack_i(dma_ack_i), .suspended_o(g_suspended_o),
    .bit_clk_pad_i(bit_clk_pad_i), .sync_pad_o(g_sync_pad_o), .sdata_pad_o(g_sdata_pad_o),
    .sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(g_rst_pad));

  ac97_top_mut m(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(m_wb_data_o),
    .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
    .wb_stb_i(wb_stb_i), .wb_ack_o(m_wb_ack_o), .wb_err_o(m_wb_err_o), .int_o(m_int_o),
    .dma_req_o(m_dma_req_o), .dma_ack_i(dma_ack_i), .suspended_o(m_suspended_o),
    .bit_clk_pad_i(bit_clk_pad_i), .sync_pad_o(m_sync_pad_o), .sdata_pad_o(m_sdata_pad_o),
    .sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(m_rst_pad));

  always #5 clk_i = ~clk_i;   // rising at 5,15,..; falling at 10,20,..

  // ---------------- background legal stimulus on falling edges ----------------
  integer seed = 32'h51;
  integer bc_left = 2, bc_half = 2, bc_stop = 0;
  always @(negedge clk_i) begin
    sdata_pad_i <= $random(seed);
    dma_ack_i   <= (($random(seed) & 15) == 0) ? $random(seed) : 9'h0;
    if (bc_stop > 0) bc_stop = bc_stop - 1;
    else if (($random(seed) & 1023) == 0) bc_stop = 40 + (($random(seed) & 32'h7fffffff) % 300);
    else begin
      if (($random(seed) & 255) == 0) bc_half = 1 + (($random(seed) & 32'h7fffffff) % 3);
      bc_left = bc_left - 1;
      if (bc_left <= 0) begin bit_clk_pad_i <= ~bit_clk_pad_i; bc_left = bc_half; end
    end
  end

  // ---------------- checking ----------------
  reg started = 0;
  integer mism = 0, inv_viol = 0, samples = 0, diverged = 0;
  integer cov_g [0:7];
  integer cov_pair [0:7];       // cov_pair[k] = samples with g.cnt==k and m.cnt==(-k mod 8)
  integer g_rise = 0, m_rise = 0;
  integer k;
  reg g_rst_prev = 0, m_rst_prev = 0;
  initial for (k = 0; k < 8; k = k + 1) begin cov_g[k] = 0; cov_pair[k] = 0; end

  task chk1(input [31:0] gv, input [31:0] mv, input [8*16-1:0] name);
    begin
      if ((^gv) !== 1'bx && gv !== mv) begin
        mism = mism + 1;
        if (mism <= 10) $display("MISMATCH t=%0t %0s golden=%h mutant=%h", $time, name, gv, mv);
      end
    end
  endtask

  task check_all;
    begin
      if (started) begin
        samples = samples + 1;
        chk1(g_wb_data_o, m_wb_data_o, "wb_data_o");
        chk1(g_wb_ack_o, m_wb_ack_o, "wb_ack_o");
        chk1(g_wb_err_o, m_wb_err_o, "wb_err_o");
        chk1(g_int_o, m_int_o, "int_o");
        chk1(g_dma_req_o, m_dma_req_o, "dma_req_o");
        chk1(g_suspended_o, m_suspended_o, "suspended_o");
        chk1(g_sync_pad_o, m_sync_pad_o, "sync_pad_o");
        chk1(g_sdata_pad_o, m_sdata_pad_o, "sdata_pad_o");
        chk1(g_rst_pad, m_rst_pad, "ac97_reset_pad_o_");
        // internal: bisimulation invariant m.cnt == -g.cnt (mod 8), identical prescaler
        if (m.u26.cnt !== (3'd0 - g.u26.cnt) || m.u26.ps_cnt !== g.u26.ps_cnt) begin
          inv_viol = inv_viol + 1;
          if (inv_viol <= 10) $display("INVARIANT VIOLATION t=%0t g.cnt=%0d m.cnt=%0d", $time, g.u26.cnt, m.u26.cnt);
        end
        if (g.u26.cnt !== m.u26.cnt) diverged = diverged + 1;
        if ((^g.u26.cnt) !== 1'bx) begin
          cov_g[g.u26.cnt] = cov_g[g.u26.cnt] + 1;
          if (m.u26.cnt === (3'd0 - g.u26.cnt)) cov_pair[g.u26.cnt] = cov_pair[g.u26.cnt] + 1;
        end
      end
    end
  endtask

  always @(posedge clk_i) begin #1 check_all; end
  always @(negedge clk_i) begin #1 check_all; end
  always @(posedge clk_i) begin
    #2;
    if (started && g_rst_pad === 1'b1 && g_rst_prev === 1'b0) g_rise = g_rise + 1;
    if (started && m_rst_pad === 1'b1 && m_rst_prev === 1'b0) m_rise = m_rise + 1;
    g_rst_prev = g_rst_pad; m_rst_prev = m_rst_pad;
  end

  // trace the counter on prescaler ticks for the first cold reset after power-up reset
  integer trace_left = 0;
  always @(posedge clk_i) if (trace_left > 0 && g.u26.ps_ce) begin
    #1 $display("TRACE t=%0t after ps tick: golden cnt=%0d  mutant cnt=%0d  rst_pad g=%b m=%b",
                $time, g.u26.cnt, m.u26.cnt, g_rst_pad, m_rst_pad);
    trace_left = trace_left - 1;
  end

  // ---------------- scenario helpers ----------------
  task cycles(input integer n);
    integer j;
    begin for (j = 0; j < n; j = j + 1) @(negedge clk_i); end
  endtask

  task do_reset(input integer n);   // assert rst_i at a falling edge for n cycles
    begin
      @(negedge clk_i);
      rst_i = 1'b0; wb_cyc_i = 1'b0; wb_stb_i = 1'b0; wb_we_i = 1'b0;
      cycles(n);
      rst_i = 1'b1;
    end
  endtask

  task wb_write(input [31:0] a, input [31:0] d);   // held until ACK seen; ACK cycle is the last
    begin
      @(negedge clk_i);
      wb_addr_i = a; wb_data_i = d; wb_we_i = 1'b1; wb_cyc_i = 1'b1; wb_stb_i = 1'b1;
      @(negedge clk_i);
      while (g_wb_ack_o !== 1'b1) @(negedge clk_i);
      @(negedge clk_i);
      wb_cyc_i = 1'b0; wb_stb_i = 1'b0; wb_we_i = 1'b0;
      wb_addr_i = $random(seed); wb_data_i = $random(seed);
    end
  endtask

  task wb_read(input [31:0] a);
    begin
      @(negedge clk_i);
      wb_addr_i = a; wb_we_i = 1'b0; wb_cyc_i = 1'b1; wb_stb_i = 1'b1;
      @(negedge clk_i);
      while (g_wb_ack_o !== 1'b1) @(negedge clk_i);
      @(negedge clk_i);
      wb_cyc_i = 1'b0; wb_stb_i = 1'b0;
    end
  endtask

  integer d, r, n_rand;
  initial begin
    $display("START");
    do_reset(4);
    @(posedge clk_i); started = 1;
    trace_left = 6;
    cycles(300);
    // Sweep 1: rst_i release, wait d cycles, CSR write bit0=1 (cold reset request), wait 260
    for (d = 0; d <= 260; d = d + 1) begin
      do_reset(1 + (d % 3)); cycles(d); wb_write(32'h0, 32'h1); wb_read(32'h0); cycles(260);
    end
    $display("sweep1 done t=%0t mism=%0d inv_viol=%0d", $time, mism, inv_viol);
    // Sweep 2: rst_i release, wait d, assert rst_i again mid-count, wait 260
    for (d = 0; d <= 260; d = d + 1) begin
      do_reset(2); cycles(d); do_reset(1 + (d % 2)); cycles(260);
    end
    $display("sweep2 done t=%0t mism=%0d inv_viol=%0d", $time, mism, inv_viol);
    // Sweep 3: cold reset request, wait d, second request (sometimes with resume bit), wait 260
    for (d = 0; d <= 260; d = d + 1) begin
      wb_write(32'h0, 32'h1); cycles(d); wb_write(32'h0, (d % 2) ? 32'h3 : 32'h1); cycles(260);
    end
    $display("sweep3 done t=%0t mism=%0d inv_viol=%0d", $time, mism, inv_viol);
    // Sweep 4: cold reset request, wait d, async rst_i pulse, wait 260
    for (d = 0; d <= 260; d = d + 1) begin
      wb_write(32'h0, 32'h1); cycles(d); do_reset(1); cycles(260);
    end
    $display("sweep4 done t=%0t mism=%0d inv_viol=%0d", $time, mism, inv_viol);
    // Random mix: random gaps between rst_i pulses, cold-reset requests, CSR writes of 0/2, reads
    for (n_rand = 0; n_rand < 3000; n_rand = n_rand + 1) begin
      r = ($random(seed) & 32'h7fffffff) % 8;
      case (r)
        0: do_reset(1 + (($random(seed) & 32'h7fffffff) % 3));
        1, 2: wb_write(32'h0, 32'h1);
        3: wb_write(32'h0, ($random(seed) & 1) ? 32'h3 : 32'h2);
        4: wb_write(32'h0, 32'h0);
        5: wb_read(32'h0);
        default: ;
      endcase
      cycles(($random(seed) & 32'h7fffffff) % 260);
    end
    $display("random done t=%0t", $time);
    $display("RESULT mismatches=%0d invariant_violations=%0d samples=%0d cnt_diverged_samples=%0d",
             mism, inv_viol, samples, diverged);
    $display("RESULT reset_pad rising edges golden=%0d mutant=%0d", g_rise, m_rise);
    for (k = 0; k < 8; k = k + 1)
      $display("COVER golden cnt=%0d (mutant cnt=%0d): %0d samples, pair seen %0d", k, (8 - k) % 8, cov_g[k], cov_pair[k]);
    $finish;
  end
endmodule
