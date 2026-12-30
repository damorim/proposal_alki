#!/usr/bin/env python3
"""
Missing 2x2 cell for the decision rule: rich C, checks ON vs OFF, scored for COMPILER
COVERAGE on the instrumented gcc (the reviewer's "single biggest lever").

Analogue of the SQLite self-ablation (Table 5) but for an EXPENSIVE consumer (gcc):
does valid-by-construction convert to more coverage per fixed PROGRAM budget when a real
validity gap exists? Rich C has the gap (vbc on ~ all valid, vbc off ~ all invalid, RQ3).

Runs ON fas09, where the instrumented gcc coverage build and the rich-C generator live:
  * instrumented gcc : ~/gccbuild_cov/gcc (xgcc + cc1 + 556 .gcno; coverage lines counted
                       with gcov, non-tool files excluded, denominator 259,471 -- the paper's
                       cov_ab.py / cov_time_excl.py protocol, -O2 -fopenmp).
  * rich-C generator : ~/mbwork/fcgen/alki_seedless.py, function `gen_program_plus8(rng, vbc,
                       with_construct)`. (The name is that file's own working label for the
                       paper's rich-C generator -- the "47.5%" seedless generator per cov_ab.py;
                       `vbc` toggles the valid-by-construction attribute checks.)
Generated programs are written under ~/freshgen/keystone_ab (NEVER /tmp); the instrumented
build's own .gcda land in ~/gccbuild_cov, reset between budgets.

NOTE: this driver depends on those fas09 paths; it is committed here as the experiment of
record. If the generator is later packaged into this repo, point the import below at it.
"""
import sys, os, glob, re, subprocess, random
from multiprocessing import Pool

sys.path.insert(0, os.path.expanduser("~/mbwork/fcgen"))  # CURRENT rich-C generator
import alki_seedless as R  # gen_program(rng, vbc=bool, with_construct=bool)

BUILD = os.path.expanduser("~/gccbuild_cov/gcc"); GCC = os.path.join(BUILD, "xgcc")
FLAGS = "-O2 -fopenmp"
SYN = "gcc-11"
OUT = os.path.expanduser("~/freshgen/keystone_ab")
TOOL = re.compile(r"^(gen[a-z]+|gcov|collect2|lto-wrapper|insn-|min-insn|gengtype|"
                  r"genmatch|errors|read-md|read-rtl|rtl-tests|gcc-ar|gcc-nm|"
                  r"gcc-ranlib|gcc-main|main\.c)")
GCNO = [(os.path.dirname(g), os.path.basename(g)[:-5])
        for g in glob.glob(os.path.join(BUILD, "**", "*.gcno"), recursive=True)]


def reset():
    for g in glob.glob(os.path.join(BUILD, "**", "*.gcda"), recursive=True):
        try: os.remove(g)
        except OSError: pass


def valid(src):
    try:
        p = subprocess.run(["bash", "-c",
                            "ulimit -v 6000000 2>/dev/null; exec %s -x c - -fsyntax-only -w" % SYN],
                           input=src, capture_output=True, text=True, timeout=15)
        return p.returncode == 0
    except Exception:
        return False


def compile_one(path):
    cmd = "ulimit -v 6000000 2>/dev/null; ulimit -t 20 2>/dev/null; exec %s -B%s -c -w %s '%s' -o /dev/null" % (
        GCC, BUILD, FLAGS, path)
    try:
        subprocess.run(["bash", "-c", cmd], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=25)
    except Exception:
        pass


def _gcov1(ob):
    objdir, base = ob
    try:
        out = subprocess.run(["gcov", "-n", "-o", objdir, base], cwd=objdir,
                             capture_output=True, text=True, timeout=40).stdout
    except Exception:
        return None
    fm = re.search(r"File '([^']+)'", out); lm = re.search(r"Lines executed:([\d.]+)% of (\d+)", out)
    if not lm: return None
    name = os.path.basename(fm.group(1)) if fm else base
    return (name, float(lm.group(1)) / 100 * int(lm.group(2)), int(lm.group(2)))


def covered(gpool):
    res = [r for r in gpool.map(_gcov1, GCNO) if r]
    cov = {}; tot = {}
    for n, c, t in res:
        cov[n] = cov.get(n, 0) + c
        tot[n] = max(tot.get(n, 0), t)
    ce = sum(v for n, v in cov.items() if not TOOL.match(n))
    te = sum(v for n, v in tot.items() if not TOOL.match(n))
    return int(round(ce)), int(te)


def gen_arm(vbc, N, seed0=1):
    d = os.path.join(OUT, "on" if vbc else "off")
    os.makedirs(d, exist_ok=True)
    rng = random.Random(seed0 * 7919 + 1); paths = []
    for i in range(N):
        txt = R.gen_program_plus8(rng, vbc=vbc, with_construct=False)
        if isinstance(txt, tuple): txt = txt[0]
        p = os.path.join(d, "p%06d.c" % i); open(p, "w").write(txt); paths.append(p)
    return paths


def gen_arm_seeded(vbc, N, seed0):
    d = os.path.join(OUT, ("on" if vbc else "off") + "_s%d" % seed0)
    os.makedirs(d, exist_ok=True)
    rng = random.Random(seed0 * 7919 + 1); paths = []
    for i in range(N):
        txt = R.gen_program_plus8(rng, vbc=vbc, with_construct=False)
        if isinstance(txt, tuple): txt = txt[0]
        p = os.path.join(d, "p%06d.c" % i); open(p, "w").write(txt); paths.append(p)
    return paths


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "var":
        # 3-seed variance at a single budget N (final coverage only), both arms.
        N = int(sys.argv[2]) if len(sys.argv) > 2 else 2000
        nw = int(sys.argv[3]) if len(sys.argv) > 3 else 32
        seeds = [1, 2, 3]
        print("# variance mode: rich-C checks on/off coverage at N=%d, seeds=%s (gcno=%d)"
              % (N, seeds, len(GCNO)))
        import statistics as st
        with Pool(nw) as gp:
            for vbc in (True, False):
                vals = []
                for s in seeds:
                    paths = gen_arm_seeded(vbc, N, s)
                    reset(); list(gp.map(compile_one, paths))
                    ce, te = covered(gp); vals.append(ce)
                print("vbc=%-5s coverage@N=%d per seed=%s  mean=%.0f sd=%.0f"
                      % (str(vbc), N, vals, st.mean(vals), st.pstdev(vals)), flush=True)
        sys.exit(0)
    N = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
    nw = int(sys.argv[2]) if len(sys.argv) > 2 else 32
    checkpoints = [c for c in (100, 500, 2000, N) if c <= N]
    checkpoints = sorted(set(checkpoints))
    print("# rich-C checks ON vs OFF, coverage per program budget (instrumented gcc, %s)" % FLAGS)
    print("# gcno=%d  N=%d  workers=%d" % (len(GCNO), N, nw))
    with Pool(nw) as gp:
        for vbc in (True, False):
            paths = gen_arm(vbc, N)
            vsample = sum(1 for p in paths[:500] if valid(open(p).read())) / min(500, len(paths))
            row = []
            for k in checkpoints:
                reset()
                list(gp.map(compile_one, paths[:k]))
                ce, te = covered(gp)
                row.append((k, ce))
            print("vbc=%-5s validity(sample)=%.1f%%  coverage_excl_tools@budget: %s  (denom %d)"
                  % (str(vbc), 100 * vsample, ", ".join("N=%d:%d" % (k, c) for k, c in row), te), flush=True)
