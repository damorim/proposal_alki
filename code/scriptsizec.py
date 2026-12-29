#!/usr/bin/env python3
"""
scriptsize-C oracle + top-down generator (shared by the experiment driver).

Grammar (Fandango/ISLa benchmark `scriptsizec.fan`):
    <statement>   ::= <block> | "if " <pe> <s> " else " <s> | "if " <pe> <s>
                    | "while " <pe> <s> | "do " <s> " while " <pe> ";"
                    | <expr> ";" | ";"
    <block>       ::= "{" <statements> "}"
    <declaration> ::= "int " <id> "=" <expr> ";" | "int " <id> ";"
    <expr>        ::= <id> "=" <expr> | <test>
    <test>        ::= <sum> "<" <sum> | <sum>
    <sum>         ::= <sum> "+" <term> | <sum> "-" <term> | <term>
    <term>        ::= "(" <expr> ")" | <id> | <int>
Constraints:
    C1  every used <id> is declared before use in the same or an enclosing scope
    C2  no <id> is declared twice in the same scope
"""
import re, subprocess, tempfile, os, random

# --- fast oracle: tokenize + scope scan (matches ISLa/clang semantics) -------
_TOKRE = re.compile(r"int\b|if\b|else\b|while\b|do\b|[a-z]|\d+|[{}();=+\-<]")

def tokenize(prog):
    return _TOKRE.findall(prog)

_KW = {"int", "if", "else", "while", "do"}
def skeleton(prog):
    """Structural shape: ids -> 'v', int literals -> 'N', keywords/ops kept.
    Two programs share a skeleton iff they differ only in variable/constant
    choice -- a conservative (structure-only) diversity bucket."""
    out = []
    for t in tokenize(prog):
        if t in _KW or not (t[0].isalnum()):
            out.append(t)
        elif t.isdigit():
            out.append("N")
        else:
            out.append("v")
    return "".join(out)


def well_scoped(prog):
    """True iff prog satisfies C1 (declared-before-use, scoped) and C2 (no redecl)."""
    toks = tokenize(prog)
    scopes = [set()]           # stack of declared-id sets; scopes[0] = outer
    expect_decl = False        # previous token was `int`
    for t in toks:
        if t == "int":
            expect_decl = True
        elif t == "{":
            scopes.append(set())
        elif t == "}":
            if len(scopes) > 1:
                scopes.pop()
            else:
                return False   # unbalanced
        elif len(t) == 1 and t.isalpha():      # an identifier a..z
            if expect_decl:
                if t in scopes[-1]:
                    return False               # C2: redeclared in same scope
                scopes[-1].add(t)              # declared (before initializer use)
                expect_decl = False
            else:
                if not any(t in s for s in scopes):
                    return False               # C1: used but never declared
        # ints, operators, ';' : ignored for scoping
    return len(scopes) == 1

# --- ground-truth cross-check via a real C compiler --------------------------
def clang_ok(prog, cc="clang"):
    """Wrap as a C function body and ask clang whether it type-checks."""
    src = "int main(void){\n" + prog + "\nreturn 0;}\n"
    with tempfile.NamedTemporaryFile("w", suffix=".c", delete=False) as f:
        f.write(src); path = f.name
    try:
        r = subprocess.run([cc, "-fsyntax-only", "-Wno-unused", path],
                           capture_output=True, text=True)
        return r.returncode == 0
    finally:
        os.unlink(path)

# --- naive top-down generator: random grammar expansion, depth-bounded -------
ALPHA_TD = "abcdefghijklmnopqrstuvwxyz"

class TopDown:
    def __init__(self, rng, max_depth=5):
        self.rng = rng; self.md = max_depth; self.ops = set()
    def gen(self):
        self.ops.clear()
        return self.statement(self.md)
    def statement(self, d):
        r = self.rng.random()
        if d <= 0:
            self.ops.add("empty"); return ";"
        if r < 0.30:
            self.ops.add("block"); return self.block(d-1)
        if r < 0.45:
            self.ops.add("if"); return "if " + self.pe(d-1) + " " + self.statement(d-1)
        if r < 0.55:
            self.ops.add("ifelse"); return ("if " + self.pe(d-1) + " " + self.statement(d-1)
                                            + " else " + self.statement(d-1))
        if r < 0.68:
            self.ops.add("while"); return "while " + self.pe(d-1) + " " + self.statement(d-1)
        if r < 0.76:
            self.ops.add("do"); return ("do " + self.statement(d-1) + " while "
                                        + self.pe(d-1) + ";")
        if r < 0.95:
            self.ops.add("exprstmt"); return self.expr(d-1) + ";"
        self.ops.add("empty"); return ";"
    def block(self, d):
        n = self.rng.randint(0, 3)
        inner = "".join(self.block_statement(d-1) for _ in range(n))
        return "{" + inner + "}"
    def block_statement(self, d):
        if self.rng.random() < 0.4:
            self.ops.add("decl"); return self.declaration(d)
        return self.statement(d)
    def declaration(self, d):
        v = self.rng.choice(ALPHA_TD)
        if self.rng.random() < 0.5:
            return "int " + v + "=" + self.expr(max(0, d-1)) + ";"
        return "int " + v + ";"
    def pe(self, d):
        return "(" + self.expr(d) + ")"
    def expr(self, d):
        if d > 0 and self.rng.random() < 0.3:
            self.ops.add("assign")
            return self.rng.choice(ALPHA_TD) + "=" + self.expr(d-1)
        return self.test(d)
    def test(self, d):
        if d > 0 and self.rng.random() < 0.3:
            self.ops.add("lt"); return self.sum(d-1) + "<" + self.sum(d-1)
        return self.sum(d)
    def sum(self, d):
        s = self.term(d)
        k = self.rng.randint(0, 2) if d > 0 else 0
        for _ in range(k):
            op = self.rng.choice("+-"); self.ops.add("sum")
            s += op + self.term(d-1)
        return s
    def term(self, d):
        r = self.rng.random()
        if d > 0 and r < 0.2:
            self.ops.add("paren"); return "(" + self.expr(d-1) + ")"
        if r < 0.6:
            self.ops.add("var"); return self.rng.choice(ALPHA_TD)
        self.ops.add("int"); return str(self.rng.randint(0, 9))


# --- controlled environment-aware top-down generator (RQ3 fourth cell) -------
# Same grammar and expansion probabilities as TopDown, but it carries a scope
# stack (a symbol table): declarations register a name in the current scope and
# variable uses are drawn from the in-scope set. Every program it emits is
# well-scoped (C1 declared-before-use, C2 no-redeclaration) BY CONSTRUCTION,
# with no solver and no backtracking -- the "disciplined top-down" cell the
# ablation needs, so validity can be attributed to tracking the environment
# rather than to the bottom-up direction or to an external solver.
class TopDownScoped:
    def __init__(self, rng, max_depth=5):
        self.rng = rng; self.md = max_depth; self.ops = set()
        self.scopes = [set()]
    def gen(self):
        self.ops.clear(); self.scopes = [set()]
        return self.statement(self.md)
    def _live(self):                      # all in-scope declared names
        s = set()
        for sc in self.scopes:
            s |= sc
        return s
    def _some_var(self):
        live = self._live()
        return self.rng.choice(sorted(live)) if live else None
    def _fresh_name(self):                # a name not declared in THIS scope (C2)
        avail = [c for c in ALPHA_TD if c not in self.scopes[-1]]
        return self.rng.choice(avail) if avail else None
    def statement(self, d):
        r = self.rng.random()
        if d <= 0:
            self.ops.add("empty"); return ";"
        if r < 0.30:
            self.ops.add("block"); return self.block(d-1)
        if r < 0.45:
            self.ops.add("if"); return "if " + self.pe(d-1) + " " + self.statement(d-1)
        if r < 0.55:
            self.ops.add("ifelse"); return ("if " + self.pe(d-1) + " " + self.statement(d-1)
                                            + " else " + self.statement(d-1))
        if r < 0.68:
            self.ops.add("while"); return "while " + self.pe(d-1) + " " + self.statement(d-1)
        if r < 0.76:
            self.ops.add("do"); return ("do " + self.statement(d-1) + " while "
                                        + self.pe(d-1) + ";")
        if r < 0.95:
            self.ops.add("exprstmt"); return self.expr(d-1) + ";"
        self.ops.add("empty"); return ";"
    def block(self, d):
        self.scopes.append(set())         # new scope hides inner decls
        n = self.rng.randint(0, 3)
        inner = "".join(self.block_statement(d-1) for _ in range(n))
        self.scopes.pop()
        return "{" + inner + "}"
    def block_statement(self, d):
        if self.rng.random() < 0.4:
            self.ops.add("decl"); return self.declaration(d)
        return self.statement(d)
    def declaration(self, d):
        v = self._fresh_name()
        if v is None:                     # this scope already declares all 26
            return self.statement(d)
        if self.rng.random() < 0.5:
            init = self.expr(max(0, d-1))  # initializer uses the OUTER environment
            self.scopes[-1].add(v)         # v becomes usable only after its decl
            return "int " + v + "=" + init + ";"
        self.scopes[-1].add(v)
        return "int " + v + ";"
    def pe(self, d):
        return "(" + self.expr(d) + ")"
    def expr(self, d):
        if d > 0 and self.rng.random() < 0.3:
            v = self._some_var()           # assignment target must be in scope
            if v is not None:
                self.ops.add("assign"); return v + "=" + self.expr(d-1)
        return self.test(d)
    def test(self, d):
        if d > 0 and self.rng.random() < 0.3:
            self.ops.add("lt"); return self.sum(d-1) + "<" + self.sum(d-1)
        return self.sum(d)
    def sum(self, d):
        s = self.term(d)
        k = self.rng.randint(0, 2) if d > 0 else 0
        for _ in range(k):
            op = self.rng.choice("+-"); self.ops.add("sum")
            s += op + self.term(d-1)
        return s
    def term(self, d):
        r = self.rng.random()
        if d > 0 and r < 0.2:
            self.ops.add("paren"); return "(" + self.expr(d-1) + ")"
        if r < 0.6:
            v = self._some_var()           # a var use, only if one is in scope
            if v is not None:
                self.ops.add("var"); return v
        self.ops.add("int"); return str(self.rng.randint(0, 9))
