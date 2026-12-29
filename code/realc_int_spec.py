#!/usr/bin/env python3
"""RealCInt: a LangSpec for the SAME generic bottom-up engine (grammar_bottomup.py),
proving it carries a RICHER attribute theory than scriptsize-C's scope bitmasks --
a C TYPE plus a VALUE-RANGE [lo,hi] per expression.

The synthesis rule computes the ACTUAL interval of each expression from its
children's intervals and the operator it READS FROM THE PRODUCTION, and returns
bottom (None) if the operation could overflow its result type BEFORE any reduction.
So UB-freedom is enforced by the attribute, not trusted to the grammar: a grammar
that dropped the `% 30001` reduction would be REJECTED here. Every value folds into
one unsigned FNV checksum (liveness: nothing is dead).

This is option (b) of the unification: real C as "the engine + a richer synthesis
rule + a completion policy," NOT a separate hand-written generator. The engine
builds the statement sequence (<stmts>); the completion policy only supplies the
fixed typed-variable environment, exactly as scriptsize-C's emitter discharges its
scope obligation.

SCOPE (documented, matching the soundness audit): x86-64 LP64, two's complement --
int 32-bit, long 64-bit, short 16-bit. `CAP*CAP < INT_MAX` is an x86-64 fact, not a
portable-C one; the overflow check below uses these widths explicitly.
"""
import random
from grammar_bottomup import LangSpec

CAP = 30000                                   # |every reduced value| <= CAP
REDMOD = CAP + 1                              # the `% 30001` modulus
VAR_TYPE = {"v0": "int", "v1": "int", "v2": "long", "v3": "short"}  # signed core

# x86-64 LP64 representable ranges (two's complement).
TYRANGE = {"int":  (-(2**31), 2**31 - 1),
           "long": (-(2**63), 2**63 - 1),
           "short": (-(2**15), 2**15 - 1)}


def _uac(t1, t2):
    """Usual arithmetic conversions, restricted to the signed int/long core:
    char/short promote to int; long dominates. The operation is performed in this
    (promoted) result type, so overflow is judged against this type's range."""
    if t1 == "long" or t2 == "long":
        return "long"
    return "int"


def _op_of(alt):
    """Read the operator and whether the production reduces (`% 30001`) from the
    production itself -- so the attribute reflects the actual string, not a guess."""
    lits = [s["lit"] for s in alt if "lit" in s]
    op = None
    for tok in (" + ", " - ", " * "):
        if tok in lits:                        # EXACT literal membership, not substring
            op = tok.strip()
    reduces = (") %% %d)" % REDMOD) in lits     # the exact reduction literal ") % 30001)"
    return op, reduces


def _combine(op, a, b):
    lo1, hi1 = a; lo2, hi2 = b
    if op == "+":
        return (lo1 + lo2, hi1 + hi2)
    if op == "-":
        return (lo1 - hi2, hi1 - lo2)
    if op == "*":
        corners = [lo1 * lo2, lo1 * hi2, hi1 * lo2, hi1 * hi2]
        return (min(corners), max(corners))
    return None


class RealCIntSpec(LangSpec):
    name = "real-c-int"

    # -- leaf attributes: a typed, in-range value --------------------------------
    def seed_attr(self, nt, text):
        if nt == "var":
            return (VAR_TYPE[text], -CAP, CAP)    # vars hold a reduced value in range
        if nt == "lit":
            v = int(text)
            return ("int", v, v)                  # integer literal: type int, exact range
        return None

    # -- synthesis rule: result type + ACTUAL range, bottom on possible overflow --
    def synth(self, nt, alt, kids):
        if nt == "start":                         # <start> ::= <stmts>
            return ("prog", kids[0][1])
        if nt == "stmts":
            if len(kids) == 1:
                return ("stmts", 1)
            return ("stmts", 1 + kids[1][1])      # <stmt> <stmts>
        if nt == "stmt":                          # the (unsigned) cast is always defined
            return ("stmt",)
        if nt == "expr":
            if len(kids) == 1:                    # expr -> var | lit (pass through)
                return kids[0]
            op, reduces = _op_of(alt)
            t = _uac(kids[0][0], kids[1][0])
            pre = _combine(op, (kids[0][1], kids[0][2]), (kids[1][1], kids[1][2]))
            if pre is None:
                return None
            tlo, thi = TYRANGE[t]
            if pre[0] < tlo or pre[1] > thi:      # the operation itself would overflow t
                return None                       # => BOTTOM (reject); UB-free is enforced here
            if reduces:                           # (pre) % REDMOD  in  [-(REDMOD-1), REDMOD-1]
                return (t, -(REDMOD - 1), REDMOD - 1)
            return (t, pre[0], pre[1])            # no reduction: carry the exact interval
        return None

    # -- completion predicate on a <start> attribute -----------------------------
    def is_valid(self, attr):
        return attr[0] == "prog" and attr[1] >= 1

    # -- TYPED store: components partitioned by C type ---------------------------
    def store_key(self, nt, attr):
        if nt == "expr":
            return ("expr", attr[0])              # (expr, ctype)
        return nt

    # -- completion policy: wrap an engine-built <stmts> body in a fixed env ------
    def emit(self, comp, n, seed=0, **kw):
        rng = random.Random(seed)
        bodies = [s for s, a in comp["start"].items() if self.is_valid(a)]
        out = []
        for _ in range(n):
            body = rng.choice(bodies)
            # init every var WITHIN its tracked [-CAP,CAP] so runtime values match the
            # synthesized ranges (short's full range exceeds CAP, so clamp to CAP).
            decls = "int v0=%d; int v1=%d; long v2=%d; short v3=%d;" % (
                rng.randint(-CAP, CAP), rng.randint(-CAP, CAP),
                rng.randint(-CAP, CAP), rng.randint(-CAP, CAP))
            out.append(
                "#include <stdio.h>\n"
                "int main(void){\n"
                "  %s\n"
                "  unsigned s = 2166136261u;\n"
                "  %s\n"
                "  printf(\"%%u\\n\", s);\n"
                "  return 0;\n"
                "}\n" % (decls, body))
        return out
