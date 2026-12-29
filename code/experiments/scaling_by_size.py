#!/usr/bin/env python3
"""
The fair comparison the length-knob enables: how validity and throughput scale
with PROGRAM SIZE for bottom-up (size is a knob) vs. Fandango (size pushed via
--max-nodes).  Thesis: top-down's validity/throughput collapse as programs grow
(scope constraints get exponentially harder), while bottom-up stays 100% valid
and degrades only ~1/L.  Writes scaling.json + scaling.png.
"""
import os as _os, sys as _sys  # bootstrap: make Alki's src/ importable when run from anywhere
_d = _os.path.dirname(_os.path.abspath(__file__))
while _d != _os.path.dirname(_d) and not _os.path.isfile(_os.path.join(_d, 'src', 'grammar_bottomup.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'src'))
import json, os, re, subprocess, sys, statistics, signal

HERE = os.path.dirname(os.path.abspath(__file__))
EXP = os.path.join(HERE, "scriptsizec_experiment.py")
sys.path.insert(0, HERE)
from scriptsizec import clang_ok

def grammar():
    for root, _, files in os.walk("/private/tmp/claude-502"):
        if "scriptsizec.fan" in files:
            return os.path.join(root, "scriptsizec.fan")

def bu_point(target_len, seconds=4):
    r = subprocess.run([sys.executable, EXP, "--mode", "bu_sized", "--backend",
                        "lmdb", "--target-len", str(target_len), "--emit",
                        "100000000", "--seconds", str(seconds), "--warmup-n",
                        "300000", "--validate", "40"], capture_output=True, text=True)
    d = json.loads(r.stdout.strip().splitlines()[-1])
    return {"size": d["prog_len_mean"], "max_size": d["prog_len_max"],
            "validity": d["clang_valid"] / d["validated"] if d["validated"] else None,
            "valid_per_sec": d["programs_per_sec"],   # 100% valid -> all count
            "target": target_len}

def _run_timed(cmd, seconds, hard_extra=20):
    """Run cmd (wrapped in /usr/bin/time -l), hard-killing the whole process
    group if it overruns -- Fandango's --stop-after-seconds is only checked at
    generation boundaries, so large --max-nodes can hang past the soft budget."""
    p = subprocess.Popen(["/usr/bin/time", "-l"] + cmd, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        out, err = p.communicate(timeout=seconds + hard_extra)
        return out, err, False
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(p.pid), signal.SIGKILL)
        except ProcessLookupError:
            pass
        out, err = p.communicate()
        return out, err, True      # timed_out=True

def fandango_default(seconds=25, extra=None):
    """Run Fandango at DEFAULTS (no GA flags) and bucket its own output by
    program length -> validity and throughput per size bucket."""
    cmd = ["fandango", "fuzz", "-f", grammar(),
           "-n", "500000", "--stop-after-seconds", str(seconds)]
    if extra:
        cmd += extra
    stdout, stderr, timed_out = _run_timed(cmd, seconds)
    sols = [l for l in stdout.splitlines() if l.strip()]
    real = None
    for ln in stderr.splitlines():
        m = re.search(r"([\d.]+)\s+real", ln)
        if m: real = float(m.group(1))
    if real is None:
        real = seconds
    if not sols:
        return {"overall": None, "buckets": [], "timed_out": timed_out}
    # clang-check a sample that spans the length range
    idx = sorted(range(len(sols)), key=lambda i: len(sols[i]))
    sample_i = idx[:: max(1, len(idx) // 500)]              # spread across lengths
    checked = {i: clang_ok(sols[i]) for i in sample_i}
    lens = [len(s) for s in sols]
    overall = {
        "size_mean": round(statistics.mean(lens), 1), "size_max": max(lens),
        "validity": round(sum(checked.values()) / len(checked), 4),
        "n": len(sols), "seconds": round(real, 1), "timed_out": timed_out,
        "valid_per_sec": round(len(sols) * (sum(checked.values())/len(checked)) / real, 2),
    }
    # size buckets (by char length)
    edges = [0, 15, 25, 40, 70, 120, 10**9]
    buckets = []
    for lo, hi in zip(edges, edges[1:]):
        inb = [i for i in sol_range(sols) if lo <= len(sols[i]) < hi]
        chk = [checked[i] for i in sample_i if lo <= len(sols[i]) < hi]
        if not inb or not chk:
            continue
        v = sum(chk) / len(chk)
        buckets.append({
            "size": round(statistics.mean([len(sols[i]) for i in inb]), 1),
            "validity": v, "n": len(inb),
            "valid_per_sec": round(len(inb) * v / real, 2),
        })
    return {"overall": overall, "buckets": buckets}

def sol_range(sols):
    return range(len(sols))

def main():
    res = {"bu": [], "fandango_default": None, "fandango_push": []}
    print(">> bottom-up size sweep (size = knob)")
    for L in (40, 80, 160, 320, 640, 1280, 2560, 5120):
        p = bu_point(L); res["bu"].append(p)
        print(f"   target={L:>5} achieved_mean={p['size']:>7} max={p['max_size']:>6} "
              f"valid={p['validity']:.0%} progs/s={p['valid_per_sec']:>8,}")

    print(">> Fandango at DEFAULTS (no GA flags), bucketed by output length")
    fz = fandango_default(25); res["fandango_default"] = fz
    o = fz["overall"]
    print(f"   default: n={o['n']} mean_size={o['size_mean']} max_size={o['size_max']} "
          f"validity={o['validity']:.0%} valid/s={o['valid_per_sec']}")
    for b in fz["buckets"]:
        print(f"     bucket size~{b['size']:>6}: valid={b['validity']:.0%} "
              f"valid/s={b['valid_per_sec']:>7} n={b['n']}")

    print(">> probe: can Fandango go BIGGER than default? (--max-nodes ABOVE default)")
    for mn in (200, 400, 800):
        p = fandango_default(10, extra=["--max-nodes", str(mn)])
        if p["overall"]:
            oo = p["overall"]
            res["fandango_push"].append({"max_nodes": mn, **oo})
            print(f"   --max-nodes {mn:>4}: n={oo['n']} max_size={oo['size_max']} "
                  f"mean={oo['size_mean']} valid/s={oo['valid_per_sec']} "
                  f"{'(HUNG past budget, killed)' if oo.get('timed_out') else ''}")
        else:
            res["fandango_push"].append({"max_nodes": mn, "n": 0,
                                         "timed_out": p.get("timed_out")})
            print(f"   --max-nodes {mn:>4}: no solutions "
                  f"{'(HUNG past budget, killed)' if p.get('timed_out') else ''}")
    json.dump(res, open(os.path.join(HERE, "scaling.json"), "w"), indent=2)

    import matplotlib; matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 10})
    B, F = "#2ca02c", "#9467bd"
    fig, ax = plt.subplots(1, 3, figsize=(16, 4.8))

    bx = [p["size"] for p in res["bu"]]
    fb = res["fandango_default"]["buckets"]
    fx = [b["size"] for b in fb]

    ax[0].plot(bx, [p["validity"]*100 for p in res["bu"]], "o-", color=B, label="bottom-up (lmdb)")
    ax[0].plot(fx, [b["validity"]*100 for b in fb], "s-", color=F, label="Fandango (defaults)")
    ax[0].set_xscale("log"); ax[0].set_xlabel("mean program size (chars, log)")
    ax[0].set_ylabel("% valid (clang)"); ax[0].set_ylim(0, 105)
    ax[0].set_title("(a) Validity vs. program size"); ax[0].grid(alpha=0.3); ax[0].legend()

    ax[1].plot(bx, [p["valid_per_sec"] for p in res["bu"]], "o-", color=B, label="bottom-up (lmdb)")
    ax[1].plot(fx, [b["valid_per_sec"] for b in fb], "s-", color=F, label="Fandango (defaults)")
    ax[1].set_xscale("log"); ax[1].set_yscale("log")
    ax[1].set_xlabel("mean program size (chars, log)")
    ax[1].set_ylabel("valid programs / sec (log)")
    ax[1].set_title("(b) Throughput of valid programs vs. size"); ax[1].grid(alpha=0.3); ax[1].legend()

    bu_max = max(p["max_size"] for p in res["bu"])
    fz_max = res["fandango_default"]["overall"]["size_max"]
    fz_push = max((p.get("size_max", 0) or 0) for p in res["fandango_push"]) if res["fandango_push"] else 0
    bars = ax[2].bar(["bottom-up", "Fandango\n(defaults)", "Fandango\n(push size)"],
                     [bu_max, fz_max, fz_push], color=[B, F, "#c5b0d5"])
    ax[2].set_yscale("log"); ax[2].set_ylabel("largest valid program reached (chars, log)")
    ax[2].set_title("(c) Largest program each can produce"); ax[2].grid(axis="y", alpha=0.3)
    for b, v in zip(bars, [bu_max, fz_max, fz_push]):
        ax[2].text(b.get_x()+b.get_width()/2, v, f"{v:,}", ha="center", va="bottom")

    fig.suptitle("Scaling with program size: bottom-up (size = a knob) vs. Fandango "
                 "AT DEFAULTS on scriptsize-C", fontsize=12.5)
    fig.tight_layout(rect=[0, 0, 1, 0.95])
    fig.savefig(os.path.join(HERE, "scaling.png"), bbox_inches="tight")
    print("wrote scaling.png")

if __name__ == "__main__":
    main()
