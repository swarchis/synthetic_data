# Grader-owned clock constraint for nextpnr (--pre-pack). The grader writes the target in MHz; agents never see
# or supply this file.
ctx.addClock("{clock}", {mhz})
