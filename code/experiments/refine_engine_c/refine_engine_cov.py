#!/usr/bin/env python3
"""Measure non-tool GCC coverage of the SHARED ENGINE (#1: grammar_bottomup + a C
attribute theory) at a fixed program budget, through the instrumented gcc on fas09.

This is the baseline + per-iteration metric for the coverage-refinement experiment
(can #1 be coverage-refined to reach YARPGen/#2 while staying valid-by-construction?).
It reuses the proven compile/gcov pieces from cov_select.py and the non-tool TOOL
filter from keystone_c_ab.py, so its non-tool count is comparable to the matched-budget
logs (engine 195.5k / reference 234.5k / yarpgen 211.4k, 300-program seeds 1-3).

Usage: refine_engine_cov.py N [SEED] [WORKERS] [THEORY_MODULE:CLASS] [GRAMMAR]
  THEORY default realc_rich:RealCRichSpec
  GRAMMAR default ~/freshgen/grammars/realc_rich.grammar.json
  env FLAGS (default "-O3"), GCCBUILD (default ~/gccbuild_cov), GCOV (default gcov)

Runs ON fas09. Scratch in /dev/shm, written-compiled-deleted per file (never /tmp,
never accumulates). Prints one JSON line and writes a result JSON under ~/freshgen.
"""
import os, sys, re, glob, time, random, json, subprocess, importlib
from multiprocessing import Pool

FREE = os.path.expanduser("~/freshgen")
sys.path.insert(0, FREE)
BUILD = os.path.expanduser(os.environ.get("GCCBUILD", "~/gccbuild_cov"))
GCCDIR = os.path.join(BUILD, "gcc"); XGCC = os.path.join(GCCDIR, "xgcc")
GCOV = os.environ.get("GCOV", "gcov")
FLAGS = os.environ.get("FLAGS", "-O3").split()
TOOL = re.compile(r"^(gen[a-z]+|gcov|collect2|lto-wrapper|insn-|min-insn|gengtype|"
                  r"genmatch|errors|read-md|read-rtl|rtl-tests|gcc-ar|gcc-nm|"
                  r"gcc-ranlib|gcc-main|main\.c)")
GCNO = [(os.path.dirname(g), os.path.basename(g)[:-5])
        for g in glob.glob(os.path.join(GCCDIR, "**", "*.gcno"), recursive=True)]


def reset_gcda():
    for g in glob.glob(os.path.join(GCCDIR, "**", "*.gcda"), recursive=True):
        try: os.unlink(g)
        except OSError: pass


def gen_engine(theory, grammar, N, seed):
    """Over-produce N valid programs with the unchanged engine + the given C theory."""
    import grammar_bottomup as A
    modname, clsname = theory.split(":")
    spec = getattr(importlib.import_module(modname), clsname)()
    g = A.load_grammar(grammar)
    # Saturation knobs (env-overridable, defaults = the per-iteration measurement config).
    # The v9 headline (235,867) was measured at MAXLEN=360 PER_ALT=3000 TARGETLEN=360.
    MAXLEN = int(os.environ.get("MAXLEN", "180"))
    PER_ALT = int(os.environ.get("PER_ALT", "500"))
    TARGETLEN = int(os.environ.get("TARGETLEN", "360"))
    out = []; r = 0
    while len(out) < N:
        comp = A.saturate(g, spec, maxlen=MAXLEN, per_alt=PER_ALT, seed=seed + r + 1)
        out += spec.emit(comp, min(4000, N - len(out)), seed=1000 + seed + r, target_len=TARGETLEN)
        r += 1
    return out[:N]


def compile_one(a):
    idx, src = a
    c = "/dev/shm/re_%d_%d.c" % (os.getpid(), idx); o = c[:-2] + ".o"
    try:
        open(c, "w").write(src)
        r = subprocess.run([XGCC, "-B", GCCDIR] + FLAGS + ["-w", "-c", c, "-o", o],
                           capture_output=True, text=True, timeout=40)
        return r.returncode == 0
    except Exception:
        return False
    finally:
        for p in (c, o):
            try: os.unlink(p)
            except OSError: pass


def gcov_one(ob):
    objdir, base = ob; covered = set(); src = None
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
            covered.add((src, lineno))          # FULL normalized path (no cross-dir basename merge)
    return covered


def measure(srcs, W):
    reset_gcda()
    valid = 0
    with Pool(W) as p:
        for ok in p.imap_unordered(compile_one, list(enumerate(srcs)), chunksize=4):
            valid += 1 if ok else 0
    covered = set()
    with Pool(W) as p:
        for s in p.imap_unordered(gcov_one, GCNO, chunksize=4):
            covered |= s
    nontool = sum(1 for (p, l) in covered if not TOOL.match(os.path.basename(p)))
    return valid, len(covered), nontool


if __name__ == "__main__":
    N = int(sys.argv[1]) if len(sys.argv) > 1 else 300
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    W = int(sys.argv[3]) if len(sys.argv) > 3 else 32
    theory = sys.argv[4] if len(sys.argv) > 4 else "realc_rich:RealCRichSpec"
    grammar = sys.argv[5] if len(sys.argv) > 5 else os.path.join(FREE, "grammars", "realc_rich.grammar.json")
    t0 = time.time()
    srcs = gen_engine(theory, grammar, N, seed)
    gens = round(time.time() - t0, 1)
    v, tot, nt = measure(srcs, W)
    res = {"theory": theory, "grammar": os.path.basename(grammar), "N": N, "seed": seed,
           "flags": " ".join(FLAGS), "gen_s": gens, "accepted": v, "acc_rate": round(v / N, 4),
           "covered_total": tot, "covered_nontool": nt, "gcno": len(GCNO),
           "maxlen": int(os.environ.get("MAXLEN", "180")),
           "per_alt": int(os.environ.get("PER_ALT", "500")),
           "target_len": int(os.environ.get("TARGETLEN", "360"))}
    print(json.dumps(res), flush=True)
    tag = "%s_%s_N%d_s%d" % (theory.split(':')[0],
                             os.path.basename(grammar).replace('.grammar.json', ''), N, seed)
    json.dump(res, open(os.path.join(FREE, "refine_engine_%s.json" % tag), "w"), indent=2)
