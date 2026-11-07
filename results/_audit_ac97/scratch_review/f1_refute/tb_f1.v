`timescale 1ns/1ps
// F1 check: does the CRAC write data [15:0] (slot 2 bits 19:4 on sdata_pad_o) reset?
// clk_i period 10 (rise at 5,15,..; fall at 10,20,..). bit_clk_pad_i toggles on every
// 2nd clk_i falling edge (half period = 2 clk_i cycles). Inputs change 1-2 ns after a
// clk_i falling edge, so nothing coincides with a clk_i rising edge or a bit clock edge.
module tb;
  reg clk_i = 0;
  reg rst_i = 0;
  reg [31:0] wb_data_i = 0;
  wire [31:0] wb_data_o;
  reg [31:0] wb_addr_i = 0;
  reg [3:0] wb_sel_i = 4'hf;
  reg wb_we_i = 0, wb_cyc_i = 0, wb_stb_i = 0;
  wire wb_ack_o, wb_err_o, int_o;
  wire [8:0] dma_req_o;
  reg [8:0] dma_ack_i = 0;
  wire suspended_o;
  reg bit_clk_pad_i = 0;
  wire sync_pad_o, sdata_pad_o;
  reg sdata_pad_i = 0;
  wire ac97_reset_pad_o_;

  ac97_top dut(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(wb_data_o),
    .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
    .wb_stb_i(wb_stb_i), .wb_ack_o(wb_ack_o), .wb_err_o(wb_err_o), .int_o(int_o),
    .dma_req_o(dma_req_o), .dma_ack_i(dma_ack_i), .suspended_o(suspended_o),
    .bit_clk_pad_i(bit_clk_pad_i), .sync_pad_o(sync_pad_o), .sdata_pad_o(sdata_pad_o),
    .sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(ac97_reset_pad_o_));

  always #5 clk_i = ~clk_i;

  integer nf = 0;
  always @(negedge clk_i) begin
    nf = nf + 1;
    if (nf % 2 == 0) bit_clk_pad_i <= ~bit_clk_pad_i;
  end

  // Frame decode from sdata_pad_o, sampled mid-bit (bit clock falling edge).
  // Frame bit j is on sdata_pad_o while the frame counter equals 2 + j (spec, Transmit side).
  // The counter value is used only to index bits; the data comes from the port.
  reg [255:0] fb;
  integer nbits = 0;
  integer frame_no = 0;
  integer j;
  always @(negedge bit_clk_pad_i) begin
    j = (dut.u2.cnt - 8'd2) & 8'hff;
    fb[255 - j] = sdata_pad_o;
    nbits = nbits + 1;
    if (dut.u2.cnt == 8'd1) begin
      $display("t=%0t frame %0d full=%0d sdata_pad_o: slot0=%h slot1=%h slot2=%h | rst_i=%b (internal crac_r=%h crac_dout_r=%h)",
               $time, frame_no, nbits >= 256, fb[255:240], fb[239:220], fb[219:200], rst_i,
               dut.u13.crac_r, dut.u13.crac_dout_r);
      frame_no = frame_no + 1;
      nbits = 0;
    end
  end

  task wb_write(input [31:0] a, input [31:0] d);
    begin
      @(negedge clk_i); #1;
      wb_cyc_i = 1; wb_stb_i = 1; wb_we_i = 1; wb_addr_i = a; wb_data_i = d;
      @(negedge clk_i);
      while (wb_ack_o !== 1'b1) @(negedge clk_i);
      @(posedge clk_i); #1;
      wb_cyc_i = 0; wb_stb_i = 0; wb_we_i = 0;
    end
  endtask

  task wb_read(input [31:0] a, output [31:0] d);
    begin
      @(negedge clk_i); #1;
      wb_cyc_i = 1; wb_stb_i = 1; wb_we_i = 0; wb_addr_i = a;
      @(negedge clk_i);
      while (wb_ack_o !== 1'b1) @(negedge clk_i);
      d = wb_data_o;
      @(posedge clk_i); #1;
      wb_cyc_i = 0; wb_stb_i = 0;
    end
  endtask

  task do_reset(input integer n);
    begin
      @(negedge clk_i); #2;
      rst_i = 0;
      $display("t=%0t rst_i -> 0", $time);
      repeat (n) @(posedge clk_i);
      @(negedge clk_i); #2;
      rst_i = 1;
      $display("t=%0t rst_i -> 1", $time);
    end
  endtask

  reg [31:0] rd;
  initial begin
    $display("=== (a) power-up: rst_i = 0 for 5 cycles, no CRAC write");
    rst_i = 0;
    repeat (5) @(posedge clk_i);
    @(negedge clk_i); #2; rst_i = 1;
    $display("t=%0t rst_i -> 1", $time);
    repeat (3*1024 + 100) @(posedge clk_i);

    $display("=== (b) CRAC write 0x0012ABCD (addr 0x10) at t=%0t", $time);
    wb_write(32'h10, 32'h0012ABCD);
    wb_read(32'h10, rd); $display("t=%0t CRAC read before reset = %h", $time, rd);
    repeat (2*1024 + 100) @(posedge clk_i);
    do_reset(3);
    wb_read(32'h10, rd); $display("t=%0t CRAC read after reset = %h", $time, rd);
    repeat (3*1024 + 100) @(posedge clk_i);

    $display("=== (c) second reset, 6 cycles, still no CRAC write");
    do_reset(6);
    repeat (2*1024 + 100) @(posedge clk_i);

    $display("=== (d) CRAC write 0x00345678 issued while rst_i = 0");
    @(negedge clk_i); #2; rst_i = 0; $display("t=%0t rst_i -> 0", $time);
    wb_write(32'h10, 32'h00345678);
    $display("t=%0t write acked during reset; internal crac_r=%h crac_dout_r=%h", $time, dut.u13.crac_r, dut.u13.crac_dout_r);
    repeat (2) @(posedge clk_i);
    @(negedge clk_i); #2; rst_i = 1; $display("t=%0t rst_i -> 1", $time);
    wb_read(32'h10, rd); $display("t=%0t CRAC read after reset-time write = %h", $time, rd);
    repeat (2*1024 + 100) @(posedge clk_i);
    $finish;
  end
endmodule
