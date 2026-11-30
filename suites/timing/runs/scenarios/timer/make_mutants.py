"""Builds the counter-narrowing mutants of the two timer goldens (run from the repo root)."""
from pathlib import Path

def mutate(src, dst, subs):
    s = Path(src).read_text()
    for old, new, n in subs:
        c = s.count(old)
        assert c == n, (dst, old, c, n)
        s = s.replace(old, new)
    Path(dst).write_text(s)
    print("wrote", dst)

O = "designs/gen_r3_opus/gen_timer.v"
F = "designs/gen_r3_fable/gen_timer.v"
R = "suites/timing/runs/scenarios/timer"

# opus: 16-bit prescaler counter clamped to 13 bits (wraps at 8192, so an active prescaler >= 8192 never matches)
mutate(O, f"{R}/gen_r3_opus/mutants/m_psc13.v", [
    ("psc_cnt <= tick ? 16'd0 : (psc_cnt + 16'd1);", "psc_cnt <= tick ? 16'd0 : {3'd0, psc_cnt[12:0] + 13'd1};", 1)])
# opus: 32-bit counter adder narrowed to 16 bits (upper half changes only by loads, no carry/borrow out of bit 15)
mutate(O, f"{R}/gen_r3_opus/mutants/m_cnt16.v", [
    ("(cnt + 32'd1)", "{cnt[31:16], cnt[15:0] + 16'd1}", 2),
    ("(cnt - 32'd1)", "{cnt[31:16], cnt[15:0] - 16'd1}", 3)])

# fable (two internal copies, both mutated the same way so the outputs stay defined)
mutate(F, f"{R}/gen_r3_fable/mutants/m_psc13.v", [
    ("psc_cnt <= psc_cnt + 16'd1;", "psc_cnt <= {3'd0, psc_cnt[12:0] + 13'd1};", 1),
    ("(pcnt + 16'd1)", "{3'd0, pcnt[12:0] + 13'd1}", 1)])
mutate(F, f"{R}/gen_r3_fable/mutants/m_wdc9.v", [
    ("wdc <= wdc + 10'd1;", "wdc <= {1'b0, wdc[8:0] + 9'd1};", 1),
    ("(wdc + 10'd1)", "{1'b0, wdc[8:0] + 9'd1}", 1)])
mutate(F, f"{R}/gen_r3_fable/mutants/m_cnt16.v", [
    ("cnt_step = cnt + 32'd1;", "cnt_step = {cnt[31:16], cnt[15:0] + 16'd1};", 1),
    ("cnt_step = cnt - 32'd1;", "cnt_step = {cnt[31:16], cnt[15:0] - 16'd1};", 1),
    ("(cnt + 32'd1)", "{cnt[31:16], cnt[15:0] + 16'd1}", 1),
    ("(cnt - 32'd1)", "{cnt[31:16], cnt[15:0] - 16'd1}", 3)])

# opus: channel compare narrowed to 16 bits (all four channels share the module)
mutate(O, f"{R}/gen_r3_opus/mutants/m_cmp16.v", [
    ("(cnt == ccr_use)", "(cnt[15:0] == ccr_use[15:0])", 1)])
# opus: channel compare without bit 31 (the narrowest change the scenario has to catch)
mutate(O, f"{R}/gen_r3_opus/mutants/m_cmp31.v", [
    ("(cnt == ccr_use)", "(cnt[30:0] == ccr_use[30:0])", 1)])

# fable: channel compare narrowed to 24 bits (the normal data lists set CCR bits up to 22, so 16 bits is caught there)
mutate(F, f"{R}/gen_r3_fable/mutants/m_cmp24.v", [
    ("(cnt == cmp_val)", "(cnt[23:0] == cmp_val[23:0])", 1),
    ("(cnt == cv)", "(cnt[23:0] == cv[23:0])", 1)])
# fable: overflow compare (CNT == ARR_A) narrowed to 24 bits
mutate(F, f"{R}/gen_r3_fable/mutants/m_ovf24.v", [
    ("(cnt == arr_act)", "(cnt[23:0] == arr_act[23:0])", 1),
    ("(cnt == arra)", "(cnt[23:0] == arra[23:0])", 2)])

# 15-bit prescaler counters: the mildest narrowing psc_65535 has to catch
mutate(O, f"{R}/gen_r3_opus/mutants/m_psc15.v", [
    ("psc_cnt <= tick ? 16'd0 : (psc_cnt + 16'd1);", "psc_cnt <= tick ? 16'd0 : {1'd0, psc_cnt[14:0] + 15'd1};", 1)])
mutate(F, f"{R}/gen_r3_fable/mutants/m_psc15.v", [
    ("psc_cnt <= psc_cnt + 16'd1;", "psc_cnt <= {1'd0, psc_cnt[14:0] + 15'd1};", 1),
    ("(pcnt + 16'd1)", "{1'd0, pcnt[14:0] + 15'd1}", 1)])
