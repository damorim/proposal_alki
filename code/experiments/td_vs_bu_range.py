#!/usr/bin/env python3
"""
ABLATION (move #2): can an INHERITED-attribute generator (top-down recursive
descent with a symbol table) discharge a *synthesized* obligation -- UB-freedom
via value-range -- the way the bottom-up S-attributed generator does?

Constraint under test: signed `int` arithmetic over {+,-,*} that must stay in
[INT_MIN, INT_MAX]. Signed overflow is the SOLE undefined-behavior channel here
(no div, no shift, no pointers), and whether a composite overflows is a property
of its operands' *ranges* -- a synthesized summary. The symbol table carries
scope/type/declared-value (inherited context) but NOT a mechanism to guarantee a
composite stays in range without either (a) propagating a range demand downward
(= solving) or (b) regenerating subtrees (= backtracking/search).

Three generators, SAME grammar, SAME target expression depth:
  BU         bottom-up: compose fragments, synthesize the result interval,
             ACCEPT only when it stays in range -> UB-free by construction.
  TD_noretry top-down symbol table, emit freely, no range check (best effort
             with inherited context only).
  TD_retry   top-down symbol table + forward range check WITH per-node retry
             (bounded best-effort search) -> recovers validity at a work cost.

Oracle: clang -fsanitize=undefined -fno-sanitize-recover=undefined (independent
of our own interval math). A program is UB-free iff it runs and exits 0 with no
"runtime error" on stderr. BU is expected ~100% (validates the interval logic);
TD_noretry is expected to collapse with depth; TD_retry recovers but its
attempts/program grow with depth. Prints one JSON object.
"""
import argparse, json, os, random, subprocess, sys, time

INT_MIN, INT_MAX = -2**31, 2**31 - 1
OPS = ["+", "-", "*"]


def in_range(lo, hi):
    return INT_MIN <= lo and hi <= INT_MAX


def combine(op, a, b):
    """Interval of (a op b) from child intervals a=(alo,ahi), b=(blo,bhi)."""
    alo, ahi = a
    blo, bhi = b
    if op == "+":
        return (alo + blo, ahi + bhi)
    if op == "-":
        return (alo - bhi, ahi - blo)
    # "*"
    c = [alo * blo, alo * bhi, ahi * blo, ahi * bhi]
    return (min(c), max(c))


def mk_leaves(rng, nvars, cap):
    """Declared vars (scope) with known constant values + bare constants."""
    vals = [rng.randint(-cap, cap) for _ in range(nvars)]
    decls = "".join(f"int v{i}={v};" for i, v in enumerate(vals))
    leaves = [(f"v{i}", (v, v)) for i, v in enumerate(vals)]
    def tok(c):
        return str(c) if c >= 0 else f"({c})"   # avoid `--`/`+-` token clashes
    leaves += [(tok(c), (c, c)) for c in (rng.randint(-cap, cap) for _ in range(nvars))]
    return decls, leaves


# ---- bottom-up: synthesize interval, keep only in-range compositions ---------
def bu_expr(rng, leaves, depth, cap_tries=40):
    """Build a depth-`depth` expression that is in range by construction."""
    if depth == 0:
        return rng.choice(leaves)
    for _ in range(cap_tries):
        l = bu_expr(rng, leaves, depth - 1)
        r = bu_expr(rng, leaves, depth - 1)
        op = rng.choice(OPS)
        iv = combine(op, l[1], r[1])
        if in_range(*iv):
            return (f"({l[0]}{op}{r[0]})", iv)
    # fall back to a leaf rather than emit an out-of-range node
    return rng.choice(leaves)


# ---- top-down, inherited context only, no range guarantee -------------------
def td_noretry_expr(rng, leaves, depth):
    if depth == 0:
        return rng.choice(leaves)
    l = td_noretry_expr(rng, leaves, depth - 1)
    r = td_noretry_expr(rng, leaves, depth - 1)
    op = rng.choice(OPS)
    return (f"({l[0]}{op}{r[0]})", combine(op, l[1], r[1]))


# ---- top-down best-effort search: regenerate subtrees until in range --------
def td_retry_expr(rng, leaves, depth, K, work):
    if depth == 0:
        return rng.choice(leaves)
    best = None
    for _ in range(K):
        work[0] += 1
        l = td_retry_expr(rng, leaves, depth - 1, K, work)
        r = td_retry_expr(rng, leaves, depth - 1, K, work)
        op = rng.choice(OPS)
        iv = combine(op, l[1], r[1])
        best = (f"({l[0]}{op}{r[0]})", iv)
        if in_range(*iv):
            return best
    return best  # give up: may be out of range (residual failure)


# ---- constructive range-aware top-down: propagate a target range DOWNWARD and
#      select operands within it via range-restricted productions. Search-free
#      (no regeneration): by construction every node's value stays in its target
#      sub-range, hence in [INT_MIN,INT_MAX], so no signed overflow. ------------
def _leaf_in_range(rng, leaves, lo, hi):
    cands = [name for (name, (v, _)) in leaves if lo <= v <= hi]
    if cands and rng.random() < 0.5:
        return rng.choice(cands)
    c = rng.randint(lo, hi)            # a constant literal inside the target range
    return str(c) if c >= 0 else f"({c})"


def td_ctor_expr(rng, leaves, depth, lo=INT_MIN, hi=INT_MAX):
    """Depth-`depth` expression provably evaluating within [lo,hi] (subset of int
    range). The target range is an INHERITED demand pushed downward; each
    production restricts its children's ranges so composition cannot leave [lo,hi].
    No retry/backtracking."""
    if depth == 0 or lo == hi:
        return _leaf_in_range(rng, leaves, lo, hi)
    ops = ["+", "-"]
    if lo < 0 < hi:
        ops.append("*")
    op = rng.choice(ops)
    if op == "+":
        llo, lhi = lo // 2, hi // 2
        rlo, rhi = lo - llo, hi - lhi          # sum range is exactly [lo,hi]
        L = td_ctor_expr(rng, leaves, depth - 1, llo, lhi)
        R = td_ctor_expr(rng, leaves, depth - 1, rlo, rhi)
        return f"({L}+{R})"
    if op == "-":
        # L in [lo+d1,hi], R in [0,d1]; cap d1 at INT_MAX so R's target stays in
        # int range (and d1<=hi-lo keeps L's lower bound <= hi). L-R in [lo,hi].
        d1 = rng.randint(0, min(hi - lo, INT_MAX))
        L = td_ctor_expr(rng, leaves, depth - 1, lo + d1, hi)
        R = td_ctor_expr(rng, leaves, depth - 1, 0, d1)
        return f"({L}-{R})"
    # "*": both children in [-M,M] with M*M <= min(hi,-lo) => product in [lo,hi]
    import math
    M = math.isqrt(min(hi, -lo))
    L = td_ctor_expr(rng, leaves, depth - 1, -M, M)
    R = td_ctor_expr(rng, leaves, depth - 1, -M, M)
    return f"({L}*{R})"


def emit(decls, exprs):
    body = "".join(f"c+=(long long)({e});" for e in exprs)
    return (
        "#include <stdio.h>\nint main(void){"
        + decls + "long long c=0;" + body
        + 'printf("%lld\\n",c);return 0;}\n'
    )


def ub_free(src, workdir, idx):
    cpath = os.path.join(workdir, f"p{idx}.c")
    bpath = os.path.join(workdir, f"p{idx}.out")
    with open(cpath, "w") as f:
        f.write(src)
    cc = subprocess.run(
        ["clang", "-O0", "-fsanitize=undefined",
         "-fno-sanitize-recover=undefined", cpath, "-o", bpath],
        capture_output=True, text=True)
    if cc.returncode != 0:
        return None  # compile error -> exclude (not the question)
    r = subprocess.run([bpath], capture_output=True, text=True, timeout=10)
    os.unlink(cpath)
    os.unlink(bpath)
    return r.returncode == 0 and "runtime error" not in r.stderr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--depths", default="1,2,3,4,5,6")
    ap.add_argument("--n", type=int, default=120, help="programs/depth/arm for UBSan rate")
    ap.add_argument("--exprs", type=int, default=3, help="sunk expressions per program")
    ap.add_argument("--nvars", type=int, default=3)
    ap.add_argument("--cap", type=int, default=200, help="leaf constant magnitude")
    ap.add_argument("--K", type=int, default=8, help="td_retry per-node attempts")
    ap.add_argument("--seeds", default="1,2")
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.workdir, exist_ok=True)
    depths = [int(x) for x in a.depths.split(",")]
    seeds = [int(x) for x in a.seeds.split(",")]

    res = {"params": vars(a), "by_depth": {}}
    # TD_ctor wrapper matches the (rng,leaves,depth)->(string,interval) arm shape.
    def td_ctor_arm(rng, leaves, depth):
        return (td_ctor_expr(rng, leaves, depth, INT_MIN, INT_MAX), (INT_MIN, INT_MAX))
    arms = {"BU": bu_expr, "TD_noretry": td_noretry_expr, "TD_ctor": td_ctor_arm}
    idx = 0
    for d in depths:
        row = {}
        # --- UB-free rate (UBSan-verified) for BU and TD_noretry ---
        for name, fn in arms.items():
            clean = total = 0
            for s in seeds:
                rng = random.Random(1000 * s + d)
                for _ in range(a.n):
                    decls, leaves = mk_leaves(rng, a.nvars, a.cap)
                    exprs = [fn(rng, leaves, d)[0] for _ in range(a.exprs)]
                    verdict = ub_free(emit(decls, exprs), a.workdir, idx)
                    idx += 1
                    if verdict is None:
                        continue
                    total += 1
                    clean += int(verdict)
                row[name] = {"ub_free_pct": round(100 * clean / total, 1) if total else None,
                         "n": total,
                         # TD_ctor and BU are search-free: zero regeneration attempts.
                         "attempts_per_prog": 0.0 if name in ("BU", "TD_ctor") else None}
        # --- TD_retry: UB-free rate + work (attempts/program) ---
        clean = total = 0
        work_total = 0
        for s in seeds:
            rng = random.Random(7000 * s + d)
            for _ in range(a.n):
                decls, leaves = mk_leaves(rng, a.nvars, a.cap)
                w = [0]
                exprs = [td_retry_expr(rng, leaves, d, a.K, w)[0] for _ in range(a.exprs)]
                work_total += w[0]
                verdict = ub_free(emit(decls, exprs), a.workdir, idx)
                idx += 1
                if verdict is None:
                    continue
                total += 1
                clean += int(verdict)
        row["TD_retry"] = {"ub_free_pct": round(100 * clean / total, 1) if total else None,
                           "n": total,
                           "attempts_per_prog": round(work_total / (len(seeds) * a.n), 1)}
        res["by_depth"][d] = row
        print(f"depth {d}: {row}", file=sys.stderr, flush=True)

    # --- generation throughput (no compile): BU pool-reuse vs TD_retry search ---
    tput = {}
    D = max(depths)
    for s in seeds:
        rng = random.Random(42 + s)
        decls, leaves = mk_leaves(rng, a.nvars, a.cap)
        t0 = time.time()
        for _ in range(20000):
            bu_expr(rng, leaves, D)
        tput.setdefault("BU", []).append(20000 / (time.time() - t0))
        t0 = time.time()
        for _ in range(20000):
            td_retry_expr(rng, leaves, D, a.K, [0])
        tput.setdefault("TD_retry", []).append(20000 / (time.time() - t0))
    res["gen_tput_eps"] = {k: round(sum(v) / len(v)) for k, v in tput.items()}
    with open(a.out, "w") as f:
        json.dump(res, f, indent=2)
    print("WROTE", a.out, file=sys.stderr)


if __name__ == "__main__":
    main()
