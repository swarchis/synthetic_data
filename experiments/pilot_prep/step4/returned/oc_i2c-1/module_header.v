module i2c_sys (
    input  wire       clk,
    input  wire       rst_n,        // asynchronous reset, active low (master and target)
    input  wire       wb_rst_i,     // synchronous reset of the master only, active high
    input  wire [2:0] wb_adr_i,
    input  wire [7:0] wb_dat_i,
    output wire [7:0] wb_dat_o,
    input  wire       wb_we_i,
    input  wire       wb_stb_i,
    input  wire       wb_cyc_i,
    output wire       wb_ack_o,
    output wire       wb_inta_o,
    input  wire       stretch_en,   // target clock stretching
    input  wire       ext_scl_low,  // another device pulling SCL low
    input  wire       ext_sda_low,  // another device pulling SDA low
    output wire       scl,          // bus lines
    output wire       sda
);
