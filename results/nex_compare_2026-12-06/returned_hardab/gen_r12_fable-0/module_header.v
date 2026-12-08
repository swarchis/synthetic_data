module gen_wdt (
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    /* verilator lint_off UNUSEDSIGNAL */
    input  wire [31:0] PADDR,      // only bits [11:2] are decoded
    input  wire [31:0] PWDATA,     // only bits [15:0] are used
    /* verilator lint_on UNUSEDSIGNAL */
    output wire [31:0] PRDATA,
    output wire        PREADY,
    output wire        IRQ,
    input  wire        freeze_i,
    output wire        rst_req_o
);
