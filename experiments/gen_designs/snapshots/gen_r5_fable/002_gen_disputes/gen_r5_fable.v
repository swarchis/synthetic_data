// ============================================================================
// gen_i2s : serial audio port, slave mode, I2S and TDM formats, APB3 interface
//
// Two clock domains:
//   PCLK   : APB registers, interrupt logic, FIFO fill levels, bit-clock-loss
//            detector, soft reset generation.
//   bclk_i : frame-sync tracking, slot sequencing, transmit and receive shift
//            logic, slot masks in use, underrun hold state.
//
// Crossings:
//   - single bits and Gray-coded FIFO pointers through two-flop synchronizers
//   - events as toggles (two flops plus a change detector)
//   - slot masks and the transmit flush as toggle handshakes
//   - soft reset: asserted asynchronously in the bit-clock domain, released
//     through a two-flop reset synchronizer clocked by bclk_i
//
// Modules (leaf first): gen_i2s_sync, gen_i2s_evsync, gen_i2s_rstsync,
// gen_i2s_txfifo, gen_i2s_rxfifo, gen_i2s_clkdet, gen_i2s_frame,
// gen_i2s_maskreg, gen_i2s_txpath, gen_i2s_rxpath, gen_i2s_hsk,
// gen_i2s (top).
// ============================================================================

// ----------------------------------------------------------------------------
// Two-flop synchronizer for a bus of independent bits.
// clr is a synchronous clear to the reset value (used by the soft reset).
// ----------------------------------------------------------------------------
module gen_i2s_sync #(
    parameter WIDTH = 1,
    parameter [WIDTH-1:0] RSTVAL = {WIDTH{1'b0}}
) (
    input  wire             clk,
    input  wire             rst_n,
    input  wire             clr,
    input  wire [WIDTH-1:0] d,
    output wire [WIDTH-1:0] q
);
    reg [WIDTH-1:0] meta_q;
    reg [WIDTH-1:0] sync_q;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            meta_q <= RSTVAL;
            sync_q <= RSTVAL;
        end else if (clr) begin
            meta_q <= RSTVAL;
            sync_q <= RSTVAL;
        end else begin
            meta_q <= d;
            sync_q <= meta_q;
        end
    end

    assign q = sync_q;
endmodule

// ----------------------------------------------------------------------------
// Toggle-event synchronizer: the source domain flips tgl once per event.
// pulse is high for one clk cycle per flip, starting after the second clk edge
// that follows the flip.
// ----------------------------------------------------------------------------
module gen_i2s_evsync (
    input  wire clk,
    input  wire rst_n,
    input  wire clr,
    input  wire tgl,
    output wire pulse
);
    reg s1_q;
    reg s2_q;
    reg s3_q;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            s1_q <= 1'b0;
            s2_q <= 1'b0;
            s3_q <= 1'b0;
        end else if (clr) begin
            s1_q <= 1'b0;
            s2_q <= 1'b0;
            s3_q <= 1'b0;
        end else begin
            s1_q <= tgl;
            s2_q <= s1_q;
            s3_q <= s2_q;
        end
    end

    assign pulse = s2_q ^ s3_q;
endmodule

// ----------------------------------------------------------------------------
// Reset synchronizer: asynchronous assertion, release on the second rising
// clock edge after arst_n goes high.
// ----------------------------------------------------------------------------
module gen_i2s_rstsync (
    input  wire clk,
    input  wire arst_n,
    output wire rst_n,
    output wire released           // same timing as rst_n, for status only
);
    reg r1_q;
    reg r2_q;
    reg rel_q;

    always @(posedge clk or negedge arst_n) begin
        if (!arst_n) begin
            r1_q  <= 1'b0;
            r2_q  <= 1'b0;
            rel_q <= 1'b0;
        end else begin
            r1_q  <= 1'b1;
            r2_q  <= r1_q;
            rel_q <= r1_q;
        end
    end

    assign rst_n    = r2_q;
    assign released = rel_q;
endmodule

// ----------------------------------------------------------------------------
// Transmit FIFO: 8 x 32, written from PCLK, read from bclk.
// Pointers are 4 bits (one wrap bit) and cross as Gray code.
// The flush is executed by the read side: the read pointer jumps to the write
// pointer as currently seen in the bit-clock domain.
// ----------------------------------------------------------------------------
module gen_i2s_txfifo (
    // write side (PCLK)
    input  wire        pclk,
    input  wire        presetn,
    input  wire        clr,        // soft reset, synchronous
    input  wire        push,
    input  wire [31:0] wdata,
    output wire [3:0]  level,
    output wire        full,
    output wire        empty,
    // read side (bclk)
    input  wire        bclk,
    input  wire        brst_n,
    input  wire        pop,
    input  wire        flush,
    output wire [31:0] rdata,
    output wire        avail
);
    function [3:0] g2b;
        input [3:0] g;
        begin
            g2b[3] = g[3];
            g2b[2] = g[3] ^ g[2];
            g2b[1] = g[3] ^ g[2] ^ g[1];
            g2b[0] = g[3] ^ g[2] ^ g[1] ^ g[0];
        end
    endfunction

    function [3:0] b2g;
        input [3:0] b;
        begin
            b2g = b ^ {1'b0, b[3:1]};
        end
    endfunction

    reg [31:0] mem [0:7];
    reg [3:0]  wbin_q;
    reg [3:0]  wgray_q;
    reg [3:0]  rbin_q;
    reg [3:0]  rgray_q;

    wire [3:0] rgray_p;            // read pointer seen from PCLK
    wire [3:0] wgray_b;            // write pointer seen from bclk

    gen_i2s_sync #(.WIDTH(4), .RSTVAL(4'd0)) u_rptr_sync (
        .clk   (pclk),
        .rst_n (presetn),
        .clr   (clr),
        .d     (rgray_q),
        .q     (rgray_p)
    );

    gen_i2s_sync #(.WIDTH(4), .RSTVAL(4'd0)) u_wptr_sync (
        .clk   (bclk),
        .rst_n (brst_n),
        .clr   (1'b0),
        .d     (wgray_q),
        .q     (wgray_b)
    );

    // ---- write side ----
    wire [3:0] rbin_p  = g2b(rgray_p);
    wire [3:0] wbin_nx = wbin_q + 4'd1;
    wire       do_push = push & ~full;

    assign level = wbin_q - rbin_p;
    assign full  = (level == 4'd8);
    assign empty = (level == 4'd0);

    always @(posedge pclk or negedge presetn) begin
        if (!presetn) begin
            wbin_q  <= 4'd0;
            wgray_q <= 4'd0;
            mem[0]  <= 32'd0;
            mem[1]  <= 32'd0;
            mem[2]  <= 32'd0;
            mem[3]  <= 32'd0;
            mem[4]  <= 32'd0;
            mem[5]  <= 32'd0;
            mem[6]  <= 32'd0;
            mem[7]  <= 32'd0;
        end else if (clr) begin
            wbin_q  <= 4'd0;
            wgray_q <= 4'd0;
        end else if (do_push) begin
            mem[wbin_q[2:0]] <= wdata;
            wbin_q  <= wbin_nx;
            wgray_q <= b2g(wbin_nx);
        end
    end

    // ---- read side ----
    wire [3:0] rbin_nx = rbin_q + 4'd1;

    assign avail = (rgray_q != wgray_b);
    assign rdata = mem[rbin_q[2:0]];

    always @(posedge bclk or negedge brst_n) begin
        if (!brst_n) begin
            rbin_q  <= 4'd0;
            rgray_q <= 4'd0;
        end else if (flush) begin
            rbin_q  <= g2b(wgray_b);
            rgray_q <= wgray_b;
        end else if (pop) begin
            rbin_q  <= rbin_nx;
            rgray_q <= b2g(rbin_nx);
        end
    end
endmodule

// ----------------------------------------------------------------------------
// Receive FIFO: 8 x 35 (3-bit slot tag + 32-bit word), written from bclk,
// read from PCLK. The flush is executed by the read side (PCLK): the read
// pointer jumps to the write pointer as currently seen from PCLK.
// ----------------------------------------------------------------------------
module gen_i2s_rxfifo (
    // write side (bclk)
    input  wire        bclk,
    input  wire        brst_n,
    input  wire        push,
    input  wire [34:0] wdata,
    output wire        wfull,
    // read side (PCLK)
    input  wire        pclk,
    input  wire        presetn,
    input  wire        clr,        // soft reset, synchronous
    input  wire        pop,
    input  wire        flush,
    output wire [34:0] rdata,
    output wire [3:0]  level,
    output wire        full,
    output wire        empty
);
    function [3:0] g2b;
        input [3:0] g;
        begin
            g2b[3] = g[3];
            g2b[2] = g[3] ^ g[2];
            g2b[1] = g[3] ^ g[2] ^ g[1];
            g2b[0] = g[3] ^ g[2] ^ g[1] ^ g[0];
        end
    endfunction

    function [3:0] b2g;
        input [3:0] b;
        begin
            b2g = b ^ {1'b0, b[3:1]};
        end
    endfunction

    reg [34:0] mem [0:7];
    reg [3:0]  wbin_q;
    reg [3:0]  wgray_q;
    reg [3:0]  rbin_q;
    reg [3:0]  rgray_q;

    wire [3:0] rgray_b;            // read pointer seen from bclk
    wire [3:0] wgray_p;            // write pointer seen from PCLK

    gen_i2s_sync #(.WIDTH(4), .RSTVAL(4'd0)) u_rptr_sync (
        .clk   (bclk),
        .rst_n (brst_n),
        .clr   (1'b0),
        .d     (rgray_q),
        .q     (rgray_b)
    );

    gen_i2s_sync #(.WIDTH(4), .RSTVAL(4'd0)) u_wptr_sync (
        .clk   (pclk),
        .rst_n (presetn),
        .clr   (clr),
        .d     (wgray_q),
        .q     (wgray_p)
    );

    // ---- write side ----
    wire [3:0] rbin_b  = g2b(rgray_b);
    wire [3:0] wlevel  = wbin_q - rbin_b;
    wire [3:0] wbin_nx = wbin_q + 4'd1;
    wire       do_push = push & ~wfull;

    assign wfull = (wlevel == 4'd8);

    always @(posedge bclk or negedge brst_n) begin
        if (!brst_n) begin
            wbin_q  <= 4'd0;
            wgray_q <= 4'd0;
            mem[0]  <= 35'd0;
            mem[1]  <= 35'd0;
            mem[2]  <= 35'd0;
            mem[3]  <= 35'd0;
            mem[4]  <= 35'd0;
            mem[5]  <= 35'd0;
            mem[6]  <= 35'd0;
            mem[7]  <= 35'd0;
        end else if (do_push) begin
            mem[wbin_q[2:0]] <= wdata;
            wbin_q  <= wbin_nx;
            wgray_q <= b2g(wbin_nx);
        end
    end

    // ---- read side ----
    wire [3:0] wbin_p  = g2b(wgray_p);
    wire [3:0] rbin_nx = rbin_q + 4'd1;

    assign level = wbin_p - rbin_q;
    assign full  = (level == 4'd8);
    assign empty = (level == 4'd0);
    assign rdata = mem[rbin_q[2:0]];

    always @(posedge pclk or negedge presetn) begin
        if (!presetn) begin
            rbin_q  <= 4'd0;
            rgray_q <= 4'd0;
        end else if (clr) begin
            rbin_q  <= 4'd0;
            rgray_q <= 4'd0;
        end else if (flush) begin
            rbin_q  <= wbin_p;
            rgray_q <= wgray_p;
        end else if (pop & ~empty) begin
            rbin_q  <= rbin_nx;
            rgray_q <= b2g(rbin_nx);
        end
    end
endmodule

// ----------------------------------------------------------------------------
// Bit-clock-loss detector, clocked by PCLK only. bclk_i is sampled through
// three flops; a difference between the second and third is "activity".
// Without activity a counter runs up to the programmed timeout and then the
// clock is declared lost. Activity clears both the counter and the lost flag.
// ----------------------------------------------------------------------------
module gen_i2s_clkdet (
    input  wire       pclk,
    input  wire       presetn,
    input  wire       bclk_i,
    input  wire       en,
    input  wire [7:0] timeout,
    output wire       lost,
    output wire       lost_set
);
    reg       b1_q;
    reg       b2_q;
    reg       b3_q;
    reg [7:0] cnt_q;
    reg       lost_q;

    wire activity = b2_q ^ b3_q;
    wire expired  = (cnt_q == timeout);

    assign lost_set = en & ~activity & ~lost_q & expired;
    assign lost     = lost_q;

    always @(posedge pclk or negedge presetn) begin
        if (!presetn) begin
            b1_q   <= 1'b0;
            b2_q   <= 1'b0;
            b3_q   <= 1'b0;
            cnt_q  <= 8'd0;
            lost_q <= 1'b0;
        end else begin
            b1_q <= bclk_i;
            b2_q <= b1_q;
            b3_q <= b2_q;
            if (!en) begin
                cnt_q  <= 8'd0;
                lost_q <= 1'b0;
            end else if (activity) begin
                cnt_q  <= 8'd0;
                lost_q <= 1'b0;
            end else if (!lost_q) begin
                if (expired) begin
                    lost_q <= 1'b1;
                end else begin
                    cnt_q <= cnt_q + 8'd1;
                end
            end
        end
    end
endmodule

// ----------------------------------------------------------------------------
// Frame tracker (bit-clock domain).
//
// Samples fs_i on every rising edge, finds frame-start edges, keeps the sync
// state and the frame position counter, raises the early / late / missing
// events, and produces two slot descriptors per rising edge:
//   cu_* : the data bit sampled on sd_i at this edge (receive side)
//   nx_* : the data bit that will be sampled at the next edge, i.e. the one
//          the transmitter has to put on sd_o at the coming falling edge
// With a data delay of 0 the first bit of a frame has to be on the pin before
// the start edge is seen, so slot 0 is started from the position counter one
// edge ahead (prediction); with a delay of 1 everything follows the start edge.
// ----------------------------------------------------------------------------
module gen_i2s_frame (
    input  wire       bclk,
    input  wire       brst_n,
    input  wire       en,          // port enable (already in this domain)
    input  wire       tdm,         // 0: I2S, 1: TDM
    input  wire       fspol,       // TDM frame-sync polarity
    input  wire       dly_cfg,     // TDM data delay
    input  wire [7:0] flen_m1,     // frame length - 1
    input  wire [4:0] slotw_m1,    // slot width - 1 (TDM)
    input  wire [2:0] nslots_m1,   // number of slots - 1 (TDM)
    input  wire       fs_i,
    output wire [1:0] sync_state,
    output wire       sof,         // start edge accepted at this edge
    output wire       early,
    output wire       late,
    output wire       miss,
    output wire       fs_change,   // fs_i differs from the previous sample
    output wire       fb_tx,       // slot 0 of a transmitting frame is next
    output wire       fb_any,      // frame boundary for the slot masks
    output wire       unpred,      // delay-0 start edge that was not predicted
    output wire       tx_ok,       // the next bit belongs to a transmitting frame
    output wire       nx_act,
    output wire       nx_first,
    output wire [2:0] nx_slot,
    output wire       cu_act,
    output wire       cu_first,
    output wire [2:0] cu_slot
);
    localparam [1:0] ST_SEARCH = 2'd0;
    localparam [1:0] ST_LOCKED = 2'd1;
    localparam [1:0] ST_LATE   = 2'd2;

    reg       fs_q;                // previous sample of fs_i
    reg [1:0] st_q;
    reg [8:0] pos_q;               // rising edges since the last start / late edge
    reg       d_act_q;             // descriptor of the bit sampled at the next edge
    reg       d_first_q;
    reg [2:0] d_slot_q;
    reg [4:0] d_bit_q;
    reg       txf_q;               // the current frame transmits

    wire i2s = ~tdm;
    wire dly = i2s | dly_cfg;      // I2S always uses a delay of one bit

    // frame-sync edges; polarity applies to TDM only
    wire inv        = tdm & fspol;
    wire fs_now     = fs_i ^ inv;
    wire fs_prev    = fs_q ^ inv;
    wire fs_rise    = fs_now & ~fs_prev;
    wire fs_fall    = ~fs_now & fs_prev;
    wire start_edge = tdm ? fs_rise : fs_fall;
    wire mid_edge   = i2s & fs_rise;

    assign fs_change = fs_i ^ fs_q;

    wire [8:0] flen   = {1'b0, flen_m1} + 9'd1;
    wire       locked = (st_q == ST_LOCKED);
    wire       waitng = (st_q == ST_LATE);
    wire       at_end = (pos_q == flen);
    wire       at_pre = (pos_q == {1'b0, flen_m1});

    wire accept  = en & start_edge;
    wire ontime  = accept & locked & at_end;
    wire predict = en & ~dly & locked & at_pre & ~start_edge;

    assign sof    = accept;
    assign early  = accept & locked & ~at_end;
    assign late   = en & ~start_edge & locked & at_end;
    assign miss   = en & ~start_edge & waitng & at_end;
    assign unpred = accept & ~dly & ~ontime;
    assign fb_tx  = dly ? accept : predict;
    assign fb_any = fb_tx | unpred;
    assign tx_ok  = fb_tx | (txf_q & ~unpred);

    assign sync_state = st_q;

    // ---- sync state and position counter ----
    always @(posedge bclk or negedge brst_n) begin
        if (!brst_n) begin
            fs_q  <= 1'b0;
            st_q  <= ST_SEARCH;
            pos_q <= 9'd0;
        end else begin
            fs_q <= fs_i;
            if (!en) begin
                st_q  <= ST_SEARCH;
                pos_q <= 9'd0;
            end else if (start_edge) begin
                st_q  <= ST_LOCKED;
                pos_q <= 9'd1;
            end else if (locked) begin
                if (at_end) begin
                    st_q  <= ST_LATE;
                    pos_q <= 9'd1;
                end else begin
                    pos_q <= pos_q + 9'd1;
                end
            end else if (waitng) begin
                if (at_end) begin
                    st_q  <= ST_SEARCH;
                    pos_q <= 9'd0;
                end else begin
                    pos_q <= pos_q + 9'd1;
                end
            end
        end
    end

    // ---- slot descriptors ----
    // cont: this edge stays inside the frame that is already running
    wire cont   = en & locked & ~late & ~start_edge;
    // start0: delay-0 start edge, the bit sampled now is bit 0 of slot 0
    wire start0 = accept & ~dly;

    wire       c_act  = start0 | (cont & d_act_q);
    wire [2:0] c_slot = start0 ? 3'd0 : d_slot_q;
    wire [4:0] c_bit  = start0 ? 5'd0 : d_bit_q;

    wire last_bit  = (c_bit == slotw_m1);
    wire last_slot = (c_slot == nslots_m1);

    // TDM: slots are counted
    wire       t_act   = c_act & ~(last_bit & last_slot);
    wire       t_first = c_act & last_bit & ~last_slot;
    wire [2:0] t_slot  = last_bit ? (c_slot + 3'd1) : c_slot;
    wire [4:0] t_bit   = last_bit ? 5'd0 : (c_bit + 5'd1);

    // I2S: slot 1 starts at the other frame-sync edge
    wire       s_act   = cont & (d_act_q | mid_edge);
    wire       s_first = cont & mid_edge;
    wire [2:0] s_slot  = mid_edge ? 3'd1 : d_slot_q;

    wire [4:0] nx_bit;

    assign nx_act   = fb_tx | (tdm ? t_act : s_act);
    assign nx_first = fb_tx | (tdm ? t_first : s_first);
    assign nx_slot  = fb_tx ? 3'd0 : (tdm ? t_slot : s_slot);
    assign nx_bit   = (fb_tx | i2s) ? 5'd0 : t_bit;

    assign cu_act   = dly ? (en & locked & ~early & d_act_q)
                          : (accept | (cont & d_act_q));
    assign cu_first = start0 | d_first_q;
    assign cu_slot  = c_slot;

    always @(posedge bclk or negedge brst_n) begin
        if (!brst_n) begin
            d_act_q   <= 1'b0;
            d_first_q <= 1'b0;
            d_slot_q  <= 3'd0;
            d_bit_q   <= 5'd0;
            txf_q     <= 1'b0;
        end else begin
            d_act_q   <= nx_act;
            d_first_q <= nx_first;
            d_slot_q  <= nx_slot;
            d_bit_q   <= nx_bit;
            if (!en) begin
                txf_q <= 1'b0;
            end else if (fb_tx) begin
                txf_q <= 1'b1;
            end else if (unpred | late) begin
                txf_q <= 1'b0;
            end
        end
    end
endmodule

// ----------------------------------------------------------------------------
// One slot mask in the bit-clock domain. cap (from the toggle handshake)
// copies the APB-side register into the pending copy; the pending copy becomes
// the mask in use at a frame boundary, or at any edge while the port is off.
// ----------------------------------------------------------------------------
module gen_i2s_maskreg (
    input  wire       bclk,
    input  wire       brst_n,
    input  wire       en,
    input  wire       cap,
    input  wire [7:0] shadow,
    input  wire       fb_any,
    output wire [7:0] act,
    output wire [7:0] nxt,
    output wire       pend
);
    reg [7:0] act_q;
    reg [7:0] nxt_q;
    reg       pend_q;

    wire apply = pend_q & (fb_any | ~en);

    always @(posedge bclk or negedge brst_n) begin
        if (!brst_n) begin
            act_q  <= 8'h03;
            nxt_q  <= 8'h03;
            pend_q <= 1'b0;
        end else begin
            if (cap) begin
                nxt_q <= shadow;
            end
            if (apply) begin
                act_q <= nxt_q;
            end
            if (cap) begin
                pend_q <= 1'b1;
            end else if (apply) begin
                pend_q <= 1'b0;
            end
        end
    end

    assign act  = act_q;
    assign nxt  = nxt_q;
    assign pend = pend_q;
endmodule

// ----------------------------------------------------------------------------
// Transmit path (bit-clock domain).
// On a slot load the word comes from the FIFO or, on underrun, from the mute
// register. After an underrun in slot k the transmitter holds: only a load of
// slot k may take the next FIFO word, every other enabled slot is muted.
// bit_q / oe_q are prepared on the rising edge and copied to the pins on the
// following falling edge.
// ----------------------------------------------------------------------------
module gen_i2s_txpath (
    input  wire        bclk,
    input  wire        brst_n,
    input  wire        en,
    input  wire        lsbf,
    input  wire [4:0]  dwe_m1,     // effective data width - 1
    input  wire [31:0] mute,
    input  wire        nx_act,
    input  wire        nx_first,
    input  wire [2:0]  nx_slot,
    input  wire        tx_ok,
    input  wire [7:0]  mask,       // mask that applies to the slot being loaded
    input  wire        hold_clr,   // a new transmit mask comes into use now
    input  wire        fifo_avail,
    input  wire [31:0] fifo_data,
    input  wire        flush,
    output wire        fifo_pop,
    output wire        urun,
    output wire        hold,
    output wire [2:0]  hold_slot,
    output wire        sd_o,
    output wire        sd_oe
);
    reg [31:0] sh_q;
    reg [4:0]  cnt_q;              // data bits left after the one in bit_q
    reg        bit_q;
    reg        oe_q;
    reg        hold_q;
    reg [2:0]  hslot_q;
    reg        sd_o_q;
    reg        sd_oe_q;

    wire go       = nx_act & tx_ok;
    wire load     = go & nx_first;
    wire slot_en  = mask[nx_slot];
    wire hold_eff = hold_q & ~hold_clr;
    wire want     = load & slot_en & (~hold_eff | (nx_slot == hslot_q));
    wire have     = fifo_avail & ~flush;

    assign fifo_pop = want & have;
    assign urun     = want & ~have;

    wire [31:0] word      = fifo_pop ? fifo_data : mute;
    wire [4:0]  lsh       = 5'd31 - dwe_m1;
    wire [31:0] word_al   = word << lsh;
    wire        first_bit = lsbf ? word[0] : word_al[31];
    wire [31:0] sh_load   = lsbf ? {1'b0, word[31:1]} : {word_al[30:0], 1'b0};
    wire        next_bit  = lsbf ? sh_q[0] : sh_q[31];
    wire [31:0] sh_next   = lsbf ? {1'b0, sh_q[31:1]} : {sh_q[30:0], 1'b0};

    always @(posedge bclk or negedge brst_n) begin
        if (!brst_n) begin
            sh_q  <= 32'd0;
            cnt_q <= 5'd0;
            bit_q <= 1'b0;
            oe_q  <= 1'b0;
        end else if (!go) begin
            cnt_q <= 5'd0;
            bit_q <= 1'b0;
            oe_q  <= 1'b0;
        end else if (nx_first) begin
            if (slot_en) begin
                sh_q  <= sh_load;
                cnt_q <= dwe_m1;
                bit_q <= first_bit;
                oe_q  <= 1'b1;
            end else begin
                cnt_q <= 5'd0;
                bit_q <= 1'b0;
                oe_q  <= 1'b0;
            end
        end else if (oe_q) begin
            if (cnt_q != 5'd0) begin
                sh_q  <= sh_next;
                cnt_q <= cnt_q - 5'd1;
                bit_q <= next_bit;
            end else begin
                bit_q <= 1'b0;
            end
        end
    end

    always @(posedge bclk or negedge brst_n) begin
        if (!brst_n) begin
            hold_q  <= 1'b0;
            hslot_q <= 3'd0;
        end else if (!en) begin
            hold_q <= 1'b0;
        end else if (fifo_pop) begin
            hold_q <= 1'b0;
        end else if (urun) begin
            hold_q  <= 1'b1;
            hslot_q <= nx_slot;
        end else if (hold_clr) begin
            hold_q <= 1'b0;
        end
    end

    // output stage: the pins change on falling edges only
    always @(negedge bclk or negedge brst_n) begin
        if (!brst_n) begin
            sd_o_q  <= 1'b0;
            sd_oe_q <= 1'b0;
        end else begin
            sd_o_q  <= bit_q;
            sd_oe_q <= oe_q;
        end
    end

    assign hold      = hold_q;
    assign hold_slot = hslot_q;
    assign sd_o      = sd_o_q;
    assign sd_oe     = sd_oe_q;
endmodule

// ----------------------------------------------------------------------------
// Receive path (bit-clock domain).
// Bits are placed straight into their final position, so a word that is cut
// short (I2S, frame-sync change before the last bit) has zeros in the bits it
// never received. A word is handed to the FIFO at the edge that samples its
// last bit.
// ----------------------------------------------------------------------------
module gen_i2s_rxpath (
    input  wire        bclk,
    input  wire        brst_n,
    input  wire        i2s,
    input  wire        lsbf,
    input  wire [4:0]  dwe_m1,     // effective data width - 1
    input  wire        cu_act,
    input  wire        cu_first,
    input  wire [2:0]  cu_slot,
    input  wire        fs_change,
    input  wire [7:0]  mask,       // mask that applies to the bit sampled now
    input  wire        sd_i,
    input  wire        fifo_full,
    output wire        fifo_push,
    output wire [34:0] fifo_wdata,
    output wire        orun
);
    reg [31:0] acc_q;
    reg [4:0]  rem_q;              // bits still missing after the current one
    reg        busy_q;

    wire start = cu_act & cu_first & mask[cu_slot];
    wire cont  = cu_act & ~cu_first & busy_q;
    wire take  = start | cont;

    wire [4:0]  cur_rem  = start ? dwe_m1 : rem_q;
    wire [4:0]  bitpos   = lsbf ? (dwe_m1 - cur_rem) : cur_rem;
    wire [31:0] acc_base = start ? 32'd0 : acc_q;
    wire [31:0] acc_new  = acc_base | ({31'd0, sd_i} << bitpos);

    wire cut  = i2s & fs_change;
    wire done = take & ((cur_rem == 5'd0) | cut);

    assign fifo_push  = done & ~fifo_full;
    assign orun       = done & fifo_full;
    assign fifo_wdata = {cu_slot, acc_new};

    always @(posedge bclk or negedge brst_n) begin
        if (!brst_n) begin
            acc_q  <= 32'd0;
            rem_q  <= 5'd0;
            busy_q <= 1'b0;
        end else if (take & ~done) begin
            acc_q  <= acc_new;
            rem_q  <= cur_rem - 5'd1;
            busy_q <= 1'b1;
        end else begin
            busy_q <= 1'b0;
        end
    end
endmodule

// ----------------------------------------------------------------------------
// Handshake receiver: like gen_i2s_evsync, without a clear, and with the
// consumed toggle brought out so that the requester can tell when it is done.
// ----------------------------------------------------------------------------
module gen_i2s_hsk (
    input  wire clk,
    input  wire rst_n,
    input  wire tgl,
    output wire pulse,
    output wire ack
);
    reg s1_q;
    reg s2_q;
    reg s3_q;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            s1_q <= 1'b0;
            s2_q <= 1'b0;
            s3_q <= 1'b0;
        end else begin
            s1_q <= tgl;
            s2_q <= s1_q;
            s3_q <= s2_q;
        end
    end

    assign pulse = s2_q ^ s3_q;
    assign ack   = s3_q;
endmodule

// ----------------------------------------------------------------------------
// Top level: APB registers, interrupts, soft reset, and the two domains.
// ----------------------------------------------------------------------------
module gen_i2s (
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
    input  wire        bclk_i,
    input  wire        fs_i,
    input  wire        sd_i,
    output wire        sd_o,
    output wire        sd_oe
);
    // register word numbers (PADDR[11:2])
    localparam [9:0] A_CTRL     = 10'd0;
    localparam [9:0] A_FMT      = 10'd1;
    localparam [9:0] A_FRAME    = 10'd2;
    localparam [9:0] A_TXMASK   = 10'd3;
    localparam [9:0] A_RXMASK   = 10'd4;
    localparam [9:0] A_MUTE     = 10'd5;
    localparam [9:0] A_TXDATA   = 10'd6;
    localparam [9:0] A_RXDATA   = 10'd7;
    localparam [9:0] A_FIFOCTL  = 10'd8;
    localparam [9:0] A_FIFOSTAT = 10'd9;
    localparam [9:0] A_STATUS   = 10'd10;
    localparam [9:0] A_CLKDET   = 10'd11;
    localparam [9:0] A_IM       = 10'd12;
    localparam [9:0] A_RIS      = 10'd13;
    localparam [9:0] A_MIS      = 10'd14;
    localparam [9:0] A_IC       = 10'd15;
    localparam [9:0] A_SRST     = 10'd16;

    localparam [7:0] SRST_KEY   = 8'hA5;

    // ------------------------------------------------------------------
    // APB decode
    // ------------------------------------------------------------------
    wire       apb_acc = PSEL & PENABLE;
    wire       apb_wr  = apb_acc & PWRITE;
    wire       apb_rd  = apb_acc & ~PWRITE;
    wire [9:0] widx    = PADDR[11:2];

    wire wr_ctrl    = apb_wr & (widx == A_CTRL);
    wire wr_fmt     = apb_wr & (widx == A_FMT);
    wire wr_frame   = apb_wr & (widx == A_FRAME);
    wire wr_txmask  = apb_wr & (widx == A_TXMASK);
    wire wr_rxmask  = apb_wr & (widx == A_RXMASK);
    wire wr_mute    = apb_wr & (widx == A_MUTE);
    wire wr_txdata  = apb_wr & (widx == A_TXDATA);
    wire wr_fifoctl = apb_wr & (widx == A_FIFOCTL);
    wire wr_clkdet  = apb_wr & (widx == A_CLKDET);
    wire wr_im      = apb_wr & (widx == A_IM);
    wire wr_ic      = apb_wr & (widx == A_IC);
    wire wr_srst    = apb_wr & (widx == A_SRST);
    wire rd_rxdata  = apb_rd & (widx == A_RXDATA);

    // ------------------------------------------------------------------
    // PCLK-domain registers
    // ------------------------------------------------------------------
    reg        srst_q;             // soft reset, one PCLK cycle per trigger
    reg        ctrl_en_q;
    reg        ctrl_cden_q;
    reg        ctrl_autorst_q;
    reg        fmt_tdm_q;
    reg        fmt_fspol_q;
    reg        fmt_delay_q;
    reg        fmt_lsbf_q;
    reg [7:0]  flen_m1_q;
    reg [4:0]  slotw_m1_q;
    reg [4:0]  dw_m1_q;
    reg [2:0]  nslots_m1_q;
    reg [7:0]  txm_shadow_q;
    reg [7:0]  rxm_shadow_q;
    reg        txm_req_q;
    reg        rxm_req_q;
    reg [31:0] mute_q;
    reg [3:0]  txthr_q;
    reg [3:0]  rxthr_q;
    reg        txfl_req_q;
    reg [7:0]  cd_timeout_q;
    reg [10:0] im_q;
    reg [10:0] ris_q;

    // signals that come back from the bit-clock domain (PCLK copies)
    wire [24:0] stat_p;
    wire        brdy_p;
    wire        txm_ack_p;
    wire        rxm_ack_p;
    wire        txfl_ack_p;
    wire        p_urun;
    wire        p_orun;
    wire        p_early;
    wire        p_late;
    wire        p_miss;
    wire        p_sof;

    wire        act_p      = stat_p[0];
    wire        cfg_locked = ctrl_en_q | act_p;
    wire        txm_busy   = txm_req_q ^ txm_ack_p;
    wire        rxm_busy   = rxm_req_q ^ rxm_ack_p;
    wire        txfl_busy  = txfl_req_q ^ txfl_ack_p;

    // bit-clock-loss detector
    wire        cd_lost;
    wire        cd_lost_set;

    gen_i2s_clkdet u_clkdet (
        .pclk     (PCLK),
        .presetn  (PRESETn),
        .bclk_i   (bclk_i),
        .en       (ctrl_cden_q),
        .timeout  (cd_timeout_q),
        .lost     (cd_lost),
        .lost_set (cd_lost_set)
    );

    // soft reset
    wire srst_key = wr_srst & (PWDATA[7:0] == SRST_KEY);
    wire srst_go  = srst_key | (cd_lost_set & ctrl_autorst_q);

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            srst_q <= 1'b0;
        end else begin
            srst_q <= srst_go;
        end
    end

    // CTRL
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            ctrl_en_q      <= 1'b0;
            ctrl_cden_q    <= 1'b0;
            ctrl_autorst_q <= 1'b0;
        end else begin
            if (srst_q) begin
                ctrl_en_q <= 1'b0;
            end else if (wr_ctrl) begin
                ctrl_en_q <= PWDATA[0];
            end
            if (wr_ctrl) begin
                ctrl_cden_q    <= PWDATA[1];
                ctrl_autorst_q <= PWDATA[2];
            end
        end
    end

    // FMT and FRAME: writable only while the port is off in both domains
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            fmt_tdm_q   <= 1'b0;
            fmt_fspol_q <= 1'b0;
            fmt_delay_q <= 1'b1;
            fmt_lsbf_q  <= 1'b0;
            flen_m1_q   <= 8'd63;
            slotw_m1_q  <= 5'd31;
            dw_m1_q     <= 5'd15;
            nslots_m1_q <= 3'd1;
        end else begin
            if (wr_fmt & ~cfg_locked) begin
                fmt_tdm_q   <= PWDATA[0];
                fmt_fspol_q <= PWDATA[1];
                fmt_delay_q <= PWDATA[2];
                fmt_lsbf_q  <= PWDATA[3];
            end
            if (wr_frame & ~cfg_locked) begin
                flen_m1_q   <= PWDATA[7:0];
                slotw_m1_q  <= PWDATA[12:8];
                dw_m1_q     <= PWDATA[20:16];
                nslots_m1_q <= PWDATA[26:24];
            end
        end
    end

    // slot masks: APB-side registers and request toggles
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            txm_shadow_q <= 8'h03;
            rxm_shadow_q <= 8'h03;
            txm_req_q    <= 1'b0;
            rxm_req_q    <= 1'b0;
        end else if (srst_q) begin
            txm_shadow_q <= 8'h03;
            rxm_shadow_q <= 8'h03;
            txm_req_q    <= 1'b0;
            rxm_req_q    <= 1'b0;
        end else begin
            if (wr_txmask & ~txm_busy) begin
                txm_shadow_q <= PWDATA[7:0];
                txm_req_q    <= ~txm_req_q;
            end
            if (wr_rxmask & ~rxm_busy) begin
                rxm_shadow_q <= PWDATA[7:0];
                rxm_req_q    <= ~rxm_req_q;
            end
        end
    end

    // MUTE, thresholds, detector timeout, interrupt mask
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            mute_q       <= 32'd0;
            txthr_q      <= 4'd0;
            rxthr_q      <= 4'd1;
            cd_timeout_q <= 8'd32;
            im_q         <= 11'd0;
        end else begin
            if (wr_mute) begin
                mute_q <= PWDATA;
            end
            if (wr_fifoctl) begin
                txthr_q <= PWDATA[3:0];
                rxthr_q <= PWDATA[11:8];
            end
            if (wr_clkdet) begin
                cd_timeout_q <= PWDATA[7:0];
            end
            if (wr_im) begin
                im_q <= PWDATA[10:0];
            end
        end
    end

    // transmit flush request toggle
    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            txfl_req_q <= 1'b0;
        end else if (srst_q) begin
            txfl_req_q <= 1'b0;
        end else if (wr_fifoctl & PWDATA[16] & ~txfl_busy) begin
            txfl_req_q <= ~txfl_req_q;
        end
    end

    wire rx_flush = wr_fifoctl & PWDATA[17];

    // ------------------------------------------------------------------
    // Bit-clock domain reset: asynchronous assertion by PRESETn or by the
    // soft reset, release synchronized to bclk_i
    // ------------------------------------------------------------------
    wire brst_an = PRESETn & ~srst_q;
    wire brst_n;
    wire brst_rel;

    gen_i2s_rstsync u_brst (
        .clk      (bclk_i),
        .arst_n   (brst_an),
        .rst_n    (brst_n),
        .released (brst_rel)
    );

    // ------------------------------------------------------------------
    // PCLK -> bclk crossings
    // ------------------------------------------------------------------
    wire en_b;
    wire txm_cap;
    wire rxm_cap;
    wire txfl_exec;
    wire txm_ack_b;
    wire rxm_ack_b;
    wire txfl_ack_b;

    gen_i2s_sync #(.WIDTH(1), .RSTVAL(1'b0)) u_en_sync (
        .clk   (bclk_i),
        .rst_n (brst_n),
        .clr   (1'b0),
        .d     (ctrl_en_q),
        .q     (en_b)
    );

    gen_i2s_hsk u_txm_hsk (
        .clk   (bclk_i),
        .rst_n (brst_n),
        .tgl   (txm_req_q),
        .pulse (txm_cap),
        .ack   (txm_ack_b)
    );

    gen_i2s_hsk u_rxm_hsk (
        .clk   (bclk_i),
        .rst_n (brst_n),
        .tgl   (rxm_req_q),
        .pulse (rxm_cap),
        .ack   (rxm_ack_b)
    );

    gen_i2s_hsk u_txfl_hsk (
        .clk   (bclk_i),
        .rst_n (brst_n),
        .tgl   (txfl_req_q),
        .pulse (txfl_exec),
        .ack   (txfl_ack_b)
    );

    // ------------------------------------------------------------------
    // FIFOs
    // ------------------------------------------------------------------
    wire [3:0]  tx_level;
    wire        tx_full;
    wire        tx_empty;
    wire        tx_pop;
    wire [31:0] tx_rdata;
    wire        tx_avail;

    wire        rx_push;
    wire [34:0] rx_wdata;
    wire        rx_wfull;
    wire [34:0] rx_rdata;
    wire [3:0]  rx_level;
    wire        rx_full;
    wire        rx_empty;

    gen_i2s_txfifo u_txfifo (
        .pclk    (PCLK),
        .presetn (PRESETn),
        .clr     (srst_q),
        .push    (wr_txdata),
        .wdata   (PWDATA),
        .level   (tx_level),
        .full    (tx_full),
        .empty   (tx_empty),
        .bclk    (bclk_i),
        .brst_n  (brst_n),
        .pop     (tx_pop),
        .flush   (txfl_exec),
        .rdata   (tx_rdata),
        .avail   (tx_avail)
    );

    gen_i2s_rxfifo u_rxfifo (
        .bclk    (bclk_i),
        .brst_n  (brst_n),
        .push    (rx_push),
        .wdata   (rx_wdata),
        .wfull   (rx_wfull),
        .pclk    (PCLK),
        .presetn (PRESETn),
        .clr     (srst_q),
        .pop     (rd_rxdata),
        .flush   (rx_flush),
        .rdata   (rx_rdata),
        .level   (rx_level),
        .full    (rx_full),
        .empty   (rx_empty)
    );

    // ------------------------------------------------------------------
    // Bit-clock domain
    // ------------------------------------------------------------------
    wire       i2s_mode = ~fmt_tdm_q;
    wire       lsbf_eff = fmt_lsbf_q & fmt_tdm_q;
    // data width is limited to the slot width in TDM
    wire [4:0] dwe_m1   = (fmt_tdm_q & (dw_m1_q > slotw_m1_q)) ? slotw_m1_q : dw_m1_q;

    wire [1:0] sync_state;
    wire       f_sof;
    wire       f_early;
    wire       f_late;
    wire       f_miss;
    wire       fs_change;
    wire       fb_tx;
    wire       fb_any;
    wire       unpred;
    wire       tx_ok;
    wire       nx_act;
    wire       nx_first;
    wire [2:0] nx_slot;
    wire       cu_act;
    wire       cu_first;
    wire [2:0] cu_slot;

    gen_i2s_frame u_frame (
        .bclk       (bclk_i),
        .brst_n     (brst_n),
        .en         (en_b),
        .tdm        (fmt_tdm_q),
        .fspol      (fmt_fspol_q),
        .dly_cfg    (fmt_delay_q),
        .flen_m1    (flen_m1_q),
        .slotw_m1   (slotw_m1_q),
        .nslots_m1  (nslots_m1_q),
        .fs_i       (fs_i),
        .sync_state (sync_state),
        .sof        (f_sof),
        .early      (f_early),
        .late       (f_late),
        .miss       (f_miss),
        .fs_change  (fs_change),
        .fb_tx      (fb_tx),
        .fb_any     (fb_any),
        .unpred     (unpred),
        .tx_ok      (tx_ok),
        .nx_act     (nx_act),
        .nx_first   (nx_first),
        .nx_slot    (nx_slot),
        .cu_act     (cu_act),
        .cu_first   (cu_first),
        .cu_slot    (cu_slot)
    );

    wire [7:0] txm_act;
    wire [7:0] txm_nxt;
    wire       txm_pend;
    wire [7:0] rxm_act;
    wire [7:0] rxm_nxt;
    wire       rxm_pend;

    gen_i2s_maskreg u_txmask (
        .bclk   (bclk_i),
        .brst_n (brst_n),
        .en     (en_b),
        .cap    (txm_cap),
        .shadow (txm_shadow_q),
        .fb_any (fb_any),
        .act    (txm_act),
        .nxt    (txm_nxt),
        .pend   (txm_pend)
    );

    gen_i2s_maskreg u_rxmask (
        .bclk   (bclk_i),
        .brst_n (brst_n),
        .en     (en_b),
        .cap    (rxm_cap),
        .shadow (rxm_shadow_q),
        .fb_any (fb_any),
        .act    (rxm_act),
        .nxt    (rxm_nxt),
        .pend   (rxm_pend)
    );

    // A slot-0 load at a frame boundary already uses the mask that comes into
    // use at that boundary; so does the first receive bit of a delay-0 frame
    // that starts without prediction.
    wire [7:0] txm_sel  = (fb_tx & txm_pend) ? txm_nxt : txm_act;
    wire [7:0] rxm_sel  = (unpred & rxm_pend) ? rxm_nxt : rxm_act;
    wire       hold_clr = fb_any & txm_pend;

    wire       tx_urun;
    wire       tx_hold;
    wire [2:0] tx_hold_slot;

    gen_i2s_txpath u_txpath (
        .bclk       (bclk_i),
        .brst_n     (brst_n),
        .en         (en_b),
        .lsbf       (lsbf_eff),
        .dwe_m1     (dwe_m1),
        .mute       (mute_q),
        .nx_act     (nx_act),
        .nx_first   (nx_first),
        .nx_slot    (nx_slot),
        .tx_ok      (tx_ok),
        .mask       (txm_sel),
        .hold_clr   (hold_clr),
        .fifo_avail (tx_avail),
        .fifo_data  (tx_rdata),
        .flush      (txfl_exec),
        .fifo_pop   (tx_pop),
        .urun       (tx_urun),
        .hold       (tx_hold),
        .hold_slot  (tx_hold_slot),
        .sd_o       (sd_o),
        .sd_oe      (sd_oe)
    );

    wire rx_orun;

    gen_i2s_rxpath u_rxpath (
        .bclk       (bclk_i),
        .brst_n     (brst_n),
        .i2s        (i2s_mode),
        .lsbf       (lsbf_eff),
        .dwe_m1     (dwe_m1),
        .cu_act     (cu_act),
        .cu_first   (cu_first),
        .cu_slot    (cu_slot),
        .fs_change  (fs_change),
        .mask       (rxm_sel),
        .sd_i       (sd_i),
        .fifo_full  (rx_wfull),
        .fifo_push  (rx_push),
        .fifo_wdata (rx_wdata),
        .orun       (rx_orun)
    );

    // event toggles: one flip per event, picked up by PCLK
    reg urun_t_q;
    reg orun_t_q;
    reg early_t_q;
    reg late_t_q;
    reg miss_t_q;
    reg sof_t_q;

    always @(posedge bclk_i or negedge brst_n) begin
        if (!brst_n) begin
            urun_t_q  <= 1'b0;
            orun_t_q  <= 1'b0;
            early_t_q <= 1'b0;
            late_t_q  <= 1'b0;
            miss_t_q  <= 1'b0;
            sof_t_q   <= 1'b0;
        end else begin
            if (tx_urun) begin
                urun_t_q <= ~urun_t_q;
            end
            if (rx_orun) begin
                orun_t_q <= ~orun_t_q;
            end
            if (f_early) begin
                early_t_q <= ~early_t_q;
            end
            if (f_late) begin
                late_t_q <= ~late_t_q;
            end
            if (f_miss) begin
                miss_t_q <= ~miss_t_q;
            end
            if (f_sof) begin
                sof_t_q <= ~sof_t_q;
            end
        end
    end

    // ------------------------------------------------------------------
    // bclk -> PCLK crossings
    // ------------------------------------------------------------------
    wire [24:0] stat_b = {rxm_act, txm_act, rxm_pend, txm_pend,
                          tx_hold_slot, tx_hold, sync_state, en_b};

    gen_i2s_sync #(.WIDTH(25), .RSTVAL(25'h0060600)) u_stat_sync (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .clr   (srst_q),
        .d     (stat_b),
        .q     (stat_p)
    );

    gen_i2s_sync #(.WIDTH(1), .RSTVAL(1'b0)) u_brdy_sync (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .clr   (srst_q),
        .d     (brst_rel),
        .q     (brdy_p)
    );

    gen_i2s_sync #(.WIDTH(3), .RSTVAL(3'd0)) u_ack_sync (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .clr   (srst_q),
        .d     ({txfl_ack_b, rxm_ack_b, txm_ack_b}),
        .q     ({txfl_ack_p, rxm_ack_p, txm_ack_p})
    );

    gen_i2s_evsync u_ev_urun (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .clr   (srst_q),
        .tgl   (urun_t_q),
        .pulse (p_urun)
    );

    gen_i2s_evsync u_ev_orun (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .clr   (srst_q),
        .tgl   (orun_t_q),
        .pulse (p_orun)
    );

    gen_i2s_evsync u_ev_early (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .clr   (srst_q),
        .tgl   (early_t_q),
        .pulse (p_early)
    );

    gen_i2s_evsync u_ev_late (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .clr   (srst_q),
        .tgl   (late_t_q),
        .pulse (p_late)
    );

    gen_i2s_evsync u_ev_miss (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .clr   (srst_q),
        .tgl   (miss_t_q),
        .pulse (p_miss)
    );

    gen_i2s_evsync u_ev_sof (
        .clk   (PCLK),
        .rst_n (PRESETn),
        .clr   (srst_q),
        .tgl   (sof_t_q),
        .pulse (p_sof)
    );

    // ------------------------------------------------------------------
    // Interrupts
    // ------------------------------------------------------------------
    wire c_txlow  = (tx_level <= txthr_q);
    wire c_rxhigh = (rx_level >= rxthr_q);
    wire ev_txovf = wr_txdata & tx_full;
    wire ev_rxudf = rd_rxdata & rx_empty;

    wire [10:0] ris_set = {cd_lost_set, p_sof, p_miss, p_late, p_early,
                           ev_rxudf, ev_txovf, p_orun, p_urun, c_rxhigh, c_txlow};
    wire [10:0] ris_clr = wr_ic ? PWDATA[10:0] : 11'd0;
    wire [10:0] mis     = ris_q & im_q;

    always @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            ris_q <= 11'd0;
        end else begin
            ris_q <= (ris_q & ~ris_clr) | ris_set;
        end
    end

    assign IRQ = |mis;

    // ------------------------------------------------------------------
    // Read data
    // ------------------------------------------------------------------
    wire [31:0] rd_ctrl     = {29'd0, ctrl_autorst_q, ctrl_cden_q, ctrl_en_q};
    wire [31:0] rd_fmt      = {28'd0, fmt_lsbf_q, fmt_delay_q, fmt_fspol_q, fmt_tdm_q};
    wire [31:0] rd_frame    = {5'd0, nslots_m1_q, 3'd0, dw_m1_q, 3'd0, slotw_m1_q, flen_m1_q};
    wire [31:0] rd_rxd      = rx_empty ? 32'd0 : rx_rdata[31:0];
    wire [2:0]  rd_rxslot   = rx_empty ? 3'd0 : rx_rdata[34:32];
    wire [31:0] rd_fifoctl  = {20'd0, rxthr_q, 4'd0, txthr_q};
    wire [31:0] rd_fifostat = {13'd0, rd_rxslot, 2'd0, rx_empty, rx_full, rx_level,
                               2'd0, tx_empty, tx_full, tx_level};
    wire [31:0] rd_status   = {stat_p[24:17], stat_p[16:9], 2'd0, cd_lost, txfl_busy,
                               stat_p[8], stat_p[7], rxm_busy, txm_busy,
                               ~brdy_p, stat_p[6:4], stat_p[3], stat_p[2:1], stat_p[0]};

    reg [31:0] prdata_r;

    always @* begin
        case (widx)
            A_CTRL:     prdata_r = rd_ctrl;
            A_FMT:      prdata_r = rd_fmt;
            A_FRAME:    prdata_r = rd_frame;
            A_TXMASK:   prdata_r = {24'd0, txm_shadow_q};
            A_RXMASK:   prdata_r = {24'd0, rxm_shadow_q};
            A_MUTE:     prdata_r = mute_q;
            A_RXDATA:   prdata_r = rd_rxd;
            A_FIFOCTL:  prdata_r = rd_fifoctl;
            A_FIFOSTAT: prdata_r = rd_fifostat;
            A_STATUS:   prdata_r = rd_status;
            A_CLKDET:   prdata_r = {24'd0, cd_timeout_q};
            A_IM:       prdata_r = {21'd0, im_q};
            A_RIS:      prdata_r = {21'd0, ris_q};
            A_MIS:      prdata_r = {21'd0, mis};
            default:    prdata_r = 32'd0;
        endcase
    end

    assign PRDATA = prdata_r;
    assign PREADY = 1'b1;
endmodule
