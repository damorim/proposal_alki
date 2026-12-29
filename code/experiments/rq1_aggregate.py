#!/usr/bin/env python3
"""
Aggregate multiple RQ1 trials (rq1_seed{K}.json, produced by running rq1_run.py
with RQ1_SEED=K RQ1_OUT=rq1_seed{K}.json) into mean +/- spread per (subject,
tool, metric). This is the rigor fix for the single-run caveat: RQ1's headline
numbers become mean over independent seeds with min/max and stdev, same 20s
protocol as the paper.

Usage:  python3 rq1_aggregate.py rq1_seed*.json
"""
import json, sys, glob, statistics
try:
    from scipy.stats import mannwhitneyu
except Exception:
    mannwhitneyu = None


def vd_a12(a, b):
    """Vargha-Delaney A12 = P(X>Y) + 0.5*P(X=Y), X~a (Alki), Y~b (baseline).
    >0.5 favors a. Magnitude bands (Vargha & Delaney 2000): 0.56 small,
    0.64 medium, 0.71 large."""
    n1, n2 = len(a), len(b)
    if n1 == 0 or n2 == 0:
        return None
    gt = sum(1 for x in a for y in b if x > y)
    eq = sum(1 for x in a for y in b if x == y)
    return (gt + 0.5 * eq) / (n1 * n2)


def mwu_p(a, b):
    """Two-sided Mann-Whitney U p-value (non-parametric, per Arcuri & Briand).
    Undefined if either side is constant or scipy is missing."""
    if mannwhitneyu is None:
        return None
    if len(set(a)) <= 1 and len(set(b)) <= 1 and set(a) == set(b):
        return None
    try:
        return float(mannwhitneyu(a, b, alternative="two-sided").pvalue)
    except Exception:
        return None


def a12_band(a12):
    if a12 is None:
        return ""
    d = abs(a12 - 0.5)
    if d < 0.06:
        return "negligible"
    if d < 0.14:
        return "small"
    if d < 0.21:
        return "medium"
    return "large"

METRICS = ["speed_valid_per_s", "validity_pct", "kpath4", "mean_len"]
TOOLS   = ["ISLa", "Fandango", "Tachyon_baseline", "Tachyon_optimized"]
SUBJ    = ["csv", "xml", "tar", "rest"]

def collect(paths):
    runs = []
    for p in sorted(paths):
        try:
            runs.append((p, json.load(open(p))))
        except Exception as e:
            print(f"  skip {p}: {e}", file=sys.stderr)
    return runs

def agg(vals):
    vals = [v for v in vals if isinstance(v, (int, float))]
    if not vals:
        return None
    return {
        "n": len(vals),
        "mean": statistics.mean(vals),
        "stdev": statistics.pstdev(vals) if len(vals) > 1 else 0.0,
        "min": min(vals),
        "max": max(vals),
    }

def main():
    paths = []
    for a in sys.argv[1:]:
        paths.extend(glob.glob(a))
    if not paths:
        paths = glob.glob("rq1_seed*.json")
    runs = collect(paths)
    print(f"# RQ1 multi-trial aggregate over {len(runs)} trials: "
          f"{', '.join(p for p,_ in runs)}\n")
    out = {"n_trials": len(runs), "trials": [p for p, _ in runs], "subjects": {}}
    for subj in SUBJ:
        out["subjects"][subj] = {}
        for tool in TOOLS:
            row = {}
            for m in METRICS:
                vals = []
                for _, r in runs:
                    try:
                        vals.append(r["subjects"][subj][tool].get(m))
                    except Exception:
                        pass
                a = agg(vals)
                if a:
                    row[m] = a
            if row:
                out["subjects"][subj][tool] = row
    json.dump(out, open("rq1_aggregate.json", "w"), indent=2)

    # human table: throughput + validity + kpath, mean (min-max) over trials
    def fmt(a, scale=1.0, pct=False):
        if not a:
            return "n/a"
        m = a["mean"] * scale
        lo = a["min"] * scale
        hi = a["max"] * scale
        suf = "%" if pct else ""
        if hi - lo < 1e-9:
            return f"{m:,.1f}{suf}"
        return f"{m:,.1f}{suf} [{lo:,.1f}-{hi:,.1f}]"
    print(f"{'subj':5} {'tool':18} {'valid/s (mean[min-max])':>34} "
          f"{'valid%':>14} {'kpath@4':>20}")
    print("-" * 96)
    for subj in SUBJ:
        for tool in TOOLS:
            r = out["subjects"][subj].get(tool, {})
            sp = fmt(r.get("speed_valid_per_s"))
            vl = fmt(r.get("validity_pct"), pct=True)
            kp = fmt(r.get("kpath4"), scale=100.0, pct=True)
            print(f"{subj:5} {tool:18} {sp:>34} {vl:>14} {kp:>20}")
        print("-" * 96)
    # x-vs-Fandango with spread, the paper's headline multiplier
    print("\n# Tachyon(optimized) throughput x Fandango, per trial:")
    for subj in ["csv", "xml", "rest"]:
        xs = []
        for _, r in runs:
            try:
                f = r["subjects"][subj]["Fandango"]["speed_valid_per_s"]
                t = r["subjects"][subj]["Tachyon_optimized"]["speed_valid_per_s"]
                if f:
                    xs.append(t / f)
            except Exception:
                pass
        if xs:
            print(f"  {subj:5} x = {statistics.mean(xs):.1f} "
                  f"[{min(xs):.1f}-{max(xs):.1f}]  (n={len(xs)})")

    # ---- k-path significance: Alki(optimized) vs Fandango, the ONLY narrow-margin
    # metric where a test is informative (throughput is orders-of-magnitude;
    # validity is ceiling-pinned). Non-parametric MWU + Vargha-Delaney A12,
    # per Arcuri & Briand (ICSE'11) for randomized-algorithm comparison.
    print("\n# k-path@4 significance  Alki(optimized) vs Fandango "
          "(Mann-Whitney U two-sided + Vargha-Delaney A12):")
    out["kpath_tests"] = {}
    for subj in SUBJ:
        a = [r["subjects"][subj]["Tachyon_optimized"].get("kpath4")
             for _, r in runs if r["subjects"][subj].get("Tachyon_optimized")]
        b = [r["subjects"][subj]["Fandango"].get("kpath4")
             for _, r in runs if r["subjects"][subj].get("Fandango")]
        a = [x for x in a if isinstance(x, (int, float))]
        b = [x for x in b if isinstance(x, (int, float))]
        if len(a) < 2 or len(b) < 2:
            print(f"  {subj:5} insufficient trials (a={len(a)}, b={len(b)})")
            continue
        a12 = vd_a12(a, b)
        p = mwu_p(a, b)
        out["kpath_tests"][subj] = {
            "n_alki": len(a), "n_fandango": len(b),
            "alki_mean": statistics.mean(a), "fandango_mean": statistics.mean(b),
            "A12": a12, "A12_band": a12_band(a12), "mwu_p": p,
        }
        ps = f"{p:.4g}" if p is not None else "n/a"
        a12s = f"{a12:.3f} ({a12_band(a12)})" if a12 is not None else "n/a"
        print(f"  {subj:5} Alki {statistics.mean(a):.4f} vs Fandango "
              f"{statistics.mean(b):.4f} | A12={a12s} | MWU p={ps} "
              f"(n={len(a)} vs {len(b)})")
    json.dump(out, open("rq1_aggregate.json", "w"), indent=2)
    print("\nwrote rq1_aggregate.json")

if __name__ == "__main__":
    main()
