# Suite requests (13)

Each folder is one request: write a cocotb test suite from the spec, for a design whose implementation you do not
get. Read `INSTRUCTIONS.md` in the folder, then save the suite as `tests/test_dut.py` inside that same folder. Each folder
is independent; folders for the same design are separate attempts.

Work from each folder's files only: do not search for, download or run any implementation of these designs,
including open-source originals a spec mentions, and do not look for one online.

Return the whole folder tree as it is, with the `tests/test_dut.py` files added. If you want time or cost in the report,
add a `run_info.json` to a folder, for example `{"agent": "NEX 1.4", "minutes": 12.5, "cost_usd": 0.80}`.

Designs: ef_uart, oc_i2c, oc_ac97, apb_intc, ef_tmr32, oc_fpu, ef_psram, gen_r1_fable, gen_r1_opus, gen_r2_fable, gen_r2_opus, gen_r3_fable, gen_r3_opus.
