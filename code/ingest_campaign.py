#!/usr/bin/env python3
"""
Crash campaign driver for the INGEST + PREFIX-EXPAND arm (RQ2).
Stream expanded programs -> compile with gcc/clang -> classify compiler crash.
Excludes the won't-fix deep-recursion class. Dedup by crash signature.
Staged budgets (5m,10m,...) per the reflect-and-improve ladder.
"""
import argparse, glob, hashlib, os, re, subprocess, sys, time, json, random, resource
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ingest

def _limit_child():
    # Cap each compiler's address space and CPU so adversarial size literals
    # (vector_size(4294967296), giant array bounds) that make gcc/clang try to
    # allocate gigabytes are KILLED instantly instead of exhausting RAM and
    # thrashing swap (which is what spiked the shared boxes to load ~6800).
    lim = 2 * 1024 * 1024 * 1024          # 2 GB address space
    try: resource.setrlimit(resource.RLIMIT_AS, (lim, lim))
    except Exception: pass
    try: resource.setrlimit(resource.RLIMIT_CPU, (8, 8))   # 8s CPU hard cap
    except Exception: pass

# UNAMBIGUOUS crash markers only -- these never appear in echoed user source
# (unlike bare "clang::"/"llvm::", which do, and caused false positives):
ICE_RE = re.compile(r"(internal compiler error|PLEASE submit a bug report|"
                    r"Stack dump:|during (GIMPLE|RTL|IPA) pass|cc1(plus)?: internal)")
ASSERT_RE = re.compile(r"Assertion `[^']*' failed|: Assertion .* failed\.")
# deep-recursion / stack-exhaustion => WON'T-FIX, exclude:
DEEP_RE = re.compile(r"(exceeds maximum|bracket nesting|recursion|stack (overflow|exhaust)|"
                     r"parser recursion|constexpr.*depth|too many )", re.I)

def compilers():
    import shutil
    out = []
    for cc in ("gcc", "clang"):
        if shutil.which(cc):
            for opt in ("-O0", "-O2"):
                out.append((cc, opt))
    return out

def classify(cc, opt, src, wd):
    f = os.path.join(wd, "p.c"); open(f, "w").write(src)
    try:
        # short timeout: real ICEs crash in <1s; a long compile is the excluded
        # DoS/hang class and must not stall the campaign's throughput.
        r = subprocess.run([cc, opt, "-c", "-w", f, "-o", os.path.join(wd, "o.o")],
                           capture_output=True, timeout=5, preexec_fn=_limit_child)
    except subprocess.TimeoutExpired:
        return None            # hangs: ignore here (separate DoS class)
    err = r.stderr.decode("utf-8", "replace")
    # a real compiler crash = killed by a fatal signal, or an ICE/assertion marker.
    is_signal = r.returncode < 0 and r.returncode != -9   # -9 = SIGKILL (OOM), skip
    is_ice = bool(ICE_RE.search(err) or ASSERT_RE.search(err))
    if not (is_signal or is_ice):
        return None
    if DEEP_RE.search(err):    # won't-fix deep recursion / nesting limits
        return None
    # signature from the CRASH marker line (not the user's first error:)
    marker = None
    for pat in ("internal compiler error:", "PLEASE submit", "Assertion",
                "during GIMPLE pass", "during RTL pass", "during IPA pass", "#0 "):
        marker = next((l for l in err.splitlines() if pat in l), None)
        if marker:
            break
    if marker is None:
        marker = "signal %d" % r.returncode
    norm = re.sub(r"0x[0-9a-fA-F]+", "", marker)          # drop addresses
    norm = re.sub(r"/\S+/", "", norm)                     # drop paths
    norm = re.sub(r"\.c:\d+:\d+", ".c", norm)             # drop line:col
    sig = "%s|%s" % (cc, hashlib.md5(norm.encode()).hexdigest()[:10])
    return sig, marker.strip()[:160]

def prefix_only(prog):
    """reconstruct the program WITHOUT our forward continuation, for attribution.
    Splits on the explicit //__CONT_START__ boundary so a continuation nested in a
    for/if wrapper is fully removed and the function brace is closed correctly."""
    if "int __bx_main(void){" in prog:
        return prog.split("int __bx_main(void){")[0]          # top-level path: complete
    if "//__CONT_START__" in prog:
        return prog.split("//__CONT_START__")[0].rstrip() + "\n}\n"
    return None

def probe(cc, opt, src, wd):
    """compile src; return (is_crash, sig, diag, behavior_key). behavior_key is the
    crash signature for a crash, else a normalized compiler-output class (for the
    exploration side of the one novelty signal)."""
    f = os.path.join(wd, "p.c"); open(f, "w").write(src)
    try:
        r = subprocess.run([cc, opt, "-c", "-w", f, "-o", os.path.join(wd, "o.o")],
                           capture_output=True, timeout=5, preexec_fn=_limit_child)
    except subprocess.TimeoutExpired:
        return (False, None, None, "timeout:%s" % cc)
    err = r.stderr.decode("utf-8", "replace")
    is_signal = r.returncode < 0 and r.returncode != -9
    is_ice = bool(ICE_RE.search(err) or ASSERT_RE.search(err))
    if (is_signal or is_ice) and not DEEP_RE.search(err):
        marker = None
        for pat in ("internal compiler error:", "PLEASE submit", "Assertion",
                    "during GIMPLE pass", "during RTL pass", "during IPA pass", "#0 "):
            marker = next((l for l in err.splitlines() if pat in l), None)
            if marker: break
        if marker is None: marker = "signal %d" % r.returncode
        norm = re.sub(r"0x[0-9a-fA-F]+", "", marker)
        norm = re.sub(r"/\S+/", "", norm); norm = re.sub(r"\.c:\d+:\d+", ".c", norm)
        sig = "%s|%s" % (cc, hashlib.md5(norm.encode()).hexdigest()[:10])
        return (True, sig, marker.strip()[:160], sig)
    if r.returncode == 0:
        return (False, None, None, "ok:%s" % cc)
    el = next((l for l in err.splitlines() if "error:" in l), "")
    eln = re.sub(r"'[^']*'", "'X'", el); eln = re.sub(r"\d+", "N", eln); eln = re.sub(r"/\S+/", "", eln)
    return (False, None, None, "%s:%s" % (cc, eln[-60:]))

def run_feedback(a):
    """Unified feedback-directed campaign: compose from feature families, reward the
    families that reached new compiler behavior (crash = peak novelty), UCB-select."""
    from feedback_gen import FeedbackGen
    gen = FeedbackGen(seed=a.seed)
    cfgs = compilers(); assert cfgs, "no gcc/clang"
    os.makedirs(a.out, exist_ok=True)
    wd = os.path.join(a.out, "w%d" % os.getpid()); os.makedirs(wd, exist_ok=True)
    seen = {}
    for p in glob.glob(os.path.join(a.out, "*.json")):
        try: seen[json.load(open(p))["sig"]] = 1
        except Exception: pass
    t0 = time.time(); n = 0; last = t0
    while time.time() - t0 < a.seconds:
        adv, ben, used = gen.generate(); n += 1
        crash = None; behavior = None
        for cc, opt in cfgs:
            isc, sig, diag, beh = probe(cc, opt, adv, wd)
            if isc:
                bisc, _, _, _ = probe(cc, opt, ben, wd)   # attribution: benign must not crash
                if not bisc:
                    crash = (sig, diag, cc, opt); behavior = sig; break
            if behavior is None:
                behavior = beh
        is_crash = crash is not None
        if is_crash:
            sig, diag, cc, opt = crash
            if sig not in seen:
                seen[sig] = 1
                base = os.path.join(a.out, re.sub(r"[^A-Za-z0-9_.-]", "_", sig))
                open(base + ".c", "w").write(adv); open(base + ".prefix.c", "w").write(ben)
                json.dump({"sig": sig, "diag": diag, "cc": cc, "opt": opt,
                           "n_at_find": n, "arm": "feedback"}, open(base + ".json", "w"))
                print("CRASH #%d [%s %s] %s" % (len(seen), cc, opt, diag[:70]), flush=True)
        gen.observe(used, behavior, is_crash)
        if time.time() - last > 30:
            print("... %d progs, %d crashes, top=%s" % (n, len(seen), gen.top_families(5)), flush=True)
            last = time.time()
    print("DONE: %d programs, %d unique crashes. top families=%s"
          % (n, len(seen), gen.top_families(8)), flush=True)

def run(a):
    files = sorted(glob.glob(os.path.join(a.seeds, "*.c"))) if a.seeds else []
    assert files or ingest.FRESH, "no seeds at " + str(a.seeds)
    cfgs = compilers(); assert cfgs, "no gcc/clang"
    os.makedirs(a.out, exist_ok=True)
    wd = os.path.join(a.out, "w%d" % os.getpid()); os.makedirs(wd, exist_ok=True)
    seen = {}
    for p in glob.glob(os.path.join(a.out, "*.json")):
        try: seen[json.load(open(p))["sig"]] = 1
        except Exception: pass
    t0 = time.time(); n = 0; last = t0
    for prog, prog_po in ingest.stream(files, 10**12, seed=a.seed):
        if time.time() - t0 >= a.seconds:
            break
        n += 1
        for cc, opt in cfgs:
            res = classify(cc, opt, prog, wd)
            if res:
                sig, diag = res
                # ATTRIBUTION CONTROL: the generator gives us the EXACT prefix-only
                # program (seed, no continuation). If THAT also crashes at the same
                # cc/opt, it is seed-inherent -- not ours. Discard.
                if classify(cc, opt, prog_po, wd) is not None:
                    continue
                if sig not in seen:
                    seen[sig] = 1
                    base = os.path.join(a.out, re.sub(r"[^A-Za-z0-9_.-]", "_", sig))
                    open(base + ".c", "w").write(prog)
                    open(base + ".prefix.c", "w").write(prog_po)   # keep for audit
                    json.dump({"sig": sig, "diag": diag, "cc": cc, "opt": opt,
                               "n_at_find": n, "arm": "ingest"}, open(base + ".json", "w"))
                    print("CRASH #%d [%s %s] %s" % (len(seen), cc, opt, diag[:80]), flush=True)
        if time.time() - last > 30:
            print("... %d programs, %d unique crashes, %.0f prog/s"
                  % (n, len(seen), n / (time.time() - t0)), flush=True)
            last = time.time()
    print("DONE: %d programs in %.0fs, %d unique crashes (%.0f prog/s)"
          % (n, time.time() - t0, len(seen), n / max(1e-9, time.time() - t0)), flush=True)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", default="")
    ap.add_argument("--seconds", type=float, default=300)
    ap.add_argument("--out", default="ingest_runs")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--no-perturb", action="store_true")
    ap.add_argument("--no-expand", action="store_true")
    ap.add_argument("--from-scratch", action="store_true",
                    help="GENERATE bottom-up with no seed (the missing ablation arm)")
    ap.add_argument("--mix", type=float, default=0.0,
                    help="eval-only: blend fresh generation into the seed path at this prob")
    ap.add_argument("--feedback", action="store_true",
                    help="unified feedback-directed generation (UCB over feature families)")
    a=ap.parse_args()
    if a.no_perturb: ingest.PERTURB=False
    if a.no_expand: ingest.EXPAND=False
    if a.from_scratch: ingest.FRESH=True
    if a.mix: ingest.MIX_FRESH=a.mix
    if a.feedback: run_feedback(a)
    else: run(a)
