#!/usr/bin/env python3
"""Does CHOOSING what to compile matter? Compilation is the coverage bottleneck (generation is
~1000x faster), so with a fixed compile budget of N programs we compare two selection policies
over the SAME large generated pool:
  * random  : compile N programs drawn uniformly (what the equal-time harness does today);
  * diverse : compile N programs chosen to MAXIMIZE structural diversity, by a cheap static
              signature (a bucketed histogram of language constructs + size) with NO compiler
              feedback -- so the 'no search / no feedback' property is preserved. Unique signatures
              are compiled first (farthest-first over the signature space), then the remainder.

This isolates the selection effect at equal #compiles. Generation speed is what makes selection
possible: only a generator that can over-produce valid programs cheaply has a pool to select from.

usage: cov_select.py <tool> <N_compile> <POOL> <workers>
  tool = alki | alki_engine | yarpgen | metamut | isla
Output: ~/freshgen/rq3_srcaware/<tool>.select.json . Scratch in /dev/shm.
"""
import os as _os, sys as _sys  # bootstrap: make Alki's src/ importable when run from anywhere
_d = _os.path.dirname(_os.path.abspath(__file__))
while _d != _os.path.dirname(_d) and not _os.path.isfile(_os.path.join(_d, 'src', 'grammar_bottomup.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'src'))
import os, sys, re, glob, time, random, subprocess, json
from multiprocessing import Pool

BUILD  = os.path.expanduser(os.environ.get("GCCBUILD", "~/gccbuild_cov"))
GCCDIR = os.path.join(BUILD, "gcc")
XGCC   = os.path.join(GCCDIR, "xgcc")
GCOV   = os.environ.get("GCOV", "gcov")
OUT    = os.path.expanduser("~/freshgen/rq3_srcaware")
FREE   = os.path.expanduser("~/freshgen")
YARP   = os.path.expanduser(os.environ.get("YARPBIN", "~/cbaselines/yarpgen/build/yarpgen"))
CORPUS = {"metamut": os.path.join(FREE, "metamut_corpus"), "isla": os.path.join(FREE, "isla_corpus")}

# cheap structural signature: bucketed counts of construct tokens + a length bucket.
SIG_TOKENS = [r"\bif\(", r"\bfor\(", r"\bwhile\(", r"\bswitch\(", r"\?", r"<<", r">>",
              r"/ ", r"% ", r" & ", r" \| ", r" \^ ", r"arr\[", r"st\.", r"vsum\(",
              r"pread\(", r"hfn\(", r"\(int\)", r"\(unsigned\)", r"\* ", r" \+ ", r" - "]
SIG_RX = [re.compile(t) for t in SIG_TOKENS]


def bucket(n):
    return 0 if n == 0 else 1 if n == 1 else 2 if n <= 3 else 3 if n <= 7 else 4


def signature(src):
    sig = tuple(bucket(len(rx.findall(src))) for rx in SIG_RX)
    return sig + (min(len(src) // 200, 8),)       # + coarse length bucket


def reset_gcda():
    for g in glob.glob(os.path.join(GCCDIR, "**", "*.gcda"), recursive=True):
        try: os.unlink(g)
        except OSError: pass


def compile_one(args):
    idx, src = args
    c = "/dev/shm/sel_%d_%d.c" % (os.getpid(), idx)
    o = "/dev/shm/sel_%d_%d.o" % (os.getpid(), idx)
    try:
        open(c, "w").write(src)
        r = subprocess.run([XGCC, "-B", GCCDIR, "-O3", "-w", "-c", c, "-o", o],
                           capture_output=True, text=True, timeout=30)
        return r.returncode == 0
    except Exception:
        return False
    finally:
        for p in (c, o):
            try: os.unlink(p)
            except OSError: pass


def gcov_one(objdir_base):
    objdir, base = objdir_base
    covered = set(); src = None
    try:
        out = subprocess.run([GCOV, "-t", "-o", objdir, base], cwd=objdir,
                             capture_output=True, text=True, timeout=120).stdout
    except Exception:
        return covered
    for line in out.splitlines():
        m = re.match(r"\s*([^:]+):\s*(\d+):(.*)", line)
        if not m:
            continue
        cnt, lineno, rest = m.group(1).strip(), int(m.group(2)), m.group(3)
        if lineno == 0:
            sm = re.match(r"Source:(.*)", rest.strip())
            if sm: src = os.path.normpath(sm.group(1))
            continue
        if src is None or cnt in ("-", "#####"):
            continue
        c = cnt.rstrip("*")
        if c.isdigit() and int(c) > 0:
            covered.add((os.path.basename(src), lineno))
    return covered


def gen_pool(tool, pool, W):
    """Produce POOL candidate sources (valid). Returns list of source strings."""
    if tool in ("metamut", "isla"):
        files = sorted(glob.glob(os.path.join(CORPUS[tool], "*.c")))
        out = []
        for fp in files[:pool]:
            try: out.append(open(fp).read())
            except OSError: pass
        return out
    if tool == "alki":
        sys.path.insert(0, FREE)
        import alki_generator as G
        return [G.generate(random.Random(i + 1)) for i in range(pool)]
    if tool == "alki_engine":
        sys.path.insert(0, FREE)
        import grammar_bottomup as A
        from realc_rich import RealCRichSpec
        spec = RealCRichSpec()
        g = A.load_grammar(os.path.join(FREE, "grammars", "realc_rich.grammar.json"))
        out = []
        r = 0
        while len(out) < pool:
            comp = A.saturate(g, spec, maxlen=180, per_alt=500, seed=r + 1)
            out += spec.emit(comp, min(4000, pool - len(out)), seed=1000 + r, target_len=360)
            r += 1
        return out[:pool]
    if tool == "yarpgen":
        import tempfile, shutil
        out = []
        for i in range(pool):
            d = tempfile.mkdtemp(dir="/dev/shm", prefix="yg_")
            try:
                rr = subprocess.run([YARP, "--std=c", "-s", str(100000 + i), "-o", d],
                                    capture_output=True, text=True, timeout=30)
                func = os.path.join(d, "func.c")
                if rr.returncode == 0 and os.path.exists(func):
                    src = open(func).read()
                    inc = os.path.join(d, "init.h")
                    if os.path.exists(inc):
                        src = src.replace('#include "init.h"', open(inc).read())
                    out.append(src)
            except Exception:
                pass
            finally:
                shutil.rmtree(d, ignore_errors=True)
        return out
    raise SystemExit("unknown tool " + tool)


def diverse_order(srcs):
    """Farthest-first-ish: emit one representative per distinct signature (round 0), then a second
    per signature (round 1), etc. Maximizes structural variety early in the order."""
    buckets = {}
    for i, s in enumerate(srcs):
        buckets.setdefault(signature(s), []).append(i)
    order = []
    keys = list(buckets.values())
    k = 0
    while any(k < len(b) for b in keys):
        for b in keys:
            if k < len(b):
                order.append(b[k])
        k += 1
    return order, len(buckets)


def cover_order(srcs, order, N, W):
    reset_gcda()
    objs = [(os.path.dirname(g), os.path.basename(g)[:-5])
            for g in glob.glob(os.path.join(GCCDIR, "**", "*.gcno"), recursive=True)]
    picked = [(i, srcs[i]) for i in order[:N]]
    valid = 0
    with Pool(W) as pool:
        for ok in pool.imap_unordered(compile_one, picked, chunksize=4):
            valid += (1 if ok else 0)
    covered = set()
    with Pool(W) as pool:
        for s in pool.imap_unordered(gcov_one, objs, chunksize=4):
            covered |= s
    return valid, len(covered)


def main():
    tool = sys.argv[1]; N = int(sys.argv[2]); POOL = int(sys.argv[3]); W = int(sys.argv[4]) if len(sys.argv) > 4 else 24
    os.makedirs(OUT, exist_ok=True)
    t0 = time.time()
    print("[%s] generating pool of %d..." % (tool, POOL), flush=True)
    srcs = gen_pool(tool, POOL, W)
    gen_s = round(time.time() - t0, 1)
    dorder, nsig = diverse_order(srcs)
    rorder = list(range(len(srcs))); random.Random(7).shuffle(rorder)
    print("[%s] pool=%d distinct_signatures=%d gen=%.1fs; compiling N=%d each way..."
          % (tool, len(srcs), nsig, gen_s, N), flush=True)
    rv, rc = cover_order(srcs, rorder, N, W)
    dv, dc = cover_order(srcs, dorder, N, W)
    res = {"tool": tool, "N_compile": N, "pool": len(srcs), "distinct_signatures": nsig,
           "gen_secs": gen_s, "random": {"valid": rv, "covered": rc},
           "diverse": {"valid": dv, "covered": dc},
           "delta_lines": dc - rc, "delta_pct": round(100 * (dc - rc) / rc, 2) if rc else 0}
    json.dump(res, open(os.path.join(OUT, "%s.select.json" % tool), "w"), indent=2)
    print("[%s] DONE random=%d diverse=%d delta=%+d (%+.2f%%) distinct_sigs=%d/%d"
          % (tool, rc, dc, dc - rc, res["delta_pct"], nsig, len(srcs)), flush=True)


if __name__ == "__main__":
    main()
