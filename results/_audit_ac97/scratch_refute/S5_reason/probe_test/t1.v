module t; integer a = 3;
final begin $display("FINAL a=%0d", a); end
initial #5 $finish;
endmodule
