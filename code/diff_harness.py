#!/usr/bin/env python3
"""
Differential miscompilation harness for alki_diff.

For each generated UB-free program: compile under every (compiler, opt) config,
run, and compare the printed checksum. All configs MUST agree (the program is
well-defined by construction). If they disagree:
  1. lazily run a UB filter (clang -fsanitize=undefined,address, -O0): if it
     reports UB or crashes, the program was not well-defined -> discard (we only
     closed the common UB channels; this catches anything that slipped).
  2. otherwise it is a CANDIDATE miscompilation -> save the .c and the outputs.

Soundness note: unsigned overflow is DEFINED (wraparound), so we do NOT enable
the `integer` sanitizer -- only `undefined,address`.

/tmp discipline: everything lives under WORKROOT (a home-dir path), each worker
in its own subdir, binaries overwritten in place (no accumulation). TMPDIR is
pointed at a home-dir ctmp so compiler temporaries never touch /tmp. Candidates
are the only persisted artifacts.

Usage: python3 diff_harness.py NWORKERS NPROG_PER_WORKER SEEDBASE WORKROOT
"""
import os, sys, subprocess, random, hashlib, multiprocessing as mp
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import alki_diff

RUNTIME = os.environ.get("ALKI_DIFF_RUNTIME") == "1"   # argc seed: defeat compile-time constant-folding
ENRICH = os.environ.get("ALKI_DIFF_ENRICH") == "1"     # interprocedural call graph + signed + pointers

GCC17   = os.path.expanduser("~/freshgen/gcc17")
CLANG20 = os.path.expanduser("~/freshgen/clang20")   # wrapper: adds --gcc-toolchain=/usr -fuse-ld for linking
# Wide version spread incl. assertion-enabled trunk: a trunk-only divergence is a
# fresh wrong-code bug; a trunk-vs-old divergence is a historical one re-surfaced.
CONFIGS = [
    (GCC17, "-O0"), (GCC17, "-O1"), (GCC17, "-O2"), (GCC17, "-O3"), (GCC17, "-Os"),
    ("gcc-12", "-O2"), ("gcc-12", "-O3"),
    (CLANG20, "-O0"), (CLANG20, "-O1"), (CLANG20, "-O2"), (CLANG20, "-O3"), (CLANG20, "-Os"),
    ("clang-19", "-O2"), ("clang-19", "-O3"),
]
TIMEOUT = 12
SEEDS_RT = ["1", "7", "64", "200", "255", "1000"]   # argv[1] seeds: wide range -> large loop trips, varied data

def run(cmd, timeout=TIMEOUT, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kw)

def compile_run(cc, opt, src, outbin, env):
    # Phases are labeled separately: a COMPILE-phase timeout is a compiler hang
    # (inconclusive/ICE lane, NOT a runtime divergence), while a RUN-phase timeout
    # is a candidate signal. Conflating them would mislabel a slow -O3 compile as a
    # wrong-code hang.
    try:
        c = run([cc, opt, "-w", src, "-o", outbin], env=env)
    except subprocess.TimeoutExpired:
        return ("CTO", "")                         # compile-phase timeout: compiler hang, inconclusive
    if c.returncode != 0:
        return ("CE", c.stderr[:200])              # compile error (rare; report separately)
    outs = []
    try:
        for a in SEEDS_RT:                         # wide runtime seeds via argv[1]
            r = run([outbin, a], env=env)
            if r.returncode != 0:
                return ("RE", str(r.returncode))   # crash/nonzero -> a candidate SIGNAL (worker decides), not dropped
            outs.append(r.stdout.strip())
    except subprocess.TimeoutExpired:
        return ("RTO", "")                         # run-phase timeout: hang on a defined program -> candidate signal
    return ("OK", "|".join(outs))                  # output per seed; all correct compilers must match

def ub_free(src, outbin, env):
    """UB filter: True = well-defined (UBSan+ASan at -O0 clean), False = UB detected,
    None = inconclusive (the sanitizer build itself failed or timed out -- cannot be
    called either clean OR UB, so it must not be silently charged as a UB discard)."""
    try:
        c = run([CLANG20, "-O0", "-fsanitize=undefined,address",
                 "-fno-sanitize-recover=all", "-w", src, "-o", outbin], env=env)
        if c.returncode != 0:
            return None                            # sanitizer build failed -> inconclusive, not "UB"
        for a in SEEDS_RT:                         # UB may only show at some seeds
            r = run([outbin, a], env=env)
            if "runtime error" in r.stderr or r.returncode != 0:
                return False                       # a sanitizer diagnostic / abort -> genuine UB
        return True
    except subprocess.TimeoutExpired:
        return None                                # sanitizer build/run hung -> inconclusive

def worker(wid, nprog, seedbase, workroot, q):
    wdir = os.path.join(workroot, "w%d" % wid)
    os.makedirs(wdir, exist_ok=True)
    env = dict(os.environ); env["TMPDIR"] = os.path.join(workroot, "ctmp"); os.makedirs(env["TMPDIR"], exist_ok=True)
    src = os.path.join(wdir, "p.c"); b = os.path.join(wdir, "b")
    finds = os.path.join(workroot, "finds"); os.makedirs(finds, exist_ok=True)
    tested = cand = ub = compared = full = 0
    incon_div = tot_incon_compile = 0                    # inconclusive lanes: sanitizer-indeterminate / compile-phase
    for k in range(nprog):
        seed = seedbase + wid * nprog + k
        prog = alki_diff.gen_program(random.Random(seed), seed, runtime=RUNTIME, enrich=ENRICH)
        with open(src, "w") as f:
            f.write(prog)
        outs = {}
        crashed = []                                     # configs that compiled but crashed/hung at RUNTIME
        inconclusive = 0                                 # compile-phase failures/timeouts: separate lane, not a signal
        for cc, opt in CONFIGS:
            st, val = compile_run(cc, opt, src, b, env)
            if st == "OK":
                outs.setdefault(val, []).append("%s%s" % (cc, opt))
            elif st in ("RE", "RTO"):                    # RUN-phase crash/timeout: candidate SIGNAL, not a hiccup
                crashed.append("%s%s[%s%s]" % (cc, opt, st, (":rc" + val) if val else ""))
            else:                                        # CE (compile error / assertion ICE) or CTO (compile hang)
                inconclusive += 1                        # -> ICE/compile lane; never a wrong-code signal here
        tested += 1
        tot_incon_compile += inconclusive
        nok = sum(len(v) for v in outs.values())
        if nok >= 2:
            compared += 1
        if nok == len(CONFIGS):
            full += 1
        # divergence: different clean outputs; OR some configs output while others crash/hang;
        # OR every config crashes/hangs on a well-defined program (universal miscompile-to-crash)
        divergent = (len(outs) > 1
                     or (len(outs) >= 1 and len(crashed) > 0)
                     or (len(outs) == 0 and len(crashed) >= 2))
        if divergent:
            verdict = ub_free(src, b, env)               # UB-filter: only well-defined programs count
            if verdict is None:                          # sanitizer build/run inconclusive -> neither clean nor UB
                incon_div += 1
                continue
            if verdict is False:                         # genuine UB -> discard (we only closed common channels)
                ub += 1
                continue
            cand += 1
            h = hashlib.md5(prog.encode()).hexdigest()[:10]
            with open(os.path.join(finds, "cand_s%d_%s.c" % (seed, h)), "w") as f:
                f.write(prog)
            with open(os.path.join(finds, "cand_s%d_%s.txt" % (seed, h)), "w") as f:
                for v, ccs in sorted(outs.items(), key=lambda x: -len(x[1])):
                    f.write("OUT %s   <- %s\n" % (v, ", ".join(ccs)))
                for cstr in crashed:
                    f.write("CRASH/HANG <- %s\n" % cstr)
            q.put(("CAND", seed, h, {"outs": {v: ccs for v, ccs in outs.items()}, "crashed": crashed}))
    q.put(("DONE", wid, tested, cand, ub, compared, full, incon_div, tot_incon_compile))

def main():
    nw = int(sys.argv[1]); nprog = int(sys.argv[2]); seedbase = int(sys.argv[3])
    workroot = sys.argv[4]
    os.makedirs(workroot, exist_ok=True)
    q = mp.Queue()
    ps = [mp.Process(target=worker, args=(w, nprog, seedbase, workroot, q)) for w in range(nw)]
    for p in ps: p.start()
    done = 0; tot_t = tot_c = tot_u = tot_cmp = tot_fm = tot_id = tot_ic = 0
    while done < nw:
        msg = q.get()
        if msg[0] == "CAND":
            _, seed, h, info = msg
            print("CANDIDATE seed=%d %s" % (seed, h), flush=True)
            for v, ccs in sorted(info["outs"].items(), key=lambda x: -len(x[1])):
                print("   OUT %s  <- %s" % (v, ", ".join(ccs)), flush=True)
            for cstr in info.get("crashed", []):
                print("   CRASH/HANG <- %s" % cstr, flush=True)
        else:
            _, wid, t, c, u, cmp_, fm, idv, icc = msg
            done += 1; tot_t += t; tot_c += c; tot_u += u; tot_cmp += cmp_; tot_fm += fm
            tot_id += idv; tot_ic += icc
    for p in ps: p.join()
    # #4: report matrix completeness, not just a raw "tested" count
    print("inconclusive: divergences_sanitizer_indeterminate=%d  compile_phase(CE/CTO)=%d" % (tot_id, tot_ic), flush=True)
    print("TOTAL generated=%d compared(>=2 cfg)=%d full_matrix(%d cfg)=%d candidates=%d ub_discarded=%d  [runtime=%s enrich=%s]"
          % (tot_t, tot_cmp, len(CONFIGS), tot_fm, tot_c, tot_u, RUNTIME, ENRICH), flush=True)

if __name__ == "__main__":
    main()
