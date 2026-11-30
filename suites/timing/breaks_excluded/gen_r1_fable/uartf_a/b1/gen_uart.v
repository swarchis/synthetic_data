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

    reg [19:0] cnt;      // clock cycle within the current bit time, from 1
    reg [3:0]  tnum;     // ticks already given in this bit time

    // tick n of a bit time falls n divisor periods after the bit time starts
    wire [4:0]  tnum_nx = {1'b0, tnum} + 5'd1;
    wire [20:0] due     = tnum_nx * div;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cnt  <= 20'd0;
            tnum <= 4'd0;
        end else if (div_load) begin
            cnt  <= 20'd1;
            tnum <= 4'd0;
        end else if (tick) begin
            cnt  <= (tnum == 4'd15) ? 20'd1 : cnt + 20'd1;
            tnum <= tnum + 4'd1;
        end else begin
            cnt  <= cnt + 20'd1;
        end
    end

    assign tick = (div != 16'd0) && ({1'b0, cnt} == due);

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

    // register word index (PADDR[11:2])
    localparam [9:0] A_DATA = 10'h000,   // 0x00  RBR / THR
                     A_IER  = 10'h001,   // 0x04
                     A_IIR  = 10'h002,   // 0x08
                     A_LCR  = 10'h003,   // 0x0C
                     A_MCR  = 10'h004,   // 0x10
                     A_LSR  = 10'h005,   // 0x14
                     A_SCR  = 10'h007,   // 0x1C
                     A_DIV  = 10'h008,   // 0x20
                     A_GFR  = 10'h009,   // 0x24
                     A_FSR  = 10'h00A,   // 0x28
                     A_FCR  = 10'h00B;   // 0x2C

    // ------------------------------------------------------------------
    // APB decode
    // ------------------------------------------------------------------
    wire [9:0] widx   = PADDR[11:2];
    wire       acc_wr = PSEL & PENABLE & PWRITE;
    wire       acc_rd = PSEL & PENABLE & ~PWRITE;

    wire wr_thr = acc_wr & (widx == A_DATA);
    wire wr_ier = acc_wr & (widx == A_IER);
    wire wr_fcr = acc_wr & (widx == A_FCR);
    wire wr_lcr = acc_wr & (widx == A_LCR);
    wire wr_mcr = acc_wr & (widx == A_MCR);
    wire wr_scr = acc_wr & (widx == A_SCR);
    wire wr_div = acc_wr & (widx == A_DIV);
    wire wr_gfr = acc_wr & (widx == A_GFR);

    wire rd_rbr = acc_rd & (widx == A_DATA);
    wire rd_iir = acc_rd & (widx == A_IIR);
    wire rd_lsr = acc_rd & (widx == A_LSR);

    assign PREADY = 1'b1;

    // ------------------------------------------------------------------
    // Configuration registers
    // ------------------------------------------------------------------
    reg [2:0]  ier;      // {ELSI, ETBEI, ERBFI}
    reg [6:0]  lcr;      // {BC, SP, EPS, PEN, STB, WLS[1:0]}
    reg        loop;     // MCR[4]
    reg [7:0]  scr;
    reg [15:0] div;
    reg [3:0]  gfw;
    reg        fifoen;   // FCR[0]
    reg [1:0]  rxtrig;   // FCR[7:6]

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            ier    <= 3'd0;
            lcr    <= 7'd0;
            loop   <= 1'b0;
            scr    <= 8'd0;
            div    <= 16'd0;
            gfw    <= 4'd0;
            fifoen <= 1'b0;
            rxtrig <= 2'd0;
        end else begin
            if (wr_ier)
                ier <= PWDATA[2:0];
            if (wr_lcr)
                lcr <= PWDATA[6:0];
            if (wr_mcr)
                loop <= PWDATA[4];
            if (wr_scr)
                scr <= PWDATA[7:0];
            if (wr_div)
                div <= PWDATA[15:0];
            if (wr_gfr)
                gfw <= PWDATA[3:0];
            if (wr_fcr) begin
                fifoen <= PWDATA[0];
                rxtrig <= PWDATA[7:6];
            end
        end
    end

    wire [1:0] lcr_wls = lcr[1:0];
    wire       lcr_stb = lcr[2];
    wire       lcr_pen = lcr[3];
    wire       lcr_eps = lcr[4];
    wire       lcr_sp  = lcr[5];
    wire       lcr_bc  = lcr[6];

    // FIFO clears: FCR bits 1 and 2, and any change of the FIFO enable
    wire fifoen_chg = wr_fcr & (PWDATA[0] != fifoen);
    wire rx_clr     = (wr_fcr & PWDATA[1]) | fifoen_chg;
    wire tx_clr     = (wr_fcr & PWDATA[2]) | fifoen_chg;

    // ------------------------------------------------------------------
    // Baud generator
    // ------------------------------------------------------------------
    wire tick;

    gen_uart_baud u_baud (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .div       (div),
        .div_load  (wr_div),
        .div_wdata (PWDATA[15:0]),
        .tick      (tick)
    );

    // ------------------------------------------------------------------
    // Transmit path
    // ------------------------------------------------------------------
    wire [7:0] tx_head;
    wire [7:0] tx_next;
    wire [4:0] tx_level;
    wire       tx_empty;
    wire       tx_wr_new;
    wire       tx_wr_over;
    wire       tx_wr_drop;
    wire       tx_rd_ok;
    wire       tx_pop;
    wire       tx_serial;
    wire       tx_active;

    gen_uart_fifo #(.DW(8)) u_txfifo (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .clr     (tx_clr),
        .deep    (fifoen),
        .push    (wr_thr),
        .din     (PWDATA[7:0]),
        .pop     (tx_pop),
        .dout    (tx_head),
        .dnext   (tx_next),
        .level   (tx_level),
        .empty   (tx_empty),
        .wr_new  (tx_wr_new),
        .wr_over (tx_wr_over),
        .wr_drop (tx_wr_drop),
        .rd_ok   (tx_rd_ok)
    );

    gen_uart_tx u_tx (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .tick       (tick),
        .wls        (lcr_wls),
        .stb        (lcr_stb),
        .pen        (lcr_pen),
        .eps        (lcr_eps),
        .sp         (lcr_sp),
        .fifo_empty (tx_empty),
        .fifo_data  (tx_head),
        .fifo_pop   (tx_pop),
        .serial     (tx_serial),
        .active     (tx_active)
    );

    // break control forces the line low; the pin idles high in loopback
    wire tx_line = tx_serial & ~lcr_bc;

    assign txd_o = tx_line | loop;

    // ------------------------------------------------------------------
    // Receive path
    // ------------------------------------------------------------------
    wire        rxf;
    wire        rx_done;
    wire [10:0] rx_char;
    wire        rx_active;
    wire [10:0] rx_head;
    wire [10:0] rx_next;
    wire [4:0]  rx_level;
    wire        rx_empty;
    wire        rx_wr_new;
    wire        rx_wr_over;
    wire        rx_wr_drop;
    wire        rx_rd_ok;

    gen_uart_rxfilt u_rxfilt (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .rxd_i   (rxd_i),
        .loop    (loop),
        .loop_in (tx_line),
        .width   (gfw),
        .rxf     (rxf)
    );

    gen_uart_rx u_rx (
        .clk    (PCLK),
        .rst_n  (PRESETn),
        .tick   (tick),
        .rxf    (rxf),
        .wls    (lcr_wls),
        .pen    (lcr_pen),
        .eps    (lcr_eps),
        .sp     (lcr_sp),
        .done   (rx_done),
        .char   (rx_char),
        .active (rx_active)
    );

    gen_uart_fifo #(.DW(11)) u_rxfifo (
        .clk     (PCLK),
        .rst_n   (PRESETn),
        .clr     (rx_clr),
        .deep    (fifoen),
        .push    (rx_done),
        .din     (rx_char),
        .pop     (rd_rbr),
        .dout    (rx_head),
        .dnext   (rx_next),
        .level   (rx_level),
        .empty   (rx_empty),
        .wr_new  (rx_wr_new),
        .wr_over (rx_wr_over),
        .wr_drop (rx_wr_drop),
        .rd_ok   (rx_rd_ok)
    );

    wire lsr_oe;
    wire lsr_pe;
    wire lsr_fe;
    wire lsr_bi;
    wire lsr_ferr;
    wire to_flag;

    gen_uart_rxstat u_rxstat (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .tick       (tick),
        .fifoen     (fifoen),
        .wls        (lcr_wls),
        .stb        (lcr_stb),
        .pen        (lcr_pen),
        .rx_done    (rx_done),
        .rx_clr     (rx_clr),
        .wr_new     (rx_wr_new),
        .wr_over    (rx_wr_over),
        .wr_drop    (rx_wr_drop),
        .rd_ok      (rx_rd_ok),
        .rx_empty   (rx_empty),
        .rx_level   (rx_level),
        .din_flags  (rx_char[10:8]),
        .head_flags (rx_head[10:8]),
        .next_flags (rx_next[10:8]),
        .rd_lsr     (rd_lsr),
        .oe         (lsr_oe),
        .pe         (lsr_pe),
        .fe         (lsr_fe),
        .bi         (lsr_bi),
        .fifo_err   (lsr_ferr),
        .to_flag    (to_flag)
    );

    // ------------------------------------------------------------------
    // Interrupts
    // ------------------------------------------------------------------
    wire [3:0] iid;
    wire       thre_ip;
    wire       irq_q;

    gen_uart_intr u_intr (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .ier        (ier),
        .ls_any     (lsr_oe | lsr_pe | lsr_fe | lsr_bi),
        .fifoen     (fifoen),
        .rxtrig     (rxtrig),
        .rx_level   (rx_level),
        .to_flag    (to_flag),
        .tx_empty   (tx_empty),
        .wr_thr     (wr_thr),
        .etbei_rise (wr_ier & PWDATA[1] & ~ier[1]),
        .rd_iir     (rd_iir),
        .iid        (iid),
        .thre_ip    (thre_ip),
        .irq        (irq_q)
    );

    assign IRQ = irq_q;

    // ------------------------------------------------------------------
    // Read mux
    // ------------------------------------------------------------------
    wire lsr_dr   = ~rx_empty;
    wire lsr_thre = tx_empty;
    wire lsr_temt = tx_empty & ~tx_active;

    wire [7:0] lsr = {lsr_ferr, lsr_temt, lsr_thre,
                      lsr_bi, lsr_fe, lsr_pe, lsr_oe, lsr_dr};

    wire [7:0] iir = {fifoen, fifoen, 2'b00, iid};

    wire [7:0] fcr = {rxtrig, 5'd0, fifoen};

    wire [31:0] fsr = {11'd0, thre_ip, to_flag, tx_active, rx_active, rxf,
                       3'd0, tx_level,
                       3'd0, rx_level};

    reg [31:0] rdata;

    always @(*) begin
        case (widx)
            A_DATA:  rdata = rx_empty ? 32'd0 : {21'd0, rx_head};
            A_IER:   rdata = {29'd0, ier};
            A_IIR:   rdata = {24'd0, iir};
            A_LCR:   rdata = {25'd0, lcr};
            A_MCR:   rdata = {27'd0, loop, 4'd0};
            A_LSR:   rdata = {24'd0, lsr};
            A_SCR:   rdata = {24'd0, scr};
            A_DIV:   rdata = {16'd0, div};
            A_GFR:   rdata = {28'd0, gfw};
            A_FSR:   rdata = fsr;
            A_FCR:   rdata = {24'd0, fcr};
            default: rdata = 32'd0;
        endcase
    end

    assign PRDATA = (PSEL & ~PWRITE) ? rdata : 32'd0;

    // signals that are intentionally not used
    wire unused_ok = &{1'b0,
                       PADDR[31:12], PADDR[1:0], PWDATA[31:16],
                       tx_next, tx_wr_new, tx_wr_over, tx_wr_drop, tx_rd_ok,
                       rx_next[7:0]};

endmodule
