#!/bin/bash
# scriptsize-C multi-seed: 10 seeds at the paper's 60s/arm budget via phase1_compare.py
# (arm_ours is seeded; Fandango varies naturally; ISLa deterministic). Resolves the
# provenance question: what is Alki's TRUE k-path (compute_coverage) across seeds on
# the same config that yields 234/s and mean-len 68.9.
cd /Users/damorim/removeme/grammar-based-randoop/pilot || exit 1
echo "=== scriptsize-C 10 seeds starting $(date) ==="
for K in 0 1 2 3 4 5 6 7 8 9; do
  echo "=== SC seed=$K  $(date) ==="
  python3 phase1_compare.py --seconds 60 --seed "$K" --out "phase1_sc${K}.json" >"phase1_sc${K}.log" 2>&1
  echo "    done seed=$K (exit $?) -> phase1_sc${K}.json"
done
echo "=== SC aggregate $(date) ==="
python3 - <<'PY'
import json, glob, statistics
rows={}
for p in sorted(glob.glob("phase1_sc[0-9].json")):
    for r in json.load(open(p)):
        rows.setdefault(r["arm"],{"cov":[],"vps":[],"vpct":[],"len":[]})
        rows[r["arm"]]["cov"].append(r.get("coverage"))
        rows[r["arm"]]["vps"].append(r.get("gen_per_s"))
        rows[r["arm"]]["vpct"].append(r.get("valid_pct"))
        rows[r["arm"]]["len"].append(r.get("mean_len"))
def ms(xs):
    xs=[x for x in xs if isinstance(x,(int,float))]
    return (statistics.mean(xs), min(xs), max(xs), len(xs)) if xs else (None,)*4
print(f"\n{'arm':10} {'gen/s mean[min-max]':>26} {'valid% mean':>12} {'kpath mean[min-max]':>26} {'len':>8}")
for arm in ("ours","fandango","isla"):
    if arm not in rows: continue
    v=ms(rows[arm]["vps"]); c=ms(rows[arm]["cov"]); vp=ms(rows[arm]["vpct"]); ln=ms(rows[arm]["len"])
    cs=f"{c[0]*100:.2f} [{c[1]*100:.2f}-{c[2]*100:.2f}]" if c[0] is not None else "n/a"
    print(f"{arm:10} {v[0]:>12,.1f} [{v[1]:,.0f}-{v[2]:,.0f}] {vp[0]:>11.1f} {cs:>26} {ln[0]:>8.1f}  (n={c[3]})")
# MWU + A12 ours vs fandango on kpath
try:
    from scipy.stats import mannwhitneyu
    a=[x for x in rows["ours"]["cov"] if isinstance(x,(int,float))]
    b=[x for x in rows["fandango"]["cov"] if isinstance(x,(int,float))]
    gt=sum(1 for x in a for y in b if x>y); eq=sum(1 for x in a for y in b if x==y)
    a12=(gt+0.5*eq)/(len(a)*len(b))
    p=mannwhitneyu(a,b,alternative="two-sided").pvalue
    print(f"\nk-path ours vs fandango: A12={a12:.3f}  MWU p={p:.4g}  (n={len(a)} vs {len(b)})")
except Exception as e:
    print("stat err:", e)
json.dump(rows, open("phase1_sc_agg.json","w"), indent=2)
print("wrote phase1_sc_agg.json")
PY
echo "=== SC ALL DONE $(date) ==="
