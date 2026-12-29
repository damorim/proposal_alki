#!/usr/bin/env python3
"""RQ2 matched scriptsize-C head-to-head: Alki (bottom-up engine) vs Fandango, at a MATCHED
wall-clock generation budget T over R trials. Reports Fandango's own metrics: inputs/sec and validity%.

VALIDITY ORACLE (sound + documented; see pilot/rq2_matched/VALIDITY_METHODOLOGY.md):
  scriptsize-C is a subset of C over `int` only (decls `int id[=expr];`, if/while/do, +,-,<,=, parens).
  A scriptsize-C program is a statement block `{...}` (both tools emit exactly this from the same
  grammar). We wrap each output IDENTICALLY in `int main(void){ <block> return 0; }` -- a scope-preserving
  wrap (the block keeps its own scope; main adds an enclosing scope with no conflicting names) -- and
  accept it iff BOTH gcc-11 and clang accept it under `-fsyntax-only -w`. This decides exactly the
  scriptsize-C constraints: C1 (use-before-declare -> "undeclared identifier" ERROR) and C2 (double-decl
  in a scope -> "redefinition" ERROR), plus syntactic well-formedness. `-w` suppresses WARNINGS only
  (never errors), which is required because valid scriptsize-C contains result-unused comparisons like
  `a<b;`; `-Werror` would wrongly reject them. Requiring two independent conforming front-ends makes the
  oracle stricter than either alone. Validity% is over a uniform random sample (reservoir for Alki's
  millions), reported with a Wilson 95% CI; per-compiler rates are reported for transparency.

Throughput: inputs generated per second over the matched window, INCLUDING Alki's one-time store build
(saturation) inside the clock. All temp in /dev/shm; nothing in /tmp.
  usage: rq2_matched.py <T_seconds> <R_trials> <sample>"""
import os as _os, sys as _sys  # bootstrap: make Alki's src/ importable when run from anywhere
_d = _os.path.dirname(_os.path.abspath(__file__))
while _d != _os.path.dirname(_d) and not _os.path.isfile(_os.path.join(_d, 'src', 'grammar_bottomup.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'src'))
import sys, os, time, random, subprocess, statistics, math, json
sys.path.insert(0, os.path.expanduser("~/freshgen"))

T = float(sys.argv[1]) if len(sys.argv) > 1 else 300
R = int(sys.argv[2]) if len(sys.argv) > 2 else 3
SAMPLE = int(sys.argv[3]) if len(sys.argv) > 3 else 1000
FREE = os.path.expanduser("~/freshgen")


def wilson(k, n, z=1.96):
    if n == 0: return (0.0, 0.0, 0.0)
    p = k / n; d = 1 + z*z/n; c = p + z*z/(2*n)
    hw = z*math.sqrt(p*(1-p)/n + z*z/(4*n*n))
    return (round(100*p, 2), round(100*(c-hw)/d, 2), round(100*(c+hw)/d, 2))


def _accepts(cc, wrapped):
    try:
        p = subprocess.run(["bash","-c",f"ulimit -t 15; exec {cc} -x c - -fsyntax-only -w"],
                           input=wrapped, capture_output=True, text=True, timeout=20)
        return p.returncode == 0
    except Exception:
        return False


def oracle(src):
    """Return (both, clang, gcc) acceptance of the main-wrapped scriptsize-C block."""
    wrapped = "int main(void){\n" + src + "\nreturn 0;}\n"
    cl = _accepts("clang", wrapped)
    gc = _accepts("gcc-11", wrapped)
    return (cl and gc, cl, gc)


def score(sample):
    both = sum(o[0] for o in sample); cl = sum(o[1] for o in sample); gc = sum(o[2] for o in sample)
    n = len(sample)
    vp, lo, hi = wilson(both, n)
    return {"validity_pct": vp, "validity_ci": [lo, hi], "n_sample": n,
            "clang_pct": round(100*cl/n, 2), "gcc_pct": round(100*gc/n, 2),
            "oracle_agreement_pct": round(100*sum(1 for o in sample if o[1]==o[2])/n, 2)}


def alki_trial(seed):
    import grammar_bottomup as A
    t0 = time.time()                      # clock STARTS before the store build (saturation included)
    g = A.load_grammar(os.path.join(FREE, "scriptsizec.grammar.json"))
    comp = A.saturate(g, seed=seed)
    n_gen = 0; reservoir = []
    while time.time() - t0 < T:
        for p in A.emit_interleaved(comp, 2000, seed=random.randint(0, 10**9)):
            n_gen += 1
            if len(reservoir) < SAMPLE: reservoir.append(p)
            else:
                j = random.randint(0, n_gen - 1)
                if j < SAMPLE: reservoir[j] = p
    dt = time.time() - t0
    s = score([oracle(p) for p in reservoir])
    r = {"tool":"alki","seed":seed,"n_gen":n_gen,"secs":round(dt,1),"gen_per_s":round(n_gen/dt,1)}
    r.update(s); r["valid_per_s"] = round(n_gen/dt * s["validity_pct"]/100, 1); return r


def fandango_trial(seed):
    out = f"/dev/shm/fan_{os.getpid()}_{seed}"; os.makedirs(out, exist_ok=True)
    t0 = time.time()
    subprocess.run(["timeout", str(int(T)+3), "python3", os.path.join(FREE,"fandango_gen.py"),
                    os.path.join(FREE,"ssc.fan"), out, "100000000", str(T)],
                   capture_output=True, text=True)
    dt = min(time.time() - t0, T)
    files = [os.path.join(out,f) for f in os.listdir(out) if f.endswith(".c")]
    n_gen = len(files); random.shuffle(files); samp_files = files[:SAMPLE]
    sample = []
    for fp in samp_files:
        try: sample.append(oracle(open(fp).read()))
        except OSError: pass
    for fp in files:
        try: os.unlink(fp)
        except OSError: pass
    try: os.rmdir(out)
    except OSError: pass
    s = score(sample) if sample else {"validity_pct":0}
    r = {"tool":"fandango","seed":seed,"n_gen":n_gen,"secs":round(dt,1),"gen_per_s":round(n_gen/dt,1)}
    r.update(s); r["valid_per_s"] = round(n_gen/dt * s["validity_pct"]/100, 1); return r


if __name__ == "__main__":
    res = {"T":T,"R":R,"sample":SAMPLE,"oracle":"both gcc-11 and clang -fsyntax-only on main-wrapped block",
           "trials":[]}
    for tool,fn in [("alki",alki_trial),("fandango",fandango_trial)]:
        for s in range(1, R+1):
            r = fn(s); res["trials"].append(r); print(json.dumps(r), flush=True)
    for tool in ("alki","fandango"):
        ts=[t for t in res["trials"] if t["tool"]==tool]
        vps=[t["valid_per_s"] for t in ts]; val=[t["validity_pct"] for t in ts]
        gps=[t["gen_per_s"] for t in ts]
        print(f"SUMMARY {tool}: gen/s mean={statistics.mean(gps):.1f} | valid/s mean={statistics.mean(vps):.1f} "
              f"[{min(vps)},{max(vps)}] | validity% mean={statistics.mean(val):.2f} per-trial={val}", flush=True)
    a=[t["valid_per_s"] for t in res["trials"] if t["tool"]=="alki"]
    f=[t["valid_per_s"] for t in res["trials"] if t["tool"]=="fandango"]
    if f and statistics.mean(f)>0:
        print(f"ALKI/FANDANGO valid-output-rate ratio = {statistics.mean(a)/statistics.mean(f):.0f}x", flush=True)
    json.dump(res, open(os.path.join(FREE,"rq2_matched.json"),"w"), indent=2)
    open(os.path.join(FREE,"rq2_matched.DONE"),"w").write("done")
