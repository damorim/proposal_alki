#!/usr/bin/env python3
"""
Interleaved-scoped generator: produces well-scoped scriptsize-C by generating the
real <statements> structure -- initialized + bare declarations interleaved with
statements and nested blocks at every scope, expressions over IN-SCOPE variables
(C1 by construction) with no per-scope redeclaration (C2).  Valid-by-construction
AND structurally diverse (the thing that broke the ~35% coverage plateau).

Tunables control structural diversity.  Still 100% valid, so it drops into the
DAG/extension memory model.
"""
import random

V = "abcdefghijklmnopqrstuvwxyz"

class Gen:
    def __init__(self, seed=1, p_decl=0.45, p_init=0.6, p_multidigit=0.2,
                 max_block=4, max_sum=2):
        self.rng = random.Random(seed)
        self.p_decl = p_decl; self.p_init = p_init; self.p_md = p_multidigit
        self.max_block = max_block; self.max_sum = max_sum

    def _int(self, d):
        r = self.rng
        if d <= 0 or r.random() > self.p_md:
            return str(r.randint(0, 9))
        return (str(r.randint(1, 9)) + str(r.randint(0, 9)) +
                self._int(d - 1) + str(r.randint(0, 9)))        # >=4 digits

    def _term(self, d, sc):
        r = self.rng; x = r.random()
        if d > 0 and x < 0.3:
            return "(" + self._expr(d - 1, sc) + ")"
        if sc and x < 0.65:
            return r.choice(sc)
        return self._int(d)

    def _sum(self, d, sc):
        r = self.rng; s = self._term(d, sc)
        for _ in range(r.randint(0, self.max_sum) if d > 0 else 0):
            s += r.choice("+-") + self._term(d - 1, sc)
        return s

    def _test(self, d, sc):
        if d > 0 and self.rng.random() < 0.4:
            return self._sum(d - 1, sc) + "<" + self._sum(d - 1, sc)
        return self._sum(d, sc)

    def _expr(self, d, sc):
        if sc and d > 0 and self.rng.random() < 0.3:
            return self.rng.choice(sc) + "=" + self._expr(d - 1, sc)
        return self._test(d, sc)

    def _stmt(self, d, sc):
        r = self.rng
        if d <= 0:
            return self._expr(0, sc) + ";"      # int-only when sc is empty (valid)
        x = r.random()
        if x < 0.15: return "if (" + self._expr(d-1, sc) + ")" + self._stmt(d-1, sc)
        if x < 0.25: return ("if (" + self._expr(d-1, sc) + ")" + self._stmt(d-1, sc)
                             + " else " + self._stmt(d-1, sc))
        if x < 0.38: return "while (" + self._expr(d-1, sc) + ")" + self._stmt(d-1, sc)
        if x < 0.48: return "do " + self._stmt(d-1, sc) + " while (" + self._expr(d-1, sc) + ");"
        if x < 0.62: return self._block(d-1, sc)
        if x < 0.95: return self._expr(d-1, sc) + ";"
        return ";"

    def _block(self, d, outer):
        r = self.rng; local = []; parts = []
        for _ in range(r.randint(1, self.max_block)):
            sc = outer + local
            if r.random() < self.p_decl:
                avail = [v for v in V if v not in local]
                if not avail:
                    continue
                v = r.choice(avail)
                if r.random() < self.p_init:
                    parts.append("int %s=%s;" % (v, self._expr(d, sc)))
                else:
                    parts.append("int %s;" % v)
                local.append(v)
            else:
                parts.append(self._stmt(d, sc) if sc else ";")
        return "{" + "".join(parts) + "}"

    def program(self, depth=5):
        # mostly a block; sometimes a bare top-level statement (int-only, valid)
        if self.rng.random() < 0.2:
            return self._stmt(depth, [])
        return self._block(depth, [])
