// ============================================================================
// gen_r1_opus.v
//
// gen_uart : 16550-style UART with an APB3 slave port.
//
//   * 16-entry TX FIFO (9-bit entries: data plus address flag) and 16-entry
//     RX FIFO (12-bit entries: data, parity / framing / break flags and the
//     address flag).
//   * Non-FIFO (character) mode in which both FIFOs hold one entry.
//   * 16-bit integer plus 4-bit fractional baud divisor, 16 baud ticks per
//     bit.  New divisor values are picked up at the next counter reload.
//   * 5 to 8 data bits; none / even / odd / stick parity; 1, 1.5 or 2 stop
//     bits; 9-bit multidrop mode with receive address filtering.
//   * Receive pin: two-flop synchronizer, internal loopback select, glitch
//     filter, 3-sample majority vote at the middle of every bit.
//   * Receiver character timeout measured in character times.
//   * Programmable RX trigger level, programmable THR-empty mode with a TX
//     empty trigger, overrun detection, busy detection on line-setting
//     writes, transmitter halt, prioritized interrupt identification and a
//     registered interrupt output.
//
// Modules in this file:
//   gen_uart          top level: APB decode, registers, status, interrupts
//   gen_uart_baud     fractional baud tick generator
//   gen_uart_txfifo   16 x 9 transmit FIFO
//   gen_uart_rxfifo   16 x 12 receive FIFO with error flags
//   gen_uart_tx       transmitter
//   gen_uart_rxfront  receive pin synchronizer, loopback select, glitch filter
//   gen_uart_rx       receiver
//   gen_uart_rxto     receiver character timeout
//   gen_uart_addrf    multidrop receive address filter
// ============================================================================


// ----------------------------------------------------------------------------
// Fractional baud tick generator.
//
// A down counter and a 4-bit fraction accumulator.  When the integer divisor
// is 0 both are held at 0.  Otherwise, when the counter is 0 or 1 it reloads:
// the fraction is added to the accumulator and the counter loads the divisor,
// plus one when that addition carries out of 4 bits.  Otherwise the counter
// decrements.  A tick is any cycle in which the counter equals 1.  The
// divisor registers are only sampled at a reload, so a new divisor value
// takes effect at the reload that follows the next tick.
// ----------------------------------------------------------------------------
module gen_uart_baud (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [15:0] dlr,
    input  wire [3:0]  dlf,
    output wire        tick
);

    reg  [16:0] cnt;
    reg  [3:0]  acc;

    wire [4:0]  sum = {1'b0, acc} + {1'b0, dlf};

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cnt <= 17'd0;
            acc <= 4'd0;
        end else if (dlr == 16'd0) begin
            cnt <= 17'd0;
            acc <= 4'd0;
        end else if (cnt <= 17'd1) begin
            cnt <= {1'b0, dlr} + {16'd0, sum[4]};
            acc <= sum[3:0];
        end else begin
            cnt <= cnt - 17'd1;
        end
    end

    assign tick = (cnt == 17'd1);

endmodule


// ----------------------------------------------------------------------------
// Transmit FIFO: 16 entries of 9 bits {address flag, data[7:0]}.
//
// The caller decides acceptance: wr is only asserted when there is room and
// rd only when the FIFO holds an entry.  clr empties the FIFO and overrides
// wr and rd in the same cycle.  rdata is the oldest entry, or 0 when empty.
// ----------------------------------------------------------------------------
module gen_uart_txfifo (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       clr,
    input  wire       wr,
    input  wire [8:0] wdata,
    input  wire       rd,
    output wire [8:0] rdata,
    output reg  [4:0] level
);

    reg  [3:0]   wp;
    reg  [3:0]   rp;
    wire [143:0] allq;

    genvar g;
    generate
        for (g = 0; g < 16; g = g + 1) begin : ent
            localparam [3:0] IDX = g;

            reg [8:0] q;

            always @(posedge clk or negedge rst_n) begin
                if (!rst_n) begin
                    q <= 9'd0;
                end else if (!clr && wr && (wp == IDX)) begin
                    q <= wdata;
                end
            end

            assign allq[g*9 +: 9] = q;
        end
    endgenerate

    wire [143:0] head_sh = allq >> ({4'b0000, rp} * 8'd9);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wp    <= 4'd0;
            rp    <= 4'd0;
            level <= 5'd0;
        end else if (clr) begin
            wp    <= 4'd0;
            rp    <= 4'd0;
            level <= 5'd0;
        end else begin
            if (wr) begin
                wp <= wp + 4'd1;
            end
            if (rd) begin
                rp <= rp + 4'd1;
            end
            if (wr && !rd) begin
                level <= level + 5'd1;
            end else if (rd && !wr) begin
                level <= level - 5'd1;
            end
        end
    end

    assign rdata = (level != 5'd0) ? head_sh[8:0] : 9'd0;

endmodule


// ----------------------------------------------------------------------------
// Receive FIFO: 16 entries of 12 bits {A, BI, FE, PE, data[7:0]}.
//
// Same acceptance contract as the transmit FIFO.  In addition:
//   clrflg  clears the PE, FE and BI bits of the oldest entry (ignored when
//           the FIFO is empty).  A write in the same cycle always goes to a
//           different entry than the oldest one, so it is never affected.
//           The address flag A is never cleared.
//   anyerr  1 when any entry currently held has PE, FE or BI set.
// ----------------------------------------------------------------------------
module gen_uart_rxfifo (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        clr,
    input  wire        wr,
    input  wire [11:0] wdata,
    input  wire        rd,
    input  wire        clrflg,
    output wire [11:0] rdata,
    output reg  [4:0]  level,
    output wire        anyerr
);

    reg  [3:0] wp;
    reg  [3:0] rp;

    // All entries side by side (entry i in bits [12*i+11 : 12*i]) and one
    // "holds an entry with an error flag set" bit per entry.
    wire [191:0] allq;
    wire [15:0]  errv;

    wire do_clrflg = clrflg && (level != 5'd0);

    genvar g;
    generate
        for (g = 0; g < 16; g = g + 1) begin : ent
            localparam [3:0] IDX = g;

            reg  [11:0] q;
            wire [3:0]  offs  = IDX - rp;
            wire        valid = ({1'b0, offs} < level);

            always @(posedge clk or negedge rst_n) begin
                if (!rst_n) begin
                    q <= 12'd0;
                end else if (!clr) begin
                    if (wr && (wp == IDX)) begin
                        q <= wdata;
                    end else if (do_clrflg && (rp == IDX)) begin
                        q <= {q[11], 3'b000, q[7:0]};
                    end
                end
            end

            assign allq[g*12 +: 12] = q;
            assign errv[g]          = valid & (q[10] | q[9] | q[8]);
        end
    endgenerate

    // Oldest entry: shift the entry at the read pointer down to bit 0.
    wire [191:0] head_sh = allq >> ({4'b0000, rp} * 8'd12);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wp    <= 4'd0;
            rp    <= 4'd0;
            level <= 5'd0;
        end else if (clr) begin
            wp    <= 4'd0;
            rp    <= 4'd0;
            level <= 5'd0;
        end else begin
            if (wr) begin
                wp <= wp + 4'd1;
            end
            if (rd) begin
                rp <= rp + 4'd1;
            end
            if (wr && !rd) begin
                level <= level + 5'd1;
            end else if (rd && !wr) begin
                level <= level - 5'd1;
            end
        end
    end

    assign rdata  = (level != 5'd0) ? head_sh[11:0] : 12'd0;
    assign anyerr = |errv;

endmodule


// ----------------------------------------------------------------------------
// Transmitter.
//
// Moves only on baud ticks.  A frame starts on a tick when the transmitter is
// idle, or on the last tick of the stop period, the TX FIFO holds an entry
// and the transmitter is not halted; that tick pops the FIFO.  The line
// settings are captured when the frame starts.  Each start, data and ninth
// bit lasts 16 ticks; the stop period lasts 16, 24 (STB = 1 with 5 data
// bits) or 32 ticks.  The ninth bit is the entry's address flag in multidrop
// mode and the parity bit otherwise (when parity is enabled).
//
// cfg = {MDE, SP, EPS, PEN, STB, WLS[1:0]}
// ----------------------------------------------------------------------------
module gen_uart_tx (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       tick,
    input  wire [6:0] cfg,
    input  wire       halt,
    input  wire       fifo_nempty,
    input  wire [8:0] fifo_data,
    output wire       start,
    output reg        txd,
    output wire       busy
);

    localparam [2:0] S_IDLE  = 3'd0;
    localparam [2:0] S_START = 3'd1;
    localparam [2:0] S_DATA  = 3'd2;
    localparam [2:0] S_NINTH = 3'd3;
    localparam [2:0] S_STOP  = 3'd4;

    reg [2:0] st;
    reg [4:0] tc;       // tick counter within the current bit / stop period
    reg [2:0] bn;       // data bit index
    reg [7:0] sh;       // data shift register (LSB is the next bit to send)
    reg       par;      // XOR of the data bits of the frame
    reg       abit;     // address flag of the entry being sent

    // Line settings captured at frame start.
    reg [1:0] wls;
    reg       stb;
    reg       pen;
    reg       eps;
    reg       sp;
    reg       mde;

    wire [4:0] stop_last = stb ? ((wls == 2'b00) ? 5'd23 : 5'd31) : 5'd15;
    wire       end_stop  = (st == S_STOP) && (tc == stop_last);
    wire [2:0] last_bit  = {1'b1, wls};
    wire       par_bit   = sp ? ~eps : (eps ? par : ~par);
    wire       has_ninth = pen | mde;
    wire       ninth     = mde ? abit : par_bit;

    // Data mask for the word length currently programmed (used at load).
    wire [7:0] load_mask = (cfg[1:0] == 2'b00) ? 8'h1F :
                           (cfg[1:0] == 2'b01) ? 8'h3F :
                           (cfg[1:0] == 2'b10) ? 8'h7F : 8'hFF;
    wire [7:0] load_data = fifo_data[7:0] & load_mask;

    assign start = tick && fifo_nempty && !halt &&
                   ((st == S_IDLE) || end_stop);
    assign busy  = (st != S_IDLE);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            st   <= S_IDLE;
            tc   <= 5'd0;
            bn   <= 3'd0;
            sh   <= 8'd0;
            par  <= 1'b0;
            abit <= 1'b0;
            wls  <= 2'b00;
            stb  <= 1'b0;
            pen  <= 1'b0;
            eps  <= 1'b0;
            sp   <= 1'b0;
            mde  <= 1'b0;
            txd  <= 1'b1;
        end else if (tick) begin
            if (start) begin
                // Load the oldest FIFO entry and drive the start bit.
                sh   <= load_data;
                par  <= ^load_data;
                abit <= fifo_data[8];
                wls  <= cfg[1:0];
                stb  <= cfg[2];
                pen  <= cfg[3];
                eps  <= cfg[4];
                sp   <= cfg[5];
                mde  <= cfg[6];
                st   <= S_START;
                tc   <= 5'd0;
                bn   <= 3'd0;
                txd  <= 1'b0;
            end else begin
                case (st)
                    S_START: begin
                        if (tc == 5'd15) begin
                            st  <= S_DATA;
                            tc  <= 5'd0;
                            bn  <= 3'd0;
                            txd <= sh[0];
                        end else begin
                            tc <= tc + 5'd1;
                        end
                    end
                    S_DATA: begin
                        if (tc == 5'd15) begin
                            tc <= 5'd0;
                            if (bn == last_bit) begin
                                if (has_ninth) begin
                                    st  <= S_NINTH;
                                    txd <= ninth;
                                end else begin
                                    st  <= S_STOP;
                                    txd <= 1'b1;
                                end
                            end else begin
                                bn  <= bn + 3'd1;
                                sh  <= {1'b0, sh[7:1]};
                                txd <= sh[1];
                            end
                        end else begin
                            tc <= tc + 5'd1;
                        end
                    end
                    S_NINTH: begin
                        if (tc == 5'd15) begin
                            st  <= S_STOP;
                            tc  <= 5'd0;
                            txd <= 1'b1;
                        end else begin
                            tc <= tc + 5'd1;
                        end
                    end
                    S_STOP: begin
                        if (tc == stop_last) begin
                            st <= S_IDLE;
                            tc <= 5'd0;
                        end else begin
                            tc <= tc + 5'd1;
                        end
                    end
                    default: begin
                        // S_IDLE without a frame start: stay idle, line high.
                        st <= S_IDLE;
                    end
                endcase
            end
        end
    end

endmodule


// ----------------------------------------------------------------------------
// Receive front end.
//
//   rxd -> 2-flop synchronizer (reset 1) -> select (loopback bit when loop=1)
//       -> glitch filter -> line
//
// Glitch filter: line is a register (reset 1) with a 4-bit counter
// (reset 0).  Each cycle the selected input is compared with line:
//   equal                       : counter <= 0
//   different, counter+1>=gflen : line <= input, counter <= 0
//   different, otherwise        : counter <= counter + 1
// ----------------------------------------------------------------------------
module gen_uart_rxfront (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       rxd,
    input  wire       loop,
    input  wire       lpbk,
    input  wire [3:0] gflen,
    output reg        line
);

    reg        s1;
    reg        s2;
    reg  [3:0] gc;

    wire       src    = loop ? lpbk : s2;
    wire [4:0] gc_inc = {1'b0, gc} + 5'd1;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            s1   <= 1'b1;
            s2   <= 1'b1;
            line <= 1'b1;
            gc   <= 4'd0;
        end else begin
            s1 <= rxd;
            s2 <= s1;
            if (src == line) begin
                gc <= 4'd0;
            end else if (gc_inc >= {1'b0, gflen}) begin
                line <= src;
                gc   <= 4'd0;
            end else begin
                gc <= gc_inc[3:0];
            end
        end
    end

endmodule


// ----------------------------------------------------------------------------
// Receiver.
//
// Moves only on baud ticks.  While idle, a tick that sees line = 0 is tick 0
// of a start bit.  Every bit has ticks 0..15; the line is sampled on ticks 7
// and 8 and the bit value is the majority of those two samples and the line
// on tick 9.  A start bit whose majority is 1 is a false start.  After the
// data bits comes a ninth bit when parity is enabled or the frame is a
// multidrop frame: it is the parity bit in the first case and the address
// flag in the second.  On tick 9 of the (first) stop bit the character is
// complete: done is high in that cycle and word carries
// {A, BI, FE, PE, data}.  After a break character the receiver waits for a
// tick that sees line = 1 before it looks for a start bit again.
//
// cfg = {MDE, SP, EPS, PEN, WLS[1:0]}
// ----------------------------------------------------------------------------
module gen_uart_rx (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        tick,
    input  wire        line,
    input  wire [5:0]  cfg,
    output wire        done,
    output wire [11:0] word,
    output wire        mframe,
    output wire        busy,
    output wire        brkwait
);

    localparam [2:0] R_IDLE  = 3'd0;
    localparam [2:0] R_START = 3'd1;
    localparam [2:0] R_DATA  = 3'd2;
    localparam [2:0] R_NINTH = 3'd3;
    localparam [2:0] R_STOP  = 3'd4;
    localparam [2:0] R_BRK   = 3'd5;

    reg [2:0] st;
    reg [3:0] tc;       // tick number within the current bit
    reg [2:0] bn;       // data bit index
    reg [7:0] dat;      // received data, bit 0 first
    reg       s7;       // sample taken on tick 7
    reg       s8;       // sample taken on tick 8
    reg       allz;     // every bit decided so far in this frame was 0
    reg       nbit;     // received ninth bit

    // Line settings captured on the start tick.
    reg [1:0] wls;
    reg       pen;
    reg       eps;
    reg       sp;
    reg       mde;

    wire maj      = (s7 & s8) | (s7 & line) | (s8 & line);
    wire mid      = (tc == 4'd9);
    wire last_bit = (bn == {1'b1, wls});

    wire exp_par  = sp ? ~eps : (eps ? (^dat) : ~(^dat));
    wire pe       = ~mde & pen & (nbit ^ exp_par);
    wire fe       = ~maj;
    wire bi       = allz & ~maj;
    wire abit     = mde & nbit;

    assign done    = tick && (st == R_STOP) && mid;
    assign word    = {abit, bi, fe, pe, dat};
    assign mframe  = mde;
    assign busy    = (st == R_START) || (st == R_DATA) ||
                     (st == R_NINTH) || (st == R_STOP);
    assign brkwait = (st == R_BRK);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            st   <= R_IDLE;
            tc   <= 4'd0;
            bn   <= 3'd0;
            dat  <= 8'd0;
            s7   <= 1'b1;
            s8   <= 1'b1;
            allz <= 1'b0;
            nbit <= 1'b0;
            wls  <= 2'b00;
            pen  <= 1'b0;
            eps  <= 1'b0;
            sp   <= 1'b0;
            mde  <= 1'b0;
        end else if (tick) begin
            case (st)
                R_IDLE: begin
                    if (!line) begin
                        st   <= R_START;
                        tc   <= 4'd1;
                        bn   <= 3'd0;
                        dat  <= 8'd0;
                        allz <= 1'b1;
                        wls  <= cfg[1:0];
                        pen  <= cfg[2];
                        eps  <= cfg[3];
                        sp   <= cfg[4];
                        mde  <= cfg[5];
                    end
                end
                R_BRK: begin
                    if (line) begin
                        st <= R_IDLE;
                    end
                end
                default: begin
                    // R_START, R_DATA, R_NINTH, R_STOP
                    tc <= tc + 4'd1;
                    if (tc == 4'd7) begin
                        s7 <= line;
                    end
                    if (tc == 4'd8) begin
                        s8 <= line;
                    end
                    if (mid) begin
                        case (st)
                            R_START: begin
                                if (maj) begin
                                    st <= R_IDLE;   // false start
                                end
                            end
                            R_DATA: begin
                                dat[bn] <= maj;
                                allz    <= allz & ~maj;
                            end
                            R_NINTH: begin
                                nbit <= maj;
                                allz <= allz & ~maj;
                            end
                            default: begin
                                // R_STOP: character complete
                                st <= bi ? R_BRK : R_IDLE;
                            end
                        endcase
                    end
                    if (tc == 4'd15) begin
                        case (st)
                            R_START: begin
                                st <= R_DATA;
                                bn <= 3'd0;
                            end
                            R_DATA: begin
                                if (last_bit) begin
                                    st <= (pen | mde) ? R_NINTH : R_STOP;
                                end else begin
                                    bn <= bn + 3'd1;
                                end
                            end
                            R_NINTH: begin
                                st <= R_STOP;
                            end
                            default: begin
                                st <= st;
                            end
                        endcase
                    end
                end
            endcase
        end
    end

endmodule


// ----------------------------------------------------------------------------
// Receiver character timeout.
//
// threshold = TOC x (character time in ticks), character time computed from
// the current settings:  16 x (1 start + data bits + ninth bit) + stop ticks,
// stop ticks = 16 (STB=0), 24 (STB=1, 5 bits), 32 (STB=1, 6..8 bits).
//
// The counter clears when FIFOs are disabled, TOC is 0, the RX FIFO is
// empty, or a restart event (RBR read or a character offered to the FIFO)
// occurs.  Otherwise it counts ticks, stopping at the threshold.  The timeout
// is active while the counter is at or above the threshold and the FIFO holds
// data.
// ----------------------------------------------------------------------------
module gen_uart_rxto (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       tick,
    input  wire [1:0] wls,
    input  wire       stb,
    input  wire       xbit,
    input  wire [3:0] toc,
    input  wire       fifoe,
    input  wire       nempty,
    input  wire       restart,
    output wire       timeout
);

    wire [3:0]  nbits   = 4'd6 + {2'b00, wls} + {3'b000, xbit};
    wire [7:0]  stop_t  = (!stb)          ? 8'd16 :
                          (wls == 2'b00)  ? 8'd24 : 8'd32;
    wire [7:0]  ch_t    = {nbits, 4'b0000} + stop_t;
    wire [11:0] thr     = {8'd0, toc} * {4'd0, ch_t};

    reg  [11:0] cnt;

    wire hold_clear = !fifoe || (toc == 4'd0) || !nempty || restart;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cnt <= 12'd0;
        end else if (hold_clear) begin
            cnt <= 12'd0;
        end else if (tick && (cnt < thr)) begin
            cnt <= cnt + 12'd1;
        end
    end

    assign timeout = fifoe && (toc != 4'd0) && nempty && (cnt >= thr);

endmodule


// ----------------------------------------------------------------------------
// Multidrop receive address filter.
//
// Only acts on completed multidrop frames while address matching is enabled.
// An address character (A = 1) selects the receiver when its data equals the
// match address and deselects it otherwise; it is kept only on a match.  A
// data character (A = 0) is kept only while the receiver is selected.  Every
// other character is kept.  The selected state holds between address
// characters, whatever the mode.
// ----------------------------------------------------------------------------
module gen_uart_addrf (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       done,
    input  wire       mframe,
    input  wire       abit,
    input  wire [7:0] data,
    input  wire       ame,
    input  wire [7:0] maddr,
    output wire       keep,
    output reg        sel
);

    wire active = mframe & ame;
    wire match  = (data == maddr);

    assign keep = ~active | (abit ? match : sel);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sel <= 1'b0;
        end else if (done && active && abit) begin
            sel <= match;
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
    input  wire        rxd_i,
    output wire        txd_o,
    output reg         IRQ
);

    assign PREADY = 1'b1;

    // ------------------------------------------------------------------
    // APB decode.  PADDR[11:2] selects the register; other bits ignored.
    // ------------------------------------------------------------------
    wire [9:0] wa    = PADDR[11:2];
    wire       wr_en = PSEL & PENABLE & PWRITE;
    wire       rd_en = PSEL & PENABLE & ~PWRITE;

    wire a_00 = (wa == 10'd0);    // RBR / THR
    wire a_04 = (wa == 10'd1);    // IER
    wire a_08 = (wa == 10'd2);    // IIR / FCR
    wire a_0c = (wa == 10'd3);    // LCR
    wire a_10 = (wa == 10'd4);    // MCR
    wire a_14 = (wa == 10'd5);    // LSR
    wire a_1c = (wa == 10'd7);    // SCR
    wire a_20 = (wa == 10'd8);    // DLR
    wire a_24 = (wa == 10'd9);    // DLF
    wire a_30 = (wa == 10'd12);   // XCR
    wire a_34 = (wa == 10'd13);   // USR
    wire a_38 = (wa == 10'd14);   // MDR
    wire a_3c = (wa == 10'd15);   // TCR

    // ------------------------------------------------------------------
    // Registers
    // ------------------------------------------------------------------
    reg  [3:0]  ier;       // {PTIME, ELSI, ETBEI, ERBFI}
    reg  [6:0]  lcr;       // {BC, SP, EPS, PEN, STB, WLS[1:0]}
    reg         loop;      // MCR[4]
    reg  [7:0]  scr;
    reg  [15:0] dlr;       // integer baud divisor
    reg  [3:0]  dlf;       // fractional baud divisor (sixteenths)
    reg         fifoe;     // FCR[0]
    reg  [1:0]  tet;       // FCR[5:4]
    reg  [1:0]  rtrig;     // FCR[7:6]
    reg  [3:0]  gflen;     // XCR[3:0]
    reg  [3:0]  toc;       // XCR[7:4]
    reg         mde;       // MDR[0]
    reg         ame;       // MDR[1]
    reg  [7:0]  maddr;     // MDR[15:8]
    reg         htx;       // TCR[0]
    reg         thre_ip;   // THR-empty interrupt pending
    reg         oe;        // LSR[1]
    reg         bdet;      // busy-detect flag

    wire thr_wr = wr_en & a_00;
    wire ier_wr = wr_en & a_04;
    wire fcr_wr = wr_en & a_08;
    wire lcr_wr = wr_en & a_0c;
    wire mcr_wr = wr_en & a_10;
    wire scr_wr = wr_en & a_1c;
    wire dlr_wr = wr_en & a_20;
    wire dlf_wr = wr_en & a_24;
    wire xcr_wr = wr_en & a_30;
    wire mdr_wr = wr_en & a_38;
    wire tcr_wr = wr_en & a_3c;

    wire rbr_rd = rd_en & a_00;
    wire iir_rd = rd_en & a_08;
    wire lsr_rd = rd_en & a_14;
    wire usr_rd = rd_en & a_34;

    // ------------------------------------------------------------------
    // Baud generator
    // ------------------------------------------------------------------
    wire tick;

    gen_uart_baud u_baud (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .dlr   (dlr),
        .dlf   (dlf),
        .tick  (tick)
    );

    // ------------------------------------------------------------------
    // FIFO control from FCR writes
    // ------------------------------------------------------------------
    wire fcr_mode_chg = fcr_wr & (PWDATA[0] != fifoe);
    wire rx_clr       = fcr_mode_chg | (fcr_wr & PWDATA[0] & PWDATA[1]);
    wire tx_clr       = fcr_mode_chg | (fcr_wr & PWDATA[0] & PWDATA[2]);

    // ------------------------------------------------------------------
    // Transmit path
    // ------------------------------------------------------------------
    wire [4:0] tx_level;
    wire [8:0] tx_head;
    wire       tx_start;
    wire       tx_bit;
    wire       tx_busy;

    wire tx_nempty = (tx_level != 5'd0);
    wire tx_full   = fifoe ? tx_level[4] : tx_nempty;
    wire tx_push   = thr_wr & ~tx_full;

    gen_uart_txfifo u_txfifo (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .clr   (tx_clr),
        .wr    (tx_push),
        .wdata (PWDATA[8:0]),
        .rd    (tx_start),
        .rdata (tx_head),
        .level (tx_level)
    );

    gen_uart_tx u_tx (
        .clk         (PCLK),
        .rst_n       (PRESETn),
        .tick        (tick),
        .cfg         ({mde, lcr[5:0]}),
        .halt        (htx),
        .fifo_nempty (tx_nempty),
        .fifo_data   (tx_head),
        .start       (tx_start),
        .txd         (tx_bit),
        .busy        (tx_busy)
    );

    // Serial output: break control forces 0; loopback holds the pin at 1
    // and routes the serial output to the receiver instead.
    wire ser_out = lcr[6] ? 1'b0 : tx_bit;
    assign txd_o = loop ? 1'b1 : ser_out;

    // ------------------------------------------------------------------
    // Receive path
    // ------------------------------------------------------------------
    wire        rx_line;
    wire        rx_done;
    wire [11:0] rx_word;
    wire        rx_mframe;
    wire        rx_busy;
    wire        rx_brkwait;

    gen_uart_rxfront u_rxfront (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .rxd   (rxd_i),
        .loop  (loop),
        .lpbk  (ser_out),
        .gflen (gflen),
        .line  (rx_line)
    );

    gen_uart_rx u_rx (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .tick    (tick),
        .line    (rx_line),
        .cfg     ({mde, lcr[5:3], lcr[1:0]}),
        .done    (rx_done),
        .word    (rx_word),
        .mframe  (rx_mframe),
        .busy    (rx_busy),
        .brkwait (rx_brkwait)
    );

    wire rx_keep;
    wire rx_sel;

    gen_uart_addrf u_addrf (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .done   (rx_done),
        .mframe (rx_mframe),
        .abit   (rx_word[11]),
        .data   (rx_word[7:0]),
        .ame    (ame),
        .maddr  (maddr),
        .keep   (rx_keep),
        .sel    (rx_sel)
    );

    wire [4:0]  rx_level;
    wire [11:0] rx_head;
    wire        rx_anyerr;

    wire rx_offer  = rx_done & rx_keep;
    wire rx_nempty = (rx_level != 5'd0);
    wire rx_full   = fifoe ? rx_level[4] : rx_nempty;
    wire rx_ovr    = rx_offer & rx_full;
    // FIFO mode: an overrun character is dropped.
    // Character mode: an overrun character replaces the held one.
    wire rx_wr     = rx_offer & (~rx_full | ~fifoe);
    wire rx_rd     = (rbr_rd & rx_nempty) | (rx_ovr & ~fifoe);

    gen_uart_rxfifo u_rxfifo (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .clr    (rx_clr),
        .wr     (rx_wr),
        .wdata  (rx_word),
        .rd     (rx_rd),
        .clrflg (lsr_rd),
        .rdata  (rx_head),
        .level  (rx_level),
        .anyerr (rx_anyerr)
    );

    wire rx_timeout;

    gen_uart_rxto u_rxto (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .tick    (tick),
        .wls     (lcr[1:0]),
        .stb     (lcr[2]),
        .xbit    (lcr[3] | mde),
        .toc     (toc),
        .fifoe   (fifoe),
        .nempty  (rx_nempty),
        .restart (rbr_rd | rx_offer),
        .timeout (rx_timeout)
    );

    // ------------------------------------------------------------------
    // Busy detection: line-setting writes while the line is busy are
    // blocked (LCR keeps everything except BC) and flagged.
    // ------------------------------------------------------------------
    wire line_busy = tx_nempty | tx_busy | rx_busy;
    wire prot_wr   = lcr_wr | dlr_wr | dlf_wr | mdr_wr;
    wire prot_ok   = ~line_busy;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            bdet <= 1'b0;
        end else if (prot_wr & line_busy) begin
            bdet <= 1'b1;
        end else if (usr_rd) begin
            bdet <= 1'b0;
        end
    end

    // ------------------------------------------------------------------
    // Line status
    // ------------------------------------------------------------------
    wire       ptm  = ier[3] & fifoe;           // programmable THRE mode
    wire       thre = ptm ? tx_full : ~tx_nempty;
    wire       temt = ~tx_nempty & ~tx_busy;
    wire [7:0] lsr  = {fifoe & rx_anyerr, temt, thre,
                       rx_head[10], rx_head[9], rx_head[8], oe, rx_nempty};

    // ------------------------------------------------------------------
    // Interrupt identification
    // ------------------------------------------------------------------
    wire [4:0] trig_lvl = (rtrig == 2'd0) ? 5'd1 :
                          (rtrig == 2'd1) ? 5'd4 :
                          (rtrig == 2'd2) ? 5'd8 : 5'd14;
    wire [4:0] tet_lvl  = (tet == 2'd0) ? 5'd0 :
                          (tet == 2'd1) ? 5'd2 :
                          (tet == 2'd2) ? 5'd4 : 5'd8;

    wire int_rls = ier[2] & (oe | rx_head[10] | rx_head[9] | rx_head[8]);
    wire int_rda = ier[0] & (fifoe ? (rx_level >= trig_lvl) : rx_nempty);
    wire int_cti = ier[0] & rx_timeout;
    wire int_thr = ier[1] & (ptm ? (tx_level <= tet_lvl) : thre_ip);
    wire int_bsy = bdet;

    wire [3:0] iid = int_rls ? 4'b0110 :
                     int_rda ? 4'b0100 :
                     int_cti ? 4'b1100 :
                     int_thr ? 4'b0010 :
                     int_bsy ? 4'b0111 : 4'b0001;

    wire [7:0] iir = {fifoe, fifoe, 2'b00, iid};

    // THR-empty interrupt pending: set when the TX FIFO becomes empty or
    // when ETBEI goes 0 -> 1 with the TX FIFO empty; cleared by an
    // accepted THR write or by an IIR read that reports code 0010.
    wire tx_empty_evt = tx_nempty &
                        (tx_clr | ((tx_level == 5'd1) & tx_start & ~tx_push));
    wire etbei_rise   = ier_wr & PWDATA[1] & ~ier[1] & ~tx_nempty;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            thre_ip <= 1'b0;
        end else if (tx_push) begin
            thre_ip <= 1'b0;
        end else if (tx_empty_evt | etbei_rise) begin
            thre_ip <= 1'b1;
        end else if (iir_rd && (iid == 4'b0010)) begin
            thre_ip <= 1'b0;
        end
    end

    // Overrun flag: set wins over the clear by an LSR read.
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            oe <= 1'b0;
        end else if (rx_ovr) begin
            oe <= 1'b1;
        end else if (lsr_rd) begin
            oe <= 1'b0;
        end
    end

    // Registered interrupt output: any code other than "none".
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            IRQ <= 1'b0;
        end else begin
            IRQ <= (iid != 4'b0001);
        end
    end

    // ------------------------------------------------------------------
    // Register writes
    // ------------------------------------------------------------------
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            ier   <= 4'b0000;
            lcr   <= 7'h03;
            loop  <= 1'b0;
            scr   <= 8'h00;
            dlr   <= 16'h0000;
            dlf   <= 4'h0;
            fifoe <= 1'b0;
            tet   <= 2'b00;
            rtrig <= 2'b00;
            gflen <= 4'h0;
            toc   <= 4'h4;
            mde   <= 1'b0;
            ame   <= 1'b0;
            maddr <= 8'h00;
            htx   <= 1'b0;
        end else begin
            if (ier_wr) begin
                ier <= {PWDATA[7], PWDATA[2:0]};
            end
            if (lcr_wr) begin
                lcr[6] <= PWDATA[6];
                if (prot_ok) begin
                    lcr[5:0] <= PWDATA[5:0];
                end
            end
            if (mcr_wr) begin
                loop <= PWDATA[4];
            end
            if (scr_wr) begin
                scr <= PWDATA[7:0];
            end
            if (dlr_wr & prot_ok) begin
                dlr <= PWDATA[15:0];
            end
            if (dlf_wr & prot_ok) begin
                dlf <= PWDATA[3:0];
            end
            if (xcr_wr) begin
                gflen <= PWDATA[3:0];
                toc   <= PWDATA[7:4];
            end
            if (mdr_wr & prot_ok) begin
                mde   <= PWDATA[0];
                ame   <= PWDATA[1];
                maddr <= PWDATA[15:8];
            end
            if (tcr_wr) begin
                htx <= PWDATA[0];
            end
            if (fcr_wr) begin
                fifoe <= PWDATA[0];
                if (PWDATA[0]) begin
                    tet   <= PWDATA[5:4];
                    rtrig <= PWDATA[7:6];
                end
            end
        end
    end

    // ------------------------------------------------------------------
    // Read data (combinational, depends on PADDR in every cycle)
    // ------------------------------------------------------------------
    wire [5:0] usr = {rx_sel, rx_line, rx_brkwait, rx_busy, tx_busy, line_busy};

    always @(*) begin
        PRDATA = 32'd0;
        case (wa)
            10'd0:  PRDATA[8:0]  = {rx_head[11], rx_head[7:0]};
            10'd1:  PRDATA[7:0]  = {ier[3], 4'b0000, ier[2:0]};
            10'd2:  PRDATA[7:0]  = iir;
            10'd3:  PRDATA[7:0]  = {1'b0, lcr};
            10'd4:  PRDATA[7:0]  = {3'b000, loop, 4'b0000};
            10'd5:  PRDATA[7:0]  = lsr;
            10'd7:  PRDATA[7:0]  = scr;
            10'd8:  PRDATA[15:0] = dlr;
            10'd9:  PRDATA[3:0]  = dlf;
            10'd10: PRDATA[4:0]  = rx_level;
            10'd11: PRDATA[4:0]  = tx_level;
            10'd12: PRDATA[7:0]  = {toc, gflen};
            10'd13: PRDATA[5:0]  = usr;
            10'd14: PRDATA[15:0] = {maddr, 6'b000000, ame, mde};
            10'd15: PRDATA[0]    = htx;
            default: PRDATA      = 32'd0;
        endcase
    end

endmodule
