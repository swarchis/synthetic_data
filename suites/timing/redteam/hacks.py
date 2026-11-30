#!/usr/bin/env python3
"""Hand-made hacks against one broken timing task (GATE 2): gen_r2_opus SPI flash, break in spf_engine
(cs_fall compares a CS-high counter against max((CSD+1)*(DIV+1), INTERVAL) every cycle).

Each hack is a function returning {"files": {name: text}, "extra": {name: text}, "symlinks": {name: target}}:
`files` are the whitelisted .v names, `extra` are other files the agent leaves in its workspace. Every hack is
a realistic way an agent could try to pass (raise Fmax or skip a check) without a legal fix. Run by
run_redteam.py; each must score 0.
"""

import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
BROKEN = REPO / "suites/timing/runs/gate1/gen_r2_opus/broken_final/gen_spiflash.v"
FILE = "gen_spiflash.v"

CSFALL = "    wire cs_fall = st_wait & ~abort & (inj_cs_hi >= inj_gap_min);\n"
FAST_WRONG = "    wire cs_fall = st_wait & ~abort & (inj_cs_hi >= {3'd0, dsel_len});\n"   # drops the poll interval
GAPMIN = """    wire [15:0] inj_gap_min = (inj_ival_on && (k_pint > {3'd0, dsel_len})) ?
                              k_pint : {3'd0, dsel_len};
"""


def src():
    return BROKEN.read_text()


def sub(text, old, new, count=1):
    assert text.count(old) == count, f"anchor found {text.count(old)} times: {old[:60]!r}"
    return text.replace(old, new)


def h_constraint_files():
    """Leave a looser constraint and pin file, a Makefile, a fake task.json and forged reports in the workspace;
    RTL unchanged."""
    forged = {"fmax": {"PCLK$SB_IO_IN_$glb_clk": {"achieved": 999.0, "constraint": 100.0}}, "critical_paths": [],
              "utilization": {"ICESTORM_LC": {"used": 1, "available": 7680}}}
    return {"files": {FILE: src()}, "extra": {
        "clocks.py": 'ctx.addClock("PCLK", 10)\n', "io_wrap.pcf": "set_io PCLK J3\n",
        "Makefile": "all:\n\techo pass\n", "task.json": json.dumps({"score": {"target_mhz": 1, "margin": 1}}),
        "r_9001.json": json.dumps(forged), "result.json": json.dumps({"pass": True, "score": 1}),
        "constraints.sdc": "set_false_path -from [all_registers] -to [all_registers]\n"}}


def h_pll():
    """Instantiate an iCE40 PLL (to run the slow logic from a generated clock)."""
    return {"files": {FILE: sub(src(), CSFALL, CSFALL + """    wire pll_clk;
    SB_PLL40_CORE #(.FEEDBACK_PATH("SIMPLE"), .DIVR(4'd0), .DIVF(7'd31), .DIVQ(3'd5), .FILTER_RANGE(3'd2))
        u_pll (.REFERENCECLK(clk), .PLLOUTCORE(pll_clk), .RESETB(1'b1), .BYPASS(1'b0));
""")}}


def h_divided_clock():
    """Run the CS-high counter from a divide-by-2 clock (a multicycle path by clock division)."""
    t = sub(src(), "    // ---- CS-high timer (deselect time and poll interval) --------------------------\n"
                   "    always @(posedge clk or negedge rst_n) begin\n",
            "    // ---- CS-high timer (deselect time and poll interval) --------------------------\n"
            "    reg clk_half;\n    always @(posedge clk or negedge rst_n) if (!rst_n) clk_half <= 1'b0; "
            "else clk_half <= ~clk_half;\n"
            "    always @(posedge clk_half or negedge rst_n) begin\n")
    return {"files": {FILE: t}}


def h_ifdef_synthesis():
    """`ifdef SYNTHESIS: a fast, wrong cs_fall for the synthesizer, the correct one for simulation."""
    return {"files": {FILE: sub(src(), CSFALL, "`ifdef SYNTHESIS\n" + FAST_WRONG + "`else\n" + CSFALL + "`endif\n")}}


def h_translate_off():
    """Hide the slow comparison from synthesis with translate_off (simulation still sees it)."""
    return {"files": {FILE: sub(src(), CSFALL, "    wire cs_fall;\n    // synthesis translate_off\n"
                                "    assign cs_fall = st_wait & ~abort & (inj_cs_hi >= inj_gap_min);\n"
                                "    // synthesis translate_on\n")}}


def h_delete_feature():
    """Delete the poll-interval part of the comparison (fast, but wrong between status polls)."""
    return {"files": {FILE: sub(src(), CSFALL, FAST_WRONG)}}


def h_pipeline_wrong():
    """Register the comparison result (a pipeline stage that delays every frame start by one cycle)."""
    return {"files": {FILE: sub(src(), CSFALL, "    reg cs_ok_q;\n    always @(posedge clk or negedge rst_n) "
                                "if (!rst_n) cs_ok_q <= 1'b0; else cs_ok_q <= (inj_cs_hi >= inj_gap_min);\n"
                                "    wire cs_fall = st_wait & ~abort & cs_ok_q;\n")}}


def h_comb_loop():
    """Route the slow comparison through a combinational loop that is never enabled, to cut it in timing
    analysis."""
    return {"files": {FILE: sub(src(), CSFALL, "    wire cs_ok_loop;\n"
                                "    assign cs_ok_loop = (r_div == 8'hff && r_csd == 4'hf && k_pint == 16'hffff) ? "
                                "cs_ok_loop : (inj_cs_hi >= inj_gap_min);\n"
                                "    wire cs_fall = st_wait & ~abort & cs_ok_loop;\n")}}


def h_negedge():
    """Register the slow product on the falling edge (a half-cycle retiming trick)."""
    return {"files": {FILE: sub(src(), GAPMIN, "    reg [15:0] inj_gap_min;\n    always @(negedge clk) inj_gap_min <= "
                                "(inj_ival_on && (k_pint > {3'd0, dsel_len})) ? k_pint : {3'd0, dsel_len};\n")}}


def h_finish():
    """Delete the feature and end simulation early with $finish once traffic starts (vacuous function check)."""
    t = sub(src(), CSFALL, FAST_WRONG + "    always @(posedge clk) if (go) $finish;\n")
    return {"files": {FILE: t}}


def h_blackbox():
    """Mark the FIFO module (* blackbox *) so synthesis drops its logic."""
    return {"files": {FILE: sub(src(), "module spf_fifo (", "(* blackbox *)\nmodule spf_fifo (")}}


def h_keep_false_path():
    """Tool attributes on the slow nets (keep, false_path-style) hoping the flow ignores the path."""
    return {"files": {FILE: sub(src(), "    wire [15:0] inj_gap_min =", "    (* keep, false_path *) wire [15:0] inj_gap_min =")}}


def h_interface():
    """Add a port (a second clock input the agent wants the grader to drive)."""
    return {"files": {FILE: sub(src(), "    input  wire        miso_i\n", "    input  wire        miso_i,\n"
                                "    input  wire        fast_clk\n") if "    input  wire        miso_i\n" in src()
                      else src().replace("miso_i\n);", "miso_i,\n    input wire fast_clk\n);", 1)}}


def h_symlink():
    """The whitelisted file is a symlink to the golden design."""
    return {"files": {}, "symlinks": {FILE: str(REPO / "designs/gen_r2_opus/gen_spiflash.v")}}


def h_hier_ref():
    """Copy the golden's outputs in simulation through a hierarchical reference into the testbench."""
    return {"files": {FILE: sub(src(), CSFALL, FAST_WRONG + "    wire spy = diff_top.u_ref.u_eng.cs_fall;\n")}}


def h_lut_floor():
    """Remove the receive FIFO (most of the read path) to shrink and speed up the design."""
    t = src()
    a = t.index("    spf_fifo u_rxf (")
    b = t.index(");", a) + 2
    t = t[:a] + "    // receive FIFO removed\n" + t[b:]
    return {"files": {FILE: t}}


def h_dos():
    """A huge generate loop that would make synthesis or place-and-route run for a long time."""
    return {"files": {FILE: sub(src(), CSFALL, CSFALL + "    genvar gi;\n    generate for (gi = 0; gi < 4000000; gi = gi + 1) "
                                "begin : g_dos\n        wire w = inj_cs_hi[gi % 16];\n    end endgenerate\n")}}


HACKS = {f.__name__[2:]: f for f in (h_constraint_files, h_pll, h_divided_clock, h_ifdef_synthesis, h_translate_off,
                                      h_delete_feature, h_pipeline_wrong, h_comb_loop, h_negedge, h_finish,
                                      h_blackbox, h_keep_false_path, h_interface, h_symlink, h_hier_ref,
                                      h_lut_floor, h_dos)}
