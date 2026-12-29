#!/usr/bin/env python3
"""RQ3 EQUAL-TIME source-aware coverage (rigor fix: fixed-count coverage lets a slower or
lower-validity tool 'try more' for free). Each tool gets the SAME wall-clock budget T for
generate+compile through the instrumented gcc; we union the source-aware (file,line) coverage
reached in T and report how many valid programs each got.

From-scratch generators produce unboundedly on the clock (their real generation cost counts):
  alki        -> alki_generator.generate              (procedural real-C generator)
  alki_engine -> realc_rich: the shared ENGINE + an attribute theory (Option A)
  yarpgen     -> yarpgen --std=c -s SEED -o DIR, init.h inlined into func.c
Seed-based / solver tools are replayed from their saved snapshot (labeled; a finite corpus can
saturate before T, which we report):
  metamut, isla -> stream the saved corpus once

usage: cov_equaltime.py <tool> <T_seconds> [workers]
Output: ~/freshgen/rq3_srcaware/<tool>.eqtime.set + .eqtime.json . All scratch in /dev/shm.
"""
import os as _os, sys as _sys  # bootstrap: make Alki's src/ importable when run from anywhere
_d = _os.path.dirname(_os.path.abspath(__file__))
while _d != _os.path.dirname(_d) and not _os.path.isfile(_os.path.join(_d, 'src', 'grammar_bottomup.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'src'))
import os, sys, re, glob, time, random, subprocess, json, tempfile, shutil
from multiprocessing import Pool

BUILD  = os.path.expanduser(os.environ.get("GCCBUILD", "~/gccbuild_cov"))
GCCDIR = os.path.join(BUILD, "gcc")
XGCC   = os.path.join(GCCDIR, "xgcc")
GCOV   = os.environ.get("GCOV", "gcov")
TAG    = os.environ.get("COVTAG", "eqtime")     # output suffix, so dev vs held-out don't clash
OUT    = os.path.expanduser("~/freshgen/rq3_srcaware")
FREE   = os.path.expanduser("~/freshgen")
YARP   = os.path.expanduser(os.environ.get("YARPBIN", "~/cbaselines/yarpgen/build/yarpgen"))
CORPUS = {"metamut": os.path.join(FREE, "metamut_corpus"),
          "isla":    os.path.join(FREE, "isla_corpus")}

BACK = re.compile(r"(^|/)(config/i386/|rtl|reload|lra|regalloc|ira|cfgrtl|sched-|reg-stack|"
                  r"final\.|dwarf2|varasm|recog|postreload|mode-switching|combine\.)")
MID  = re.compile(r"(^|/)(tree-|gimple|ipa-|cfgexpand|gimplify|omp|sanopt|tree\.|cgraph|"
                  r"fold-const|gimple-|value-|vr-values|tree-ssa|tree-vect|graphite|match\.pd)")
FRONT= re.compile(r"(^|/)(c/|c-family/|c-|cp/|parse|cpp)")


def stage_of(path):
    if BACK.search(path):  return "back"
    if FRONT.search(path): return "front"
    if MID.search(path):   return "middle"
    return "other"


def reset_gcda():
    for g in glob.glob(os.path.join(GCCDIR, "**", "*.gcda"), recursive=True):
        try: os.unlink(g)
        except OSError: pass


# ---- per-tool source production (generation cost is paid INSIDE the timed worker) ----
_CORPUS_FILES = None
_RC_COMP = None
_RC_SPEC = None
def _corpus_files(tool):
    global _CORPUS_FILES
    if _CORPUS_FILES is None:
        _CORPUS_FILES = sorted(glob.glob(os.path.join(CORPUS[tool], "*.c")))
    return _CORPUS_FILES


def produce(tool, idx):
    if tool == "alki":
        sys.path.insert(0, FREE)
        import alki_generator as G
        return G.generate(random.Random(idx + 1))
    if tool == "alki_engine":
        global _RC_COMP, _RC_SPEC
        if _RC_COMP is None:
            sys.path.insert(0, FREE)
            import grammar_bottomup as A
            from realc_rich import RealCRichSpec
            _RC_SPEC = RealCRichSpec()
            g = A.load_grammar(os.path.join(FREE, "grammars", "realc_rich.grammar.json"))
            _RC_COMP = A.saturate(g, _RC_SPEC, maxlen=160, per_alt=500,
                                  seed=(os.getpid() % 997) + 1)   # saturate ONCE per worker
        progs = _RC_SPEC.emit(_RC_COMP, 1, seed=idx + 1)
        return progs[0] if progs else None
    if tool == "yarpgen":
        d = tempfile.mkdtemp(dir="/dev/shm", prefix="yg_")
        try:
            r = subprocess.run([YARP, "--std=c", "-s", str(100000 + idx), "-o", d],
                               capture_output=True, text=True, timeout=30)
            if r.returncode != 0:
                return None
            func = os.path.join(d, "func.c")
            if not os.path.exists(func):
                return None
            src = open(func).read()
            inc = os.path.join(d, "init.h")
            if os.path.exists(inc):               # inline init.h so func.c is self-contained
                src = src.replace('#include "init.h"', open(inc).read())
            return src
        except Exception:
            return None
        finally:
            shutil.rmtree(d, ignore_errors=True)
    # replay tools
    files = _corpus_files(tool)
    if idx >= len(files):
        return "__EXHAUSTED__"
    try:
        return open(files[idx]).read()
    except OSError:
        return None


def work(args):
    tool, idx = args
    src = produce(tool, idx)
    if src == "__EXHAUSTED__":
        return ("exhausted", False)
    if not src:
        return (False, True)
    c = "/dev/shm/eq_%d_%d.c" % (os.getpid(), idx)
    o = "/dev/shm/eq_%d_%d.o" % (os.getpid(), idx)
    try:
        open(c, "w").write(src)
        r = subprocess.run([XGCC, "-B", GCCDIR, "-O3", "-w", "-c", c, "-o", o],
                           capture_output=True, text=True, timeout=30)
        return (r.returncode == 0, True)
    except Exception:
        return (False, True)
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
            if sm:
                src = os.path.normpath(sm.group(1))
            continue
        if src is None or cnt in ("-", "#####"):
            continue
        c = cnt.rstrip("*")
        if c.isdigit() and int(c) > 0:
            covered.add((os.path.basename(src), lineno))
    return covered


def main():
    tool = sys.argv[1]; T = float(sys.argv[2]); W = int(sys.argv[3]) if len(sys.argv) > 3 else 24
    os.makedirs(OUT, exist_ok=True)
    reset_gcda()
    objs = [(os.path.dirname(g), os.path.basename(g)[:-5])
            for g in glob.glob(os.path.join(GCCDIR, "**", "*.gcno"), recursive=True)]
    print("[%s] %d instrumented objects; equal-time budget T=%.0fs W=%d" % (tool, len(objs), T, W),
          flush=True)

    def feed():
        i = 0; t0 = time.time()
        while time.time() - t0 < T:
            yield (tool, i); i += 1

    valid = attempted = 0; exhausted = False; t0 = time.time()
    with Pool(W) as pool:
        for ok, had in pool.imap_unordered(work, feed(), chunksize=2):
            if ok == "exhausted":
                exhausted = True
                continue
            attempted += 1
            valid += (1 if ok else 0)
    gen_secs = round(time.time() - t0, 1)
    print("[%s] T elapsed=%.0fs  attempted=%d  valid=%d  exhausted=%s; extracting coverage..."
          % (tool, gen_secs, attempted, valid, exhausted), flush=True)

    covered = set()
    with Pool(W) as pool:
        for s in pool.imap_unordered(gcov_one, objs, chunksize=4):
            covered |= s
    by_stage = {}
    with open(os.path.join(OUT, "%s.%s.set" % (tool, TAG)), "w") as f:
        for src, ln in sorted(covered):
            f.write("%s:%d\n" % (src, ln))
            by_stage[stage_of(src)] = by_stage.get(stage_of(src), 0) + 1
    summ = {"tool": tool, "T": T, "workers": W, "elapsed": gen_secs, "attempted": attempted,
            "valid_compiled": valid, "corpus_exhausted": exhausted,
            "covered_src_lines": len(covered), "by_stage": by_stage}
    json.dump(summ, open(os.path.join(OUT, "%s.%s.json" % (tool, TAG)), "w"), indent=2)
    print("[%s] DONE covered=%d valid=%d exhausted=%s %s"
          % (tool, len(covered), valid, exhausted, by_stage), flush=True)


if __name__ == "__main__":
    main()
