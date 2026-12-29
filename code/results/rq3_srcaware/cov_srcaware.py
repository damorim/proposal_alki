#!/usr/bin/env python3
"""RQ3 SOURCE-AWARE coverage + overlap (plan precommitment; reviewer concern #3).
Keys coverage by (source_file, line), NOT (object, line), so lines from different
source files with the same number cannot collide, and a source line covered via
several objects counts once. Uses the pre-existing instrumented gcc build.

Per tool: reset .gcda, compile N valid programs through the instrumented xgcc at
-O3 (parallel; libgcov locks .gcda so the covered SET is the union), then gcov -t
every object and union the covered (source_file, line) pairs. Saves a sorted set.

usage: cov_srcaware.py <tool> <N> <workers>
  tool = alki | metamut | yarpgen   (alki generates; others read a saved corpus)
Output: ~/freshgen/rq3_srcaware/<tool>.set  (one "path:line" per line) + <tool>.json summary.
All scratch in /dev/shm; nothing in /tmp.
"""
import os as _os, sys as _sys  # bootstrap: make Alki's src/ importable when run from anywhere
_d = _os.path.dirname(_os.path.abspath(__file__))
while _d != _os.path.dirname(_d) and not _os.path.isfile(_os.path.join(_d, 'src', 'grammar_bottomup.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'src'))
import os, sys, re, glob, random, subprocess, json, hashlib
from multiprocessing import Pool

BUILD   = os.path.expanduser("~/gccbuild_cov")
GCCDIR  = os.path.join(BUILD, "gcc")
XGCC    = os.path.join(GCCDIR, "xgcc")
GCOV    = "gcov"
OUT     = os.path.expanduser("~/freshgen/rq3_srcaware")
CORPUS  = {"metamut": os.path.expanduser("~/freshgen/metamut_corpus"),
           "yarpgen": os.path.expanduser("~/freshgen/yarpgen_corpus")}

# gcc source -> stage (front parser/sema, middle gimple/tree/ipa, back rtl/regalloc/i386)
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


def compile_one(args):
    idx, src = args
    c = f"/dev/shm/ca_{os.getpid()}_{idx}.c"
    o = f"/dev/shm/ca_{os.getpid()}_{idx}.o"
    try:
        with open(c, "w") as f:
            f.write(src)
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
    covered = set()
    try:
        out = subprocess.run([GCOV, "-t", "-o", objdir, base], cwd=objdir,
                             capture_output=True, text=True, timeout=90).stdout
    except Exception:
        return covered
    src = None
    for line in out.splitlines():
        # gcov -t lines: "   count:   lineno:source"  and  "  -:    0:Source:<path>"
        m = re.match(r"\s*([^:]+):\s*(\d+):(.*)", line)
        if not m:
            continue
        cnt, lineno, rest = m.group(1).strip(), int(m.group(2)), m.group(3)
        if lineno == 0:
            sm = re.match(r"Source:(.*)", rest.strip())
            if sm:
                src = os.path.normpath(sm.group(1))
            continue
        if src is None:
            continue
        if cnt in ("-", "#####") or cnt.endswith("*") and cnt[:-1] in ("", "0"):
            # '-' non-executable, '#####' zero; '*' marks throw-only, treat 0 if count 0
            if cnt in ("-", "#####"):
                continue
        # covered iff numeric count > 0 (strip any trailing markers like 'N*')
        c = cnt.rstrip("*")
        if c.isdigit() and int(c) > 0:
            covered.add((os.path.basename(src), lineno))  # source-aware key
    return covered


def main():
    tool = sys.argv[1]; N = int(sys.argv[2]); W = int(sys.argv[3]) if len(sys.argv) > 3 else 24
    os.makedirs(OUT, exist_ok=True)
    # 1) gather sources
    if tool == "alki":
        sys.path.insert(0, os.path.expanduser("~/freshgen"))
        import alki_generator as G
        srcs = [G.generate(random.Random(i + 1)) for i in range(int(N * 1.6))]
    else:
        files = sorted(glob.glob(os.path.join(CORPUS[tool], "*.c")))[: int(N * 1.6)]
        srcs = []
        for fp in files:
            try: srcs.append(open(fp).read())
            except OSError: pass
    # 2) reset + compile until N valid
    reset_gcda()
    objs = [(os.path.dirname(g), os.path.basename(g)[:-5])
            for g in glob.glob(os.path.join(GCCDIR, "**", "*.gcno"), recursive=True)]
    print(f"[{tool}] {len(objs)} instrumented objects; compiling for {N} valid...", flush=True)
    valid = 0
    with Pool(W) as pool:
        for ok in pool.imap_unordered(compile_one, list(enumerate(srcs)), chunksize=4):
            if ok:
                valid += 1
            if valid >= N:
                break
    print(f"[{tool}] compiled {valid} valid programs; extracting source-aware coverage...", flush=True)
    # 3) gcov extract, union source-aware covered set
    covered = set()
    with Pool(W) as pool:
        for s in pool.imap_unordered(gcov_one, objs, chunksize=4):
            covered |= s
    # 4) save + per-stage summary
    by_stage = {}
    with open(os.path.join(OUT, f"{tool}.set"), "w") as f:
        for src, ln in sorted(covered):
            f.write(f"{src}:{ln}\n")
            by_stage[stage_of(src)] = by_stage.get(stage_of(src), 0) + 1
    summ = {"tool": tool, "valid_compiled": valid, "covered_src_lines": len(covered),
            "by_stage": by_stage}
    json.dump(summ, open(os.path.join(OUT, f"{tool}.json"), "w"), indent=2)
    print(f"[{tool}] DONE source-aware covered (source_file,line) pairs: {len(covered)}  {by_stage}",
          flush=True)


if __name__ == "__main__":
    main()
