#!/usr/bin/env python3
"""
Alki DIFFERENTIAL mode: UB-free, valid-by-construction C program generator for
WRONG-CODE (miscompilation) hunting via cross-compiler / cross-opt-level output
comparison.

This is NOT the ICE generator. ICEs are a saturated, reverse-engineered-from-known-
crashes class. Wrong-code bugs are a different, unsaturated class, found by a
different oracle: a deterministic program whose printed checksum MUST be identical
under every correct compiler and optimization level. Any disagreement is a
candidate miscompilation (filtered for UB with a sanitizer by the harness).

Design for UB-FREEDOM (the whole point -- a divergence is only a bug if the
program's behavior is well-defined):
  * UNSIGNED integers only (unsigned, unsigned long long): wraparound is DEFINED,
    so no signed-overflow UB from + - *.
  * division/modulo divisors forced nonzero: `/ (e | 1u)`.
  * shift counts masked to the operand width: `<< (e & 31)` / `& 63`.
  * every variable initialized at declaration: no uninitialized reads.
  * array indices masked into bounds: `a[e % N]`: no OOB.
  * NO pointers, NO floats, NO signed arithmetic in v1: the three richest UB
    sources are simply absent, so a divergence is a real wrong-code candidate.

Design for OPTIMIZER STRESS (where wrong-code bugs live):
  * bounded countable loops over arrays (vectorizer, unroller, loop-opt passes),
  * if/else inside loops (if-conversion, branch-opt),
  * long arithmetic chains (reassociation, strength reduction),
  * noinline helper functions (inlining / interprocedural).

The bottom-up valid-by-construction discipline (the paper's contribution) is what
makes every emitted program well-formed; this module adds the UB-freedom layer on
top so the programs are also well-DEFINED, which differential testing requires.
"""
import random, sys

U32 = "unsigned"
U64 = "unsigned long long"
UTYPES = [U32, U64]
MASK = {U32: "31", U64: "63"}
ONE  = {U32: "1u", U64: "1ull"}

class Scope:
    def __init__(self, rng):
        self.rng = rng
        self.vars = {U32: [], U64: []}   # type -> [names], all initialized
        self.arrays = []                 # (name, type, size)
        self.n = 0
    def fresh(self, p="v"):
        self.n += 1
        return "%s%d" % (p, self.n)
    def add(self, ty, name):
        self.vars[ty].append(name)
    def child(self):
        s = Scope(self.rng)
        s.vars = {t: list(v) for t, v in self.vars.items()}
        s.arrays = list(self.arrays); s.n = self.n
        return s

def lit(rng, ty):
    return "%d%s" % (rng.randint(0, 255), "u" if ty == U32 else "ull")

def gen_expr(sc, ty, depth=0):
    """A UB-free expression of unsigned type `ty`, composed bottom-up."""
    rng = sc.rng
    atoms = [lambda: lit(rng, ty)]
    for n in sc.vars[ty]:
        atoms.append(lambda n=n: n)
    # read another unsigned var of the other width, cast into ty (value-preserving mod 2^w, defined)
    other = U64 if ty == U32 else U32
    for n in sc.vars[other]:
        atoms.append(lambda n=n: "(%s)%s" % (ty, n))
    # array element, index masked into bounds -> no OOB
    same_arr = [a for a in sc.arrays if a[1] == ty]
    if same_arr and depth < 2:
        def sub():
            nm, _, sz = rng.choice(same_arr)
            return "%s[%s %% %du]" % (nm, gen_expr(sc, U32, depth + 2), sz)
        atoms.append(sub)
    if depth >= 3 or rng.random() < 0.42:
        return rng.choice(atoms)()
    r = rng.random()
    if r < 0.10:                                   # width truncation: mask to 8/16 bits, then widen
        nw = rng.choice(["unsigned char", "unsigned short"])
        return "(%s)(%s)(%s)" % (ty, nw, gen_expr(sc, ty, depth + 1))
    if r < 0.20:                                   # unary bitwise-not (defined for unsigned)
        return "(~%s)" % gen_expr(sc, ty, depth + 1)
    if r < 0.28:                                   # ternary
        cond = "%s %s %s" % (gen_expr(sc, ty, depth + 1),
                             rng.choice(["<", ">", "<=", ">=", "==", "!="]),
                             gen_expr(sc, ty, depth + 1))
        return "(%s ? %s : %s)" % (cond, gen_expr(sc, ty, depth + 1), gen_expr(sc, ty, depth + 1))
    op = rng.choice(["+", "-", "*", "&", "|", "^", "<<", ">>", "/", "%"])
    a = gen_expr(sc, ty, depth + 1)
    b = gen_expr(sc, ty, depth + 1)
    if op in ("<<", ">>"):                         # mask shift count into [0, width)
        return "(%s %s (%s & %s))" % (a, op, b, MASK[ty])
    if op in ("/", "%"):                           # force divisor nonzero
        return "(%s %s (%s | %s))" % (a, op, b, ONE[ty])
    return "(%s %s %s)" % (a, op, b)                # plain wraparound op (defined on unsigned)

def gen_assign(sc, out):
    ty = sc.rng.choice([t for t in UTYPES if sc.vars[t]])
    v = sc.rng.choice(sc.vars[ty])
    out.append("  %s = %s;" % (v, gen_expr(sc, ty)))

def gen_loop(sc, out, depth):
    """Bounded countable loop writing an array element each iteration (vectorizer bait)."""
    rng = sc.rng
    if not sc.arrays:
        return gen_assign(sc, out)
    nm, ty, sz = rng.choice(sc.arrays)
    i = sc.fresh("i")
    out.append("  for (unsigned %s = 0u; %s < %du; %s++) {" % (i, i, sz, i))
    body = sc.child(); body.add(U32, i)
    # write a[i] from a UB-free expr; maybe read neighbor a[(i+1)%sz]
    rhs = gen_expr(body, ty, 1)
    out.append("    %s[%s] = %s;" % (nm, i, rhs))
    if rng.random() < 0.5:
        out.append("    %s[%s] = %s[%s] + %s[(%s + 1u) %% %du];" % (nm, i, nm, i, nm, i, sz))
    out.append("  }")

def gen_reduction(sc, out, depth):
    """acc = acc OP f(a[i]) over an array -> stresses vectorizer reductions & reassociation.
    Reductions are a classic real wrong-code class (associativity under -O3)."""
    rng = sc.rng
    if not sc.arrays:
        return gen_assign(sc, out)
    nm, ty, sz = rng.choice(sc.arrays)
    acc = rng.choice(sc.vars[ty]) if sc.vars[ty] else None
    if acc is None:
        return gen_assign(sc, out)
    i = sc.fresh("r")
    op = rng.choice(["+", "*", "^", "|", "&"])     # all associative/defined on unsigned
    out.append("  for (unsigned %s = 0u; %s < %du; %s++)" % (i, i, sz, i))
    body = sc.child(); body.add(U32, i)
    out.append("    %s = %s %s %s[%s];" % (acc, acc, op, nm, i))

def gen_cond_reduction(sc, out, depth):
    """Predicated reduction: acc updated only when a per-element condition holds.
    Masked/predicated reductions are a known wrong-code hotspot for vectorizers."""
    rng = sc.rng
    if not sc.arrays:
        return gen_assign(sc, out)
    nm, ty, sz = rng.choice(sc.arrays)
    if not sc.vars[ty]:
        return gen_assign(sc, out)
    acc = rng.choice(sc.vars[ty])
    suf = "ull" if ty == U64 else "u"
    i = sc.fresh("c")
    cmp = rng.choice(["<", ">"])
    op = rng.choice(["+", "^", "|"])
    thr = rng.randint(1, 200)
    out.append("  for (unsigned %s = 0u; %s < %du; %s++)" % (i, i, sz, i))
    out.append("    if (%s[%s] %s %s%s) %s = %s %s %s[%s];" % (nm, i, cmp, thr, suf, acc, acc, op, nm, i))
    # second form: write-back into the array under predicate (store-if)
    if rng.random() < 0.5:
        thr = rng.randint(1, 200)
        out.append("  for (unsigned %s = 0u; %s < %du; %s++)" % (i, i, sz, i))
        out.append("    %s[%s] = (%s[%s] > %su) ? (%s[%s] - %su) : %s[%s];" % (nm, i, nm, i, thr, nm, i, thr, nm, i))

def gen_nested(sc, out, depth):
    """Nested countable loops over an array -> loop interchange / collapse / nest opts."""
    rng = sc.rng
    cand = [a for a in sc.arrays if a[2] >= 16]
    if not cand:
        return gen_assign(sc, out)
    nm, ty, sz = rng.choice(cand)
    w = 4 if sz % 4 == 0 else 2
    h = sz // w
    i = sc.fresh("y"); j = sc.fresh("x")
    body = sc.child(); body.add(U32, i); body.add(U32, j)
    rhs = gen_expr(body, ty, 2)
    out.append("  for (unsigned %s = 0u; %s < %du; %s++)" % (i, i, h, i))
    out.append("    for (unsigned %s = 0u; %s < %du; %s++)" % (j, j, w, j))
    out.append("      %s[%s * %du + %s] = %s;" % (nm, i, w, j, rhs))

def gen_if(sc, out, depth, branch=False):
    rng = sc.rng
    ty = rng.choice(UTYPES)
    cond = "%s %s %s" % (gen_expr(sc, ty), rng.choice(["<", ">", "<=", ">=", "==", "!="]), gen_expr(sc, ty))
    sub = gen_stmt_branch if branch else gen_stmt      # enrich: read-modify-only inside the branch
    out.append("  if (%s) {" % cond)
    sub(sc.child(), out, depth + 1)
    out.append("  } else {")
    sub(sc.child(), out, depth + 1)
    out.append("  }")

def gen_stmt(sc, out, depth=0):
    if depth >= 3:
        return gen_assign(sc, out)
    r = sc.rng.random()
    if r < 0.32:
        gen_assign(sc, out)
    elif r < 0.52:
        gen_loop(sc, out, depth)
    elif r < 0.62:
        gen_reduction(sc, out, depth)
    elif r < 0.74:
        gen_cond_reduction(sc, out, depth)
    elif r < 0.86:
        gen_nested(sc, out, depth)
    else:
        gen_if(sc, out, depth)

HELPER_TMPL = """__attribute__((noinline)) static %s %s(%s a, %s b) {
%s
  return %s;
}"""

def gen_helper(rng, idx):
    """A pure UB-free helper: stresses inlining / interprocedural opts."""
    ty = rng.choice(UTYPES)
    fn = "h%d" % idx
    sc = Scope(rng); sc.add(ty, "a"); sc.add(ty, "b")
    body = []
    t = sc.fresh("t")
    body.append("  %s %s = %s;" % (ty, t, gen_expr(sc, ty)))  # init BEFORE t is in scope
    sc.add(ty, t)                                              # now t may be read (initialized)
    for _ in range(rng.randint(1, 3)):
        body.append("  %s = %s;" % (t, gen_expr(sc, ty)))
    decl = HELPER_TMPL % (ty, fn, ty, ty, "\n".join(body), t)
    return fn, ty, decl

# ---- enriched-mode helpers (used only when enrich=True) --------------------
STYPES = ["int", "long long"]
SMASK = {"int": "0x7fff", "long long": "0x3fffffff"}   # operands <= mask => +,-,* stay in range
SCENTER = {"int": "0x4000", "long long": "0x20000000"} # subtract to center on zero (span negatives, no overflow)
INL = "static %s %s(%s a, %s b) {\n%s\n  return %s;\n}"
NOINL = "__attribute__((noinline)) static %s %s(%s a, %s b) {\n%s\n  return %s;\n}"

def smasked(ty, e):
    # mask via unsigned (no implementation-defined signed bitops), then center on zero so the
    # value spans negatives -- exercising sign-extension, arithmetic shift, negative codegen --
    # while staying small enough that +,-,* cannot overflow.
    uty = "unsigned" if ty == "int" else "unsigned long long"
    return "((%s)((%s)(%s) & %s) - %s)" % (ty, uty, e, SMASK[ty], SCENTER[ty])

def gen_sexpr(sc, ty, depth=0):
    """UB-free SIGNED expression: every returned value remasked to <= SMASK, so any
    parent op has operands <= mask (a+b <= 2*mask, a*b <= mask^2): no signed overflow."""
    rng = sc.rng
    if depth >= 2 or rng.random() < 0.5:
        opts = [lambda: smasked(ty, gen_expr(sc, U32, 2))]
        for n in sc.svars[ty]:
            opts.append(lambda n=n: smasked(ty, n))
        return rng.choice(opts)()
    inner = "(%s %s %s)" % (gen_sexpr(sc, ty, depth + 1), rng.choice(["+", "-", "*"]),
                            gen_sexpr(sc, ty, depth + 1))
    return smasked(ty, inner)

def gen_helper_cg(rng, idx, prior):
    """Helper h{idx} whose RETURN depends on every call result. Each statement is a LIVE
    update t = t OP (...); calls to earlier helpers are folded INTO t and carry t forward as
    an argument, so no call result is overwritten/dead-code-eliminated before the return."""
    ty = rng.choice(UTYPES)
    fn = "h%d" % idx
    sc = Scope(rng); sc.add(ty, "a"); sc.add(ty, "b")
    body = []
    t = sc.fresh("t")
    body.append("  %s %s = a;" % (ty, t))              # seed from the carried argument `a` so the
    sc.add(ty, t)                                       # caller's live value is always read (never ignored)
    for _ in range(rng.randint(2, 4)):
        if prior and rng.random() < 0.6:               # call earlier helper, carrying t forward, fold into t
            pn, pty = rng.choice(prior)
            call = "%s((%s)%s, %s)" % (pn, pty, t, gen_expr(sc, pty))
            body.append("  %s = %s + (%s)(%s);" % (t, t, ty, call))
        else:                                          # ordinary step that still READS t
            op = rng.choice(["+", "-", "*", "^", "|"])
            body.append("  %s = %s %s (%s);" % (t, t, op, gen_expr(sc, ty)))
    tmpl = NOINL if rng.random() < 0.5 else INL        # mix: inlining chains + IPA-without-inlining
    return fn, ty, tmpl % (ty, fn, ty, ty, "\n".join(body), t)

def gen_ptr_stmt(sc, out):
    """UB-free pointer: type-matched, in-bounds; write then read back."""
    if not sc.arrays:
        return
    nm, ty, sz = sc.rng.choice(sc.arrays)
    p = sc.fresh("pp")
    out.append("  %s *%s = &%s[(%s) %% %du];" % (ty, p, nm, gen_expr(sc, U32, 2), sz))
    out.append("  *%s = %s;" % (p, gen_expr(sc, ty, 1)))
    if sc.vars[ty]:
        out.append("  %s = *%s;" % (sc.rng.choice(sc.vars[ty]), p))

def gen_signed_stmt(sc, out):
    ty = sc.rng.choice(STYPES)
    if not sc.svars[ty]:
        return
    out.append("  %s = %s;" % (sc.rng.choice(sc.svars[ty]), gen_sexpr(sc, ty)))

def gen_rtreduce(sc, out):
    """Scalar reduction with a RUNTIME, array-size-INDEPENDENT trip count (seed %% 4096u: large
    and opaque, not bounded to array size) and a loop-carried dependency on the accumulator.
    The reduction is associative on unsigned (+ ^ | *), so the vectorizer must REASSOCIATE to
    vectorize it -- exactly where reduction/vectorizer wrong-code lives. The accumulator is a
    live scalar folded into the checksum, so it reaches the observable regardless of any later
    array overwrite. UB-free (unsigned wraparound; index masked in-bounds). Runtime only."""
    ty = sc.rng.choice(UTYPES)
    acc = sc.fresh("rt")                                # FRESH dedicated accumulator: nothing else
    suf = "u" if ty == U32 else "ull"                   # ever writes it, so it cannot be clobbered
    out.append("  %s %s = %d%s + seed;" % (ty, acc, sc.rng.randint(1, 9999), suf))
    i = sc.fresh("rr")
    op = sc.rng.choice(["+", "^"])                      # +/^ only (| & saturate; * collapses to 0)
    mul = sc.rng.choice(["2654435761u", "40503u", "3u"])
    # trip >= 97 so even small harness seeds enter the vector body; stride-1 affine body
    out.append("  for (unsigned %s = 0u; %s < (seed %% 4096u) + 97u; %s++) %s = %s %s (%s)(%s * %s + seed);"
               % (i, i, i, acc, acc, op, ty, i, mul))
    sc.accs.append(acc)                                 # folded into csum directly -> always observed

def gen_prefix(sc, out):
    """Prefix recurrence a[i] = a[i] op a[i-1]: a loop-CARRIED dependency (not embarrassingly
    parallel), which is what vectorizer/unroller wrong-code actually requires. UB-free
    (i starts at 1 so a[i-1] is in bounds; unsigned ops only)."""
    nm, ty, sz = max(sc.arrays, key=lambda a: a[2])
    i = sc.fresh("pf")
    op = sc.rng.choice(["+", "^"])
    out.append("  for (unsigned %s = 1u; %s < %du; %s++) %s[%s] = %s[%s] %s (%s[%s - 1u] + %s);"
               % (i, i, sz, i, nm, i, nm, i, op, nm, i, i))

def gen_loop_rm(sc, out, depth):
    """Read-modify array loop a[i] = a[i] op rhs -> NEVER a dead full overwrite (the old value is
    always read), so the loop's result reaches the checksum. UB-free (unsigned)."""
    rng = sc.rng
    if not sc.arrays:
        return gen_assign(sc, out)
    nm, ty, sz = rng.choice(sc.arrays)
    i = sc.fresh("i")
    body = sc.child(); body.add(U32, i)
    out.append("  for (unsigned %s = 0u; %s < %du; ++%s) %s[%s] = %s[%s] %s ((%s) + %s + 1u);"
               % (i, i, sz, i, nm, i, nm, i, rng.choice(["+", "-", "^"]), gen_expr(body, ty, 1), i))

def gen_nested_rm(sc, out, depth):
    """Read-modify nested loop a[idx] = a[idx] op rhs -> no dead full overwrite. UB-free."""
    rng = sc.rng
    cand = [a for a in sc.arrays if a[2] >= 16]
    if not cand:
        return gen_assign(sc, out)
    nm, ty, sz = rng.choice(cand)
    w = 4 if sz % 4 == 0 else 2
    h = sz // w
    i = sc.fresh("y"); j = sc.fresh("x")
    body = sc.child(); body.add(U32, i); body.add(U32, j)
    out.append("  for (unsigned %s = 0u; %s < %du; %s++)" % (i, i, h, i))
    out.append("    for (unsigned %s = 0u; %s < %du; %s++) %s[%s * %du + %s] = %s[%s * %du + %s] %s ((%s) + %s + %s + 1u);"
               % (j, j, w, j, nm, i, w, j, nm, i, w, j, rng.choice(["+", "^"]), gen_expr(body, ty, 2), i, j))

def gen_reduction_acc(sc, out):
    """Scalar reduction into a FRESH dedicated accumulator (folded into csum via sc.accs, so
    nothing can clobber it before it is observed) over a full array with a non-saturating,
    non-collapsing op (+ or ^). Associative -> vectorizer reassociation stress; always observable."""
    if not sc.arrays:
        return gen_assign(sc, out)
    nm, ty, sz = sc.rng.choice(sc.arrays)
    acc = sc.fresh("ra"); suf = "u" if ty == U32 else "ull"
    out.append("  %s %s = %d%s;" % (ty, acc, sc.rng.randint(1, 999), suf))
    i = sc.fresh("r"); op = sc.rng.choice(["+", "^"])
    out.append("  for (unsigned %s = 0u; %s < %du; %s++) %s = %s %s %s[%s];"
               % (i, i, sz, i, acc, acc, op, nm, i))
    sc.accs.append(acc)

def gen_cond_reduction_acc(sc, out):
    """Predicated reduction into a fresh dedicated accumulator. The predicate compares two array
    elements (a[i] > a[(i+off)%sz]) so it genuinely fires ~half the time regardless of value
    magnitude -> real if-conversion / masked-vectorization stress; always observable. UB-free."""
    if not sc.arrays:
        return gen_assign(sc, out)
    nm, ty, sz = sc.rng.choice(sc.arrays)
    acc = sc.fresh("ca"); suf = "u" if ty == U32 else "ull"
    out.append("  %s %s = 0%s;" % (ty, acc, suf))
    i = sc.fresh("c"); op = sc.rng.choice(["+", "^"]); off = sc.rng.randint(1, sz - 1)
    out.append("  for (unsigned %s = 0u; %s < %du; %s++) if (%s[%s] > %s[(%s + %du) %% %du]) %s = %s %s %s[%s];"
               % (i, i, sz, i, nm, i, nm, i, off, sz, acc, acc, op, nm, i))
    sc.accs.append(acc)

def gen_stmt_enrich(sc, out, depth=0):
    """Like gen_stmt, but every array write is read-modify AND every reduction writes a FRESH
    dedicated accumulator folded into csum, so no optimizer-stress construct is dead-on-arrival."""
    if depth >= 3:
        return gen_assign(sc, out)
    r = sc.rng.random()
    if r < 0.26:
        gen_assign(sc, out)
    elif r < 0.44:
        gen_loop_rm(sc, out, depth)
    elif r < 0.62:
        gen_reduction_acc(sc, out)
    elif r < 0.80:
        gen_cond_reduction_acc(sc, out)
    elif r < 0.90:
        gen_nested_rm(sc, out, depth)
    else:
        gen_if(sc, out, depth, branch=True)

def gen_stmt_branch(sc, out, depth=0):
    """Statements safe INSIDE an if-branch: read-modify array writes and assignments only (no
    dedicated-accumulator declarations, which must be function-scope to reach csum; no legacy
    full-overwrite). All writes target in-scope arrays/vars that csum already folds, so nothing
    inside a branch is a dead store."""
    if depth >= 3:
        return gen_assign(sc, out)
    r = sc.rng.random()
    if r < 0.40:
        gen_assign(sc, out)
    elif r < 0.70:
        gen_loop_rm(sc, out, depth)
    elif r < 0.90:
        gen_nested_rm(sc, out, depth)
    else:
        gen_if(sc, out, depth, branch=True)

def gen_switch_stmt(sc, out):
    """switch on a runtime value -> jump-table / branch codegen; each case updates live state."""
    tv = next((sc.rng.choice(sc.vars[t]) for t in UTYPES if sc.vars[t]), None)
    if tv is None:
        return
    out.append("  switch (%s %% 4u) {" % tv)
    for cse in range(sc.rng.randint(2, 4)):
        ty = sc.rng.choice([t for t in UTYPES if sc.vars[t]])
        x = sc.rng.choice(sc.vars[ty])
        out.append("    case %du: %s = %s %s (%s); break;"
                   % (cse, x, x, sc.rng.choice(["+", "-", "*", "^"]), gen_expr(sc, ty)))
    out.append("    default: break; }")

def gen_alias_stmt(sc, out):
    """Two in-bounds pointers into the SAME array at overlapping offsets (fully defined) ->
    stresses alias analysis / TBAA without introducing UB."""
    cand = [a for a in sc.arrays if a[2] >= 16]
    if not cand:
        return
    nm, ty, sz = sc.rng.choice(cand)
    p = sc.fresh("pa"); qq = sc.fresh("pb"); i = sc.fresh("wi")
    out.append("  %s *%s = %s; %s *%s = %s + 1;" % (ty, p, nm, ty, qq, nm))
    out.append("  for (unsigned %s = 0u; %s < %du; %s++) %s[%s] = %s[%s] + %s[%s];"
               % (i, i, sz - 1, i, p, i, qq, i, p, i))

def gen_call_arg(sc, ty):
    """A helper argument that carries a SIGNED value or an array (pointer-loaded) value ACROSS
    the call, so the new type/memory features interact with the call graph rather than sit in
    separate statements."""
    rng = sc.rng; r = rng.random()
    sty = "int" if ty == U32 else "long long"
    if r < 0.34 and sc.svars[sty]:
        return "(%s)(%s & %s)" % (ty, rng.choice(sc.svars[sty]), SMASK[sty])
    same = [a for a in sc.arrays if a[1] == ty]
    if r < 0.67 and same:
        nm, _, sz = rng.choice(same)
        return "%s[(%s) %% %du]" % (nm, gen_expr(sc, U32, 2), sz)
    return gen_expr(sc, ty)

def gen_program(rng, seed, runtime=False, enrich=False):
    """Differential generator. DEFAULT (runtime=False, enrich=False) reproduces the
    published baked campaign byte-for-byte. runtime=True adds an argc-derived seed so the
    computation is not compile-time constant-foldable (clean A/B: same structure, seed
    only). enrich=True adds an interprocedural call graph, signed (masked, UB-free)
    arithmetic, controlled in-bounds pointers, and a real parenthesised array hash."""
    if enrich:
        hinfo = []
        for i in range(rng.randint(2, 4)):
            hinfo.append(gen_helper_cg(rng, i, [(n, t) for n, t, _ in hinfo]))
    else:
        nh = rng.randint(1, 3)
        hinfo = [gen_helper(rng, i) for i in range(nh)]
    helpers = [d for _, _, d in hinfo]

    sc = Scope(rng)
    sc.svars = {"int": [], "long long": []}
    sc.accs = []                                    # dedicated reduction accumulators: folded into
    decls = []                                      # csum, never targeted by other statements (clobber-proof)
    for _ in range(rng.randint(3, 6)):
        ty = rng.choice(UTYPES)
        v = sc.fresh()
        base = rng.randint(1, 10000)
        sfx = (" + seed" if ty == U32 else " + seed64") if runtime else ""
        decls.append("  %s %s = %su%s;" % (ty, v, base, sfx) if ty == U32
                     else "  %s %s = %sull%s;" % (ty, v, base, sfx))
        sc.add(ty, v)
    if enrich:
        for _ in range(rng.randint(2, 3)):
            ty = rng.choice(STYPES)
            v = sc.fresh("s")
            sd = " + seed" if runtime else ""
            decls.append("  %s %s = (%s)((%su%s) & %s) - %s;" % (ty, v, ty, rng.randint(1, 10000), sd, SMASK[ty], SCENTER[ty]))
            sc.svars[ty].append(v)
    narr = rng.randint(1, 3)
    prologue = []
    for _ in range(narr):
        ty = rng.choice(UTYPES)
        sz = rng.choice([65, 100, 127, 200, 251]) if enrich else rng.choice([8, 16, 32, 64])
        nm = sc.fresh("a")
        decls.append("  %s %s[%d];" % (ty, nm, sz))
        sc.arrays.append((nm, ty, sz))
        ii = sc.fresh("p")
        inc = "+ 1u" if ty == U32 else "+ 1ull"
        sd = (" + seed" if ty == U32 else " + seed64") if runtime else ""
        if enrich:
            prologue.append("  for (unsigned %s = 0u; %s < %du; %s++) %s[%s] = (%s %s%s) * 2654435761u %% 1000003u;"
                            % (ii, ii, sz, ii, nm, ii, ii, inc, sd))
        else:
            prologue.append("  for (unsigned %s = 0u; %s < %du; %s++) %s[%s] = %s%s %s * 2654435761u %% 1000003u;"
                            % (ii, ii, sz, ii, nm, ii, ii, sd, inc))

    body = []
    if enrich:
        for _ in range(rng.randint(8, 16)):
            r = rng.random()
            if r < 0.34:
                gen_stmt_enrich(sc, body)              # read-modify stmts (no dead overwrites)
            elif r < 0.46:
                gen_ptr_stmt(sc, body)
            elif r < 0.56:
                gen_signed_stmt(sc, body)
            elif r < 0.62:
                gen_alias_stmt(sc, body)               # defined same-array aliasing (TBAA stress)
            elif r < 0.70:
                gen_switch_stmt(sc, body)              # control-flow variety (jump table/branches)
            elif r < 0.78:
                gen_prefix(sc, body)                   # loop-CARRIED prefix recurrence over array
            elif runtime and r < 0.90:
                gen_rtreduce(sc, body)                 # runtime-trip associative reduction -> scalar -> csum
            elif runtime:
                gen_prefix(sc, body)
            else:
                gen_stmt_enrich(sc, body)
            if hinfo and rng.random() < 0.5:
                fn, hty, _ = rng.choice(hinfo)
                tgt = [v for v in sc.vars[hty]]
                if tgt:
                    x = rng.choice(tgt)                 # x read as arg a; result captured in a fresh sink
                    sink = sc.fresh("hs")               # (clobber-proof, folded into csum) so the call is observable
                    body.append("  %s %s = %s(%s, %s);" % (hty, sink, fn, x, gen_call_arg(sc, hty)))
                    sc.accs.append(sink)
    else:
        nst = rng.randint(6, 14)
        for _ in range(nst):
            gen_stmt(sc, body)
            if hinfo and rng.random() < 0.35:
                fn, hty, _ = rng.choice(hinfo)
                tgt = [v for v in sc.vars[hty]]
                if tgt:
                    x = rng.choice(tgt)
                    body.append("  %s = %s(%s, %s);" % (x, fn, x, gen_expr(sc, hty)))

    csum = []
    csum.append("  unsigned long long csum = 0ull;")
    for ty in UTYPES:
        for v in sc.vars[ty]:
            csum.append("  csum = csum * 1000003ull + (unsigned long long)%s;" % v)
    for ty in STYPES:
        for v in sc.svars[ty]:
            csum.append("  csum = csum * 1000003ull + (unsigned long long)(%s);" % v)
    for v in sc.accs:
        csum.append("  csum = csum * 1000003ull + (unsigned long long)%s;" % v)
    for nm, ty, sz in sc.arrays:
        k = sc.fresh("k")
        csum.append("  for (unsigned %s = 0u; %s < %du; %s++) csum = csum * 1000003ull + (unsigned long long)%s[%s];"
                    % (k, k, sz, k, nm, k))

    prog = []
    prog.append("#include <stdio.h>")
    if runtime:
        prog.append("#include <stdlib.h>")
    prog.append("")
    prog.extend(helpers)
    prog.append("")
    if runtime:
        # WIDE runtime seed read from argv[1] (default 1). Drives data AND loop trip counts over a
        # large range so runtime loops actually run into the vectorized/unrolled regime -- not the
        # 1..3 range that argc gave, which kept vector bodies off the executed path.
        prog.append("int main(int argc, char **argv) {")
        prog.append("  unsigned seed = argc > 1 ? (unsigned)strtoul(argv[1], 0, 10) : 1u;")
        prog.append("  unsigned long long seed64 = (unsigned long long)seed;")
    else:
        prog.append("int main(void) {")
    prog.extend(decls)
    prog.extend(prologue)
    prog.extend(body)
    prog.extend(csum)
    prog.append('  printf("%llu\\n", csum);')
    prog.append("  return 0;")
    prog.append("}")
    return "\n".join(prog)

if __name__ == "__main__":
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    runtime = "rt" in sys.argv
    enrich = "enrich" in sys.argv
    print(gen_program(random.Random(seed), seed, runtime=runtime, enrich=enrich))
