#!/usr/bin/env python3
"""
FAIR coverage comparison: k-path coverage (k=4) as a function of the NUMBER OF
INPUTS generated -- so every generator is compared at EQUAL input counts, not at
whatever each happened to produce in a fixed time.  Separately we record each
generator's throughput, so "coverage in T seconds" is derivable.

This resolves the earlier apples-to-oranges table (our coverage was over 1,500
inputs, ISLa's over ~24,700).  We now also compute OUR coverage at N=24,700.

Generators: bottom-up (ours), Fandango (defaults), naive top-down; ISLa as a
single published point (24,700 inputs -> 55.7%, from the recorded transcript).
Writes coverage_curve.json + coverage_curve.png.
"""
import os as _os, sys as _sys  # bootstrap: make Alki's src/ importable when run from anywhere
_d = _os.path.dirname(_os.path.abspath(__file__))
while _d != _os.path.dirname(_d) and not _os.path.isfile(_os.path.join(_d, 'src', 'grammar_bottomup.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'src'))
import json, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from scriptsizec_experiment import run_td
import grammar_bottomup as gb
import metrics

CPS = [100, 300, 1000, 3000, 10000, 24700]
NMAX = 24700                       # match ISLa's input count
ISLA = {"n": 24700, "coverage": 0.557, "rate": 24700/3600}   # from transcript
GJSON = os.path.join(HERE, "scriptsizec.grammar.json")

def grammar_path(): return metrics.find_grammar()

def collect_bottomup(nmax):
    # grammar-driven bottom-up over the SAME normalized grammar (1:1 with .fan)
    t0 = time.perf_counter()
    comp = gb.saturate(gb.load_grammar(GJSON), rounds=30, maxlen=90, per_alt=1200)
    progs = gb.emit_programs(comp, nmax, target_len=45, seed=1)
    return progs, len(progs) / (time.perf_counter() - t0)

def collect_topdown(nmax):
    progs = []
    t0 = time.perf_counter()
    # validity ~20%, so ~5x candidates; run in chunks until we have nmax valid
    run_td(nmax * 6, 5, 1, 0, "clang", collect=progs, collect_cap=nmax)
    return progs, len(progs) / (time.perf_counter() - t0)

def collect_fandango(seconds):
    t0 = time.perf_counter()
    p = subprocess.Popen(["fandango", "fuzz", "-f", grammar_path(), "-n", "500000",
                          "--stop-after-seconds", str(seconds)],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         start_new_session=True)
    out, _ = p.communicate()
    dt = time.perf_counter() - t0
    sols = [l for l in out.splitlines() if l.strip()]
    return sols, len(sols) / dt

def main():
    res = {"isla": ISLA, "generators": {}}

    print(">> bottom-up: generating", NMAX)
    bu, bu_rate = collect_bottomup(NMAX)
    print(f"   got {len(bu)} at {bu_rate:,.0f}/s; parsing for coverage...")
    res["generators"]["bottom-up"] = {
        "rate": round(bu_rate, 1),
        "curve": metrics.coverage_curve(bu, CPS, k=4)}

    print(">> naive top-down: generating", NMAX, "valid")
    td, td_rate = collect_topdown(NMAX)
    print(f"   got {len(td)} valid at {td_rate:,.0f} valid/s; parsing...")
    res["generators"]["naive top-down"] = {
        "rate": round(td_rate, 1),
        "curve": metrics.coverage_curve(td, CPS, k=4)}

    print(">> Fandango: generating (180s budget)")
    fz, fz_rate = collect_fandango(180)
    print(f"   got {len(fz)} at {fz_rate:,.1f}/s; parsing...")
    res["generators"]["Fandango"] = {
        "rate": round(fz_rate, 2),
        "curve": metrics.coverage_curve(fz, [c for c in CPS if c <= len(fz)] or [len(fz)], k=4)}

    json.dump(res, open(os.path.join(HERE, "coverage_curve.json"), "w"), indent=2)

    # ---- report ----
    print("\n=== k-path coverage @ equal #inputs ===")
    allN = sorted(set(CPS))
    hdr = "N inputs".ljust(10) + "".join(f"{n:>9}" for n in allN)
    print(hdr); print("-"*len(hdr))
    for name, g in res["generators"].items():
        cov_at = {c["n"]: c["coverage"] for c in g["curve"]}
        row = name[:9].ljust(10)
        for n in allN:
            v = cov_at.get(n)
            row += f"{(f'{v:.0%}' if v is not None else '-'):>9}"
        print(row)
    print("ISLa".ljust(10) + "".join((f"{ISLA['coverage']:.0%}" if n==24700 else "-").rjust(9) for n in allN))
    print("\nthroughput (inputs/sec):",
          {k: v["rate"] for k, v in res["generators"].items()}, "| ISLa:", round(ISLA["rate"],1))

    make_plot(res)

def make_plot(res):
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 10})
    col = {"bottom-up": "#2ca02c", "Fandango": "#9467bd", "naive top-down": "#7f7f7f"}
    fig, ax = plt.subplots(1, 2, figsize=(13, 5))

    # (a) coverage vs #inputs -- the FAIR comparison
    for name, g in res["generators"].items():
        xs = [c["n"] for c in g["curve"]]; ys = [c["coverage"]*100 for c in g["curve"]]
        ax[0].plot(xs, ys, "o-", color=col[name], label=f"{name} ({g['rate']:,.0f}/s)")
    ax[0].plot([res["isla"]["n"]], [res["isla"]["coverage"]*100], "D", color="#8c564b",
               markersize=11, label=f"ISLa ({res['isla']['rate']:.1f}/s)")
    ax[0].set_xscale("log"); ax[0].set_xlabel("# inputs generated (log)")
    ax[0].set_ylabel("k-path coverage @ k=4 (%)"); ax[0].set_ylim(0, 70)
    ax[0].set_title("(a) Coverage at EQUAL #inputs (fair)"); ax[0].grid(alpha=0.3); ax[0].legend(fontsize=8.5)

    # (b) coverage vs wall-clock time (coverage you actually get per second)
    for name, g in res["generators"].items():
        rate = g["rate"]
        xs = [max(c["n"]/rate, 1e-4) for c in g["curve"]]; ys = [c["coverage"]*100 for c in g["curve"]]
        ax[1].plot(xs, ys, "o-", color=col[name], label=name)
    ax[1].plot([res["isla"]["n"]/res["isla"]["rate"]], [res["isla"]["coverage"]*100], "D",
               color="#8c564b", markersize=11, label="ISLa")
    ax[1].set_xscale("log"); ax[1].set_xlabel("wall-clock seconds to generate those inputs (log)")
    ax[1].set_ylabel("k-path coverage @ k=4 (%)"); ax[1].set_ylim(0, 70)
    ax[1].set_title("(b) Coverage vs. time (throughput folded in)"); ax[1].grid(alpha=0.3); ax[1].legend(fontsize=8.5)

    fig.suptitle("Fair k-path coverage on scriptsize-C: equal #inputs (a) and equal time (b)", fontsize=12)
    fig.tight_layout(rect=[0,0,1,0.95])
    fig.savefig(os.path.join(HERE, "coverage_curve.png"), bbox_inches="tight")
    print("wrote coverage_curve.png")

if __name__ == "__main__":
    main()
