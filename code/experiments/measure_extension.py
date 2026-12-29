#!/usr/bin/env python3
"""
The RIGHT test of the functional DAG: the EXTENSION / feedback model (Randoop).

A sequence is grown by picking an EXISTING sequence from the pool and extending
it by one block-statement -- the new sequence shares the whole prefix.  As a
functional DAG, the extended sequence is ONE node (parent_seq_id, element_id):
no copy, O(1).  Flattened, each sequence stores its full materialized text.

If sequences are built by extension (prefixes shared), storing the pool as a DAG
is O(#sequences) while storing them flattened is O(#sequences x length).  This is
exactly where Randoop's functional graph pays off.  We measure the ratio as the
pool grows.
"""
import os as _os, sys as _sys  # bootstrap: make Alki's src/ importable when run from anywhere
_d = _os.path.dirname(_os.path.abspath(__file__))
while _d != _os.path.dirname(_d) and not _os.path.isfile(_os.path.join(_d, 'src', 'grammar_bottomup.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'src'))
import os, random, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import grammar_bottomup as gb
import measure_dag as md

def main():
    dag = md.DAG()
    comp = md.seed_and_saturate(dag, rounds=30, per_alt=1200, maxlen=90)
    stmts = comp["statement"]
    # id declaration nodes
    id_node = {dag.string(n): n for n in comp["id"]}
    ai_bs_stmt = next(ai for ai, a in enumerate(md.RULES["block_statement"])
                      if gb.nt_symbols(a) == ["statement"])
    ai_bs_decl = next(ai for ai, a in enumerate(md.RULES["block_statement"])
                      if gb.nt_symbols(a) == ["declaration"])
    ai_decl_novar = next(ai for ai, a in enumerate(md.RULES["declaration"])
                         if len(gb.nt_symbols(a)) == 1)

    # sequence pool as an extension DAG.  seq node: (parent_seq, elem_bs, declared, textlen)
    rng = random.Random(1)
    seq_parent = [-1]            # seq 0 = empty block body
    seq_elem = [-1]
    seq_declared = [0]
    seq_textlen = [0]

    def new_bs_for(snode):       # list of block_statement ids to append this statement validly
        f, d = dag.fd[snode]
        return f

    def extend(sid, snode):
        """Append the statement (with any needed declarations) to sequence sid,
        creating one new seq node per appended block-statement (shared prefix)."""
        declared = seq_declared[sid]; cur = sid
        f, _ = dag.fd[snode]
        for b in gb._bits(f & ~declared):
            letter = chr(ord('a') + b)
            dnode = dag.mk("declaration", ai_decl_novar, (id_node[letter],))
            bs = dag.mk("block_statement", ai_bs_decl, (dnode,))
            cur = _append(cur, bs, declared | (1 << b), len("int %s;" % letter))
            declared |= 1 << b
        bs = dag.mk("block_statement", ai_bs_stmt, (snode,))
        cur = _append(cur, bs, declared, len(dag.string(snode)))
        return cur

    def _append(parent, bs, declared, addlen):
        i = len(seq_parent)
        seq_parent.append(parent); seq_elem.append(bs)
        seq_declared.append(declared); seq_textlen.append(seq_textlen[parent] + addlen)
        return i

    print("Extension model (Randoop-style): grow pool by extending existing sequences.\n")
    checkpoints = {100_000, 300_000, 1_000_000, 3_000_000}
    target = 3_000_000
    while len(seq_parent) < target:
        sid = rng.randrange(len(seq_parent))          # pick an EXISTING sequence
        snode = rng.choice(stmts)
        extend(sid, snode)
        n = len(seq_parent)
        if n in checkpoints:
            flat = sum(seq_textlen)                    # bytes if every sequence stored flattened
            dagb = (n - 1) * 8                         # each seq node: parent(4)+elem(4)
            avg = flat // n
            print(f"pool={n:>9,} seqs | avg body {avg:>4} chars | "
                  f"flattened = {flat/1e6:8.1f} MB | extension-DAG = {dagb/1e6:6.1f} MB "
                  f"(+pool {dag.dag_bytes()/1e6:.1f} MB shared) | {flat/dagb:5.1f}x smaller")

if __name__ == "__main__":
    main()
