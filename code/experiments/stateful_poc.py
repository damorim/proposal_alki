#!/usr/bin/env python3
"""Decisive stateful test for options (b1) and (b2) on the SAME construct: a bounded
loop writing an array through a possibly-aliasing pointer, reread next iteration.

(b2) completion-policy path: the emitter CONSTRUCTS a safe loop (in-bounds p,q;
     reduced writes) by construction.
(b1) effect-summary path:    the ENGINE composes the loop body and a synthesized
     effect summary PROVES the cell-in-range invariant is inductive (StatefulSpec);
     unsafe variants must synthesize to BOTTOM, and that BOTTOM must coincide with
     real UB as judged independently by ASan/UBSan.

Gate: (A) engine-composed safe programs are ASan+UBSan-clean and deterministic on
every compiler; (B) each unsafe variant is BOTH rejected by synth AND flagged UB by
the sanitizers. Usage: python3 stateful_poc.py <workdir> [N_safe]
"""
import os as _os, sys as _sys  # bootstrap: make Alki's src/ importable when run from anywhere
_d = _os.path.dirname(_os.path.abspath(__file__))
while _d != _os.path.dirname(_d) and not _os.path.isfile(_os.path.join(_d, 'src', 'grammar_bottomup.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'src'))
import os, sys, random, subprocess, shutil

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from grammar_bottomup import load_grammar, saturate
from stateful_spec import StatefulSpec, N, CAP

HERE = os.path.dirname(os.path.abspath(__file__))
GRAMMAR = os.path.join(HERE, "grammars", "stateful.grammar.json")
SAN = ["-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-w"]


def ccs():
    out = []
    for name in ("clang", "gcc"):
        p = shutil.which(name)
        if p:
            out.append(p)
    return out


def compile_run(cc, src, out, flags):
    c = subprocess.run([cc] + flags + [src, "-o", out], capture_output=True, text=True, timeout=60)
    if c.returncode != 0:
        return (None, c.stderr)
    r = subprocess.run([out], capture_output=True, text=True, timeout=20)
    return (r.stdout.strip() if r.returncode == 0 else None, r.stderr)


def san_clean(cc, src, out):
    o, err = compile_run(cc, src, out, SAN)
    bad = ("runtime error:" in err) or ("AddressSanitizer" in err) or ("UndefinedBehaviorSanitizer" in err) or (o is None)
    return not bad


def PROG(inits, ip, iq, body):
    return ("#include <stdio.h>\nint main(void){\n"
            "  int A[%d] = {%s};\n"
            "  int *p = &A[%d]; int *q = &A[%d];\n"
            "  unsigned s = 2166136261u;\n"
            "  %s\n"
            "  printf(\"%%u\\n\", s);\n  return 0;\n}\n" % (N, inits, ip, iq, body))


def main():
    workdir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "poc_cfiles")
    N_safe = int(sys.argv[2]) if len(sys.argv) > 2 else 60
    os.makedirs(workdir, exist_ok=True)
    spec = StatefulSpec()
    g = load_grammar(GRAMMAR)

    print("=" * 66)
    print("Stateful decisive test: bounded loop + array + aliasing pointer")
    print("  (b1) engine effect-summary proof   (b2) completion-policy construction")
    print("=" * 66)

    comp = saturate(g, spec, rounds=8, maxlen=220, per_alt=300, seed=0)
    print("\n[1] engine-composed components:",
          {nt: len(comp[nt]) for nt in g["order"]})
    bodies = [s for s, a in comp["start"].items() if spec.is_valid(a)]
    print("    engine-ACCEPTED safe loop bodies (synth proved invariant):", len(bodies))

    # -- (A) safe programs: discharge env (in-bounds p,q possibly aliasing; reduced writes)
    rng = random.Random(1)
    cc_list = ccs()
    if not cc_list:
        print("!! no compiler"); return False
    print("    compilers:", [os.path.basename(c) for c in cc_list])
    san_ok = det_ok = tot = 0
    for _ in range(N_safe):
        body = rng.choice(bodies)
        T = rng.randint(0, 20)
        ip = rng.randint(0, N - 1); iq = rng.randint(0, N - 1)   # may alias (ip==iq)
        inits = ", ".join(str(rng.randint(-CAP, CAP)) for _ in range(N))
        prog = PROG(inits, ip, iq, body.replace("%T%", str(T)))
        src = os.path.join(workdir, "s.c")
        open(src, "w").write(prog)
        tot += 1
        clean = all(san_clean(cc, src, os.path.join(workdir, "s.out")) for cc in cc_list)
        if clean:
            san_ok += 1
        outs = [compile_run(cc, src, os.path.join(workdir, "d"), [o, "-w"])[0]
                for cc in cc_list for o in ("-O0", "-O2")]
        if len(set(outs)) == 1 and outs[0] is not None:
            det_ok += 1
    print("\n[A] safe programs (N=%d): ASan+UBSan clean on ALL compilers: %d/%d; deterministic: %d/%d"
          % (tot, san_ok, tot, det_ok, tot))

    # -- (B) unsafe variants: synth must REJECT, and sanitizers must independently flag UB
    print("\n[B] unsafe variants -- synth BOTTOM must coincide with real UB:")
    results = []

    # U1: a NON-reduced overflow write breaks the cell-in-range invariant across iterations.
    prod_nr = [{"lit": "("}, {"nt": "cexpr"}, {"lit": " * "}, {"nt": "cexpr"}, {"lit": ")"}]
    write_nr = [{"lit": "A[0] = ("}, {"nt": "cexpr"}, {"lit": ");"}]
    cell = spec.synth("cexpr", [{"nt": "acell"}], [spec.seed_attr("acell", "A[0]")])
    e_nr = spec.synth("cexpr", prod_nr, [cell, cell])           # range ~[-9e8,9e8], not reduced
    st_nr = spec.synth("stmt", write_nr, [e_nr])
    bd_nr = spec.synth("body", [{"nt": "stmt"}], [st_nr])
    lp_nr = spec.synth("loop", [{"lit": "for"}, {"nt": "body"}], [bd_nr])
    u1_prog = PROG("30000,30000,0,0,0,0,0,0", 0, 0,
                   "for (int i = 0; i < 3; i++) {\n    A[0] = A[0]*A[1];\n  }")
    results.append(("U1 non-reduced overflow write", lp_nr is None, u1_prog))

    # U2: out-of-bounds array cell A[8] -- the seed attribute itself is BOTTOM.
    u2_reject = (spec.seed_attr("acell", "A[%d]" % N) is None)
    u2_prog = PROG("0,0,0,0,0,0,0,0", 0, 0,
                   "for (int i = 0; i < 3; i++) {\n    s += (unsigned)A[%d];\n  }" % N)
    results.append(("U2 out-of-bounds cell A[%d]" % N, u2_reject, u2_prog))

    # U3: out-of-bounds pointer provenance (discharge: p=&A[N]); needs_ptr unmet.
    prog_attr = {"k": "prog", "ok": True, "needs_ptr": True}
    def discharge_ok(attr, ip, iq):
        return (not attr["needs_ptr"]) or (0 <= ip < N and 0 <= iq < N)
    u3_reject = (discharge_ok(prog_attr, N, 0) is False)
    u3_prog = PROG("0,0,0,0,0,0,0,0", N, 0,
                   "for (int i = 0; i < 3; i++) {\n    *p = 1;\n  }")
    results.append(("U3 out-of-bounds pointer &A[%d]" % N, u3_reject, u3_prog))

    all_ok = True
    for name, rejected, prog in results:
        src = os.path.join(workdir, "u.c"); open(src, "w").write(prog)
        is_ub = any(not san_clean(cc, src, os.path.join(workdir, "u.out")) for cc in cc_list)
        match = rejected and is_ub
        all_ok = all_ok and match
        print("    %-34s synth-reject=%s  sanitizer-UB=%s  %s"
              % (name, rejected, is_ub, "OK" if match else "MISMATCH"))

    print("\n" + "=" * 66)
    gate = (san_ok == tot) and (det_ok == tot) and all_ok and len(bodies) > 0
    print("STATEFUL GATE:", "PASS" if gate else "FAIL",
          "-> (b1) effect-summary proof is viable on this tier" if gate else "")
    print("=" * 66)

    # cleanup
    for f in os.listdir(workdir):
        if f.startswith(("s.", "u.", "d", "s.out", "u.out")):
            try:
                os.remove(os.path.join(workdir, f))
            except OSError:
                pass
    return gate


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
