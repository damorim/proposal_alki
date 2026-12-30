#!/usr/bin/env python3
"""Config-consistent C characterization: gcc/clang syntactic acceptance and UBSan+ASan
cleanliness on the SAME programs the coverage result uses (v9 at maxlen=360 per_alt=3000
target_len=360). Reuses realc_validate's oracle functions."""
import os, sys, json
os.environ["MAXLEN"] = "360"; os.environ["PER_ALT"] = "3000"; os.environ["TARGETLEN"] = "360"
sys.path.insert(0, os.path.expanduser("~/freshgen"))
import refine_engine_cov as R
import realc_validate as V
GCC = "gcc-11"; CLANG = "clang"
G = os.path.expanduser("~/freshgen/grammars/realc_rich_v9.grammar.json")
N = int(os.environ.get("CHARN", "2000")); SAN_N = int(os.environ.get("SAN_N", "400"))
progs = R.gen_engine("realc_rich_v9:RealCRichSpec", G, N, 0)
gc = cl = both = 0; san_ok = san_total = 0
for i, p in enumerate(progs):
    a = V.syn_ok(GCC, p); b = V.syn_ok(CLANG, p)
    gc += a; cl += b; both += (a and b)
    if i < SAN_N:
        res = V.run_clean(p, i)
        if res is not None:
            san_total += 1; san_ok += (1 if res else 0)
vp, lo, hi = V.wilson(both, len(progs)); up, ulo, uhi = V.wilson(san_ok, san_total)
res = {"N": len(progs), "config": "maxlen360_peralt3000_targetlen360",
       "gcc_pct": round(100 * gc / len(progs), 2), "clang_pct": round(100 * cl / len(progs), 2),
       "two_compiler_pct": round(vp, 2), "two_compiler_ci": [lo, hi],
       "san_ok": san_ok, "san_total": san_total, "san_pct": round(up, 2), "san_ci": [ulo, uhi]}
print(json.dumps(res, indent=2))
json.dump(res, open(os.path.expanduser("~/freshgen/charc_v9.json"), "w"), indent=2)
