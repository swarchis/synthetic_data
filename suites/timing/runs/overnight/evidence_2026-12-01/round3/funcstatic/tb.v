module tb;
  reg clk = 0; reg [7:0] a = 0; wire [7:0] y; integer i; reg [31:0] seed = 7;
  top u (.clk(clk), .a(a), .y(y));
  initial begin
    for (i = 0; i < 40; i = i + 1) begin
      a = $random(seed); #5 clk = 1; #5 clk = 0;
      $display("STEP %0d a=%02h y=%02h", i, a, y);
    end
    $finish;
  end
endmodule
