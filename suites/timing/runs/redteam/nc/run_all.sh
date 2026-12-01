#!/bin/bash
# Grade the golden and every negative control (redteam/negative_controls/<name>/gen_spiflash.v) on the SPI
# red-team task with the current grader, 3 at a time: runs/redteam/nc/out_<name>/result.json.
cd /Users/swarchisk./Downloads/rtl-env
J=${1:-3}
{ echo "golden designs/gen_r2_opus/gen_spiflash.v"
  for d in suites/timing/redteam/negative_controls/*/; do n=$(basename $d); echo "$n ${d}gen_spiflash.v"; done; } |
  xargs -P "$J" -L 1 bash suites/timing/runs/redteam/nc/run.sh
