#!/usr/bin/env python3
"""
Generation-based crash fuzzer: our fast generators produce VALID (and
pathological-but-valid: deep / large) inputs, feed them to a real language
processor, and collect UNIQUE crashes.

A "crash" is: target killed by a fatal signal (SIGSEGV/SIGABRT/SIGBUS/SIGFPE/...),
a sanitizer error in stderr (ASAN/UBSan/LeakSanitizer), or a hang (timeout).
Uniqueness = (target, signal/kind, top stderr signature).  Each unique crash is
saved with its reproducer input under <out>/crashes/.

Usage:
  crashfuzz.py --target xmllint --gen xml_deep --seconds 3600 --out runs/xml
Targets are shell templates with {f} (input file) or feeding stdin.
"""
import argparse, hashlib, os, random, re, signal, subprocess, sys, time, json, glob

# ---------------------------------------------------------------------------
# Generators: each takes an rng and returns a (bytes/str) input.  They aim at
# valid-but-stressful structure (deep nesting, size) -- the regime that trips
# recursive-descent parsers and memory handling.
# ---------------------------------------------------------------------------
def g_xml_deep(rng):
    depth = rng.choice([rng.randint(1, 40), rng.randint(1, 2000), rng.randint(1, 60000)])
    tag = "".join(rng.choice("abcdefghijklmnop") for _ in range(rng.randint(1, 4)))
    attrs = ""
    if rng.random() < 0.5:
        attrs = "".join(' %s%d="%s"' % (tag, i, "x" * rng.randint(0, 8))
                        for i in range(rng.randint(0, 6)))
    open_t, close_t = "<%s%s>" % (tag, attrs), "</%s>" % tag
    body = "".join(chr(rng.randint(97, 122)) for _ in range(rng.randint(0, 20)))
    return ('<?xml version="1.0"?>' + open_t * depth + body + close_t * depth).encode()

def g_json_deep(rng):
    depth = rng.choice([rng.randint(1, 50), rng.randint(1, 5000), rng.randint(1, 200000)])
    kind = rng.choice(["array", "object", "mixed"])
    if kind == "array":
        return (b"[" * depth + b"0" + b"]" * depth)
    if kind == "object":
        inner = b'"k":1'
        for _ in range(depth):
            inner = b'"k":{' + inner + b'}'
        return b"{" + inner + b"}"
    s = b"0"
    for _ in range(depth):
        s = (b"[" + s + b"]") if rng.random() < 0.5 else (b'{"k":' + s + b"}")
    return s

def g_c_deep(rng):
    """A VALID C program built from one of many DEEP/large constructs.  Each
    construct stresses a different compiler recursion -> distinct crash signature."""
    d = lambda hi: rng.choice([rng.randint(1, 80), rng.randint(1, hi)])
    kind = rng.randrange(14)
    if kind == 0:   b = "return " + "(" * d(60000) + "0" + ")" * d(1)           # deep parens
    elif kind == 1: n = d(60000); b = "{" * n + ";" + "}" * n + "return 0"       # deep blocks
    elif kind == 2: n = d(40000); b = "int x=0;" + "if(x)" * n + "x=1;return 0"  # deep if chain
    elif kind == 3: n = d(40000); b = "int x=1;return " + "!" * n + "x"          # deep unary !
    elif kind == 4: n = d(40000); b = "int x=1;return " + "-" * n + "x"          # deep unary -
    elif kind == 5: n = d(30000); b = "int x=0;return " + "x?" * n + "0" + ":0" * n  # deep ternary
    elif kind == 6: n = d(30000); b = "int x[1]={0};return " + "x[" * n + "0" + "]" * n  # deep subscript -> invalid but parser-deep
    elif kind == 7: n = d(50000); b = "int x=0;return x" + "+1" * n              # long binary chain
    elif kind == 8: n = d(50000); b = "int x=0;return x" + ",x" * n             # deep comma
    elif kind == 9: n = d(40000); b = "char*s=" + '"a" ' * n + '"b";return 0'    # long string concat
    elif kind == 10: n = d(40000); b = "return sizeof(" * n + "int" + ")" * n    # deep sizeof
    elif kind == 11: n = d(30000); b = "struct S{int a;};return " + "(struct S){0}." * 0 + "0" + ".a" * 0  # misc
    elif kind == 12: n = d(60000); b = "goto L;" + "L:;" * 1 + "".join("int a%d;" % i for i in range(min(n, 30000))) + "return 0"
    else: n = d(40000); b = "int x=0;" + "x=x+" * n + "x;return 0"               # deep assignment rhs
    return ("int main(){" + b + ";}").encode()

def g_scriptsizec(rng):
    import interleaved_gen
    gen = interleaved_gen.Gen(seed=rng.randint(0, 2**31))
    return ("int main(){\n" + gen.program(rng.randint(3, 9)) + "\nreturn 0;}\n").encode()

def g_rst_deep(rng):
    """Deeply nested reST structures (block quotes / enumerations / sections)."""
    r = rng.random()
    if r < 0.5:                                   # nested block quotes (indentation depth)
        d = rng.choice([rng.randint(1, 50), rng.randint(1, 4000)])
        return "".join(("  " * i) + "para%d\n\n" % i for i in range(d)).encode()
    if r < 0.8:                                   # nested bullet lists
        d = rng.choice([rng.randint(1, 50), rng.randint(1, 2000)])
        return "".join(("  " * i) + "- item\n" for i in range(d)).encode()
    n = rng.randint(1, 3000)                      # many sections
    out = []
    for i in range(n):
        t = "title%d" % i
        out.append(t + "\n" + "=" * len(t) + "\n\ntext\n\n")
    return "".join(out).encode()

GENERATORS = {"xml_deep": g_xml_deep, "json_deep": g_json_deep, "c_deep": g_c_deep,
              "scriptsizec": g_scriptsizec, "rst_deep": g_rst_deep}

# ---------------------------------------------------------------------------
# Targets: how to run the processor on an input file.  {f} = input path.
# stdin targets read from the file via stdin.
# ---------------------------------------------------------------------------
TARGETS = {
    "xmllint":   {"cmd": ["xmllint", "--noout", "{f}"]},
    "xmllint_huge": {"cmd": ["xmllint", "--noout", "--huge", "{f}"]},
    "jq":        {"cmd": ["jq", ".", "{f}"]},
    "clang":     {"cmd": ["clang", "-fsyntax-only", "-w", "{f}"], "suffix": ".c"},
    "clang_O2":  {"cmd": ["clang", "-O2", "-c", "-w", "-o", "/dev/null", "{f}"], "suffix": ".c"},
    "gcc":       {"cmd": ["gcc", "-fsyntax-only", "-w", "{f}"], "suffix": ".c"},
    "gcc_O2":    {"cmd": ["gcc", "-O2", "-c", "-w", "-o", "/dev/null", "{f}"], "suffix": ".c"},
    "tar":       {"cmd": ["tar", "-tf", "{f}"]},
    "bsdtar":    {"cmd": ["bsdtar", "-tf", "{f}"]},
    "docutils":  {"cmd": [sys.executable, "-c",
                          "import sys,docutils.core as c;"
                          "c.publish_string(open(sys.argv[1],'rb').read(),writer_name='html')",
                          "{f}"], "suffix": ".rst"},
}

FATAL = {signal.SIGSEGV: "SIGSEGV", signal.SIGABRT: "SIGABRT", signal.SIGBUS: "SIGBUS",
         signal.SIGFPE: "SIGFPE", signal.SIGILL: "SIGILL", getattr(signal, "SIGSYS", 31): "SIGSYS"}
SAN_RE = re.compile(r"(AddressSanitizer|UndefinedBehaviorSanitizer|LeakSanitizer|"
                    r"runtime error:|heap-buffer-overflow|stack-overflow|SUMMARY: \w*Sanitizer)")
# driver-wrapped crashes: the tool returns a normal rc but reports a crash in stderr
CRASH_RE = re.compile(r"(frontend command failed due to signal|internal compiler error|"
                      r"PLEASE submit a bug report|Segmentation fault|Illegal instruction|"
                      r"clang frontend command failed|cc1.*internal error|Assertion.*failed)")

def classify(rc, err):
    if rc is None:
        return ("HANG", "timeout")
    m = SAN_RE.search(err)
    if m:
        line = next((l for l in err.splitlines() if SAN_RE.search(l)), m.group(0))
        return ("SANITIZER", line.strip()[:160])
    m = CRASH_RE.search(err)
    if m:
        # signature: the error kind + the specific diagnostic if present
        key = next((l for l in err.splitlines() if "error:" in l or "internal" in l.lower()),
                   m.group(1))
        return ("COMPILER_CRASH", (m.group(1) + " :: " + key.strip())[:160])
    if rc < 0 and (-rc) in FATAL:
        # signature from last meaningful stderr line, else the signal name
        sig_line = ""
        for l in reversed(err.splitlines()):
            if l.strip():
                sig_line = l.strip()[:160]; break
        return (FATAL[-rc], sig_line or FATAL[-rc])
    return None

def run(args):
    gen = GENERATORS[args.gen]
    tgt = TARGETS[args.target]
    suffix = tgt.get("suffix", ".in")
    out = args.out; os.makedirs(os.path.join(out, "crashes"), exist_ok=True)
    rng = random.Random(args.seed)
    seen = {}                       # signature -> count
    # resume: load prior signatures
    for p in glob.glob(os.path.join(out, "crashes", "*.json")):
        try: seen[json.load(open(p))["sig"]] = 1
        except Exception: pass

    fpath = os.path.join(out, "cur_%d%s" % (os.getpid(), suffix))
    t0 = time.time(); n = 0; last = t0
    while time.time() - t0 < args.seconds:
        data = gen(rng)
        with open(fpath, "wb") as fh:
            fh.write(data)
        cmd = [c.replace("{f}", fpath) for c in tgt["cmd"]]
        try:
            pr = subprocess.run(cmd, capture_output=True, timeout=args.timeout)
            rc, err = pr.returncode, pr.stderr.decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            rc, err = None, ""
        n += 1
        verdict = classify(rc, err)
        if verdict:
            kind, detail = verdict
            sig = "%s|%s|%s" % (args.target, kind, hashlib.md5(detail.encode()).hexdigest()[:10])
            # name by SIGNATURE so parallel workers sharing <out>/crashes dedup
            safe = re.sub(r"[^A-Za-z0-9_.-]", "_", sig)
            base = os.path.join(out, "crashes", safe)
            if sig not in seen and not os.path.exists(base + ".json"):
                seen[sig] = 1
                with open(base + suffix, "wb") as fh:
                    fh.write(data)
                json.dump({"sig": sig, "target": args.target, "gen": args.gen,
                           "kind": kind, "detail": detail, "input_len": len(data),
                           "repro": base + suffix, "n_at_find": n},
                          open(base + ".json", "w"), indent=2)
                print("UNIQUE CRASH #%d  %s  %s  (len=%d)" % (len(seen), sig, detail[:80], len(data)),
                      flush=True)
        if time.time() - last > 30:
            print("... %s/%s: %d execs, %d unique crashes, %.0f exec/s"
                  % (args.target, args.gen, n, len(seen), n / (time.time() - t0)), flush=True)
            last = time.time()
    try: os.unlink(fpath)
    except OSError: pass
    print("DONE %s/%s: %d execs, %d unique crashes" % (args.target, args.gen, n, len(seen)), flush=True)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", required=True, choices=list(TARGETS))
    ap.add_argument("--gen", required=True, choices=list(GENERATORS))
    ap.add_argument("--seconds", type=float, default=600)
    ap.add_argument("--timeout", type=float, default=10)
    ap.add_argument("--out", default="runs/default")
    ap.add_argument("--seed", type=int, default=0)
    run(ap.parse_args())
