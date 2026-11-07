"""Which readings of the prose FIFO sentences would make the RX FIFO 'full' at line 111?

Observed RX FIFO operations before line 111 (RTL monitor and spec model agree): write, read, write, read,
write, read, write, each in its own cycle (writes 160 cycles apart, each read one cycle after its write).

Flag-set readings:
  F1 literal  "becomes 1 on an edge with a write whose advanced write pointer would equal the read pointer"
  F2 name     the flag means "the write pointer wrapped from 3 to 0"
  F3 pre-adv  a write whose (not yet advanced) write pointer equals the read pointer
  F4 any      any write sets it
Clear readings: C1 literal ("otherwise a read clears it"), C2 sticky (reads never clear it).
Full readings:  U1 literal ("full when its pointers are equal and the flag is 1"), U2 flag alone.
"""
import itertools

OPS = ["W", "R", "W", "R", "W", "R", "W"]


def run(fset, fclr, full_rule):
    wp = rp = gb = 0
    for op in OPS:
        we, re = op == "W", op == "R"
        adv = (wp + 1) % 4
        setf = we and {"F1": adv == rp, "F2": wp == 3, "F3": wp == rp, "F4": True}[fset]
        if setf:
            gb = 1
        elif re and fclr == "C1":
            gb = 0
        if we:
            wp = adv
        if re:
            rp = (rp + 1) % 4
    full = (wp == rp and gb) if full_rule == "U1" else bool(gb)
    return wp, rp, gb, int(full)


print("reading        wp rp gb full")
for fset, fclr, fr in itertools.product(["F1", "F2", "F3", "F4"], ["C1", "C2"], ["U1", "U2"]):
    wp, rp, gb, full = run(fset, fclr, fr)
    print(f"{fset} {fclr} {fr}    {wp}  {rp}  {gb}  {full}{'   <- model expectation' if full else ''}")
