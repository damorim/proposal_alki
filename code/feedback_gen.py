#!/usr/bin/env python3
"""
Unified feedback-directed bottom-up generation.

ONE pool, ONE mechanism. The pool holds composable units of two kinds:
  * generated crash-prone feature families (vector_size, huge builtin args, unroll,
    by-value aggregates) -- the needles, carrying an adversarial literal;
  * self-contained real-program fragments harvested from seeds -- the inert haystack
    and the diverse feature surface (identical in the adversarial and benign builds,
    so they are context, not the attribution difference).

A single novelty signal (new compiler behavior; a crash is its peak) rewards the units
a program used. Selection is softmax over each unit's shrunk mean reward -- so
exploration (unexplored units keep a prior chance) and exploitation (units that reached
novelty are favored) fall out of ONE rule. `policy="uniform"` ignores the reward and
selects uniformly over the SAME pool: the no-feedback control. This extends Randoop's
feedback-directed component pool to grammar fragments, novelty measured in the compiler.
"""
import random, math, json

ADV = ["-1", "-8", "0", "2147483648", "4294967296",
       "9223372036854775807", "18446744073709551615", "-2147483648"]

def _g(a, b, place): return (a, b, place)

# the needles: generated crash-prone families  id -> f(name, adv) -> (adv, ben, place)
GEN_FAMILIES = {
  "vector_size": lambda n,a: _g("int %s __attribute__((vector_size(%s)));"%(n,a),
                                "int %s __attribute__((vector_size(4)));"%n, "decl"),
  "array":       lambda n,a: _g("int %s[%s];"%(n,a), "int %s[4];"%n, "decl"),
  "bitfield":    lambda n,a: _g("struct{int f:%s;}%s;"%(a,n), "struct{int f:4;}%s;"%n, "decl"),
  "aligned":     lambda n,a: _g("int %s __attribute__((aligned(%s)));"%(n,a),
                                "int %s __attribute__((aligned(4)));"%n, "decl"),
  "bi_eh":    lambda n,a: _g("  (void)__builtin_eh_return_data_regno(%s);"%a,
                             "  (void)__builtin_eh_return_data_regno(0);", "body"),
  "bi_frame": lambda n,a: _g("  (void)__builtin_frame_address(%s);"%a,
                             "  (void)__builtin_frame_address(0);", "body"),
  "bi_ret":   lambda n,a: _g("  (void)__builtin_return_address(%s);"%a,
                             "  (void)__builtin_return_address(0);", "body"),
  "unroll":   lambda n,a: _g("#pragma GCC unroll(%s)\n  for(int __u=0;__u<2;++__u){}"%a,
                             "#pragma GCC unroll(4)\n  for(int __u=0;__u<2;++__u){}", "body"),
  "struct_byval": lambda n,a: _g(
        "struct S%s{unsigned char a[%s];};extern void chk%s(struct S%s);void ps%s(struct S%s s){chk%s(s);}"%(n,a,n,n,n,n,n),
        "struct S%s{unsigned char a[4];};extern void chk%s(struct S%s);void ps%s(struct S%s s){chk%s(s);}"%(n,n,n,n,n,n),
        "top"),
}

class FeedbackGen:
    def __init__(self, pool_path=None, policy="feedback", seed=0,
                 prior_r=0.5, prior_n=5.0, temp=0.3):
        self.rng = random.Random(seed); self.policy = policy
        self.PR, self.PN, self.TEMP = prior_r, prior_n, temp
        self.arms = []                       # (id, kind, payload)
        for fid, fn in GEN_FAMILIES.items():
            self.arms.append((fid, "gen", fn))
        if pool_path:
            for e in json.load(open(pool_path)):
                self.arms.append((e["id"], "seed", e["frag"]))
        self.ids = [a[0] for a in self.arms]
        self.idx = {a[0]: i for i, a in enumerate(self.arms)}
        self.n = {i: 0 for i in self.ids}; self.r = {i: 0.0 for i in self.ids}
        self.T = 0; self.seen = set()

    def _value(self, i):                     # shrunk mean reward (prior pulls to PR/PN)
        return (self.r[i] + self.PR) / (self.n[i] + self.PN)

    def _select(self, k):
        pool = list(self.ids)
        if self.policy == "uniform":
            return self.rng.sample(pool, min(k, len(pool)))
        if self.policy == "greedy":                          # pure exploit: top-k by value
            self.rng.shuffle(pool)
            return sorted(pool, key=self._value, reverse=True)[:min(k, len(pool))]
        chosen = []
        for _ in range(min(k, len(pool))):
            vals = [self._value(i) for i in pool]
            mx = max(vals)                                    # numerically stable softmax
            ws = [math.exp((v - mx) / self.TEMP) for v in vals]
            tot = sum(ws); x = self.rng.random() * tot; acc = 0.0; pick = 0
            for j, w in enumerate(ws):
                acc += w
                if acc >= x: pick = j; break
            chosen.append(pool.pop(pick))
        return chosen

    def generate(self):
        k = self.rng.randint(4, 9)
        used = self._select(k)
        ta, tb, da, db, ba, bb = [], [], [], [], [], []
        for j, aid in enumerate(used):
            _, kind, payload = self.arms[self.idx[aid]]
            if kind == "seed":
                ta.append(payload); tb.append(payload)
            else:
                nm = "g%d" % j; av = self.rng.choice(ADV)
                al, bl, place = payload(nm, av)
                tgt_a = ta if place == "top" else da if place == "decl" else ba
                tgt_b = tb if place == "top" else db if place == "decl" else bb
                tgt_a.append(al); tgt_b.append(bl)
        def build(top, dec, bod):
            return ("\n".join(top) + "\n" + "\n".join(dec) +
                    "\nint __bx_main(void){\n" + "\n".join(bod) + "\n  return 0;\n}\n")
        return build(ta, da, ba), build(tb, db, bb), used

    def observe(self, used, behavior, is_crash):
        self.T += 1; nov = 0.0
        if behavior and behavior not in self.seen:
            self.seen.add(behavior); nov = 8.0 if is_crash else 1.0
        # A crash is caused by a generated family's adversarial literal -- seed fragments
        # are identical in the benign build -- so crash-credit goes to generated arms only.
        # (All used arms still count as 'tried', so a seed frag co-occurring with a crash
        #  gets its mean reward pulled down, not up.)
        for i in used:
            self.n[i] += 1
            if is_crash and self.arms[self.idx[i]][1] != "gen":
                continue
            self.r[i] += nov

    def credit(self, units, amount):         # explore reward: coverage delta -> units used
        for i in units:
            self.n[i] += 1; self.r[i] += amount

    def top_families(self, k=9):             # report the generated arms' learned value
        gen = [a[0] for a in self.arms if a[1] == "gen"]
        return [(i, round(self._value(i), 2)) for i in
                sorted(gen, key=self._value, reverse=True)[:k]]
