#!/usr/bin/env python3
"""
Consolidated, paper-comparable comparison on scriptsize-C, reusing Fandango's
own artifacts:
  * k-path coverage (k=4) via fandango GrammarKPaths (see metrics.py)
  * ISLa baseline numbers taken from the repo's recorded transcript
    evaluation/scriptsizec/scriptsizec_isla_results.txt (Def-Use + No-Redef job)

Generators (all on the same grammar + constraints C1 declared-before-use,
C2 no-redecl):
  - ISLa (Def-Use + No-Redef)      : SMT/Z3, from recorded transcript
  - Fandango (defaults)            : genetic solver, run live
  - naive top-down + filter        : random expansion then reject
  - bottom-up (lmdb), size-matched : our tool at ISLa-like length (~30 chars)
  - bottom-up (lmdb), large        : our tool at length ~400 (top-down can't)

Metrics per generator (Fandango's own set + validity both ways + memory):
  valid/sec, validity% (raw clang), k-path coverage@4, mean/median length.
Writes compare_all.json + compare_all.png.
"""
import os as _os, sys as _sys  # bootstrap: make Alki's src/ importable when run from anywhere
_d = _os.path.dirname(_os.path.abspath(__file__))
while _d != _os.path.dirname(_d) and not _os.path.isfile(_os.path.join(_d, 'src', 'grammar_bottomup.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'src'))
import json, os, re, subprocess, sys, statistics, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from scriptsizec_experiment import run_bu_sized, run_td
from scriptsizec import clang_ok, well_scoped
import metrics

N_COV = 1500          # programs used for k-path coverage (fair, same for all live gens)
BUDGET = 20           # wall-clock seconds per live generator

def grammar_path():
    return metrics.find_grammar()

# ---- ISLa: recorded transcript (Def-Use + No-Redef = C1 ^ C2) --------------
def isla_from_transcript():
    f = os.path.join(os.path.dirname(grammar_path()), "scriptsizec_isla_results.txt")
    txt = open(f).read()
    # collection throughput
    coll = [int(m) for m in re.findall(
        r"Collected (\d+) inputs in 3600 seconds \(Scriptsize-C Def-Use \+ No-Redef\)", txt)]
    thru = (statistics.mean(coll) / 3600) if coll else None
    # summary table row
    row = re.search(r"Def-Use \+ No-Redef\s*\|\s*([\d.]+)\s*\|\s*([\d.]+)\s*\(\s*([\d.]+)%\)\s*\|\s*([\d.]+)%\s*\|\s*([\d.]+)\s*/\s*([\d.]+)", txt)
    return {
        "name": "ISLa (Def-Use+No-Redef)", "live": False,
        "valid_per_sec": round(thru, 2) if thru else None,
        "validity_pct": float(row.group(3)) if row else None,     # precision %
        "kcov": float(row.group(4))/100 if row else None,         # diversity %
        "mean_len": float(row.group(5)) if row else None,
        "median_len": float(row.group(6)) if row else None,
        "note": "from recorded 3600s transcript; coverage over ~24.7k inputs",
    }

# ---- Fandango at defaults (live) -------------------------------------------
def run_fandango(seconds):
    p = subprocess.Popen(["/usr/bin/time", "-l", "fandango", "fuzz", "-f",
                          grammar_path(), "-n", "500000",
                          "--stop-after-seconds", str(seconds)],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         start_new_session=True)
    out, err = p.communicate()
    sols = [l for l in out.splitlines() if l.strip()]
    real = None; rss = None
    for ln in err.splitlines():
        m = re.search(r"([\d.]+)\s+real", ln); real = float(m.group(1)) if m else real
        m = re.search(r"(\d+)\s+maximum resident", ln); rss = int(m.group(1)) if m else rss
    real = real or seconds
    samp = sols[:400]
    vpct = 100 * sum(clang_ok(s) for s in samp) / len(samp) if samp else None
    lens = [len(s) for s in sols]
    cov = metrics.kpath_coverage(sols[:N_COV], k=4)
    return {
        "name": "Fandango (defaults)", "live": True,
        "n": len(sols),
        "valid_per_sec": round(len(sols) * (vpct/100) / real, 1) if vpct is not None else None,
        "validity_pct": round(vpct, 1) if vpct is not None else None,
        "kcov": cov["coverage"], "kcov_n": cov["parsed"],
        "mean_len": round(statistics.mean(lens), 1), "median_len": sorted(lens)[len(lens)//2],
        "peak_rss_mb": round(rss/1024**2, 1) if rss else None,
    }

# ---- bottom-up (ours), live -------------------------------------------------
def run_bu(target_len, seconds, label):
    progs = []
    d = run_bu_sized("lmdb", target_len, 10**9, 300000, 600, None, 40, "clang",
                     seconds, collect=progs, collect_cap=N_COV)
    cov = metrics.kpath_coverage(progs, k=4)
    lens = [len(p) for p in progs]
    return {
        "name": label, "live": True,
        "n": d["emitted_programs"],
        "valid_per_sec": d["programs_per_sec"],       # 100% valid
        "validity_pct": round(100*d["clang_valid"]/d["validated"], 1) if d["validated"] else 100.0,
        "kcov": cov["coverage"], "kcov_n": cov["parsed"],
        "mean_len": round(statistics.mean(lens), 1) if lens else None,
        "median_len": sorted(lens)[len(lens)//2] if lens else None,
        "peak_rss_mb": d["peak_rss_mb"], "disk_mb": d["disk_mb"],
    }

# ---- naive top-down, live ---------------------------------------------------
def run_topdown(seconds):
    # calibrate candidate count to ~seconds by a short probe
    probe = run_td(20000, 5, 0, 0, "clang")
    rate = probe["generated"] / probe["seconds"]
    cands = int(rate * seconds)
    progs = []
    d = run_td(cands, 5, 1, 200, "clang", collect=progs, collect_cap=N_COV)
    cov = metrics.kpath_coverage(progs, k=4)
    lens = [len(p) for p in progs] or [0]
    return {
        "name": "naive top-down", "live": True,
        "n": d["valid"],
        "valid_per_sec": d["distinct_valid_per_sec"],
        "validity_pct": round(d["validity_rate"]*100, 1),
        "kcov": cov["coverage"], "kcov_n": cov["parsed"],
        "mean_len": round(statistics.mean(lens), 1), "median_len": sorted(lens)[len(lens)//2],
        "clang_crosscheck": d["clang_crosscheck"],
    }

def main():
    rows = []
    print(">> ISLa (transcript)"); rows.append(isla_from_transcript()); print("  ", rows[-1])
    print(">> naive top-down"); rows.append(run_topdown(BUDGET)); print("  ", rows[-1])
    print(">> Fandango (defaults)"); rows.append(run_fandango(BUDGET)); print("  ", rows[-1])
    print(">> bottom-up size-matched (~30 chars)"); rows.append(run_bu(30, BUDGET, "bottom-up (len~30)")); print("  ", rows[-1])
    print(">> bottom-up large (~400 chars)"); rows.append(run_bu(400, BUDGET, "bottom-up (len~400)")); print("  ", rows[-1])

    json.dump(rows, open(os.path.join(HERE, "compare_all.json"), "w"), indent=2)
    # ---- table ----
    cols = [("valid/sec", "valid_per_sec", "{:,.1f}"),
            ("validity%", "validity_pct", "{:.1f}"),
            ("k-path cov@4", "kcov", "{:.1%}"),
            ("mean len", "mean_len", "{:.1f}"),
            ("median len", "median_len", "{:.0f}")]
    W = 26
    print("\n" + "="*96)
    header = f"{'generator':{W}}" + "".join(f"{c[0]:>14}" for c in cols)
    print(header); print("-"*96)
    for r in rows:
        line = f"{r['name']:{W}}"
        for _, k, fmt in cols:
            v = r.get(k)
            line += f"{(fmt.format(v) if v is not None else '-'):>14}"
        print(line)
    print("="*96)
    print(f"(live generators: {BUDGET}s each; k-path coverage over <= {N_COV} programs via "
          f"Fandango's GrammarKPaths; ISLa from recorded 3600s transcript.)")
    make_plot(rows)

def make_plot(rows):
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 9})
    names = [r["name"].replace(" (", "\n(") for r in rows]
    colors = ["#8c564b", "#7f7f7f", "#9467bd", "#2ca02c", "#1f9e4e"]
    fig, ax = plt.subplots(1, 4, figsize=(17, 4.6))
    def panel(a, key, title, log=False, pct=False, ylab=""):
        vals = [(r.get(key) or 0) * (100 if pct else 1) for r in rows]
        bars = a.bar(range(len(rows)), vals, color=colors)
        a.set_xticks(range(len(rows))); a.set_xticklabels(names, fontsize=7.5)
        if log: a.set_yscale("log")
        a.set_title(title); a.set_ylabel(ylab); a.grid(axis="y", alpha=0.3)
        for b, v in zip(bars, vals):
            a.text(b.get_x()+b.get_width()/2, v, (f"{v:.0f}%" if pct else f"{v:,.0f}"),
                   ha="center", va="bottom", fontsize=7.5)
    panel(ax[0], "valid_per_sec", "Valid programs / sec", log=True, ylab="per sec (log)")
    panel(ax[1], "validity_pct", "Validity % (raw clang / reported)", ylab="%"); ax[1].set_ylim(0,105)
    panel(ax[2], "kcov", "k-path coverage @ k=4", pct=True, ylab="% of grammar 4-paths"); ax[2].set_ylim(0,100)
    panel(ax[3], "mean_len", "Mean program length", ylab="chars")
    fig.suptitle("scriptsize-C: ISLa vs. naive top-down vs. Fandango vs. bottom-up (ours) — "
                 "Fandango's own metrics (k-path coverage k=4)", fontsize=12)
    fig.tight_layout(rect=[0,0,1,0.94])
    fig.savefig(os.path.join(HERE, "compare_all.png"), bbox_inches="tight")
    print("wrote compare_all.png")

if __name__ == "__main__":
    main()
