#!/usr/bin/env bash
# Crash-fuzzing campaign. Spawns many parallel generation-based fuzzers across the
# host's cores, one shared crashes/ dir (dedup by signature filename). Survives
# logout (run under nohup). Each worker: our generator -> target -> classify crash.
set -u
DIR="$HOME/crashfuzz"
OUT="$DIR/runs"
DUR="${1:-36000}"        # seconds (default 10h)
W="${2:-24}"             # workers per (target,gen) combo
mkdir -p "$OUT/crashes"
cd "$DIR" || exit 1
have() { command -v "$1" >/dev/null 2>&1; }
pyhave() { python3 -c "import $1" >/dev/null 2>&1; }

launch() {  # target gen
  local t="$1" g="$2" i
  for i in $(seq 1 "$W"); do
    nohup python3 crashfuzz.py --target "$t" --gen "$g" --seconds "$DUR" \
      --out "$OUT" --seed $((RANDOM*31337+i)) --timeout 8 \
      >>"$OUT/log_${t}_${g}.txt" 2>&1 &
  done
  echo "launched $W x $t/$g"
}

# C compilers: deep constructs + our valid scriptsize-C, syntax-only and -O2
for cc in clang gcc; do
  if have $cc; then
    launch ${cc} c_deep
    launch ${cc} scriptsizec
    launch ${cc}_O2 c_deep
    launch ${cc}_O2 scriptsizec
  fi
done
# XML
have xmllint && { launch xmllint xml_deep; launch xmllint_huge xml_deep; }
# JSON
have jq && launch jq json_deep
# tar (GNU tar reading our tar bytes -- mostly errors, but cheap to try)
# reST
pyhave docutils && launch docutils rst_deep || \
  { python3 -m pip install --user -q docutils >/dev/null 2>&1 && pyhave docutils && launch docutils rst_deep; }

echo "campaign up on $(hostname): $(ls $OUT/log_*.txt 2>/dev/null | wc -l) combos; cores=$(nproc)"
