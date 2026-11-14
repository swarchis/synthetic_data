//==============================================================================
// gen_r2_fable.v
//
// gen_spiflash : SPI NOR flash controller with an APB3 slave interface.
//
//   gen_spiflash   top level: APB registers, status, error flags, interrupts
//   spif_seq       operation sequencer: command start, status polling, abort
//   spif_engine    frame engine: chip-select timing, SCK, shift registers
//   spif_fifo      8-entry byte FIFO (one instance for TX, one for RX)
//   spif_sync      two-stage synchronizer for miso_i
//
// One clock (PCLK). Asynchronous, active-low reset (PRESETn).
//==============================================================================


//------------------------------------------------------------------------------
// spif_sync : two-stage synchronizer
//------------------------------------------------------------------------------
module spif_sync (
    input  wire clk,
    input  wire rst_n,
    input  wire d,
    output wire q
);

    reg stage1;
    reg stage2;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            stage1 <= 1'b0;
            stage2 <= 1'b0;
        end else begin
            stage1 <= d;
            stage2 <= stage1;
        end
    end

    assign q = stage2;

endmodule


//------------------------------------------------------------------------------
// spif_fifo : 8-entry, 8-bit synchronous FIFO
//
// push is accepted only when the FIFO is not full, pop only when it is not
// empty; both are judged on the level before the clock edge. flush empties
// the FIFO and overrides a push or pop in the same cycle. rdata shows the
// oldest entry, or zero when the FIFO is empty.
//------------------------------------------------------------------------------
module spif_fifo (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       flush,
    input  wire       push,
    input  wire [7:0] wdata,
    input  wire       pop,
    output wire [7:0] rdata,
    output wire       full,
    output wire       empty,
    output wire [3:0] level
);

    reg [7:0] mem [0:7];
    reg [2:0] wptr;
    reg [2:0] rptr;
    reg [3:0] count;

    integer i;

    assign full  = (count == 4'd8);
    assign empty = (count == 4'd0);
    assign level = count;
    assign rdata = empty ? 8'h00 : mem[rptr];

    wire do_push = push & ~full;
    wire do_pop  = pop  & ~empty;

    // storage
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            for (i = 0; i < 8; i = i + 1) begin
                mem[i] <= 8'h00;
            end
        end else if (do_push) begin
            mem[wptr] <= wdata;
        end
    end

    // pointers and level
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wptr  <= 3'd0;
            rptr  <= 3'd0;
            count <= 4'd0;
        end else if (flush) begin
            wptr  <= 3'd0;
            rptr  <= 3'd0;
            count <= 4'd0;
        end else begin
            if (do_push) begin
                wptr <= wptr + 3'd1;
            end
            if (do_pop) begin
                rptr <= rptr + 3'd1;
            end
            if (do_push && !do_pop) begin
                count <= count + 4'd1;
            end else if (do_pop && !do_push) begin
                count <= count - 4'd1;
            end
        end
    end

endmodule


//------------------------------------------------------------------------------
// spif_engine : SPI frame engine
//
// Runs one frame (one chip-select assertion) per request:
//   chip-select setup, opcode, optional address, optional dummy clocks,
//   optional data bytes (to or from the FIFOs), chip-select hold.
// After the frame a deselect counter keeps the next frame from starting
// too early.
//------------------------------------------------------------------------------
module spif_engine (
    input  wire        clk,
    input  wire        rst_n,

    // configuration (live register values)
    input  wire        cfg_cpol,
    input  wire [7:0]  cfg_div,
    input  wire [1:0]  cfg_sdly,
    input  wire [3:0]  cfg_setup,
    input  wire [3:0]  cfg_hold,
    input  wire [7:0]  cfg_desel,
    input  wire [3:0]  cfg_txstart,

    // frame request from the sequencer
    input  wire        req,
    input  wire        abort,
    input  wire        f_poll,
    input  wire [7:0]  f_opcode,
    input  wire [1:0]  f_alen,
    input  wire [31:0] f_addr,
    input  wire [3:0]  f_dummy,
    input  wire        f_dir,
    input  wire [15:0] f_len,

    // TX FIFO (read side)
    input  wire        tx_empty,
    input  wire [3:0]  tx_level,
    input  wire [7:0]  tx_data,
    output wire        tx_pop,

    // RX FIFO (write side)
    input  wire        rx_full,
    output wire        rx_push,
    output wire [7:0]  rx_data,

    // serial pins
    input  wire        miso_s,
    output wire        sck_o,
    output wire        cs_n_o,
    output wire        mosi_o,

    // status
    output wire        frame_end,
    output wire        tx_starve,
    output wire        rx_block,
    output wire [2:0]  state,
    output wire [1:0]  phase,
    output wire [15:0] remain,
    output wire        desel_act
);

    // engine states
    localparam [2:0] ST_IDLE   = 3'd0;
    localparam [2:0] ST_SETUP  = 3'd1;
    localparam [2:0] ST_LOW    = 3'd2;
    localparam [2:0] ST_HIGH   = 3'd3;
    localparam [2:0] ST_TXWAIT = 3'd4;
    localparam [2:0] ST_RXWAIT = 3'd5;
    localparam [2:0] ST_HOLD   = 3'd6;

    // frame fields
    localparam [1:0] PH_OPC   = 2'd0;
    localparam [1:0] PH_ADDR  = 2'd1;
    localparam [1:0] PH_DUMMY = 2'd2;
    localparam [1:0] PH_DATA  = 2'd3;

    // what follows the end of a field
    localparam [1:0] GO_ADDR  = 2'd0;
    localparam [1:0] GO_DUMMY = 2'd1;
    localparam [1:0] GO_DATA  = 2'd2;
    localparam [1:0] GO_HOLD  = 2'd3;

    reg [2:0]  st;
    reg [2:0]  st_n;
    reg [1:0]  ph;
    reg [1:0]  ph_n;
    reg [7:0]  tcnt;        // phase timer
    reg [7:0]  tcnt_n;
    reg [4:0]  bcnt;        // bits left in the field after the current one
    reg [4:0]  bcnt_n;
    reg [31:0] sh;          // output shift register, MSB first
    reg [31:0] sh_n;
    reg [15:0] rem;         // data bytes left
    reg [15:0] rem_n;
    reg        csn;
    reg        csn_n;
    reg [7:0]  rsh;         // receive shift register
    reg [2:0]  samp_d;      // sample strobe, 1 to 3 cycles late
    reg [7:0]  dcnt;        // deselect counter
    reg        mode;        // clock polarity in use

    reg        sample;
    reg        fend;
    reg        pop_c;
    reg        push_c;
    reg        starve_c;
    reg        block_c;
    reg        unit_end;
    reg        rd_pend;
    reg        tx_need;
    reg        to_low;
    reg        to_hold;
    reg [1:0]  go;

    wire has_addr  = (f_alen == 2'd1) | (f_alen == 2'd2);
    wire has_dummy = (f_dummy != 4'd0);
    wire has_data  = (rem != 16'd0);
    wire last_byte = (rem == 16'd1);
    wire tzero     = (tcnt == 8'd0);

    // a frame that will send data bytes waits until the TX FIFO holds
    // enough of them
    wire start_ok  = ~f_dir | (f_len == 16'd0) | (tx_level >= cfg_txstart);

    //--------------------------------------------------------------------------
    // next-state logic
    //--------------------------------------------------------------------------
    always @* begin
        st_n     = st;
        ph_n     = ph;
        tcnt_n   = tcnt;
        bcnt_n   = bcnt;
        sh_n     = sh;
        rem_n    = rem;
        csn_n    = csn;
        sample   = 1'b0;
        fend     = 1'b0;
        pop_c    = 1'b0;
        push_c   = 1'b0;
        starve_c = 1'b0;
        block_c  = 1'b0;
        unit_end = 1'b0;
        rd_pend  = 1'b0;
        tx_need  = 1'b0;
        to_low   = 1'b0;
        to_hold  = 1'b0;
        go       = GO_HOLD;

        case (st)
            ST_IDLE: begin
                // start a frame once the deselect time has elapsed
                if (req && !abort && (dcnt == 8'd0) && start_ok) begin
                    st_n   = ST_SETUP;
                    csn_n  = 1'b0;
                    tcnt_n = {4'd0, cfg_setup};
                    ph_n   = PH_OPC;
                    bcnt_n = 5'd7;
                    sh_n   = {f_opcode, 24'd0};
                    rem_n  = f_len;
                end
            end

            ST_SETUP: begin
                if (abort) begin
                    to_hold = 1'b1;
                end else if (tzero) begin
                    to_low = 1'b1;
                end else begin
                    tcnt_n = tcnt - 8'd1;
                end
            end

            ST_LOW: begin
                if (tzero) begin
                    // SCK rises: sample the input
                    st_n   = ST_HIGH;
                    tcnt_n = cfg_div;
                    sample = 1'b1;
                end else begin
                    tcnt_n = tcnt - 8'd1;
                end
            end

            ST_HIGH: begin
                if (!tzero) begin
                    tcnt_n = tcnt - 8'd1;
                end else if (abort) begin
                    // an abort is honoured at the end of a bit
                    to_hold = 1'b1;
                end else if (bcnt != 5'd0) begin
                    bcnt_n = bcnt - 5'd1;
                    sh_n   = {sh[30:0], 1'b0};
                    to_low = 1'b1;
                end else if ((ph == PH_DATA) && !f_dir) begin
                    rd_pend = 1'b1;
                end else begin
                    unit_end = 1'b1;
                end
            end

            ST_TXWAIT: begin
                if (abort) begin
                    to_hold = 1'b1;
                end else begin
                    tx_need = 1'b1;
                end
            end

            ST_RXWAIT: begin
                if (abort) begin
                    to_hold = 1'b1;
                end else begin
                    rd_pend = 1'b1;
                end
            end

            ST_HOLD: begin
                if (tzero) begin
                    // chip select is released
                    st_n  = ST_IDLE;
                    csn_n = 1'b1;
                    fend  = 1'b1;
                end else begin
                    tcnt_n = tcnt - 8'd1;
                end
            end

            default: begin
                st_n  = ST_IDLE;
                csn_n = 1'b1;
            end
        endcase

        // a received data byte is complete: store it, or wait for room
        if (rd_pend) begin
            if (f_poll || !rx_full) begin
                push_c = !f_poll;
                rem_n  = rem - 16'd1;
                if (last_byte) begin
                    to_hold = 1'b1;
                end else begin
                    bcnt_n = 5'd7;
                    to_low = 1'b1;
                end
            end else begin
                st_n    = ST_RXWAIT;
                block_c = 1'b1;
            end
        end

        // the opcode, address or dummy field is finished, or a transmitted
        // data byte is finished: choose what comes next
        if (unit_end) begin
            case (ph)
                PH_OPC: begin
                    go = has_addr ? GO_ADDR :
                         (has_dummy ? GO_DUMMY : (has_data ? GO_DATA : GO_HOLD));
                end
                PH_ADDR: begin
                    go = has_dummy ? GO_DUMMY : (has_data ? GO_DATA : GO_HOLD);
                end
                PH_DUMMY: begin
                    go = has_data ? GO_DATA : GO_HOLD;
                end
                default: begin
                    rem_n = rem - 16'd1;
                    go    = last_byte ? GO_HOLD : GO_DATA;
                end
            endcase

            case (go)
                GO_ADDR: begin
                    ph_n   = PH_ADDR;
                    sh_n   = (f_alen == 2'd1) ? {f_addr[23:0], 8'd0} : f_addr;
                    bcnt_n = (f_alen == 2'd1) ? 5'd23 : 5'd31;
                    to_low = 1'b1;
                end
                GO_DUMMY: begin
                    ph_n   = PH_DUMMY;
                    bcnt_n = {1'b0, f_dummy} - 5'd1;
                    to_low = 1'b1;
                end
                GO_DATA: begin
                    ph_n = PH_DATA;
                    if (f_dir) begin
                        tx_need = 1'b1;
                    end else begin
                        bcnt_n = 5'd7;
                        to_low = 1'b1;
                    end
                end
                default: begin
                    to_hold = 1'b1;
                end
            endcase
        end

        // a data byte to transmit is needed: take it from the TX FIFO, or wait
        if (tx_need) begin
            if (!tx_empty) begin
                pop_c  = 1'b1;
                sh_n   = {tx_data, 24'd0};
                bcnt_n = 5'd7;
                to_low = 1'b1;
            end else begin
                st_n     = ST_TXWAIT;
                starve_c = 1'b1;
            end
        end

        // start of an SCK low half-period
        if (to_low) begin
            st_n   = ST_LOW;
            tcnt_n = cfg_div;
        end

        // start of the chip-select hold time
        if (to_hold) begin
            st_n   = ST_HOLD;
            tcnt_n = {4'd0, cfg_hold};
        end
    end

    //--------------------------------------------------------------------------
    // registers
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            st   <= ST_IDLE;
            ph   <= PH_OPC;
            tcnt <= 8'd0;
            bcnt <= 5'd0;
            sh   <= 32'd0;
            rem  <= 16'd0;
            csn  <= 1'b1;
        end else begin
            st   <= st_n;
            ph   <= ph_n;
            tcnt <= tcnt_n;
            bcnt <= bcnt_n;
            sh   <= sh_n;
            rem  <= rem_n;
            csn  <= csn_n;
        end
    end

    // sample strobe pipeline: the receive sample point can be moved later
    // by 0 to 3 clock cycles after the rising SCK edge
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            samp_d <= 3'b000;
        end else begin
            samp_d <= {samp_d[1:0], sample};
        end
    end

    wire [3:0] samp_taps = {samp_d, sample};
    wire       shift_in  = samp_taps[cfg_sdly];

    // receive shift register: one bit for every rising SCK edge
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rsh <= 8'h00;
        end else if (shift_in) begin
            rsh <= {rsh[6:0], miso_s};
        end
    end

    // deselect counter: reloaded when chip select is released
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            dcnt <= 8'd0;
        end else if (fend) begin
            dcnt <= cfg_desel;
        end else if (dcnt != 8'd0) begin
            dcnt <= dcnt - 8'd1;
        end
    end

    // clock polarity in use: follows the register only while deselected
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            mode <= 1'b0;
        end else if (csn) begin
            mode <= cfg_cpol;
        end
    end

    //--------------------------------------------------------------------------
    // outputs
    //--------------------------------------------------------------------------
    wire in_bit    = (st == ST_LOW) | (st == ST_HIGH);
    wire drive_out = in_bit &
                     ((ph == PH_OPC) | (ph == PH_ADDR) | ((ph == PH_DATA) & f_dir));

    assign sck_o     = (st == ST_HIGH) ? 1'b1 : ((st == ST_LOW) ? 1'b0 : mode);
    assign cs_n_o    = csn;
    assign mosi_o    = drive_out & sh[31];

    assign tx_pop    = pop_c;
    assign rx_push   = push_c;
    assign rx_data   = rsh;

    assign frame_end = fend;
    assign tx_starve = starve_c;
    assign rx_block  = block_c;
    assign state     = st;
    assign phase     = ph;
    assign remain    = rem;
    assign desel_act = (dcnt != 8'd0);

endmodule


//------------------------------------------------------------------------------
// spif_seq : operation sequencer
//
// Accepts a command, requests its frame from the engine and, when the command
// asks for it, repeats a status-read frame at a programmable interval until
// the selected status bit reads 0 or the timeout expires. Also owns the abort
// request and the poll time base.
//------------------------------------------------------------------------------
module spif_seq (
    input  wire        clk,
    input  wire        rst_n,

    input  wire        en,

    // command interface
    input  wire        cmd_wr,
    input  wire [16:0] cmd_wdata,
    input  wire [31:0] addr_reg,
    input  wire [15:0] len_reg,
    input  wire        abort_wr,
    input  wire        stall_abort,

    // write-enable and poll configuration (live register values)
    input  wire [7:0]  wren_opcode,
    input  wire [7:0]  poll_opcode,
    input  wire [2:0]  poll_bit,
    input  wire [7:0]  poll_interval,
    input  wire [7:0]  poll_presc,
    input  wire        poll_tosel,
    input  wire [15:0] poll_timeout,

    // engine
    input  wire        eng_idle,
    input  wire        frame_end,
    input  wire [7:0]  rx_byte,
    output wire        req,
    output wire        abort,
    output wire        f_poll,
    output wire [7:0]  f_opcode,
    output wire [1:0]  f_alen,
    output wire [31:0] f_addr,
    output wire [3:0]  f_dummy,
    output wire        f_dir,
    output wire [15:0] f_len,

    // status and events
    output wire [2:0]  seq_state,
    output wire        busy,
    output wire        texp,
    output wire        ev_done,
    output wire        ev_timeout,
    output wire        ev_abort,
    output wire        ev_cmd_busy,
    output wire        ev_cmd_dis,
    output wire [16:0] cmd_q,
    output wire [7:0]  poll_stat,
    output wire [7:0]  poll_count,
    output wire [15:0] to_count
);

    localparam [2:0] SQ_IDLE  = 3'd0;
    localparam [2:0] SQ_WREN  = 3'd1;
    localparam [2:0] SQ_CMD   = 3'd2;
    localparam [2:0] SQ_PWAIT = 3'd3;
    localparam [2:0] SQ_POLL  = 3'd4;

    reg [2:0]  seq;
    reg [2:0]  seq_n;
    reg [16:0] cmd_r;
    reg [31:0] addr_r;
    reg [15:0] len_r;
    reg        abort_p;
    reg [7:0]  tb_cnt;      // poll time base
    reg [7:0]  icnt;        // poll interval counter
    reg [15:0] tocnt;       // poll timeout counter
    reg        to_en;
    reg [7:0]  pstat;
    reg [7:0]  pcount;

    reg        done_r;
    reg        timeout_r;
    reg        aborted_r;

    reg        fin_done;
    reg        fin_to;
    reg        fin_abort;
    reg        enter_poll;
    reg        next_wait;
    reg        poll_eval;

    wire busy_w     = (seq != SQ_IDLE);
    wire accept     = cmd_wr & en & ~busy_w;
    wire tick       = en & (tb_cnt == 8'd0);
    wire in_wren    = (seq == SQ_WREN);
    wire in_cmd     = (seq == SQ_CMD);
    wire in_wait    = (seq == SQ_PWAIT);
    wire in_poll    = (seq == SQ_POLL);
    wire texp_w     = to_en & (tocnt == 16'd0);
    wire status_bit = rx_byte[poll_bit];
    wire finish     = fin_done | fin_to | fin_abort;

    // the timeout counter counts poll ticks, or polls, as selected
    wire to_step    = poll_tosel ? poll_eval : ((in_wait | in_poll) & tick);

    //--------------------------------------------------------------------------
    // sequencer state
    //--------------------------------------------------------------------------
    always @* begin
        seq_n      = seq;
        fin_done   = 1'b0;
        fin_to     = 1'b0;
        fin_abort  = 1'b0;
        enter_poll = 1'b0;
        next_wait  = 1'b0;
        poll_eval  = 1'b0;

        case (seq)
            SQ_IDLE: begin
                if (accept) begin
                    seq_n = cmd_wdata[16] ? SQ_WREN : SQ_CMD;
                end
            end

            SQ_WREN: begin
                // write-enable frame ahead of the command frame
                if (frame_end) begin
                    if (abort_p) begin
                        fin_abort = 1'b1;
                    end else begin
                        seq_n = SQ_CMD;
                    end
                end else if (abort_p && eng_idle) begin
                    fin_abort = 1'b1;
                end
            end

            SQ_CMD: begin
                if (frame_end) begin
                    if (abort_p) begin
                        fin_abort = 1'b1;
                    end else if (cmd_r[15]) begin
                        enter_poll = 1'b1;
                    end else begin
                        fin_done = 1'b1;
                    end
                end else if (abort_p && eng_idle) begin
                    // aborted before the frame could start
                    fin_abort = 1'b1;
                end
            end

            SQ_PWAIT: begin
                if (abort_p) begin
                    fin_abort = 1'b1;
                end else if (texp_w) begin
                    fin_to = 1'b1;
                end else if (icnt == 8'd0) begin
                    seq_n = SQ_POLL;
                end
            end

            SQ_POLL: begin
                if (frame_end) begin
                    if (abort_p) begin
                        fin_abort = 1'b1;
                    end else begin
                        poll_eval = 1'b1;
                        if (!status_bit) begin
                            fin_done = 1'b1;
                        end else if (texp_w) begin
                            fin_to = 1'b1;
                        end else begin
                            next_wait = 1'b1;
                        end
                    end
                end else if (abort_p && eng_idle) begin
                    fin_abort = 1'b1;
                end
            end

            default: begin
                seq_n = SQ_IDLE;
            end
        endcase

        if (enter_poll | next_wait) begin
            seq_n = SQ_PWAIT;
        end
        if (fin_done | fin_to | fin_abort) begin
            seq_n = SQ_IDLE;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            seq <= SQ_IDLE;
        end else begin
            seq <= seq_n;
        end
    end

    // command capture
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cmd_r  <= 17'd0;
            addr_r <= 32'd0;
            len_r  <= 16'd0;
        end else if (accept) begin
            cmd_r  <= cmd_wdata;
            addr_r <= addr_reg;
            len_r  <= len_reg;
        end
    end

    // abort request: from software, or from a FIFO stall when stalling is
    // not allowed; held until the operation ends
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            abort_p <= 1'b0;
        end else if (finish) begin
            abort_p <= 1'b0;
        end else if ((abort_wr && busy_w) || stall_abort) begin
            abort_p <= 1'b1;
        end
    end

    //--------------------------------------------------------------------------
    // poll time base, interval and timeout
    //--------------------------------------------------------------------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tb_cnt <= 8'd0;
        end else if (!en || (tb_cnt == 8'd0)) begin
            tb_cnt <= poll_presc;
        end else begin
            tb_cnt <= tb_cnt - 8'd1;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            icnt <= 8'd0;
        end else if (enter_poll | next_wait) begin
            icnt <= poll_interval;
        end else if (in_wait && tick && (icnt != 8'd0)) begin
            icnt <= icnt - 8'd1;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tocnt <= 16'd0;
            to_en <= 1'b0;
        end else if (enter_poll) begin
            tocnt <= poll_timeout;
            to_en <= (poll_timeout != 16'd0);
        end else if (to_step && (tocnt != 16'd0)) begin
            tocnt <= tocnt - 16'd1;
        end
    end

    // end-of-operation events, registered before they reach the interrupt flags
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            done_r    <= 1'b0;
            timeout_r <= 1'b0;
            aborted_r <= 1'b0;
        end else begin
            done_r    <= fin_done;
            timeout_r <= fin_to;
            aborted_r <= fin_abort;
        end
    end

    // last polled status byte and number of polls
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pstat  <= 8'h00;
            pcount <= 8'd0;
        end else if (accept) begin
            pcount <= 8'd0;
        end else if (poll_eval) begin
            pstat <= rx_byte;
            if (pcount != 8'hFF) begin
                pcount <= pcount + 8'd1;
            end
        end
    end

    //--------------------------------------------------------------------------
    // frame description for the engine
    //--------------------------------------------------------------------------
    // Three kinds of frame: write-enable (opcode only), command, and poll
    // (opcode plus one status byte). Only the command frame has an address,
    // dummy clocks or a direction.
    assign req      = in_wren | in_cmd | in_poll;
    assign abort    = abort_p;
    assign f_poll   = in_poll;
    assign f_opcode = in_poll ? poll_opcode : (in_wren ? wren_opcode : cmd_r[7:0]);
    assign f_alen   = in_cmd  ? cmd_r[9:8]   : 2'd0;
    assign f_dummy  = in_cmd  ? cmd_r[13:10] : 4'd0;
    assign f_dir    = in_cmd  ? cmd_r[14]    : 1'b0;
    assign f_len    = in_cmd  ? len_r        : (in_poll ? 16'd1 : 16'd0);
    assign f_addr   = addr_r;

    assign seq_state   = seq;
    assign busy        = busy_w;
    assign texp        = texp_w;
    assign ev_done     = done_r;
    assign ev_timeout  = timeout_r;
    assign ev_abort    = aborted_r;
    assign ev_cmd_busy = cmd_wr & busy_w;
    assign ev_cmd_dis  = cmd_wr & ~en;
    assign cmd_q       = cmd_r;
    assign poll_stat   = pstat;
    assign poll_count  = pcount;
    assign to_count    = tocnt;

endmodule


//------------------------------------------------------------------------------
// gen_spiflash : top level
//------------------------------------------------------------------------------
module gen_spiflash (
    input  wire        PCLK,
    input  wire        PRESETn,

    // APB3 slave
    input  wire        PSEL,
    input  wire        PENABLE,
    input  wire        PWRITE,
    input  wire [31:0] PADDR,
    input  wire [31:0] PWDATA,
    output wire [31:0] PRDATA,
    output wire        PREADY,

    // interrupt
    output wire        IRQ,

    // SPI flash pins
    output wire        sck_o,
    output wire        cs_n_o,
    output wire        mosi_o,
    input  wire        miso_i
);
  // TODO: missing logic
endmodule
