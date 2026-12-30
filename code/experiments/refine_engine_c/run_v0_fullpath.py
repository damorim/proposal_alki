#!/usr/bin/env python3
"""Audit #1: rerun the v0 (before-refinement) C grammar with the CORRECTED full-path driver
at the SAME saturation as v9 (maxlen=360 per_alt=3000 target_len=360), so the before/after
delta isolates grammar+template refinement (saturation and key convention held fixed)."""
import os, sys, json, statistics
os.environ["FLAGS"] = "-O3"; os.environ["MAXLEN"] = "360"; os.environ["PER_ALT"] = "3000"; os.environ["TARGETLEN"] = "360"
sys.path.insert(0, os.path.expanduser("~/freshgen"))
import refine_engine_cov as R
G = os.path.expanduser("~/freshgen/grammars/realc_rich_v0.grammar.json")
OUT = os.path.expanduser("~/freshgen/v0_fullpath.jsonl"); open(OUT, "w").close()
eng = []
for s in range(4):
    srcs = R.gen_engine("realc_rich_v0:RealCRichSpec", G, 300, s)
    v, tot, nt = R.measure(srcs, 32); eng.append(nt)
    open(OUT, "a").write(json.dumps({"arm": "engine_v0", "seed": s, "valid": v, "nontool": nt}) + "\n")
open(OUT, "a").write(json.dumps({"summary": {"v0_mean": round(statistics.mean(eng)),
    "v0_sd_pop": round(statistics.pstdev(eng), 1), "config": "maxlen360_peralt3000_fullpath"}}) + "\n")
