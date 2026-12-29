#!/usr/bin/env python3
"""StatefulSpec: the DECISIVE test of option (b1) -- can a purely SYNTHESIZED
(bottom-up) effect summary prove per-iteration safety of a bounded loop that writes
an array through a pointer which may alias another pointer, and reread it the next
iteration? (codex's go/no-go construct.)

The attribute a fragment carries is now a small ABSTRACT STATE TRANSFORMER / EFFECT
SUMMARY, not just a value range:
  expr:  {lo, hi, needs_ptr}        -- value interval + whether it reads *p/*q
  stmt:  {ok, preserves, needs_ptr} -- preserves = the write keeps every array cell
                                       within [-CAP,CAP] (the loop invariant)
  body:  conjunction of its statements' {ok, preserves, needs_ptr}
  loop:  VALID iff body.ok and body.preserves  -- then the cell-in-range invariant
         is INDUCTIVE, so the loop is UB-free for ANY trip count; else BOTTOM.
The precondition (array initialized in range; p,q in-bounds) is discharged at
completion by the emitter, exactly as scriptsize-C discharges scope. Aliasing is
handled for free: both p,q point into A and the invariant keeps every cell in range,
so a write-through-p / read-through-q (even p==q) is always a defined, in-range int.

This is (b1): the engine itself discharges the stateful obligation via a synthesized
summary. Contrast (b2): the emitter would just CONSTRUCT a safe loop. Both are run by
stateful_poc.py; the unsafe-variant test shows synth returns BOTTOM exactly when the
program is really UB (cross-checked by ASan/UBSan).

Scope: x86-64 LP64, two's complement; array size N below.
"""
import os as _os, sys as _sys  # bootstrap: make Alki's src/ importable when run from anywhere
_d = _os.path.dirname(_os.path.abspath(__file__))
while _d != _os.path.dirname(_d) and not _os.path.isfile(_os.path.join(_d, 'src', 'grammar_bottomup.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'src'))
from realc_int_spec import _op_of, _combine, CAP, REDMOD

N = 8                                          # fixed array A[N]
INT_MIN, INT_MAX = -(2**31), 2**31 - 1
from grammar_bottomup import LangSpec


class StatefulSpec(LangSpec):
    name = "stateful"

    def seed_attr(self, nt, text):
        if nt == "acell":
            if text in ("*p", "*q"):
                return {"k": "e", "lo": -CAP, "hi": CAP, "needs_ptr": True}
            j = int(text[2:-1])                # A[j]
            if j < 0 or j >= N:                # OUT-OF-BOUNDS cell => BOTTOM
                return None
            return {"k": "e", "lo": -CAP, "hi": CAP, "needs_ptr": False}
        if nt == "lit":
            v = int(text)
            return {"k": "e", "lo": v, "hi": v, "needs_ptr": False}
        return None

    def synth(self, nt, alt, kids):
        if nt == "cexpr":
            if len(kids) == 1:
                return kids[0]
            op, reduces = _op_of(alt)
            a, b = kids[0], kids[1]
            pre = _combine(op, (a["lo"], a["hi"]), (b["lo"], b["hi"]))
            if pre is None or pre[0] < INT_MIN or pre[1] > INT_MAX:
                return None                    # operation could overflow int => BOTTOM
            lo, hi = (-(REDMOD - 1), REDMOD - 1) if reduces else pre
            return {"k": "e", "lo": lo, "hi": hi,
                    "needs_ptr": a["needs_ptr"] or b["needs_ptr"]}
        if nt == "stmt":
            txt = "".join(s["lit"] for s in alt if "lit" in s)
            e = kids[0] if kids else None
            writes = txt.startswith("*p =") or txt.startswith("A[")
            # SOUNDNESS: a direct `A[j] = ...` write must prove its DESTINATION index in-bounds,
            # not only its value range (codex). A literal j >= N is rejected (BOTTOM).
            if txt.startswith("A["):
                j = int(txt[2:txt.index("]")])
                if j < 0 or j >= N:
                    return None
            # a write preserves the loop invariant iff the stored value is in [-CAP,CAP]
            preserves = True if not writes else (e is not None and e["lo"] >= -CAP and e["hi"] <= CAP)
            needs_ptr = ("*p" in txt) or ("*q" in txt) or (e["needs_ptr"] if e else False)
            return {"k": "s", "ok": True, "preserves": preserves, "needs_ptr": needs_ptr}
        if nt == "body":
            if len(kids) == 1:
                s = kids[0]
                return {"k": "b", "ok": s["ok"], "preserves": s["preserves"], "needs_ptr": s["needs_ptr"]}
            a, b = kids[0], kids[1]
            return {"k": "b", "ok": a["ok"] and b["ok"],
                    "preserves": a["preserves"] and b["preserves"],
                    "needs_ptr": a["needs_ptr"] or b["needs_ptr"]}
        if nt == "loop":
            body = kids[0]
            if body["ok"] and body["preserves"]:   # invariant is INDUCTIVE => safe any trip count
                return {"k": "prog", "ok": True, "needs_ptr": body["needs_ptr"]}
            return None                             # BOTTOM: a write could break cell-in-range
        if nt == "start":
            return kids[0]
        return None

    def is_valid(self, attr):
        return attr.get("k") == "prog" and attr.get("ok") is True

    def store_key(self, nt, attr):
        return nt
