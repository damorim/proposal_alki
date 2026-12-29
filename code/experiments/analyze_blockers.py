#!/usr/bin/env python3
"""
Find real blockers (ISLa's sound gg metric): which uncovered k-paths are
VALIDITY-BLOCKED (only invalid programs can realize them -> no 100%-valid
generator can ever cover them) vs. merely not-yet-produced (fixable).

valid_cov   = k-paths our (100%-valid) generator covers
synt_cov    = k-paths random-top-down covers (invalid allowed = syntactic ceiling)
blocked     = synt_cov - valid_cov   (reachable only when validity is ignored)
fixable     = all - synt_cov         (not reached even by invalid gen -> deeper/more)
"""
import os, sys, random, collections, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import isla_coverage as ic, interleaved_gen, grammar_bottomup as gb

def rtd_programs(n, maxlen=170):
    rules = gb.load_grammar(ic.GJSON)["rules"]; order = list(rules)
    cost = {nt: (0 if any(not gb.nt_symbols(a) for a in rules[nt]) else 10**9) for nt in order}
    for _ in range(50):
        for nt in order:
            cost[nt] = min((0 if not gb.nt_symbols(a) else 1 + max(cost[s] for s in gb.nt_symbols(a)))
                           for a in rules[nt])
    rng = random.Random(0)
    def der(nt, b):
        alts = rules[nt]
        alt = (rng.choice(alts) if b > 0 else
               min(alts, key=lambda a: (0 if not gb.nt_symbols(a) else 1 + max(cost[s] for s in gb.nt_symbols(a)))))
        return "".join(s["lit"] if "lit" in s else der(s["nt"], b - 1) for s in alt)
    out = []
    while len(out) < n:
        p = der("start", rng.randint(4, 14))
        if len(p) < maxlen:
            out.append(p)
    return out

def covered_set(programs, k=4, maxlen=170):
    _, cov, tot, par, fail = ic.coverage(programs, k=k, max_len=maxlen)
    return cov, tot, par

def main():
    k = 4
    gen = interleaved_gen.Gen(seed=1, max_sum=3, p_init=0.6)
    valid = []
    while len(valid) < 9000:
        p = gen.program(7)
        if len(p) < 170:
            valid.append(p)
    print("measuring valid coverage (%d programs)..." % len(valid))
    vcov, tot, vpar = covered_set(valid, k)
    print("measuring syntactic ceiling via random-top-down...")
    synt = rtd_programs(6000)
    scov, _, spar = covered_set(synt, k)

    allp = set(ic.all_kpaths(k))
    blocked = scov - vcov                 # only invalid programs reach these
    not_even_invalid = allp - scov - vcov # neither reached (deeper/rarer)
    print(f"\nk={k}, total k-paths = {len(allp)}")
    print(f"  our VALID generator:      {len(vcov)}/{len(allp)} = {len(vcov)/len(allp):.1%}")
    print(f"  syntactic ceiling (RTD):  {len(scov)/len(allp):.1%}")
    print(f"  union valid|synt:         {len(vcov|scov)/len(allp):.1%}")
    print(f"  VALIDITY-BLOCKED (synt-valid, only invalid progs reach): {len(blocked)}")
    print(f"  reached by NEITHER (fixable w/ deeper/rarer): {len(not_even_invalid)}")

    # confirm: are the validity-blocked paths really constraint-violating?
    print("\n  sample VALIDITY-BLOCKED paths (should imply undeclared-use / top-level assign):")
    for p in list(blocked)[:10]:
        print("    ", ic.path_str(p)[:120])
    json.dump({"valid_cov": len(vcov), "synt_cov": len(scov), "total": len(allp),
               "blocked": len(blocked), "neither": len(not_even_invalid)},
              open(os.path.join(os.path.dirname(__file__), "blockers.json"), "w"), indent=2)

if __name__ == "__main__":
    main()
