#!/usr/bin/env python3
"""
k-path coverage measured with ISLa's OWN tool (grammar_graph), where all-paths and
covered-paths live in the SAME space -- so coverage is a true fraction and
uncovered = all - covered is a SOUND set (unlike Fandango's compute_coverage,
which divides traverse-paths by generate_all-paths).

This lets us (a) report our coverage in ISLa's metric (comparable to ISLa's 56%),
and (b) find the GENUINELY uncovered k-paths and check for structural blockers.
"""
import os, sys, json, functools
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

GJSON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scriptsizec.grammar.json")

def normalized_to_isla(gpath=None):
    """normalized grammar -> fuzzingbook/ISLa dict: {nt: [expansion_str,...]}."""
    g = json.load(open(gpath or GJSON))
    out = {}
    for nt in g["order"]:
        alts = []
        for alt in g["rules"][nt]:
            s = "".join(("<%s>" % x["nt"]) if "nt" in x else x["lit"] for x in alt)
            alts.append(s)
        out["<%s>" % nt] = alts
    return out

@functools.lru_cache(maxsize=2)
def _graph():
    from grammar_graph.gg import GrammarGraph
    return GrammarGraph.from_grammar(normalized_to_isla())

@functools.lru_cache(maxsize=2)
def _parser():
    from isla.parser import EarleyParser
    return EarleyParser(normalized_to_isla())

@functools.lru_cache(maxsize=8)
def all_kpaths(k=4):
    g = _graph()
    return frozenset(g.k_paths(k, include_terminals=False))

def coverage(programs, k=4, max_len=240):
    """Return (coverage_fraction, covered_set, all_count, parsed, failed)."""
    g = _graph(); p = _parser()
    allp = all_kpaths(k)
    covered = set()
    parsed = failed = 0
    for inp in programs:
        if len(inp) > max_len:
            continue
        try:
            tree = next(iter(p.parse(inp)))
        except Exception:
            failed += 1; continue
        parsed += 1
        covered |= g.k_paths_in_tree(tree, k, include_potential_paths=False,
                                     include_terminals=False)
    covered &= allp                         # safety: keep only real grammar paths
    return (len(covered) / len(allp) if allp else 0.0,
            covered, len(allp), parsed, failed)

def path_str(path):
    return " ".join(getattr(n, "symbol", getattr(n, "value", str(n))) or "·" for n in path)

if __name__ == "__main__":
    import interleaved_gen, random
    g = interleaved_gen.Gen(seed=1)
    progs = [g.program(6) for _ in range(500)]
    for k in (3, 4):
        frac, cov, tot, par, fail = coverage(progs, k=k)
        print(f"k={k}: coverage {frac:.1%} ({len(cov)}/{tot}) over {par} programs (failed {fail})")
