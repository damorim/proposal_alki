#!/usr/bin/env python3
"""RealCSpec: a LangSpec for the SAME generic bottom-up engine (grammar_bottomup.py),
extending RealCIntSpec from a typed-integer toy to a SUBSTANTIAL real-C fragment --
signed int/short/char, unsigned int, fixed-size ARRAYS, a by-value STRUCT, and GCC
unsigned VECTORS -- still valid, type-correct, and UNDEFINED-BEHAVIOR-FREE BY
CONSTRUCTION, all on the shared engine (Option (b) of the unification; see
realc_int_spec.py). It is the worked instance of the attribute-design protocol
(approach: provenance): constraint = well-defined execution; oracle = gcc & clang
accept + UBSan/ASan clean + a differential checksum for liveness.

UB-freedom is enforced in the attribute theory, not trusted to the grammar:

  * SIGNED (si): every value carries an int interval; a +/-/* reduces by `% 30001`
    so operands stay in [-30000, 30000]; since 30000*30000 < INT_MAX on x86-64 the
    operation cannot overflow int, and synth returns BOTTOM (rejects) if an interval
    ever could -- so no signed overflow. Narrow vars (short/char) promote to int.
  * UNSIGNED (ui) and VECTOR (vec, unsigned lanes): arithmetic is modular/defined
    wrap, so no operation is UB and none is rejected.
  * ARRAY access `arr[(unsigned)(idx) % 8]`: the modulo bounds the index to [0,8),
    so no out-of-bounds regardless of the (arbitrary) index expression.
  * STRUCT field `st.a|st.b|st.c`: reading a fully-initialized object is defined; the
    field's declared type and init range are its attribute.
  * The completion policy initializes every variable, array, struct, and vector, so
    there are no uninitialized reads; every value folds into one unsigned FNV
    checksum, so nothing is dead.

SCOPE (matches the soundness audit): x86-64 LP64, two's complement; int 32-bit.
`30000*30000 < INT_MAX` is an x86-64 fact used explicitly.
"""
import os as _os, sys as _sys  # bootstrap: make Alki's src/ importable when run from anywhere
_d = _os.path.dirname(_os.path.abspath(__file__))
while _d != _os.path.dirname(_d) and not _os.path.isfile(_os.path.join(_d, 'src', 'grammar_bottomup.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'src'))
import random
from grammar_bottomup import LangSpec

CAP = 30000                                    # |every reduced signed value| <= CAP
REDMOD = CAP + 1                               # the `% 30001` modulus
INT_LO, INT_HI = -(2**31), 2**31 - 1
UINT_HI = 2**32 - 1
ARR_N = 8                                      # arr size; index is `% 8`

# leaf ranges for the fixed environment the completion policy declares
SVAR = {"si0": (-CAP, CAP), "si1": (-CAP, CAP), "sh0": (-CAP, CAP), "ch0": (-128, 127)}
UVAR = {"ui0": (0, CAP), "ui1": (0, CAP)}
VVAR = {"vv0", "vv1"}
SFIELD = {"st.a": (-CAP, CAP), "st.b": (-CAP, CAP), "st.c": (-128, 127)}   # int a; short b; char c;


def _op_of(alt):
    lits = [s["lit"] for s in alt if "lit" in s]
    op = None
    for tok in (" + ", " - ", " * "):
        if tok in lits:
            op = tok.strip()
    return op


def _combine(op, a, b):
    lo1, hi1 = a; lo2, hi2 = b
    if op == "+":
        return (lo1 + lo2, hi1 + hi2)
    if op == "-":
        return (lo1 - hi2, hi1 - lo2)
    if op == "*":
        c = [lo1 * lo2, lo1 * hi2, hi1 * lo2, hi1 * hi2]
        return (min(c), max(c))
    return None


class RealCSpec(LangSpec):
    name = "real-c"

    # -- leaf attributes ---------------------------------------------------------
    def seed_attr(self, nt, text):
        if nt == "svar":
            lo, hi = SVAR[text]; return ("int", lo, hi)
        if nt == "slit":
            v = int(text); return ("int", v, v)
        if nt == "uvar":
            lo, hi = UVAR[text]; return ("unsigned", lo, hi)
        if nt == "ulit":
            v = int(text.rstrip("u")); return ("unsigned", v, v)
        if nt == "vvar":
            return ("vec",) if text in VVAR else None
        if nt == "si" and text in SFIELD:          # struct-field productions (pure literal)
            lo, hi = SFIELD[text]; return ("int", lo, hi)
        return None

    # -- synthesis rule ----------------------------------------------------------
    def synth(self, nt, alt, kids):
        if nt == "start":
            return ("prog", kids[0][1])
        if nt == "stmts":
            return ("stmts", 1 if len(kids) == 1 else 1 + kids[1][1])
        if nt == "stmt":
            return ("stmt",)

        if nt == "si":
            lits = [s["lit"] for s in alt if "lit" in s]
            if len(kids) == 1 and any(l.startswith("arr[") for l in lits):
                return ("int", -CAP, CAP)          # array element: a reduced int, index bounded by %8
            if len(kids) == 1:
                return kids[0]                     # si -> svar | slit (pass through)
            op = _op_of(alt)                       # binary: both children are int
            pre = _combine(op, (kids[0][1], kids[0][2]), (kids[1][1], kids[1][2]))
            if pre is None:
                return None
            if pre[0] < INT_LO or pre[1] > INT_HI: # the op itself would overflow int => BOTTOM
                return None
            return ("int", -(REDMOD - 1), REDMOD - 1)   # (...) % 30001

        if nt == "ui":
            if len(kids) == 1:
                return kids[0]                     # ui -> uvar | ulit
            return ("unsigned", 0, UINT_HI)        # unsigned +/* : defined wrap, never UB

        if nt == "vec":
            if len(kids) == 1:
                return kids[0]                     # vec -> vvar
            return ("vec",)                        # unsigned lanes: elementwise defined wrap
        return None

    def is_valid(self, attr):
        return attr[0] == "prog" and attr[1] >= 1

    def store_key(self, nt, attr):
        return nt                                  # si/ui/vec are already type-partitioned nonterminals

    # -- completion policy: supply the fixed, fully-initialized environment -------
    def emit(self, comp, n, seed=0, **kw):
        rng = random.Random(seed)
        bodies = [s for s, a in comp["start"].items() if self.is_valid(a)]
        if not bodies:
            return []
        out = []
        for _ in range(n):
            body = rng.choice(bodies)
            arr = ", ".join(str(rng.randint(-CAP, CAP)) for _ in range(ARR_N))
            vv = lambda: "{%s}" % ", ".join("%du" % rng.randint(0, CAP) for _ in range(4))
            env = (
                "  int arr[%d] = {%s};\n"
                "  struct S st = {%d, %d, %d};\n"
                "  int si0=%d, si1=%d; short sh0=%d; char ch0=%d;\n"
                "  unsigned ui0=%du, ui1=%du;\n"
                "  vec_t vv0 = %s, vv1 = %s;\n" % (
                    ARR_N, arr,
                    rng.randint(-CAP, CAP), rng.randint(-CAP, CAP), rng.randint(-128, 127),
                    rng.randint(-CAP, CAP), rng.randint(-CAP, CAP),
                    rng.randint(-CAP, CAP), rng.randint(-128, 127),
                    rng.randint(0, CAP), rng.randint(0, CAP),
                    vv(), vv()))
            out.append(
                "#include <stdio.h>\n"
                "typedef unsigned vec_t __attribute__((vector_size(16)));\n"
                "struct S { int a; short b; char c; };\n"
                "static unsigned vsum(vec_t v){ return v[0]+v[1]+v[2]+v[3]; }\n"
                "int main(void){\n"
                "%s"
                "  unsigned s = 2166136261u;\n"
                "  %s\n"
                "  printf(\"%%u\\n\", s);\n"
                "  return 0;\n"
                "}\n" % (env, body))
        return out


if __name__ == "__main__":
    import os, sys
    from grammar_bottomup import load_grammar, saturate
    gpath = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "grammars", "realc.grammar.json")
    spec = RealCSpec()
    g = load_grammar(gpath)
    comp = saturate(g, spec, maxlen=90, per_alt=400, seed=1)
    print("components per nonterminal:")
    for nt in g["order"]:
        print("  %-8s %d" % (nt, len(comp[nt])))
    progs = spec.emit(comp, int(sys.argv[2]) if len(sys.argv) > 2 else 3, seed=7)
    for p in progs:
        print("\n" + "=" * 60 + "\n" + p)
