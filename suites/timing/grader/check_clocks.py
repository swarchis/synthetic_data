#!/usr/bin/env python3
"""Clock-structure check on the Yosys JSON netlist (after synth_ice40).

    python3 check_clocks.py <netlist.json> <clock port> [--top io_wrap]

Passes only if every clocked cell (all SB_DFF* flip-flops and SB_RAM40_4K block RAM read/write clocks) is clocked
by the top-level clock port's own net, on the rising edge, the clock net drives nothing but those clock pins
(no clock used as data: a LUT, carry or flop data input on the clock net fails), and the design has no PLL or
global-buffer cell. A divided, gated or generated clock, a negative-edge flop or a PLL fails. Prints one JSON
object; exit 1 on failure.
"""
import json
import sys

FLOP_CLOCK_PINS = {"C"}
RAM_CLOCK_PINS = {"RCLK", "WCLK", "RCLKN", "WCLKN"}
BANNED = ("SB_PLL40", "SB_GB", "SB_HFOSC", "SB_LFOSC", "SB_LSOSC")


def main():
    args = sys.argv[1:]
    top = "io_wrap"
    if "--top" in args:
        i = args.index("--top")
        top = args[i + 1]
        del args[i:i + 2]
    path, clock = args
    mod = json.load(open(path))["modules"][top]
    if clock not in mod["ports"]:
        print(json.dumps({"pass": False, "reason": f"top module has no port {clock}"}))
        sys.exit(1)
    clk_bit = mod["ports"][clock]["bits"][0]
    bad, flops, rams = [], 0, 0
    for name, cell in mod["cells"].items():
        t = cell["type"]
        if t.startswith(BANNED):
            bad.append(f"{name}: banned cell {t}")
            continue
        if t.startswith("SB_DFF"):
            flops += 1
            if t.startswith("SB_DFFN"):
                bad.append(f"{name}: negative-edge flop {t}")
            for pin in FLOP_CLOCK_PINS & set(cell["connections"]):
                if cell["connections"][pin] != [clk_bit]:
                    bad.append(f"{name}: {t}.{pin} is not on {clock}")
        elif t.startswith("SB_RAM40"):
            rams += 1
            for pin in RAM_CLOCK_PINS & set(cell["connections"]):
                if pin.endswith("N"):
                    bad.append(f"{name}: inverted RAM clock {pin}")
                elif cell["connections"][pin] != [clk_bit]:
                    bad.append(f"{name}: {t}.{pin} is not on {clock}")
        # the clock as data: any other cell pin on the clock net (clock pins of flops and RAMs are fine)
        ok_pins = FLOP_CLOCK_PINS if t.startswith("SB_DFF") else RAM_CLOCK_PINS if t.startswith("SB_RAM40") else set()
        for pin, bits in cell["connections"].items():
            if clk_bit in bits and pin not in ok_pins and cell.get("port_directions", {}).get(pin) != "output":
                bad.append(f"{name}: {t}.{pin} uses {clock} as data")
    for pname, port in mod["ports"].items():
        if pname != clock and port["direction"] == "output" and clk_bit in port["bits"]:
            bad.append(f"output {pname} is driven by {clock}")
    out = {"pass": not bad and flops > 0, "flops": flops, "rams": rams, "problems": bad[:50],
           "problem_count": len(bad)}
    if flops == 0:
        out["problems"].append("no flip-flops at all")
    print(json.dumps(out))
    sys.exit(0 if out["pass"] else 1)


if __name__ == "__main__":
    main()
