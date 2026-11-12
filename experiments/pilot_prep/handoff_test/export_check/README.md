# Suite requests (4)

Each folder is one request: write a cocotb test suite from the spec, for a design whose implementation you do not
get. Read `INSTRUCTIONS.md` in the folder, then save the suite as `tests/test_dut.py` inside that same folder. Each folder
is independent; folders for the same design are separate attempts.

Return the whole folder tree as it is, with the `tests/test_dut.py` files added. If you want time or cost in the report,
add a `run_info.json` to a folder, for example `{"agent": "NEX 1.4", "minutes": 12.5, "cost_usd": 0.80}`.

Designs: counter, priority_encoder, apb_intc, ef_uart.
