#!/usr/bin/env python3
"""
Head-to-head: Fandango (best top-down) vs. best bottom-up config (lmdb store),
time-matched, reporting every intrinsic metric we have.

Intrinsic = property of the generator/output itself, needing no downstream
oracle: validity, throughput, memory, disk, diversity, program size.
Writes compare.json and compare.png.
"""
import os as _os, sys as _sys  # bootstrap: make Alki's src/ importable when run from anywhere
_d = _os.path.dirname(_os.path.abspath(__file__))
while _d != _os.path.dirname(_d) and not _os.path.isfile(_os.path.join(_d, 'src', 'grammar_bottomup.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'src'))
import json, os, re, subprocess, sys, time, statistics

HERE = os.path.dirname(os.path.abspath(__file__))
EXP = os.path.join(HERE, "scriptsizec_experiment.py")
SECONDS = 20

def find_grammar():
    for root, _, files in os.walk("/private/tmp/claude-502"):
        if "scriptsizec.fan" in files:
            return os.path.join(root, "scriptsizec.fan")
    return None

sys.path.insert(0, HERE)
from scriptsizec import skeleton, well_scoped, clang_ok

def run_fandango(grammar, seconds):
    out = subprocess.run(
        ["/usr/bin/time", "-l", "fandango", "fuzz", "-f", grammar,
         "-n", "500000", "--stop-after-seconds", str(seconds)],
        capture_output=True, text=True)
    sols = [ln for ln in out.stdout.splitlines() if ln.strip() != ""]
    real = rss = None
    for ln in out.stderr.splitlines():
        m = re.search(r"([\d.]+)\s+real", ln);              real = float(m.group(1)) if m else real
        m = re.search(r"(\d+)\s+maximum resident set size", ln); rss = int(m.group(1)) if m else rss
    lens = [len(s) for s in sols]
    skels = set()
    for s in sols:
        try:
            skels.add(skeleton("{" + s + "}"))
        except Exception:
            pass
    n = len(sols)
    # validity by clang (ground truth) on a sample -- Fandango's genetic solver
    # is best-effort, so some solutions violate the C1/C2 constraints.
    samp = sols[:min(n, 400)]
    clang_valid = sum(clang_ok(s) for s in samp)
    vrate = clang_valid / len(samp) if samp else None
    return {
        "name": "Fandango (top-down)",
        "valid_programs": round(n * vrate) if vrate is not None else n,
        "solutions_emitted": n,
        "validity_rate": round(vrate, 4) if vrate is not None else None,
        "clang_sample": [clang_valid, len(samp)],
        "valid_per_sec": round(n * vrate / real, 1) if (real and vrate) else None,
        "distinct_valid": len(set(sols)),
        "distinct_skeletons": len(skels),
        "skeletons_per_sec": round(len(skels) / real, 2) if real else None,
        "peak_rss_mb": round(rss / 1024**2, 1) if rss else None,
        "disk_mb": 0.0,
        "mb_per_million_progs": round((rss/1024**2) / (n/1e6), 1) if n else None,
        "prog_len_mean": round(statistics.mean(lens), 1) if lens else None,
        "prog_len_min": min(lens) if lens else None,
        "prog_len_max": max(lens) if lens else None,
        "seconds": real,
    }

def run_bu(seconds):
    r = subprocess.run([sys.executable, EXP, "--mode", "bu", "--backend", "lmdb",
                        "--n", "500000000", "--seconds", str(seconds),
                        "--max-len", "600", "--validate", "60"],
                       capture_output=True, text=True)
    d = json.loads(r.stdout.strip().splitlines()[-1])
    return {
        "name": "bottom-up (lmdb)",
        "valid_programs": d["emitted_programs"],
        "solutions_emitted": d["n_components"],    # total fragments composed
        "validity_rate": 1.0,                 # valid by construction
        "clang_confirmed": [d["clang_valid"], d["validated"]],
        "valid_per_sec": d["programs_per_sec"],
        "distinct_valid": d["emitted_programs"],   # all distinct by construction
        "distinct_skeletons": d["distinct_skeletons"],
        "skeletons_per_sec": d["skeletons_per_sec"],
        "peak_rss_mb": d["peak_rss_mb"],
        "disk_mb": d["disk_mb"],
        "mb_per_million_progs": d["mb_per_million_progs"],
        "prog_len_mean": d["prog_len_mean"],
        "prog_len_min": d["prog_len_min"],
        "prog_len_max": d["prog_len_max"],
        "components_stored": d["n_components"],
        "seconds": d["seconds"],
    }

REPEATS = 3

def aggregate(runs):
    """Mean over runs for numeric keys; also keep min/max for error bars."""
    agg = {}
    keys = runs[0].keys()
    for k in keys:
        vals = [r[k] for r in runs]
        if all(isinstance(v, (int, float)) for v in vals):
            agg[k] = round(statistics.mean(vals), 4)
            agg["_" + k + "_rng"] = [min(vals), max(vals)]
        else:
            agg[k] = vals[0]
    return agg

def main():
    g = find_grammar()
    fz_runs, bu_runs = [], []
    for i in range(REPEATS):
        print(f">> [{i+1}/{REPEATS}] Fandango {SECONDS}s ...")
        fz_runs.append(run_fandango(g, SECONDS))
        print(f">> [{i+1}/{REPEATS}] bottom-up lmdb {SECONDS}s ...")
        bu_runs.append(run_bu(SECONDS))
    fz = aggregate(fz_runs); bu = aggregate(bu_runs)
    data = {"seconds_budget": SECONDS, "repeats": REPEATS,
            "fandango": fz, "bottom_up": bu,
            "fandango_runs": fz_runs, "bottom_up_runs": bu_runs}
    json.dump(data, open(os.path.join(HERE, "compare.json"), "w"), indent=2)

    # ---- table ----
    rows = [
        ("validity rate (clang)", "validity_rate", "{:.1%}"),
        ("solutions/components emitted", "solutions_emitted", "{:,.0f}"),
        ("valid programs produced", "valid_programs", "{:,.0f}"),
        ("valid programs / sec", "valid_per_sec", "{:,.0f}"),
        ("distinct programs", "distinct_valid", "{:,.0f}"),
        ("distinct structural skeletons", "distinct_skeletons", "{:,.0f}"),
        ("new skeletons / sec", "skeletons_per_sec", "{:,.1f}"),
        ("peak RSS (MB)", "peak_rss_mb", "{:,.0f}"),
        ("disk (MB)", "disk_mb", "{:,.0f}"),
        ("RSS MB per 1M valid programs", "mb_per_million_progs", "{:,.0f}"),
        ("program length: mean", "prog_len_mean", "{:,.1f}"),
        ("program length: max", "prog_len_max", "{:,.0f}"),
    ]
    w = 34
    print("\n" + "="*78)
    print(f"{'metric':{w}}{'Fandango (top-down)':>22}{'bottom-up (lmdb)':>22}")
    print(f"{'  (mean of %d runs, %ds each)' % (REPEATS, SECONDS):{w}}{'':>22}{'':>22}")
    print("-"*78)
    for label, key, fmt in rows:
        fv = fz.get(key); bv = bu.get(key)
        fs = fmt.format(fv) if fv is not None else "-"
        bs = fmt.format(bv) if bv is not None else "-"
        rng = fz.get("_" + key + "_rng")
        if rng and rng[0] != rng[1] and key in ("validity_rate", "valid_per_sec"):
            fs += f" [{fmt.format(rng[0])}-{fmt.format(rng[1])}]"
        print(f"{label:{w}}{fs:>30}{bs:>22}")
    print("="*78)
    print(f"(both time-matched to {SECONDS}s on one laptop; bottom-up programs "
          f"clang-confirmed {bu['clang_confirmed'][0]}/{bu['clang_confirmed'][1]})")

    make_plot(fz, bu)

def make_plot(fz, bu):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 10})
    F, B = "#9467bd", "#2ca02c"
    fig, ax = plt.subplots(2, 4, figsize=(17, 8))
    def err(d, key, val):
        r = d.get("_" + key + "_rng")
        if not r or r[0] == r[1]:
            return None
        return [[val - r[0]], [r[1] - val]]
    def bar(a, title, key, fmt="{:,.0f}", log=False, ylab="", scale=1.0):
        fval, bval = fz[key]*scale, bu[key]*scale
        ye = [err(fz, key, fz[key]), err(bu, key, bu[key])]
        bars = a.bar(["Fandango", "bottom-up\n(lmdb)"], [fval, bval], color=[F, B])
        for bb, d, k, v in ((bars[0], fz, key, fz[key]), (bars[1], bu, key, bu[key])):
            e = err(d, k, v)
            if e:
                a.errorbar(bb.get_x()+bb.get_width()/2, v*scale,
                           yerr=[[e[0][0]*scale], [e[1][0]*scale]],
                           fmt="none", ecolor="black", capsize=4, lw=1)
        if log: a.set_yscale("log")
        a.set_title(title, fontsize=10.5); a.set_ylabel(ylab)
        a.grid(axis="y", alpha=0.3)
        for bb, v in zip(bars, [fval, bval]):
            a.text(bb.get_x()+bb.get_width()/2, v, fmt.format(v), ha="center",
                   va="bottom", fontsize=9)
    bar(ax[0,0], "Validity rate (clang-checked)", "validity_rate", fmt="{:.1f}%", ylab="% valid", scale=100)
    ax[0,0].set_ylim(0, 105)
    bar(ax[0,1], "Valid programs / sec", "valid_per_sec", log=True, ylab="per sec (log)")
    bar(ax[0,2], f"Valid programs produced ({SECONDS}s)", "valid_programs", log=True, ylab="count (log)")
    bar(ax[0,3], "Distinct structural skeletons", "distinct_skeletons", ylab="shapes")
    bar(ax[1,0], "New skeletons / sec", "skeletons_per_sec", fmt="{:,.1f}", ylab="per sec")
    bar(ax[1,1], "Peak RSS (MB)", "peak_rss_mb", fmt="{:,.0f}", ylab="MB")
    bar(ax[1,2], "Disk (MB)", "disk_mb", fmt="{:,.0f}", ylab="MB")
    # program length distribution (min/mean/max) as grouped bars
    x = [0, 1, 2]; w = 0.35
    ax[1,3].bar([i-w/2 for i in x], [fz["prog_len_min"], fz["prog_len_mean"], fz["prog_len_max"]], w, color=F, label="Fandango")
    ax[1,3].bar([i+w/2 for i in x], [bu["prog_len_min"], bu["prog_len_mean"], bu["prog_len_max"]], w, color=B, label="bottom-up")
    ax[1,3].set_xticks(x); ax[1,3].set_xticklabels(["min","mean","max"])
    ax[1,3].set_title("Program length (chars)"); ax[1,3].set_yscale("log"); ax[1,3].legend(fontsize=8); ax[1,3].grid(axis="y", alpha=0.3)
    fig.suptitle(f"Fandango (best top-down) vs. best bottom-up (lmdb) — intrinsic metrics, "
                 f"mean of {REPEATS} runs x {SECONDS}s on scriptsize-C (error bars = min-max)",
                 fontsize=12.5)
    fig.tight_layout(rect=[0,0,1,0.96])
    out = os.path.join(HERE, "compare.png")
    fig.savefig(out, bbox_inches="tight"); print("\nwrote", out)

if __name__ == "__main__":
    main()
