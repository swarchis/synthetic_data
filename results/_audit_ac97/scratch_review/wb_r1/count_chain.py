"""Count, under the hidden checker's Wishbone stimulus (diff.json, no resets), how often a write starts in
the cycle right after the ACK cycle of an UNSELECTED write (one accepted via the back-to-back exception).
The handshake is evaluated with the spec's own formulas (identical to the RTL)."""
import json, sys, random
from pathlib import Path
sys.path.insert(0, "/work/scripts")
from drivers import WishboneDriver

cfg = json.loads(Path("/work/designs/oc_ac97/diff.json").read_text())
for run in range(4):
    rng = random.Random(f"chain-{run}")
    drv = WishboneDriver(cfg["wishbone"], rng)
    RD1 = RD2 = WR1 = WR2 = ack = 0
    prev_ack_cycle_unsel_write = False      # previous cycle was the ACK cycle of an unselected write
    in_xfer_start = None
    cur_start = 0
    chain_sel = chain_unsel = 0
    last = None
    for cyc in range(cfg["cycles"]):
        was_active = drv.active
        o = drv.step({"wb_ack_o": ack})
        c, s, we, a = o["wb_cyc_i"], o["wb_stb_i"], o["wb_we_i"], o["wb_addr_i"]
        sel = int((a >> 29) == 0)
        key = (c, s, we, a, o["wb_data_i"])
        starts = bool(c and s and not was_active)
        if starts and we and prev_ack_cycle_unsel_write:
            if sel: chain_sel += 1
            else: chain_unsel += 1
        RD = RD1 & (1 - RD2) & c & s & (1 - we)
        WR = WR1 & (1 - WR2) & c & s & we
        this_is_ack = ack == 1
        prev_ack_cycle_unsel_write = bool(this_is_ack and we and c and s and not sel)
        last_was_ack = this_is_ack
        nRD1 = (1 - RD2) & c & s & (1 - we) & sel
        nRD2 = RD & c & s & (1 - we)
        nWR1 = (1 - WR) & c & s & we & sel
        nWR2 = WR1 & c & s & we
        nack = (RD | WR) & c & s & (1 - ack)
        RD1, RD2, WR1, WR2, ack = nRD1, nRD2, nWR1, nWR2, nack
        last = key
    print(f"run {run}: writes starting right after an unselected write's ACK cycle: "
          f"selected {chain_sel}, unselected {chain_unsel}")
