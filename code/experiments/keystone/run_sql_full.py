#!/usr/bin/env python3
"""
Full keystone run: validity + sqlite3.c coverage, Alki (valid-by-construction) vs
syntax-only baseline (same grammar/fragments, attribute check off).

Reports, over several seeds:
  * acceptance rate (sqlite prepares+runs w/o error)
  * coverage at a fixed query COUNT (and above the schema-only floor)
  * coverage under a fixed WALL-CLOCK budget (the cheap-consumer point: throughput
    converts, unlike a C compiler where compilation is the bottleneck)
  * generation and end-to-end throughput

Real runs only.
"""
import json, os, subprocess, sys, time, random, statistics as st

HERE = os.path.dirname(os.path.abspath(__file__))
import sql_keystone as K
from grammar_bottomup import saturate

SQLITE_DIR = os.path.join(HERE, "sqlite-amalgamation-3500400")
COV_BIN = os.path.join(SQLITE_DIR, "sqlite3_cov")
SYS_SQLITE = "sqlite3"
PRELUDE = K.SCHEMA_SQL + (
    "INSERT INTO t1 VALUES (1,'a',1.5),(2,'b',2.5),(3,'c',3.5),(4,'a',4.5),(5,'b',5.5);"
    "INSERT INTO t2 VALUES (1,'x',0.1),(2,'y',0.2),(3,'z',0.3),(1,'x',0.4);"
    "INSERT INTO t3 VALUES (1,'p'),(2,'q'),(3,'r');")


def reset_gcda():
    for root, _, files in os.walk(SQLITE_DIR):
        for f in files:
            if f.endswith(".gcda"):
                os.remove(os.path.join(root, f))


def covered_lines():
    subprocess.run(["llvm-cov", "gcov", "sqlite3.c"], cwd=SQLITE_DIR,
                   capture_output=True, text=True)
    n = 0
    with open(os.path.join(SQLITE_DIR, "sqlite3.c.gcov"), errors="ignore") as fh:
        for ln in fh:
            head = ln.split(":", 1)[0].strip()
            try:
                int(head.rstrip("*")); n += 1
            except ValueError:
                pass
    return n


def run_consumer(queries):
    script = PRELUDE + "\n" + "\n".join(queries) + "\n"
    t0 = time.time()
    subprocess.run([COV_BIN, ":memory:"], input=script, capture_output=True, text=True)
    return time.time() - t0


def acceptance(queries):
    """Fraction SQLite prepares w/o error. Batched; sqlite3 reports one
    'Parse error near line N:' (or 'Runtime error near line N:') per failed
    statement, followed by echo + caret lines we must not double-count."""
    script = PRELUDE + "\n" + "\n".join(queries) + "\n"
    p = subprocess.run([SYS_SQLITE, ":memory:"], input=script, capture_output=True, text=True)
    errs = sum(1 for ln in p.stderr.splitlines()
               if ln.startswith("Parse error near line")
               or ln.startswith("Runtime error near line"))
    return (len(queries) - errs) / len(queries)


def cov_at(queries):
    reset_gcda(); run_consumer(queries); return covered_lines()


def budget_run(comp, resolve, budget_s, seed0):
    """Generate+consume in batches until the wall-clock budget elapses; return
    (queries_consumed, covered_lines)."""
    reset_gcda()
    rng = random.Random(seed0)
    nq, batch = 0, 1000
    t_end = time.time() + budget_s
    while time.time() < t_end:
        qs = K.emit_queries(comp, batch, resolve=resolve, seed=rng.randrange(1 << 30))
        run_consumer(qs)
        nq += batch
    return nq, covered_lines()


def main():
    nmax = int(sys.argv[1]) if len(sys.argv) > 1 else 5000
    seeds = [0, 1, 2, 3, 4]

    g = K.build_grammar()
    json.dump(g, open(os.path.join(HERE, "sql.grammar.json"), "w"), indent=1)
    spec = K.SQLSpec()
    t0 = time.time()
    comp = saturate(g, spec, rounds=8, maxlen=140, per_alt=200, seed=0)
    sat_t = time.time() - t0
    floor = cov_at([])
    # generation throughput
    t0 = time.time(); K.emit_queries(comp, 20000, resolve=True, seed=0)
    gqps = 20000 / (time.time() - t0)
    print("saturation %.2fs; fragments expr=%d pred=%d; floor=%d lines; gen=%.0f q/s"
          % (sat_t, len(comp["expr"]), len(comp["pred"]), floor, gqps))

    # 1) validity over seeds (fixed count)
    accs = []
    for s in seeds:
        aq = K.emit_queries(comp, 2000, resolve=True, seed=s)
        bq = K.emit_queries(comp, 2000, resolve=False, seed=s)
        accs.append((acceptance(aq), acceptance(bq)))
    a_acc = st.mean(a for a, _ in accs); b_acc = st.mean(b for _, b in accs)
    print("\n=== validity (N=2000, %d seeds) ===" % len(seeds))
    print("  Alki %.1f%%   Baseline %.1f%%" % (100*a_acc, 100*b_acc))

    # 2) coverage-vs-count EFFICIENCY curve (mean of 3 seeds); coverage saturates,
    #    so the gap is about reaching the plateau with fewer queries.
    Ns = [25, 50, 100, 200, 400, 800, 1600, 3200]
    curve = {}
    cseeds = [0, 1, 2]
    for N in Ns:
        a_pts, b_pts = [], []
        for s in cseeds:
            aq = K.emit_queries(comp, N, resolve=True, seed=s)
            bq = K.emit_queries(comp, N, resolve=False, seed=s)
            a_pts.append(cov_at(aq) - floor)
            b_pts.append(cov_at(bq) - floor)
        curve[N] = (st.mean(a_pts), st.mean(b_pts))
        print("  N=%-5d  Alki=%.0f  Base=%.0f  (Alki/Base=%.2fx)"
              % (N, curve[N][0], curve[N][1], curve[N][0]/max(1, curve[N][1])))

    # 3) queries-to-target: how many queries to reach 95% of Alki's plateau.
    plateau = cov_at(K.emit_queries(comp, nmax, resolve=True, seed=0)) - floor
    target = 0.95 * plateau

    def queries_to(resolve):
        lo, hi = 0, nmax
        # coarse scan then report first N (from a fixed grid) reaching target
        for N in [25, 50, 100, 200, 400, 800, 1600, 3200, nmax]:
            q = K.emit_queries(comp, N, resolve=resolve, seed=0)
            if cov_at(q) - floor >= target:
                return N
        return None
    qa, qb = queries_to(True), queries_to(False)
    print("\n=== queries to reach 95%% of plateau (%d lines above floor) ===" % plateau)
    print("  Alki first grid-N >= target: %s" % qa)
    print("  Base first grid-N >= target: %s" % qb)

    out = dict(nmax=nmax, seeds=seeds, floor=floor, saturation_s=sat_t, gen_qps=gqps,
               validity=dict(alki=a_acc, baseline=b_acc),
               plateau_above_floor=plateau,
               coverage_curve={str(k): dict(alki=v[0], baseline=v[1]) for k, v in curve.items()},
               queries_to_95pct=dict(alki=qa, baseline=qb))
    op = os.path.join(HERE, "sql_full_result.json")
    json.dump(out, open(op, "w"), indent=2)
    print("\nwrote", op)


if __name__ == "__main__":
    main()
