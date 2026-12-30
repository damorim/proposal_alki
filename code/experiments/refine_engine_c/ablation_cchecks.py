#!/usr/bin/env python3
"""Within-engine ablation: does the synthesized INTERVAL CHECK provide C UB-freedom, or is
it structural (grammar literals: %30001 reductions, |1u divisors, &31u shifts, %8 indices)?

Monkeypatches the C theory's synth to (a) COUNT how often the signed-overflow branch would
reject, and (b) optionally DISABLE that rejection. Measures gcc/clang acceptance and
Clang UBSan+ASan cleanliness, check-on vs check-off, at the coverage config (360/3000).

Prediction if UB-freedom is structural: 0 overflow-rejections and identical, UB-clean output
either way -> the interval check does not bind in the shipped grammar."""
import os, sys, json
sys.path.insert(0, os.path.expanduser("~/freshgen"))
import grammar_bottomup as A
import realc_rich_v9 as M
import realc_validate as V
GR = os.path.expanduser("~/freshgen/grammars/realc_rich_v9.grammar.json")
N = int(os.environ.get("N", "400")); SAN = int(os.environ.get("SAN", "400"))

def run(disable):
    spec = M.RealCRichSpec()
    rej = [0]; orig = spec.synth
    def w(nt, alt, kids):
        r = orig(nt, alt, kids)
        if nt == 'si' and len(kids) == 2 and r is None:      # the signed-binary overflow-reject path
            rej[0] += 1
            if disable:
                return ("int", -(M.REDMOD - 1), M.REDMOD - 1)
        return r
    spec.synth = w
    g = A.load_grammar(GR)
    progs = []; rr = 0
    while len(progs) < N:
        comp = A.saturate(g, spec, maxlen=360, per_alt=3000, seed=rr + 1)
        progs += spec.emit(comp, min(4000, N - len(progs)), seed=1000 + rr, target_len=360); rr += 1
    progs = progs[:N]
    gc = cl = 0; so = st = 0
    for i, p in enumerate(progs):
        gc += V.syn_ok("gcc-11", p); cl += V.syn_ok("clang", p)
        if i < SAN:
            res = V.run_clean(p, i)
            if res is not None:
                st += 1; so += (1 if res else 0)
    return {"disable_check": disable, "N": len(progs), "overflow_rejections": rej[0],
            "gcc_pct": round(100 * gc / len(progs), 2), "clang_pct": round(100 * cl / len(progs), 2),
            "san_ok": so, "san_total": st, "san_pct": (round(100 * so / st, 2) if st else None)}

out = [run(False), run(True)]
print(json.dumps(out, indent=2))
json.dump(out, open(os.path.expanduser("~/freshgen/ablation_cchecks.json"), "w"), indent=2)
