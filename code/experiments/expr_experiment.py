#!/usr/bin/env python3
"""
Phase-1 experiment on the Fandango `expr` grammar (recursive arithmetic):

    <start>  ::= <expr>
    <expr>   ::= <term> " + " <expr> | <term> " - " <expr> | <term>
    <term>   ::= <term> " * " <factor> | <term> " / " <factor> | <factor>
    <factor> ::= "+" <factor> | "-" <factor> | "(" <expr> ")" | <int>
    <int>    ::= <digit>+

Semantic constraint (the `where` an .fan would carry):
    the expression evaluates without division-by-zero and |value| <= BOUND.

The grammar over-approximates this language (it freely writes `x / (3-3)` and
huge products), so top-down generate-and-filter wastes work on invalid inputs.
Bottom-up composition checks the constraint AT COMPOSITION TIME, so every
emitted input is valid by construction, and it caches valid sub-expressions in
a pluggable store (mem / sqlite / lmdb) -- the component dictionary that
explodes and that we want to externalize.

This script runs ONE (mode, backend) configuration and prints a JSON line, so an
outer runner can isolate peak RSS per process.
"""
import os as _os, sys as _sys  # bootstrap: make Alki's src/ importable when run from anywhere
_d = _os.path.dirname(_os.path.abspath(__file__))
while _d != _os.path.dirname(_d) and not _os.path.isfile(_os.path.join(_d, 'src', 'grammar_bottomup.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'src'))
import argparse, json, os, re, struct, sys, tempfile, shutil, threading, time, random

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from stores import BACKENDS

BOUND = 10**9

class Invalid(Exception):
    pass

def trunc_div(a, b):
    if b == 0:
        raise Invalid
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q

def binop(op, a, b):
    if op == '+':
        v = a + b
    elif op == '-':
        v = a - b
    elif op == '*':
        v = a * b
    else:                      # '/'
        v = trunc_div(a, b)
    if abs(v) > BOUND:
        raise Invalid
    return v

# --- evaluator / constraint oracle (right-assoc, matches the grammar) --------
_TOK = re.compile(r"\s*(\d+|[+\-*/()])")

def tokenize(s):
    toks, i = [], 0
    while i < len(s):
        m = _TOK.match(s, i)
        if not m:
            raise SyntaxError(s)
        toks.append(m.group(1)); i = m.end()
    return toks

class _P:
    def __init__(self, toks):
        self.t = toks; self.i = 0
    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else None
    def eat(self):
        x = self.t[self.i]; self.i += 1; return x
    def expr(self):
        v = self.term()
        if self.peek() in ('+', '-'):
            op = self.eat()
            return binop(op, v, self.expr())
        return v
    def term(self):
        v = self.factor()
        if self.peek() in ('*', '/'):
            op = self.eat()
            return binop(op, v, self.term())
        return v
    def factor(self):
        p = self.peek()
        if p == '+':
            self.eat(); return self.factor()
        if p == '-':
            self.eat()
            v = self.factor()
            if abs(v) > BOUND:
                raise Invalid
            return -v
        if p == '(':
            self.eat(); v = self.expr(); self.eat(); return v
        return int(self.eat())

def evaluate(s):
    return _P(tokenize(s)).expr()

def is_valid(s):
    try:
        evaluate(s)
        return True
    except Invalid:
        return False
    except Exception:
        return False

# ---------------------------------------------------------------------------
# Peak-RSS sampler
# ---------------------------------------------------------------------------
class RssSampler(threading.Thread):
    def __init__(self, interval=0.05):
        super().__init__(daemon=True)
        import psutil
        self.proc = psutil.Process(); self.interval = interval
        self.peak = 0; self._halt = threading.Event()
    def run(self):
        while not self._halt.is_set():
            try:
                r = self.proc.memory_info().rss
                if r > self.peak: self.peak = r
            except Exception:
                pass
            self._halt.wait(self.interval)
    def stop(self):
        self._halt.set(); self.join()

# ---------------------------------------------------------------------------
# Naive top-down: random recursive expansion, then filter by the constraint.
# ---------------------------------------------------------------------------
OPS_USED_TD = set()
def gen_td(rng, max_depth):
    OPS_USED_TD.clear()
    def expr(d):
        if d <= 0:
            return term(0)
        r = rng.random()
        if r < 1/3:
            OPS_USED_TD.add("ADD"); return term(d-1) + " + " + expr(d-1)
        if r < 2/3:
            OPS_USED_TD.add("SUB"); return term(d-1) + " - " + expr(d-1)
        return term(d-1)
    def term(d):
        if d <= 0:
            return factor(0)
        r = rng.random()
        if r < 1/3:
            OPS_USED_TD.add("MUL"); return term(d-1) + " * " + factor(d-1)
        if r < 2/3:
            OPS_USED_TD.add("DIV"); return term(d-1) + " / " + factor(d-1)
        return factor(d-1)
    def factor(d):
        if d <= 0:
            return integer()
        r = rng.random()
        if r < 0.22:
            OPS_USED_TD.add("UPLUS"); return "+" + factor(d-1)
        if r < 0.44:
            OPS_USED_TD.add("NEG"); return "-" + factor(d-1)
        if r < 0.66:
            OPS_USED_TD.add("PAREN"); return "(" + expr(d-1) + ")"
        return integer()
    def integer():
        OPS_USED_TD.add("INT")
        ndig = rng.choice([1, 1, 1, 2])
        return "".join(rng.choice("0123456789") for _ in range(ndig))
    return expr(max_depth)

def run_td(candidates, depth, seed):
    rng = random.Random(seed)
    sampler = RssSampler(); sampler.start()
    t0 = time.perf_counter()
    generated = valid = 0
    seen = set()
    ops = set()
    for _ in range(candidates):
        s = gen_td(rng, depth)
        ops |= OPS_USED_TD
        generated += 1
        if is_valid(s):
            valid += 1
            seen.add(s)
    elapsed = time.perf_counter() - t0
    sampler.stop()
    return {
        "mode": "td", "backend": "-", "generated": generated,
        "valid": valid, "distinct_valid": len(seen),
        "validity_rate": round(valid / generated, 4) if generated else 0,
        "seconds": round(elapsed, 3),
        "valid_per_sec": round(valid / elapsed) if elapsed else None,
        "distinct_valid_per_sec": round(len(seen) / elapsed) if elapsed else None,
        "peak_rss_mb": round(sampler.peak / 1024**2, 1),
        "disk_mb": 0.0,
        "ops_covered": sorted(ops),
    }

# ---------------------------------------------------------------------------
# Bottom-up store-backed: compose only VALID sub-expressions; cache in store.
# payload = struct(">q", value) + utf8(expr string).  gkey bucket = 0 (ALL).
# Every emitted component is a valid <start> input (start ::= expr).
# ---------------------------------------------------------------------------
import array as _arr
HDR = struct.Struct(">q")
def enc(value, s):
    return HDR.pack(value) + s.encode()
def dec(payload):
    return HDR.unpack(payload[:8])[0], payload[8:].decode()

def run_bu(backend, n_budget, max_len, round_cap, storedir=None):
    tmp = storedir or tempfile.mkdtemp(prefix="expr_")
    if backend == "mem":
        path = None
    elif backend == "sqlite":
        path = os.path.join(tmp, "c.db")
    else:
        path = os.path.join(tmp, "lmdb")
    store = BACKENDS[backend](path)
    ops = set()
    attempts = 0

    sampler = RssSampler(); sampler.start()
    t0 = time.perf_counter()

    # seeds: integer literals 0..12 (valid <int> factors)
    delta = _arr.array("q")
    for v in range(0, 13):
        i = store.add(0, enc(v, str(v)))
        delta.append(i)
    ops.add("INT")
    store.flush()

    rounds = 0
    stop = False
    GKEY = 0
    while delta and store.count() < n_budget and rounds < round_cap:
        rounds += 1
        new = _arr.array("q")
        delta_set = set(delta)

        def emit(value, s):
            nonlocal stop
            if len(s) > max_len:
                return True
            i = store.add(GKEY, enc(value, s))
            new.append(i)
            if store.count() >= n_budget:
                stop = True
            return not stop

        # unary minus on delta (cheap, adds structure/diversity)
        for did in delta:
            if stop: break
            v, s = dec(store.get(did))
            try:
                nv = binop('-', 0, v)       # -v with bound check
            except Invalid:
                continue
            ops.add("NEG")
            if not emit(nv, "-(" + s + ")"):
                break

        # binary: at least one operand in delta (semi-naive).
        # (delta x ALL) covers delta-left; (ALL\delta x delta) covers delta-right.
        if not stop:
            for aid in delta:                       # delta on the left
                if stop: break
                av, as_ = dec(store.get(aid))
                for bid, bpay in store.all_payloads():
                    if stop: break
                    bv, bs = dec(bpay)
                    for op in ('+', '-', '*', '/'):
                        attempts += 1
                        try:
                            rv = binop(op, av, bv)
                        except Invalid:
                            continue
                        ops.add({'+':'ADD','-':'SUB','*':'MUL','/':'DIV'}[op])
                        if not emit(rv, "(" + as_ + ") " + op + " (" + bs + ")"):
                            break
                    if stop: break

        if not stop:
            for bid in delta:                       # delta on the right, old-left
                if stop: break
                bv, bs = dec(store.get(bid))
                for aid, apay in store.all_payloads():
                    if aid in delta_set:            # already covered above
                        continue
                    if stop: break
                    av, as_ = dec(apay)
                    for op in ('+', '-', '*', '/'):
                        attempts += 1
                        try:
                            rv = binop(op, av, bv)
                        except Invalid:
                            continue
                        ops.add({'+':'ADD','-':'SUB','*':'MUL','/':'DIV'}[op])
                        if not emit(rv, "(" + as_ + ") " + op + " (" + bs + ")"):
                            break
                    if stop: break

        store.flush()
        ops.add("PAREN")
        delta = new

    elapsed = time.perf_counter() - t0
    n = store.count()
    disk = store.disk_bytes()
    sampler.stop()

    # sample a few outputs + sanity-check they are all valid
    samples, bad = [], 0
    for k in range(min(500, n)):
        idx = n - 1 - k
        v, s = dec(store.get(idx))
        if k < 3:
            samples.append(s if len(s) < 80 else s[:77] + "...")
        if not is_valid(s):
            bad += 1
    store.close()
    if not storedir and backend != "mem":
        shutil.rmtree(tmp, ignore_errors=True)

    return {
        "mode": "bu", "backend": backend,
        "n_components": n, "rounds": rounds,
        "attempts": attempts,
        "yield_rate": round(n / attempts, 4) if attempts else None,
        "invalid_emitted": bad,
        "seconds": round(elapsed, 3),
        "valid_per_sec": round(n / elapsed) if elapsed else None,
        "peak_rss_mb": round(sampler.peak / 1024**2, 1),
        "disk_mb": round(disk / 1024**2, 1),
        "ops_covered": sorted(ops),
        "samples": samples,
    }

# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", required=True, choices=["td", "bu"])
    ap.add_argument("--backend", default="mem", choices=list(BACKENDS))
    ap.add_argument("--n", type=int, default=500_000)        # bu budget
    ap.add_argument("--candidates", type=int, default=500_000)  # td budget
    ap.add_argument("--depth", type=int, default=6)
    ap.add_argument("--max-len", type=int, default=2000)
    ap.add_argument("--round-cap", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--storedir", default=None)
    args = ap.parse_args()
    if args.mode == "td":
        out = run_td(args.candidates, args.depth, args.seed)
    else:
        out = run_bu(args.backend, args.n, args.max_len, args.round_cap, args.storedir)
    print(json.dumps(out))

if __name__ == "__main__":
    main()
