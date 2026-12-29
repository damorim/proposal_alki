#!/usr/bin/env python3
"""PoC driver for option (b): run the SAME generic engine (grammar_bottomup.py) on
the real-C int-core attribute theory (realc_int_spec.py) and check the gate:
  (1) engine-pooled bottom-up composition actually happens (typed component store),
  (2) 100% compiler-valid (-fsyntax-only),
  (3) 0 UBSan diagnostics on a sample,
  (4) deterministic across -O0/-O2 (UB-free behavior),
  (5) a usable generation throughput.
Writes temp .c files under --workdir (NOT /tmp) and cleans them up.

Usage: python3 poc_unify.py <workdir> [N_valid] [N_ub]
"""
import os as _os, sys as _sys  # bootstrap: make Alki's src/ importable when run from anywhere
_d = _os.path.dirname(_os.path.abspath(__file__))
while _d != _os.path.dirname(_d) and not _os.path.isfile(_os.path.join(_d, 'src', 'grammar_bottomup.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'src'))
import os, sys, time, subprocess, shutil, random

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from grammar_bottomup import load_grammar, saturate
from realc_int_spec import RealCIntSpec, CAP

HERE = os.path.dirname(os.path.abspath(__file__))
GRAMMAR = os.path.join(HERE, "grammars", "realc_int.grammar.json")


def which_cc(name):
    p = shutil.which(name)
    if not p:
        return None
    try:
        v = subprocess.run([p, "--version"], capture_output=True, text=True, timeout=20).stdout.splitlines()[0]
    except Exception:
        v = "?"
    return (p, v)


def syntax_ok(cc, path):
    r = subprocess.run([cc, "-fsyntax-only", "-w", path], capture_output=True, timeout=30)
    return r.returncode == 0


def ubsan_clean(cc, src, out):
    c = subprocess.run([cc, "-O0", "-fsanitize=undefined", "-fno-sanitize-recover=all",
                        "-w", src, "-o", out], capture_output=True, timeout=60)
    if c.returncode != 0:
        return None                          # compile failure (not a UB result)
    r = subprocess.run([out], capture_output=True, text=True, timeout=20)
    # a UBSan diagnostic prints "runtime error:" to stderr and (with -fno-sanitize-recover) aborts
    bad = ("runtime error:" in r.stderr) or (r.returncode != 0)
    return (not bad, r.stdout.strip())


def run_at(cc, src, out, opt):
    c = subprocess.run([cc, opt, "-w", src, "-o", out], capture_output=True, timeout=60)
    if c.returncode != 0:
        return None
    r = subprocess.run([out], capture_output=True, text=True, timeout=20)
    return r.stdout.strip() if r.returncode == 0 else None


def main():
    workdir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "poc_cfiles")
    N_valid = int(sys.argv[2]) if len(sys.argv) > 2 else 300
    N_ub = int(sys.argv[3]) if len(sys.argv) > 3 else 60
    os.makedirs(workdir, exist_ok=True)

    spec = RealCIntSpec()
    g = load_grammar(GRAMMAR)

    print("=" * 64)
    print("PoC: real C (int core) on the SAME engine via a RealCInt LangSpec")
    print("=" * 64)

    t0 = time.time()
    comp = saturate(g, spec, rounds=7, maxlen=200, per_alt=400, seed=0)
    t_sat = time.time() - t0
    print("\n[1] engine-pooled bottom-up saturation (%.3fs):" % t_sat)
    for nt in g["order"]:
        print("    %-8s %d components" % (nt, len(comp[nt])))
    # typed store is an ENGINE structure now (comp["#typed"], maintained in add()).
    tkeys = {k: len(v) for k, v in comp["#typed"].items() if isinstance(k, tuple) and k[0] == "expr"}
    print("    engine typed expr store (comp['#typed']):", tkeys)
    depth_example = max(comp["expr"].keys(), key=len)
    print("    deepest pooled expr:", depth_example[:90], "...")

    # end-to-end throughput: saturation + emission (not just sampling a warm pool)
    t0 = time.time()
    comp2 = saturate(g, spec, rounds=7, maxlen=200, per_alt=400, seed=3)
    progs = spec.emit(comp2, N_valid, seed=1)
    t_e2e = time.time() - t0
    rate = N_valid / t_e2e if t_e2e else float("inf")
    print("\n[2] END-TO-END throughput (saturate+emit): %d programs in %.3fs = %.0f programs/s"
          % (N_valid, t_e2e, rate))

    ccs = [c for c in (which_cc("clang"), which_cc("gcc")) if c]
    if not ccs:
        print("\n!! no C compiler found; cannot run validity/UB checks."); return
    for p, v in ccs:
        print("    compiler:", v)

    # [3] validity under -fsyntax-only (acceptance only; not a UB judgement)
    print("\n[3] validity (-fsyntax-only), N=%d:" % N_valid)
    valid_all = True
    for cc, v in ccs:
        ok = 0
        for i, prog in enumerate(progs):
            path = os.path.join(workdir, "v%d.c" % i)
            open(path, "w").write(prog)
            if syntax_ok(cc, path):
                ok += 1
        print("    %-10s %d/%d valid (%.1f%%)" % (os.path.basename(cc), ok, N_valid, 100.0 * ok / N_valid))
        valid_all = valid_all and (ok == N_valid)

    # [4] UBSan + [5] -O0/-O2 determinism, across EVERY available compiler
    sample = spec.emit(comp, N_ub, seed=7)
    ub_all = True; det_all = True
    for cc, v in ccs:
        ub_clean = 0; det_ok = 0; det_tot = 0
        for i, prog in enumerate(sample):
            src = os.path.join(workdir, "u%d.c" % i)
            open(src, "w").write(prog)
            res = ubsan_clean(cc, src, os.path.join(workdir, "u%d.out" % i))
            if res is not None and res[0]:
                ub_clean += 1
            o0 = run_at(cc, src, os.path.join(workdir, "a0"), "-O0")
            o2 = run_at(cc, src, os.path.join(workdir, "a2"), "-O2")
            if o0 is not None and o2 is not None:
                det_tot += 1
                if o0 == o2:
                    det_ok += 1
        print("\n[4] %-10s UBSan clean, N=%d: %d/%d" % (os.path.basename(cc), N_ub, ub_clean, N_ub))
        print("[5] %-10s deterministic -O0 vs -O2: %d/%d" % (os.path.basename(cc), det_ok, det_tot))
        ub_all = ub_all and (ub_clean == N_ub)
        det_all = det_all and (det_ok == det_tot == N_ub)

    # gate verdict: validity AND UBSan AND determinism must all pass on all compilers
    print("\n" + "=" * 64)
    gate = valid_all and ub_all and det_all
    print("GATE:", "PASS" if gate else "FAIL",
          "(validity=%s UBSan=%s determinism=%s)" % (valid_all, ub_all, det_all))
    print("Note: -fsyntax-only is acceptance, not a UB judgement; UBSan+determinism carry the")
    print("UB-free evidence. Cross-COMPILER (gcc vs clang) output equality is a server check.")
    print("=" * 64)
    return gate

    # cleanup temp c/out files
    for f in os.listdir(workdir):
        if f.startswith(("v", "u", "a")):
            try:
                os.remove(os.path.join(workdir, f))
            except OSError:
                pass


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
