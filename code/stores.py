#!/usr/bin/env python3
"""
Generalized pluggable component store for the Phase-1 grammar experiments.

Each component has a variable-length payload (sub-derivation text + small
header), so the in-RAM vs. on-disk memory difference is real.

Two requirements that must hold for ALL backends so the comparison is fair:
  * Visibility watermark (semi-naive staging): queries only ever return
    components committed at a round boundary, never this round's own new
    writes. `commit_round()` advances the watermark.
  * Bounded write buffer: physical writes are flushed to disk in CHUNK-sized
    batches as they accrue -- a round that makes millions of components must
    NOT buffer them all in RAM, or a disk backend saves no memory.

Interface:
    add(gkey:int, payload:bytes) -> id        # append; ids 0,1,2,...
    commit_round()  (alias flush())           # advance visibility watermark
    group(gkey:int)   -> iterator[(id,payload)]   # visible items only
    all_payloads()    -> iterator[(id,payload)]   # visible items only, streamed
    get(id)           -> payload
    count() / visible_count() / disk_bytes() / close()
"""
import os, struct, array

CHUNK = 100_000          # physical flush granularity (bounds write-buffer RAM)


class MemStore:
    kind = "mem"
    def __init__(self, path=None):
        self.payloads = []                 # id -> payload bytes (the RAM dict)
        self.by_g = {}                     # gkey -> array('q') of ids (<visible)
        self._pending = []                 # (id,gkey) not yet indexed
        self.visible = 0
    def add(self, gkey, payload):
        i = len(self.payloads)
        self.payloads.append(payload)
        self._pending.append((i, gkey))
        return i
    def commit_round(self):
        for (i, gkey) in self._pending:
            self.by_g.setdefault(gkey, array.array("q")).append(i)
        self._pending.clear()
        self.visible = len(self.payloads)
    flush = commit_round
    def group(self, gkey):
        for i in self.by_g.get(gkey, ()):
            yield i, self.payloads[i]
    def all_payloads(self):
        for i in range(self.visible):
            yield i, self.payloads[i]
    def get(self, i):
        return self.payloads[i]
    def count(self):
        return len(self.payloads)
    def visible_count(self):
        return self.visible
    def disk_bytes(self):
        return 0
    def close(self):
        pass


class SqliteStore:
    kind = "sqlite"
    def __init__(self, path):
        import sqlite3
        self.path = path
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=OFF")
        self.db.execute("PRAGMA synchronous=OFF")
        self.db.execute("PRAGMA cache_size=-65536")     # 64 MB page-cache cap
        self.db.execute("PRAGMA temp_store=FILE")
        self.db.execute(
            "CREATE TABLE c(id INTEGER PRIMARY KEY, gkey INT, payload BLOB)")
        self._id = 0
        self._buf = []
        self._indexed = False
        self.visible = 0
    def add(self, gkey, payload):
        i = self._id; self._id += 1
        self._buf.append((i, gkey, payload))
        if len(self._buf) >= CHUNK:
            self._write()
        return i
    def _write(self):
        if self._buf:
            self.db.executemany("INSERT INTO c VALUES(?,?,?)", self._buf)
            self.db.commit()
            self._buf.clear()
    def commit_round(self):
        self._write()
        if not self._indexed:
            self.db.execute("CREATE INDEX ix_g ON c(gkey)")
            self.db.commit()
            self._indexed = True
        self.visible = self._id
    flush = commit_round
    def group(self, gkey):
        cur = self.db.execute(
            "SELECT id,payload FROM c WHERE gkey=? AND id<? ORDER BY id",
            (gkey, self.visible))
        for row in cur:
            yield row[0], row[1]
    def all_payloads(self):
        cur = self.db.execute(
            "SELECT id,payload FROM c WHERE id<? ORDER BY id", (self.visible,))
        for row in cur:
            yield row[0], row[1]
    def get(self, i):
        r = self.db.execute("SELECT payload FROM c WHERE id=?", (i,)).fetchone()
        return r[0] if r else None
    def count(self):
        return self._id
    def visible_count(self):
        return self.visible
    def disk_bytes(self):
        n = 0
        for ext in ("", "-wal", "-shm"):
            p = self.path + ext
            if os.path.exists(p):
                n += os.path.getsize(p)
        return n
    def close(self):
        self.db.close()


class LmdbStore:
    kind = "lmdb"
    def __init__(self, path):
        import lmdb
        self.path = path
        os.makedirs(path, exist_ok=True)
        self.env = lmdb.open(path, map_size=64 * 1024**3, subdir=True,
                             max_dbs=4, writemap=False,
                             metasync=False, sync=False)
        self.d_rec = self.env.open_db(b"rec")
        self.d_idx = self.env.open_db(b"idx", dupsort=True)
        self._id = 0
        self._buf = []
        self.visible = 0
    def add(self, gkey, payload):
        i = self._id; self._id += 1
        self._buf.append((i, gkey, payload))
        if len(self._buf) >= CHUNK:
            self._write()
        return i
    def _write(self):
        if not self._buf:
            return
        with self.env.begin(write=True) as txn:
            for (i, gkey, payload) in self._buf:
                ik = struct.pack(">q", i)
                txn.put(ik, payload, db=self.d_rec)
                txn.put(struct.pack(">q", gkey), ik, db=self.d_idx)
        self._buf.clear()
    def commit_round(self):
        self._write()
        self.visible = self._id
    flush = commit_round
    def group(self, gkey):
        lim = self.visible
        with self.env.begin() as txn:
            cur = txn.cursor(self.d_idx)
            if cur.set_key(struct.pack(">q", gkey)):
                for v in cur.iternext_dup():
                    i = struct.unpack(">q", v)[0]
                    if i < lim:
                        yield i, txn.get(v, db=self.d_rec)
    def all_payloads(self):
        lim = self.visible
        with self.env.begin() as txn:
            cur = txn.cursor(self.d_rec)
            for k, v in cur:
                if struct.unpack(">q", k)[0] >= lim:
                    break
                yield struct.unpack(">q", k)[0], v
    def get(self, i):
        with self.env.begin() as txn:
            return txn.get(struct.pack(">q", i), db=self.d_rec)
    def count(self):
        return self._id
    def visible_count(self):
        return self.visible
    def disk_bytes(self):
        p = os.path.join(self.path, "data.mdb")
        try:
            self.env.sync(True)
            st = os.stat(p)
            return st.st_blocks * 512
        except OSError:
            return 0
    def close(self):
        self.env.close()


BACKENDS = {"mem": MemStore, "sqlite": SqliteStore, "lmdb": LmdbStore}
