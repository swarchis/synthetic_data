// ============================================================================
// gen_smoke.v : gen_uart, a 16550-style UART with an APB3 slave interface
// ============================================================================
//
// Features
//   * 16-entry TX FIFO (8-bit) and 16-entry RX FIFO (8 data bits plus
//     per-character parity error, framing error and break flags)
//   * 16-bit baud divisor producing a 16x oversampling tick
//   * 5..8 data bits, none / odd / even / stick parity, 1 or 2 stop bits
//     (1.5 stop bits for 5-bit characters)
//   * receive path: 2-flop synchronizer, optional glitch filter,
//     3-sample majority vote per bit
//   * receiver timeout measured in character times
//   * programmable RX FIFO trigger level, overrun detection
//   * prioritized interrupt identification register, registered IRQ
//   * internal loopback
//
// Modules
//   gen_uart          top level: APB decode, registers, interrupts
//   gen_uart_baud     baud tick generator
//   gen_uart_fifo     16-entry synchronous FIFO
//   gen_uart_rxfront  input synchronizer and glitch filter
//   gen_uart_tx       transmitter
//   gen_uart_rx       receiver
//
// One clock (PCLK), one asynchronous active-low reset (PRESETn).
// ============================================================================

// ----------------------------------------------------------------------------
// Baud tick generator.
//   tick = 1 in every cycle where the divisor is nonzero and the down-counter
//   is 0. On such a cycle the counter reloads with div - 1, otherwise it
//   decrements. A divisor of 0 stops the generator and holds the counter at
//   0. A new divisor value is picked up at the next reload only.
// ----------------------------------------------------------------------------
module gen_uart_baud (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [15:0] div,
    output wire        tick
);
    reg [15:0] cnt;

    wire div_zero = (div == 16'd0);

    assign tick = (!div_zero) && (cnt == 16'd0);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cnt <= 16'd0;
        end else if (div_zero) begin
            cnt <= 16'd0;
        end else if (cnt == 16'd0) begin
            cnt <= div - 16'd1;
        end else begin
            cnt <= cnt - 16'd1;
        end
    end
endmodule

// ----------------------------------------------------------------------------
// 16-entry FIFO.
//   The caller qualifies push and pop: push must only be asserted when there
//   is room (or a pop happens in the same cycle), pop only when not empty.
//   clr empties the FIFO and overrides push and pop in the same cycle.
//   rdata is the entry at the read pointer.
// ----------------------------------------------------------------------------
module gen_uart_fifo #(
    parameter W = 8
) (
    input  wire         clk,
    input  wire         rst_n,
    input  wire         clr,
    input  wire         push,
    input  wire         pop,
    input  wire [W-1:0] wdata,
    output wire [W-1:0] rdata,
    output wire [4:0]   level
);
    reg [3:0] wp;
    reg [3:0] rp;
    reg [4:0] cnt;

    wire [16*W-1:0] flat;

    genvar g;
    generate
        for (g = 0; g < 16; g = g + 1) begin : ent
            reg [W-1:0] q;
            always @(posedge clk or negedge rst_n) begin
                if (!rst_n) begin
                    q <= {W{1'b0}};
                end else if (push && !clr && (wp == g)) begin
                    q <= wdata;
                end
            end
            assign flat[g*W +: W] = q;
        end
    endgenerate

    assign rdata = flat[rp*W +: W];
    assign level = cnt;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wp  <= 4'd0;
            rp  <= 4'd0;
            cnt <= 5'd0;
        end else if (clr) begin
            wp  <= 4'd0;
            rp  <= 4'd0;
            cnt <= 5'd0;
        end else begin
            if (push) begin
                wp <= wp + 4'd1;
            end
            if (pop) begin
                rp <= rp + 4'd1;
            end
            case ({push, pop})
                2'b10:   cnt <= cnt + 5'd1;
                2'b01:   cnt <= cnt - 5'd1;
                default: cnt <= cnt;
            endcase
        end
    end
endmodule

// ----------------------------------------------------------------------------
// Receive front end: two-flop synchronizer followed by a glitch filter.
//   sync_o : rxd after the two synchronizer flops (reset 1)
//   filt_o : filter output (reset 1). It takes the synchronized value only
//            after the synchronized value has differed from the filter output
//            on 4 consecutive clock edges. The filter always runs; the
//            enable only selects which signal the receiver uses (done in the
//            top level).
// ----------------------------------------------------------------------------
module gen_uart_rxfront (
    input  wire clk,
    input  wire rst_n,
    input  wire rxd,
    output wire sync_o,
    output wire filt_o
);
    reg       s1;
    reg       s2;
    reg       f;
    reg [1:0] gcnt;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            s1 <= 1'b1;
            s2 <= 1'b1;
        end else begin
            s1 <= rxd;
            s2 <= s1;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            f    <= 1'b1;
            gcnt <= 2'd0;
        end else if (s2 == f) begin
            gcnt <= 2'd0;
        end else if (gcnt == 2'd3) begin
            f    <= s2;
            gcnt <= 2'd0;
        end else begin
            gcnt <= gcnt + 2'd1;
        end
    end

    assign sync_o = s2;
    assign filt_o = f;
endmodule

// ----------------------------------------------------------------------------
// Transmitter.
//   Advances only on baud ticks. Each bit lasts 16 ticks; the stop period is
//   16 ticks (1 stop bit), 32 ticks (2 stop bits) or 24 ticks (STB with
//   5-bit characters). The character format is captured when a character is
//   loaded from the FIFO. txd is a register.
//
//   lcr bits used: [1:0] WLS, [2] STB, [3] PEN, [4] EPS, [5] SP
// ----------------------------------------------------------------------------
module gen_uart_tx (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       tick,
    input  wire       fifo_nempty,
    input  wire [7:0] fifo_data,
    input  wire [5:0] lcr,
    output wire       pop,
    output wire       busy,
    output wire       txd
);
    localparam S_IDLE  = 3'd0;
    localparam S_START = 3'd1;
    localparam S_DATA  = 3'd2;
    localparam S_PAR   = 3'd3;
    localparam S_STOP  = 3'd4;

    reg [2:0] state;
    reg [4:0] tcnt;     // tick within the current bit (0..31 for stop)
    reg [2:0] bcnt;     // data bit index
    reg [7:0] shreg;    // remaining data bits, bit 0 is the next to send
    reg [1:0] c_wls;
    reg       c_stb;
    reg       c_pen;
    reg       c_pbit;   // parity bit value for the current character
    reg       txr;

    // Parity of the character at the FIFO head, using the live LCR.
    wire [7:0] mask      = (lcr[1:0] == 2'd0) ? 8'h1F :
                           (lcr[1:0] == 2'd1) ? 8'h3F :
                           (lcr[1:0] == 2'd2) ? 8'h7F : 8'hFF;
    wire [7:0] head_m    = fifo_data & mask;
    wire       head_xor  = ^head_m;
    wire       new_pbit  = lcr[5] ? ~lcr[4] : (lcr[4] ? head_xor : ~head_xor);

    wire [2:0] last_bit  = {1'b1, c_wls};   // index of the last data bit = WLS + 4
    wire [4:0] stop_last = (!c_stb)          ? 5'd15 :
                           (c_wls == 2'd0)   ? 5'd23 : 5'd31;

    wire stop_end = (state == S_STOP) && (tcnt == stop_last);
    wire bit_end  = (tcnt[3:0] == 4'd15);

    assign pop  = tick && fifo_nempty && ((state == S_IDLE) || stop_end);
    assign busy = (state != S_IDLE);
    assign txd  = txr;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state  <= S_IDLE;
            tcnt   <= 5'd0;
            bcnt   <= 3'd0;
            shreg  <= 8'd0;
            c_wls  <= 2'd0;
            c_stb  <= 1'b0;
            c_pen  <= 1'b0;
            c_pbit <= 1'b0;
            txr    <= 1'b1;
        end else if (tick) begin
            if (pop) begin
                // load a new character and begin its start bit
                state  <= S_START;
                tcnt   <= 5'd0;
                bcnt   <= 3'd0;
                shreg  <= head_m;
                c_wls  <= lcr[1:0];
                c_stb  <= lcr[2];
                c_pen  <= lcr[3];
                c_pbit <= new_pbit;
                txr    <= 1'b0;
            end else begin
                case (state)
                    S_IDLE: begin
                        txr <= 1'b1;
                    end
                    S_START: begin
                        if (bit_end) begin
                            state <= S_DATA;
                            tcnt  <= 5'd0;
                            bcnt  <= 3'd0;
                            txr   <= shreg[0];
                            shreg <= {1'b0, shreg[7:1]};
                        end else begin
                            tcnt <= tcnt + 5'd1;
                        end
                    end
                    S_DATA: begin
                        if (bit_end) begin
                            tcnt <= 5'd0;
                            if (bcnt == last_bit) begin
                                if (c_pen) begin
                                    state <= S_PAR;
                                    txr   <= c_pbit;
                                end else begin
                                    state <= S_STOP;
                                    txr   <= 1'b1;
                                end
                            end else begin
                                bcnt  <= bcnt + 3'd1;
                                txr   <= shreg[0];
                                shreg <= {1'b0, shreg[7:1]};
                            end
                        end else begin
                            tcnt <= tcnt + 5'd1;
                        end
                    end
                    S_PAR: begin
                        if (bit_end) begin
                            state <= S_STOP;
                            tcnt  <= 5'd0;
                            txr   <= 1'b1;
                        end else begin
                            tcnt <= tcnt + 5'd1;
                        end
                    end
                    S_STOP: begin
                        if (stop_end) begin
                            state <= S_IDLE;
                            tcnt  <= 5'd0;
                            txr   <= 1'b1;
                        end else begin
                            tcnt <= tcnt + 5'd1;
                        end
                    end
                    default: begin
                        state <= S_IDLE;
                        tcnt  <= 5'd0;
                        txr   <= 1'b1;
                    end
                endcase
            end
        end
    end
endmodule

// ----------------------------------------------------------------------------
// Receiver.
//   Advances only on baud ticks. The tick at which an idle receiver sees a 0
//   is tick 0 of the start bit. Each bit is sampled at ticks 7, 8 and 9 and
//   decided by majority at tick 9. A start bit decided as 1 is a false start.
//   The character completes at tick 9 of the first stop bit. A character
//   whose data, parity and stop decisions are all 0 is a break; afterwards
//   the receiver waits for a 1 at a tick before it looks for a new start.
//
//   lcr bits used (captured at start detection): [1:0] WLS, [3] PEN,
//   [4] EPS, [5] SP
//   Output word: {bi, fe, pe, data[7:0]}
// ----------------------------------------------------------------------------
module gen_uart_rx (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        tick,
    input  wire        rin,
    input  wire [5:0]  lcr,
    output wire        done,
    output wire [10:0] word
);
    localparam R_IDLE  = 3'd0;
    localparam R_START = 3'd1;
    localparam R_DATA  = 3'd2;
    localparam R_PAR   = 3'd3;
    localparam R_STOP  = 3'd4;
    localparam R_BRK   = 3'd5;

    reg [2:0] state;
    reg [3:0] tcnt;
    reg [2:0] bcnt;
    reg [7:0] shreg;
    reg       smp7;
    reg       smp8;
    reg [1:0] c_wls;
    reg       c_pen;
    reg       c_eps;
    reg       c_sp;
    reg       pbit;

    wire maj = (smp7 & smp8) | (smp7 & rin) | (smp8 & rin);

    wire [2:0] last_bit = {1'b1, c_wls};   // index of the last data bit = WLS + 4

    wire       dxor    = ^shreg;
    wire       exp_par = c_sp ? ~c_eps : (c_eps ? dxor : ~dxor);

    wire decide = tick && (tcnt == 4'd9);

    wire       w_pe = c_pen && (pbit != exp_par);
    wire       w_fe = ~maj;
    wire       w_bi = (shreg == 8'd0) && (!c_pen || !pbit) && !maj;

    assign done = decide && (state == R_STOP);
    assign word = {w_bi, w_fe, w_pe, shreg};

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= R_IDLE;
            tcnt  <= 4'd0;
            bcnt  <= 3'd0;
            shreg <= 8'd0;
            smp7  <= 1'b1;
            smp8  <= 1'b1;
            c_wls <= 2'd0;
            c_pen <= 1'b0;
            c_eps <= 1'b0;
            c_sp  <= 1'b0;
            pbit  <= 1'b0;
        end else if (tick) begin
            if (tcnt == 4'd7) begin
                smp7 <= rin;
            end
            if (tcnt == 4'd8) begin
                smp8 <= rin;
            end
            case (state)
                R_IDLE: begin
                    if (!rin) begin
                        state <= R_START;
                        tcnt  <= 4'd1;
                        bcnt  <= 3'd0;
                        shreg <= 8'd0;
                        pbit  <= 1'b0;
                        c_wls <= lcr[1:0];
                        c_pen <= lcr[3];
                        c_eps <= lcr[4];
                        c_sp  <= lcr[5];
                    end
                end
                R_START: begin
                    if (decide && maj) begin
                        state <= R_IDLE;
                        tcnt  <= 4'd0;
                    end else if (tcnt == 4'd15) begin
                        state <= R_DATA;
                        tcnt  <= 4'd0;
                        bcnt  <= 3'd0;
                    end else begin
                        tcnt <= tcnt + 4'd1;
                    end
                end
                R_DATA: begin
                    if (decide) begin
                        shreg[bcnt] <= maj;
                    end
                    if (tcnt == 4'd15) begin
                        tcnt <= 4'd0;
                        if (bcnt == last_bit) begin
                            state <= c_pen ? R_PAR : R_STOP;
                        end else begin
                            bcnt <= bcnt + 3'd1;
                        end
                    end else begin
                        tcnt <= tcnt + 4'd1;
                    end
                end
                R_PAR: begin
                    if (decide) begin
                        pbit <= maj;
                    end
                    if (tcnt == 4'd15) begin
                        state <= R_STOP;
                        tcnt  <= 4'd0;
                    end else begin
                        tcnt <= tcnt + 4'd1;
                    end
                end
                R_STOP: begin
                    if (decide) begin
                        state <= w_bi ? R_BRK : R_IDLE;
                        tcnt  <= 4'd0;
                    end else begin
                        tcnt <= tcnt + 4'd1;
                    end
                end
                R_BRK: begin
                    if (rin) begin
                        state <= R_IDLE;
                    end
                    tcnt <= 4'd0;
                end
                default: begin
                    state <= R_IDLE;
                    tcnt  <= 4'd0;
                end
            endcase
        end
    end
endmodule

// ----------------------------------------------------------------------------
// Top level.
// ----------------------------------------------------------------------------
module gen_uart (
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    input  wire [31:0] PADDR,
    input  wire [31:0] PWDATA,
    output reg  [31:0] PRDATA,
    output wire        PREADY,
    output wire        IRQ,
    input  wire        rxd_i,
    output wire        txd_o
);
    // ------------------------------------------------------------------
    // Address map (byte offsets, PADDR[11:0])
    // ------------------------------------------------------------------
    localparam A_RBR  = 10'h000;   // 0x00 RBR (R) / THR (W)
    localparam A_IER  = 10'h001;   // 0x04
    localparam A_IIR  = 10'h002;   // 0x08 IIR (R) / FCR (W)
    localparam A_LCR  = 10'h003;   // 0x0C
    localparam A_MCR  = 10'h004;   // 0x10
    localparam A_LSR  = 10'h005;   // 0x14
    localparam A_SCR  = 10'h006;   // 0x18
    localparam A_DIV  = 10'h007;   // 0x1C
    localparam A_RTOR = 10'h008;   // 0x20
    localparam A_FLVL = 10'h009;   // 0x24

    // Interrupt identification codes (IIR[3:0])
    localparam ID_NONE = 4'b0001;
    localparam ID_RLS  = 4'b0110;
    localparam ID_RDA  = 4'b0100;
    localparam ID_CTI  = 4'b1100;
    localparam ID_THRE = 4'b0010;

    // ------------------------------------------------------------------
    // APB decode
    // ------------------------------------------------------------------
    wire       aligned = (PADDR[1:0] == 2'b00);
    wire [9:0] widx    = PADDR[11:2];
    wire       acc     = PSEL && PENABLE && aligned;
    wire       wr      = acc && PWRITE;
    wire       rd      = acc && !PWRITE;

    wire wr_thr  = wr && (widx == A_RBR);
    wire wr_ier  = wr && (widx == A_IER);
    wire wr_fcr  = wr && (widx == A_IIR);
    wire wr_lcr  = wr && (widx == A_LCR);
    wire wr_mcr  = wr && (widx == A_MCR);
    wire wr_scr  = wr && (widx == A_SCR);
    wire wr_div  = wr && (widx == A_DIV);
    wire wr_rtor = wr && (widx == A_RTOR);

    wire rd_rbr  = rd && (widx == A_RBR);
    wire rd_iir  = rd && (widx == A_IIR);
    wire rd_lsr  = rd && (widx == A_LSR);

    assign PREADY = 1'b1;

    // ------------------------------------------------------------------
    // Configuration registers
    // ------------------------------------------------------------------
    reg [2:0]  ier;
    reg [6:0]  lcr;
    reg [1:0]  mcr;
    reg [7:0]  scr;
    reg [15:0] div;
    reg [3:0]  rtor;
    reg [1:0]  trig;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            ier  <= 3'b000;
            lcr  <= 7'h03;
            mcr  <= 2'b00;
            scr  <= 8'h00;
            div  <= 16'h0000;
            rtor <= 4'h4;
            trig <= 2'b00;
        end else begin
            if (wr_ier)  ier  <= PWDATA[2:0];
            if (wr_lcr)  lcr  <= PWDATA[6:0];
            if (wr_mcr)  mcr  <= PWDATA[1:0];
            if (wr_scr)  scr  <= PWDATA[7:0];
            if (wr_div)  div  <= PWDATA[15:0];
            if (wr_rtor) rtor <= PWDATA[3:0];
            if (wr_fcr)  trig <= PWDATA[7:6];
        end
    end

    wire loop_en = mcr[0];
    wire gf_en   = mcr[1];
    wire brk_ctl = lcr[6];

    wire rx_clr = wr_fcr && PWDATA[1];
    wire tx_clr = wr_fcr && PWDATA[2];

    // ------------------------------------------------------------------
    // Baud generator
    // ------------------------------------------------------------------
    wire tick;

    gen_uart_baud u_baud (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .div   (div),
        .tick  (tick)
    );

    // ------------------------------------------------------------------
    // TX FIFO and transmitter
    // ------------------------------------------------------------------
    wire [7:0] tx_head;
    wire [4:0] tx_lvl;
    wire       tx_pop;
    wire       tx_busy;
    wire       tx_line_r;

    wire tx_nempty = (tx_lvl != 5'd0);
    wire tx_push   = wr_thr && (tx_lvl != 5'd16);

    gen_uart_fifo #(.W(8)) u_txfifo (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .clr   (tx_clr),
        .push  (tx_push),
        .pop   (tx_pop),
        .wdata (PWDATA[7:0]),
        .rdata (tx_head),
        .level (tx_lvl)
    );

    gen_uart_tx u_tx (
        .clk         (PCLK),
        .rst_n       (PRESETn),
        .tick        (tick),
        .fifo_nempty (tx_nempty),
        .fifo_data   (tx_head),
        .lcr         (lcr[5:0]),
        .pop         (tx_pop),
        .busy        (tx_busy),
        .txd         (tx_line_r)
    );

    // serial transmit signal after break control
    wire tx_ser = tx_line_r & ~brk_ctl;

    assign txd_o = loop_en ? 1'b1 : tx_ser;

    // ------------------------------------------------------------------
    // Receive front end, receiver and RX FIFO
    // ------------------------------------------------------------------
    wire rx_sync;
    wire rx_filt;

    gen_uart_rxfront u_rxfront (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .rxd    (rxd_i),
        .sync_o (rx_sync),
        .filt_o (rx_filt)
    );

    wire rin = loop_en ? tx_ser : (gf_en ? rx_filt : rx_sync);

    wire        rx_done;
    wire [10:0] rx_word;

    gen_uart_rx u_rx (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .tick  (tick),
        .rin   (rin),
        .lcr   (lcr[5:0]),
        .done  (rx_done),
        .word  (rx_word)
    );

    wire [10:0] rx_head;
    wire [4:0]  rx_lvl;

    wire rx_nempty = (rx_lvl != 5'd0);
    wire rx_full   = (rx_lvl == 5'd16);
    wire rx_pop    = rd_rbr && rx_nempty;
    wire rx_push   = rx_done && (!rx_full || rx_pop) && !rx_clr;
    wire overrun   = rx_done && rx_full && !rx_pop && !rx_clr;

    gen_uart_fifo #(.W(11)) u_rxfifo (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .clr   (rx_clr),
        .push  (rx_push),
        .pop   (rx_pop),
        .wdata (rx_word),
        .rdata (rx_head),
        .level (rx_lvl)
    );

    wire [7:0] head_data = rx_nempty ? rx_head[7:0] : 8'h00;
    wire       head_pe   = rx_nempty & rx_head[8];
    wire       head_fe   = rx_nempty & rx_head[9];
    wire       head_bi   = rx_nempty & rx_head[10];
    wire       head_err  = head_pe | head_fe | head_bi;

    // ------------------------------------------------------------------
    // Count of RX FIFO entries carrying an error flag (LSR bit 7)
    // ------------------------------------------------------------------
    reg  [4:0] errcnt;
    wire       push_err = rx_push && (|rx_word[10:8]);
    wire       pop_err  = rx_pop  && head_err;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            errcnt <= 5'd0;
        end else if (rx_clr) begin
            errcnt <= 5'd0;
        end else begin
            case ({push_err, pop_err})
                2'b10:   errcnt <= errcnt + 5'd1;
                2'b01:   errcnt <= errcnt - 5'd1;
                default: errcnt <= errcnt;
            endcase
        end
    end

    // ------------------------------------------------------------------
    // Overrun flag: set by an overrun, cleared by an LSR read; set wins.
    // ------------------------------------------------------------------
    reg oe;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            oe <= 1'b0;
        end else if (overrun) begin
            oe <= 1'b1;
        end else if (rd_lsr) begin
            oe <= 1'b0;
        end
    end

    // ------------------------------------------------------------------
    // Receiver timeout
    //   threshold = RTOR x (ticks per character)
    //   ticks per character = 16 x (1 + data bits + parity) + stop ticks
    // ------------------------------------------------------------------
    wire [3:0] nbits    = 4'd6 + {2'b00, lcr[1:0]} + {3'b000, lcr[3]};
    wire [7:0] stop_tk  = (!lcr[2])           ? 8'd16 :
                          (lcr[1:0] == 2'd0)  ? 8'd24 : 8'd32;
    wire [7:0] char_tk  = {nbits, 4'b0000} + stop_tk;
    wire [11:0] to_thr  = {8'd0, rtor} * {4'd0, char_tk};

    reg  [11:0] tocnt;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            tocnt <= 12'd0;
        end else if (!rx_nempty || rx_push || rx_pop || rx_clr) begin
            tocnt <= 12'd0;
        end else if (tick && (tocnt < to_thr)) begin
            tocnt <= tocnt + 12'd1;
        end
    end

    wire timeout = (rtor != 4'd0) && rx_nempty && (tocnt >= to_thr);

    // ------------------------------------------------------------------
    // Interrupts
    // ------------------------------------------------------------------
    wire [4:0] trig_lvl = (trig == 2'd0) ? 5'd1 :
                          (trig == 2'd1) ? 5'd4 :
                          (trig == 2'd2) ? 5'd8 : 5'd14;

    reg thre_pend;

    wire src_rls  = ier[2] && (oe || head_err);
    wire src_rda  = ier[0] && (rx_lvl >= trig_lvl);
    wire src_cti  = ier[0] && timeout;
    wire src_thre = ier[1] && thre_pend;

    wire [3:0] iid = src_rls  ? ID_RLS  :
                     src_rda  ? ID_RDA  :
                     src_cti  ? ID_CTI  :
                     src_thre ? ID_THRE : ID_NONE;

    wire tx_goes_empty = tx_nempty &&
                         (tx_clr || ((tx_lvl == 5'd1) && tx_pop && !tx_push));
    wire etbei_rise    = wr_ier && PWDATA[1] && !ier[1] && !tx_nempty;
    wire thre_set      = tx_goes_empty || etbei_rise;
    wire thre_clr      = wr_thr || (rd_iir && (iid == ID_THRE));

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            thre_pend <= 1'b0;
        end else if (thre_set) begin
            thre_pend <= 1'b1;
        end else if (thre_clr) begin
            thre_pend <= 1'b0;
        end
    end

    reg irq_r;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            irq_r <= 1'b0;
        end else begin
            irq_r <= src_rls | src_rda | src_cti | src_thre;
        end
    end

    assign IRQ = irq_r;

    // ------------------------------------------------------------------
    // Status
    // ------------------------------------------------------------------
    wire thre_st = !tx_nempty;
    wire temt_st = !tx_nempty && !tx_busy;

    wire [7:0] lsr = {(errcnt != 5'd0), temt_st, thre_st,
                      head_bi, head_fe, head_pe, oe, rx_nempty};

    // ------------------------------------------------------------------
    // Read mux (combinational on PADDR)
    // ------------------------------------------------------------------
    always @(*) begin
        PRDATA = 32'h0000_0000;
        if (aligned) begin
            case (widx)
                A_RBR:  PRDATA = {24'h0, head_data};
                A_IER:  PRDATA = {29'h0, ier};
                A_IIR:  PRDATA = {24'h0, 4'b1100, iid};
                A_LCR:  PRDATA = {25'h0, lcr};
                A_MCR:  PRDATA = {30'h0, mcr};
                A_LSR:  PRDATA = {24'h0, lsr};
                A_SCR:  PRDATA = {24'h0, scr};
                A_DIV:  PRDATA = {16'h0, div};
                A_RTOR: PRDATA = {28'h0, rtor};
                A_FLVL: PRDATA = {19'h0, tx_lvl, 3'b000, rx_lvl};
                default: PRDATA = 32'h0000_0000;
            endcase
        end
    end

endmodule
