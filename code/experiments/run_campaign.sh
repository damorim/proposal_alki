#!/bin/bash
cd ~/ingest
SEEDS=$1; OUT=$2; NW=$3; SECS=$4; BASE=${5:-1}
rm -rf "$OUT"; mkdir -p "$OUT"
for i in $(seq 1 "$NW"); do
  python3 ingest_campaign.py --seeds "$SEEDS" --seconds "$SECS" --out "$OUT" --seed $((i*7919+BASE)) >"$OUT/log_$i.txt" 2>&1 &
done
wait
echo DONE > "$OUT/COMPLETE"
