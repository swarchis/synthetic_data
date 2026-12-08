module gen_wdt (
    // APB3 slave
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    input  wire [31:0] PADDR,
    input  wire [31:0] PWDATA,
    output wire [31:0] PRDATA,
    output wire        PREADY,
    // Interrupt
    output wire        IRQ,
    // Device pins
    output wire        rst_req_o,
    input  wire        freeze_i
);
