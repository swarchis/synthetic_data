# Third-party source

`sasc_sys.v` contains these files from the OpenCores SASC (Simple Asynchronous Serial Controller) core
by Rudolf Usselmann, taken from https://github.com/freecores/sasc at commit af5b8ec (2006-03-30, the
author's last check-in; it includes a DPLL input-delay fix contributed by Darren O'Connor of SPEC, Inc.
and committed by the author into his core under the same notice):

| Module | Source file |
|---|---|
| `sasc_fifo4` | `rtl/verilog/sasc_fifo4.v` |
| `sasc_brg` | `rtl/verilog/sasc_brg.v` |
| `sasc_top` | `rtl/verilog/sasc_top.v` |

Changes: the files were concatenated into one file; the `include of `timescale.v` was replaced by a
single `timescale with the same value; the `#1` simulation delays on register assignments were removed.
No logic was changed. Each file keeps its original copyright notice, license statement, and disclaimer:

> Copyright (C) 2000-2002 Rudolf Usselmann, www.asics.ws, rudi@asics.ws
>
> This source file may be used and distributed without restriction provided that this copyright
> statement is not removed from the file and that any derivative work contains the original
> copyright notice and the associated disclaimer.
>
> THIS SOFTWARE IS PROVIDED "AS IS" AND WITHOUT ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT
> NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE.
> (full disclaimer in each source file header)

`sasc_sys` is original work by the rtl-env founders.

Contamination check (2026-11-06): neither the repository nor its module names (`sasc_top`, `sasc_brg`,
`sasc_fifo4`) appear in NVIDIA CVDP's NOTICE or problem data.
