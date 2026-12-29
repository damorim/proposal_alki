#!/usr/bin/env python3
"""
Grammar-driven bottom-up generator over a NORMALIZED grammar (produced by
fan2grammar.py, so it uses the SAME productions as Fandango/ISLa, 1:1),
PARAMETERIZED BY A LANGUAGE SPEC.

The engine (saturate + component store + emit) is language-AGNOSTIC: it treats a
component's ATTRIBUTE as opaque and delegates every semantic decision to a
`LangSpec`:

    seed_attr(nt, text)        -> attribute of a leaf (no-nonterminal) production,
                                  or None to reject.
    synth(nt, alt, child_attrs)-> synthesized parent attribute from the children's
                                  attributes, or None (= bottom) to reject the
                                  composition.
    is_valid(attr)             -> completion predicate on a <start> attribute.
    store_key(nt, attr)        -> optional typed sub-index of the store so a typed
                                  language can draw a child of a required type
                                  (default: index by nonterminal only).
    emit(comp, n, **kw)        -> completion policy: assemble n complete inputs from
                                  the saturated component store.

To add a language you implement a LangSpec; the engine does not change. This is the
code form of the S-attributed discipline (Alg. 1 in the paper): the generic
saturation loop takes a per-language synthesis rule and completion policy as
parameters. Two specs ship here, demonstrating the SAME engine on two different
attribute theories:
  * ScriptSizeCSpec : scope bitmasks over single-letter names -- declared-before-use
                      (C1) + no-redeclaration (C2).
  * RealCIntSpec    : a C type + a value-range [lo,hi] per expression -- type-correct
                      AND undefined-behavior-free by construction (see realc_int_spec).

A component is stored as (string, attr); `comp[nt] = {string: attr}`.
"""
import json, os, random, sys

BIT = {c: 1 << i for i, c in enumerate("abcdefghijklmnopqrstuvwxyz")}


# ---------------------------------------------------------------------------
# Grammar helpers (language-agnostic)
# ---------------------------------------------------------------------------
def load_grammar(path):
    return json.load(open(path))


def nt_symbols(alt):
    return [s["nt"] for s in alt if "nt" in s]


def build_string(alt, child_strs):
    out, ci = [], 0
    for s in alt:
        if "lit" in s:
            out.append(s["lit"])
        else:
            out.append(child_strs[ci]); ci += 1
    return "".join(out)


# ---------------------------------------------------------------------------
# Language-plug-in interface
# ---------------------------------------------------------------------------
class LangSpec:
    """Attribute theory + completion policy for ONE language. The engine knows
    nothing language-specific; everything semantic lives here."""
    name = "lang"

    def seed_attr(self, nt, text):
        """Attribute for a production with no nonterminal children. None rejects."""
        raise NotImplementedError

    def synth(self, nt, alt, child_attrs):
        """Synthesized attribute for (nt -> alt) from the ordered list of child
        attributes (nonterminal children only). None = bottom (reject)."""
        raise NotImplementedError

    def is_valid(self, attr):
        """Completion predicate on a <start> attribute."""
        raise NotImplementedError

    def store_key(self, nt, attr):
        """Optional typed sub-index: default indexes the store by nonterminal only.
        A typed language may return e.g. (nt, ctype) so emit can draw by type."""
        return nt

    def emit(self, comp, n, **kw):
        """Completion policy. Default: return every complete <start> component."""
        return valid_programs(comp, self)


# ---------------------------------------------------------------------------
# ScriptSize-C attribute theory (scope bitmasks: C1 declared-before-use, C2 no-redef)
# ---------------------------------------------------------------------------
class ScriptSizeCSpec(LangSpec):
    """Attribute = (free_mask, decls_mask) over the 26 single-letter identifiers."""
    name = "scriptsize-c"

    def seed_attr(self, nt, text):
        if nt == "id":
            return (BIT.get(text, 0), 0)          # a variable reference
        return (0, 0)

    def synth(self, nt, alt, kids):
        # kids: list of (free, decls) for the alt's nonterminal children, in order.
        if nt == "declaration":
            idbit = kids[0][0]                     # the <id> child's bit
            if len(kids) == 2:                     # "int " <id> "=" <expr> ";"
                return (kids[1][0] & ~idbit, idbit)
            return (0, idbit)                      # "int " <id> ";"
        if nt == "statements" and len(kids) == 2:
            bs, rest = kids[0], kids[1]
            if bs[1] & rest[1]:
                return None                        # C2: redeclared in same scope
            return (bs[0] | (rest[0] & ~bs[1]),    # rest sees bs's declarations (C1)
                    bs[1] | rest[1])
        if nt == "block":
            return (kids[0][0], 0)                 # scope hides inner declarations
        free = 0; decls = 0                        # default: OR of children
        for (f, d) in kids:
            free |= f; decls |= d
        return (free, decls)

    def is_valid(self, attr):
        return attr[0] == 0                        # no free variables => complete

    def emit(self, comp, n, **kw):
        return emit_interleaved(comp, n, **kw)


DEFAULT_SPEC = ScriptSizeCSpec()


# ---------------------------------------------------------------------------
# Generic bottom-up saturation engine (attribute-opaque)
# ---------------------------------------------------------------------------
def saturate(g, spec=DEFAULT_SPEC, rounds=12, maxlen=50, per_alt=300, seed=0):
    """Bottom-up fixpoint over all productions, with a FAIR QUOTA PER PRODUCTION
    ALTERNATIVE (`per_alt`). Returns dict[nt] = {string: attr}. `spec` supplies the
    attribute theory; the loop is language-agnostic."""
    rng = random.Random(seed)
    rules, order = g["rules"], g["order"]
    comp = {nt: {} for nt in order}
    tindex = {}                            # store_key(nt,attr) -> {string: attr}  (TYPED STORE)
    altcount = {}                          # (nt, alt_index) -> components kept
    delta = {nt: [] for nt in order}       # delta[nt] = list of (string, attr)

    def add(nt, ai, string, attr):
        if attr is None or len(string) > maxlen or string in comp[nt]:
            return False
        if altcount.get((nt, ai), 0) >= per_alt:
            return False
        comp[nt][string] = attr
        # maintain the typed sub-index the engine (not the driver) owns, so a typed
        # language can draw a child of a required (nt, type) partition.
        tindex.setdefault(spec.store_key(nt, attr), {})[string] = attr
        altcount[(nt, ai)] = altcount.get((nt, ai), 0) + 1
        return True

    # --- seed: productions with no nonterminal symbols ---
    for nt in order:
        for ai, alt in enumerate(rules[nt]):
            if nt_symbols(alt):
                continue
            text = build_string(alt, [])
            a = spec.seed_attr(nt, text)
            if add(nt, ai, text, a):
                delta[nt].append((text, a))

    # --- fixpoint rounds (semi-naive, per-alternative quota) ---
    for _ in range(rounds):
        newdelta = {nt: [] for nt in order}
        total_new = 0
        for nt in order:
            for ai, alt in enumerate(rules[nt]):
                syms = nt_symbols(alt)
                if not syms or altcount.get((nt, ai), 0) >= per_alt:
                    continue
                if any(len(comp[s]) == 0 for s in syms):
                    continue
                done = False
                for i in range(len(syms)):            # semi-naive: delta in slot i
                    if done or not delta[syms[i]]:
                        continue
                    slot_lists = []
                    for j, s in enumerate(syms):
                        if j == i:
                            slot_lists.append(list(delta[s]))
                        else:
                            slot_lists.append(list(comp[s].items()))
                    for combo in _product_capped(slot_lists, rng, per_alt * 3):
                        child_strs = [k for (k, _) in combo]
                        child_attrs = [a for (_, a) in combo]
                        a = spec.synth(nt, alt, child_attrs)
                        s = build_string(alt, child_strs)
                        if add(nt, ai, s, a):
                            newdelta[nt].append((s, a))
                            total_new += 1
                        if altcount.get((nt, ai), 0) >= per_alt:
                            done = True; break
        delta = newdelta
        if total_new == 0:
            break
    comp["#typed"] = tindex                # engine-maintained typed store (skips g["order"])
    return comp


def _product_capped(lists, rng, cap):
    """Cartesian product, but if it would exceed `cap`, sample `cap` random tuples."""
    sizes = [len(l) for l in lists]
    total = 1
    for s in sizes:
        total *= s
    if total <= cap:
        import itertools
        yield from itertools.product(*lists)
    else:
        for _ in range(cap):
            yield tuple(rng.choice(l) for l in lists)


# ---------------------------------------------------------------------------
def valid_programs(comp, spec=DEFAULT_SPEC):
    """Every <start> component whose attribute satisfies spec.is_valid is complete."""
    return [string for (string, attr) in comp["start"].items() if spec.is_valid(attr)]


def _bits(mask):
    i = 0
    while mask:
        if mask & 1:
            yield i
        mask >>= 1; i += 1


# ---------------------------------------------------------------------------
# ScriptSize-C completion policies (one choice of emitter; see paper 4.4)
# ---------------------------------------------------------------------------
def emit_interleaved(comp, n, target_len=45, seed=0, init_prob=0.5):
    """Build a block body by INTERLEAVING declarations with statements -- each
    statement's missing variables are declared just before it. Well-scoped by
    construction (declared-before-use, each var declared once)."""
    rng = random.Random(seed)
    stmts = [(a[0], s) for s, a in comp["statement"].items()]
    exprs = [(a[0], s) for s, a in comp["expr"].items()]
    out = []
    for _ in range(n):
        body, declared, L = [], 0, 0
        while L < target_len:
            f, s = rng.choice(stmts)
            for b in _bits(f & ~declared):               # declare missing vars here
                letter = chr(ord('a') + b)
                init = None
                if rng.random() < init_prob:
                    for _try in range(6):
                        ef, es = rng.choice(exprs)
                        if ef & ~declared == 0:
                            init = es; break
                decl = ("int %s=%s;" % (letter, init)) if init else ("int %s;" % letter)
                body.append(decl); L += len(decl)
                declared |= 1 << b
            body.append(s); L += len(s)
        out.append("{" + "".join(body) + "}")
    return out


def emit_programs(comp, n, target_len=40, seed=0):
    """Assemble valid programs from <statement> components, discharging every free
    variable with a declaration and wrapping in a block."""
    rng = random.Random(seed)
    stmts = [(a[0], s) for s, a in comp["statement"].items()]
    out = []
    for _ in range(n):
        parts, free, L = [], 0, 0
        while L < target_len:
            f, s = rng.choice(stmts)
            parts.append(s); free |= f; L += len(s)
        decls = "".join("int " + chr(ord('a') + b) + ";"
                        for b in range(26) if (free >> b) & 1)
        out.append("{" + decls + "".join(parts) + "}")
    return out


if __name__ == "__main__":
    gpath = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "scriptsizec.grammar.json")
    g = load_grammar(gpath)
    comp = saturate(g, DEFAULT_SPEC)
    print("components per nonterminal:")
    for nt in g["order"]:
        print(f"  {nt:16s} {len(comp[nt])}")
    progs = valid_programs(comp, DEFAULT_SPEC)
    print(f"\nvalid <start> programs (free==0): {len(progs)}")
    for p in progs[:8]:
        print("   ", p[:80])
