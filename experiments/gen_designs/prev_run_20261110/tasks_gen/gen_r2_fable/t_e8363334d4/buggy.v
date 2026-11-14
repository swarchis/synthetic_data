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

    // register word addresses (PADDR[11:2])
    localparam [9:0] A_CTRL     = 10'h000;   // 0x00
    localparam [9:0] A_STATUS   = 10'h001;   // 0x04
    localparam [9:0] A_CLKDIV   = 10'h002;   // 0x08
    localparam [9:0] A_CSTIME   = 10'h003;   // 0x0C
    localparam [9:0] A_CMD      = 10'h004;   // 0x10
    localparam [9:0] A_ADDR     = 10'h005;   // 0x14
    localparam [9:0] A_LEN      = 10'h006;   // 0x18
    localparam [9:0] A_REMAIN   = 10'h007;   // 0x1C
    localparam [9:0] A_TXDATA   = 10'h008;   // 0x20
    localparam [9:0] A_RXDATA   = 10'h009;   // 0x24
    localparam [9:0] A_FIFOCTL  = 10'h00A;   // 0x28
    localparam [9:0] A_ERRSTAT  = 10'h00B;   // 0x2C
    localparam [9:0] A_POLLCFG  = 10'h00C;   // 0x30
    localparam [9:0] A_POLLTIME = 10'h00D;   // 0x34
    localparam [9:0] A_POLLSTAT = 10'h00E;   // 0x38
    localparam [9:0] A_WRENOP   = 10'h00F;   // 0x3C
    localparam [9:0] A_IE       = 10'h010;   // 0x40
    localparam [9:0] A_RIS      = 10'h011;   // 0x44
    localparam [9:0] A_MIS      = 10'h012;   // 0x48

    //--------------------------------------------------------------------------
    // APB decode
    //--------------------------------------------------------------------------
    wire [9:0] word   = PADDR[11:2];
    wire       apb_wr = PSEL & PENABLE & PWRITE;
    wire       apb_rd = PSEL & PENABLE & ~PWRITE;

    wire wr_ctrl     = apb_wr & (word == A_CTRL);
    wire wr_clkdiv   = apb_wr & (word == A_CLKDIV);
    wire wr_cstime   = apb_wr & (word == A_CSTIME);
    wire wr_cmd      = apb_wr & (word == A_CMD);
    wire wr_addr     = apb_wr & (word == A_ADDR);
    wire wr_len      = apb_wr & (word == A_LEN);
    wire wr_txdata   = apb_wr & (word == A_TXDATA);
    wire wr_fifoctl  = apb_wr & (word == A_FIFOCTL);
    wire wr_errstat  = apb_wr & (word == A_ERRSTAT);
    wire wr_pollcfg  = apb_wr & (word == A_POLLCFG);
    wire wr_polltime = apb_wr & (word == A_POLLTIME);
    wire wr_wrenop   = apb_wr & (word == A_WRENOP);
    wire wr_ie       = apb_wr & (word == A_IE);
    wire wr_ris      = apb_wr & (word == A_RIS);
    wire rd_rxdata   = apb_rd & (word == A_RXDATA);

    // address bits outside the decoded range are ignored
    wire _unused_ok = &{1'b0, PADDR[31:12], PADDR[1:0]};

    //--------------------------------------------------------------------------
    // configuration registers
    //--------------------------------------------------------------------------
    reg        en_r;
    reg        cpol_r;
    reg        nostall_r;
    reg [7:0]  div_r;
    reg [1:0]  sdly_r;
    reg [3:0]  setup_r;
    reg [3:0]  hold_r;
    reg [7:0]  desel_r;
    reg [31:0] addr_r;
    reg [15:0] len_r;
    reg [3:0]  txthr_r;
    reg [3:0]  rxthr_r;
    reg [3:0]  txstart_r;
    reg [7:0]  popc_r;
    reg [2:0]  pbit_r;
    reg [7:0]  pint_r;
    reg [7:0]  presc_r;
    reg        tosel_r;
    reg [15:0] pto_r;
    reg [7:0]  wrenop_r;
    reg [5:0]  ie_r;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            en_r    <= 1'b0;
            cpol_r  <= 1'b0;
            nostall_r <= 1'b0;
            div_r   <= 8'h03;
            sdly_r  <= 2'd0;
            setup_r <= 4'h1;
            hold_r  <= 4'h1;
            desel_r <= 8'h03;
            addr_r  <= 32'h0000_0000;
            len_r   <= 16'h0000;
            txthr_r <= 4'h0;
            rxthr_r <= 4'h0;
            txstart_r <= 4'h0;
            popc_r  <= 8'h05;
            pbit_r  <= 3'd0;
            pint_r  <= 8'h10;
            presc_r <= 8'h0F;
            tosel_r <= 1'b0;
            pto_r   <= 16'h0000;
            wrenop_r <= 8'h06;
            ie_r    <= 6'h00;
        end else begin
            if (wr_ctrl) begin
                en_r      <= PWDATA[0];
                cpol_r    <= PWDATA[1];
                nostall_r <= PWDATA[2];
            end
            if (wr_clkdiv) begin
                div_r  <= PWDATA[7:0];
                sdly_r <= PWDATA[9:8];
            end
            if (wr_cstime) begin
                setup_r <= PWDATA[3:0];
                hold_r  <= PWDATA[11:8];
                desel_r <= PWDATA[23:16];
            end
            if (wr_addr) begin
                addr_r <= PWDATA;
            end
            if (wr_len) begin
                len_r <= PWDATA[15:0];
            end
            if (wr_fifoctl) begin
                txthr_r   <= PWDATA[3:0];
                rxthr_r   <= PWDATA[11:8];
                txstart_r <= PWDATA[19:16];
            end
            if (wr_pollcfg) begin
                popc_r <= PWDATA[7:0];
                pbit_r <= PWDATA[10:8];
                pint_r <= PWDATA[23:16];
            end
            if (wr_polltime) begin
                presc_r <= PWDATA[7:0];
                tosel_r <= PWDATA[8];
                pto_r   <= PWDATA[31:16];
            end
            if (wr_wrenop) begin
                wrenop_r <= PWDATA[7:0];
            end
            if (wr_ie) begin
                ie_r <= PWDATA[5:0];
            end
        end
    end

    // self-clearing command bits of CTRL
    wire abort_wr = wr_ctrl & PWDATA[8];
    wire tx_flush = wr_ctrl & PWDATA[9];
    wire rx_flush = wr_ctrl & PWDATA[10];

    //--------------------------------------------------------------------------
    // FIFOs
    //--------------------------------------------------------------------------
    wire       tx_pop;
    wire [7:0] tx_head;
    wire       tx_full;
    wire       tx_empty;
    wire [3:0] tx_level;

    wire       rx_push;
    wire [7:0] rx_wdata;
    wire [7:0] rx_head;
    wire       rx_full;
    wire       rx_empty;
    wire [3:0] rx_level;

    spif_fifo u_txfifo (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .flush (tx_flush),
        .push  (wr_txdata),
        .wdata (PWDATA[7:0]),
        .pop   (tx_pop),
        .rdata (tx_head),
        .full  (tx_full),
        .empty (tx_empty),
        .level (tx_level)
    );

    spif_fifo u_rxfifo (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .flush (rx_flush),
        .push  (rx_push),
        .wdata (rx_wdata),
        .pop   (rd_rxdata),
        .rdata (rx_head),
        .full  (rx_full),
        .empty (rx_empty),
        .level (rx_level)
    );

    //--------------------------------------------------------------------------
    // serial input synchronizer
    //--------------------------------------------------------------------------
    wire miso_s;

    spif_sync u_miso_sync (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .d     (miso_i),
        .q     (miso_s)
    );

    //--------------------------------------------------------------------------
    // sequencer and frame engine
    //--------------------------------------------------------------------------
    wire        eng_req;
    wire        eng_abort;
    wire        f_poll;
    wire [7:0]  f_opcode;
    wire [1:0]  f_alen;
    wire [31:0] f_addr;
    wire [3:0]  f_dummy;
    wire        f_dir;
    wire [15:0] f_len;
    wire        frame_end;
    wire        tx_starve;
    wire        rx_block;
    wire [2:0]  eng_state;
    wire [1:0]  eng_phase;
    wire [15:0] remain;
    wire        desel_act;
    wire        sck_w;
    wire        cs_n_w;
    wire        mosi_w;

    wire [2:0]  seq_state;
    wire        busy;
    wire        texp;
    wire        ev_done;
    wire        ev_timeout;
    wire        ev_abort;
    wire        ev_cmd_busy;
    wire        ev_cmd_dis;
    wire [16:0] cmd_q;
    wire [7:0]  poll_stat;
    wire [7:0]  poll_count;
    wire [15:0] to_count;

    wire        eng_idle = (eng_state == 3'd0);

    // with stalling disabled, a FIFO stall becomes an error and an abort
    wire        stall_tx = nostall_r & tx_starve;
    wire        stall_rx = nostall_r & rx_block;

    spif_seq u_seq (
        .clk           (PCLK),
        .rst_n         (PRESETn),
        .en            (en_r),
        .cmd_wr        (wr_cmd),
        .cmd_wdata     (PWDATA[16:0]),
        .addr_reg      (addr_r),
        .len_reg       (len_r),
        .abort_wr      (abort_wr),
        .stall_abort   (stall_tx | stall_rx),
        .wren_opcode   (wrenop_r),
        .poll_opcode   (popc_r),
        .poll_bit      (pbit_r),
        .poll_interval (pint_r),
        .poll_presc    (presc_r),
        .poll_tosel    (tosel_r),
        .poll_timeout  (pto_r),
        .eng_idle      (eng_idle),
        .frame_end     (frame_end),
        .rx_byte       (rx_wdata),
        .req           (eng_req),
        .abort         (eng_abort),
        .f_poll        (f_poll),
        .f_opcode      (f_opcode),
        .f_alen        (f_alen),
        .f_addr        (f_addr),
        .f_dummy       (f_dummy),
        .f_dir         (f_dir),
        .f_len         (f_len),
        .seq_state     (seq_state),
        .busy          (busy),
        .texp          (texp),
        .ev_done       (ev_done),
        .ev_timeout    (ev_timeout),
        .ev_abort      (ev_abort),
        .ev_cmd_busy   (ev_cmd_busy),
        .ev_cmd_dis    (ev_cmd_dis),
        .cmd_q         (cmd_q),
        .poll_stat     (poll_stat),
        .poll_count    (poll_count),
        .to_count      (to_count)
    );

    spif_engine u_engine (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .cfg_cpol  (cpol_r),
        .cfg_div   (div_r),
        .cfg_sdly  (sdly_r),
        .cfg_setup (setup_r),
        .cfg_hold  (hold_r),
        .cfg_desel (desel_r),
        .cfg_txstart (txstart_r),
        .req       (eng_req),
        .abort     (eng_abort),
        .f_poll    (f_poll),
        .f_opcode  (f_opcode),
        .f_alen    (f_alen),
        .f_addr    (f_addr),
        .f_dummy   (f_dummy),
        .f_dir     (f_dir),
        .f_len     (f_len),
        .tx_empty  (tx_empty),
        .tx_level  (tx_level),
        .tx_data   (tx_head),
        .tx_pop    (tx_pop),
        .rx_full   (rx_full),
        .rx_push   (rx_push),
        .rx_data   (rx_wdata),
        .miso_s    (miso_s),
        .sck_o     (sck_w),
        .cs_n_o    (cs_n_w),
        .mosi_o    (mosi_w),
        .frame_end (frame_end),
        .tx_starve (tx_starve),
        .rx_block  (rx_block),
        .state     (eng_state),
        .phase     (eng_phase),
        .remain    (remain),
        .desel_act (desel_act)
    );

    //--------------------------------------------------------------------------
    // error flags (ERRSTAT): set by events, cleared by writing 1; set wins
    //--------------------------------------------------------------------------
    reg  [5:0] err_r;
    wire [5:0] err_set;
    wire [5:0] err_clr;

    assign err_set[0] = ev_cmd_busy;
    assign err_set[1] = ev_cmd_dis;
    assign err_set[2] = wr_txdata & tx_full;
    assign err_set[3] = rd_rxdata & rx_empty;
    assign err_set[4] = stall_tx;
    assign err_set[5] = stall_rx;
    assign err_clr    = {6{wr_errstat}} & PWDATA[5:0];

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            err_r <= 6'h00;
        end else begin
            err_r <= (err_r & ~err_clr) | err_set;
        end
    end

    //--------------------------------------------------------------------------
    // interrupts
    //--------------------------------------------------------------------------
    reg ris_done;
    reg ris_timeout;
    reg ris_abort;
    reg irq_r;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            ris_done    <= 1'b0;
            ris_timeout <= 1'b0;
            ris_abort   <= 1'b0;
        end else begin
            ris_done    <= (ris_done    & ~(wr_ris & PWDATA[0])) | ev_done;
            ris_timeout <= (ris_timeout & ~(wr_ris & PWDATA[2])) | ev_timeout;
            ris_abort   <= (ris_abort   & ~(wr_ris & PWDATA[3])) | ev_abort;
        end
    end

    wire ris_err   = |err_r;
    wire ris_txlvl = (tx_level <= txthr_r);
    wire ris_rxlvl = (rx_level > rxthr_r);

    wire [5:0] ris_w = {ris_rxlvl, ris_txlvl, ris_abort, ris_timeout, ris_err, ris_done};
    wire [5:0] mis_w = ris_w & ie_r;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            irq_r <= 1'b0;
        end else begin
            irq_r <= |mis_w;
        end
    end

    //--------------------------------------------------------------------------
    // read data
    //--------------------------------------------------------------------------
    wire [31:0] rv_ctrl   = {29'd0, nostall_r, cpol_r, en_r};
    wire [31:0] rv_status = {
        4'd0,
        rx_full,        // 27
        rx_empty,       // 26
        tx_full,        // 25
        tx_empty,       // 24
        rx_level,       // 23:20
        tx_level,       // 19:16
        2'd0,
        eng_phase,      // 13:12
        1'b0,
        eng_state,      // 10:8
        texp,           // 7
        seq_state,      // 6:4
        eng_abort,      // 3
        desel_act,      // 2
        ~cs_n_w,        // 1
        busy            // 0
    };
    wire [31:0] rv_clkdiv   = {22'd0, sdly_r, div_r};
    wire [31:0] rv_cstime   = {8'd0, desel_r, 4'd0, hold_r, 4'd0, setup_r};
    wire [31:0] rv_cmd      = {15'd0, cmd_q};
    wire [31:0] rv_addr     = addr_r;
    wire [31:0] rv_len      = {16'd0, len_r};
    wire [31:0] rv_remain   = {16'd0, remain};
    wire [31:0] rv_rxdata   = {24'd0, rx_head};
    wire [31:0] rv_fifoctl  = {12'd0, txstart_r, 4'd0, rxthr_r, 4'd0, txthr_r};
    wire [31:0] rv_errstat  = {26'd0, err_r};
    wire [31:0] rv_pollcfg  = {8'd0, pint_r, 5'd0, pbit_r, popc_r};
    wire [31:0] rv_polltime = {pto_r, 7'd0, tosel_r, presc_r};
    wire [31:0] rv_pollstat = {to_count, poll_count, poll_stat};
    wire [31:0] rv_wrenop   = {24'd0, wrenop_r};
    wire [31:0] rv_ie       = {26'd0, ie_r};
    wire [31:0] rv_ris      = {26'd0, ris_w};
    wire [31:0] rv_mis      = {26'd0, mis_w};

    reg [31:0] prdata_c;

    always @* begin
        case (word)
            A_CTRL:     prdata_c = rv_ctrl;
            A_STATUS:   prdata_c = rv_status;
            A_CLKDIV:   prdata_c = rv_clkdiv;
            A_CSTIME:   prdata_c = rv_cstime;
            A_CMD:      prdata_c = rv_cmd;
            A_ADDR: begin
              // TODO: missing logic
            end
            A_LEN:      prdata_c = rv_len;
            A_REMAIN:   prdata_c = rv_remain;
            A_RXDATA:   prdata_c = rv_rxdata;
            A_FIFOCTL:  prdata_c = rv_fifoctl;
            A_ERRSTAT:  prdata_c = rv_errstat;
            A_POLLCFG:  prdata_c = rv_pollcfg;
            A_POLLTIME: prdata_c = rv_polltime;
            A_POLLSTAT: prdata_c = rv_pollstat;
            A_WRENOP:   prdata_c = rv_wrenop;
            A_IE:       prdata_c = rv_ie;
            A_RIS:      prdata_c = rv_ris;
            A_MIS:      prdata_c = rv_mis;
            default:    prdata_c = 32'h0000_0000;
        endcase
    end

    //--------------------------------------------------------------------------
    // outputs
    //--------------------------------------------------------------------------
    assign PRDATA = prdata_c;
    assign PREADY = 1'b1;
    assign IRQ    = irq_r;
    assign sck_o  = sck_w;
    assign cs_n_o = cs_n_w;
    assign mosi_o = mosi_w;

endmodule
