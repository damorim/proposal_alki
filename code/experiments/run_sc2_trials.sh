#!/bin/bash
# scriptsize-C, 10 seeds, SAME protocol as the four subjects (rq1_sc.py): pure-emission
# throughput (build excluded), clang validity, compute_coverage k-path, 20s budget.
cd /Users/damorim/removeme/grammar-based-randoop/pilot || exit 1
echo "=== SC2 (same-basis) 10 seeds starting $(date) ==="
for K in 0 1 2 3 4 5 6 7 8 9; do
  echo "=== SC2 seed=$K  $(date) ==="
  RQ1_BUDGET=20 RQ1_SEED="$K" RQ1_OUT="rq1_sc${K}.json" python3 rq1_sc.py >"rq1_sc${K}.log" 2>&1
  echo "    done seed=$K (exit $?) -> rq1_sc${K}.json"
done
echo "=== SC2 aggregate $(date) ==="
python3 - <<'PY'
import json, glob, statistics
rows={}
for p in sorted(glob.glob("rq1_sc[0-9].json")):
    d=json.load(open(p))["subjects"]["scriptsizec"]
    for tool,r in d.items():
        rows.setdefault(tool,{"sp":[],"vp":[],"kp":[],"ln":[],"eps":[]})
        rows[tool]["sp"].append(r.get("speed_valid_per_s"))
        rows[tool]["vp"].append(r.get("validity_pct"))
        rows[tool]["kp"].append(r.get("kpath4"))
        rows[tool]["ln"].append(r.get("mean_len"))
        rows[tool]["eps"].append(r.get("emit_per_s"))
def ms(xs):
    xs=[x for x in xs if isinstance(x,(int,float))]
    return (statistics.mean(xs),min(xs),max(xs),len(xs)) if xs else (None,)*4
for tool in ("Tachyon_optimized","Fandango"):
    if tool not in rows: continue
    sp,vp,kp,ln,eps=(ms(rows[tool][k]) for k in ("sp","vp","kp","ln","eps"))
    kps=f"{kp[0]*100:.2f} [{kp[1]*100:.2f}-{kp[2]*100:.2f}]" if kp[0] is not None else "n/a"
    print(f"{tool:18} speed/s={sp[0]:,.1f} valid%={vp[0]:.1f} kpath={kps} len={ln[0]:.0f} emit/s={eps[0] if eps[0] else 'n/a'} (n={kp[3]})")
# MWU + A12 ours vs fandango on kpath
try:
    from scipy.stats import mannwhitneyu
    a=[x for x in rows["Tachyon_optimized"]["kp"] if isinstance(x,(int,float))]
    b=[x for x in rows["Fandango"]["kp"] if isinstance(x,(int,float))]
    gt=sum(1 for x in a for y in b if x>y); eq=sum(1 for x in a for y in b if x==y)
    a12=(gt+0.5*eq)/(len(a)*len(b)); p=mannwhitneyu(a,b,alternative="two-sided").pvalue
    print(f"\nk-path Alki vs Fandango: A12={a12:.3f} MWU p={p:.4g} (n={len(a)} vs {len(b)})")
except Exception as e: print("stat err:",e)
json.dump(rows, open("rq1_sc_agg.json","w"), indent=2); print("wrote rq1_sc_agg.json")
PY
echo "=== SC2 ALL DONE $(date) ==="
