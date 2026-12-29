#!/usr/bin/env python3
"""
Phase-1 MAIN experiment: bottom-up vs top-down generation of well-scoped
scriptsize-C programs (the ISLa/Fandango benchmark).

Key idea under test (the plan's proposal): a bottom-up generator keeps a
*component dictionary* of valid program fragments indexed by the scope/type
context they require, and composes only well-formed programs -- never
"committing to a path" that dead-ends on an undeclared variable the way
top-down does. Here a fragment's required context is a BITMASK over the
variable alphabet, which is exactly the store's integer index key.

Generative moves (all preserve C1 declared-before-use and C2 no-redeclaration):
  * seq(f1,f2)   : concatenate two block-statements; f2 may use f1's decls.
                   free = f1.free | (f2.free & ~f1.decls);  requires disjoint decls (C2)
  * block(f)     : "{"+f+"}" ; hides inner decls (new scope)
  * discharge(f) : prepend "int v=0;" for a free var v  ->  free &= ~bit(v)
A fragment with free==0 is a complete, well-scoped program (emit "{"+text+"}").

Runs ONE (mode, backend) configuration, prints a JSON line.
"""
import os as _os, sys as _sys  # bootstrap: make Alki's src/ importable when run from anywhere
_d = _os.path.dirname(_os.path.abspath(__file__))
while _d != _os.path.dirname(_d) and not _os.path.isfile(_os.path.join(_d, 'src', 'grammar_bottomup.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'src'))
import argparse, json, os, struct, sys, tempfile, shutil, threading, time, random, array

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from stores import BACKENDS
from scriptsizec import TopDown, well_scoped, clang_ok, skeleton

ALPHABET = "abcdefghijklmnopqrstuvwxyz"   # all 26 <id> letters -> 26-bit masks
BIT = {c: 1 << i for i, c in enumerate(ALPHABET)}

# ---------------------------------------------------------------------------
class RssSampler(threading.Thread):
    def __init__(self, interval=0.05):
        super().__init__(daemon=True)
        import psutil
        self.proc = psutil.Process(); self.interval = interval
        self.peak = 0; self._halt = threading.Event()
    def run(self):
        while not self._halt.is_set():
            try:
                r = self.proc.memory_info().rss
                if r > self.peak: self.peak = r
            except Exception:
                pass
            self._halt.wait(self.interval)
    def stop(self):
        self._halt.set(); self.join()

# payload = free_mask:u32, decls_mask:u32, then utf8 text
HDR = struct.Struct(">II")
def enc(free, decls, text):
    return HDR.pack(free, decls) + text.encode()
def dec(payload):
    free, decls = HDR.unpack(payload[:8])
    return free, decls, payload[8:].decode()

def popcount(x):
    return bin(x).count("1")

# ---------------------------------------------------------------------------
# A small bounded expression pool: (text, free_mask).  Not the explosive part.
# ---------------------------------------------------------------------------
def build_expr_pool(max_exprs):
    atoms = [(str(d), 0) for d in range(10)] + [(c, BIT[c]) for c in ALPHABET]
    pool = list(atoms)
    seen = set(t for t, _ in pool)
    # one layer of binary combinations: a+b, a-b, (a<b), v=a
    i = 0
    for (t1, m1) in atoms:
        for (t2, m2) in atoms:
            for op in ("+", "-"):
                t = t1 + op + t2
                if t not in seen:
                    seen.add(t); pool.append((t, m1 | m2))
            t = "(" + t1 + "<" + t2 + ")"
            if t not in seen:
                seen.add(t); pool.append((t, m1 | m2))
            if len(pool) >= max_exprs:
                return pool
    # a layer of assignments v = <expr>
    for v in ALPHABET:
        for (t2, m2) in atoms:
            t = v + "=" + t2
            if t not in seen:
                seen.add(t); pool.append((t, BIT[v] | m2))
            if len(pool) >= max_exprs:
                return pool
    return pool

# ---------------------------------------------------------------------------
def run_bu(backend, n_budget, max_len, round_cap, pool_size, storedir=None,
           validate=0, cc="clang", seconds=0):
    tmp = storedir or tempfile.mkdtemp(prefix="ssc_")
    path = (None if backend == "mem"
            else os.path.join(tmp, "c.db") if backend == "sqlite"
            else os.path.join(tmp, "lmdb"))
    store = BACKENDS[backend](path)

    pool = build_expr_pool(pool_size)
    emitted_programs = 0
    attempts = 0
    div_skel = set(); DIV_CAP = 2_000_000    # distinct structural shapes (capped)
    lens = [0, 1 << 30, 0]                    # [sum, min, max] of program length
    ticks = 0

    sampler = RssSampler(); sampler.start()
    t0 = time.perf_counter()
    deadline = (t0 + seconds) if seconds else None

    # --- seeds: statement fragments ---
    delta = array.array("q")
    def seed(free, decls, text):
        return store.add(free, enc(free, decls, text))
    # expression statements
    for (t, m) in pool:
        delta.append(seed(m, 0, t + ";"))
    delta.append(seed(0, 0, ";"))                           # empty statement
    # declarations
    for v in ALPHABET:
        delta.append(seed(0, BIT[v], "int " + v + ";"))     # int v;
        for (t, m) in pool[:len(ALPHABET) + 3]:
            fm = m & ~BIT[v]                                 # v declared before init use
            delta.append(seed(fm, BIT[v], "int " + v + "=" + t + ";"))
    store.flush()

    rounds = 0
    stop = False
    while delta and store.count() < n_budget and rounds < round_cap:
        rounds += 1
        new = array.array("q")

        def emit(free, decls, text):
            nonlocal stop, emitted_programs, ticks
            ticks += 1
            if deadline and (ticks & 0xFFFF) == 0 and time.perf_counter() > deadline:
                stop = True
            if len(text) > max_len:
                return not stop
            i = store.add(free, enc(free, decls, text))
            new.append(i)
            if free == 0:                                   # a complete program
                emitted_programs += 1
                L = len(text) + 2                            # "{" + text + "}"
                lens[0] += L
                if L < lens[1]: lens[1] = L
                if L > lens[2]: lens[2] = L
                if len(div_skel) < DIV_CAP:
                    div_skel.add(skeleton("{" + text + "}"))
            if store.count() >= n_budget:
                stop = True
            return not stop

        # discharge: declare a free var of each delta fragment
        for did in delta:
            if stop: break
            f, d, s = dec(store.get(did))
            if f == 0:
                continue
            v = (f & -f).bit_length() - 1                    # lowest set bit index
            vb = 1 << v
            if d & vb:                                       # already declared here
                continue
            attempts += 1
            emit(f & ~vb, d | vb, "int " + ALPHABET[v] + "=0;" + s)

        # block-wrap delta fragments (hide decls / new scope)
        if not stop:
            for did in delta:
                if stop: break
                f, d, s = dec(store.get(did))
                attempts += 1
                emit(f, 0, "{" + s + "}")

        # seq: concatenate (delta x ALL) and (ALL\delta x delta)
        if not stop:
            delta_set = set(delta)
            for aid in delta:
                if stop: break
                fa, da, sa = dec(store.get(aid))
                for bid, bpay in store.all_payloads():       # streamed, not listed
                    if stop: break
                    fb, db, sb = dec(bpay)
                    if da & db:                              # C2: decl clash
                        continue
                    attempts += 1
                    emit(fa | (fb & ~da), da | db, sa + sb)
            if not stop:
                for bid in delta:
                    if stop: break
                    fb, db, sb = dec(store.get(bid))
                    for aid, apay in store.all_payloads():    # streamed
                        if aid in delta_set:
                            continue
                        if stop: break
                        fa, da, sa = dec(apay)
                        if da & db:
                            continue
                        attempts += 1
                        emit(fa | (fb & ~da), da | db, sa + sb)

        store.flush()
        delta = new

    elapsed = time.perf_counter() - t0
    n = store.count()
    disk = store.disk_bytes()
    sampler.stop()

    # correctness: validate a sample of emitted programs (oracle + clang)
    checked = oracle_ok = clang_ok_n = 0
    samples = []
    for idx in range(n - 1, -1, -1):
        if checked >= validate and len(samples) >= 3:
            break
        f, d, s = dec(store.get(idx))
        if f != 0:
            continue
        prog = "{" + s + "}"
        if len(samples) < 3:
            samples.append(prog if len(prog) < 90 else prog[:87] + "...")
        if checked < validate:
            checked += 1
            if well_scoped(prog):
                oracle_ok += 1
            if clang_ok(prog, cc):
                clang_ok_n += 1
    store.close()
    if not storedir and backend != "mem":
        shutil.rmtree(tmp, ignore_errors=True)

    return {
        "mode": "bu", "backend": backend,
        "n_components": n, "rounds": rounds, "attempts": attempts,
        "emitted_programs": emitted_programs,
        "seconds": round(elapsed, 3),
        "programs_per_sec": round(emitted_programs / elapsed) if elapsed else None,
        "components_per_sec": round(n / elapsed) if elapsed else None,
        "peak_rss_mb": round(sampler.peak / 1024**2, 1),
        "disk_mb": round(disk / 1024**2, 1),
        "distinct_skeletons": len(div_skel),
        "skeletons_per_sec": round(len(div_skel) / elapsed) if elapsed else None,
        "skeletons_capped": len(div_skel) >= DIV_CAP,
        "prog_len_mean": round(lens[0] / emitted_programs, 1) if emitted_programs else None,
        "prog_len_min": lens[1] if emitted_programs else None,
        "prog_len_max": lens[2],
        "mb_per_million_progs": round(sampler.peak / 1024**2 / (emitted_programs / 1e6), 1)
                               if emitted_programs else None,
        "validated": checked, "oracle_valid": oracle_ok, "clang_valid": clang_ok_n,
        "samples": samples,
    }

# ---------------------------------------------------------------------------
def run_td(candidates, depth, seed, validate=0, cc="clang",
           collect=None, collect_cap=3000):
    rng = random.Random(seed)
    td = TopDown(rng, max_depth=depth)
    sampler = RssSampler(); sampler.start()
    t0 = time.perf_counter()
    generated = valid = nontrivial = nontrivial_valid = 0
    seen_valid = set()
    div_skel = set()
    ops = set()
    clang_checked = clang_agree = 0
    for _ in range(candidates):
        p = td.gen(); ops |= td.ops
        generated += 1
        ok = well_scoped(p)
        nt = len(p) >= 12 and any(ch in p for ch in ALPHABET + "ghijklmnopqrstuvwxyz")
        if nt:
            nontrivial += 1
        if ok:
            valid += 1
            seen_valid.add(p)
            div_skel.add(skeleton(p))
            if nt:
                nontrivial_valid += 1
            if collect is not None and len(collect) < collect_cap:
                collect.append(p)
        if clang_checked < validate:
            clang_checked += 1
            if clang_ok(p, cc) == ok:
                clang_agree += 1
    elapsed = time.perf_counter() - t0
    sampler.stop()
    return {
        "mode": "td", "backend": "-", "depth": depth,
        "generated": generated, "valid": valid, "distinct_valid": len(seen_valid),
        "validity_rate": round(valid / generated, 4) if generated else 0,
        "nontrivial": nontrivial, "nontrivial_valid": nontrivial_valid,
        "nontrivial_validity_rate": round(nontrivial_valid / nontrivial, 4) if nontrivial else 0,
        "seconds": round(elapsed, 3),
        "valid_per_sec": round(valid / elapsed) if elapsed else None,
        "distinct_valid_per_sec": round(len(seen_valid) / elapsed) if elapsed else None,
        "distinct_skeletons": len(div_skel),
        "peak_rss_mb": round(sampler.peak / 1024**2, 1),
        "disk_mb": 0.0,
        "clang_crosscheck": [clang_agree, clang_checked],
        "ops_covered": sorted(ops),
    }

def bits(mask):
    i = 0
    while mask:
        if mask & 1:
            yield i
        mask >>= 1; i += 1

def _build_dictionary(store, pool, warmup_n, max_len, round_cap):
    """Fill the store with valid fragments (seq / discharge / block), bounded."""
    delta = array.array("q")
    for (t, m) in pool:
        delta.append(store.add(m, enc(m, 0, t + ";")))
    delta.append(store.add(0, enc(0, 0, ";")))
    for v in ALPHABET:
        delta.append(store.add(0, enc(0, BIT[v], "int " + v + ";")))
        for (t, m) in pool[:len(ALPHABET) + 3]:
            fm = m & ~BIT[v]
            delta.append(store.add(fm, enc(fm, BIT[v], "int " + v + "=" + t + ";")))
    store.commit_round()
    # a few condition expressions (cover <test>/<paren_expr>): const, var, a<b
    conds = [("1", 0)]
    for (t, m) in pool:
        if "<" in t and len(conds) < 3:
            conds.append((t, m))
    for v in ALPHABET[:2]:
        conds.append((v, BIT[v]))
    rounds = 0
    while delta and store.count() < warmup_n and rounds < round_cap:
        rounds += 1
        new = array.array("q"); stop = False
        def em(free, decls, text):
            nonlocal stop
            if len(text) > max_len:
                return not stop
            new.append(store.add(free, enc(free, decls, text)))
            if store.count() >= warmup_n:
                stop = True
            return not stop
        for did in delta:
            if stop: break
            f, d, s = dec(store.get(did))
            if f:
                v = (f & -f).bit_length() - 1
                if not (d & (1 << v)):
                    em(f & ~(1 << v), d | (1 << v), "int " + ALPHABET[v] + "=0;" + s)
            em(f, 0, "{" + s + "}")
            # control-flow wrappers: body block hides its decls (new scope),
            # condition contributes its free vars. Covers if/else/while/do.
            ct, cm = conds[did % len(conds)]
            # grammar: `"if " <paren_expr> <statement>` -- NO space before body
            em(f | cm, 0, "if (" + ct + "){" + s + "}")
            em(f | cm, 0, "while (" + ct + "){" + s + "}")
            em(f | cm, 0, "do {" + s + "} while (" + ct + ");")
            em(f | cm, 0, "if (" + ct + "){" + s + "} else {" + s + "}")
        if not stop:
            for aid in delta:
                if stop: break
                fa, da, sa = dec(store.get(aid))
                for bid, bpay in store.all_payloads():
                    if stop: break
                    fb, db, sb = dec(bpay)
                    if da & db: continue
                    em(fa | (fb & ~da), da | db, sa + sb)
        store.commit_round()
        delta = new


def run_bu_sized(backend, target_len, emit_count, warmup_n, max_len,
                 storedir=None, validate=0, cc="clang", seconds=0,
                 collect=None, collect_cap=3000):
    """Bottom-up with program length as a KNOB: assemble closed programs of
    ~target_len chars by concatenating block-wrapped dictionary fragments and
    discharging the combined free-set.  Still 100% valid by construction."""
    tmp = storedir or tempfile.mkdtemp(prefix="sized_")
    path = (None if backend == "mem"
            else os.path.join(tmp, "c.db") if backend == "sqlite"
            else os.path.join(tmp, "lmdb"))
    store = BACKENDS[backend](path)
    pool = build_expr_pool(800)              # more terminals -> higher grammar coverage
    rng = random.Random(0)

    sampler = RssSampler(); sampler.start()
    t0 = time.perf_counter()
    _build_dictionary(store, pool, warmup_n, max_len, 1000)
    nvis = store.visible_count()
    build_s = time.perf_counter() - t0

    emitted = 0
    lens = [0, 1 << 30, 0]
    div_skel = set()
    deadline = (t0 + seconds) if seconds else None
    programs_out = []          # keep a few for clang validation
    while emitted < emit_count and (not deadline or time.perf_counter() < deadline):
        parts = []; free = 0; L = 0
        while L < target_len:
            f, d, s = dec(store.get(rng.randrange(nvis)))
            part = "{" + s + "}"           # block-wrap: hides inner decls (new scope)
            parts.append(part); free |= f; L += len(part)
        decls = "".join("int " + ALPHABET[b] + "=0;" for b in bits(free))
        prog = "{" + decls + "".join(parts) + "}"
        emitted += 1
        Lp = len(prog)
        lens[0] += Lp
        if Lp < lens[1]: lens[1] = Lp
        if Lp > lens[2]: lens[2] = Lp
        if len(div_skel) < 2_000_000:
            div_skel.add(skeleton(prog))
        if len(programs_out) < max(validate, 3):
            programs_out.append(prog)
        if collect is not None and len(collect) < collect_cap:
            collect.append(prog)
    elapsed = time.perf_counter() - t0
    gen_s = elapsed - build_s
    disk = store.disk_bytes()
    sampler.stop()

    oracle_ok = clang_ok_n = 0
    for p in programs_out[:validate]:
        if well_scoped(p): oracle_ok += 1
        if clang_ok(p, cc): clang_ok_n += 1
    store.close()
    if not storedir and backend != "mem":
        shutil.rmtree(tmp, ignore_errors=True)
    return {
        "mode": "bu_sized", "backend": backend, "target_len": target_len,
        "dict_components": nvis, "emitted_programs": emitted,
        "build_s": round(build_s, 3), "gen_s": round(gen_s, 3),
        "programs_per_sec": round(emitted / gen_s) if gen_s else None,
        "prog_len_mean": round(lens[0] / emitted, 1) if emitted else None,
        "prog_len_min": lens[1] if emitted else None,
        "prog_len_max": lens[2],
        "distinct_skeletons": len(div_skel),
        "peak_rss_mb": round(sampler.peak / 1024**2, 1),
        "disk_mb": round(disk / 1024**2, 1),
        "validated": min(validate, len(programs_out)),
        "oracle_valid": oracle_ok, "clang_valid": clang_ok_n,
        "samples": [p if len(p) < 120 else p[:117] + "..." for p in programs_out[:3]],
    }

# ---------------------------------------------------------------------------
# Lookup-isolated microbenchmark: build a dictionary of N components, then time
# random point lookups get(id) and index scans group(gkey) SEPARATELY from
# build -- so "Nx slower to look up" can be stated precisely, apart from writes.
# ---------------------------------------------------------------------------
def run_bench(backend, n, lookups, storedir=None, seed=0):
    tmp = storedir or tempfile.mkdtemp(prefix="bench_")
    path = (None if backend == "mem"
            else os.path.join(tmp, "c.db") if backend == "sqlite"
            else os.path.join(tmp, "lmdb"))
    store = BACKENDS[backend](path)
    rng = random.Random(seed)
    NG = 64                                   # gkey space = 6-bit context masks
    base = "int a=0;int b=0;{a+b;(a<b);a=b-1;};"   # ~realistic payload text

    t0 = time.perf_counter()
    for i in range(n):
        g = rng.randrange(NG)
        store.add(g, enc(g, 0, base + str(i)))
    store.commit_round()
    build_s = time.perf_counter() - t0

    # point lookups: get(random id)
    ids = [rng.randrange(n) for _ in range(lookups)]
    t1 = time.perf_counter()
    acc = 0
    for i in ids:
        p = store.get(i); acc += len(p)
    point_s = time.perf_counter() - t1

    # index scans: group(random gkey) -- iterate all matches (compose hot path).
    # Each group holds ~n/NG items, so a handful of scans already touches
    # millions of items; keep the group count small.
    gks = [rng.randrange(NG) for _ in range(200)]
    t2 = time.perf_counter()
    scanned = 0
    for g in gks:
        for _id, _p in store.group(g):
            scanned += 1
    scan_s = time.perf_counter() - t2

    disk = store.disk_bytes()
    store.close()
    if not storedir and backend != "mem":
        shutil.rmtree(tmp, ignore_errors=True)
    return {
        "mode": "bench", "backend": backend, "n": n,
        "build_s": round(build_s, 3),
        "point_lookups": lookups,
        "point_s": round(point_s, 4),
        "point_lookups_per_sec": round(lookups / point_s) if point_s else None,
        "us_per_point_lookup": round(point_s / lookups * 1e6, 3) if lookups else None,
        "scan_groups": len(gks), "scanned_items": scanned,
        "scan_s": round(scan_s, 4),
        "scan_items_per_sec": round(scanned / scan_s) if scan_s else None,
        "disk_mb": round(disk / 1024**2, 1),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", required=True, choices=["td", "bu", "bench", "bu_sized"])
    ap.add_argument("--lookups", type=int, default=2_000_000)
    ap.add_argument("--target-len", type=int, default=80)
    ap.add_argument("--emit", type=int, default=1_000_000)
    ap.add_argument("--warmup-n", type=int, default=500_000)
    ap.add_argument("--backend", default="mem", choices=list(BACKENDS))
    ap.add_argument("--n", type=int, default=500_000)
    ap.add_argument("--candidates", type=int, default=200_000)
    ap.add_argument("--depth", type=int, default=5)
    ap.add_argument("--max-len", type=int, default=400)
    ap.add_argument("--round-cap", type=int, default=1000)
    ap.add_argument("--seconds", type=float, default=0)   # BU wall-clock budget
    ap.add_argument("--pool-size", type=int, default=120)
    ap.add_argument("--validate", type=int, default=0)
    ap.add_argument("--cc", default="clang")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--storedir", default=None)
    args = ap.parse_args()
    if args.mode == "td":
        out = run_td(args.candidates, args.depth, args.seed, args.validate, args.cc)
    elif args.mode == "bench":
        out = run_bench(args.backend, args.n, args.lookups, args.storedir, args.seed)
    elif args.mode == "bu_sized":
        out = run_bu_sized(args.backend, args.target_len, args.emit, args.warmup_n,
                           args.max_len, args.storedir, args.validate, args.cc,
                           args.seconds)
    else:
        out = run_bu(args.backend, args.n, args.max_len, args.round_cap,
                     args.pool_size, args.storedir, args.validate, args.cc,
                     args.seconds)
    print(json.dumps(out))

if __name__ == "__main__":
    main()
