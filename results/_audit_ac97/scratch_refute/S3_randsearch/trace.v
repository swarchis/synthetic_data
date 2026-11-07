`timescale 1ns/1ps
// Second root module: prints golden vs mutant serial-out state 1 ns after every rising bit-clock edge
// whose clk_i cycle index is in [TLO, THI].
module trace;
  integer TLO, THI;
  initial begin
    if (!$value$plusargs("TLO=%d", TLO)) TLO = -1;
    if (!$value$plusargs("THI=%d", THI)) THI = -1;
  end
  always @(posedge tb.bit_clk) begin
    #1;
    if (tb.cyc >= TLO && tb.cyc <= THI)
      $display("cyc=%0d rst_i=%b ld(next)=%b cnt=%0d | G slt10=%h slt9[0]=%b sdo=%b | M slt10=%h slt9[0]=%b sdo=%b",
               tb.cyc, tb.rst_i, tb.g.u2.ld, tb.g.u2.cnt,
               tb.g.u0.slt10_r, tb.g.u0.slt9_r[0], tb.g_sdo,
               tb.m.u0.slt10_r, tb.m.u0.slt9_r[0], tb.m_sdo);
  end
endmodule
