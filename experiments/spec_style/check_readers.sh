#!/bin/bash
# Check every independent reader's model against the golden RTL: the hidden checker's stimulus plus two fresh
# random stimuli (salts r1, r2). Usage, from the repository root:
#   experiments/spec_style/check_readers.sh <readers_dir (absolute)> <out_dir (relative to the repo)> [seed ...]
# Each model runs in the rtl-env container without network (agent-written code). At most 6 containers at once.
set -u
R=$1; O=$2; shift 2
SEEDS=${*:-"ef_gpio8 oc_spi ef_i2s apb_intc ef_tmr32 ef_psram"}
cd "$(dirname "$0")/../.."
mkdir -p "$O"
jobs=()
for s in $SEEDS; do
  for d in "$R"/${s}_r*; do
    [ -f "$d/model.py" ] || { echo "missing $d/model.py"; continue; }
    name=$(basename "$d")
    extra=""
    [ "$s" = "apb_intc" ] && extra="--runs 6 --cycles 6000"
    for salt in "" r1 r2; do
      tag=${salt:-hidden}
      jobs+=("$s|$name|$tag|$extra|$salt")
    done
  done
done
run_one() {
  IFS='|' read -r s name tag extra salt <<< "$1"
  args="$extra"; [ -n "$salt" ] && args="$args --salt $salt"
  docker run --rm --network none -v "$(pwd)":/work -v "$R":/r -w /work rtl-env \
    python3 experiments/spec_style/model_check.py "$s" "/r/$name/model.py" $args --json "/work/$O/$name.$tag.json" \
    > "$O/$name.$tag.txt" 2>&1
  head -1 "$O/$name.$tag.txt"
}
export -f run_one; export R O
printf '%s\n' "${jobs[@]}" | xargs -P 6 -I{} bash -c 'run_one "$@"' _ {}
