#!/usr/bin/env python3
"""
Does the functional/immutable DAG (sharing, no copying -- Randoop's representation)
make a MEASURABLE difference vs. the flattened-string representation the current
grammar-driven generator uses?

We build the bottom-up pool AND the emitted programs natively as hashconsed DAG
nodes: a node is (production, child-node-ids); literals live once in the grammar,
not per node; identical sub-derivations are shared (hash-consed), and "extend"
= allocate one node that points at existing nodes (no copy).  We then compare:
  * flattened strings: sum of len(materialized string)  (status quo)
  * functional DAG   : #distinct nodes x node_size (2B production + 4B per child)
across program sizes.  No parsing -- we generate the DAG directly.
"""
import os as _os, sys as _sys  # bootstrap: make Alki's src/ importable when run from anywhere
_d = _os.path.dirname(_os.path.abspath(__file__))
while _d != _os.path.dirname(_d) and not _os.path.isfile(_os.path.join(_d, 'src', 'grammar_bottomup.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'src'))
import os, random, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import grammar_bottomup as gb

BIT = gb.BIT
G = gb.load_grammar(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "scriptsizec.grammar.json"))
RULES = G["rules"]

def attr_fd(nt, alt, ch):
    free = decls = 0
    for f, d in ch:
        free |= f; decls |= d
    if nt == "declaration":
        idf = ch[0][0]
        if len(ch) == 2:
            decls, free = idf, ch[1][0] & ~idf
        else:
            decls, free = idf, 0
    elif nt == "statements" and len(ch) == 2:
        if ch[0][1] & ch[1][1]:
            return None
        free = ch[0][0] | (ch[1][0] & ~ch[0][1]); decls = ch[0][1] | ch[1][1]
    elif nt == "block":
        free, decls = ch[0][0], 0
    return (free, decls)

class DAG:
    """Hash-consed functional DAG. node = (nt, alt_index, child_id_tuple)."""
    def __init__(self):
        self.key = []            # id -> (nt, ai, children)
        self.fd = []             # id -> (free, decls)
        self.hc = {}             # (nt,ai,children) -> id
        self._str = {}           # id -> materialized string (lazy, memoized)

    def mk(self, nt, ai, children):
        ch = tuple(children)
        k = (nt, ai, ch)
        i = self.hc.get(k)
        if i is not None:
            return i
        fd = attr_fd(nt, ai_alt(nt, ai), [self.fd[c] for c in ch])
        if fd is None:
            return None
        i = len(self.key); self.hc[k] = i
        self.key.append(k); self.fd.append(fd)
        return i

    def string(self, i):
        s = self._str.get(i)
        if s is not None:
            return s
        nt, ai, ch = self.key[i]
        out, ci = [], 0
        for sym in RULES[nt][ai]:
            if "lit" in sym:
                out.append(sym["lit"])
            else:
                out.append(self.string(ch[ci])); ci += 1
        s = "".join(out); self._str[i] = s
        return s

    def dag_bytes(self):               # 2B production tag + 4B per child ref
        return sum(2 + 4 * len(k[2]) for k in self.key)

def ai_alt(nt, ai):
    return RULES[nt][ai]

def seed_and_saturate(dag, rounds=30, per_alt=1200, maxlen=90):
    """Same bottom-up saturation, but hash-consed DAG nodes (structural sharing)."""
    comp = {nt: [] for nt in G["order"]}        # nt -> list of node ids
    altcount = {}
    seen = {nt: set() for nt in G["order"]}
    delta = {nt: [] for nt in G["order"]}

    def add(nt, ai, nid):
        if nid is None or nid in seen[nt]:
            return False
        if len(dag.string(nid)) > maxlen or altcount.get((nt, ai), 0) >= per_alt:
            return False
        seen[nt].add(nid); comp[nt].append(nid)
        altcount[(nt, ai)] = altcount.get((nt, ai), 0) + 1
        return True

    for nt in G["order"]:
        for ai, alt in enumerate(RULES[nt]):
            if gb.nt_symbols(alt):
                continue
            # literal-only: a node with no children; fix <id> free bit via attr hack
            nid = dag.mk(nt, ai, ())
            if nt == "id" and nid is not None:
                dag.fd[nid] = (BIT.get(dag.string(nid), 0), 0)
            if add(nt, ai, nid):
                delta[nt].append(nid)

    for _ in range(rounds):
        newdelta = {nt: [] for nt in G["order"]}
        total_new = 0
        for nt in G["order"]:
            for ai, alt in enumerate(RULES[nt]):
                syms = gb.nt_symbols(alt)
                if not syms or altcount.get((nt, ai), 0) >= per_alt:
                    continue
                if any(not comp[s] for s in syms):
                    continue
                done = False
                for i in range(len(syms)):
                    if done or not delta[syms[i]]:
                        continue
                    pools = [delta[s] if j == i else comp[s] for j, s in enumerate(syms)]
                    total = 1
                    for p in pools:
                        total *= len(p)
                    rng = random.Random(hash((nt, ai, i)) & 0xffff)
                    combos = _combos(pools, per_alt * 3, rng)
                    for combo in combos:
                        nid = dag.mk(nt, ai, combo)
                        if add(nt, ai, nid):
                            newdelta[nt].append(nid); total_new += 1
                        if altcount.get((nt, ai), 0) >= per_alt:
                            done = True; break
        delta = newdelta
        if not total_new:
            break
    return comp

def _combos(pools, cap, rng):
    import itertools
    total = 1
    for p in pools:
        total *= len(p)
    if total <= cap:
        yield from itertools.product(*pools)
    else:
        for _ in range(cap):
            yield tuple(rng.choice(p) for p in pools)

# ---- emit programs as DAG nodes (sharing across programs) -------------------
def nt_index(nt, pattern_len, has_lit):
    """find the alt index of nt matching #nonterminals (small grammars -> ok)."""
    for ai, alt in enumerate(RULES[nt]):
        if len(gb.nt_symbols(alt)) == pattern_len:
            return ai
    return 0

def emit_programs_dag(dag, comp, n, target_len, seed):
    rng = random.Random(seed)
    # alt indices we need (scriptsize-C specific, from the normalized grammar)
    ai_block = next(ai for ai, a in enumerate(RULES["block"]))                     # "{" <statements> "}"
    ai_stmts_seq = next(ai for ai, a in enumerate(RULES["statements"]) if len(gb.nt_symbols(a)) == 2)
    ai_stmts_eps = next(ai for ai, a in enumerate(RULES["statements"]) if not gb.nt_symbols(a))
    ai_bs_stmt = next(ai for ai, a in enumerate(RULES["block_statement"])
                      if gb.nt_symbols(a) == ["statement"])
    ai_bs_decl = next(ai for ai, a in enumerate(RULES["block_statement"])
                      if gb.nt_symbols(a) == ["declaration"])
    ai_decl_novar = next(ai for ai, a in enumerate(RULES["declaration"]) if len(gb.nt_symbols(a)) == 1)
    ai_stmt_block = next(ai for ai, a in enumerate(RULES["statement"]) if gb.nt_symbols(a) == ["block"])
    ai_start = 0
    # id nodes by letter
    id_node = {}
    for nid in comp["id"]:
        id_node[dag.string(nid)] = nid

    roots = []
    stmts = comp["statement"]
    for _ in range(n):
        # choose statements until target length; collect block_statements (interleave decls)
        bss = []                       # list of block_statement node ids (in order)
        declared = 0; L = 0
        while L < target_len:
            snode = rng.choice(stmts)
            f, d = dag.fd[snode]
            for b in gb._bits(f & ~declared):          # declare missing vars first
                letter = chr(ord('a') + b)
                dnode = dag.mk("declaration", ai_decl_novar, (id_node[letter],))
                bss.append(dag.mk("block_statement", ai_bs_decl, (dnode,)))
                declared |= 1 << b
                L += len("int %s;" % letter)
            bss.append(dag.mk("block_statement", ai_bs_stmt, (snode,)))
            L += len(dag.string(snode))
        # fold into a <statements> right-nested chain, then <block>,<statement>,<start>
        stmts_node = dag.mk("statements", ai_stmts_eps, ())
        for bs in reversed(bss):
            stmts_node = dag.mk("statements", ai_stmts_seq, (bs, stmts_node))
        block = dag.mk("block", ai_block, (stmts_node,))
        stmt = dag.mk("statement", ai_stmt_block, (block,))
        roots.append(dag.mk("start", ai_start, (stmt,)))
    return roots

def main():
    print("building hash-consed DAG pool (functional, shared)...")
    import time
    for L in [45, 300, 1500]:
        dag = DAG()
        comp = seed_and_saturate(dag, rounds=30, per_alt=1200, maxlen=90)
        t = time.perf_counter()
        roots = emit_programs_dag(dag, comp, 5000, target_len=L, seed=1)
        gen_s = time.perf_counter() - t
        # flattened-string bytes of the 5000 programs (status quo)
        strs = [dag.string(r) for r in roots]
        distinct = list(dict.fromkeys(strs))
        str_bytes = sum(len(s.encode()) for s in distinct)
        dag_bytes = dag.dag_bytes()                 # whole shared DAG (pool + programs)
        print(f"target_len={L:>5}: {len(distinct)} distinct programs, "
              f"mean len {sum(len(s) for s in distinct)//max(1,len(distinct))} | "
              f"flattened strings = {str_bytes:>10,} B | "
              f"functional DAG (shared) = {dag_bytes:>9,} B in {len(dag.key):,} nodes | "
              f"{str_bytes/dag_bytes:5.1f}x smaller | emit {gen_s*1000:.0f} ms")

if __name__ == "__main__":
    main()
