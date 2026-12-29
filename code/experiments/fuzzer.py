#!/usr/bin/env python3
"""
Bottom-up program-generation pilot (simply-typed lambda calculus).

Validates the idea: back the "component dictionary" of a bottom-up fuzzer
(terms indexed by type -- the structure that explodes in memory, as in
Randoop / Breccia / Llull) with an efficient embedded store (SQLite, LMDB)
instead of in-RAM maps, and measure the memory / throughput / disk tradeoff.

All backends generate the SAME deterministic term set, so any difference is
purely the storage mechanism.

Language (Fig. 1 of the Llull ICST paper):
    types   tau ::= o_i (base)            |  tau1 -> tau2 (arrow)
    terms   e   ::= x (var) | \\x:tau.e (abs) | e1 e2 (app)
Rules: VAR (base case / seeds), ABS (inductive), APP (inductive).

The hot path is APP: to apply, you must look up every function term and every
term of its domain type -- i.e. repeated "get all terms of type T" queries
against the growing dictionary. That is exactly what we put behind a store.

Usage:
    python3 fuzzer.py --backend {mem,sqlite,lmdb} --n 500000 [--depth 3] [...]
Prints one JSON line with the measured metrics.
"""
import argparse, array, json, os, struct, sys, threading, time, tempfile, shutil

# ----------------------------------------------------------------------------
# Type universe (interned, small -- kept in RAM for ALL backends; it is the
# TERM dictionary that explodes, not the set of types).
# ----------------------------------------------------------------------------
class Types:
    def __init__(self, n_bases):
        self.n_bases = n_bases
        # base type ids are 0 .. n_bases-1
        self.arrow_key2id = {}          # (a,b) -> id
        self.id2arrow = {}              # id -> (a,b)
        self.depth = {}                 # id -> nesting depth
        for b in range(n_bases):
            self.depth[b] = 0
        self._next = n_bases

    def is_arrow(self, tid):
        return tid >= self.n_bases

    def arrow(self, a, b):
        k = (a, b)
        tid = self.arrow_key2id.get(k)
        if tid is None:
            tid = self._next
            self._next += 1
            self.arrow_key2id[k] = tid
            self.id2arrow[tid] = k
            self.depth[tid] = 1 + max(self.depth[a], self.depth[b])
        return tid

    def dom(self, tid):
        return self.id2arrow[tid][0]

    def cod(self, tid):
        return self.id2arrow[tid][1]

    def show(self, tid):
        if not self.is_arrow(tid):
            return "b%d" % tid
        a, b = self.id2arrow[tid]
        la = self.show(a); lb = self.show(b)
        if self.is_arrow(a):
            la = "(%s)" % la
        return "%s->%s" % (la, lb)

# ----------------------------------------------------------------------------
# Term record packing.  Fixed 25-byte record per term:
#   kind:1  type:q  dom:q  cod:q   (dom/cod = -1 if not an arrow type)
# Children (c1,c2) packed too for reconstruction of sample terms:
#   c1:q c2:q  -> full record 41 bytes.
# kinds: 0=VAR, 1=ABS, 2=APP
# ----------------------------------------------------------------------------
REC = struct.Struct("<Bqqqqq")   # kind,type,dom,cod,c1,c2  -> 41 bytes
def pack(kind, ty, dom, cod, c1, c2):
    return REC.pack(kind, ty, dom, cod, c1, c2)

# ----------------------------------------------------------------------------
# Store backends.  Interface:
#   add(kind,ty,dom,cod,c1,c2) -> id          (append; ids are 0,1,2,...)
#   flush()                                    (commit staged writes)
#   ids_by_type(ty)      -> iterator of ids    (args of a given type, for APP)
#   funcs_by_dom(dom)    -> iterator of (fid,cod)  (functions, for APP)
#   count()              -> int
#   disk_bytes()         -> int                (on-disk footprint)
#   get(id)              -> (kind,ty,dom,cod,c1,c2)   (sampling only)
# Writes are staged and flushed once per generation round (batched IO).
# ----------------------------------------------------------------------------

class MemStore:
    """In-RAM maps: the baseline a classic bottom-up fuzzer uses."""
    kind = "mem"
    def __init__(self, path):
        self.recs = []                       # id -> packed bytes
        self.by_type = {}                    # ty  -> array('q') of ids
        self.by_fdom = {}                    # dom -> array('q') of ids (funcs)
        self.fcod = {}                       # fid -> cod
        self._pending = []                   # ids awaiting indexing (staging)
    def add(self, kind, ty, dom, cod, c1, c2):
        i = len(self.recs)
        self.recs.append(pack(kind, ty, dom, cod, c1, c2))
        self._pending.append((i, ty, dom, cod))   # indexed only at flush()
        return i
    def flush(self):
        for (i, ty, dom, cod) in self._pending:
            self.by_type.setdefault(ty, array.array("q")).append(i)
            if dom >= 0:                     # it is a function term
                self.by_fdom.setdefault(dom, array.array("q")).append(i)
                self.fcod[i] = cod
        self._pending.clear()
    def ids_by_type(self, ty):
        return self.by_type.get(ty, ())
    def funcs_by_dom(self, dom):
        for fid in self.by_fdom.get(dom, ()):
            yield fid, self.fcod[fid]
    def count(self): return len(self.recs)
    def disk_bytes(self): return 0
    def get(self, i): return REC.unpack(self.recs[i])
    def close(self): pass


class SqliteStore:
    """Disk-backed relational store with type indexes; bounded page cache."""
    kind = "sqlite"
    def __init__(self, path):
        import sqlite3
        self.path = path
        self.db = sqlite3.connect(path)
        c = self.db
        c.execute("PRAGMA journal_mode=OFF")
        c.execute("PRAGMA synchronous=OFF")
        c.execute("PRAGMA cache_size=-65536")     # cap page cache at 64 MB
        c.execute("PRAGMA temp_store=FILE")
        c.execute("""CREATE TABLE terms(
                        id INTEGER PRIMARY KEY, kind INT, ty INT, dom INT,
                        cod INT, c1 INT, c2 INT, isfunc INT)""")
        self._id = 0
        self._buf = []
        self._indexed = False
    def add(self, kind, ty, dom, cod, c1, c2):
        i = self._id; self._id += 1
        self._buf.append((i, kind, ty, dom, cod, c1, c2, 1 if dom >= 0 else 0))
        return i
    def flush(self):
        if self._buf:
            self.db.executemany(
                "INSERT INTO terms VALUES(?,?,?,?,?,?,?,?)", self._buf)
            self.db.commit()
            self._buf.clear()
        if not self._indexed:                 # build indexes once, after seeds
            self.db.execute("CREATE INDEX ix_ty  ON terms(ty)")
            self.db.execute("CREATE INDEX ix_dom ON terms(dom) WHERE isfunc=1")
            self.db.commit()
            self._indexed = True
    def ids_by_type(self, ty):
        cur = self.db.execute("SELECT id FROM terms WHERE ty=? ORDER BY id", (ty,))
        for (i,) in cur: yield i
    def funcs_by_dom(self, dom):
        cur = self.db.execute(
            "SELECT id,cod FROM terms WHERE dom=? AND isfunc=1 ORDER BY id", (dom,))
        for row in cur: yield row
    def count(self): return self._id
    def disk_bytes(self):
        n = 0
        for ext in ("", "-wal", "-shm"):
            p = self.path + ext
            if os.path.exists(p): n += os.path.getsize(p)
        return n
    def get(self, i):
        r = self.db.execute(
            "SELECT kind,ty,dom,cod,c1,c2 FROM terms WHERE id=?", (i,)).fetchone()
        return r
    def close(self): self.db.close()


class LmdbStore:
    """Ultra-efficient embedded memory-mapped KV store (the 'NoSQL' option)."""
    kind = "lmdb"
    def __init__(self, path):
        import lmdb
        self.path = path
        self.env = lmdb.open(path, map_size=32 * 1024**3, subdir=True,
                             max_dbs=4, writemap=False,
                             metasync=False, sync=False)
        self.d_rec = self.env.open_db(b"rec")                 # id -> record
        self.d_ty = self.env.open_db(b"ty", dupsort=True)     # ty  -> id
        self.d_fd = self.env.open_db(b"fd", dupsort=True)     # dom -> id|cod
        self._id = 0
        self._buf = []
    def add(self, kind, ty, dom, cod, c1, c2):
        i = self._id; self._id += 1
        self._buf.append((i, kind, ty, dom, cod, c1, c2))
        return i
    def flush(self):
        if not self._buf: return
        with self.env.begin(write=True) as txn:
            for (i, kind, ty, dom, cod, c1, c2) in self._buf:
                ik = struct.pack(">q", i)
                txn.put(ik, pack(kind, ty, dom, cod, c1, c2), db=self.d_rec)
                txn.put(struct.pack(">q", ty), ik, db=self.d_ty)
                if dom >= 0:
                    txn.put(struct.pack(">q", dom),
                            ik + struct.pack(">q", cod), db=self.d_fd)
        self._buf.clear()
    def ids_by_type(self, ty):
        with self.env.begin() as txn:
            cur = txn.cursor(self.d_ty)
            if cur.set_key(struct.pack(">q", ty)):
                for v in cur.iternext_dup():
                    yield struct.unpack(">q", v)[0]
    def funcs_by_dom(self, dom):
        with self.env.begin() as txn:
            cur = txn.cursor(self.d_fd)
            if cur.set_key(struct.pack(">q", dom)):
                for v in cur.iternext_dup():
                    fid = struct.unpack(">q", v[:8])[0]
                    cod = struct.unpack(">q", v[8:])[0]
                    yield fid, cod
    def count(self): return self._id
    def disk_bytes(self):
        p = os.path.join(self.path, "data.mdb")
        # stat st_blocks reflects actually-allocated pages, not sparse map_size
        try:
            self.env.sync(True)              # flush async writes before measuring
            st = os.stat(p); return st.st_blocks * 512
        except OSError:
            return 0
    def get(self, i):
        with self.env.begin() as txn:
            v = txn.get(struct.pack(">q", i), db=self.d_rec)
            return REC.unpack(v)
    def close(self): self.env.close()


BACKENDS = {"mem": MemStore, "sqlite": SqliteStore, "lmdb": LmdbStore}

# ----------------------------------------------------------------------------
# Peak-RSS sampler (background thread).
# ----------------------------------------------------------------------------
class RssSampler(threading.Thread):
    def __init__(self, interval=0.05):
        super().__init__(daemon=True)
        import psutil
        self.proc = psutil.Process()
        self.interval = interval
        self.peak = 0
        self._halt = threading.Event()
    def run(self):
        while not self._halt.is_set():
            try:
                rss = self.proc.memory_info().rss
                if rss > self.peak: self.peak = rss
            except Exception:
                pass
            self._halt.wait(self.interval)
    def stop(self):
        self._halt.set(); self.join()

# ----------------------------------------------------------------------------
# Bottom-up eager semi-naive generation.
# ----------------------------------------------------------------------------
def generate(store, T, n_budget, seeds_per_base, max_depth, round_cap):
    """Fill `store` with up to n_budget well-typed STLC terms."""
    # delta ids from previous round (compact: just the ids; type info re-fetched
    # from the store, uniformly for every backend -> fair comparison).
    delta = array.array("q")

    # --- seed: VAR terms (base case of the type system) ---
    for b in range(T.n_bases):
        for _ in range(seeds_per_base):
            i = store.add(0, b, -1, -1, -1, -1)   # VAR of base type b
            delta.append(i)
    store.flush()

    rounds = 0
    stop = False
    while delta and not store_full(store, n_budget) and rounds < round_cap:
        rounds += 1
        new = array.array("q")

        def emit(kind, ty, dom, cod, c1, c2):
            nonlocal stop
            i = store.add(kind, ty, dom, cod, c1, c2)
            new.append(i)
            if store.count() >= n_budget:
                stop = True
            return not stop

        # type pool for ABS domain choices: all current types of depth < max
        type_pool = [b for b in range(T.n_bases)]
        type_pool += [tid for tid in T.id2arrow if T.depth[tid] < max_depth]

        # ---- APP step 1: new functions x ALL args of their domain ----
        for fid in delta:
            if stop: break
            kind, ty, dom, cod, _, _ = store.get(fid)
            if dom < 0:                       # not a function
                continue
            for aid in list(store.ids_by_type(dom)):
                if not emit(2, cod,
                            T.dom(cod) if T.is_arrow(cod) else -1,
                            T.cod(cod) if T.is_arrow(cod) else -1,
                            fid, aid):
                    break

        # ---- APP step 2: OLD functions x new args (delta) ----
        #      (delta-func x delta-arg already covered by step 1)
        if not stop:
            delta_set = set(delta)
            for aid in delta:
                if stop: break
                _, ty, _, _, _, _ = store.get(aid)
                for fid, cod in list(store.funcs_by_dom(ty)):
                    if fid in delta_set:      # already handled in step 1
                        continue
                    if not emit(2, cod,
                                T.dom(cod) if T.is_arrow(cod) else -1,
                                T.cod(cod) if T.is_arrow(cod) else -1,
                                fid, aid):
                        break

        # ---- ABS: bind a fresh var of some domain type over a delta body ----
        if not stop:
            for eid in delta:
                if stop: break
                _, bty, _, _, _, _ = store.get(eid)
                for d in type_pool:
                    aty = T.arrow(d, bty)
                    if T.depth[aty] > max_depth:
                        continue
                    if not emit(1, aty, d, bty, eid, -1):
                        break

        store.flush()
        delta = new
    return rounds


def store_full(store, n):
    return store.count() >= n

# ----------------------------------------------------------------------------
# Reconstruct a term to a string (sampling / sanity check that terms are real).
# ----------------------------------------------------------------------------
def term_str(store, T, i, depth=0):
    kind, ty, dom, cod, c1, c2 = store.get(i)
    if depth > 12:
        return "..."
    if kind == 0:
        return "x%d_%d" % (ty, i % 97)
    if kind == 1:
        return "(\\v:%s. %s)" % (T.show(dom), term_str(store, T, c1, depth+1))
    return "(%s %s)" % (term_str(store, T, c1, depth+1),
                        term_str(store, T, c2, depth+1))

# ----------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", required=True, choices=list(BACKENDS))
    ap.add_argument("--n", type=int, default=500_000)
    ap.add_argument("--bases", type=int, default=2)
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--depth", type=int, default=3)
    ap.add_argument("--round-cap", type=int, default=1000)
    ap.add_argument("--storedir", default=None)
    ap.add_argument("--samples", type=int, default=0)
    args = ap.parse_args()

    tmp = args.storedir or tempfile.mkdtemp(prefix="pilot_")
    if args.backend == "mem":
        path = None
    elif args.backend == "sqlite":
        path = os.path.join(tmp, "terms.db")
    else:
        path = os.path.join(tmp, "lmdb")
        os.makedirs(path, exist_ok=True)

    T = Types(args.bases)
    store = BACKENDS[args.backend](path)

    sampler = RssSampler()
    sampler.start()
    t0 = time.perf_counter()
    rounds = generate(store, T, args.n, args.seeds, args.depth, args.round_cap)
    store.flush()
    elapsed = time.perf_counter() - t0
    sampler.stop()

    n = store.count()
    disk = store.disk_bytes()

    samples = []
    for k in range(args.samples):
        idx = (n - 1) - k * max(1, n // max(1, args.samples))
        if 0 <= idx < n:
            samples.append(term_str(store, T, idx))

    store.close()
    if not args.storedir and args.backend != "mem":
        shutil.rmtree(tmp, ignore_errors=True)

    out = {
        "backend": args.backend,
        "n_terms": n,
        "n_types": T._next,
        "rounds": rounds,
        "seconds": round(elapsed, 3),
        "terms_per_sec": round(n / elapsed) if elapsed > 0 else None,
        "peak_rss_mb": round(sampler.peak / 1024**2, 1),
        "disk_mb": round(disk / 1024**2, 1),
        "samples": samples,
    }
    print(json.dumps(out))

if __name__ == "__main__":
    main()
