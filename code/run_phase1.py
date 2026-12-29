#!/usr/bin/env python3
"""
Phase-1 runner: executes every configuration in its own subprocess (clean
peak-RSS per process), plus the Fandango baseline, and writes results.json.

Axes measured:
  TD        validity rate vs. derivation depth (naive top-down + filter)
  BU        bottom-up store-backed: programs, memory, disk, diversity, 100% valid
  bench     lookup-isolated latency (point get + index scan) per backend
  fandango  SOTA baseline: valid programs/sec + peak RSS + diversity
"""
import json, os, subprocess, sys, time, re

HERE = os.path.dirname(os.path.abspath(__file__))
EXP = os.path.join(HERE, "scriptsizec_experiment.py")
FAN = os.path.join(HERE, "..", "..", )   # not used; fandango via PATH
SSC_FAN = None   # located below

def find_grammar():
    # the scriptsize-C grammar shipped with the Fandango repo (cloned to scratch)
    for root, _, files in os.walk(os.path.expanduser(
            "/private/tmp/claude-502")):
        if "scriptsizec.fan" in files:
            return os.path.join(root, "scriptsizec.fan")
    return None

def run_json(args):
    r = subprocess.run([sys.executable, EXP] + args, capture_output=True, text=True)
    if r.returncode != 0:
        print("ERROR", args, r.stderr[-500:], file=sys.stderr)
        return {"error": r.stderr[-500:]}
    return json.loads(r.stdout.strip().splitlines()[-1])

def run_fandango(grammar, seconds, cap, sk_script):
    """Run Fandango, time it, count solutions, measure peak RSS + diversity."""
    out = subprocess.run(
        ["/usr/bin/time", "-l", "fandango", "fuzz", "-f", grammar,
         "-n", str(cap), "--stop-after-seconds", str(seconds)],
        capture_output=True, text=True)
    sols = [ln for ln in out.stdout.splitlines() if ln.strip() != ""]
    # parse real time + max RSS from /usr/bin/time -l (goes to stderr)
    real = rss = None
    for ln in out.stderr.splitlines():
        m = re.search(r"([\d.]+)\s+real", ln)
        if m: real = float(m.group(1))
        m = re.search(r"(\d+)\s+maximum resident set size", ln)
        if m: rss = int(m.group(1))
    # diversity: distinct skeletons of the solutions
    sk = subprocess.run([sys.executable, sk_script], input="\n".join(sols),
                        capture_output=True, text=True)
    distinct_sk = int(sk.stdout.strip() or 0)
    n = len(sols)
    return {
        "mode": "fandango", "solutions": n, "seconds": real,
        "valid_per_sec": round(n / real, 2) if real else None,
        "distinct_valid": len(set(sols)),
        "distinct_skeletons": distinct_sk,
        "peak_rss_mb": round(rss / 1024**2, 1) if rss else None,
    }

def main():
    grammar = find_grammar()
    results = {"grammar": grammar, "td": [], "bu": [], "bench": [], "fandango": None}

    # helper skeleton script for fandango output
    sk_script = os.path.join(HERE, "_skel_count.py")
    with open(sk_script, "w") as f:
        f.write("import sys,os\n"
                "sys.path.insert(0, %r)\n" % HERE +
                "from scriptsizec import skeleton\n"
                "s=set()\n"
                "for ln in sys.stdin:\n"
                "    ln=ln.strip()\n"
                "    if ln:\n"
                "        try: s.add(skeleton('{'+ln+'}'))\n"
                "        except Exception: pass\n"
                "print(len(s))\n")

    print(">> TD: validity vs depth")
    for depth in (3, 4, 5, 6, 7):
        d = run_json(["--mode", "td", "--candidates", "50000",
                      "--depth", str(depth),
                      "--validate", "100" if depth == 5 else "0"])
        d["depth"] = depth
        results["td"].append(d)
        print(f"   depth={depth} validity={d.get('validity_rate')} "
              f"nontrivial={d.get('nontrivial_validity_rate')} "
              f"distinct_valid/s={d.get('distinct_valid_per_sec')} "
              f"skeletons={d.get('distinct_skeletons')} "
              f"clang={d.get('clang_crosscheck')}")

    print(">> BU: memory scaling x backend")
    for n in (1_000_000, 2_000_000, 4_000_000, 6_000_000):
        for b in ("mem", "sqlite", "lmdb"):
            d = run_json(["--mode", "bu", "--backend", b, "--n", str(n),
                          "--max-len", "600",
                          "--validate", "50" if (n == 2_000_000) else "0"])
            d["N"] = n
            results["bu"].append(d)
            print(f"   N={n:>8} {b:7s} progs={d.get('emitted_programs')} "
                  f"skeletons={d.get('distinct_skeletons')} "
                  f"rss={d.get('peak_rss_mb')}MB disk={d.get('disk_mb')}MB "
                  f"time={d.get('seconds')}s valid={d.get('oracle_valid')}/{d.get('clang_valid')}")

    print(">> bench: lookup-isolated latency")
    for b in ("mem", "sqlite", "lmdb"):
        d = run_json(["--mode", "bench", "--backend", b,
                      "--n", "3000000", "--lookups", "300000"])
        results["bench"].append(d)
        print(f"   {b:7s} point={d.get('point_lookups_per_sec')}/s "
              f"scan={d.get('scan_items_per_sec')}/s")

    if grammar:
        print(">> Fandango baseline (30s)")
        results["fandango"] = run_fandango(grammar, 30, 200000, sk_script)
        print("   ", results["fandango"])

    with open(os.path.join(HERE, "results.json"), "w") as f:
        json.dump(results, f, indent=2)
    print("\nwrote", os.path.join(HERE, "results.json"))

if __name__ == "__main__":
    main()
