module t; integer a = 3;
final $display("FINAL a=%0d", a);
initial #5 $finish;
endmodule
