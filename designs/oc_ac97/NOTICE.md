# Third-party source

`ac97_top.v` contains the OpenCores WISHBONE AC'97 Controller by Rudolf Usselmann, taken from
https://github.com/freecores/ac97 at commit a47e1fd (2002-11-14, the author's last check-in), directory
`rtl/verilog`: `ac97_defines.v`, `ac97_sout.v`, `ac97_sin.v`, `ac97_soc.v`, `ac97_out_fifo.v`,
`ac97_in_fifo.v`, `ac97_wb_if.v`, `ac97_rf.v`, `ac97_prc.v`, `ac97_fifo_ctrl.v`, `ac97_cra.v`,
`ac97_dma_if.v`, `ac97_dma_req.v`, `ac97_int.v`, `ac97_rst.v`, `ac97_top.v`.

Changes: the files were concatenated into one file (each keeps its original header); the `include
lines were removed and `ac97_defines.v`'s macro definitions appear once, at the top; a single
`timescale with the original value was kept; the `#1` simulation delays on register assignments were
removed. The core's configuration `ifdef`s were resolved for the configuration used here (all channels
enabled: `AC97_CENTER`, `AC97_SURROUND`, `AC97_LFE`, `AC97_SIN`, `AC97_MICIN`; 4-word FIFOs:
`AC97_IN_FIFO_DEPTH_4`, `AC97_OUT_FIFO_DEPTH_4`), so the 8- and 16-word FIFO variants and the
disabled-channel alternatives are not included. The file is wrapped in `begin_keywords "1364-2005"`
so that the original Verilog-2005 code (which uses `int` as a port name) compiles under
SystemVerilog-mode tools. No logic was changed. Each file keeps its original copyright notice, license
statement, and disclaimer:

> Copyright (C) 2000-2002 Rudolf Usselmann, www.asics.ws, rudi@asics.ws
>
> This source file may be used and distributed without restriction provided that this copyright
> statement is not removed from the file and that any derivative work contains the original
> copyright notice and the associated disclaimer.
>
> THIS SOFTWARE IS PROVIDED "AS IS" AND WITHOUT ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT
> NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE.
> (full disclaimer in each source file header)

Contamination check (2026-11-06): neither the repository nor its module names (`ac97_*`) appear in
NVIDIA CVDP's NOTICE or problem data.
