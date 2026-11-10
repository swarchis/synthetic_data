// gen_smoke.v
//
// gen_uart: 16550-style UART with an APB3 slave interface.
//
//   gen_uart        top: APB register file, line status, interrupt identification
//   gen_uart_baud   16-bit baud divisor, one 16x tick every DIV clocks
//   gen_uart_rxfilt receive pin synchronizer and glitch filter
//   gen_uart_rx     receiver: start detection, majority vote, framing
//   gen_uart_tx     transmitter
//   gen_uart_fifo   16-entry FIFO with a one-entry (character) mode
//
// Verilog-2005, single clock PCLK, asynchronous active-low reset PRESETn.

// ---------------------------------------------------------------------------
// Baud generator
// ---------------------------------------------------------------------------
module gen_uart_baud (
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire [15:0] divisor,
    output wire        tick
);

    reg [15:0] cnt;

    // A tick is any cycle where the down-counter sits at zero, unless the
    // divisor is zero (generator stopped).
    assign tick = (cnt == 16'd0) && (divisor != 16'd0);

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            cnt <= 16'd0;
        end else if (cnt == 16'd0) begin
            // reload: a new divisor only takes effect here
            if (divisor == 16'd0)
                cnt <= 16'd0;
            else
                cnt <= divisor - 16'd1;
        end else begin
            cnt <= cnt - 16'd1;
        end
    end

endmodule

// ---------------------------------------------------------------------------
// Receive input conditioning: 2-flop synchronizer and glitch filter
// ---------------------------------------------------------------------------
module gen_uart_rxfilt (
    input  wire       PCLK,
    input  wire       PRESETn,
    input  wire       pin,
    input  wire [3:0] gflen,
    output wire       rin
);

    reg       sync1;
    reg       sync2;
    reg       gout;
    reg [3:0] gcnt;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            sync1 <= 1'b1;
            sync2 <= 1'b1;
        end else begin
            sync1 <= pin;
            sync2 <= sync1;
        end
    end

    // The filter output only follows the synchronized input once it has
    // disagreed with the output for gflen consecutive clock edges.
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            gout <= 1'b1;
            gcnt <= 4'd0;
        end else if (gflen == 4'd0) begin
            gout <= sync2;
            gcnt <= 4'd0;
        end else if (sync2 == gout) begin
            gcnt <= 4'd0;
        end else if (gcnt >= gflen - 4'd1) begin
            gout <= sync2;
            gcnt <= 4'd0;
        end else begin
            gcnt <= gcnt + 4'd1;
        end
    end

    assign rin = (gflen == 4'd0) ? sync2 : gout;

endmodule

// ---------------------------------------------------------------------------
// FIFO: 16 entries, or a single entry when one = 1
// ---------------------------------------------------------------------------
module gen_uart_fifo #(
    parameter W = 8
) (
    input  wire          PCLK,
    input  wire          PRESETn,
    input  wire          clr,
    input  wire          one,
    input  wire          push_req,
    input  wire          pop_req,
    input  wire          ovw_en,
    input  wire [W-1:0]  din,
    output wire [W-1:0]  head,
    output wire [W-1:0]  nxt,
    output reg  [4:0]    level,
    output wire          do_pop,
    output wire          do_push,
    output wire          overflow,
    output wire          do_ovw,
    output wire [15:0]   valid,
    output wire [16*W-1:0] mem_flat
);

    reg [16*W-1:0] mem;
    reg [3:0]      rp;
    reg [3:0]      wp;

    wire       full   = one ? (level != 5'd0) : (level == 5'd16);
    wire [3:0] rp_nxt = rp + 4'd1;

    assign do_pop   = pop_req & (level != 5'd0);
    assign do_push  = push_req & (~full | do_pop);
    assign overflow = push_req & full & ~do_pop;
    assign do_ovw   = overflow & ovw_en;

    assign head     = mem[rp*W +: W];
    assign nxt      = mem[rp_nxt*W +: W];
    assign mem_flat = mem;

    genvar gi;
    generate
        for (gi = 0; gi < 16; gi = gi + 1) begin : g_valid
            localparam [3:0] IDX = gi;
            wire [3:0] off = IDX - rp;
            assign valid[gi] = ({1'b0, off} < level);
        end
    endgenerate

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            mem   <= {(16*W){1'b0}};
            rp    <= 4'd0;
            wp    <= 4'd0;
            level <= 5'd0;
        end else if (clr) begin
            rp    <= 4'd0;
            wp    <= 4'd0;
            level <= 5'd0;
        end else begin
            if (do_push) begin
                mem[wp*W +: W] <= din;
                wp <= wp + 4'd1;
            end
            if (do_ovw)
                mem[rp*W +: W] <= din;
            if (do_pop)
                rp <= rp_nxt;
            if (do_push && !do_pop)
                level <= level + 5'd1;
            else if (do_pop && !do_push)
                level <= level - 5'd1;
        end
    end

endmodule

// ---------------------------------------------------------------------------
// Receiver
// ---------------------------------------------------------------------------
module gen_uart_rx (
    input  wire        PCLK,
    input  wire        PRESETn,
    input  wire        tick,
    input  wire        rin,
    input  wire [1:0]  wls,
    input  wire        pen,
    input  wire        eps,
    input  wire        stick,
    output wire        done,
    output wire [10:0] word
);

    localparam R_IDLE  = 3'd0;
    localparam R_START = 3'd1;
    localparam R_DATA  = 3'd2;
    localparam R_PAR   = 3'd3;
    localparam R_STOP  = 3'd4;
    localparam R_WAIT  = 3'd5;

    reg [2:0] st;
    reg [3:0] cnt;
    reg [2:0] bitn;
    reg [7:0] sh;
    reg       s7;
    reg       s8;
    reg       ps;
    reg [1:0] f_wls;
    reg       f_pen;
    reg       f_eps;
    reg       f_stick;

    // two-of-three vote over the samples taken at ticks 7, 8 and 9
    wire maj = (s7 & s8) | (s7 & rin) | (s8 & rin);

    wire par_exp = f_stick ? ~f_eps : (f_eps ? ^sh : ~^sh);
    wire c_pe    = f_pen & (ps != par_exp);
    wire c_fe    = ~maj;
    wire c_bi    = (sh == 8'd0) & ~(f_pen & ps) & ~maj;

    assign done = tick && (st == R_STOP) && (cnt == 4'd9);
    assign word = {c_bi, c_fe, c_pe, sh};

    // index of the last data bit: word length 5 to 8 -> 4 to 7
    wire [2:0] last_bit = {1'b1, f_wls};

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            st      <= R_IDLE;
            cnt     <= 4'd0;
            bitn    <= 3'd0;
            sh      <= 8'd0;
            s7      <= 1'b1;
            s8      <= 1'b1;
            ps      <= 1'b0;
            f_wls   <= 2'd0;
            f_pen   <= 1'b0;
            f_eps   <= 1'b0;
            f_stick <= 1'b0;
        end else if (tick) begin
            case (st)
                R_IDLE: begin
                    if (!rin) begin
                        // this tick is tick 0 of the start bit
                        st      <= R_START;
                        cnt     <= 4'd1;
                        bitn    <= 3'd0;
                        sh      <= 8'd0;
                        ps      <= 1'b0;
                        f_wls   <= wls;
                        f_pen   <= pen;
                        f_eps   <= eps;
                        f_stick <= stick;
                    end
                end
                R_WAIT: begin
                    // after a break, wait for the line to return to mark
                    if (rin)
                        st <= R_IDLE;
                end
                default: begin
                    cnt <= cnt + 4'd1;
                    if (cnt == 4'd7)
                        s7 <= rin;
                    if (cnt == 4'd8)
                        s8 <= rin;
                    if (cnt == 4'd9) begin
                        case (st)
                            R_START: if (maj) st <= R_IDLE;
                            R_DATA:  sh[bitn] <= maj;
                            R_PAR:   ps <= maj;
                            R_STOP:  st <= c_bi ? R_WAIT : R_IDLE;
                            default: st <= R_IDLE;
                        endcase
                    end
                    if (cnt == 4'd15) begin
                        case (st)
                            R_START: begin
                                st   <= R_DATA;
                                bitn <= 3'd0;
                            end
                            R_DATA: begin
                                if (bitn == last_bit)
                                    st <= f_pen ? R_PAR : R_STOP;
                                else
                                    bitn <= bitn + 3'd1;
                            end
                            R_PAR: st <= R_STOP;
                            default: st <= st;
                        endcase
                    end
                end
            endcase
        end
    end

endmodule

// ---------------------------------------------------------------------------
// Transmitter
// ---------------------------------------------------------------------------
module gen_uart_tx (
    input  wire       PCLK,
    input  wire       PRESETn,
    input  wire       tick,
    input  wire       avail,
    input  wire [7:0] din,
    input  wire [1:0] wls,
    input  wire       pen,
    input  wire       eps,
    input  wire       stick,
    input  wire       stb,
    output wire       pop,
    output reg        txbit,
    output wire       idle
);

    localparam T_IDLE  = 3'd0;
    localparam T_START = 3'd1;
    localparam T_DATA  = 3'd2;
    localparam T_PAR   = 3'd3;
    localparam T_STOP  = 3'd4;

    reg [2:0] st;
    reg [3:0] cnt;
    reg [2:0] bitn;
    reg [7:0] sh;
    reg       pbit;
    reg [1:0] f_wls;
    reg       f_pen;
    reg       f_stb;
    reg       second;

    wire [7:0] mask   = 8'hFF >> (2'd3 - wls);
    wire [7:0] dm     = din & mask;
    wire       par_in = stick ? ~eps : (eps ? ^dm : ~^dm);

    wire [2:0] last_bit  = {1'b1, f_wls};
    wire       last_stop = (st == T_STOP) && (cnt == 4'd15) && (!f_stb || second);

    assign pop  = tick && avail && ((st == T_IDLE) || last_stop);
    assign idle = (st == T_IDLE);

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            st     <= T_IDLE;
            cnt    <= 4'd0;
            bitn   <= 3'd0;
            sh     <= 8'd0;
            pbit   <= 1'b0;
            f_wls  <= 2'd0;
            f_pen  <= 1'b0;
            f_stb  <= 1'b0;
            second <= 1'b0;
            txbit  <= 1'b1;
        end else if (tick) begin
            if (pop) begin
                // take the head of the TX FIFO and send its start bit
                st     <= T_START;
                cnt    <= 4'd0;
                bitn   <= 3'd0;
                sh     <= dm;
                pbit   <= par_in;
                f_wls  <= wls;
                f_pen  <= pen;
                f_stb  <= stb;
                second <= 1'b0;
                txbit  <= 1'b0;
            end else if (st != T_IDLE) begin
                if (cnt != 4'd15) begin
                    cnt <= cnt + 4'd1;
                end else begin
                    cnt <= 4'd0;
                    case (st)
                        T_START: begin
                            st    <= T_DATA;
                            bitn  <= 3'd0;
                            txbit <= sh[0];
                        end
                        T_DATA: begin
                            if (bitn == last_bit) begin
                                if (f_pen) begin
                                    st    <= T_PAR;
                                    txbit <= pbit;
                                end else begin
                                    st     <= T_STOP;
                                    second <= 1'b0;
                                    txbit  <= 1'b1;
                                end
                            end else begin
                                bitn  <= bitn + 3'd1;
                                txbit <= sh[bitn + 3'd1];
                            end
                        end
                        T_PAR: begin
                            st     <= T_STOP;
                            second <= 1'b0;
                            txbit  <= 1'b1;
                        end
                        default: begin
                            if (f_stb && !second) begin
                                second <= 1'b1;
                            end else begin
                                st    <= T_IDLE;
                                txbit <= 1'b1;
                            end
                        end
                    endcase
                end
            end
        end
    end

endmodule

// ---------------------------------------------------------------------------
// Top: APB slave, registers, line status, interrupts
// ---------------------------------------------------------------------------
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

    // register word offsets (PADDR[7:2])
    localparam A_RBR = 6'h00;   // RBR / THR / DLL
    localparam A_IER = 6'h01;   // IER / DLH
    localparam A_IIR = 6'h02;   // IIR / FCR
    localparam A_LCR = 6'h03;
    localparam A_MCR = 6'h04;
    localparam A_LSR = 6'h05;
    localparam A_SCR = 6'h07;
    localparam A_GFR = 6'h08;
    localparam A_RFL = 6'h09;
    localparam A_TFL = 6'h0A;

    localparam ID_RLS  = 4'h6;
    localparam ID_RDA  = 4'h4;
    localparam ID_CTI  = 4'hC;
    localparam ID_THRE = 4'h2;
    localparam ID_NONE = 4'h1;

    assign PREADY = 1'b1;

    // address and data bits that are not decoded
    wire unused_apb = &{1'b0, PADDR[31:8], PADDR[1:0], PWDATA[31:8]};

    // ---------------- registers ----------------
    reg [7:0] dll;
    reg [7:0] dlh;
    reg [2:0] ier;
    reg [7:0] lcr;
    reg       loop_en;
    reg [7:0] scr;
    reg [3:0] gfl;
    reg       fifoen;
    reg [1:0] rxtrig;
    reg       thre_flag;
    reg       oe_l;
    reg       pe_l;
    reg       fe_l;
    reg       bi_l;
    reg       to_flag;
    reg [9:0] tocnt;

    // ---------------- APB decode ----------------
    wire [5:0] a     = PADDR[7:2];
    wire       wr    = PSEL & PENABLE & PWRITE;
    wire       rd    = PSEL & PENABLE & ~PWRITE;
    wire       dlab  = lcr[7];

    wire thr_wr = wr & (a == A_RBR) & ~dlab;
    wire dll_wr = wr & (a == A_RBR) &  dlab;
    wire ier_wr = wr & (a == A_IER) & ~dlab;
    wire dlh_wr = wr & (a == A_IER) &  dlab;
    wire fcr_wr = wr & (a == A_IIR);
    wire lcr_wr = wr & (a == A_LCR);
    wire mcr_wr = wr & (a == A_MCR);
    wire scr_wr = wr & (a == A_SCR);
    wire gfr_wr = wr & (a == A_GFR);

    wire rbr_rd = rd & (a == A_RBR) & ~dlab;
    wire iir_rd = rd & (a == A_IIR);
    wire lsr_rd = rd & (a == A_LSR);

    // FCR: bit 0 must be set for bits 7:1 to take effect
    wire fifo_toggle = fcr_wr & (PWDATA[0] != fifoen);
    wire rx_clr      = fifo_toggle | (fcr_wr & PWDATA[0] & PWDATA[1]);
    wire tx_clr      = fifo_toggle | (fcr_wr & PWDATA[0] & PWDATA[2]);

    // ---------------- baud generator ----------------
    wire tick;

    gen_uart_baud u_baud (
        .PCLK    (PCLK),
        .PRESETn (PRESETn),
        .divisor ({dlh, dll}),
        .tick    (tick)
    );

    // ---------------- transmitter and TX FIFO ----------------
    wire [7:0]   tx_head;
    wire [7:0]   tx_nxt_unused;
    wire [4:0]   tx_level;
    wire         tx_do_pop;
    wire         tx_do_push;
    wire         tx_overflow_unused;
    wire         tx_ovw_unused;
    wire [15:0]  tx_valid_unused;
    wire [127:0] tx_mem_unused;
    wire         tx_pop;
    wire         tx_bit;
    wire         tx_idle;

    gen_uart_fifo #(.W(8)) u_txf (
        .PCLK     (PCLK),
        .PRESETn  (PRESETn),
        .clr      (tx_clr),
        .one      (~fifoen),
        .push_req (thr_wr),
        .pop_req  (tx_pop),
        .ovw_en   (1'b0),
        .din      (PWDATA[7:0]),
        .head     (tx_head),
        .nxt      (tx_nxt_unused),
        .level    (tx_level),
        .do_pop   (tx_do_pop),
        .do_push  (tx_do_push),
        .overflow (tx_overflow_unused),
        .do_ovw   (tx_ovw_unused),
        .valid    (tx_valid_unused),
        .mem_flat (tx_mem_unused)
    );

    gen_uart_tx u_tx (
        .PCLK    (PCLK),
        .PRESETn (PRESETn),
        .tick    (tick),
        .avail   (tx_level != 5'd0),
        .din     (tx_head),
        .wls     (lcr[1:0]),
        .pen     (lcr[3]),
        .eps     (lcr[4]),
        .stick   (lcr[5]),
        .stb     (lcr[2]),
        .pop     (tx_pop),
        .txbit   (tx_bit),
        .idle    (tx_idle)
    );

    // serial line as driven by the transmitter, after the break control
    wire line_tx = tx_bit & ~lcr[6];

    assign txd_o = loop_en | line_tx;

    // ---------------- receiver and RX FIFO ----------------
    wire         rin;
    wire         rx_done;
    wire [10:0]  rx_word;
    wire [10:0]  rx_head;
    wire [10:0]  rx_nxt;
    wire [4:0]   rx_level;
    wire         rx_do_pop;
    wire         rx_do_push;
    wire         rx_overflow;
    wire         rx_do_ovw;
    wire [15:0]  rx_valid;
    wire [175:0] rx_mem;

    gen_uart_rxfilt u_filt (
        .PCLK    (PCLK),
        .PRESETn (PRESETn),
        .pin     (loop_en ? line_tx : rxd_i),
        .gflen   (gfl),
        .rin     (rin)
    );

    gen_uart_rx u_rx (
        .PCLK    (PCLK),
        .PRESETn (PRESETn),
        .tick    (tick),
        .rin     (rin),
        .wls     (lcr[1:0]),
        .pen     (lcr[3]),
        .eps     (lcr[4]),
        .stick   (lcr[5]),
        .done    (rx_done),
        .word    (rx_word)
    );

    gen_uart_fifo #(.W(11)) u_rxf (
        .PCLK     (PCLK),
        .PRESETn  (PRESETn),
        .clr      (rx_clr),
        .one      (~fifoen),
        .push_req (rx_done),
        .pop_req  (rbr_rd),
        .ovw_en   (~fifoen),
        .din      (rx_word),
        .head     (rx_head),
        .nxt      (rx_nxt),
        .level    (rx_level),
        .do_pop   (rx_do_pop),
        .do_push  (rx_do_push),
        .overflow (rx_overflow),
        .do_ovw   (rx_do_ovw),
        .valid    (rx_valid),
        .mem_flat (rx_mem)
    );

    // any character currently held in the RX FIFO with an error flag
    reg rx_err_any;
    integer k;
    always @* begin
        rx_err_any = 1'b0;
        for (k = 0; k < 16; k = k + 1)
            if (rx_valid[k] && (rx_mem[k*11+8] || rx_mem[k*11+9] || rx_mem[k*11+10]))
                rx_err_any = 1'b1;
    end

    // flags of the entry that becomes the head of the RX FIFO at this edge
    reg [2:0] head_set;
    always @* begin
        head_set = 3'b000;
        if (!rx_clr) begin
            if (rx_do_ovw)
                head_set = rx_word[10:8];
            else if (rx_do_push && ((rx_level == 5'd0) || (rx_do_pop && (rx_level == 5'd1))))
                head_set = rx_word[10:8];
            else if (rx_do_pop && (rx_level >= 5'd2))
                head_set = rx_nxt[10:8];
        end
    end

    wire oe_set = rx_overflow & ~rx_clr;

    wire unused_rx = &{1'b0, rx_nxt[7:0], rx_mem};

    // ---------------- receiver timeout ----------------
    wire [3:0] char_bits = 4'd7 + {2'b00, lcr[1:0]} + {3'b000, lcr[3]} + {3'b000, lcr[2]};
    wire [9:0] to_limit  = {char_bits, 6'b000000};
    wire       to_rst    = ~fifoen | (rx_level == 5'd0) | rx_do_push | rx_do_pop | rx_clr;
    wire       to_fire   = ~to_rst & tick & ~to_flag & (tocnt >= to_limit - 10'd1);

    // ---------------- interrupt identification ----------------
    reg  [4:0] trig_level;
    always @* begin
        case (rxtrig)
            2'b00:   trig_level = 5'd1;
            2'b01:   trig_level = 5'd4;
            2'b10:   trig_level = 5'd8;
            default: trig_level = 5'd14;
        endcase
    end

    wire rls_p  = ier[2] & (oe_l | pe_l | fe_l | bi_l);
    wire rda_p  = ier[0] & (fifoen ? (rx_level >= trig_level) : (rx_level != 5'd0));
    wire cti_p  = ier[0] & to_flag;
    wire thre_p = ier[1] & thre_flag;

    reg [3:0] iir_id;
    always @* begin
        if (rls_p)
            iir_id = ID_RLS;
        else if (rda_p)
            iir_id = ID_RDA;
        else if (cti_p)
            iir_id = ID_CTI;
        else if (thre_p)
            iir_id = ID_THRE;
        else
            iir_id = ID_NONE;
    end

    wire [7:0] iir = {fifoen, fifoen, 2'b00, iir_id};

    wire thre_set = ((tx_level != 5'd0) &&
                     (tx_clr || (tx_do_pop && !tx_do_push && (tx_level == 5'd1)))) ||
                    (ier_wr && PWDATA[1] && !ier[1] && (tx_level == 5'd0));
    wire thre_clr = thr_wr || (iir_rd && (iir_id == ID_THRE));

    // ---------------- line status ----------------
    wire thre_st = (tx_level == 5'd0);
    wire temt_st = (tx_level == 5'd0) && tx_idle;
    wire [7:0] lsr = {rx_err_any, temt_st, thre_st, bi_l, fe_l, pe_l, oe_l, (rx_level != 5'd0)};

    // ---------------- register writes ----------------
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            dll     <= 8'h00;
            dlh     <= 8'h00;
            ier     <= 3'b000;
            lcr     <= 8'h00;
            loop_en <= 1'b0;
            scr     <= 8'h00;
            gfl     <= 4'h0;
            fifoen  <= 1'b0;
            rxtrig  <= 2'b00;
        end else begin
            if (dll_wr) dll <= PWDATA[7:0];
            if (dlh_wr) dlh <= PWDATA[7:0];
            if (ier_wr) ier <= PWDATA[2:0];
            if (lcr_wr) lcr <= PWDATA[7:0];
            if (mcr_wr) loop_en <= PWDATA[4];
            if (scr_wr) scr <= PWDATA[7:0];
            if (gfr_wr) gfl <= PWDATA[3:0];
            if (fcr_wr) begin
                fifoen <= PWDATA[0];
                if (PWDATA[0])
                    rxtrig <= PWDATA[7:6];
            end
        end
    end

    // ---------------- status flags ----------------
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            thre_flag <= 1'b0;
            oe_l      <= 1'b0;
            pe_l      <= 1'b0;
            fe_l      <= 1'b0;
            bi_l      <= 1'b0;
        end else begin
            if (thre_set)
                thre_flag <= 1'b1;
            else if (thre_clr)
                thre_flag <= 1'b0;

            if (lsr_rd) begin
                oe_l <= oe_set;
                pe_l <= head_set[0];
                fe_l <= head_set[1];
                bi_l <= head_set[2];
            end else begin
                oe_l <= oe_l | oe_set;
                pe_l <= pe_l | head_set[0];
                fe_l <= fe_l | head_set[1];
                bi_l <= bi_l | head_set[2];
            end
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            tocnt   <= 10'd0;
            to_flag <= 1'b0;
        end else begin
            if (to_rst)
                tocnt <= 10'd0;
            else if (tick && !to_flag) begin
                if (to_fire)
                    tocnt <= 10'd0;
                else
                    tocnt <= tocnt + 10'd1;
            end

            if (rx_do_pop || rx_clr || !fifoen)
                to_flag <= 1'b0;
            else if (to_fire)
                to_flag <= 1'b1;
        end
    end

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn)
            IRQ <= 1'b0;
        else
            IRQ <= (iir_id != ID_NONE);
    end

    // ---------------- read data ----------------
    always @* begin
        PRDATA = 32'h0000_0000;
        case (a)
            A_RBR: begin
                if (dlab)
                    PRDATA[7:0] = dll;
                else if (rx_level != 5'd0)
                    PRDATA[10:0] = rx_head;
            end
            A_IER: begin
                if (dlab)
                    PRDATA[7:0] = dlh;
                else
                    PRDATA[2:0] = ier;
            end
            A_IIR:   PRDATA[7:0] = iir;
            A_LCR:   PRDATA[7:0] = lcr;
            A_MCR:   PRDATA[4]   = loop_en;
            A_LSR:   PRDATA[7:0] = lsr;
            A_SCR:   PRDATA[7:0] = scr;
            A_GFR:   PRDATA[3:0] = gfl;
            A_RFL:   PRDATA[4:0] = rx_level;
            A_TFL:   PRDATA[4:0] = tx_level;
            default: PRDATA = 32'h0000_0000;
        endcase
    end

endmodule
