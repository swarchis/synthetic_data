`timescale 1ns/10ps
// Checks the prose claim: "a write starting in the cycle right after the ACK cycle of a write is
// acknowledged in its second cycle (WR1 is already set)" and "a write that starts right after a
// write's ACK cycle is accepted even if unselected", when the previous write was itself unselected.
module tb;
  reg clk_i = 0, rst_i = 0;
  reg [31:0] wb_data_i = 0, wb_addr_i = 0;
  reg [3:0] wb_sel_i = 4'hf;
  reg wb_we_i = 0, wb_cyc_i = 0, wb_stb_i = 0;
  wire [31:0] wb_data_o; wire wb_ack_o, wb_err_o, int_o; wire [8:0] dma_req_o;
  reg [8:0] dma_ack_i = 0;
  wire suspended_o, sync_pad_o, sdata_pad_o, ac97_reset_pad_o_;
  reg bit_clk_pad_i = 0, sdata_pad_i = 0;

  ac97_top dut(.clk_i(clk_i), .rst_i(rst_i), .wb_data_i(wb_data_i), .wb_data_o(wb_data_o),
    .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i), .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i),
    .wb_stb_i(wb_stb_i), .wb_ack_o(wb_ack_o), .wb_err_o(wb_err_o), .int_o(int_o),
    .dma_req_o(dma_req_o), .dma_ack_i(dma_ack_i), .suspended_o(suspended_o),
    .bit_clk_pad_i(bit_clk_pad_i), .sync_pad_o(sync_pad_o), .sdata_pad_o(sdata_pad_o),
    .sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(ac97_reset_pad_o_));

  always #5 clk_i = ~clk_i;

  // hold-until-ACK master; called at a falling edge; returns at the falling edge after the ACK cycle
  task wb_xfer(input we, input [31:0] a, input [31:0] d, output integer ackcyc, output [31:0] rdata);
    integer k;
    begin
      wb_cyc_i = 1; wb_stb_i = 1; wb_we_i = we; wb_addr_i = a; wb_data_i = d;
      ackcyc = -1; k = 0; rdata = 32'hx;
      while (ackcyc < 0 && k < 8) begin
        k = k + 1;
        @(posedge clk_i); #1;
        if (wb_ack_o === 1'b1) begin ackcyc = k + 1; rdata = wb_data_o; end
        @(negedge clk_i);
      end
      if (ackcyc > 0) @(negedge clk_i);
    end
  endtask

  task idle(input integer n);
    integer k;
    begin
      wb_cyc_i = 0; wb_stb_i = 0; wb_we_i = 0;
      for (k = 0; k < n; k = k + 1) @(negedge clk_i);
    end
  endtask

  integer c; reg [31:0] r;
  initial begin
    @(negedge clk_i); @(negedge clk_i); @(negedge clk_i); @(negedge clk_i);
    rst_i = 1;
    idle(3);
    wb_xfer(1, 32'h0000_0014, 32'h1, c, r); $display("W0 selected   INTM<=1 : ACK in cycle %0d", c);
    wb_xfer(1, 32'h2000_0014, 32'h2, c, r); $display("W1 UNselected INTM<=2 : ACK in cycle %0d", c);
    wb_xfer(1, 32'h0000_0014, 32'h4, c, r); $display("W2 selected   INTM<=4 : ACK in cycle %0d  (prose: 2)", c);
    wb_xfer(1, 32'h2000_0014, 32'h8, c, r); $display("W3 UNselected INTM<=8 : ACK in cycle %0d", c);
    wb_xfer(1, 32'h2000_0014, 32'h10, c, r); $display("W4 UNselected INTM<=16: ACK in cycle %0d  (prose: accepted)", c);
    idle(2);
    wb_xfer(0, 32'h0000_0014, 32'h0, c, r); $display("read INTM = %h (ACK cycle %0d)", r, c);
    $finish;
  end
endmodule
