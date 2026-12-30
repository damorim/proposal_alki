#!/usr/bin/env python3
"""
Keystone driver: measure (1) SQLite acceptance rate and (2) cumulative sqlite3.c
coverage for Alki (valid-by-construction) vs a syntax-only baseline (same grammar
and fragments, attribute check OFF), by count and by wall-clock.

Real runs only. Coverage = executed source lines of sqlite3.c under llvm-cov gcov.
"""
import json, os, subprocess, sys, time, random, argparse

HERE = os.path.dirname(os.path.abspath(__file__))
import sql_keystone as K
from grammar_bottomup import saturate

SQLITE_DIR = os.path.join(HERE, "sqlite-amalgamation-3500400")
COV_BIN = os.path.join(SQLITE_DIR, "sqlite3_cov")
SYS_SQLITE = "sqlite3"

SEED_ROWS = (
    "INSERT INTO t1 VALUES (1,'a',1.5),(2,'b',2.5),(3,'c',3.5),(4,'a',4.5),(5,'b',5.5);"
    "INSERT INTO t2 VALUES (1,'x',0.1),(2,'y',0.2),(3,'z',0.3),(1,'x',0.4);"
    "INSERT INTO t3 VALUES (1,'p'),(2,'q'),(3,'r');"
)
PRELUDE = K.SCHEMA_SQL + SEED_ROWS


def gen(comp, n, resolve, seed):
    t0 = time.time()
    qs = K.emit_queries(comp, n, resolve=resolve, seed=seed)
    return qs, time.time() - t0


def acceptance(queries):
    """Fraction of queries SQLite prepares+runs without error. One process, schema
    once; count 'Error:' lines on stderr (sqlite3 shell continues after errors)."""
    script = PRELUDE + "\n" + "\n".join(queries) + "\n"
    t0 = time.time()
    p = subprocess.run([SYS_SQLITE, ":memory:"], input=script,
                       capture_output=True, text=True)
    dt = time.time() - t0
    errs = sum(1 for ln in p.stderr.splitlines() if ln.startswith("Error:") or
               " Error:" in ln or ln.strip().startswith("Parse error") or
               ln.strip().startswith("Runtime error"))
    n = len(queries)
    return (n - errs) / n if n else 0.0, errs, dt


def _reset_gcda():
    for root, _, files in os.walk(SQLITE_DIR):
        for f in files:
            if f.endswith(".gcda"):
                os.remove(os.path.join(root, f))


def covered_lines():
    """Run llvm-cov gcov over sqlite3.c and count executed source lines."""
    subprocess.run(["llvm-cov", "gcov", "sqlite3.c"], cwd=SQLITE_DIR,
                   capture_output=True, text=True)
    gcov = os.path.join(SQLITE_DIR, "sqlite3.c.gcov")
    n = 0
    with open(gcov, errors="ignore") as fh:
        for ln in fh:
            head = ln.split(":", 1)[0].strip()
            if head and head not in ("-", "#####") and not head.startswith("="):
                # executed lines have a positive count (possibly with '*')
                try:
                    int(head.rstrip("*"))
                    n += 1
                except ValueError:
                    pass
    return n


def run_consumer(queries):
    """Feed schema+rows+queries to the instrumented binary (accumulates .gcda).
    Returns wall-clock seconds for the consumer."""
    script = PRELUDE + "\n" + "\n".join(queries) + "\n"
    t0 = time.time()
    subprocess.run([COV_BIN, ":memory:"], input=script,
                   capture_output=True, text=True)
    return time.time() - t0


def coverage_for(queries, label):
    _reset_gcda()
    ct = run_consumer(queries)
    cov = covered_lines()
    print("  [%s] consumer %.3fs, covered sqlite3.c lines = %d" % (label, ct, cov))
    return cov, ct


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    g = K.build_grammar()
    json.dump(g, open(os.path.join(HERE, "sql.grammar.json"), "w"), indent=1)
    spec = K.SQLSpec()
    t0 = time.time()
    comp = saturate(g, spec, rounds=8, maxlen=140, per_alt=200, seed=args.seed)
    sat_t = time.time() - t0
    print("saturation %.2fs; fragment counts: expr=%d pred=%d selitem=%d"
          % (sat_t, len(comp["expr"]), len(comp["pred"]), len(comp["selitem"])))

    print("\n=== generation ===")
    alki_q, alki_gt = gen(comp, args.n, True, args.seed)
    base_q, base_gt = gen(comp, args.n, False, args.seed)
    print("  Alki : %d queries in %.3fs (%.0f q/s)" % (args.n, alki_gt, args.n / alki_gt))
    print("  Base : %d queries in %.3fs (%.0f q/s)" % (args.n, base_gt, args.n / base_gt))

    print("\n=== acceptance (sqlite prepares+runs w/o error) ===")
    a_acc, a_err, a_dt = acceptance(alki_q)
    b_acc, b_err, b_dt = acceptance(base_q)
    print("  Alki : %.1f%% accepted (%d/%d errors)" % (100 * a_acc, a_err, args.n))
    print("  Base : %.1f%% accepted (%d/%d errors)" % (100 * b_acc, b_err, args.n))

    print("\n=== coverage at fixed count N=%d ===" % args.n)
    a_cov, a_ct = coverage_for(alki_q, "Alki")
    b_cov, b_ct = coverage_for(base_q, "Base")
    print("  delta (Alki - Base) = %d lines" % (a_cov - b_cov))

    print("\n=== coverage curve vs count ===")
    pts = [p for p in (100, 250, 500, 1000, 2000, args.n) if p <= args.n]
    pts = sorted(set(pts))
    for k in pts:
        ac, _ = coverage_for(alki_q[:k], "Alki@%d" % k)
        bc, _ = coverage_for(base_q[:k], "Base@%d" % k)
        print("    N=%-5d  Alki=%d  Base=%d  delta=%d" % (k, ac, bc, ac - bc))

    out = {
        "n": args.n, "seed": args.seed,
        "saturation_s": sat_t,
        "gen_qps": {"alki": args.n / alki_gt, "baseline": args.n / base_gt},
        "acceptance": {"alki": a_acc, "baseline": b_acc},
        "coverage_fixed_count": {"alki": a_cov, "baseline": b_cov},
        "consumer_s": {"alki": a_ct, "baseline": b_ct},
    }
    op = os.path.join(HERE, "sql_cov_result_seed%d.json" % args.seed)
    json.dump(out, open(op, "w"), indent=2)
    print("\nwrote", op)


if __name__ == "__main__":
    main()
