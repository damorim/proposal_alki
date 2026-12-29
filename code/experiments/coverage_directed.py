#!/usr/bin/env python3
"""
Both coverage fixes, measured on the SAME grammar:
  Fix 1 (unbias emission): interleave declarations with uses  -> emit_interleaved
  Fix 2 (coverage-directed): keep only candidates that add NEW k-paths (greedy
         novelty selection -- bottom-up can do this because every component's /
         program's k-paths are computable).

Reports coverage of: undirected (old emit_programs), unbiased (emit_interleaved),
and coverage-directed; vs. Fandango 34% and ISLa 56%.  Writes coverage_directed.json.
"""
import os as _os, sys as _sys  # bootstrap: make Alki's src/ importable when run from anywhere
_d = _os.path.dirname(_os.path.abspath(__file__))
while _d != _os.path.dirname(_d) and not _os.path.isfile(_os.path.join(_d, 'src', 'grammar_bottomup.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'src'))
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import grammar_bottomup as gb, metrics
from scriptsizec import clang_ok

HERE = os.path.dirname(os.path.abspath(__file__))
GJSON = os.path.join(HERE, "scriptsizec.grammar.json")
K = 4

def kpaths_of(grammar, disamb, prog):
    t = grammar.parse(prog)
    if t is None:
        return None
    s = set()
    for path in grammar.traverse_derivation(t, disamb):
        for w in range(len(path) - K + 1):
            s.add(path[w:w + K])
    return s

def main():
    from fandango.language.grammar.k_paths import GrammarKPaths
    from fandango.language.grammar.node_visitors.disambiguator import Disambiguator
    grammar = metrics.load_grammar()
    disamb = Disambiguator(grammar, grammar.grammar_settings)
    total = len(GrammarKPaths(grammar).generate_all(k=K))

    comp = gb.saturate(gb.load_grammar(GJSON), rounds=30, maxlen=90, per_alt=1200)
    res = {"total": total, "fandango_ref": 0.34, "isla_ref": 0.56}

    # --- undirected (old) and unbiased (fix 1), at 3000 inputs ---
    for name, fn in [("undirected", gb.emit_programs),
                     ("unbiased", gb.emit_interleaved)]:
        progs = fn(comp, 3000, target_len=50, seed=1)
        cov = metrics.kpath_coverage(progs, k=K)
        res[name] = {"n": 3000, "coverage": cov["coverage"]}
        print(f"{name:12s} @3000 inputs: {cov['coverage']:.1%}")

    # --- coverage-directed (fix 1 + fix 2): keep only novel programs ---
    covered, kept, trace = set(), [], []
    gen, since_new, patience, maxgen = 0, 0, 4000, 60000
    t0 = time.perf_counter()
    while gen < maxgen and since_new < patience:
        batch = gb.emit_interleaved(comp, 1000, target_len=50, seed=gen + 1)
        for p in batch:
            gen += 1
            paths = kpaths_of(grammar, disamb, p)
            if paths is None:
                continue
            new = paths - covered
            if new:
                covered |= new; kept.append(p); since_new = 0
                if len(kept) % 25 == 0 or len(kept) < 10:
                    trace.append({"generated": gen, "kept": len(kept),
                                  "coverage": round(len(covered) / total, 4)})
            else:
                since_new += 1
            if gen >= maxgen or since_new >= patience:
                break
    secs = time.perf_counter() - t0
    final = len(covered) / total
    # validate a sample of the kept (coverage-directed) programs
    cok = sum(clang_ok(p) for p in kept[:60])
    res["coverage_directed"] = {
        "generated": gen, "kept": len(kept), "coverage": round(final, 4),
        "seconds": round(secs, 1), "clang_valid_sample": [cok, min(60, len(kept))],
        "trace": trace}
    print(f"coverage-directed: {final:.1%}  (kept {len(kept)} of {gen} generated, "
          f"{secs:.0f}s, clang {cok}/{min(60,len(kept))})")
    print(f"  vs Fandango 34%, ISLa 56%")

    json.dump(res, open(os.path.join(HERE, "coverage_directed.json"), "w"), indent=2)
    make_plot(res)

def make_plot(res):
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 10})
    fig, ax = plt.subplots(1, 2, figsize=(13, 5))
    # bar: the progression of fixes
    names = ["undirected\n(old)", "unbiased\n(fix 1)", "coverage-\ndirected\n(fix 1+2)",
             "Fandango", "ISLa"]
    vals = [res["undirected"]["coverage"]*100, res["unbiased"]["coverage"]*100,
            res["coverage_directed"]["coverage"]*100, 34, 56]
    cols = ["#bbbbbb", "#66c2a4", "#2ca02c", "#9467bd", "#8c564b"]
    bars = ax[0].bar(names, vals, color=cols)
    ax[0].set_ylabel("k-path coverage @ k=4 (%)"); ax[0].set_ylim(0, 70)
    ax[0].set_title("Bottom-up coverage: effect of the two fixes")
    ax[0].grid(axis="y", alpha=0.3)
    for b, v in zip(bars, vals):
        ax[0].text(b.get_x()+b.get_width()/2, v, f"{v:.0f}%", ha="center", va="bottom")
    # curve: coverage-directed coverage vs kept programs
    tr = res["coverage_directed"]["trace"]
    if tr:
        ax[1].plot([t["kept"] for t in tr], [t["coverage"]*100 for t in tr], "-", color="#2ca02c")
    ax[1].axhline(34, ls="--", color="#9467bd", label="Fandango 34%")
    ax[1].axhline(56, ls="--", color="#8c564b", label="ISLa 56%")
    ax[1].set_xlabel("# novel programs kept"); ax[1].set_ylabel("k-path coverage (%)")
    ax[1].set_title("Coverage-directed: coverage vs. kept programs")
    ax[1].set_ylim(0, 70); ax[1].grid(alpha=0.3); ax[1].legend()
    fig.suptitle("Unbiasing emission + coverage-directed selection (same grammar, scriptsize-C)",
                 fontsize=12)
    fig.tight_layout(rect=[0, 0, 1, 0.95])
    fig.savefig(os.path.join(HERE, "coverage_directed.png"), bbox_inches="tight")
    print("wrote coverage_directed.png")

if __name__ == "__main__":
    main()
