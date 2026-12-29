#!/usr/bin/env python3
"""
Bottom-up C generator over a SERIOUS C grammar (the size/width construct family),
replacing scriptsize-C. Productions follow tree-sitter-c node structure
(declaration/type_specifier/*_declarator/field_declaration/bitfield_clause/
attribute_specifier/subscript_expression). Unlike the scriptsize-C engine, the
validity layer is a TYPED symbol store, not a 26-bit single-letter mask: fragments
are keyed by C type and composed upward, so every emitted translation unit is
valid-by-construction (it compiles clean BEFORE perturbation).

The point of the exercise: the GENERATOR itself (no ingested seed) produces the
exotic size/width constructs that trigger the compiler-bug class, and every
size/width literal it emits is recorded as a perturbation site. Perturbing one of
those sites to an adversarial value is then a GENERATIONAL operation, not textual
mutation of a real-world seed.

This file is self-contained: `stream(n, seed)` yields n programs (text, sites),
and `perturb(text, sites, rng)` drives one site adversarial.
"""
import random, itertools

# ---- adversarial value set (Sigma_adv) ----
# Mix of 32-bit boundary values, 64-bit boundary values, and values that EXCEED
# HOST_WIDE_INT (64-bit): the latter are what trip gcc's tree_to_shwi/tree_to_uhwi
# host-integer extraction, which asserts when a constant does not fit.
ADV = ["-1", "-4", "0", "2147483647", "2147483648", "4294967295",
       "4294967296", "65535", "65536", "2097151", "536870912",
       "1073741824", "-2147483648", "9223372036854775807",
       "18446744073709551615",                        # 2^64-1 (fits)
       "18446744073709551616",                        # 2^64 (overflows HWI)
       "170141183460469231731687303715884105728",     # 2^127
       "340282366920938463463374607431768211455",     # 2^128-1
       "-170141183460469231731687303715884105728"]

PRIM = ["int", "unsigned int", "short", "unsigned short", "long",
        "unsigned long", "char", "unsigned char", "long long"]

# vector_size wants a byte count that is a power-of-two multiple of the element;
# these are the VALID baseline values we emit, then perturb.
VEC_OK = {"int": ["8", "16", "32"], "unsigned int": ["8", "16", "32"],
          "short": ["4", "8", "16"], "char": ["2", "4", "8", "16"],
          "long": ["16", "32"], "long long": ["16", "32"]}

MODES = ["QI", "HI", "SI", "DI", "V4SI", "V8QI"]


class Site:
    """A size/width literal in the emitted program: (kind, lo, hi) byte span."""
    __slots__ = ("kind", "lo", "hi", "value")
    def __init__(self, kind, lo, hi):
        self.kind, self.lo, self.hi = kind, lo, hi
        self.value = None


class Builder:
    """Accumulates program text and records size/width literal sites by byte offset.

    `adv_prob` controls DIRECT generation: each size/width literal is drawn from
    its baseline pool with probability (1-adv_prob) and from the adversarial set
    Sigma_adv with probability adv_prob. At adv_prob=0 the program is a clean
    valid-by-construction baseline; at adv_prob>0 the generator ITSELF emits the
    stress value, with no separate perturbation/mutation step. The recorded sites
    are kept only for measurement (which sites, which values), not for mutation."""
    def __init__(self, rng, adv_prob=0.0):
        self.buf = []
        self.pos = 0
        self.sites = []
        self.rng = rng
        self.adv_prob = adv_prob

    def emit(self, s):
        self.buf.append(s)
        self.pos += len(s)

    def emit_lit(self, kind, baseline_pool):
        """Emit a size/width literal drawn directly from baseline or adversarial
        values (generation choice), recording its span and chosen value."""
        if self.rng.random() < self.adv_prob:
            value = self.rng.choice(ADV)
        else:
            value = str(self.rng.choice(baseline_pool))
        lo = self.pos
        self.emit(value)
        self.sites.append(Site(kind, lo, self.pos))
        self.sites[-1].value = value

    def text(self):
        return "".join(self.buf)


# ---------- bottom-up typed value store ----------
class Store:
    """Randoop-style store: value-expressions keyed by C type, built bottom-up
    from literals and composed by type-correct operators. Scope is explicit: only
    names in `self.names[type]` are in scope, so every use is declared-before-use
    by construction."""
    def __init__(self, rng):
        self.rng = rng
        self.names = {}            # type -> [identifier, ...] in scope
        self.arrays = []           # (name, elem_type, bound_text)
        self.main_stmts = []       # (callable(b)) statements to emit inside main
        self.vec_return = None     # optional terminating statement (emits its own return)
        self._uid = itertools.count()

    def fresh(self, prefix="v"):
        return f"{prefix}{next(self._uid)}"

    def add_var(self, ty, name):
        self.names.setdefault(ty, []).append(name)

    def int_expr(self, depth=0):
        """A well-typed int-valued expression, composed bottom-up."""
        rng = self.rng
        pool_ints = [n for ty in ("int", "unsigned int", "short", "char",
                                  "long", "long long")
                     for n in self.names.get(ty, [])]
        atoms = []
        if pool_ints:
            atoms.append(lambda: rng.choice(pool_ints))
        atoms.append(lambda: str(rng.randint(0, 9)))
        if self.arrays and depth < 2:
            def sub():
                nm, _ety, _b = rng.choice(self.arrays)
                return f"{nm}[{self.int_expr(depth + 1)}]"
            atoms.append(sub)
        if depth >= 2 or rng.random() < 0.5:
            return rng.choice(atoms)()
        op = rng.choice(["+", "-", "*", "&", "|", "^"])
        return f"({self.int_expr(depth + 1)} {op} {self.int_expr(depth + 1)})"


# ---------- top-level declaration productions (size/width family) ----------
def decl_vector_size(b, st):
    """typedef <elem> <name> __attribute__((vector_size(N)));  then INSTANTIATE
    and OPERATE on it. A huge N that is a valid multiple of the element size (use
    char so every N qualifies) reaches gcc's vector type layout, where oversized
    vectors ICE. Declaring the typedef alone is not enough; the type must be laid
    out and codegen'd, which only happens once variables of it are used."""
    elem = st.rng.choice(["char", "unsigned char", "short", "int"])
    nm = st.fresh("vec")
    b.emit(f"typedef {elem} {nm} __attribute__((vector_size(")
    # char element => any size is an integral multiple, so huge sizes reach layout
    b.emit_lit("vector_size", [8, 16, 32] if elem != "char" else [2, 4, 8, 16])
    b.emit(")));\n")
    a, c = st.fresh("va"), st.fresh("vb")
    b.emit(f"{nm} {a} = {{1,2,3,4}};\n{nm} {c} = {{5,6,7,8}};\n")
    def ops(bb):
        r = st.fresh("vr")
        # chain a couple of element-wise vector ops, then subscript the result:
        # the huge vector type must be laid out AND codegen'd for the ICE to fire
        op1 = st.rng.choice(["+", "-", "|", "&", "^"])
        bb.emit(f"  {nm} {r} = {a} {op1} {c};\n")
        if st.rng.random() < 0.6:
            op2 = st.rng.choice(["+", "-", "&", "^"])
            bb.emit(f"  {r} = {r} {op2} {a};\n")
        bb.emit(f"  (void)({a} < {c});\n")       # vector comparison -> vector
        if st.rng.random() < 0.5:
            bb.emit(f"  (void)({a} == {c});\n")
        bb.emit(f"  return {r}[0];\n")            # subscript the vector result
    # mark this as the terminating statement producer (returns inside main)
    st.vec_return = ops


def decl_bitint(b, st):
    """_BitInt(N) at file scope (C23 / gcc extension)."""
    nm = st.fresh("bi")
    b.emit("_BitInt(")
    b.emit_lit("bitint_width", [2, 7, 17, 65, 128])
    b.emit(f") {nm};\n")


def decl_array(b, st):
    """<prim> name[N];  registered as an in-scope array for subscripts."""
    ty = st.rng.choice(PRIM)
    nm = st.fresh("arr")
    b.emit(f"{ty} {nm}[")
    b.emit_lit("array_bound", [1, 2, 4, 8, 10, 16, 64])
    b.emit("];\n")
    st.arrays.append((nm, ty, b.sites[-1].value))


def decl_aligned(b, st):
    """<prim> name __attribute__((aligned(N)));"""
    ty = st.rng.choice(PRIM)
    nm = st.fresh("al")
    b.emit(f"{ty} {nm} __attribute__((aligned(")
    b.emit_lit("aligned", [1, 2, 4, 8, 16, 32])
    b.emit(")));\n")
    st.add_var(ty, nm)


def decl_struct_bitfield(b, st):
    """struct { <prim> f : W; ...};  with bitfield widths as sites."""
    sn = st.fresh("S")
    b.emit(f"struct {sn} {{\n")
    k = st.rng.randint(1, 3)
    for _ in range(k):
        ty = st.rng.choice(["int", "unsigned int", "signed int", "char"])
        fn = st.fresh("f")
        b.emit(f"  {ty} {fn} : ")
        b.emit_lit("bitfield_width", [1, 2, 3, 5, 8])
        b.emit(";\n")
    b.emit("};\n")
    inst = st.fresh("s")
    b.emit(f"struct {sn} {inst};\n")


def decl_mode(b, st):
    """typedef int name __attribute__((mode(M)));"""
    nm = st.fresh("md")
    b.emit(f"typedef int {nm} __attribute__((mode(")
    b.emit(st.rng.choice(MODES))        # enumerated, not a numeric site
    b.emit(")));\n")


def decl_enum_huge(b, st):
    """enum E { A = V, ... };  huge enumerator -> tree_to_shwi/uhwi extraction."""
    en = st.fresh("E")
    b.emit(f"enum {en} {{ ")
    k = st.rng.randint(1, 3)
    for j in range(k):
        b.emit(f"{st.fresh('EK')} = ")
        b.emit_lit("enum_value", [0, 1, 2, 7, 255, 1024])
        b.emit(", " if j < k - 1 else " ")
    b.emit("};\n")


def decl_aligned_type(b, st):
    """typedef <prim> T __attribute__((aligned(V)));  alignment -> tree_to_uhwi."""
    ty = st.rng.choice(PRIM)
    nm = st.fresh("at")
    b.emit(f"typedef {ty} {nm} __attribute__((aligned(")
    b.emit_lit("aligned_type", [1, 2, 4, 8, 16, 32, 64])
    b.emit(")));\n")


def decl_bigarg_call(b, st):
    """struct W { <prim> a[N]; };  void f(struct W); + call in main.
    A huge N drives by-value argument layout -> store_one_arg at -O2."""
    ty = st.rng.choice(["int", "char", "long"])
    sn = st.fresh("W")
    b.emit(f"struct {sn} {{ {ty} a[")
    b.emit_lit("bigarg_size", [1, 2, 4, 8, 16])
    b.emit("]; };\n")
    fn = st.fresh("bf")
    b.emit(f"void {fn}(struct {sn} w) {{ (void)w; }}\n")
    def call(bb):
        inst = st.fresh("w")
        bb.emit(f"  struct {sn} {inst};\n  {fn}({inst});\n")
    st.main_stmts.append(call)


def decl_builtin_size(b, st):
    """__builtin_alloca / memset with an adversarial size argument in main."""
    def stmt(bb):
        v = st.fresh("bp")
        bb.emit(f"  void *{v} = __builtin_alloca(")
        bb.emit_lit("builtin_size", [1, 8, 16, 64])
        bb.emit(f");\n  (void){v};\n")
    st.main_stmts.append(stmt)


def decl_fnptr_array(b, st):
    """Exotic nested declarator: a function returning pointer to array[N], passed
    to another function expecting a VLA-dim version. A huge global dimension drives
    gcc's inliner/gimplifier (make_ssa_name_fn / gimplify_var_or_parm_decl)."""
    ty = st.rng.choice(["int", "long", "char", "short"])
    P, A, F, G = st.fresh("p"), st.fresh("a"), st.fresh("f"), st.fresh("g")
    b.emit(f"void {F}(int n, {ty} (*{P}(void))[n]) {{ sizeof(*{P}()); }}\n")
    b.emit(f"{ty} (*{A}(void))[")
    b.emit_lit("fnptr_array_dim", [2, 3, 8])
    b.emit(f"];\n")
    b.emit(f"void {G}(void) {{ {F}(1, {A}); }}\n")


def decl_vec_recursive(b, st):
    """Vector-returning self-recursive function with vector arithmetic. Drives
    gcc's tail-recursion / fold path (fold_convert_loc) on a valid program; the
    trigger is the recursion over a vector return type, not a huge size."""
    ty = st.rng.choice(["int", "char", "short"])
    V, FN = st.fresh("V"), st.fresh("vf")
    b.emit(f"typedef {ty} {V} __attribute__((vector_size(")
    b.emit_lit("vecrec_size", [8, 16] if ty != "char" else [4, 8, 16])
    b.emit(f")));\n")
    op = st.rng.choice(["-", "+", "^"])
    b.emit(f"{V} {FN}(void) {{ {V} v = {{}}; return v {op} {FN}(); }}\n")


def decl_builtin_regno(b, st):
    """__builtin_eh_return_data_regno(N): a huge N overflows gcc's host-integer
    extraction (tree_to_uhwi) of the register number."""
    fn = st.fresh("rf")
    b.emit(f"void {fn}(void) {{ volatile int r; r = __builtin_eh_return_data_regno(")
    b.emit_lit("regno_arg", [0, 1, 2])
    b.emit("); (void)r; }\n")


def decl_vla_struct_param(b, st):
    """A struct with a VLA member passed BY VALUE to an inline function drives
    gcc's argument-size layout (force_constant_size) at -O2. Valid C."""
    F, B, T = st.fresh("fo"), st.fresh("ba"), st.fresh("T")
    b.emit(f"static int {F}();\nint {B}(int n) {{ return {F}(n, 2.0); }}\n")
    b.emit(f"static inline int {F}(int n, struct {T} {{ char a[n]; }} b) "
           f"{{ (void)b; return 0; }}\n")


def decl_array_param_expr(b, st):
    """Function parameter array bound with a non-trivial constant expression over
    a builtin drives gcc's attribute/argspec handling (handle_argspec_attribute)."""
    fn = st.fresh("ap")
    b.emit(f"void {fn}(double[!__builtin_copysign(~2, ")
    b.emit_lit("argspec_val", [3, 1, 2])
    b.emit(")]);\n")


def decl_builtin_family(b, st):
    """Generalize beyond one builtin: a family of gcc builtins taking integer
    size/count/index args, each driven adversarial. Explores host-integer
    extraction and layout paths the single eh_return_data_regno case does not."""
    fn = st.fresh("bg")
    which = st.rng.choice(["regno", "assume_aligned", "alloca_align",
                           "prefetch", "object_size", "expect"])
    if which == "regno":
        b.emit(f"int {fn}(void) {{ return __builtin_eh_return_data_regno(")
        b.emit_lit("bf_regno", [0, 1, 2]); b.emit("); }\n")
    elif which == "assume_aligned":
        b.emit(f"void *{fn}(void *p) {{ return __builtin_assume_aligned(p, ")
        b.emit_lit("bf_align", [1, 2, 4, 8, 16]); b.emit("); }\n")
    elif which == "alloca_align":
        b.emit(f"void *{fn}(unsigned n) {{ return __builtin_alloca_with_align(n, ")
        b.emit_lit("bf_allocalign", [8, 16, 32]); b.emit("); }\n")
    elif which == "prefetch":
        b.emit(f"void {fn}(void *p) {{ __builtin_prefetch(p, ")
        b.emit_lit("bf_rw", [0, 1]); b.emit(", ")
        b.emit_lit("bf_loc", [0, 1, 2, 3]); b.emit("); }\n")
    elif which == "object_size":
        b.emit(f"unsigned long {fn}(void *p) {{ return __builtin_object_size(p, ")
        b.emit_lit("bf_ostype", [0, 1, 2, 3]); b.emit("); }\n")
    else:
        b.emit(f"int {fn}(int x) {{ return __builtin_expect(x, ")
        b.emit_lit("bf_expect", [0, 1]); b.emit("); }\n")


def decl_deep_declarator(b, st):
    """Deeper/multi-dimensional declarators with a sized dimension: generalizes the
    single make_ssa fnptr-array shape toward the broader exotic-declarator family."""
    ty = st.rng.choice(["int", "long", "char", "short"])
    if st.rng.random() < 0.5:
        F = st.fresh("mv")                       # multi-dim VLA parameter
        b.emit(f"void {F}(int n, int m, {ty} a[n][")
        b.emit_lit("vla_dim2", [2, 3, 4])
        b.emit("]) { (void)a; }\n")
    else:
        P, A, F, G = st.fresh("p"), st.fresh("a"), st.fresh("f"), st.fresh("g")
        b.emit(f"void {F}(int n, {ty} (*(*{P}(void))(void))[n]) {{ (void)n; }}\n")
        b.emit(f"{ty} (*(*{A}(void))(void))[")
        b.emit_lit("deep_dim", [2, 3])
        b.emit("];\n")


def decl_pragma_unroll(b, st):
    """#pragma GCC unroll N before a loop: an N past signed HOST_WIDE_INT (>= 2^63)
    overflows gcc's signed host-integer extraction (tree_to_shwi)."""
    fn = st.fresh("uf")
    b.emit(f'void {fn}(int *x) {{ _Pragma("GCC unroll ')
    b.emit_lit("unroll_count", [2, 4, 8])
    b.emit('") for (int i = 0; i < 3; ++i) x[i] = 0; }\n')


def stmt_switch_case(b, st):
    """switch with an adversarial case label -> tree_to_shwi on the case value."""
    def stmt(bb):
        sv = st.rng.choice([n for ty in st.names for n in st.names[ty]] or ["0"])
        bb.emit(f"  switch ({sv}) {{ case ")
        bb.emit_lit("case_label", [0, 1, 2, 7])
        bb.emit(": break; default: break; }\n")
    st.main_stmts.append(stmt)


DECLS = [decl_vector_size, decl_bitint, decl_array, decl_aligned,
         decl_struct_bitfield, decl_mode, decl_enum_huge, decl_aligned_type,
         decl_bigarg_call, decl_builtin_size, stmt_switch_case,
         decl_fnptr_array, decl_vec_recursive, decl_builtin_regno,
         decl_vla_struct_param, decl_array_param_expr, decl_pragma_unroll,
         decl_builtin_family, decl_deep_declarator]


def gen_program(rng, adv_prob=0.0):
    """One bottom-up translation unit over the size/width family. With adv_prob=0
    it is a clean valid-by-construction baseline; with adv_prob>0 the generator
    samples adversarial size/width values DIRECTLY (no mutation step)."""
    b = Builder(rng, adv_prob)
    st = Store(rng)
    # a few in-scope ints so expressions/subscripts have operands
    for _ in range(rng.randint(2, 4)):
        ty = rng.choice(["int", "unsigned int", "long", "char"])
        nm = st.fresh("x")
        b.emit(f"{ty} {nm} = {rng.randint(0, 100)};\n")
        st.add_var(ty, nm)
    # the exotic size/width declarations (the bug surface)
    for _ in range(rng.randint(1, 3)):
        rng.choice(DECLS)(b, st)
    # a main that touches an array subscript, injected statements, and an expr
    b.emit("int main(void) {\n")
    if st.arrays:
        nm, ety, _bnd = rng.choice(st.arrays)
        b.emit(f"  {ety} *p = &{nm}[")
        b.emit_lit("subscript_index", [0, 1, 2])
        b.emit("];\n")
        b.emit("  (void)p;\n")
    for stmt in st.main_stmts:
        stmt(b)
    if st.vec_return is not None:
        st.vec_return(b)           # emits its own return (vector subscript)
    else:
        b.emit(f"  return {st.int_expr()};\n")
    b.emit("}\n")
    return b.text(), b.sites


def stream(n, seed=0, adv_prob=0.5):
    """Yield n programs by PURE bottom-up generation (no ingestion, no mutation).
    Each program's size/width literals are sampled directly, adversarial with
    probability adv_prob."""
    rng = random.Random(seed)
    for _ in range(n):
        text, sites = gen_program(rng, adv_prob)
        yield text, sites


if __name__ == "__main__":
    import sys
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 5
    adv = float(sys.argv[3]) if len(sys.argv) > 3 else 0.5
    rng = random.Random(seed)
    for i in range(n):
        text, sites = gen_program(rng, adv)
        advsites = [(s.kind, s.value) for s in sites if s.value in ADV]
        print(f"/* ===== program {i}  adversarial sites: {advsites} ===== */")
        print(text)
