// Unit-level differential test of ac97_wb_if: golden vs mutant S4, same inputs, 4-state compare.
// Inputs change only on clk falling edges. Registers power up X (no initial values).
// +mode=0: fully random bus every cycle (ILLEGAL master: WE/ADR may change mid-transfer)
// +mode=1: legal master: holds CYC/STB/WE/ADR/DAT until golden ACK (or a timeout for unselected
//          accesses), random idle gaps or back-to-back transfers
// +mode=2: random-length bursts holding the bus, then random changes (ILLEGAL)
`timescale 1ns/1ps
module tb;
  reg clk = 0;
  reg rst = 0;
  reg [31:0] wb_data_i = 0, wb_addr_i = 0;
  reg [3:0] wb_sel_i = 0;
  reg wb_we_i = 0, wb_cyc_i = 0, wb_stb_i = 0;
  reg [31:0] rf_din = 0, i3_din = 0, i4_din = 0, i6_din = 0;

  wire [31:0] g_data_o, m_data_o, g_dout, m_dout;
  wire g_ack, m_ack, g_err, m_err;
  wire [3:0] g_adr, m_adr;
  wire g_rf_we, m_rf_we, g_rf_re, m_rf_re;
  wire g_o3, m_o3, g_o4, m_o4, g_o6, m_o6, g_o7, m_o7, g_o8, m_o8, g_o9, m_o9;
  wire g_i3, m_i3, g_i4, m_i4, g_i6, m_i6;

  ac97_wb_if g(.clk(clk), .rst(rst), .wb_data_i(wb_data_i), .wb_data_o(g_data_o), .wb_addr_i(wb_addr_i),
    .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i), .wb_stb_i(wb_stb_i), .wb_ack_o(g_ack),
    .wb_err_o(g_err), .adr(g_adr), .dout(g_dout), .rf_din(rf_din), .i3_din(i3_din), .i4_din(i4_din),
    .i6_din(i6_din), .rf_we(g_rf_we), .rf_re(g_rf_re), .o3_we(g_o3), .o4_we(g_o4), .o6_we(g_o6),
    .o7_we(g_o7), .o8_we(g_o8), .o9_we(g_o9), .i3_re(g_i3), .i4_re(g_i4), .i6_re(g_i6));
  ac97_wb_if_mut m(.clk(clk), .rst(rst), .wb_data_i(wb_data_i), .wb_data_o(m_data_o), .wb_addr_i(wb_addr_i),
    .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i), .wb_stb_i(wb_stb_i), .wb_ack_o(m_ack),
    .wb_err_o(m_err), .adr(m_adr), .dout(m_dout), .rf_din(rf_din), .i3_din(i3_din), .i4_din(i4_din),
    .i6_din(i6_din), .rf_we(m_rf_we), .rf_re(m_rf_re), .o3_we(m_o3), .o4_we(m_o4), .o6_we(m_o6),
    .o7_we(m_o7), .o8_we(m_o8), .o9_we(m_o9), .i3_re(m_i3), .i4_re(m_i4), .i6_re(m_i6));

  wire [127:0] gv = {g_data_o, g_dout, g_ack, g_err, g_adr, g_rf_we, g_rf_re, g_o3, g_o4, g_o6, g_o7, g_o8, g_o9, g_i3, g_i4, g_i6, g.re2};
  wire [127:0] mv = {m_data_o, m_dout, m_ack, m_err, m_adr, m_rf_we, m_rf_re, m_o3, m_o4, m_o6, m_o7, m_o8, m_o9, m_i3, m_i4, m_i6, m.re2};

  integer seed0, seed, mode, cycles, cyc_n, mism, n_re, n_rfwe, n_trig, n_x, hold, held, active, n_acc;
  reg [31:0] addrs [0:15];
  reg [31:0] cur_adr, cur_dat; reg cur_we;

  always #5 clk = ~clk;

  task pick_addr; begin cur_adr = addrs[$random(seed) & 15]; end endtask

  initial begin
    addrs[0] = 32'h00; addrs[1] = 32'h04; addrs[2] = 32'h10; addrs[3] = 32'h14; addrs[4] = 32'h18;
    addrs[5] = 32'h1C; addrs[6] = 32'h20; addrs[7] = 32'h38; addrs[8] = 32'h3C; addrs[9] = 32'h40;
    addrs[10] = 32'h7C; addrs[11] = 32'h2000_0000; addrs[12] = 32'hE000_0018; addrs[13] = 32'h0FFF_FF84;
    addrs[14] = 32'h1000_0038; addrs[15] = 32'h13;
    if (!$value$plusargs("seed=%d", seed)) seed = 1;
    seed0 = seed;
    if (!$value$plusargs("mode=%d", mode)) mode = 0;
    if (!$value$plusargs("cycles=%d", cycles)) cycles = 100000;
    mism = 0; n_re = 0; n_rfwe = 0; n_trig = 0; n_x = 0; active = 0; held = 0; hold = 0; n_acc = 0;
    // +x0=1: the first rising edge (5 ns) already sees CYC=STB=1, so the power-up X state of the
    // handshake flops is not flushed by an idle edge and can persist into the random traffic.
    if ($test$plusargs("x0")) begin wb_cyc_i = 1; wb_stb_i = 1; wb_we_i = seed[0]; end
    for (cyc_n = 0; cyc_n < cycles; cyc_n = cyc_n + 1) begin
      @(negedge clk);
      wb_sel_i = $random(seed); rf_din = $random(seed); i3_din = $random(seed); i4_din = $random(seed);
      i6_din = $random(seed); rst = $random(seed);
      if (mode == 0) begin
        wb_cyc_i = $random(seed); wb_stb_i = $random(seed); wb_we_i = $random(seed);
        pick_addr; wb_addr_i = cur_adr; wb_data_i = $random(seed);
      end else if (mode == 1) begin
        if (active) begin
          held = held + 1;
          if (g_ack === 1'b1 || held >= 8) active = 0;   // the ACK cycle (or timeout) is the last
          // hold everything
        end else if (($random(seed) & 3) == 0) begin      // idle cycle: CYC and STB not both high
          wb_cyc_i = $random(seed); wb_stb_i = wb_cyc_i ? 1'b0 : $random(seed);
          wb_we_i = $random(seed); pick_addr; wb_addr_i = cur_adr; wb_data_i = $random(seed);
        end else begin                                     // start a transfer (maybe back-to-back)
          wb_cyc_i = 1; wb_stb_i = 1; wb_we_i = $random(seed); pick_addr; wb_addr_i = cur_adr;
          wb_data_i = $random(seed); active = 1; held = 0;
        end
      end else begin
        if (hold > 0) hold = hold - 1;
        else begin
          wb_cyc_i = $random(seed); wb_stb_i = $random(seed); wb_we_i = $random(seed);
          pick_addr; wb_addr_i = cur_adr; wb_data_i = $random(seed); hold = $random(seed) & 7;
        end
      end
      // just before the next rising edge: compare everything (4-state) and count activation events
      #4.9;
      begin
        if (gv !== mv) begin
          mism = mism + 1;
          if (mism <= 5) $display("MISMATCH cycle %0d: g=%h m=%h", cyc_n, gv, mv);
        end
        if (g.re === 1'b1) n_re = n_re + 1;
        if (g.rf_we === 1'b1) n_rfwe = n_rfwe + 1;
        if ((g.re === 1'b1 && g.rf_we !== 1'b0) || (g.re !== 1'b0 && g.re !== 1'b1 && g.rf_we === 1'b1)) n_trig = n_trig + 1;
        if (^gv === 1'bx) n_x = n_x + 1;
        if (g_ack === 1'b1) n_acc = n_acc + 1;
      end
    end
    $display("RESULT mode=%0d seed=%0d cycles=%0d mismatches=%0d re=%0d rf_we=%0d trigger=%0d acks=%0d cycles_with_X=%0d",
             mode, seed0, cycles, mism, n_re, n_rfwe, n_trig, n_acc, n_x);
    $finish;
  end
endmodule
