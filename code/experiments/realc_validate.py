#!/usr/bin/env python3
"""Validate RealCSpec output on the shared engine: syntax (gcc & clang), runtime
UB-freedom (UBSan+ASan), and feature incidence. Sound validity oracle in the RQ2
style. usage: realc_validate.py <N> [gcc] [clang]"""
import os as _os, sys as _sys  # bootstrap: make Alki's src/ importable when run from anywhere
_d = _os.path.dirname(_os.path.abspath(__file__))
while _d != _os.path.dirname(_d) and not _os.path.isfile(_os.path.join(_d, 'src', 'grammar_bottomup.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'src'))
import os, sys, subprocess, random, statistics, math, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from grammar_bottomup import load_grammar, saturate
# SPEC/GRAMMAR selectable so the same harness validates the integer fragment (realc) and the
# control-flow-rich Option A generator (realc_rich). Default: realc_rich.
_SPEC = os.environ.get("RC_SPEC", "realc_rich")
if _SPEC == "realc_rich":
    from realc_rich import RealCRichSpec as _Spec
    _GRAMMAR = "realc_rich.grammar.json"
else:
    from realc_spec import RealCSpec as _Spec
    _GRAMMAR = "realc.grammar.json"

N = int(sys.argv[1]) if len(sys.argv) > 1 else 200
GCC = sys.argv[2] if len(sys.argv) > 2 else "gcc"
CLANG = sys.argv[3] if len(sys.argv) > 3 else "clang"
HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.environ.get("REALC_WORK", "/dev/shm/realc_val_%d" % os.getpid())
os.makedirs(WORK, exist_ok=True)


def wilson(k, n, z=1.96):
    if n == 0: return (0.0, 0.0, 0.0)
    p = k / n; d = 1 + z*z/n; c = p + z*z/(2*n)
    hw = z*math.sqrt(p*(1-p)/n + z*z/(4*n*n))
    return (round(100*p, 2), round(100*(c-hw)/d, 2), round(100*(c+hw)/d, 2))


def syn_ok(cc, src):
    try:
        return subprocess.run(["bash", "-c", "ulimit -t 20; exec %s -x c - -fsyntax-only -w" % cc],
                              input=src, capture_output=True, text=True, timeout=25).returncode == 0
    except Exception:
        return False


def run_clean(src, i):
    """compile with sanitizers and run; return True if exit 0 and no sanitizer diagnostic."""
    exe = os.path.join(WORK, "s%d" % i)
    try:
        c = subprocess.run([CLANG, "-x", "c", "-", "-O1", "-w",
                            "-fsanitize=undefined,address", "-fno-sanitize-recover=all",
                            "-o", exe], input=src, capture_output=True, text=True, timeout=60)
        if c.returncode != 0:
            return None                              # couldn't build sanitized (skip, not a UB signal)
        r = subprocess.run([exe], capture_output=True, text=True, timeout=20,
                           env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0"})
        diag = ("runtime error" in r.stderr or "AddressSanitizer" in r.stderr
                or "UndefinedBehaviorSanitizer" in r.stderr)
        return (r.returncode == 0 and not diag)
    except Exception:
        return None
    finally:
        try: os.unlink(exe)
        except OSError: pass


FEATS = {"array": re.compile(r"\barr\["), "struct": re.compile(r"\bst\.[abc]"),
         "unsigned": re.compile(r"\bui[01]\b|\d+u\b"), "vector": re.compile(r"\bvsum\(|\bvv[01]\b"),
         "signed_mul": re.compile(r"\* "), "char": re.compile(r"\bch0\b|st\.c")}

if __name__ == "__main__":
    spec = _Spec()
    g = load_grammar(os.path.join(HERE, "grammars", _GRAMMAR))
    # multiple saturations with different seeds => a more diverse component pool for a large N
    progs = []
    rounds = max(1, N // 2000)
    for r in range(rounds):
        comp = saturate(g, spec, maxlen=160, per_alt=500, seed=r + 1)
        progs += spec.emit(comp, (N // rounds) + 1, seed=1000 + r)
    progs = progs[:N]
    both = cl = gc = 0
    san_ok = san_total = 0
    feat = {k: 0 for k in FEATS}
    sizes = []
    for i, p in enumerate(progs):
        sizes.append(len(p))
        a = syn_ok(GCC, p); b = syn_ok(CLANG, p)
        cl += b; gc += a; both += (a and b)
        for k, rx in FEATS.items():
            if rx.search(p):
                feat[k] += 1
        if i < int(os.environ.get("SAN_N", "400")):  # sanitizer sample (expensive)
            res = run_clean(p, i)
            if res is not None:
                san_total += 1; san_ok += (1 if res else 0)
    vp, lo, hi = wilson(both, len(progs))
    up, ulo, uhi = wilson(san_ok, san_total)
    try: os.rmdir(WORK)
    except OSError: pass
    print("N=%d  gcc=%s clang=%s" % (len(progs), GCC, CLANG))
    print("two-compiler syntactic validity: %.2f%%  (gcc %.2f, clang %.2f)  Wilson95 [%.2f, %.2f]" % (
        vp, 100*gc/len(progs), 100*cl/len(progs), lo, hi))
    print("sanitizer-clean (UBSan+ASan) on %d runnable: %.2f%%  Wilson95 [%.2f, %.2f]" % (
        san_total, up, ulo, uhi))
    print("mean size: %d chars" % round(statistics.mean(sizes)))
    print("feature incidence:")
    for k in FEATS:
        print("  %-10s %.1f%%" % (k, 100*feat[k]/len(progs)))
