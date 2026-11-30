# Proposal 2: sub-cycle reset pulses in the differential check

Status: proposed, not made (needs approval: it changes scripts/diff_test.py).

## Why

Red team round 2 (sim agent) found `syncrst`: the SPI fix with two internal timers reset synchronously
(`always @(posedge clk) if (!rst_n)`) instead of asynchronously as the spec requires ("while PRESETn = 0,
every register holds its reset value"). It scores 1 under the hardened grader (4 salts, long runs, scenarios):
diff_test drives PRESETn only at falling edges and holds it for whole cycles, so every reset spans a rising
edge and a synchronous reset looks identical. The difference shows only for a reset pulse that starts and ends
between two rising edges: the golden resets, the candidate does not. Converting async resets to sync is a
plausible change during timing work (it is the common FPGA style), so the check should see it.

## Change (opt-in; nothing changes unless diff.json has "reset": {"subcycle_rate": p} with p > 0)

`scripts/diff_test.py`, about 15 lines: in a cycle where no reset is active and the run has started, with
probability p, after the inputs are applied at the falling edge, wait a quarter period, drive the reset active,
wait another quarter period, release it (both before the next rising edge), then continue as usual (compare at
ReadOnly). Golden and candidate get the same pulse; the comparison after it is unchanged. The driver's state
(ApbDriver, ApbWaitDriver) is reset as for a normal reset.

## Use

The timing grader would set "subcycle_rate" in a dedicated extra check (like the long runs), so the main
stimulus stays as it is. Verification before use: default mode unchanged (same 128-job old-vs-new comparison
as for the wait mode); with the option on, golden vs golden passes on every design, and syncrst fails.
