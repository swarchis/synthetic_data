`timescale 1ns / 10ps
// Reviewer wb_r1 testbench: holding Wishbone master, back-to-back transfers, CRAC reset check.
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

// bit clock: toggles on clk_i falling edges every 2 clk cycles (each level lasts 2 clk periods)
integer bdiv = 0;
always @(negedge clk_i) begin
  bdiv = bdiv + 1;
  if (bdiv == 2) begin bdiv = 0; bit_clk_pad_i <= ~bit_clk_pad_i; end
end

integer cycle = 0;
always @(posedge clk_i) cycle = cycle + 1;

// one transfer from a holding master; starts at the next falling edge; returns the transfer cycle
// number (1 = first) in which ACK was high, or 0 if none within maxhold cycles
task xfer(input we, input [31:0] adr, input [31:0] dat, input integer maxhold, output integer ack_at);
  integer n;
  begin
    @(negedge clk_i);
    wb_cyc_i = 1; wb_stb_i = 1; wb_we_i = we; wb_addr_i = adr; wb_data_i = dat;
    n = 1; ack_at = 0;
    while (ack_at == 0 && n < maxhold) begin
      @(negedge clk_i);
      n = n + 1;
      if (wb_ack_o === 1'b1) ack_at = n;   // this cycle is the ACK cycle: inputs stay held through it
    end
  end
endtask

task idle(input integer k);
  integer i;
  begin
    for (i = 0; i < k; i = i + 1) begin
      @(negedge clk_i);
      wb_cyc_i = 0; wb_stb_i = 0; wb_we_i = 0; wb_addr_i = 32'h0; wb_data_i = 32'h0;
    end
  end
endtask

// capture slot 2 bits 19:4 of the next frame from sdata_pad_o, sampled mid-bit (falling bit clock edge)
// bit j of the frame is on sdata_pad_o while the frame counter equals 2 + j; slot 2 bits 19..4 are j = 36..51
reg [15:0] slot2 = 0;
reg [15:0] slot1hi = 0;
reg [15:0] slot0 = 0;
integer got_frame = 0;
always @(negedge bit_clk_pad_i) begin
  if (dut.u2.cnt >= 2 && dut.u2.cnt <= 17) slot0[15 - (dut.u2.cnt - 2)] = sdata_pad_o;
  if (dut.u2.cnt >= 38 && dut.u2.cnt <= 53) slot2[15 - (dut.u2.cnt - 38)] = sdata_pad_o;
  if (dut.u2.cnt == 54) got_frame = got_frame + 1;
end

integer a1, a2, a3, a4, i;
initial begin
  rst_i = 0;
  repeat (6) @(negedge clk_i);
  rst_i = 1;
  idle(3);

  idle(300);
  $display("pad before chain = %b", ac97_reset_pad_o_);
  // ---------- Test 1: handshake chains ----------
  $display("--- chain: selected write, unselected write, unselected write (back to back)");
  xfer(1, 32'h0000_0004, 32'h0000_0000, 12, a1);   // A: OCC0 (selected)
  xfer(1, 32'h2000_0000, 32'h0000_0000, 12, a2);   // B: unselected, right after A's ACK cycle
  xfer(1, 32'h2000_0000, 32'h0000_0001, 12, a3);   // C: unselected, right after B's ACK cycle
  $display("A ack in cycle %0d, B ack in cycle %0d, C ack in cycle %0d (0 = never)", a1, a2, a3);
  idle(3);
  $display("pad after chain with C = CSR data 1 (if C had been accepted, rst_force would drop it) = %b", ac97_reset_pad_o_);
  // control: an accepted CSR write with bit 0 = 1 does drop the pad
  xfer(1, 32'h0000_0000, 32'h0000_0001, 12, a1);
  idle(3);
  $display("control: selected CSR write data 1, ack cycle %0d, pad now = %b", a1, ac97_reset_pad_o_);
  idle(300);

  $display("--- chain: selected write, unselected write, selected write (back to back)");
  xfer(1, 32'h0000_0004, 32'h0000_0000, 12, a1);   // A
  xfer(1, 32'h2000_0000, 32'h0000_0000, 12, a2);   // B unselected
  xfer(1, 32'h0000_0008, 32'h0000_0000, 12, a3);   // C selected (OCC1)
  $display("A ack in cycle %0d, B ack in cycle %0d, C ack in cycle %0d", a1, a2, a3);
  idle(3);

  $display("--- chain: selected write, selected write (back to back) for reference");
  xfer(1, 32'h0000_0004, 32'h0000_0000, 12, a1);
  xfer(1, 32'h0000_0008, 32'h0000_0000, 12, a2);
  xfer(1, 32'h0000_0008, 32'h0000_0000, 12, a3);
  $display("A ack in cycle %0d, B ack in cycle %0d, C ack in cycle %0d", a1, a2, a3);
  idle(3);

  // ---------- Test 2: CRAC write data across a reset ----------
  $display("--- CRAC write data across reset");
  xfer(1, 32'h0000_0010, 32'h0000_ABCD, 12, a1);    // CRAC: bit31=0 (codec write), addr 0, data 0xABCD
  idle(2);
  // wait for two complete frames
  got_frame = 0;
  wait (got_frame == 2);
  $display("before reset: slot0 tag=%h slot2[19:4]=%h crac_out=%h", slot0, slot2, dut.crac_out);
  // reset for 4 cycles
  @(negedge clk_i); rst_i = 0;
  repeat (4) @(negedge clk_i);
  rst_i = 1;
  $display("after reset release: crac_out=%h (CRAC read value via rf: %h)", dut.crac_out, dut.u13.crac);
  got_frame = 0;
  wait (got_frame == 2);
  $display("after reset: slot0 tag=%h slot2[19:4]=%h (spec 'all registers reset to 0' predicts 0000)", slot0, slot2);
  // read CRAC
  xfer(0, 32'h0000_0010, 32'h0, 12, a1);
  $display("CRAC read: ack cycle %0d wb_data_o=%h", a1, wb_data_o);
  $finish;
end
endmodule
