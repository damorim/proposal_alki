#!/usr/bin/env python3
"""
Shared metrics that REUSE Fandango's own artifact so our numbers are directly
comparable to the FANDANGO / ISLa papers:

  * k-path coverage (k=4) via fandango.language.grammar.k_paths.GrammarKPaths
    -- the exact diversity metric reported in the Fandango evaluation.

We parse our generator's OUTPUT STRINGS into Fandango DerivationTrees with the
scriptsize-C grammar, then call their compute_coverage.
"""
import os, functools

# the scriptsize-C grammar shipped in the Fandango repo (cloned to scratch)
def find_grammar():
    for root, _, files in os.walk("/private/tmp/claude-502"):
        if "scriptsizec.fan" in files:
            return os.path.join(root, "scriptsizec.fan")
    raise FileNotFoundError("scriptsizec.fan not found")

@functools.lru_cache(maxsize=4)
def load_grammar(fan_path=None):
    from fandango.language.parse.parse import parse
    fan_path = fan_path or find_grammar()
    with open(fan_path) as f:
        grammar, constraints = parse(f, use_stdlib=False)
    assert grammar is not None
    return grammar

def kpath_coverage(strings, k=4, fan_path=None):
    """k-path coverage (fraction, covered, total) over output strings, using
    Fandango's own GrammarKPaths.compute_coverage.  Returns parse stats too."""
    from fandango.language.grammar.k_paths import GrammarKPaths
    grammar = load_grammar(fan_path)
    trees, failed = [], 0
    for s in strings:
        try:
            t = grammar.parse(s)          # str -> DerivationTree under <start>
        except Exception:
            t = None
        if t is None:
            failed += 1
        else:
            trees.append(t)
    if not trees:
        return {"coverage": 0.0, "covered": 0, "total": None,
                "parsed": 0, "failed": failed}
    gk = GrammarKPaths(grammar)
    cov, covered, total = gk.compute_coverage(trees, k)
    return {"coverage": round(cov, 4), "covered": covered, "total": total,
            "parsed": len(trees), "failed": failed}

def all_kpaths(k=4, fan_path=None):
    """The full set of k-paths of the grammar (the coverage denominator)."""
    from fandango.language.grammar.k_paths import GrammarKPaths
    grammar = load_grammar(fan_path)
    return set(GrammarKPaths(grammar).generate_all(k=k))

def covered_kpaths(strings, k=4, fan_path=None):
    """The SET of k-paths covered by these output strings (not just a count)."""
    from fandango.language.grammar.node_visitors.disambiguator import Disambiguator
    grammar = load_grammar(fan_path)
    disamb = Disambiguator(grammar, grammar.grammar_settings)
    covered = set()
    parsed = failed = 0
    for s in strings:
        try:
            t = grammar.parse(s)
        except Exception:
            t = None
        if t is None:
            failed += 1; continue
        parsed += 1
        for path in grammar.traverse_derivation(t, disamb):
            for w in range(len(path) - k + 1):
                covered.add(path[w:w + k])
    return covered, parsed, failed

def show_path(p):
    return " ".join(str(sym) for sym in p)

def coverage_curve(strings, checkpoints, k=4, fan_path=None):
    """k-path coverage at increasing #inputs: parse each string ONCE, accumulate
    covered k-paths, and record coverage when the parsed-count hits each
    checkpoint.  Lets us compare coverage at EQUAL numbers of inputs (fair),
    independent of generation speed.  Returns list of dicts."""
    from fandango.language.grammar.k_paths import GrammarKPaths
    from fandango.language.grammar.node_visitors.disambiguator import Disambiguator
    grammar = load_grammar(fan_path)
    gk = GrammarKPaths(grammar)
    total = len(gk.generate_all(k=k))
    disamb = Disambiguator(grammar, grammar.grammar_settings)
    covered = set()
    cps = sorted(checkpoints)
    out, ci, parsed, failed = [], 0, 0, 0
    for s in strings:
        try:
            t = grammar.parse(s)
        except Exception:
            t = None
        if t is None:
            failed += 1
            continue
        parsed += 1
        for path in grammar.traverse_derivation(t, disamb):
            for w in range(len(path) - k + 1):
                covered.add(path[w:w + k])
        while ci < len(cps) and parsed >= cps[ci]:
            out.append({"n": cps[ci], "coverage": round(len(covered)/total, 4),
                        "covered": len(covered), "total": total})
            ci += 1
    out.append({"n": parsed, "coverage": round(len(covered)/total, 4),
                "covered": len(covered), "total": total, "final": True,
                "failed": failed})
    return out

if __name__ == "__main__":
    # smoke test: parse a couple of our bottom-up-style programs + coverage
    samples = ["{int a=0;(a)+(1);}", "{int b=0;int c=0;(b)-(c);}",
               "{int d=0;(d)<(2);}", ";", "{}"]
    print("grammar:", find_grammar())
    print(kpath_coverage(samples, k=4))
