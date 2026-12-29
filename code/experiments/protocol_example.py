#!/usr/bin/env python3
"""
WORKED EXAMPLE of the grammar/attribute-creation protocol (paper App. A).

This runs the protocol once, end to end, on a single constraint, and logs the
three steps so the result is checkable:

  (1) OBJECTIVE + measurable ORACLE.
      Constraint: signed `int` arithmetic over {+,-,*} must be free of overflow
      (the sole undefined behavior here). Oracle: clang's undefined-behavior
      sanitizer -- a program "passes" iff it runs with no runtime-error line.

  (2) GENERATED RULE (the LLM's output for this objective): a *value-range*
      synthesized attribute -- each fragment carries an interval [lo,hi] in int;
      a constant c has [c,c]; composition combines child intervals and is
      admissible (not bottom) only if the result stays in [INT_MIN, INT_MAX].

  (3) ORACLE CHECK: build expressions bottom-up under the rule, emit them, and
      compile+run under the sanitizer. Expected: 100% UB-free at every depth.

This is ONE captured instance demonstrating the protocol, NOT a success-rate
evaluation of it (see the Discussion). Prints a JSON trace.
"""
import argparse, json, os, random, subprocess, sys

INT_MIN, INT_MAX = -2**31, 2**31 - 1
OPS = ["+", "-", "*"]

# ---- (2) the generated rule: value-range synthesized attribute -------------
def in_range(lo, hi):
    return INT_MIN <= lo and hi <= INT_MAX

def combine(op, a, b):
    (alo, ahi), (blo, bhi) = a, b
    if op == "+":
        return (alo + blo, ahi + bhi)
    if op == "-":
        return (alo - bhi, ahi - blo)
    corners = [alo * blo, alo * bhi, ahi * blo, ahi * bhi]
    return (min(corners), max(corners))

def leaves(rng, cap):
    vals = [rng.randint(-cap, cap) for _ in range(4)]
    def tok(c):
        return str(c) if c >= 0 else f"({c})"   # avoid --/+- token clashes
    return [(tok(v), (v, v)) for v in vals]

def bu_expr(rng, lv, depth, tries=40):
    """Compose only in-range (admissible) children; else fall back to a leaf."""
    if depth == 0:
        return rng.choice(lv)
    for _ in range(tries):
        l = bu_expr(rng, lv, depth - 1)
        r = bu_expr(rng, lv, depth - 1)
        op = rng.choice(OPS)
        iv = combine(op, l[1], r[1])
        if in_range(*iv):                       # admissible; bottom otherwise
            return (f"({l[0]}{op}{r[0]})", iv)
    return rng.choice(lv)

# ---- (3) the oracle: clang UBSan -------------------------------------------
def ub_free(src, workdir, idx):
    c = os.path.join(workdir, f"e{idx}.c")
    b = os.path.join(workdir, f"e{idx}.out")
    with open(c, "w") as f:
        f.write(src)
    cc = subprocess.run(
        ["clang", "-O0", "-fsanitize=undefined",
         "-fno-sanitize-recover=undefined", c, "-o", b],
        capture_output=True, text=True)
    if cc.returncode != 0:
        return None
    r = subprocess.run([b], capture_output=True, text=True, timeout=10)
    os.unlink(c); os.unlink(b)
    return r.returncode == 0 and "runtime error" not in r.stderr

def emit(e):
    return ('#include <stdio.h>\nint main(void){long long c=0;'
            f'c+=(long long)({e});printf("%lld\\n",c);return 0;}}\n')

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--depths", default="2,4,6")
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--cap", type=int, default=20000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.workdir, exist_ok=True)
    rng = random.Random(a.seed)
    trace = {"objective": "signed-int {+,-,*} free of overflow UB",
             "oracle": "clang -O0 -fsanitize=undefined -fno-sanitize-recover",
             "by_depth": {}}
    idx = 0
    for d in (int(x) for x in a.depths.split(",")):
        clean = total = 0
        sample = None
        for _ in range(a.n):
            lv = leaves(rng, a.cap)
            e = bu_expr(rng, lv, d)[0]
            if sample is None:
                sample = e
            v = ub_free(emit(e), a.workdir, idx); idx += 1
            if v is None:
                continue
            total += 1; clean += int(v)
        pct = round(100 * clean / total, 1) if total else None
        trace["by_depth"][d] = {"ub_free_pct": pct, "n": total, "sample_expr": sample}
        print(f"depth {d}: {clean}/{total} UB-free  e.g. {sample}", file=sys.stderr)
    with open(a.out, "w") as f:
        json.dump(trace, f, indent=2)
    print("WROTE", a.out, file=sys.stderr)

if __name__ == "__main__":
    main()
