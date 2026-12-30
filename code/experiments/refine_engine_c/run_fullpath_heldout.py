#!/usr/bin/env python3
"""Held-out generality with full-path coverage keys: C engine (v9) vs YARPGen through
the instrumented gcc-13.3.0 (~/heldout/build). 4 engine seeds + 3 YARPGen samples."""
import os, sys, glob, json, statistics
os.environ["GCCBUILD"] = os.path.expanduser("~/heldout/build")
os.environ["FLAGS"] = "-O3"; os.environ["MAXLEN"] = "360"; os.environ["PER_ALT"] = "3000"; os.environ["TARGETLEN"] = "360"
sys.path.insert(0, os.path.expanduser("~/freshgen"))
import refine_engine_cov as R
G = os.path.expanduser("~/freshgen/grammars/realc_rich_v9.grammar.json")
OUT = os.path.expanduser("~/freshgen/heldout_fullpath.jsonl"); open(OUT, "w").close()
def rec(d): open(OUT, "a").write(json.dumps(d) + "\n")
eng = []
for s in range(4):
    srcs = R.gen_engine("realc_rich_v9:RealCRichSpec", G, 300, s)
    v, tot, nt = R.measure(srcs, 32); eng.append(nt); rec({"arm": "engine", "seed": s, "valid": v, "nontool": nt})
files = sorted(glob.glob(os.path.expanduser("~/freshgen/yarpgen_corpus/*.c"))); yp = []
for i in range(3):
    sl = files[i * 300:(i + 1) * 300]; src = [open(f).read() for f in sl]
    v, tot, nt = R.measure(src, 32); yp.append(nt); rec({"arm": "yarpgen", "sample": i, "valid": v, "nontool": nt})
rec({"summary": {"gcc": "13.3.0", "keys": "full_path",
     "engine_mean": round(statistics.mean(eng)), "engine_sd": round(statistics.pstdev(eng), 1),
     "yarp_mean": round(statistics.mean(yp)), "yarp_sd": round(statistics.pstdev(yp), 1),
     "ratio": round(statistics.mean(eng) / statistics.mean(yp), 3)}})
