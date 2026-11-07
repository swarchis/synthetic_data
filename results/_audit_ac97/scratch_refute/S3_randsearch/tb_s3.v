
`timescale 1ns/1ps
module tb;
  reg clk_i;
  initial begin clk_i = 1'b1; forever #5 clk_i = ~clk_i; end   // falling edges at 5,15,...

  reg rst_i;            // undriven (X) until the scenario drives it
  reg bit_clk;
  reg sdata_i;
  reg [31:0] wb_data_i, wb_addr_i;
  reg [3:0] wb_sel_i;
  reg wb_we_i, wb_cyc_i, wb_stb_i;
  reg [8:0] dma_ack_i;

  wire [31:0] g_wb_data_o, m_wb_data_o;
  wire g_wb_ack_o, m_wb_ack_o, g_wb_err_o, m_wb_err_o, g_int_o, m_int_o;
  wire [8:0] g_dma_req_o, m_dma_req_o;
  wire g_susp, m_susp, g_sync, m_sync, g_sdo, m_sdo, g_rstn, m_rstn;

  ac97_top_G g(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(g_wb_data_o), .wb_addr_i(wb_addr_i),
    .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i), .wb_stb_i(wb_stb_i), .wb_ack_o(g_wb_ack_o),
    .wb_err_o(g_wb_err_o), .int_o(g_int_o), .dma_req_o(g_dma_req_o), .dma_ack_i(dma_ack_i), .suspended_o(g_susp),
    .bit_clk_pad_i(bit_clk), .sync_pad_o(g_sync), .sdata_pad_o(g_sdo), .sdata_pad_i(sdata_i), .ac97_reset_pad_o_(g_rstn));
  ac97_top_M m(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(m_wb_data_o), .wb_addr_i(wb_addr_i),
    .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i), .wb_stb_i(wb_stb_i), .wb_ack_o(m_wb_ack_o),
    .wb_err_o(m_wb_err_o), .int_o(m_int_o), .dma_req_o(m_dma_req_o), .dma_ack_i(dma_ack_i), .suspended_o(m_susp),
    .bit_clk_pad_i(bit_clk), .sync_pad_o(m_sync), .sdata_pad_o(m_sdo), .sdata_pad_i(sdata_i), .ac97_reset_pad_o_(m_rstn));

  function [31:0] d_occ0; input integer i; begin case (i)
    0: d_occ0 = 32'd16843009;
    1: d_occ0 = 32'd84215045;
    2: d_occ0 = 32'd151587081;
    3: d_occ0 = 32'd286778629;
    4: d_occ0 = 32'd3511775363;
    5: d_occ0 = 32'd2476970809;
    6: d_occ0 = 32'd1401122833;
    7: d_occ0 = 32'd1788949256;
    8: d_occ0 = 32'd3138487616;
    9: d_occ0 = 32'd1530417592;
    10: d_occ0 = 32'd3383260065;
    11: d_occ0 = 32'd563298787;
    12: d_occ0 = 32'd110735745;
    13: d_occ0 = 32'd51487115;
    14: d_occ0 = 32'd1678181635;
    15: d_occ0 = 32'd0;
    default: d_occ0 = 32'd0; endcase end endfunction
  function [31:0] d_occ1; input integer i; begin case (i)
    0: d_occ1 = 32'd257;
    1: d_occ1 = 32'd1285;
    2: d_occ1 = 32'd2313;
    3: d_occ1 = 32'd17017;
    4: d_occ1 = 32'd29465;
    5: d_occ1 = 32'd60289;
    6: d_occ1 = 32'd59784;
    7: d_occ1 = 32'd42401;
    8: d_occ1 = 32'd885;
    9: d_occ1 = 32'd38763;
    10: d_occ1 = 32'd30679;
    11: d_occ1 = 32'd0;
    default: d_occ1 = 32'd0; endcase end endfunction
  function [31:0] d_icc; input integer i; begin case (i)
    0: d_icc = 32'd65793;
    1: d_icc = 32'd328965;
    2: d_icc = 32'd592137;
    3: d_icc = 32'd14882841;
    4: d_icc = 32'd1416081;
    5: d_icc = 32'd1116565;
    6: d_icc = 32'd2208917;
    7: d_icc = 32'd3246345;
    8: d_icc = 32'd15827979;
    9: d_icc = 32'd15823233;
    10: d_icc = 32'd754089;
    11: d_icc = 32'd84321;
    12: d_icc = 32'd7813456;
    13: d_icc = 32'd0;
    default: d_icc = 32'd0; endcase end endfunction
  function [31:0] d_crac; input integer i; begin case (i)
    0: d_crac = 32'd2154968700;
    1: d_crac = 32'd2149598419;
    2: d_crac = 32'd2148729472;
    3: d_crac = 32'd2148572860;
    4: d_crac = 32'd2148832983;
    5: d_crac = 32'd2149620281;
    6: d_crac = 32'd1716430;
    7: d_crac = 32'd4267843;
    8: d_crac = 32'd8376920;
    9: d_crac = 32'd5989082;
    10: d_crac = 32'd1147807;
    11: d_crac = 32'd3718112;
    default: d_crac = 32'd0; endcase end endfunction
  function [31:0] d_intm; input integer i; begin case (i)
    0: d_intm = 32'd536870911;
    1: d_intm = 32'd536870911;
    2: d_intm = 32'd3;
    3: d_intm = 32'd28;
    4: d_intm = 32'd460175067;
    5: d_intm = 32'd0;
    6: d_intm = 32'd149260568;
    7: d_intm = 32'd433617782;
    8: d_intm = 32'd365973074;
    9: d_intm = 32'd231132606;
    default: d_intm = 32'd0; endcase end endfunction

  // ---------------- control state ----------------
  integer SCEN, SEED, N, RL, PRE, seed;
  integer cyc;
  integer bc_en, bc_half, bc_left, bc_stop;
  integer rst_left, first_rst_seen, first_rst_done, started_ck;
  integer wb_en, wb_active, wb_held;
  integer p_rst_permil, rst_max, p_retime_pm, half_lo, half_hi, p_stop_pm, stop_lo, stop_hi;  // random knobs
  integer k, r, sweep_k, next_ev, HALF, STEP;
  integer real_ck, real_post, gx_ck, gx_post, nprint_real, nprint_gx, loads, edges, sd_defined_post;
  reg prev_bc;
  reg [511:0] ev_cov;
  integer ev_n, ci;

  function integer urand; input integer lo; input integer hi;   // inclusive
    begin urand = lo + ({$random(seed)} % (hi - lo + 1)); end
  endfunction

  initial begin
    if (!$value$plusargs("SCEN=%d", SCEN)) SCEN = 0;
    if (!$value$plusargs("SEED=%d", SEED)) SEED = 1;
    if (!$value$plusargs("N=%d", N)) N = 40000;
    if (!$value$plusargs("RL=%d", RL)) RL = 4;
    if (!$value$plusargs("PRE=%d", PRE)) PRE = 3000;
    if (!$value$plusargs("HALF=%d", HALF)) HALF = 1;
    if (!$value$plusargs("STEP=%d", STEP)) STEP = 1;
    next_ev = -1;
    seed = SEED;
    cyc = 0; bc_en = 0; bc_half = 1; bc_left = 0; bc_stop = 0;
    rst_left = 0; first_rst_seen = 0; first_rst_done = 0; started_ck = 0;
    wb_en = 0; wb_active = 0; wb_held = 0;
    p_rst_permil = 0; rst_max = 2; p_retime_pm = 0; half_lo = 1; half_hi = 3; p_stop_pm = 0; stop_lo = 40; stop_hi = 700;
    real_ck = 0; real_post = 0; gx_ck = 0; gx_post = 0; nprint_real = 0; nprint_gx = 0; loads = 0; edges = 0;
    sd_defined_post = 0; sweep_k = 0; ev_cov = 0;
    // time 0: every input except rst_i is 0 (like diff_test.py)
    bit_clk = 0; sdata_i = 0; wb_data_i = 0; wb_addr_i = 0; wb_sel_i = 0; wb_we_i = 0; wb_cyc_i = 0; wb_stb_i = 0;
    dma_ack_i = 0; prev_bc = 0;
    $display("SCEN=%0d SEED=%0d N=%0d RL=%0d PRE=%0d", SCEN, SEED, N, RL, PRE);
  end

  // count bit-clock rising edges and load edges (golden ld) for the log
  always @(posedge bit_clk) begin edges = edges + 1; if (g.u2.ld === 1'b1) loads = loads + 1; end

  // ---------------- scenario control (decides reset and bit-clock knobs per cycle) ----------------
  task scenario_step;
    begin
      if (cyc == next_ev && ^g.u2.cnt !== 1'bx) ev_cov[{g.u2.cnt, bit_clk}] = 1'b1;   // sweep coverage
      case (SCEN)
        0: begin // like the hidden checker: reset 4 at start, rare short resets, half 1..3, rare stops
             if (cyc == 0) begin rst_left = RL; bc_en = 1; bc_half = 1; wb_en = 1;
               p_rst_permil = 2; rst_max = 2; p_retime_pm = 3; half_lo = 1; half_hi = 3; p_stop_pm = 1; stop_lo = 40; stop_hi = 700; end
           end
        1: begin // no bit clock from power-up through the first reset; clock starts later
             if (cyc == 0) rst_i = 1'b1;
             if (cyc == 10) rst_left = RL;
             if (cyc == 60) begin bc_en = 1; bc_half = 1; wb_en = 1; end
             if (cyc == 5000) begin p_rst_permil = 1; rst_max = 2; end
           end
        2: begin // bit clock runs before any reset (rst_i high), with a stop that self-initialises cnt
             if (cyc == 0) begin rst_i = 1'b1; bc_en = 1; bc_half = 1; end
             if (cyc == 500) bc_stop = 100;
             if (cyc == PRE) rst_left = RL;
             if (cyc == PRE + 20) wb_en = 1;
             if (cyc == PRE + 6000) begin p_rst_permil = 1; rst_max = 2; end
           end
        3: begin // long first reset with a fixed half=1 bit clock
             if (cyc == 0) begin rst_left = RL; bc_en = 1; bc_half = 1; end
             if (cyc == RL + 10) wb_en = 1;
           end
        4: begin // reset sweep: each reset lands D cycles after the previous one; D slides so the reset
                 // hits every frame position and both bit-clock phases (a reset realigns the frame)
             if (cyc == 0) begin rst_left = RL; bc_en = 1; bc_half = HALF; wb_en = 1; next_ev = 1000; end
             if (cyc == next_ev) begin
               rst_left = 1 + (sweep_k % 3);
               next_ev = cyc + rst_left + 520 * HALF + ((sweep_k * STEP) % (512 * HALF));
               sweep_k = sweep_k + 1; end
           end
        5: begin // suspend sweep: stop the bit clock 30..229 cycles (suspend realigns the frame) at sliding
                 // positions; every 4th stop starts with a reset, every 4th has a reset in the middle
             if (cyc == 0) begin rst_left = RL; bc_en = 1; bc_half = HALF; wb_en = 1; next_ev = 1000; end
             if (cyc == next_ev) begin
               bc_stop = 30 + ((sweep_k * 13) % 200);
               if (sweep_k % 4 == 1) rst_left = 1 + (sweep_k % 3);
               next_ev = cyc + bc_stop + 520 * HALF + ((sweep_k * STEP) % (512 * HALF));
               sweep_k = sweep_k + 1; end
             if (bc_stop == 15 && (sweep_k % 4 == 3)) rst_left = 2;     // reset in the middle of a stop
           end
        10: begin // short stops 1..45 cycles (below/around the suspend threshold) at sliding positions
             if (cyc == 0) begin rst_left = RL; bc_en = 1; bc_half = HALF; wb_en = 1; next_ev = 1000; end
             if (cyc == next_ev) begin
               bc_stop = 1 + (sweep_k % 45);
               next_ev = cyc + bc_stop + 300 + ((sweep_k * STEP) % (512 * HALF));
               sweep_k = sweep_k + 1; end
           end
        6: begin // slow bit clock (suspended between edges) for a long stretch, then fast again
             if (cyc == 0) begin rst_left = RL; bc_en = 1; bc_half = 1; wb_en = 1; end
             if (cyc == 2000) bc_half = 40;
             if (cyc == 32000) bc_half = 1;
             if (cyc == 20000) rst_left = 3;
           end
        7: begin // random mix incl. occasional long resets and slow clocks
             if (cyc == 0) begin rst_left = RL; bc_en = 1; bc_half = 1; wb_en = 1;
               p_rst_permil = 1; rst_max = 600; p_retime_pm = 2; half_lo = 1; half_hi = 60; p_stop_pm = 1; stop_lo = 1; stop_hi = 1000; end
           end
        8: begin // bit clock runs before any reset (no stop), then a long reset of RL cycles
             if (cyc == 0) begin rst_i = 1'b1; bc_en = 1; bc_half = 1; end
             if (cyc == PRE) rst_left = RL;
             if (cyc == PRE + RL + 10) wb_en = 1;
           end
        9: begin // reset while the bit clock is stopped, at sliding frame positions, then restart
             if (cyc == 0) begin rst_left = RL; bc_en = 1; bc_half = HALF; wb_en = 1; next_ev = 1000; end
             if (cyc == next_ev) begin
               bc_stop = 60 + (sweep_k % 50);
               next_ev = cyc + bc_stop + 520 * HALF + ((sweep_k * STEP) % (512 * HALF));
               sweep_k = sweep_k + 1; end
             if (bc_stop == 40) rst_left = 1 + (sweep_k % 3);
           end
      endcase
      // generic random knobs
      if (first_rst_done && p_rst_permil > 0 && rst_left == 0 && urand(0, 999) < p_rst_permil)
        rst_left = (rst_max > 2 && urand(0, 9) == 0) ? urand(3, rst_max) : urand(1, 2);
      if (p_retime_pm > 0 && urand(0, 9999) < p_retime_pm) bc_half = urand(half_lo, half_hi);
      if (p_stop_pm > 0 && bc_stop == 0 && urand(0, 9999) < p_stop_pm) bc_stop = urand(stop_lo, stop_hi);
    end
  endtask

  task wb_step;
    integer w;
    begin
      if (rst_left > 0) wb_active = 0;          // the harness abandons a transfer on reset
      if (wb_active) begin
        wb_held = wb_held + 1;
        if (g_wb_ack_o === 1'b1 || wb_held >= 8) wb_active = 0;     // this cycle is the transfer's last
      end else if (wb_en && urand(0, 99) < 55) begin
        wb_cyc_i = 1; wb_stb_i = 1; wb_active = 1; wb_held = 0; wb_data_i = $random(seed);
        w = urand(0, 99);
        if (w < 6)       begin wb_we_i = 1; wb_addr_i = 32'h04; wb_data_i = d_occ0(urand(0, 16 - 1)); end
        else if (w < 10) begin wb_we_i = 1; wb_addr_i = 32'h08; wb_data_i = d_occ1(urand(0, 12 - 1)); end
        else if (w < 13) begin wb_we_i = 1; wb_addr_i = 32'h0C; wb_data_i = d_icc(urand(0, 14 - 1)); end
        else if (w < 20) begin wb_we_i = 1; wb_addr_i = 32'h10; wb_data_i = d_crac(urand(0, 12 - 1)); end
        else if (w < 23) begin wb_we_i = 1; wb_addr_i = 32'h14; wb_data_i = d_intm(urand(0, 10 - 1)); end
        else if (w < 25) begin wb_we_i = 1; wb_addr_i = 32'h00; wb_data_i = urand(0, 3); end
        else if (w < 65) begin wb_we_i = 1; wb_addr_i = 32'h20 + 4 * urand(0, 5); end          // FIFO pushes
        else             begin wb_we_i = 0; wb_addr_i = 4 * urand(0, 17); end                 // reads incl. input FIFOs
      end else begin
        wb_cyc_i = urand(0, 1); wb_stb_i = wb_cyc_i ? 0 : urand(0, 1);
        wb_we_i = urand(0, 1); wb_addr_i = 4 * urand(0, 17); wb_data_i = $random(seed);
      end
    end
  endtask

  // ---------------- per-cycle driver at the falling edge of clk_i ----------------
  always @(negedge clk_i) begin
    scenario_step;
    // reset
    if (rst_left > 0) begin rst_i = 1'b0; rst_left = rst_left - 1; first_rst_seen = 1; end
    else if (first_rst_seen || rst_i === 1'b1) begin
      if (first_rst_seen && rst_i === 1'b0 && !first_rst_done) first_rst_done = 1;   // first reset released now
      rst_i = 1'b1;
    end
    // bit clock (changes only here, i.e. at clk_i falling edges)
    if (bc_stop > 0) bc_stop = bc_stop - 1;
    else if (bc_en) begin
      bc_left = bc_left - 1;
      if (bc_left <= 0) begin bit_clk = ~bit_clk; bc_left = bc_half; end
    end
    // other inputs
    sdata_i = (urand(0, 99) < 60);
    dma_ack_i = (urand(0, 19) == 0) ? (1 << urand(0, 8)) : 9'd0;
    wb_sel_i = urand(0, 15);
    wb_step;
    cyc = cyc + 1;
  end

  // the checker starts comparing after the rising edge that ends the first in-reset cycle
  always @(posedge clk_i) if (rst_i === 1'b0) started_ck = 1;

  // ---------------- comparison, 1 ns after each falling edge ----------------
  task cmp; input [31:0] gv; input [31:0] mv; input [8*16-1:0] nm;
    begin
      if (^gv !== 1'bx) begin
        if (mv !== gv) begin
          if (started_ck) real_ck = real_ck + 1;
          if (first_rst_done) real_post = real_post + 1;
          if (started_ck && nprint_real < 10) begin
            nprint_real = nprint_real + 1;
            $display("REAL t=%0t cyc=%0d %0s g=%h m=%h cnt=%0d post=%0d", $time, cyc, nm, gv, mv, g.u2.cnt, first_rst_done);
          end
        end
      end else if (^mv !== 1'bx) begin
        if (started_ck) gx_ck = gx_ck + 1;
        if (first_rst_done) gx_post = gx_post + 1;
        if (started_ck && nprint_gx < 6) begin
          nprint_gx = nprint_gx + 1;
          $display("GX   t=%0t cyc=%0d %0s g=%h m=%h cnt=%0d rst_i=%b post=%0d", $time, cyc, nm, gv, mv, g.u2.cnt, rst_i, first_rst_done);
        end
      end
    end
  endtask

  always @(negedge clk_i) begin
    #1;
    cmp({31'b0, g_sdo}, {31'b0, m_sdo}, "sdata_pad_o");
    cmp({31'b0, g_sync}, {31'b0, m_sync}, "sync_pad_o");
    cmp(g_wb_data_o, m_wb_data_o, "wb_data_o");
    cmp({31'b0, g_wb_ack_o}, {31'b0, m_wb_ack_o}, "wb_ack_o");
    cmp({31'b0, g_wb_err_o}, {31'b0, m_wb_err_o}, "wb_err_o");
    cmp({31'b0, g_int_o}, {31'b0, m_int_o}, "int_o");
    cmp({23'b0, g_dma_req_o}, {23'b0, m_dma_req_o}, "dma_req_o");
    cmp({31'b0, g_susp}, {31'b0, m_susp}, "suspended_o");
    cmp({31'b0, g_rstn}, {31'b0, m_rstn}, "reset_pad_o_");
    if (first_rst_done && (g_sdo === 1'b0 || g_sdo === 1'b1)) sd_defined_post = sd_defined_post + 1;
    if (cyc >= N) begin
      ev_n = 0; for (ci = 0; ci < 512; ci = ci + 1) ev_n = ev_n + ev_cov[ci];
      $display("RESULT SCEN=%0d SEED=%0d HALF=%0d cycles=%0d bitclk_edges=%0d loads=%0d sweep_events=%0d sweep_pos_covered=%0d/512 REAL_ck=%0d REAL_post=%0d GX_ck=%0d GX_post=%0d sdo_defined_cycles_post=%0d",
               SCEN, SEED, HALF, cyc, edges, loads, sweep_k, ev_n, real_ck, real_post, gx_ck, gx_post, sd_defined_post);
      $finish;
    end
  end
endmodule
