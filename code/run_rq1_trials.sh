#!/bin/bash
# RQ1 multi-trial: 10 independent seeds at the paper's 20s protocol, then
# aggregate to mean +/- spread (+ k-path MWU/A12). Self-sequences: waits for the
# in-flight smoke rq1_run.py to exit before starting, so no CPU/Fandango contention.
cd /Users/damorim/removeme/grammar-based-randoop/pilot || exit 1

echo "=== waiting for any in-flight rq1_run.py (smoke) to finish $(date) ==="
# only our own trials should match once the smoke is gone; this loop guards the start
while pgrep -f "rq1_run.py" >/dev/null 2>&1; do sleep 5; done
echo "=== starting 10 trials $(date) ==="

for K in 0 1 2 3 4 5 6 7 8 9; do
  echo "=== TRIAL seed=$K  $(date) ==="
  RQ1_BUDGET=20 RQ1_SEED=$K RQ1_OUT="rq1_seed${K}.json" python3 rq1_run.py >"rq1_seed${K}.log" 2>&1
  echo "    done seed=$K (exit $?)  -> rq1_seed${K}.json"
done

echo "=== AGGREGATE  $(date) ==="
python3 rq1_aggregate.py rq1_seed*.json
echo "=== ALL DONE  $(date) ==="
