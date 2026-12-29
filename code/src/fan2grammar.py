#!/usr/bin/env python3
"""
PREPARATION STEP (not training): convert a Fandango `.fan` grammar into our own
normalized grammar in a standard format, with 1:1 production correspondence.

We read ONLY the context-free productions (`<nt> ::= ...`) from the .fan; the
semantic `where` constraints are handled separately by the generator. The output
is a normalized grammar as JSON:

    {"order": [nt, ...],
     "rules": {nt: [ alternative, ... ], ...}}
where each alternative is a list of symbols, and a symbol is
    {"nt": "name"}         a nonterminal reference
    {"lit": "text"}        a terminal literal (exact, incl. internal spaces)

Guarantees for fairness: no production is dropped, merged, or added; literals are
preserved verbatim (so no spaces are inserted between concatenated symbols). A
`.bnf` rendering is also written for human 1:1 inspection against the .fan.

Usage: python3 fan2grammar.py path/to/x.fan [outdir]
"""
import json, os, re, sys

def split_top_level(s, sep="|"):
    """Split on `sep` that is NOT inside quotes (escape-aware: a backslash inside
    a quoted string escapes the next char, so an escaped quote does not close)."""
    out, buf, q = [], [], None
    i = 0
    while i < len(s):
        c = s[i]
        if q:
            buf.append(c)
            if c == "\\" and i + 1 < len(s):      # escape: consume next char raw
                buf.append(s[i + 1]); i += 2; continue
            if c == q:
                q = None
        elif c in "\"'":
            q = c; buf.append(c)
        elif c == sep:
            out.append("".join(buf)); buf = []
        else:
            buf.append(c)
        i += 1
    out.append("".join(buf))
    return out

def unescape(s):
    """Interpret standard backslash escapes in a .fan quoted literal, matching
    Fandango/Python string semantics for the escapes these grammars use."""
    out, i, n = [], 0, len(s)
    simple = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\",
              '"': '"', "'": "'", "0": "\0", "f": "\f", "v": "\v", "b": "\b"}
    while i < n:
        if s[i] == "\\" and i + 1 < n:
            nxt = s[i + 1]
            if nxt in simple:
                out.append(simple[nxt]); i += 2; continue
            # unknown escape: keep both chars verbatim (e.g. reST "\_", "\*")
            out.append("\\"); out.append(nxt); i += 2; continue
        out.append(s[i]); i += 1
    return "".join(out)

def tokenize_alt(alt):
    """Turn one alternative string into a list of symbols."""
    syms, i, n = [], 0, len(alt)
    while i < n:
        c = alt[i]
        if c.isspace():
            i += 1; continue
        if c == "<":                                   # <nonterminal>
            j = alt.index(">", i)
            syms.append({"nt": alt[i+1:j]}); i = j + 1
        elif c in "\"'":                               # "literal" / 'literal'
            j = i + 1
            buf = []
            while j < n and alt[j] != c:
                if alt[j] == "\\" and j + 1 < n:       # escape: take next char raw
                    buf.append(alt[j]); buf.append(alt[j+1]); j += 2; continue
                buf.append(alt[j]); j += 1
            syms.append({"lit": unescape("".join(buf))}); i = j + 1
        else:
            # bare token (shouldn't occur in these grammars) -> treat as literal word
            j = i
            while j < n and not alt[j].isspace() and alt[j] not in "<\"'":
                j += 1
            tok = alt[i:j]
            if tok:
                syms.append({"lit": tok})
            i = j
    return syms

def parse_fan(path):
    rules, order = {}, []
    for raw in open(path):
        line = raw.rstrip("\n")
        if "::=" not in line:
            continue
        stripped = line.strip()
        if stripped.startswith("#") or stripped.startswith("where"):
            continue
        lhs, rhs = line.split("::=", 1)
        m = re.match(r"\s*<([^>]+)>\s*$", lhs)
        if not m:
            continue                                   # not a plain production head
        nt = m.group(1)
        # Strip a trailing UNQUOTED ';' rule terminator (standard .fan syntax).
        # A quoted literal ';' ends with a quote char, so this never eats one.
        rhs_stripped = rhs.rstrip()
        if rhs_stripped.endswith(";"):
            rhs = rhs_stripped[:-1]
        alts = []
        for a in split_top_level(rhs):
            toks = tokenize_alt(a)
            if not toks and ('""' in a or "''" in a):
                toks = [{"lit": ""}]               # genuine epsilon alternative
            alts.append(toks)
        rules[nt] = alts
        order.append(nt)
    return {"order": order, "rules": rules}

def to_bnf(g):
    lines = []
    for nt in g["order"]:
        alts = []
        for alt in g["rules"][nt]:
            if not alt:
                alts.append('""')
                continue
            parts = []
            for s in alt:
                parts.append("<%s>" % s["nt"] if "nt" in s else '"%s"' % s["lit"])
            alts.append(" ".join(parts))
        lines.append("<%s> ::= %s" % (nt, " | ".join(alts)))
    return "\n".join(lines)

def main():
    if len(sys.argv) < 2:
        print("usage: fan2grammar.py x.fan [outdir]"); sys.exit(1)
    fan = sys.argv[1]
    outdir = sys.argv[2] if len(sys.argv) > 2 else os.path.dirname(os.path.abspath(__file__))
    g = parse_fan(fan)
    base = os.path.splitext(os.path.basename(fan))[0]
    jpath = os.path.join(outdir, base + ".grammar.json")
    bpath = os.path.join(outdir, base + ".bnf")
    json.dump(g, open(jpath, "w"), indent=2)
    open(bpath, "w").write(to_bnf(g) + "\n")
    nalts = sum(len(v) for v in g["rules"].values())
    print(f"nonterminals: {len(g['order'])}  total alternatives: {nalts}")
    print("wrote", jpath, "and", bpath)
    print("\n--- normalized BNF (inspect 1:1 vs the .fan) ---")
    print(to_bnf(g))

if __name__ == "__main__":
    main()
