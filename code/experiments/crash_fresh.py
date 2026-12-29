#!/usr/bin/env python3
"""
Crash harness for the PURE bottom-up generator (cgen_bu.py): no ingestion, no
mutation. Generates programs, compiles each from STDIN (no temp files, so /tmp is
never touched), detects ICEs, extracts the crashing routine signature, dedups, and
saves one reproducer per signature under ~/freshgen/repro.

Each compile runs under ulimit (memory + CPU) so a huge generated size cannot OOM
the host. Usage:
  python3 crash_fresh.py <n_programs> <n_workers> <adv_prob> <seed0> <outdir>
"""
import os, sys, subprocess, random, re, hashlib, json
from multiprocessing import Pool
import cgen_bu as G

GCC = os.environ.get("FRESH_GCC", "gcc-11")
CLANG = os.environ.get("FRESH_CLANG", "clang-15")
OPTS = ["-O0", "-O2"]
MEM_KB = 6_000_000      # 6 GB virtual-memory cap per compile
CPU_S = 15              # CPU-seconds cap per compile
WALL_S = 25            # wall-clock backstop

# gcc: "internal compiler error: in STORE_ONE_ARG, at calls.c:1234"
_GCC_ICE = re.compile(r"internal compiler error:\s*(.*?)(?:\n|$)")
_GCC_IN = re.compile(r"internal compiler error:\s*in\s+([A-Za-z_][\w]*)")
# clang: assertion / "PLEASE submit a bug report"
_CLANG_ICE = re.compile(r"PLEASE submit a bug report|Assertion .* failed|"
                        r"UNREACHABLE executed")
_CLANG_SIG = re.compile(r"(Assertion `[^']*'|UNREACHABLE[^\n]*|in function [^\n]*)")


def _compile(compiler, opt, src):
    """Compile src (string) from stdin under ulimit. Return (rc, stderr)."""
    # -pipe keeps intermediate stages in pipes rather than /tmp temp files, so a
    # ulimit SIGKILL mid-compile cannot orphan files in the RAM-backed /tmp.
    cmd = (f"ulimit -v {MEM_KB} 2>/dev/null; ulimit -t {CPU_S} 2>/dev/null; "
           f"exec {compiler} -pipe -x c - -S -o /dev/null {opt} -w")
    try:
        p = subprocess.run(["bash", "-c", cmd], input=src,
                           capture_output=True, text=True, timeout=WALL_S)
        return p.returncode, p.stderr
    except subprocess.TimeoutExpired:
        return -99, "__timeout__"
    except Exception as e:
        return -98, f"__err__ {e}"


def classify(compiler, rc, stderr):
    """Return a crash signature string, or None if not a genuine ICE."""
    if stderr == "__timeout__" or stderr.startswith("__err__"):
        return None
    # Exclude resource-exhaustion artifacts (not genuine compiler bugs): the
    # compiler correctly ran out of memory on a huge generated size. The paper's
    # oracle excludes these the same way.
    if re.search(r"out of memory|Allocation failed|bad_alloc|"
                 r"std::bad_alloc|Killed|memory exhausted|"
                 r"cc1(plus)?: out of memory", stderr):
        return None
    if "gcc" in compiler:
        if "internal compiler error" not in stderr:
            return None
        m = _GCC_IN.search(stderr)
        if m:
            return "gcc:in_" + m.group(1)
        m = _GCC_ICE.search(stderr)
        if m:
            # e.g. "Segmentation fault" or "Error reporting routines re-entered"
            return "gcc:" + re.sub(r"\s+", "_", m.group(1).strip())[:40]
        return "gcc:ice"
    else:
        if not _CLANG_ICE.search(stderr):
            return None
        m = _CLANG_SIG.search(stderr)
        if m:
            return "clang:" + re.sub(r"\s+", "_", m.group(1))[:48]
        # subkey by the first meaningful stack frame (skip signal/unwind plumbing)
        skip = re.compile(r"PrintStackTrace|SignalHandler|CrashRecovery|"
                          r"RunSignalHandlers|CleanupOnSignal|__restore_rt|"
                          r"abort|raise|llvm::sys::|pthread_kill|gsignal|"
                          r"__libc_|_IO_|handleSignal|sigabort")
        for ln in stderr.splitlines():
            fm = re.match(r"\s*#\d+\s+0x[0-9a-f]+\s+([A-Za-z_][\w:]+)", ln)
            if fm and not skip.search(fm.group(1)):
                return "clang:" + fm.group(1)[:48]
        return "clang:crash"


def worker(args):
    seed, n, adv = args
    rng = random.Random(seed)
    hits = []        # (signature, compiler, opt, src)
    for _ in range(n):
        src, _sites = G.gen_program(rng, adv)
        for compiler in (GCC, CLANG):
            for opt in OPTS:
                rc, err = _compile(compiler, opt, src)
                sig = classify(compiler, rc, err)
                if sig:
                    hits.append((sig, compiler, opt, src, err[:400]))
    return hits


def main():
    n_total = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
    n_workers = int(sys.argv[2]) if len(sys.argv) > 2 else 40
    adv = float(sys.argv[3]) if len(sys.argv) > 3 else 0.5
    seed0 = int(sys.argv[4]) if len(sys.argv) > 4 else 1000
    outdir = sys.argv[5] if len(sys.argv) > 5 else os.path.expanduser("~/freshgen/repro")
    os.makedirs(outdir, exist_ok=True)

    per = max(1, n_total // n_workers)
    tasks = [(seed0 + i, per, adv) for i in range(n_workers)]
    seen = {}
    done = 0
    with Pool(n_workers) as pool:
        for hits in pool.imap_unordered(worker, tasks):
            done += 1
            for sig, compiler, opt, src, err in hits:
                if sig not in seen:
                    seen[sig] = {"compiler": compiler, "opt": opt, "n": 0}
                    h = hashlib.md5(src.encode()).hexdigest()[:8]
                    fn = os.path.join(outdir, f"{sig.replace(':','_')}__{opt}__{h}.c")
                    with open(fn, "w") as f:
                        f.write(f"/* {sig}  {compiler} {opt} */\n/* {err} */\n{src}")
                    print(f"[NEW] {sig}  ({compiler} {opt})  -> {os.path.basename(fn)}",
                          flush=True)
                seen[sig]["n"] += 1
            print(f"  worker {done}/{n_workers} done; distinct sigs so far: {len(seen)}",
                  flush=True)
    print("\n==== SUMMARY ====", flush=True)
    for sig, d in sorted(seen.items()):
        print(f"  {sig:40s} x{d['n']:<4d} {d['compiler']} {d['opt']}", flush=True)
    with open(os.path.join(outdir, "summary.json"), "w") as f:
        json.dump(seen, f, indent=2)
    print(f"\nTotal distinct signatures: {len(seen)}", flush=True)


if __name__ == "__main__":
    main()
