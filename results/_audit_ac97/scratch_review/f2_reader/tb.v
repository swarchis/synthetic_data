`timescale 1ns/1ps
module tb;
  reg clk = 0, rst = 0;
  reg [31:0] wdat = 0, adr = 0;
  reg we = 0, cyc = 0, stb = 0;
  reg bclk = 0, sdi = 0;
  reg [8:0] dack = 0;
  wire [31:0] rdat; wire ack, err, into, susp, sync, sdo, crst; wire [8:0] dreq;
  ac97_top dut(.clk_i(clk), .rst_i(rst), .wb_data_i(wdat), .wb_data_o(rdat), .wb_addr_i(adr),
    .wb_sel_i(4'hf), .wb_we_i(we), .wb_cyc_i(cyc), .wb_stb_i(stb), .wb_ack_o(ack), .wb_err_o(err),
    .int_o(into), .dma_req_o(dreq), .dma_ack_i(dack), .suspended_o(susp),
    .bit_clk_pad_i(bclk), .sync_pad_o(sync), .sdata_pad_o(sdo), .sdata_pad_i(sdi),
    .ac97_reset_pad_o_(crst));
  always #5 clk = ~clk;             // rising at 5,15,25..., falling at 10,20,...
  integer cyc_n = 0;
  always @(posedge clk) cyc_n <= cyc_n + 1;
  // bit clock toggles on clk falling edges every 2 cycles
  integer bc = 0;
  always @(negedge clk) begin bc = bc + 1; if (bc % 2 == 0) bclk <= ~bclk; end
  integer i, held, ackcyc;
  // drive at a falling edge, hold until ACK seen (ACK cycle included), max_hold 8, like drivers.py
  task xfer(input w, input [31:0] a, input [31:0] d, output integer ack_in);
    begin
      cyc = 1; stb = 1; we = w; adr = a; wdat = d;   // called right at a falling edge
      held = 0; ack_in = 0;
      // transfer's cycle k is the clk cycle whose ending edge samples it; ACK is seen at falling edge
      forever begin
        @(negedge clk);
        held = held + 1;
        if (ack) begin ack_in = held + 1; @(negedge clk); disable xfer; end
        if (held >= 8) begin ack_in = 0; disable xfer; end
      end
    end
  endtask
  integer a0,a1,a2,a3,a4;
  reg [31:0] rv;
  task do_read(input [31:0] a, output [31:0] v, output integer ack_in);
    begin
      cyc = 1; stb = 1; we = 0; adr = a; wdat = 0; held = 0; ack_in = 0; v = 32'hx;
      forever begin
        @(negedge clk);
        held = held + 1;
        if (ack) begin ack_in = held + 1; v = rdat; @(negedge clk); disable do_read; end
        if (held >= 8) begin ack_in = 0; disable do_read; end
      end
    end
  endtask
  task idle; begin cyc = 0; stb = 0; we = 0; @(negedge clk); end endtask
  integer crst_low_seen;
  always @(posedge clk) if (cyc_n > 400 && crst === 1'b0) crst_low_seen = crst_low_seen + 1;
  initial begin
    crst_low_seen = 0;
    @(negedge clk); @(negedge clk); @(negedge clk); rst = 1;
    for (i = 0; i < 400; i = i + 1) @(negedge clk);
    $display("t=%0t crst=%b (cold reset done)", $time, crst);
    // Scenario 1: INTM chain
    xfer(1, 32'h00000014, 32'h1,  a0);
    xfer(1, 32'h20000014, 32'h2,  a1);
    xfer(1, 32'h00000014, 32'h4,  a2);
    xfer(1, 32'h20000014, 32'h8,  a3);
    xfer(1, 32'h20000014, 32'h10, a4);
    $display("S1: ACK cycle number of each transfer (0 = no ACK in 8 cycles): W0=%0d W1=%0d W2=%0d W3=%0d W4=%0d", a0,a1,a2,a3,a4);
    idle; idle;
    do_read(32'h00000014, rv, a0);
    $display("S1: INTM read = %h (ack step %0d)", rv, a0);
    idle; idle; idle;
    // Scenario 2: CSR cold reset via unselected chain
    xfer(1, 32'h00000004, 32'h0, a0);
    xfer(1, 32'h20000000, 32'h0, a1);
    xfer(1, 32'h20000000, 32'h1, a2);
    $display("S2: A=%0d B=%0d C=%0d ; crst low cycles after 400 so far = %0d", a0, a1, a2, crst_low_seen);
    idle; for (i = 0; i < 20; i = i + 1) @(negedge clk);
    $display("S2: crst=%b, crst low cycles = %0d", crst, crst_low_seen);
    // Control: selected CSR write of 1
    xfer(1, 32'h00000000, 32'h1, a0);
    idle; for (i = 0; i < 5; i = i + 1) @(negedge clk);
    $display("Control: selected CSR=1 ack step %0d, crst=%b, crst low cycles = %0d", a0, crst, crst_low_seen);
    $finish;
  end
endmodule
