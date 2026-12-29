#!/usr/bin/env python3
"""
INGEST + PREFIX-EXPAND generator (RQ2 arm).

Parse a real C seed, keep a PREFIX verbatim (carrying its exotic constructs),
and EXPAND it forward with continuations built over the prefix's in-scope
variables -- so operators are applied to the seed's real (often exotic) types,
exercising codegen the way a from-scratch generator never could. Forward-only
from a known scope => mostly valid; invalid expansions still exercise the
compiler's error paths (robustness bugs), as in mutation fuzzing.

`stream(files, n, seed)` yields n expanded programs for a crash campaign.
"""
import os, random, glob
import tree_sitter_c
from tree_sitter import Language, Parser

# ablation feature flags (leave-one-out for RQ3 coverage ablation)
PERTURB = True    # perturb size/width literals to adversarial values
EXPAND  = True    # append a forward continuation (vs. keep only the prefix)
FRESH   = False   # 'start afresh': GENERATE a program bottom-up, no seed at all
                  # (the missing arm -- generation vs. seed augmentation)
MIX_FRESH = 0.0   # evaluation-only: blend fresh generation with seed augmentation
                  # at this probability (0 = pure seed path, measures 'without separation')

_C = Language(tree_sitter_c.language())
def _mkparser():
    try: return Parser(_C)
    except Exception:
        p = Parser(); p.language = _C; return p

OPS_BIN = ["+", "-", "*", "&", "|", "^", "<", ">", "==", "!=", "<<", ">>"]
OPS_UN  = ["-", "~", "!"]

def _txt(src, n): return src[n.start_byte:n.end_byte].decode("utf-8", "replace")

def _declarator_name(src, node):
    """unwrap pointer/array/function/init declarators down to the declared
    identifier -- the NAME only, never identifiers in an initializer RHS."""
    t = node.type
    if t == "identifier":
        return _txt(src, node)
    if t == "init_declarator":           # (declarator) = (value)  -> take declarator
        d = node.child_by_field_name("declarator")
        return _declarator_name(src, d) if d else None
    if t in ("pointer_declarator", "array_declarator", "parenthesized_declarator"):
        d = node.child_by_field_name("declarator")
        return _declarator_name(src, d) if d else None
    if t == "function_declarator":
        return None                      # it's a function, not an object
    # fallback: first identifier child that is a declarator, not a value
    for c in node.children:
        if c.type in ("identifier", "pointer_declarator", "array_declarator",
                      "init_declarator"):
            return _declarator_name(src, c)
    return None

def _object_vars(src, node, out):
    """identifiers declared as OBJECTS (not functions/types) under a declaration
    or parameter subtree -- names only, skipping initializer uses."""
    if node.type == "parameter_list":
        for p in node.children:
            if p.type == "parameter_declaration":
                _object_vars(src, p, out)
        return
    if any(c.type == "function_declarator" for c in node.children):
        return                           # declares a function -> skip
    for c in node.children:
        if c.type in ("init_declarator", "identifier", "array_declarator",
                      "pointer_declarator"):
            nm = _declarator_name(src, c)
            if nm:
                out.add(nm)

def _functions(root):
    return [c for c in root.children if c.type == "function_definition"]

def _body(fn):
    return next((c for c in fn.children if c.type == "compound_statement"), None)

# adversarial integer values that stress size/width/bound handling (negative
# sizes, zero, off-by-one, overflow boundaries) -- the class that crashed clang
# via __attribute__((vector_size(-4))).
ADV_VALUES = [b"-1", b"-4", b"0", b"1", b"0x7fffffff", b"2147483647",
              b"2147483648", b"-2147483648", b"4294967296", b"255",
              b"9223372036854775807", b"18446744073709551615"]
# reliably break size/width/bound handling (negatives, zero, overflow boundaries)
CRASH_BIASED = [b"-1", b"-4", b"-8", b"0", b"-2147483648", b"2147483648",
                b"4294967296", b"-1000000"]
# values that overflow signed/unsigned HOST_WIDE_INT -- needed for the unroll
# pragma (tree_to_shwi) and by-value aggregate (store_one_arg) families.
_FRESH_ADV = CRASH_BIASED + [b"9223372036854775807", b"18446744073709551615"]

# ---- 'start afresh' generation (no seed) ---------------------------------- #
# Size/width-sensitive declaration families ({n}=name, {v}=integer literal):
# the crash-prone feature family our analysis found. An adversarial {v} stresses
# the compiler's size/width/bound handling -- but here the WHOLE program is
# generated bottom-up, not derived from a seed. (This is the plumbing version;
# the faithful version composes these via grammar_bottomup's saturate/emit.)
_FRESH_SZ = [          # _BitInt omitted: unsupported on gcc 11.4 (breaks baselines)
    "int {n} __attribute__((vector_size({v})));",
    "int {n}[{v}];",
    "struct {{ int f : {v}; }} {n};",
    "int {n} __attribute__((aligned({v})));",
]
_FRESH_PLAIN = ["int {n};", "long {n};", "unsigned {n};", "char {n};",
                "short {n};", "double {n};"]
# local (in-function) forms of the size/width family -- using a local forces the
# compiler through codegen (allocation/copy), where gcc's size/width ICEs live
# (tree_to_uhwi/shwi, store_one_arg) as opposed to pure front-end rejection.
_FRESH_SZ_LOCAL = [
    "int {n} __attribute__((vector_size({v})));",
    "int {n}[{v}];",
    "struct {{ int f : {v}; }} {n};",
    "int {n} __attribute__((aligned({v})));",
]

# builtins that take an integer CONSTANT whose adversarial value overflows gcc's
# host-integer conversion (tree_to_uhwi/shwi); benign arg is a small valid 0.
_FRESH_BUILTIN = [
    "  (void)__builtin_eh_return_data_regno({v});",
    "  (void)__builtin_frame_address({v});",
    "  (void)__builtin_return_address({v});",
]

def _from_scratch(rng):
    """Generate one program bottom-up with NO seed: declare typed fragments
    (some size/width-sensitive) and compose operations over them, and exercise
    the general construct families whose adversarial constants crash gcc/clang
    (size/width attrs, huge builtins args, unroll pragmas, by-value aggregates).
    Returns (adversarial, benign); benign is the attribution baseline (same
    structure, non-adversarial literals)."""
    names = ["g%d" % i for i in range(rng.randint(3, 7))]
    adv, ben, usable = [], [], []
    for nm in names:
        if rng.random() < 0.55:
            tmpl = rng.choice(_FRESH_SZ)
            v = rng.choice(CRASH_BIASED).decode()
            adv.append(tmpl.format(n=nm, v=v)); ben.append(tmpl.format(n=nm, v="4"))
        else:
            tmpl = rng.choice(_FRESH_PLAIN)
            adv.append(tmpl.format(n=nm)); ben.append(tmpl.format(n=nm))
        usable.append(nm)
    # by-value aggregate family: a struct with a (possibly huge) array member,
    # passed BY VALUE to a function -> gcc store_one_arg at -O2.
    extra_body_a, extra_body_b = [], []
    if rng.random() < 0.5:
        av = rng.choice(_FRESH_ADV).decode()
        for dl, vv in ((adv, av), (ben, "4")):
            dl.append("struct Sx { unsigned char a[%s]; };" % vv)
            dl.append("extern void checkx(struct Sx);")
            # by-value PARAMETER (not a local alloc) -> gcc store_one_arg at -O2
            dl.append("void passx(struct Sx s){ checkx(s); }")
    # type-safe operations on the GLOBALS (work on scalar/vector/array/_BitInt).
    ops = []
    for _ in range(rng.randint(2, 5)):
        a = rng.choice(usable); r = rng.random()
        if r < 0.40:
            ops.append("  (void)sizeof(%s);" % a)
        elif r < 0.70:
            ops.append("  (void)__builtin_types_compatible_p(typeof(%s), int);" % a)
        else:
            ops.append("  (void)(&(%s));" % a)
    # --- richer context: in-function LOCAL size/width decls that are USED (copied),
    # forcing the compiler through codegen where gcc's size/width ICEs live. The
    # copy `typeof(L)=L` and `&L` make the type's layout actually matter. ---
    body_a, body_b = list(ops), list(ops)
    for li in range(rng.randint(1, 3)):
        ln = "L%d" % li
        tmpl = rng.choice(_FRESH_SZ_LOCAL); v = rng.choice(CRASH_BIASED).decode()
        body_a.append("  " + tmpl.format(n=ln, v=v)); body_b.append("  " + tmpl.format(n=ln, v="4"))
        is_arr = "[{v}]" in tmpl                       # arrays can't be copy-initialized
        uses = ["  (void)sizeof(%s);" % ln, "  (void)(&(%s));" % ln]
        if is_arr:
            uses.append("  (void)(%s[0]);" % ln)       # index instead of copy
        else:
            uses.append("  typeof(%s) %s_k = %s; (void)%s_k;" % (ln, ln, ln, ln))  # copy forces codegen
        for u in uses:
            if rng.random() < 0.7:
                body_a.append(u); body_b.append(u)
    # builtin-with-adversarial-constant family (gcc tree_to_uhwi/shwi):
    for _ in range(rng.randint(0, 2)):
        tmpl = rng.choice(_FRESH_BUILTIN); v = rng.choice(_FRESH_ADV).decode()
        body_a.append(tmpl.format(v=v)); body_b.append(tmpl.format(v="0"))
    # unroll-pragma family (gcc tree_to_shwi): #pragma GCC unroll(HUGE) on a loop.
    if rng.random() < 0.4:
        v = rng.choice(_FRESH_ADV).decode()
        body_a.append("#pragma GCC unroll(%s)\n  for (int __u=0; __u<2; ++__u) {}" % v)
        body_b.append("#pragma GCC unroll(4)\n  for (int __u=0; __u<2; ++__u) {}")
    body_a += extra_body_a; body_b += extra_body_b
    def build(decls, body):
        return ("\n".join(decls) + "\nint __bx_main(void){\n" +
                "\n".join(body) + "\n  return 0;\n}\n")
    return build(adv, body_a), build(ben, body_b)

class Seed:
    def __init__(self, path):
        self.path = path
        self.src = open(path, "rb").read()
        self.tree = _mkparser().parse(self.src)
        self.root = self.tree.root_node
        # collect integer-literal spans, flagging those in BUG-PRONE contexts
        # (sizes/widths/bounds) -- the high-value perturbation targets.
        self.nums = []            # (start, end, high_value)
        def _walk(n):
            if n.type == "number_literal":
                self.nums.append((n.start_byte, n.end_byte, self._high_value(n)))
            for c in n.children:
                _walk(c)
        _walk(self.root)

    _HV_ANC = {"attribute_specifier", "attribute", "attribute_declaration",
               "array_declarator", "bitfield_clause", "subscript_expression"}
    _HV_KW = ("vector_size", "aligned", "_BitInt", "mode(", "ext_vector")

    def _high_value(self, node):
        """True if this literal sits in a size/width/bound context where an
        adversarial value tends to break codegen (vector_size, array bound,
        bitfield/_BitInt width, shift count, alignment)."""
        p = node.parent; depth = 0
        while p is not None and depth < 6:
            if p.type in self._HV_ANC:
                return True
            if p.type == "binary_expression":
                op = _txt(self.src, p)
                if "<<" in op or ">>" in op:
                    return True
            p = p.parent; depth += 1
        # textual fallback: a bug-prone keyword on the literal's own line
        ls = self.src.rfind(b"\n", 0, node.start_byte) + 1
        le = self.src.find(b"\n", node.end_byte)
        line = self.src[ls:le if le != -1 else node.end_byte].lower()
        return any(k.encode() in line for k in self._HV_KW)

    def _perturb_prefix(self, cut, rng, prob=0.7):
        """Replace one integer literal in [0,cut) with an adversarial value,
        PREFERRING literals in bug-prone (size/width) contexts and, for those,
        biasing toward values that reliably break size/width/bound handling."""
        if not PERTURB:
            return self.src[:cut].decode("utf-8", "replace"), False
        hv = [(s, e) for (s, e, h) in self.nums if h and 0 < s and e <= cut]
        lo = [(s, e) for (s, e, h) in self.nums if not h and 0 < s and e <= cut]
        use_hv = bool(hv) and rng.random() < 0.9
        pool = hv if use_hv else (hv + lo)
        if pool and rng.random() < prob:
            s, e = rng.choice(pool)
            val = rng.choice(CRASH_BIASED if use_hv else ADV_VALUES)
            return (self.src[:s] + val + self.src[e:cut]).decode("utf-8", "replace"), True
        return self.src[:cut].decode("utf-8", "replace"), False

    def expand(self, rng):
        """produce one prefix-expanded program, or None if unusable."""
        root = self.root
        fns = [fn for fn in _functions(root) if _body(fn) is not None
               and len([s for s in _body(fn).children if s.is_named]) >= 1]
        if fns and rng.random() < 0.85:
            fn = rng.choice(fns)
            body = _body(fn)
            stmts = [s for s in body.children if s.is_named and s.type != "comment"]
            # scope: only globals declared BEFORE this function are visible
            scope = set()
            for top in root.children:
                if top.type == "declaration" and top.start_byte < fn.start_byte:
                    _object_vars(self.src, top, scope)
            decl = next((c for c in fn.children if c.type == "function_declarator"), None)
            if decl:
                for pl in decl.children:
                    if pl.type == "parameter_list":
                        _object_vars(self.src, pl, scope)
            k = rng.randint(1, len(stmts))
            for s in stmts[:k]:
                if s.type == "declaration":
                    _object_vars(self.src, s, scope)
            cut = stmts[k - 1].end_byte
            pref_text, _pert = self._perturb_prefix(cut, rng)   # maybe adversarial-valued
            if EXPAND:
                cont = self._continuation(scope, rng)
                full = pref_text + "\n//__CONT_START__\n" + cont + "\n}\n"
            else:
                full = pref_text + "\n}\n"                       # prefix only, no continuation
            # attribution baseline = ORIGINAL (unperturbed) seed truncation
            prefix_only = self.src[:cut].decode("utf-8", "replace") + "\n}\n"
            return full, prefix_only
        else:
            # top-level expansion: keep a prefix of the top-level items, append a
            # new function that operates over in-scope globals.
            tops = [c for c in root.children if c.is_named]
            if not tops: return None
            k = rng.randint(1, len(tops))
            cut = tops[k - 1].end_byte
            gscope = set()
            for top in tops[:k]:
                if top.type == "declaration":
                    _object_vars(self.src, top, gscope)
            pref_text, _pert = self._perturb_prefix(cut, rng)
            cont = ("\nint __bx_main(void){\n" + self._continuation(gscope, rng)
                    + "\n  return 0;\n}\n")
            orig = self.src[:cut].decode("utf-8", "replace")
            return pref_text + cont, orig     # attribution = original top-level items

    def _continuation(self, scope, rng):
        """statements over in-scope object vars: apply operators to the seed's
        real (possibly exotic) types, (void)-cast so a valid op is a valid stmt."""
        vs = sorted(v for v in scope if v.isidentifier() and v not in (
            "if","else","while","for","return","do","switch","case","sizeof",
            "int","char","void","long","short","unsigned","signed","float",
            "double","struct","union","enum","const","volatile","static","extern"))
        lines = ["  /* prefix-expanded continuation */"]
        if not vs:
            lines.append("  volatile unsigned __bx=0u; __bx=__bx*3u+1u; (void)__bx;")
            return "\n".join(lines)
        BUILTINS = [
            "(void)__builtin_constant_p(%s);",
            "(void)__builtin_expect((long)(%s), 0);",
            "(void)__builtin_types_compatible_p(typeof(%s), int);",
            "__builtin_memset((void*)&(%s), 0, sizeof(%s));",   # exercises aggregate layout
            "(void)__builtin_choose_expr(0, 0, (%s));",
        ]
        rng.shuffle(vs)
        tcount = 0
        for _ in range(rng.randint(3, 8)):
            r = rng.random()
            if r < 0.35 and tcount < 3:
                # exercise the prefix var's OWN (possibly exotic) type via typeof:
                # declare a fresh var of that type and operate -> stresses codegen
                a = rng.choice(vs); op = rng.choice(OPS_BIN)
                lines.append("  typeof(%s) __t%d = (%s); __t%d = __t%d %s __t%d; (void)__t%d;"
                             % (a, tcount, a, tcount, tcount, op, tcount, tcount))
                tcount += 1
            elif len(vs) >= 2 and r < 0.75:
                a, b = rng.sample(vs, 2)
                op = rng.choice(OPS_BIN)
                lines.append("  (void)((%s) %s (%s));" % (a, op, b))
            elif r < 0.88:
                lines.append("  (void)(&(%s));" % rng.choice(vs))     # take address
            else:
                a = rng.choice(vs)
                op = "!" if rng.random() < 0.8 else rng.choice(OPS_UN)
                lines.append("  (void)(%s(%s));" % (op, a))
        # builtins applied to the prefix's (exotic) vars
        for _ in range(rng.randint(1, 3)):
            v = rng.choice(vs); b = rng.choice(BUILTINS)
            lines.append("  " + (b % ((v, v) if b.count("%s") == 2 else v)))
        body = "\n".join(lines)
        # sometimes NEST the whole continuation in control flow (exercises codegen
        # over the exotic prefix state inside a loop/branch)
        if rng.random() < 0.5:
            v0 = vs[0]
            body = ("  for (int __i = 0; __i < 3; ++__i) {\n" + body +
                    "\n    if (__builtin_expect((long)(%s)+__i, 0)) break;\n  }" % v0)
        return body + "\n  volatile unsigned __bx=0u; __bx=__bx*2654435761u^1u; (void)__bx;"

def stream(files, n, seed=0):
    """yield (full_program, prefix_only_program) pairs. prefix_only is the seed
    truncated at the cut and closed, WITHOUT our continuation -- the exact
    attribution baseline, emitted by the generator (no fragile reconstruction)."""
    rng = random.Random(seed)
    cache = {}
    emitted = 0
    order = files[:] if not FRESH else []
    if order: rng.shuffle(order)
    i = 0
    while emitted < n:
        use_fresh = FRESH or (MIX_FRESH > 0 and rng.random() < MIX_FRESH)
        if use_fresh:                    # generate bottom-up, no seed
            res = _from_scratch(rng)
        else:
            path = order[i % len(order)]; i += 1
            try:
                s = cache.get(path) or cache.setdefault(path, Seed(path))
                res = s.expand(rng)
            except Exception:
                res = None
        if res:
            emitted += 1
            yield res            # (full, prefix_only / benign baseline)

if __name__ == "__main__":
    import sys, subprocess
    seeddir = sys.argv[1]
    files = sorted(glob.glob(os.path.join(seeddir, "*.c")))
    CLANG = "/opt/homebrew/opt/llvm/bin/clang"
    N = int(sys.argv[2]) if len(sys.argv) > 2 else 300
    ok = err = 0; shown = 0
    for prog, _po in stream(files, N, seed=1):
        r = subprocess.run([CLANG, "-fsyntax-only", "-w", "-x", "c", "-"],
                           input=prog.encode(), capture_output=True, timeout=20)
        if r.returncode == 0: ok += 1
        else: err += 1
        if r.returncode == 0 and shown < 2 and "void)((" in prog:
            shown += 1
            print("=" * 60, "\n".join(prog.splitlines()[-9:]))
    print("\nstream of %d expanded programs: compiled=%d (%.0f%%), rejected=%d"
          % (N, ok, 100*ok/(ok+err), err))
