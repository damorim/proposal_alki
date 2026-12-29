#!/usr/bin/env python3
"""
Functional-DAG bottom-up fuzzer (Randoop-style), with the extension/feedback model
and the sequence graph stored in lmdb (the "graph in a NoSQL store" from plan.md).

  * component pool: hash-consed DAG nodes, in RAM (bounded vocabulary).
  * sequence pool: grown by EXTENSION -- pick an existing sequence, append one
    block-statement; the new sequence is ONE lmdb node (parent_id, element_id,
    declared_mask, textlen).  No copy, O(1), prefix shared.
  * a program is materialized on demand by walking the parent chain.

Every sequence is a well-scoped block body by construction (declared-before-use,
each var declared once), so wrapping it in a block is a valid program.

Measures, as the pool scales: process RSS, on-disk DAG size, the flattened-
equivalent size (what storing each sequence's full string would cost), throughput,
and clang validity of a materialized sample.
"""
import os as _os, sys as _sys  # bootstrap: make Alki's src/ importable when run from anywhere
_d = _os.path.dirname(_os.path.abspath(__file__))
while _d != _os.path.dirname(_d) and not _os.path.isfile(_os.path.join(_d, 'src', 'grammar_bottomup.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'src'))
import os, random, struct, sys, tempfile, shutil, threading, time, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import grammar_bottomup as gb
import measure_dag as md
from scriptsizec import clang_ok

REC = struct.Struct(">ii")          # the actual graph edge: (parent_id, element_id)

class RssSampler(threading.Thread):
    def __init__(self, interval=0.1):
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

class SeqStore:
    """lmdb-backed sequence DAG: seq_id -> (parent, element, declared, textlen)."""
    def __init__(self, path, chunk=100_000):
        import lmdb
        os.makedirs(path, exist_ok=True)
        self.path = path
        self.env = lmdb.open(path, map_size=64 * 1024**3, subdir=True,
                             writemap=False, metasync=False, sync=False)
        self._id = 0; self._buf = {}; self.chunk = chunk      # id -> packed (read-through)
    def add(self, parent, element):
        i = self._id; self._id += 1
        self._buf[i] = REC.pack(parent, element)
        if len(self._buf) >= self.chunk:
            self._flush()
        return i
    def _flush(self):
        if self._buf:
            with self.env.begin(write=True) as txn:
                for i, v in self._buf.items():
                    txn.put(struct.pack(">q", i), v)
            self._buf.clear()
    def get(self, i):
        v = self._buf.get(i)
        if v is None:
            with self.env.begin() as txn:
                v = txn.get(struct.pack(">q", i))
        return REC.unpack(v)
    def count(self):
        return self._id
    def disk_bytes(self):
        self._flush(); self.env.sync(True)
        p = os.path.join(self.path, "data.mdb")
        st = os.stat(p); return st.st_blocks * 512
    def close(self):
        self.env.close()

class FlatSeqStore:
    """Position-indexed flat store: node i lives at offset i -- key is implicit,
    no B-tree. Each node is (parent:int32, element:int32) = 8 bytes, memory-mapped
    so RSS = touched pages (OS-evictable). This is all a functional-DAG edge needs."""
    def __init__(self, path, capacity):
        import numpy as np
        self.path = path
        self.arr = np.memmap(path, dtype=np.int32, mode="w+", shape=(capacity, 2))
        self._id = 0
    def add(self, parent, element):
        i = self._id
        self.arr[i, 0] = parent; self.arr[i, 1] = element
        self._id += 1
        return i
    def get(self, i):
        r = self.arr[i]
        return int(r[0]), int(r[1])
    def count(self):
        return self._id
    def disk_bytes(self):
        self.arr.flush()
        st = os.stat(self.path)
        return st.st_blocks * 512           # actually-allocated blocks (sparse-aware)
    def close(self):
        self.arr.flush(); del self.arr

def build_pool():
    dag = md.DAG()
    comp = md.seed_and_saturate(dag, rounds=30, per_alt=1200, maxlen=90)
    return dag, comp

def run(n_target, storedir=None, store_kind="lmdb",
        checkpoints=(1_000_000, 3_000_000, 10_000_000)):
    dag, comp = build_pool()
    stmts = comp["statement"]
    id_node = {dag.string(nd): nd for nd in comp["id"]}
    ai_bs_stmt = next(ai for ai, a in enumerate(md.RULES["block_statement"])
                      if gb.nt_symbols(a) == ["statement"])
    ai_bs_decl = next(ai for ai, a in enumerate(md.RULES["block_statement"])
                      if gb.nt_symbols(a) == ["declaration"])
    ai_decl_novar = next(ai for ai, a in enumerate(md.RULES["declaration"])
                         if len(gb.nt_symbols(a)) == 1)
    stmt_len = {nd: len(dag.string(nd)) for nd in stmts}
    decl_str = {b: "int %s;" % chr(ord('a') + b) for b in range(26)}
    decl_bs = {}
    for b in range(26):
        dn = dag.mk("declaration", ai_decl_novar, (id_node[chr(ord('a') + b)],))
        decl_bs[b] = dag.mk("block_statement", ai_bs_decl, (dn,))

    import array
    tmp = storedir or tempfile.mkdtemp(prefix="dag_")
    if store_kind == "flat":
        store = FlatSeqStore(os.path.join(tmp, "seqdag.flat"), n_target + 8)
    else:
        store = SeqStore(os.path.join(tmp, "seqdag"))
    rng = random.Random(1)
    flat_total = 0                      # bytes if every sequence were stored flattened
    declared = array.array("I")         # generation scratch (bounded RAM), per seq node
    textlen = array.array("I")
    stmt_bs = {nd: dag.mk("block_statement", ai_bs_stmt, (nd,)) for nd in stmts}

    def add(parent, element, dcl, tl):
        i = store.add(parent, element)
        declared.append(dcl); textlen.append(tl)
        return i

    add(-1, -1, 0, 0)                   # seed: empty block body (seq 0)
    fired = sorted(set(checkpoints) | {n_target})

    sampler = RssSampler(); sampler.start()
    t0 = time.perf_counter()
    results = []
    while store.count() < n_target:
        sid = rng.randrange(store.count())              # pick EXISTING sequence (feedback)
        snode = rng.choice(stmts)
        f, _ = dag.fd[snode]
        cur, dcl, tl = sid, declared[sid], textlen[sid]
        for b in gb._bits(f & ~dcl):                    # declare missing vars first
            dcl |= 1 << b; tl += len(decl_str[b])
            cur = add(cur, decl_bs[b], dcl, tl); flat_total += tl
        tl += stmt_len[snode]
        cur = add(cur, stmt_bs[snode], dcl, tl); flat_total += tl
        n = store.count()
        while fired and n >= fired[0]:
            disk = store.disk_bytes(); secs = time.perf_counter() - t0
            scratch = (declared.buffer_info()[1] + textlen.buffer_info()[1]) * 4
            results.append({"n": n, "rss_mb": round(sampler.peak/1e6, 1),
                            "dag_disk_mb": round(disk/1e6, 1),
                            "ram_scratch_mb": round(scratch/1e6, 1),
                            "flattened_mb": round(flat_total/1e6, 1),
                            "ratio_vs_disk": round(flat_total/max(disk, 1), 1),
                            "seqs_per_sec": round(n/secs)})
            print(results[-1]); fired.pop(0)
    sampler.stop()

    def materialize(sid):
        elems = []
        while sid > 0:
            parent, element = store.get(sid)
            if element >= 0:
                elems.append(dag.string(element))
            sid = parent
        return "{" + "".join(reversed(elems)) + "}"
    ids = [rng.randrange(1, store.count()) for _ in range(40)]
    progs = [materialize(i) for i in ids]
    cok = sum(clang_ok(p) for p in progs)
    print(f"validity of materialized sample: clang {cok}/40 | "
          f"example: {progs[0][:90]}")
    store.close()
    if not storedir:
        shutil.rmtree(tmp, ignore_errors=True)
    return results, cok

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=10_000_000)
    ap.add_argument("--store", choices=["lmdb", "flat"], default="flat")
    args = ap.parse_args()
    print(f"store = {args.store}")
    run(args.n, store_kind=args.store)
