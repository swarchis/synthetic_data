module gen_spi_tgt (
    input  wire        PCLK,
    input  wire        PRESETn,

    // APB3 slave.
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    input  wire [31:0] PADDR,
    input  wire [31:0] PWDATA,
    output wire [31:0] PRDATA,
    output wire        PREADY,

    // Interrupt.
    output wire        IRQ,

    // SPI pins.
    input  wire        sck_i,
    input  wire        cs_n_i,
    input  wire        mosi_i,
    output wire        miso_o,
    output wire        miso_oe
);
