#!/usr/bin/env python3
"""Stage-split GCC coverage for the Table-3 arms, run on fas09.

Adapted from coverage_shared_c.py: same generation/compile/gcov logic, but it
classifies covered (full source path, line) pairs into gcc stages
(front/middle/back/other) and writes ONLY per-stage counts -- no covered_set --
so output stays small. Scratch lives under $STAGE_TMP (never /tmp).

Arms: engine | reference (tuned) | yarpgen | fandango (needs --fragment-dir).
Usage: stage_cov.py --count N --seeds 1,2,3 --arms engine,reference,yarpgen,fandango \
                    --fragment-dir DIR --output OUT.json --workers 24
"""
import argparse, concurrent.futures, json, os, random, re, subprocess, sys, time
from pathlib import Path

FREE = Path(os.path.expanduser("~/freshgen"))
sys.path.insert(0, str(FREE))
from grammar_bottomup import load_grammar, saturate
from realc_rich import RealCRichSpec
import alki_generator

GRAMMAR = FREE / "grammars" / "realc_rich.grammar.json"
GCCDIR  = Path(os.path.expanduser("~/gccbuild_cov")) / "gcc"
XGCC    = GCCDIR / "xgcc"
GCOV    = "gcov-11"
YARP    = Path(os.path.expanduser("~/cbaselines/yarpgen/build/yarpgen"))
SCRATCH = Path(os.environ.get("STAGE_TMP", str(FREE / "stage_tmp")))

BACK = re.compile(r"(^|/)(config/i386/|rtl|reload|lra|regalloc|ira|cfgrtl|sched-|reg-stack|"
                  r"final\.|dwarf2|varasm|recog|postreload|mode-switching|combine\.)")
MID  = re.compile(r"(^|/)(tree-|gimple|ipa-|cfgexpand|gimplify|omp|sanopt|tree\.|cgraph|"
                  r"fold-const|gimple-|value-|vr-values|tree-ssa|tree-vect|graphite|match\.pd)")
FRONT= re.compile(r"(^|/)(c/|c-family/|c-|cp/|parse|cpp)")
def stage_of(p):
    if BACK.search(p):  return "back"
    if FRONT.search(p): return "front"
    if MID.search(p):   return "middle"
    return "other"

def generate(arm, count, seed, work, fragdir):
    if arm == "engine":
        spec = RealCRichSpec(); g = load_grammar(str(GRAMMAR))
        frags = saturate(g, spec, maxlen=180, per_alt=500, seed=seed)
        return spec.emit(frags, count, seed=seed + 1000, target_len=360)
    if arm == "reference":
        return [alki_generator.generate(random.Random(seed * 100000 + i)) for i in range(count)]
    if arm == "fandango":
        files = sorted(Path(fragdir).glob("*.c"))[:count]
        spec = RealCRichSpec(); g = load_grammar(str(GRAMMAR))
        frags = saturate(g, spec, maxlen=180, per_alt=500, seed=seed)
        templates = spec.emit(frags, len(files), seed=seed + 1000, target_len=360)
        marker = "  unsigned s = 2166136261u;\n  "; suffix = '\n  printf("%u\\n", s);'
        out = []
        for t, f in zip(templates, files):
            before, body = t.split(marker, 1); _, after = body.split(suffix, 1)
            out.append(before + marker + f.read_text() + suffix + after)
        return out
    # yarpgen: skip timeouts/failures and keep going until we have `count` programs
    out = []; attempts = 0
    while len(out) < count and attempts < count * 4:
        attempts += 1
        d = work / ("yarp_%d" % attempts); d.mkdir()
        try:
            p = subprocess.run([str(YARP), "--std=c", "-s", str(seed * 100000 + attempts), "-o", str(d)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        except subprocess.TimeoutExpired:
            continue
        func = d / "func.c"
        if p.returncode or not func.exists(): continue
        src = func.read_text(); hdr = d / "init.h"
        if hdr.exists(): src = src.replace('#include "init.h"', hdr.read_text())
        out.append(src)
    return out

def compile_one(item):
    i, text, env, work = item
    s, o = work / ("in_%d.c" % i), work / ("in_%d.o" % i)
    s.write_text(text)
    try:
        p = subprocess.run([str(XGCC), "-B", str(GCCDIR), "-O3", "-w", "-c", str(s), "-o", str(o)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60, env=env)
        return p.returncode == 0
    except subprocess.TimeoutExpired:
        return False
    finally:
        o.unlink(missing_ok=True); s.unlink(missing_ok=True)

def read_gcov(item):
    data, original_dir = item
    p = subprocess.run([GCOV, "-t", "-o", str(data.parent), data.with_suffix(".gcno").name],
                       cwd=original_dir, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                       text=True, errors="replace", timeout=120)
    if p.returncode: return set()
    lines, source = set(), None
    for rec in p.stdout.splitlines():
        f = rec.split(":", 2)
        if len(f) != 3: continue
        cnt, ln, content = (x.strip() for x in f)
        if ln == "0" and content.startswith("Source:"):
            path = Path(content[len("Source:"):])
            source = str((path if path.is_absolute() else original_dir / path).resolve())
        elif source and ln.isdigit() and cnt.rstrip("*").isdigit() and int(cnt.rstrip("*")) > 0:
            lines.add((source, int(ln)))
    return lines

def run_arm(arm, count, seed, workers, fragdir):
    work = SCRATCH / ("%s_%d" % (arm, seed)); work.mkdir(parents=True)
    progs = generate(arm, count, seed, work, fragdir)
    profile = work / "profile"; profile.mkdir()
    env = dict(os.environ, GCOV_PREFIX=str(profile), GCOV_PREFIX_STRIP="0")
    jobs = [(i, t, env, work) for i, t in enumerate(progs)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        accepted = sum(pool.map(compile_one, jobs))
    gcov_jobs = []
    for data in sorted(profile.rglob("*.gcda")):
        original = Path("/") / data.relative_to(profile)
        note = original.with_suffix(".gcno")
        if not note.is_file(): continue
        data.with_suffix(".gcno").symlink_to(note)
        gcov_jobs.append((data, original.parent))
    covered = set()
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        for s in pool.map(read_gcov, gcov_jobs): covered |= s
    by = {"front": 0, "middle": 0, "back": 0, "other": 0}
    for path, _ln in covered: by[stage_of(path)] += 1
    by["middle_back"] = by["middle"] + by["back"]; by["total"] = sum(by[k] for k in ("front","middle","back","other"))
    import shutil; shutil.rmtree(work, ignore_errors=True)
    return {"arm": arm, "seed": seed, "generated": len(progs), "accepted": accepted, "by_stage": by}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=2000)
    ap.add_argument("--seeds", default="1,2,3")
    ap.add_argument("--arms", default="engine,reference,yarpgen,fandango")
    ap.add_argument("--fragment-dir", default=str(FREE / "fandango_pool"))
    ap.add_argument("--workers", type=int, default=24)
    ap.add_argument("--output", required=True)
    a = ap.parse_args()
    SCRATCH.mkdir(parents=True, exist_ok=True)
    results = []
    for arm in a.arms.split(","):
        for seed in [int(x) for x in a.seeds.split(",")]:
            t0 = time.time()
            r = run_arm(arm, a.count, seed, a.workers, a.fragment_dir)
            r["seconds"] = round(time.time() - t0, 1)
            print(f"[{arm} seed{seed}] acc={r['accepted']}/{r['generated']} "
                  f"mid+back={r['by_stage']['middle_back']} total={r['by_stage']['total']} "
                  f"({r['seconds']}s)", flush=True)
            results.append(r); json.dump({"count": a.count, "results": results},
                                         open(a.output, "w"), indent=2)
    print("DONE ->", a.output, flush=True)

if __name__ == "__main__":
    main()
