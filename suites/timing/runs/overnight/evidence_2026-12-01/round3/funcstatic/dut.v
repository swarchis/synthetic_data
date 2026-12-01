module top(input clk, input [7:0] a, output reg [7:0] y);
  // non-automatic function: its local s is static storage in simulation
  function [7:0] f; input [7:0] x; reg [7:0] s; begin if (x[0]) s = x; f = s; end endfunction
  always @(posedge clk) y <= f(a);
endmodule
