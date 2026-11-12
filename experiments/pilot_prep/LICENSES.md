# Licenses and sources of every design

Recorded from each design's `meta.json`, `LICENSE` and `NOTICE.md` files and the header comments of its
Verilog file (checked 2026-11-11). This file flags questions; it does not decide them.

Legend for the last column: **own** = written in-house, no third-party terms; **ok + conditions** = the
third-party license allows handing the source to a customer if its conditions are met; **FLAG** = needs a
decision before the source goes to a customer.

## Practice designs (the customer would get the source)

| Design | Source | License as recorded | Evidence | Hand-off |
|---|---|---|---|---|
| alu, counter, edge_detector, fifo, priority_encoder, pwm, rr_arbiter, shift_reg, traffic_light, uart_tx | written in-house | "owned by rtl-env founders" | meta.json; no header in the .v files | own (see flag A) |
| ef_gpio8 | github.com/efabless/EF_GPIO8 @ 3896b56 + EF_IP_UTIL @ a2b3fb6 | Apache-2.0 (Efabless Corp.) | LICENSE (full Apache text), NOTICE.md, 3 Apache headers in EF_GPIO8_APB.v | ok + conditions (flag B) |
| ef_i2s | github.com/efabless/EF_I2S @ d335705 + EF_IP_UTIL @ a2b3fb6 | Apache-2.0 (Efabless Corp.) | LICENSE, NOTICE.md, Apache headers in EF_I2S_APB.v | ok + conditions (flag B) |
| oc_spi | OpenCores simple_spi (github.com/freecores/simple_spi @ 61c39a5), Richard Herveille and Rudolf Usselmann | authors' permissive notice | NOTICE.md; notice and disclaimer in each module header | ok + conditions (flag C) |
| oc_aes | OpenCores aes_core (github.com/freecores/aes_core @ 0d81d6e), Rudolf Usselmann, plus in-house top `aes_unit` | authors' permissive notice; top is ours | NOTICE.md; 20 copyright lines in aes_unit.v | ok + conditions (flag C); top: own (flag A) |
| oc_sasc | OpenCores SASC (github.com/freecores/sasc @ af5b8ec), Rudolf Usselmann, plus in-house top `sasc_sys` | authors' permissive notice; top is ours | NOTICE.md (also notes a DPLL fix by a third party, committed by the author under the same notice) | ok + conditions (flag C); top: own (flag A) |

The OpenCores notice says the file may be used and distributed without restriction as long as the copyright
statement stays in the file and any derivative work keeps the original notice and disclaimer.

Checked: every non-golden Verilog file in the practice designs' task folders (buggy, incomplete and
header-only versions; 629 files) keeps all of its golden file's copyright and license lines.

No design in `designs/` mentions the GPL or LGPL (searched every file).

## Held-out designs (the customer gets only the spec and module header, never the source)

| Design | Source | License as recorded | Evidence |
|---|---|---|---|
| ef_uart | github.com/efabless/EF_UART @ 793ec5a + EF_IP_UTIL @ a2b3fb6 | Apache-2.0 (Efabless Corp.) | LICENSE, NOTICE.md, headers |
| ef_tmr32 | github.com/efabless/EF_TMR32 @ 767f7b0 + EF_IP_UTIL @ a2b3fb6 | Apache-2.0 (Efabless Corp.) | LICENSE, NOTICE.md, headers |
| ef_psram | github.com/efabless/EF_PSRAM_CTRL @ 87dbffb | Apache-2.0 (Efabless Corp.) | LICENSE, NOTICE.md, headers |
| oc_i2c | OpenCores I2C (github.com/freecores/i2c @ dba90b2), Richard Herveille, plus in-house target and top | authors' permissive notice; target and top are ours | NOTICE.md, headers |
| oc_ac97 | OpenCores AC'97 (github.com/freecores/ac97 @ a47e1fd), Rudolf Usselmann | authors' permissive notice | NOTICE.md, headers |
| oc_fpu | OpenCores FPU (github.com/freecores/fpu @ 99ed52c), Rudolf Usselmann | authors' permissive notice | NOTICE.md, headers |
| apb_intc | written in-house | "owned by rtl-env founders" | meta.json |
| gen_r1_fable, gen_r1_opus, gen_r2_fable, gen_r2_opus, gen_r3_fable, gen_r3_opus | written for us by Claude Fable 5.2 / Opus 5.5 (experiments/gen_designs) | inconsistent, see flag D | meta.json only; no LICENSE file, no header |

Specs (`spec.md`), our tests (`test_*.py`, `diff.json`, `configs.json`), task metadata and the scripts are our own
work, covered by the repository's proprietary `LICENSE`.

## Flags

**A. Our own material needs terms before it leaves.** The repository `LICENSE` says everything not third-party is
proprietary and grants no license. The practice package would hand over our in-house designs (10 small ones plus
the `aes_unit` and `sasc_sys` tops), our specs, our hidden tests and our grading scripts. That is a business
decision, and the package needs a terms or license file that says what ChipNexus may do with it (for example,
evaluation for the pilot only). Not written tonight.

**B. Apache-2.0 asks that changed files say they were changed.** For ef_gpio8 and ef_i2s, Apache-2.0 allows
redistribution if we include the license, keep the NOTICE file, keep the headers, and give modified files
"prominent notices stating that You changed the files". The golden files are concatenations without logic changes
(the NOTICE.md says so). But the task folders also hold **buggy versions with an injected bug**. ef_gpio8's carry
no notice that they were changed, and ef_i2s's are worse: they keep our header line saying the logic is unchanged,
which is false for those copies (the same line is in the oc_spi and oc_aes buggy versions, under their OpenCores
notices). Options: add a one-line "modified by rtl-env: injected bug" comment to each shipped buggy file, or rely
on a package-level notice (the practice README says the task files are changed copies). Whether a package-level
notice is enough is a legal question.

**B2. ef_i2s lost part of an upstream header.** ef_gpio8, ef_tmr32 and ef_uart keep the EF_IP_UTIL file's
"Copyright 2024 Efabless Corp." Apache header; ef_i2s has only a one-line "from EF_IP_UTIL (Apache-2.0)" marker
for those modules, and its NOTICE.md lists only the 2023 copyright. Restoring the original header block in
designs/ef_i2s would fix it (a change to an existing design file, not made tonight).

**B3. A credit is narrower than the file header.** oc_spi's NOTICE.md and meta.json credit fifo4.v to Richard
Herveille; the file's own header names Rudolf Usselmann and Richard Herveille. The in-file notice, which is what
the license requires, is intact.

**C. OpenCores notices must stay in every copy.** Already true for all files checked (above). Any tool that
rewrites the shipped files (stripping comments, for example) would break this.

**D. AI-written designs have inconsistent license labels.** Three `meta.json` files say "Apache-2.0"
(gen_r1_fable, gen_r1_opus, gen_r3_opus) and three say "original work, no third-party code" (gen_r2_fable,
gen_r2_opus, gen_r3_fable). The labels were written by the generating model; none of the files has a license header
or `LICENSE` file. They are held-out, so nothing is handed over in the pilot, but the labels should be made
consistent (for example "owned by rtl-env founders") before these designs are ever shared. Whether the designs could
reproduce someone else's code was not checked.

**E. Tools in the Docker image keep their own licenses.** The practice package ships our `Dockerfile`, which
installs Icarus Verilog, Verilator, Yosys, cocotb and pytest from Ubuntu and PyPI when the customer builds it. We
do not redistribute those binaries.
