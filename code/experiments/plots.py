#!/usr/bin/env python3
"""Render Phase-1 figures from results.json."""
import json, os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
R = json.load(open(os.path.join(HERE, "results.json")))

C = {"mem": "#d62728", "sqlite": "#1f77b4", "lmdb": "#2ca02c",
     "td": "#7f7f7f", "fandango": "#9467bd", "bu": "#2ca02c"}
plt.rcParams.update({"font.size": 10, "axes.grid": True, "grid.alpha": 0.3,
                     "figure.dpi": 130})

fig, ax = plt.subplots(2, 3, figsize=(15, 8.5))

# ---- (0,0) memory scaling: RSS vs N -------------------------------------
Ns = sorted({r["N"] for r in R["bu"]})
for b in ("mem", "sqlite", "lmdb"):
    rss = [next(r["peak_rss_mb"] for r in R["bu"] if r["N"] == n and r["backend"] == b)
           for n in Ns]
    ax[0, 0].plot([n/1e6 for n in Ns], rss, "o-", color=C[b], label=f"{b} RSS")
for b in ("sqlite", "lmdb"):
    disk = [next(r["disk_mb"] for r in R["bu"] if r["N"] == n and r["backend"] == b)
            for n in Ns]
    ax[0, 0].plot([n/1e6 for n in Ns], disk, "s--", color=C[b], alpha=0.5,
                  label=f"{b} disk")
ax[0, 0].set_xlabel("components in dictionary (millions)")
ax[0, 0].set_ylabel("peak process RSS / disk (MB)")
ax[0, 0].set_title("(a) Memory: in-RAM dict grows linearly,\nstore-backed stays bounded")
ax[0, 0].legend(fontsize=8)

# ---- (0,1) validity vs depth (top-down) ---------------------------------
td = sorted(R["td"], key=lambda r: r["depth"])
ds = [r["depth"] for r in td]
ax[0, 1].plot(ds, [r["validity_rate"]*100 for r in td], "o-", color=C["td"],
              label="top-down (all programs)")
ax[0, 1].plot(ds, [r["nontrivial_validity_rate"]*100 for r in td], "s-",
              color="#ff7f0e", label="top-down (non-trivial)")
ax[0, 1].axhline(100, color=C["bu"], ls="--", label="bottom-up & Fandango (100%)")
ax[0, 1].set_xlabel("derivation depth bound")
ax[0, 1].set_ylabel("% of generated programs that are valid")
ax[0, 1].set_title("(b) Validity: top-down wastes most\nderivations; bottom-up valid by construction")
ax[0, 1].set_ylim(0, 105)
ax[0, 1].legend(fontsize=8)

# ---- (0,2) valid programs / sec -----------------------------------------
tdd = next(r for r in td if r["depth"] == 5)
bu_mem = next(r for r in R["bu"] if r["N"] == 6_000_000 and r["backend"] == "mem")
bu_lmdb = next(r for r in R["bu"] if r["N"] == 6_000_000 and r["backend"] == "lmdb")
labels = ["top-down\n(distinct valid)", "Fandango", "bottom-up\n(lmdb)", "bottom-up\n(mem)"]
vals = [tdd["distinct_valid_per_sec"], R["fandango"]["valid_per_sec"],
        round(bu_lmdb["emitted_programs"]/bu_lmdb["seconds"]),
        round(bu_mem["emitted_programs"]/bu_mem["seconds"])]
cols = [C["td"], C["fandango"], C["lmdb"], C["mem"]]
bars = ax[0, 2].bar(labels, vals, color=cols)
ax[0, 2].set_yscale("log")
ax[0, 2].set_ylabel("valid programs / second (log)")
ax[0, 2].set_title("(c) Throughput of VALID programs")
for bar, v in zip(bars, vals):
    ax[0, 2].text(bar.get_x()+bar.get_width()/2, v, f"{v:,}", ha="center",
                  va="bottom", fontsize=8)

# ---- (1,0) lookup-isolated latency --------------------------------------
bk = {r["backend"]: r for r in R["bench"]}
backs = ["mem", "lmdb", "sqlite"]
x = range(len(backs)); w = 0.38
ax[1, 0].bar([i-w/2 for i in x], [bk[b]["point_lookups_per_sec"] for b in backs],
             w, label="point get(id)", color="#1f77b4")
ax[1, 0].bar([i+w/2 for i in x], [bk[b]["scan_items_per_sec"] for b in backs],
             w, label="index scan group()", color="#ff7f0e")
ax[1, 0].set_yscale("log"); ax[1, 0].set_xticks(list(x)); ax[1, 0].set_xticklabels(backs)
ax[1, 0].set_ylabel("operations / second (log)")
ax[1, 0].set_title("(d) Lookup cost, isolated from build\n(the RAM vs. disk speed gap)")
ax[1, 0].legend(fontsize=8)

# ---- (1,1) diversity: distinct skeletons --------------------------------
bu_div = [(r["N"]/1e6, r["distinct_skeletons"]) for r in R["bu"] if r["backend"] == "mem"]
bu_div.sort()
ax[1, 1].plot([a for a, _ in bu_div], [b for _, b in bu_div], "o-", color=C["bu"],
              label="bottom-up")
ax[1, 1].axhline(R["fandango"]["distinct_skeletons"], color=C["fandango"], ls="--",
                 label=f"Fandango (30s): {R['fandango']['distinct_skeletons']}")
ax[1, 1].axhline(tdd["distinct_skeletons"], color=C["td"], ls=":",
                 label=f"top-down d=5: {tdd['distinct_skeletons']}")
ax[1, 1].set_xlabel("components generated (millions)")
ax[1, 1].set_ylabel("distinct structural skeletons")
ax[1, 1].set_title("(e) Structural diversity\n(distinct program shapes found)")
ax[1, 1].legend(fontsize=8)

# ---- (1,2) memory reduction factor --------------------------------------
factors = []
for n in Ns:
    m = next(r["peak_rss_mb"] for r in R["bu"] if r["N"] == n and r["backend"] == "mem")
    l = next(r["peak_rss_mb"] for r in R["bu"] if r["N"] == n and r["backend"] == "lmdb")
    factors.append(m / l)
ax[1, 2].plot([n/1e6 for n in Ns], factors, "o-", color="#2ca02c")
ax[1, 2].set_xlabel("components in dictionary (millions)")
ax[1, 2].set_ylabel("RSS(mem) / RSS(lmdb)")
ax[1, 2].set_title("(f) Memory-reduction factor grows with\ndictionary size (externalization pays off)")
for n, fct in zip(Ns, factors):
    ax[1, 2].text(n/1e6, fct, f"{fct:.1f}x", ha="center", va="bottom", fontsize=8)

fig.suptitle("Bottom-up store-backed generation of well-scoped scriptsize-C "
             "programs vs. top-down (naive + Fandango)", fontsize=13, y=1.0)
fig.tight_layout(rect=[0, 0, 1, 0.98])
out = os.path.join(HERE, "phase1.png")
fig.savefig(out, bbox_inches="tight")
print("wrote", out)
