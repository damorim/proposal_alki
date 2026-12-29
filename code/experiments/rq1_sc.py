#!/usr/bin/env python3
"""scriptsize-C measured by the SAME protocol as rq1_run.py's four subjects, so all
five subjects share one configuration and one measurement basis:

  * component library via bu.saturate(rounds=16, maxlen=40, per_alt=800)  [identical]
  * complete programs composed to a target length via the bottom-up composer
    (grammar_bottomup.emit_interleaved), the scriptsize-C analogue of emit_deep
  * SPEED     = steady-state emission inputs/sec over a BUDGET-second window
                (one-time store build excluded), x sampled validity
  * VALIDITY  = % of a 300-sample accepted by the clang reference oracle (clang_ok)
  * DIVERSITY = k-path@4 via Fandango's compute_coverage on scriptsizec.fan   [identical metric]
  * LENGTH    = mean length of valid outputs

Seedable via RQ1_SEED (Tachyon saturate+emit AND Fandango --random-seed); ISLa is the
recorded transcript (unchanged). One coherent (speed, valid, kpath, len) tuple per seed.
"""
import os as _os, sys as _sys  # bootstrap: make Alki's src/ importable when run from anywhere
_d = _os.path.dirname(_os.path.abspath(__file__))
while _d != _os.path.dirname(_d) and not _os.path.isfile(_os.path.join(_d, 'src', 'grammar_bottomup.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'src'))
import os, sys, time, json, glob, statistics, subprocess, tempfile, shutil
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import grammar_bottomup as bu
import metrics
from scriptsizec import clang_ok
from compare_all import grammar_path          # path to scriptsizec.fan

SEED        = int(os.environ.get("RQ1_SEED", "0"))
BUDGET      = int(os.environ.get("RQ1_BUDGET", "20"))
N_COV       = 1500
VALID_CAP   = 300            # clang is a subprocess per input, like tar's bsdtar cap
TARGET_LEN  = 200            # compose-to-target length: best k-path for scriptsize-C
                             # (k-path plateaus ~35% by here; same per-subject tuning the
                             #  four other subjects use via OPT_TARGET)
FAN         = grammar_path()
SCG         = os.path.join(HERE, "scriptsizec.grammar.json")


def _validity_len(strings):
    sample = strings[:VALID_CAP]
    flags = []
    for s in sample:
        try:
            flags.append(bool(clang_ok(s)))
        except Exception:
            flags.append(False)
    vpct = 100 * sum(flags) / len(sample) if sample else None
    valids = [s for s, ok in zip(sample, flags) if ok]
    lens = [len(s) for s in valids] or [len(s) for s in sample] or [0]
    return vpct, statistics.mean(lens), sum(flags), len(sample)


def tachyon_row():
    t0 = time.time()
    g = bu.load_grammar(SCG)
    comp = bu.saturate(g, rounds=16, maxlen=40, per_alt=800, seed=SEED)   # identical params
    build_s = time.time() - t0
    progs = list(bu.emit_interleaved(comp, N_COV, target_len=TARGET_LEN, seed=SEED))
    vpct, mlen, nvalid, nsamp = _validity_len(progs)
    cov = metrics.kpath_coverage(progs[:N_COV], k=4, fan_path=FAN)
    # steady-state emission throughput over a BUDGET-second window (build excluded)
    emitted = 0; i = SEED; t1 = time.time(); deadline = t1 + BUDGET
    while time.time() < deadline:
        emitted += len(list(bu.emit_interleaved(comp, 256, target_len=TARGET_LEN, seed=i)))
        i += 1
    emit_s = time.time() - t1
    emit_per_s = emitted / emit_s if emit_s else None
    speed_valid = round(emit_per_s * (vpct / 100), 1) if (emit_per_s and vpct is not None) else None
    return {"tool": "Tachyon", "live": True, "variant": "optimized",
            "speed_valid_per_s": speed_valid,
            "validity_pct": round(vpct, 1) if vpct is not None else None,
            "kpath4": cov["coverage"], "kpath4_parsed": cov.get("parsed"),
            "mean_len": round(mlen, 1), "valid_count": nvalid, "valid_sampled": nsamp,
            "build_s": round(build_s, 3), "emit_per_s": round(emit_per_s, 1),
            "n_emitted": emitted, "emit_s": round(emit_s, 1), "target_len": TARGET_LEN}


def fandango_row():
    outdir = tempfile.mkdtemp(prefix="fan_sc_")
    cmd = ["fandango", "fuzz", "-f", FAN, "-n", "500000", "-d", outdir,
           "--stop-after-seconds", str(BUDGET), "--random-seed", str(SEED)]
    t0 = time.time(); subprocess.run(cmd, capture_output=True); el = time.time() - t0
    files = sorted(glob.glob(os.path.join(outdir, "*")))
    strings = [open(f, encoding="utf-8", errors="replace").read() for f in files]
    shutil.rmtree(outdir, ignore_errors=True)
    n = len(strings)
    vpct, mlen, nvalid, nsamp = _validity_len(strings)
    cov = metrics.kpath_coverage(strings[:N_COV], k=4, fan_path=FAN)
    speed = round(n * (vpct / 100) / el, 1) if (vpct is not None and el) else None
    return {"tool": "Fandango", "live": True, "speed_valid_per_s": speed,
            "validity_pct": round(vpct, 1) if vpct is not None else None,
            "kpath4": cov["coverage"], "kpath4_parsed": cov.get("parsed"),
            "mean_len": round(mlen, 1), "n": n, "elapsed_s": round(el, 1)}


def main():
    rows = {"Fandango": fandango_row(), "Tachyon_optimized": tachyon_row()}
    out = {"seed": SEED, "budget": BUDGET, "subjects": {"scriptsizec": rows}}
    json.dump(out, open(os.path.join(HERE, os.environ.get("RQ1_OUT", "rq1_sc.json")), "w"), indent=2)
    for k, r in rows.items():
        print(f"{k:18} speed={r.get('speed_valid_per_s')} valid={r.get('validity_pct')} "
              f"kpath={r.get('kpath4')} len={r.get('mean_len')} emit/s={r.get('emit_per_s')}")


if __name__ == "__main__":
    main()
