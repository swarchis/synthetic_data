// ---------------------------------------------------------------------------
// gen_uart: 16550-style UART with APB3 slave interface
//
//   gen_uart        top level: APB registers, line status, interrupts
//   gen_uart_baud   16x baud tick generator
//   gen_uart_fifo   16-entry FIFO with one-entry (non-FIFO) mode
//   gen_uart_tx     transmitter
//   gen_uart_rxin   receive pin synchronizer and glitch filter
//   gen_uart_rx     receiver
//
// One clock (PCLK), asynchronous active-low reset (PRESETn).
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// Baud tick generator.
// A 16-bit down counter. It reloads from the divisor when it is 0 or 1 and is
// loaded directly by a divisor write. A tick is a cycle in which the counter
// equals 1, so a divisor of N gives one tick every N clocks, a divisor of 1
// gives a tick on every clock and a divisor of 0 gives no ticks at all.
// ---------------------------------------------------------------------------
module gen_uart_baud (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        div_we,
    input  wire [15:0] div_wdata,
    input  wire [15:0] div,
    output wire        tick
);

    reg [15:0] cnt;

    assign tick = (cnt == 16'd1);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cnt <= 16'd0;
        end else if (div_we) begin
            cnt <= div_wdata;
        end else if (cnt <= 16'd1) begin
            cnt <= div;
        end else begin
            cnt <= cnt - 16'd1;
        end
    end

endmodule

// ---------------------------------------------------------------------------
// 16-entry FIFO.
//   single = 1 : only one entry is used (16450-style holding register).
//   A push is stored when the FIFO is not full, or when an entry is popped on
//   the same edge. A push that finds the FIFO full (and no pop) is dropped in
//   FIFO mode and replaces the stored entry in single mode.
//   clr empties the FIFO and wins over push and pop.
// ---------------------------------------------------------------------------
module gen_uart_fifo #(
    parameter WIDTH = 8
) (
    input  wire             clk,
    input  wire             rst_n,
    input  wire             clr,
    input  wire             single,
    input  wire             push,
    input  wire [WIDTH-1:0] wdata,
    input  wire             pop,
    output wire [WIDTH-1:0] head,
    output wire [WIDTH-1:0] second,
    output wire [4:0]       level,
    output wire             empty,
    output wire             full,
    output wire             push_ok,
    output wire             push_ovw,
    output wire             push_drop,
    output wire             pop_ok,
    output wire             going_empty
);

    reg [WIDTH-1:0] mem [0:15];
    reg [3:0]       wptr;
    reg [3:0]       rptr;
    reg [4:0]       cnt;

    wire [3:0] rptr_inc = rptr + 4'd1;

    integer i;

    assign level = cnt;
    assign empty = (cnt == 5'd0);
    assign full  = single ? (cnt != 5'd0) : (cnt == 5'd16);

    assign pop_ok    = pop & ~empty & ~clr;
    assign push_ok   = push & ~clr & (~full | pop_ok);
    assign push_ovw  = push & ~clr & full & ~pop_ok & single;
    assign push_drop = push & ~clr & full & ~pop_ok & ~single;

    assign going_empty = ~empty & (clr | (pop_ok & ~push_ok & (cnt == 5'd1)));

    assign head   = empty ? {WIDTH{1'b0}} : mem[rptr];
    assign second = mem[rptr_inc];

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wptr <= 4'd0;
            rptr <= 4'd0;
            cnt  <= 5'd0;
            for (i = 0; i < 16; i = i + 1) begin
                mem[i] <= {WIDTH{1'b0}};
            end
        end else if (clr) begin
            wptr <= 4'd0;
            rptr <= 4'd0;
            cnt  <= 5'd0;
        end else begin
            if (push_ok) begin
                mem[wptr] <= wdata;
                wptr      <= wptr + 4'd1;
            end
            if (push_ovw) begin
                mem[rptr] <= wdata;
            end
            if (pop_ok) begin
                rptr <= rptr_inc;
            end
            if (push_ok & ~pop_ok) begin
                cnt <= cnt + 5'd1;
            end else if (pop_ok & ~push_ok) begin
                cnt <= cnt - 5'd1;
            end
        end
    end

endmodule

// ---------------------------------------------------------------------------
// Transmitter.
// Advances only on baud ticks. Every bit cell is 16 ticks. The frame format
// and the parity bit are captured when the character is loaded.
// ---------------------------------------------------------------------------
module gen_uart_tx (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       tick,
    input  wire       fifo_empty,
    input  wire [7:0] fifo_data,
    input  wire [1:0] wls,
    input  wire       stb,
    input  wire       pen,
    input  wire       eps,
    input  wire       sp,
    output wire       fifo_pop,
    output wire       ser,
    output wire       idle
);

    localparam [2:0] S_IDLE  = 3'd0;
    localparam [2:0] S_START = 3'd1;
    localparam [2:0] S_DATA  = 3'd2;
    localparam [2:0] S_PAR   = 3'd3;
    localparam [2:0] S_STOP  = 3'd4;

    reg [2:0] state;
    reg [3:0] os;        // tick counter inside the bit cell
    reg [2:0] bitn;      // data bit index
    reg [7:0] sh;        // shift register
    reg       ser_q;     // serial output
    reg       stop2;     // sending the second stop bit
    reg [1:0] wls_l;     // captured format
    reg       stb_l;
    reg       pen_l;
    reg       par_l;     // captured parity bit

    wire cell_end  = tick & (os == 4'd15);
    wire last_data = (bitn == {1'b1, wls_l});
    wire frame_end = cell_end & (state == S_STOP) & (stop2 | ~stb_l);
    wire load      = tick & ~fifo_empty & ((state == S_IDLE) | frame_end);

    // Parity over the data bits that are actually sent.
    reg [7:0] dmask;
    always @(*) begin
        case (wls)
            2'd0:    dmask = 8'h1F;
            2'd1:    dmask = 8'h3F;
            2'd2:    dmask = 8'h7F;
            default: dmask = 8'hFF;
        endcase
    end

    wire par_even = ^(fifo_data & dmask);
    wire par_bit  = sp ? ~eps : (eps ? par_even : ~par_even);

    assign fifo_pop = load;
    assign ser      = ser_q;
    assign idle     = (state == S_IDLE);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= S_IDLE;
            os    <= 4'd0;
            bitn  <= 3'd0;
            sh    <= 8'd0;
            ser_q <= 1'b1;
            stop2 <= 1'b0;
            wls_l <= 2'd0;
            stb_l <= 1'b0;
            pen_l <= 1'b0;
            par_l <= 1'b0;
        end else if (load) begin
            state <= S_START;
            os    <= 4'd0;
            bitn  <= 3'd0;
            sh    <= fifo_data;
            ser_q <= 1'b0;
            stop2 <= 1'b0;
            wls_l <= wls;
            stb_l <= stb;
            pen_l <= pen;
            par_l <= par_bit;
        end else if (tick) begin
            case (state)
                S_START: begin
                    os <= os + 4'd1;
                    if (cell_end) begin
                        state <= S_DATA;
                        ser_q <= sh[0];
                    end
                end
                S_DATA: begin
                    os <= os + 4'd1;
                    if (cell_end) begin
                        if (last_data) begin
                            if (pen_l) begin
                                state <= S_PAR;
                                ser_q <= par_l;
                            end else begin
                                state <= S_STOP;
                                ser_q <= 1'b1;
                            end
                        end else begin
                            bitn  <= bitn + 3'd1;
                            sh    <= {1'b0, sh[7:1]};
                            ser_q <= sh[1];
                        end
                    end
                end
                S_PAR: begin
                    os <= os + 4'd1;
                    if (cell_end) begin
                        state <= S_STOP;
                        ser_q <= 1'b1;
                    end
                end
                S_STOP: begin
                    os <= os + 4'd1;
                    if (cell_end) begin
                        if (stb_l & ~stop2) begin
                            stop2 <= 1'b1;
                        end else begin
                            state <= S_IDLE;
                        end
                    end
                end
                default: begin
                    state <= S_IDLE;
                end
            endcase
        end
    end

endmodule

// ---------------------------------------------------------------------------
// Receive pin conditioning: two-flop synchronizer followed by a glitch filter.
// The filter output changes only after three consecutive synchronized samples
// agree. Both run all the time; the top level selects which one is used.
// ---------------------------------------------------------------------------
module gen_uart_rxin (
    input  wire clk,
    input  wire rst_n,
    input  wire rxd,
    output wire sync,
    output wire filt
);

    reg       meta_q;
    reg       sync_q;
    reg [2:0] hist;
    reg       filt_q;

    assign sync = sync_q;
    assign filt = filt_q;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            meta_q <= 1'b1;
            sync_q <= 1'b1;
            hist   <= 3'b111;
            filt_q <= 1'b1;
        end else begin
            meta_q <= rxd;
            sync_q <= meta_q;
            hist   <= {hist[1:0], sync_q};
            if (hist == 3'b111) begin
                filt_q <= 1'b1;
            end else if (hist == 3'b000) begin
                filt_q <= 1'b0;
            end
        end
    end

endmodule

// ---------------------------------------------------------------------------
// Receiver.
// Advances only on baud ticks. A frame starts on a tick that finds the input
// low while idle. Each bit cell is 16 ticks; its value is the majority of the
// input at the 7th, 8th and 9th tick of the cell. The frame format is captured
// at the start tick. Only the first stop bit is checked. After a stop bit that
// reads 0 the receiver waits for the line to return high.
// ---------------------------------------------------------------------------
module gen_uart_rx (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       tick,
    input  wire       rx_in,
    input  wire [1:0] wls,
    input  wire       pen,
    input  wire       eps,
    input  wire       sp,
    output wire       done,
    output wire [7:0] data,
    output wire       pe,
    output wire       fe,
    output wire       bi
);

    localparam [2:0] R_IDLE  = 3'd0;
    localparam [2:0] R_START = 3'd1;
    localparam [2:0] R_DATA  = 3'd2;
    localparam [2:0] R_PAR   = 3'd3;
    localparam [2:0] R_STOP  = 3'd4;
    localparam [2:0] R_WAIT  = 3'd5;

    reg [2:0] state;
    reg [3:0] os;        // tick counter inside the bit cell
    reg [2:0] bitn;      // data bit index
    reg [7:0] sh;        // received data bits
    reg       smp1;      // first sample of the cell
    reg       smp2;      // second sample of the cell
    reg       par_rx;    // received parity bit
    reg [1:0] wls_l;     // captured format
    reg       pen_l;
    reg       eps_l;
    reg       sp_l;

    wire vote     = (smp1 & smp2) | (smp1 & rx_in) | (smp2 & rx_in);
    wire decide   = tick & (os == 4'd8);
    wire cell_end = tick & (os == 4'd15);

    wire par_even = ^sh;
    wire par_exp  = sp_l ? ~eps_l : (eps_l ? par_even : ~par_even);

    assign done = decide & (state == R_STOP);
    assign data = sh;
    assign pe   = pen_l & (par_rx != par_exp);
    assign fe   = ~vote;
    assign bi   = ~vote & (sh == 8'd0) & ~(pen_l & par_rx);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state  <= R_IDLE;
            os     <= 4'd0;
            bitn   <= 3'd0;
            sh     <= 8'd0;
            smp1   <= 1'b1;
            smp2   <= 1'b1;
            par_rx <= 1'b0;
            wls_l  <= 2'd0;
            pen_l  <= 1'b0;
            eps_l  <= 1'b0;
            sp_l   <= 1'b0;
        end else if (tick) begin
            case (state)
                R_IDLE: begin
                    if (~rx_in) begin
                        state  <= R_START;
                        os     <= 4'd0;
                        bitn   <= 3'd0;
                        sh     <= 8'd0;
                        par_rx <= 1'b0;
                        wls_l  <= wls;
                        pen_l  <= pen;
                        eps_l  <= eps;
                        sp_l   <= sp;
                    end
                end
                R_WAIT: begin
                    if (rx_in) begin
                        state <= R_IDLE;
                    end
                end
                R_START: begin
                    os <= os + 4'd1;
                    if (os == 4'd6) begin
                        smp1 <= rx_in;
                    end
                    if (os == 4'd7) begin
                        smp2 <= rx_in;
                    end
                    if (decide & vote) begin
                        state <= R_IDLE;
                    end else if (cell_end) begin
                        state <= R_DATA;
                    end
                end
                R_DATA: begin
                    os <= os + 4'd1;
                    if (os == 4'd6) begin
                        smp1 <= rx_in;
                    end
                    if (os == 4'd7) begin
                        smp2 <= rx_in;
                    end
                    if (decide) begin
                        sh[bitn] <= vote;
                    end
                    if (cell_end) begin
                        if (bitn == {1'b1, wls_l}) begin
                            state <= pen_l ? R_PAR : R_STOP;
                        end else begin
                            bitn <= bitn + 3'd1;
                        end
                    end
                end
                R_PAR: begin
                    os <= os + 4'd1;
                    if (os == 4'd6) begin
                        smp1 <= rx_in;
                    end
                    if (os == 4'd7) begin
                        smp2 <= rx_in;
                    end
                    if (decide) begin
                        par_rx <= vote;
                    end
                    if (cell_end) begin
                        state <= R_STOP;
                    end
                end
                R_STOP: begin
                    os <= os + 4'd1;
                    if (os == 4'd6) begin
                        smp1 <= rx_in;
                    end
                    if (os == 4'd7) begin
                        smp2 <= rx_in;
                    end
                    if (decide) begin
                        state <= vote ? R_IDLE : R_WAIT;
                    end
                end
                default: begin
                    state <= R_IDLE;
                end
            endcase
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
    input  wire        rxd_i,
    output wire        txd_o,
    output wire        IRQ
);

    // ---------------------------------------------------------------
    // Register word indexes (PADDR[11:2])
    // ---------------------------------------------------------------
    localparam [9:0] A_DATA = 10'd0;   // 0x00  RBR (read) / THR (write)
    localparam [9:0] A_IER  = 10'd1;   // 0x04
    localparam [9:0] A_IIR  = 10'd2;   // 0x08  IIR (read) / FCR (write)
    localparam [9:0] A_LCR  = 10'd3;   // 0x0C
    localparam [9:0] A_MCR  = 10'd4;   // 0x10
    localparam [9:0] A_LSR  = 10'd5;   // 0x14
    localparam [9:0] A_FLR  = 10'd6;   // 0x18
    localparam [9:0] A_SCR  = 10'd7;   // 0x1C
    localparam [9:0] A_DIV  = 10'd8;   // 0x20
    localparam [9:0] A_ISR  = 10'd9;   // 0x24

    // Interrupt identification codes
    localparam [3:0] ID_NONE = 4'b0001;
    localparam [3:0] ID_LS   = 4'b0110;
    localparam [3:0] ID_RDA  = 4'b0100;
    localparam [3:0] ID_CTO  = 4'b1100;
    localparam [3:0] ID_THRE = 4'b0010;

    // ---------------------------------------------------------------
    // APB decode
    // ---------------------------------------------------------------
    wire [9:0] widx   = PADDR[11:2];
    wire       apb_wr = PSEL & PENABLE & PWRITE;
    wire       apb_rd = PSEL & PENABLE & ~PWRITE;

    wire wr_thr = apb_wr & (widx == A_DATA);
    wire wr_ier = apb_wr & (widx == A_IER);
    wire wr_fcr = apb_wr & (widx == A_IIR);
    wire wr_lcr = apb_wr & (widx == A_LCR);
    wire wr_mcr = apb_wr & (widx == A_MCR);
    wire wr_scr = apb_wr & (widx == A_SCR);
    wire wr_div = apb_wr & (widx == A_DIV);

    wire rd_rbr = apb_rd & (widx == A_DATA);
    wire rd_iir = apb_rd & (widx == A_IIR);
    wire rd_lsr = apb_rd & (widx == A_LSR);

    assign PREADY = 1'b1;

    // ---------------------------------------------------------------
    // Configuration registers
    // ---------------------------------------------------------------
    reg [2:0]  ier;        // [0] ERBFI  [1] ETBEI  [2] ELSI
    reg [6:0]  lcr;        // [1:0] WLS [2] STB [3] PEN [4] EPS [5] SP [6] BRK
    reg [3:0]  mcr;        // [0] LOOP [1] GFEN [3:2] RTOC
    reg [7:0]  scr;
    reg [15:0] div;
    reg        fifo_en;    // FCR[0]
    reg [1:0]  rx_trig;    // FCR[7:6]

    wire [1:0] lcr_wls = lcr[1:0];
    wire       lcr_stb = lcr[2];
    wire       lcr_pen = lcr[3];
    wire       lcr_eps = lcr[4];
    wire       lcr_sp  = lcr[5];
    wire       lcr_brk = lcr[6];

    wire       mcr_loop = mcr[0];
    wire       mcr_gfen = mcr[1];
    wire [1:0] mcr_rtoc = mcr[3:2];

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            ier <= 3'b000;
            lcr <= 7'h03;
            mcr <= 4'hC;
            scr <= 8'h00;
            div <= 16'h0000;
        end else begin
            if (wr_ier) begin
                ier <= PWDATA[2:0];
            end
            if (wr_lcr) begin
                lcr <= PWDATA[6:0];
            end
            if (wr_mcr) begin
                mcr <= PWDATA[3:0];
            end
            if (wr_scr) begin
                scr <= PWDATA[7:0];
            end
            if (wr_div) begin
                div <= PWDATA[15:0];
            end
        end
    end

    // FIFO control. The trigger level and the two clear bits are honoured
    // only when the written FIFO enable bit is 1. Any change of the FIFO
    // enable bit clears both FIFOs.
    wire fcr_mode_chg = wr_fcr & (PWDATA[0] != fifo_en);
    wire rx_clr       = fcr_mode_chg | (wr_fcr & PWDATA[0] & PWDATA[1]);
    wire tx_clr       = fcr_mode_chg | (wr_fcr & PWDATA[0] & PWDATA[2]);

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            fifo_en <= 1'b0;
            rx_trig <= 2'b00;
        end else if (wr_fcr) begin
            fifo_en <= PWDATA[0];
            if (PWDATA[0]) begin
                rx_trig <= PWDATA[7:6];
            end
        end
    end

    // ---------------------------------------------------------------
    // Baud generator
    // ---------------------------------------------------------------
    wire tick;

    gen_uart_baud u_baud (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .div_we    (wr_div),
        .div_wdata (PWDATA[15:0]),
        .div       (div),
        .tick      (tick)
    );

    // ---------------------------------------------------------------
    // Transmit FIFO and transmitter
    // ---------------------------------------------------------------
    wire [7:0] tx_head;
    wire [7:0] tx_second_unused;
    wire [4:0] tx_level;
    wire       tx_empty;
    wire       tx_full;
    wire       tx_push_ok_unused;
    wire       tx_push_ovw_unused;
    wire       tx_push_drop_unused;
    wire       tx_pop_ok_unused;
    wire       tx_going_empty;
    wire       tx_pop;
    wire       tx_ser;
    wire       tx_idle;

    gen_uart_fifo #(
        .WIDTH (8)
    ) u_tx_fifo (
        .clk         (PCLK),
        .rst_n       (PRESETn),
        .clr         (tx_clr),
        .single      (~fifo_en),
        .push        (wr_thr),
        .wdata       (PWDATA[7:0]),
        .pop         (tx_pop),
        .head        (tx_head),
        .second      (tx_second_unused),
        .level       (tx_level),
        .empty       (tx_empty),
        .full        (tx_full),
        .push_ok     (tx_push_ok_unused),
        .push_ovw    (tx_push_ovw_unused),
        .push_drop   (tx_push_drop_unused),
        .pop_ok      (tx_pop_ok_unused),
        .going_empty (tx_going_empty)
    );

    gen_uart_tx u_tx (
        .clk        (PCLK),
        .rst_n      (PRESETn),
        .tick       (tick),
        .fifo_empty (tx_empty),
        .fifo_data  (tx_head),
        .wls        (lcr_wls),
        .stb        (lcr_stb),
        .pen        (lcr_pen),
        .eps        (lcr_eps),
        .sp         (lcr_sp),
        .fifo_pop   (tx_pop),
        .ser        (tx_ser),
        .idle       (tx_idle)
    );

    // Break forces the line low; loopback parks the pin high.
    wire tx_line = tx_ser & ~lcr_brk;

    assign txd_o = tx_line | mcr_loop;

    // ---------------------------------------------------------------
    // Receive input path and receiver
    // ---------------------------------------------------------------
    wire rx_sync;
    wire rx_filt;

    gen_uart_rxin u_rxin (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .rxd   (rxd_i),
        .sync  (rx_sync),
        .filt  (rx_filt)
    );

    wire rx_in = mcr_loop ? tx_line : (mcr_gfen ? rx_filt : rx_sync);

    wire       rx_done;
    wire [7:0] rx_data;
    wire       rx_pe;
    wire       rx_fe;
    wire       rx_bi;

    gen_uart_rx u_rx (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .tick  (tick),
        .rx_in (rx_in),
        .wls   (lcr_wls),
        .pen   (lcr_pen),
        .eps   (lcr_eps),
        .sp    (lcr_sp),
        .done  (rx_done),
        .data  (rx_data),
        .pe    (rx_pe),
        .fe    (rx_fe),
        .bi    (rx_bi)
    );

    // ---------------------------------------------------------------
    // Receive FIFO. Each entry is {BI, FE, PE, data[7:0]}.
    // ---------------------------------------------------------------
    wire [2:0]  rx_flags = {rx_bi, rx_fe, rx_pe};
    wire [10:0] rx_head;
    wire [10:0] rx_second;
    wire [4:0]  rx_level;
    wire        rx_empty;
    wire        rx_full;
    wire        rx_push_ok;
    wire        rx_push_ovw;
    wire        rx_push_drop;
    wire        rx_pop_ok;
    wire        rx_going_empty_unused;

    gen_uart_fifo #(
        .WIDTH (11)
    ) u_rx_fifo (
        .clk         (PCLK),
        .rst_n       (PRESETn),
        .clr         (rx_clr),
        .single      (~fifo_en),
        .push        (rx_done),
        .wdata       ({rx_flags, rx_data}),
        .pop         (rd_rbr),
        .head        (rx_head),
        .second      (rx_second),
        .level       (rx_level),
        .empty       (rx_empty),
        .full        (rx_full),
        .push_ok     (rx_push_ok),
        .push_ovw    (rx_push_ovw),
        .push_drop   (rx_push_drop),
        .pop_ok      (rx_pop_ok),
        .going_empty (rx_going_empty_unused)
    );

    // ---------------------------------------------------------------
    // Line status.
    // OE is set when a completed character finds no room.
    // PE, FE and BI are set when a character carrying that flag becomes
    // the oldest entry of the receive FIFO. All four clear on an LSR read;
    // a set event on the same edge wins.
    // ---------------------------------------------------------------
    reg lsr_oe;
    reg lsr_pe;
    reg lsr_fe;
    reg lsr_bi;

    wire head_by_push = rx_push_ok & (rx_empty | (rx_pop_ok & (rx_level == 5'd1)));
    wire head_by_ovw  = rx_push_ovw;
    wire head_by_pop  = rx_pop_ok & (rx_level > 5'd1);

    reg [2:0] head_flags;
    always @(*) begin
        if (head_by_push | head_by_ovw) begin
            head_flags = rx_flags;
        end else if (head_by_pop) begin
            head_flags = rx_second[10:8];
        end else begin
            head_flags = 3'b000;
        end
    end

    wire set_oe = rx_push_ovw | rx_push_drop;
    wire set_pe = head_flags[0];
    wire set_fe = head_flags[1];
    wire set_bi = head_flags[2];

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            lsr_oe <= 1'b0;
            lsr_pe <= 1'b0;
            lsr_fe <= 1'b0;
            lsr_bi <= 1'b0;
        end else if (rd_lsr) begin
            lsr_oe <= set_oe;
            lsr_pe <= set_pe;
            lsr_fe <= set_fe;
            lsr_bi <= set_bi;
        end else begin
            lsr_oe <= lsr_oe | set_oe;
            lsr_pe <= lsr_pe | set_pe;
            lsr_fe <= lsr_fe | set_fe;
            lsr_bi <= lsr_bi | set_bi;
        end
    end

    // Number of receive FIFO entries that carry an error flag (FIFO mode).
    reg [4:0] err_cnt;

    wire err_inc = fifo_en & rx_push_ok & (rx_flags != 3'b000);
    wire err_dec = fifo_en & rx_pop_ok & (rx_head[10:8] != 3'b000);

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            err_cnt <= 5'd0;
        end else if (rx_clr) begin
            err_cnt <= 5'd0;
        end else if (err_inc & ~err_dec) begin
            err_cnt <= err_cnt + 5'd1;
        end else if (err_dec & ~err_inc) begin
            err_cnt <= err_cnt - 5'd1;
        end
    end

    wire lsr_dr   = ~rx_empty;
    wire lsr_thre = tx_empty;
    wire lsr_temt = tx_empty & tx_idle;
    wire lsr_rxfe = (err_cnt != 5'd0);

    wire [7:0] lsr = {lsr_rxfe, lsr_temt, lsr_thre, lsr_bi, lsr_fe, lsr_pe, lsr_oe, lsr_dr};

    // ---------------------------------------------------------------
    // Receiver timeout.
    // Counts baud ticks while the receive FIFO holds data and nothing is
    // stored or read. The limit is RTOC + 1 character times of 16 ticks per
    // bit, taken from the current LCR and MCR.
    // ---------------------------------------------------------------
    reg [9:0] rto_cnt;
    reg       rto_flag;

    wire [3:0] frame_bits = 4'd7 + {2'b00, lcr_wls} + {3'b000, lcr_pen} + {3'b000, lcr_stb};
    wire [2:0] rto_chars  = {1'b0, mcr_rtoc} + 3'd1;
    wire [5:0] rto_bits   = {2'b00, frame_bits} * {3'b000, rto_chars};
    wire [9:0] rto_limit  = {rto_bits, 4'b0000};

    wire rto_restart = rx_clr | rx_empty | rx_push_ok | rx_pop_ok | ~fifo_en;
    wire rto_reached = (rto_cnt >= rto_limit);

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            rto_cnt <= 10'd0;
        end else if (rto_restart) begin
            rto_cnt <= 10'd0;
        end else if (tick & ~rto_reached) begin
            rto_cnt <= rto_cnt + 10'd1;
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            rto_flag <= 1'b0;
        end else if (rx_clr | rx_pop_ok) begin
            rto_flag <= 1'b0;
        end else if (rto_reached) begin
            rto_flag <= 1'b1;
        end
    end

    // ---------------------------------------------------------------
    // Interrupts
    // ---------------------------------------------------------------
    reg [4:0] trig_level;
    always @(*) begin
        case (rx_trig)
            2'b00:   trig_level = 5'd1;
            2'b01:   trig_level = 5'd4;
            2'b10:   trig_level = 5'd8;
            default: trig_level = 5'd14;
        endcase
    end

    wire rda_cond = fifo_en ? (rx_level >= trig_level) : ~rx_empty;

    // Transmitter-empty interrupt request.
    reg thre_ip;

    wire ls_cond  = lsr_oe | lsr_pe | lsr_fe | lsr_bi;

    wire int_ls   = ier[2] & ls_cond;
    wire int_rda  = ier[0] & rda_cond;
    wire int_cto  = ier[0] & rto_flag;
    wire int_thre = ier[1] & thre_ip;

    reg [3:0] iir_id;
    always @(*) begin
        if (int_ls) begin
            iir_id = ID_LS;
        end else if (int_rda) begin
            iir_id = ID_RDA;
        end else if (int_cto) begin
            iir_id = ID_CTO;
        end else if (int_thre) begin
            iir_id = ID_THRE;
        end else begin
            iir_id = ID_NONE;
        end
    end

    wire thre_set = tx_going_empty | (wr_ier & PWDATA[1] & ~ier[1] & tx_empty);
    wire thre_clr = wr_thr | (rd_iir & (iir_id == ID_THRE));

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            thre_ip <= 1'b0;
        end else if (thre_set) begin
            thre_ip <= 1'b1;
        end else if (thre_clr) begin
            thre_ip <= 1'b0;
        end
    end

    reg irq_q;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            irq_q <= 1'b0;
        end else begin
            irq_q <= int_ls | int_rda | int_cto | int_thre;
        end
    end

    assign IRQ = irq_q;

    // ---------------------------------------------------------------
    // Read data
    // ---------------------------------------------------------------
    reg [31:0] rdata;

    always @(*) begin
        rdata = 32'd0;
        if (PSEL & ~PWRITE) begin
            case (widx)
                A_DATA:  rdata = {21'd0, rx_head};
                A_IER:   rdata = {29'd0, ier};
                A_IIR:   rdata = {24'd0, fifo_en, fifo_en, 2'b00, iir_id};
                A_LCR:   rdata = {25'd0, lcr};
                A_MCR:   rdata = {28'd0, mcr};
                A_LSR:   rdata = {24'd0, lsr};
                A_FLR:   rdata = {16'd0, tx_full, 2'b00, tx_level, rx_full, 2'b00, rx_level};
                A_SCR:   rdata = {24'd0, scr};
                A_DIV:   rdata = {16'd0, div};
                A_ISR:   rdata = {28'd0, thre_ip, rto_flag, rda_cond, ls_cond};
                default: rdata = 32'd0;
            endcase
        end
    end

    assign PRDATA = rdata;

    // Signals that are intentionally not used.
    wire unused_ok = &{1'b0,
                       PADDR[31:12], PADDR[1:0], PWDATA[31:16],
                       tx_second_unused, tx_push_ok_unused, tx_push_ovw_unused,
                       tx_push_drop_unused, tx_pop_ok_unused,
                       rx_going_empty_unused, rx_second[7:0],
                       1'b0};

endmodule
