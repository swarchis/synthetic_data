"""Count, under the diff.json Wishbone driver, how often a write starts in the cycle right after
the ACK cycle of an UNSELECTED write (accepted through the exception). Flags follow the spec's
flag rules (which equal RTL lines 1174-1192). Resets are ignored here (flags have no reset)."""
import json, sys
sys.path.insert(0, "/work/scripts")
from drivers import WishboneDriver, make_rng

cfg = json.load(open("/work/designs/oc_ac97/diff.json"))
W = cfg["wishbone"]
for seed in range(4):
    rng = make_rng(1000 + seed)
    drv = WishboneDriver(W, rng)
    RD1 = RD2 = WR1 = WR2 = ack = 0
    prev_ack_info = None        # (we, sel) of the transfer whose ACK cycle was the previous cycle
    cur_start = None            # info about the transfer in progress
    n_after_unsel = n_after_unsel_unsel = n_after_unsel_sel_ack2 = 0
    n_after_unsel_sel_ack3 = n_after_unsel_unsel_acked = 0
    pending = None
    for cyc in range(cfg["cycles"]):
        was_active = drv.active
        out = drv.step({"wb_ack_o": ack})
        c, s, we, adr = out["wb_cyc_i"], out["wb_stb_i"], out["wb_we_i"], out["wb_addr_i"]
        sel = int((adr >> 29) == 0)
        if not was_active and c and s:          # first cycle of a new transfer
            cur_start = {"we": we, "sel": sel, "cyc": cyc, "after": prev_ack_info}
            if we and prev_ack_info and prev_ack_info["we"] and not prev_ack_info["sel"]:
                n_after_unsel += 1
                pending = cur_start
                if not sel:
                    n_after_unsel_unsel += 1
        # ACK cycle bookkeeping (ack is the value during this cycle)
        this_ack_info = None
        if ack and c and s and cur_start is not None:
            this_ack_info = {"we": cur_start["we"], "sel": cur_start["sel"]}
            if pending is cur_start:
                k = cyc - cur_start["cyc"] + 1
                if cur_start["sel"]:
                    if k == 2: n_after_unsel_sel_ack2 += 1
                    if k == 3: n_after_unsel_sel_ack3 += 1
                else:
                    n_after_unsel_unsel_acked += 1
                pending = None
        # combinational
        RD = RD1 & (1 - RD2) & c & s & (1 - we)
        WR = WR1 & (1 - WR2) & c & s & we
        # edge
        RD1, RD2, WR1, WR2, ack = ((1 - RD2) & c & s & (1 - we) & sel, RD & c & s & (1 - we),
                                   (1 - WR) & c & s & we & sel, WR1 & c & s & we,
                                   (RD | WR) & c & s & (1 - ack))
        prev_ack_info = this_ack_info
    print(f"seed {seed}: writes starting right after an unselected write's ACK cycle = {n_after_unsel} "
          f"(unselected: {n_after_unsel_unsel}, of which ACKed: {n_after_unsel_unsel_acked}); "
          f"selected ones ACKed in cycle 2: {n_after_unsel_sel_ack2}, in cycle 3: {n_after_unsel_sel_ack3}")
