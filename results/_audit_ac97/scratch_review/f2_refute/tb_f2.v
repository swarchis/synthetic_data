`timescale 1ns/1ps
// Independent check of finding F2: write chains where the previous write was an
// unselected write accepted through the "exception".
// Master mimics scripts/drivers.py WishboneDriver: inputs change on clk_i falling
// edges; at each falling edge the master looks at wb_ack_o; when it is 1 the
// transfer is still held for that cycle, and the next transfer starts at the
// following falling edge. Gives up after held = 8 (max_hold).
module tb;
  reg clk_i = 0, rst_i = 1;
  reg [31:0] wb_data_i = 0, wb_addr_i = 0;
  reg [3:0] wb_sel_i = 0;
  reg wb_we_i = 0, wb_cyc_i = 0, wb_stb_i = 0;
  wire [31:0] wb_data_o;
  wire wb_ack_o, wb_err_o, int_o, suspended_o, sync_pad_o, sdata_pad_o, ac97_reset_pad_o_;
  wire [8:0] dma_req_o;
  reg [8:0] dma_ack_i = 0;
  reg bit_clk_pad_i = 0, sdata_pad_i = 0;

  ac97_top dut(.clk_i(clk_i), .rst_i(rst_i),
    .wb_data_i(wb_data_i), .wb_data_o(wb_data_o), .wb_addr_i(wb_addr_i), .wb_sel_i(wb_sel_i),
    .wb_we_i(wb_we_i), .wb_cyc_i(wb_cyc_i), .wb_stb_i(wb_stb_i), .wb_ack_o(wb_ack_o), .wb_err_o(wb_err_o),
    .int_o(int_o), .dma_req_o(dma_req_o), .dma_ack_i(dma_ack_i), .suspended_o(suspended_o),
    .bit_clk_pad_i(bit_clk_pad_i), .sync_pad_o(sync_pad_o), .sdata_pad_o(sdata_pad_o),
    .sdata_pad_i(sdata_pad_i), .ac97_reset_pad_o_(ac97_reset_pad_o_));

  always #5 clk_i = ~clk_i;

  // bit clock: toggles every 2 clk_i cycles, only on clk_i falling edges
  integer bc = 0;
  always @(negedge clk_i) begin
    bc = bc + 1;
    if (bc == 2) begin bc = 0; bit_clk_pad_i <= ~bit_clk_pad_i; end
  end

  // log reset pad changes
  reg rp_prev = 1'bx;
  integer cyc = 0;
  always @(posedge clk_i) cyc = cyc + 1;
  always @(ac97_reset_pad_o_) $display("  [t=%0t cyc=%0d] ac97_reset_pad_o_ -> %b", $time, cyc, ac97_reset_pad_o_);

  integer ackc;
  reg [31:0] rdata;

  // Called right after a clk_i falling edge.
  task xfer(input we_, input [31:0] a, input [31:0] d, output integer ack_in_cycle, output [31:0] rd);
    integer held; reg done;
    begin
      wb_cyc_i = 1; wb_stb_i = 1; wb_we_i = we_; wb_addr_i = a; wb_data_i = d;
      held = 0; done = 0; ack_in_cycle = 0; rd = 32'hx;
      while (!done) begin
        @(negedge clk_i);
        held = held + 1;
        if (wb_ack_o === 1'b1) begin ack_in_cycle = held + 1; rd = wb_data_o; done = 1; end
        else if (held >= 8) done = 1;
      end
      @(negedge clk_i);  // signals held through the ACK cycle (or the 9th cycle)
    end
  endtask

  task idle(input integer n);
    integer i;
    begin
      wb_cyc_i = 0; wb_stb_i = 0; wb_we_i = 0; wb_addr_i = 0; wb_data_i = 0;
      for (i = 0; i < n; i = i + 1) @(negedge clk_i);
    end
  endtask

  task show(input [8*24-1:0] name, input integer got, input integer prose);
    $display("%0s: ack in transfer cycle %0d (0 = never)  | prose predicts %0d  %0s", name, got, prose,
             (got == prose) ? "" : "<-- DIFFERS");
  endtask

  initial begin
    @(negedge clk_i);
    rst_i = 0; repeat (4) @(negedge clk_i); rst_i = 1;
    repeat (400) @(negedge clk_i);
    $display("after power-up: ac97_reset_pad_o_ = %b", ac97_reset_pad_o_);

    // ---- Chain 1 (INTM) ----
    idle(5);
    xfer(1, 32'h00000014, 32'h1,  ackc, rdata); show("W0 wr 0x00000014=1   ", ackc, 3);
    xfer(1, 32'h20000014, 32'h2,  ackc, rdata); show("W1 wr 0x20000014=2   ", ackc, 2);
    xfer(1, 32'h00000014, 32'h4,  ackc, rdata); show("W2 wr 0x00000014=4   ", ackc, 2);
    xfer(1, 32'h20000014, 32'h8,  ackc, rdata); show("W3 wr 0x20000014=8   ", ackc, 2);
    xfer(1, 32'h20000014, 32'h10, ackc, rdata); show("W4 wr 0x20000014=0x10", ackc, 2);
    idle(3);
    xfer(0, 32'h00000014, 32'h0,  ackc, rdata);
    $display("R  rd 0x00000014: ack cycle %0d, data = 0x%08h (prose predicts 0x00000010)", ackc, rdata);

    // ---- Chain 2: port-visible variant ----
    idle(5);
    $display("chain 2 start: ac97_reset_pad_o_ = %b", ac97_reset_pad_o_);
    xfer(1, 32'h00000004, 32'h0, ackc, rdata); show("A  wr 0x00000004=0   ", ackc, 3);
    xfer(1, 32'h20000000, 32'h0, ackc, rdata); show("B  wr 0x20000000=0   ", ackc, 2);
    xfer(1, 32'h20000000, 32'h1, ackc, rdata); show("C  wr 0x20000000=1   ", ackc, 2);
    idle(20);
    $display("20 cycles after C: ac97_reset_pad_o_ = %b (prose predicts 0)", ac97_reset_pad_o_);

    // ---- Control: same as chain 2 but C is selected ----
    idle(5);
    xfer(1, 32'h00000004, 32'h0, ackc, rdata); show("A' wr 0x00000004=0   ", ackc, 3);
    xfer(1, 32'h20000000, 32'h0, ackc, rdata); show("B' wr 0x20000000=0   ", ackc, 2);
    xfer(1, 32'h00000000, 32'h1, ackc, rdata); show("C' wr 0x00000000=1   ", ackc, 2);
    idle(5);
    $display("5 cycles after C': ac97_reset_pad_o_ = %b", ac97_reset_pad_o_);

    // ---- Control 2: selected write then unselected (exception) then unselected word-0 write of 1,
    //      but W_prev selected: should be accepted per both prose and RTL ----
    idle(400);
    $display("before control 2: ac97_reset_pad_o_ = %b", ac97_reset_pad_o_);
    xfer(1, 32'h00000004, 32'h0, ackc, rdata); show("D  wr 0x00000004=0   ", ackc, 3);
    xfer(1, 32'h20000000, 32'h1, ackc, rdata); show("E  wr 0x20000000=1   ", ackc, 2);
    idle(5);
    $display("5 cycles after E: ac97_reset_pad_o_ = %b (both readings predict 0)", ac97_reset_pad_o_);
    $finish;
  end
endmodule
