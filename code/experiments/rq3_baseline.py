#!/usr/bin/env python3
"""RQ3 controlled baselines (reviewer issue: fill the 2x2's fourth cell with a
real environment-aware top-down generator, and ablate cross-program reuse).

Three questions, measured on the SAME scriptsize-C grammar:

 (1) VALIDITY vs length.  Does an environment-aware *top-down* generator
     (TopDownScoped: recursive descent carrying a scope stack / symbol table,
     no solver, no backtracking) hold validity the way bottom-up+attributes do?
     We bin generated programs by length and report oracle validity per bin,
     for naive top-down, naive bottom-up-by-type (no scope), and scoped
     top-down. Expectation under the paper's thesis: scoped top-down is ~100%
     at every length, so *tracking the environment*, not the bottom-up
     direction, is what buys validity.

 (2) THROUGHPUT, as an observed comparison between implementations (not a
     causal claim): valid programs/s for naive top-down, scoped top-down, and
     bottom-up assembly, at matched depth / program size.

 (3) REUSE ablation: bottom-up assembly WITH a reused component pool (built
     once, fragments sampled across all programs) vs WITHOUT cross-program
     reuse (each program's fragments regenerated fresh). Same output shape;
     the only difference is whether fragment construction is amortized.

Prints one JSON object. clang is used only to spot-check that the oracle's
"valid" agrees with a real compiler on a subsample.
"""
import os as _os, sys as _sys  # bootstrap: make Alki's src/ importable when run from anywhere
_d = _os.path.dirname(_os.path.abspath(__file__))
while _d != _os.path.dirname(_d) and not _os.path.isfile(_os.path.join(_d, 'src', 'grammar_bottomup.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'src'))
import argparse, json, os, sys, time, random, string

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scriptsizec import TopDown, TopDownScoped, well_scoped, clang_ok

ALPHA = string.ascii_lowercase
BIT = {c: 1 << i for i, c in enumerate(ALPHA)}

# ---- naive bottom-up-by-type (no scope tracking): the paper's dashed curve ---
# Compose fragments by type alone, ignoring who is declared -- so uses need not
# be declared. This is the "bottom-up, no attribute discipline" cell.
def naive_bu_program(rng, depth):
    atoms = [str(rng.randint(0, 9)) for _ in range(2)] + [rng.choice(ALPHA)]
    def expr(d):
        if d > 0 and rng.random() < 0.4:
            return rng.choice(ALPHA) + "+" + expr(d - 1)
        if d > 0 and rng.random() < 0.3:
            return rng.choice(ALPHA) + "=" + expr(d - 1)
        return rng.choice(atoms + [rng.choice(ALPHA)])
    parts = []
    for _ in range(rng.randint(1, depth + 1)):
        r = rng.random()
        if r < 0.4:                                   # a declaration (random name)
            parts.append("int " + rng.choice(ALPHA) + "=" + expr(depth) + ";")
        else:                                         # an expr-statement (may use undeclared)
            parts.append(expr(depth) + ";")
    return "{" + "".join(parts) + "}"

# ---------------------------------------------------------------------------
LEN_BINS = [(0, 20), (20, 45), (45, 60), (60, 80), (80, 10 ** 9)]
def bin_of(n):
    for i, (lo, hi) in enumerate(LEN_BINS):
        if lo <= n < hi:
            return i
    return len(LEN_BINS) - 1

def validity_by_length(make, n, seed, clang_sample=0, cc="clang"):
    """make(rng, depth) -> program. Returns per-bin (count, valid) + clang agree."""
    rng = random.Random(seed)
    tot = [[0, 0] for _ in LEN_BINS]       # [count, oracle_valid] per bin
    cl_checked = cl_agree = 0
    for i in range(n):
        d = rng.randint(1, 7)              # vary depth -> vary length
        p = make(rng, d)
        b = bin_of(len(p))
        ok = well_scoped(p)
        tot[b][0] += 1
        if ok:
            tot[b][1] += 1
        if cl_checked < clang_sample:
            cl_checked += 1
            if clang_ok(p, cc) == ok:
                cl_agree += 1
    bins = []
    for (lo, hi), (c, v) in zip(LEN_BINS, tot):
        bins.append({"lo": lo, "hi": (None if hi > 10 ** 8 else hi),
                     "n": c, "valid": v,
                     "rate": round(v / c, 4) if c else None})
    allc = sum(c for c, _ in tot); allv = sum(v for _, v in tot)
    return {"bins": bins, "n": allc, "valid": allv,
            "validity_rate": round(allv / allc, 4) if allc else None,
            "clang_checked": cl_checked, "clang_agree": cl_agree}

def throughput(make, seconds, seed, depth):
    """valid programs/s for a generator over a fixed wall-clock budget."""
    rng = random.Random(seed)
    gen = valid = 0
    t0 = time.perf_counter(); deadline = t0 + seconds
    while True:
        p = make(rng, depth); gen += 1
        if well_scoped(p):
            valid += 1
        if (gen & 0x3FF) == 0 and time.perf_counter() > deadline:
            break
    el = time.perf_counter() - t0
    return {"generated": gen, "valid": valid, "seconds": round(el, 3),
            "validity_rate": round(valid / gen, 4) if gen else None,
            "gen_per_sec": round(gen / el) if el else None,
            "valid_per_sec": round(valid / el) if el else None}

# ---- reuse ablation --------------------------------------------------------
def build_fragment(rng, depth):
    """A valid, self-contained block fragment '{...}' with its free-var mask:
    a few decls + expr-stmts, scope-correct, like a dictionary component."""
    scope = []; free = 0; body = []
    for _ in range(rng.randint(1, depth)):
        if rng.random() < 0.5 or not scope:
            v = rng.choice([c for c in ALPHA if c not in scope] or ALPHA)
            rhs = str(rng.randint(0, 9)) if not scope else rng.choice(scope)
            body.append("int " + v + "=" + rhs + ";"); scope.append(v)
        else:
            a = rng.choice(scope); b = rng.choice(scope + [str(rng.randint(0, 9))])
            body.append(a + "=" + a + "+" + b + ";")
    # block hides its own decls -> no free vars escape; fragment is closed
    return "{" + "".join(body) + "}", 0

def reuse_assemble(parts_pool, rng, target_len):
    """assemble a program by sampling prebuilt closed fragments (REUSE ON)."""
    out = []; L = 0
    while L < target_len:
        s, _ = parts_pool[rng.randrange(len(parts_pool))]
        out.append(s); L += len(s)
    return "{" + "".join(out) + "}"

def run_reuse_on(seconds, seed, target_len, pool_size, depth):
    rng = random.Random(seed)
    t0 = time.perf_counter()
    pool = [build_fragment(rng, depth) for _ in range(pool_size)]   # built ONCE
    build_s = time.perf_counter() - t0
    emitted = valid = 0
    tg = time.perf_counter(); deadline = tg + seconds
    while True:
        p = reuse_assemble(pool, rng, target_len); emitted += 1
        if well_scoped(p):
            valid += 1
        if (emitted & 0x3FF) == 0 and time.perf_counter() > deadline:
            break
    gen_s = time.perf_counter() - tg
    return {"mode": "reuse_on", "pool_size": pool_size, "build_s": round(build_s, 3),
            "emitted": emitted, "valid": valid, "gen_s": round(gen_s, 3),
            "validity_rate": round(valid / emitted, 4) if emitted else None,
            "progs_per_sec": round(emitted / gen_s) if gen_s else None}

def run_reuse_off(seconds, seed, target_len, depth):
    """same program shape, but every fragment regenerated fresh (REUSE OFF)."""
    rng = random.Random(seed)
    emitted = valid = 0
    t0 = time.perf_counter(); deadline = t0 + seconds
    while True:
        out = []; L = 0
        while L < target_len:
            s, _ = build_fragment(rng, depth)          # regenerated, not reused
            out.append(s); L += len(s)
        p = "{" + "".join(out) + "}"; emitted += 1
        if well_scoped(p):
            valid += 1
        if (emitted & 0x3FF) == 0 and time.perf_counter() > deadline:
            break
    el = time.perf_counter() - t0
    return {"mode": "reuse_off", "emitted": emitted, "valid": valid, "gen_s": round(el, 3),
            "validity_rate": round(valid / emitted, 4) if emitted else None,
            "progs_per_sec": round(emitted / el) if el else None}

# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=50000)       # programs per validity sweep
    ap.add_argument("--seconds", type=float, default=6.0) # throughput budget per cell
    ap.add_argument("--depth", type=int, default=5)
    ap.add_argument("--target-len", type=int, default=80)
    ap.add_argument("--pool-size", type=int, default=2000)
    ap.add_argument("--clang-sample", type=int, default=0)
    ap.add_argument("--cc", default="clang")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    def td_naive(rng, d):  return TopDown(rng, d).gen()
    def td_scoped(rng, d): return TopDownScoped(rng, d).gen()

    out = {"params": vars(args)}
    out["validity"] = {
        "td_naive":  validity_by_length(td_naive,  args.n, args.seed + 1, args.clang_sample, args.cc),
        "bu_noattr": validity_by_length(naive_bu_program, args.n, args.seed + 2, args.clang_sample, args.cc),
        "td_scoped": validity_by_length(td_scoped, args.n, args.seed + 3, args.clang_sample, args.cc),
    }
    out["throughput"] = {
        "td_naive":  throughput(td_naive,  args.seconds, args.seed + 11, args.depth),
        "td_scoped": throughput(td_scoped, args.seconds, args.seed + 12, args.depth),
    }
    out["reuse"] = {
        "on":  run_reuse_on(args.seconds, args.seed + 21, args.target_len, args.pool_size, args.depth),
        "off": run_reuse_off(args.seconds, args.seed + 22, args.target_len, args.depth),
    }
    print(json.dumps(out, indent=2))

if __name__ == "__main__":
    main()
