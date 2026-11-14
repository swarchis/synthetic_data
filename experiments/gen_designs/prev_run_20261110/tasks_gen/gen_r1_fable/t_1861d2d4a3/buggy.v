// ---------------------------------------------------------------------------
// gen_uart: 16550-style UART with an APB3 slave interface
//
//   gen_uart         top level: APB decode, configuration registers, read mux
//   gen_uart_baud    baud tick generator (16 ticks per bit)
//   gen_uart_fifo    16-entry / single-entry synchronous FIFO
//   gen_uart_tx      transmitter
//   gen_uart_rxfilt  receive synchronizer, loopback mux and glitch filter
//   gen_uart_rx      receiver (majority-vote sampling)
//   gen_uart_rxstat  receive line status, FIFO error count, character timeout
//   gen_uart_intr    interrupt identification and interrupt request
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// Baud tick generator
// ---------------------------------------------------------------------------
module gen_uart_baud (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [15:0] div,        // divisor register
    input  wire        div_load,   // divisor register is being written
    input  wire [15:0] div_wdata,  // value being written
    output wire        tick        // 1/16 bit time strobe
);

    reg [15:0] cnt;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            cnt <= 16'd0;
        else if (div_load)
            cnt <= div_wdata;
        else if (cnt <= 16'd1)
            cnt <= div;
        else
            cnt <= cnt - 16'd1;
    end

    assign tick = (cnt == 16'd1);

endmodule

// ---------------------------------------------------------------------------
// Synchronous FIFO: 16 entries when deep = 1, a single entry when deep = 0
// ---------------------------------------------------------------------------
module gen_uart_fifo #(
    parameter DW = 8
) (
    input  wire          clk,
    input  wire          rst_n,
    input  wire          clr,      // synchronous clear, wins over push and pop
    input  wire          deep,     // 1: 16 entries, 0: single entry
    input  wire          push,
    input  wire [DW-1:0] din,
    input  wire          pop,
    output wire [DW-1:0] dout,     // head entry
    output wire [DW-1:0] dnext,    // entry behind the head
    output wire [4:0]    level,
    output wire          empty,
    output wire          wr_new,   // din stored as a new entry
    output wire          wr_over,  // din replaces the single entry (deep = 0)
    output wire          wr_drop,  // din discarded (deep = 1, FIFO full)
    output wire          rd_ok     // head entry removed
);

    reg [DW-1:0] mem [0:15];
    reg [3:0]    wptr;
    reg [3:0]    rptr;
    reg [4:0]    cnt;
    integer      i;

    wire       full    = deep ? (cnt == 5'd16) : (cnt != 5'd0);
    wire [3:0] rptr_nx = rptr + 4'd1;

    assign empty = (cnt == 5'd0);
    assign level = cnt;
    assign dout  = mem[rptr];
    assign dnext = mem[rptr_nx];

    // a pop on the same edge makes room for the push
    assign rd_ok   = pop  & ~empty & ~clr;
    assign wr_new  = push & ~clr & (~full | rd_ok);
    assign wr_over = push & ~clr & full & ~rd_ok & ~deep;
    assign wr_drop = push & ~clr & full & ~rd_ok & deep;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            for (i = 0; i < 16; i = i + 1)
                mem[i] <= {DW{1'b0}};
            wptr <= 4'd0;
            rptr <= 4'd0;
            cnt  <= 5'd0;
        end else if (clr) begin
            wptr <= 4'd0;
            rptr <= 4'd0;
            cnt  <= 5'd0;
        end else begin
            if (wr_new) begin
                mem[wptr] <= din;
                wptr      <= wptr + 4'd1;
            end else if (wr_over) begin
                mem[rptr] <= din;
            end
            if (rd_ok)
                rptr <= rptr + 4'd1;
            cnt <= cnt + {4'd0, wr_new} - {4'd0, rd_ok};
        end
    end

endmodule

// ---------------------------------------------------------------------------
// Transmitter
// ---------------------------------------------------------------------------
module gen_uart_tx (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       tick,
    input  wire [1:0] wls,         // word length select
    input  wire       stb,         // two stop bits
    input  wire       pen,         // parity enable
    input  wire       eps,         // even parity select
    input  wire       sp,          // stick parity
    input  wire       fifo_empty,
    input  wire [7:0] fifo_data,
    output wire       fifo_pop,
    output wire       serial,      // line before break and loopback gating
    output wire       active
);

    localparam [2:0] ST_IDLE  = 3'd0,
                     ST_START = 3'd1,
                     ST_DATA  = 3'd2,
                     ST_PAR   = 3'd3,
                     ST_STOP  = 3'd4;

    reg [2:0] state;
    reg [3:0] tcnt;      // ticks spent in the current bit
    reg [2:0] bidx;      // index of the data bit on the line
    reg [7:0] sh;        // data bits still to send, next one in sh[0]
    reg       par_q;     // parity bit of the loaded character
    reg [1:0] wls_q;     // format captured at load
    reg       stb_q;
    reg       pen_q;
    reg       stop2;     // sending the first of two stop bits
    reg       txd_q;

    // parity over the data bits that will be sent
    reg [7:0] dmask;
    always @(*) begin
        case (wls)
            2'd0:    dmask = 8'h1F;
            2'd1:    dmask = 8'h3F;
            2'd2:    dmask = 8'h7F;
            default: dmask = 8'hFF;
        endcase
    end

    wire par_x  = ^(fifo_data & dmask);
    wire par_ld = sp ? ~eps : (eps ? par_x : ~par_x);

    wire bit_end   = (tcnt == 4'd15);
    wire last_bit  = (bidx == {1'b1, wls_q});
    wire frame_end = (state == ST_STOP) & bit_end & ~stop2;
    wire load      = tick & ~fifo_empty & ((state == ST_IDLE) | frame_end);

    assign fifo_pop = load;
    assign serial   = txd_q;
    assign active   = (state != ST_IDLE);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= ST_IDLE;
            tcnt  <= 4'd0;
            bidx  <= 3'd0;
            sh    <= 8'd0;
            par_q <= 1'b0;
            wls_q <= 2'd0;
            stb_q <= 1'b0;
            pen_q <= 1'b0;
            stop2 <= 1'b0;
            txd_q <= 1'b1;
        end else if (tick) begin
            if (load) begin
                // take the head of the FIFO and start the frame
                state <= ST_START;
                txd_q <= 1'b0;
                tcnt  <= 4'd0;
                bidx  <= 3'd0;
                sh    <= fifo_data;
                par_q <= par_ld;
                wls_q <= wls;
                stb_q <= stb;
                pen_q <= pen;
                stop2 <= 1'b0;
            end else begin
                case (state)
                    ST_START: begin
                        if (bit_end) begin
                            state <= ST_DATA;
                            txd_q <= sh[0];
                            sh    <= {1'b0, sh[7:1]};
                            bidx  <= 3'd0;
                            tcnt  <= 4'd0;
                        end else begin
                            tcnt <= tcnt + 4'd1;
                        end
                    end
                    ST_DATA: begin
                        if (bit_end) begin
                            tcnt <= 4'd0;
                            if (last_bit) begin
                                if (pen_q) begin
                                    state <= ST_PAR;
                                    txd_q <= par_q;
                                end else begin
                                    state <= ST_STOP;
                                    txd_q <= 1'b1;
                                    stop2 <= stb_q;
                                end
                            end else begin
                                txd_q <= sh[0];
                                sh    <= {1'b0, sh[7:1]};
                                bidx  <= bidx + 3'd1;
                            end
                        end else begin
                            tcnt <= tcnt + 4'd1;
                        end
                    end
                    ST_PAR: begin
                        if (bit_end) begin
                            state <= ST_STOP;
                            txd_q <= 1'b1;
                            stop2 <= stb_q;
                            tcnt  <= 4'd0;
                        end else begin
                            tcnt <= tcnt + 4'd1;
                        end
                    end
                    ST_STOP: begin
                        if (bit_end) begin
                            tcnt <= 4'd0;
                            if (stop2)
                                stop2 <= 1'b0;
                            else
                                state <= ST_IDLE;
                        end else begin
                            tcnt <= tcnt + 4'd1;
                        end
                    end
                    default: begin
                        // idle: wait for data
                        state <= ST_IDLE;
                    end
                endcase
            end
        end
    end

endmodule

// ---------------------------------------------------------------------------
// Receive input path: two-flop synchronizer, loopback mux, glitch filter
// ---------------------------------------------------------------------------
module gen_uart_rxfilt (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       rxd_i,
    input  wire       loop,        // take loop_in instead of the pin
    input  wire       loop_in,
    input  wire [3:0] width,       // filter width in clock cycles, 0 = bypass
    output wire       rxf          // receiver input
);

    reg       s1;
    reg       s2;
    reg       filt;
    reg [3:0] fcnt;

    wire       src    = loop ? loop_in : s2;
    wire [4:0] fcnt_p = {1'b0, fcnt} + 5'd1;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            s1   <= 1'b1;
            s2   <= 1'b1;
            filt <= 1'b1;
            fcnt <= 4'd0;
        end else begin
            s1 <= rxd_i;
            s2 <= s1;
            if (width == 4'd0) begin
                filt <= src;
                fcnt <= 4'd0;
            end else if (src == filt) begin
                fcnt <= 4'd0;
            end else if (fcnt_p >= {1'b0, width}) begin
                filt <= src;
                fcnt <= 4'd0;
            end else begin
                fcnt <= fcnt + 4'd1;
            end
        end
    end

    assign rxf = (width == 4'd0) ? src : filt;

endmodule

// ---------------------------------------------------------------------------
// Receiver
// ---------------------------------------------------------------------------
module gen_uart_rx (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        tick,
    input  wire        rxf,
    input  wire [1:0]  wls,
    input  wire        pen,
    input  wire        eps,
    input  wire        sp,
    output wire        done,       // a character completes in this cycle
    output wire [10:0] char,       // {BI, FE, PE, data}
    output wire        active
);

    localparam [2:0] SR_IDLE  = 3'd0,
                     SR_START = 3'd1,
                     SR_DATA  = 3'd2,
                     SR_PAR   = 3'd3,
                     SR_STOP  = 3'd4,
                     SR_HOLD  = 3'd5;

    reg [2:0] state;
    reg [3:0] scnt;      // sample number inside the current bit
    reg [2:0] bidx;      // index of the data bit being received
    reg [7:0] sh;        // received data bits
    reg [1:0] vote;      // samples 7 and 8 of the current bit
    reg       pbit;      // received parity bit
    reg [1:0] wls_q;     // format captured at the start bit
    reg       pen_q;
    reg       eps_q;
    reg       sp_q;

    // bit value: majority of samples 7, 8 and 9
    wire maj      = (vote[0] & vote[1]) | (vote[0] & rxf) | (vote[1] & rxf);
    wire decide   = (scnt == 4'd9);
    wire last_bit = (bidx == {1'b1, wls_q});

    wire par_x   = ^sh;
    wire par_exp = sp_q ? ~eps_q : (eps_q ? par_x : ~par_x);
    wire pe      = pen_q & (pbit != par_exp);
    wire fe      = ~maj;
    wire bi      = ~maj & (sh == 8'd0) & ~pbit;

    assign done   = tick & (state == SR_STOP) & decide;
    assign char   = {bi, fe, pe, sh};
    assign active = (state != SR_IDLE);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= SR_IDLE;
            scnt  <= 4'd0;
            bidx  <= 3'd0;
            sh    <= 8'd0;
            vote  <= 2'b11;
            pbit  <= 1'b0;
            wls_q <= 2'd0;
            pen_q <= 1'b0;
            eps_q <= 1'b0;
            sp_q  <= 1'b0;
        end else if (tick) begin
            case (state)
                SR_IDLE: begin
                    if (!rxf) begin
                        // sample 0 of a start bit
                        state <= SR_START;
                        scnt  <= 4'd1;
                        bidx  <= 3'd0;
                        sh    <= 8'd0;
                        pbit  <= 1'b0;
                        wls_q <= wls;
                        pen_q <= pen;
                        eps_q <= eps;
                        sp_q  <= sp;
                    end
                end
                SR_HOLD: begin
                    // after a low stop bit: wait for the line to return high
                    if (rxf)
                        state <= SR_IDLE;
                end
                default: begin
                    scnt <= scnt + 4'd1;
                    if (scnt == 4'd7)
                        vote[0] <= rxf;
                    if (scnt == 4'd8)
                        vote[1] <= rxf;
                    if (decide) begin
                        case (state)
                            SR_START: begin
                                if (maj)
                                    state <= SR_IDLE;
                                else
                                    state <= SR_DATA;
                            end
                            SR_DATA: begin
                                sh[bidx] <= maj;
                                if (last_bit)
                                    state <= pen_q ? SR_PAR : SR_STOP;
                                else
                                    bidx <= bidx + 3'd1;
                            end
                            SR_PAR: begin
                                pbit  <= maj;
                                state <= SR_STOP;
                            end
                            default: begin
                                // stop bit
                                state <= maj ? SR_IDLE : SR_HOLD;
                            end
                        endcase
                    end
                end
            endcase
        end
    end

endmodule

// ---------------------------------------------------------------------------
// Receive status: OE/PE/FE/BI latches, FIFO error count, character timeout
// ---------------------------------------------------------------------------
module gen_uart_rxstat (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       tick,
    input  wire       fifoen,
    input  wire [1:0] wls,
    input  wire       stb,
    input  wire       pen,
    input  wire       rx_done,     // a character completes (stored or not)
    input  wire       rx_clr,      // receive FIFO is being cleared
    input  wire       wr_new,      // receive FIFO write events
    input  wire       wr_over,
    input  wire       wr_drop,
    input  wire       rd_ok,       // receive FIFO head removed
    input  wire       rx_empty,
    input  wire [4:0] rx_level,
    input  wire [2:0] din_flags,   // {BI, FE, PE} of the completing character
    input  wire [2:0] head_flags,  // of the head entry
    input  wire [2:0] next_flags,  // of the entry behind the head
    input  wire       rd_lsr,
    output reg        oe,
    output reg        pe,
    output reg        fe,
    output reg        bi,
    output wire       fifo_err,
    output wire       to_flag
);

    // ---- error flags are shown when their character reaches the head ----
    wire head_din  = (wr_new & (rx_empty | (rd_ok & (rx_level == 5'd1)))) | wr_over;
    wire head_next = rd_ok & (rx_level > 5'd1);

    wire [2:0] reveal = head_din  ? din_flags  :
                        head_next ? next_flags : 3'b000;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            oe <= 1'b0;
            pe <= 1'b0;
            fe <= 1'b0;
            bi <= 1'b0;
        end else begin
            if (wr_over | wr_drop)
                oe <= 1'b1;
            else if (rd_lsr)
                oe <= 1'b0;

            if (reveal[0])
                pe <= 1'b1;
            else if (rd_lsr)
                pe <= 1'b0;

            if (reveal[1])
                fe <= 1'b1;
            else if (rd_lsr)
                fe <= 1'b0;

            if (reveal[2])
                bi <= 1'b1;
            else if (rd_lsr)
                bi <= 1'b0;
        end
    end

    // ---- number of stored entries that carry an error flag ----
    reg [4:0] errcnt;

    wire err_inc = (wr_new | wr_over) & (|din_flags);
    wire err_dec = (rd_ok  | wr_over) & (|head_flags);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            errcnt <= 5'd0;
        else if (rx_clr)
            errcnt <= 5'd0;
        else
            errcnt <= errcnt + {4'd0, err_inc} - {4'd0, err_dec};
    end

    assign fifo_err = fifoen & (errcnt != 5'd0);

    // ---- character timeout: four character times without FIFO activity ----
    reg [9:0] tocnt;

    // bit times per character: start + data + parity + stop
    wire [3:0] frame_bits = 4'd7 + {2'd0, wls} + {3'd0, pen} + {3'd0, stb};
    wire [9:0] to_limit   = {frame_bits, 6'd0};

    assign to_flag = (tocnt >= to_limit);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            tocnt <= 10'd0;
        else if (!fifoen | rx_empty | rx_done | rd_ok | rx_clr)
            tocnt <= 10'd0;
        else if (tick & ~to_flag)
            tocnt <= tocnt + 10'd1;
    end

endmodule

// ---------------------------------------------------------------------------
// Interrupt identification and interrupt request
// ---------------------------------------------------------------------------
module gen_uart_intr (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [2:0] ier,         // {ELSI, ETBEI, ERBFI}
    input  wire       ls_any,      // OE | PE | FE | BI
    input  wire       fifoen,
    input  wire [1:0] rxtrig,
    input  wire [4:0] rx_level,
    input  wire       to_flag,
    input  wire       tx_empty,
    input  wire       wr_thr,      // write to THR
    input  wire       etbei_rise,  // IER write turning ETBEI on
    input  wire       rd_iir,      // read of IIR
    output wire [3:0] iid,         // IIR[3:0]
    output reg        thre_ip,     // THR-empty interrupt latch
    output reg        irq
);

    localparam [3:0] IID_NONE = 4'b0001,
                     IID_THRE = 4'b0010,
                     IID_RDA  = 4'b0100,
                     IID_RLS  = 4'b0110,
                     IID_CTI  = 4'b1100;

    // receive FIFO trigger level
    reg [4:0] trig;
    always @(*) begin
        case (rxtrig)
            2'd0:    trig = 5'd1;
            2'd1:    trig = 5'd4;
            2'd2:    trig = 5'd8;
            default: trig = 5'd14;
        endcase
    end

    wire rda_lvl = fifoen ? (rx_level >= trig) : (rx_level != 5'd0);

    wire pend_rls  = ier[2] & ls_any;
    wire pend_rda  = ier[0] & rda_lvl;
    wire pend_cti  = ier[0] & to_flag;
    wire pend_thre = ier[1] & thre_ip;

    // fixed priority: line status, data available, timeout, THR empty
    assign iid = pend_rls  ? IID_RLS  :
                 pend_rda  ? IID_RDA  :
                 pend_cti  ? IID_CTI  :
                 pend_thre ? IID_THRE : IID_NONE;

    reg thre_prev;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            thre_prev <= 1'b1;
            thre_ip   <= 1'b0;
            irq       <= 1'b0;
        end else begin
            thre_prev <= tx_empty;
            if (wr_thr)
                thre_ip <= 1'b0;
            else if ((tx_empty & ~thre_prev) | (etbei_rise & tx_empty))
                thre_ip <= 1'b1;
            else if (rd_iir & (iid == IID_THRE))
                thre_ip <= 1'b0;
            irq <= ~iid[0];
        end
    end

endmodule

// ---------------------------------------------------------------------------
// Top level
// ---------------------------------------------------------------------------
module gen_uart (
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    input  wire [31:0] PADDR,
    input  wire [31:0] PWDATA,
    output wire [31:0] PRDATA,
    output wire        PREADY,
    output wire        IRQ,
    input  wire        rxd_i,
    output wire        txd_o
);
  // TODO: missing logic
endmodule
