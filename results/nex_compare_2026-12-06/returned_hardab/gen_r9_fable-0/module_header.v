module gen_spi_tgt (
    // APB3
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    /* verilator lint_off UNUSED */
    input  wire [31:0] PADDR,
    input  wire [31:0] PWDATA,
    /* verilator lint_on UNUSED */
    output wire [31:0] PRDATA,
    output wire        PREADY,

    // interrupt
    output wire        IRQ,

    // SPI pins
    input  wire        sck_i,
    input  wire        cs_n_i,
    input  wire        mosi_i,
    output wire        miso_o,
    output wire        miso_oe
);
