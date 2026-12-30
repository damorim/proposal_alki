#!/usr/bin/env python3
"""Audit #3: capture WHY clang rejects ~2% of the C grammar's programs, from actual
clang diagnostics, to verify they are GNU-C extensions (not real type errors)."""
import os, sys, subprocess, collections, re
os.environ["MAXLEN"] = "360"; os.environ["PER_ALT"] = "3000"; os.environ["TARGETLEN"] = "360"
sys.path.insert(0, os.path.expanduser("~/freshgen"))
import refine_engine_cov as R
G = os.path.expanduser("~/freshgen/grammars/realc_rich_v9.grammar.json")
progs = R.gen_engine("realc_rich_v9:RealCRichSpec", G, 500, 0)
cat = collections.Counter(); rej = 0
for i, src in enumerate(progs):
    p = "/dev/shm/clr_%d.c" % (i,)
    open(p, "w").write(src)
    r = subprocess.run(["clang", "-x", "c", p, "-fsyntax-only", "-w"],
                       capture_output=True, text=True)
    try: os.unlink(p)
    except OSError: pass
    if r.returncode != 0:
        rej += 1
        seen = set()
        for ln in r.stderr.splitlines():
            m = re.search(r"error: (.*)", ln)
            if m:
                msg = re.sub(r"'[^']*'", "'X'", m.group(1))[:90]
                if msg not in seen:
                    seen.add(msg); cat[msg] += 1
print("clang-rejected %d / %d (%.1f%%)" % (rej, len(progs), 100.0 * rej / len(progs)))
for k, c in cat.most_common(20):
    print("  %3d  %s" % (c, k))
