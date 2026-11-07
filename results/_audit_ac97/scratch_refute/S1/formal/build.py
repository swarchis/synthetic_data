"""Build a yosys miter of ac97_rst from two design files (text of the module taken verbatim,
only renamed and given two extra outputs exposing cnt and ps_cnt)."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def extract(path, suffix):
    lines = Path(path).read_text().splitlines()
    defines = [l for l in lines if l.lstrip().startswith("`define")]
    start = next(i for i, l in enumerate(lines) if l.startswith("module ac97_rst("))
    end = next(i for i in range(start, len(lines)) if lines[i].startswith("endmodule"))
    mod = lines[start:end + 1]
    assert mod[0] == "module ac97_rst(clk, rst, rst_force, ps_ce, ac97_rst_);", mod[0]
    mod[0] = f"module ac97_rst_{suffix}(clk, rst, rst_force, ps_ce, ac97_rst_, cnt_o, ps_cnt_o);"
    mod[-1:-1] = ["output [2:0] cnt_o; output [5:0] ps_cnt_o;",
                  "assign cnt_o = cnt; assign ps_cnt_o = ps_cnt;"]
    return "\n".join(defines + mod) + "\n"


MITER = """
module miter_{kind}(input clk, input rst, input rst_force);
  wire ps_g, r_g, ps_m, r_m;
  wire [2:0] c_g, c_m;
  wire [5:0] p_g, p_m;
  ac97_rst_g g(.clk(clk), .rst(rst), .rst_force(rst_force), .ps_ce(ps_g), .ac97_rst_(r_g), .cnt_o(c_g), .ps_cnt_o(p_g));
  ac97_rst_m m(.clk(clk), .rst(rst), .rst_force(rst_force), .ps_ce(ps_m), .ac97_rst_(r_m), .cnt_o(c_m), .ps_cnt_o(p_m));
  always @* begin
    assert (ps_g == ps_m);
    assert (r_g == r_m);
    {inv}
  end
endmodule
"""

if __name__ == "__main__":
    golden, mutant, tag = sys.argv[1], sys.argv[2], sys.argv[3]
    d = HERE / tag
    d.mkdir(exist_ok=True)
    (d / "rst_g.v").write_text(extract(golden, "g"))
    (d / "rst_m.v").write_text(extract(mutant, "m"))
    (d / "miter.v").write_text(
        MITER.format(kind="inv", inv="assert ((p_g == p_m) && (c_m == (3'd0 - c_g)));")
        + MITER.format(kind="out", inv=""))
    print("built", d)
