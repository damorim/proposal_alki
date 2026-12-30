#!/usr/bin/env python3
"""RealCRichSpec (v3): the shared-engine real-C attribute theory, extended with the construct
FAMILIES that drive compiler coverage -- because the coverage lever is construct variety, not more
programs or better ordering (measured: more programs saturate; diverse-ordering ~ random). On top of
signed/unsigned int, arrays, struct, vectors, if/else, for(up/down), while, do-while, switch, ternary,
&&/||, bitwise, shifts, div/mod, casts, pointer-read, globals, helper call, this v3 adds: long and
unsigned __int128 arithmetic, bounded double (FP/SSE), a punned union, an enum, goto, and memcpy/memset
builtins. Same engine (grammar_bottomup.py); still valid, type-correct, UB-FREE BY CONSTRUCTION.

UB-freedom of the v3 additions (validated by UBSan+ASan, which include float-cast-overflow):
  * long  : operands reduced mod 1e9+7; li*si <= 1e9*3e4 = 3e13 < LONG_MAX, no overflow.
  * u128  : defined modular wrap.
  * double: leaves in [-1000,1000]; fp = (leaf op leaf) in [-1e6,1e6]; folded via (int), |fp|<2^31
            so the cast is in range (no float-cast-overflow). No deep FP nesting (fp takes only dvars).
  * union : read of the unsigned member is defined; initialized.
  * enum  : an enum object with a value in its range.
  * goto  : forward jump to a label later in the same block.
  * memcpy/memset: fixed buffers of equal size; index masked (& 7) in-bounds.
"""
import random
from grammar_bottomup import LangSpec

CAP = 30000
REDMOD = CAP + 1
LRED = 10**9 + 7
INT_LO, INT_HI = -(2**31), 2**31 - 1
UINT_HI = 2**32 - 1
ARR_N = 8
SVAR = {"si0": (-CAP, CAP), "si1": (-CAP, CAP), "sh0": (-CAP, CAP), "ch0": (-128, 127)}
UVAR = {"ui0": (0, CAP), "ui1": (0, CAP)}
LVAR = {"ln0", "ln1"}
WVAR = {"w0"}
DVAR = {"dd0", "dd1"}
VVAR = {"vv0", "vv1"}
SFIELD = {"st.a": (-CAP, CAP), "st.b": (-CAP, CAP), "st.c": (-128, 127)}
SGLOBAL = {"gi0": (-CAP, CAP)}
UGLOBAL = {"gu0": (0, CAP)}


def _op_of(alt):
    lits = [s["lit"] for s in alt if "lit" in s]
    for tok in (" + ", " - ", " * "):
        if tok in lits:
            return tok.strip()
    return None


def _combine(op, a, b):
    lo1, hi1 = a; lo2, hi2 = b
    if op == "+": return (lo1 + lo2, hi1 + hi2)
    if op == "-": return (lo1 - hi2, hi1 - lo2)
    if op == "*":
        c = [lo1 * lo2, lo1 * hi2, hi1 * lo2, hi1 * hi2]
        return (min(c), max(c))
    return None


class RealCRichSpec(LangSpec):
    name = "real-c-rich"

    def seed_attr(self, nt, text):
        if nt == "svar":
            lo, hi = SVAR[text]; return ("int", lo, hi)
        if nt == "slit":
            v = int(text); return ("int", v, v)
        if nt == "uvar":
            lo, hi = UVAR[text]; return ("unsigned", lo, hi)
        if nt == "ulit":
            v = int(text.rstrip("u")); return ("unsigned", v, v)
        if nt == "lvar":
            return ("long", -CAP, CAP) if text in LVAR else None
        if nt == "wvar":
            return ("u128",) if text in WVAR else None
        if nt == "dvar":
            return ("double",) if text in DVAR else None
        if nt == "vvar":
            return ("vec",) if text in VVAR else None
        if nt == "si":
            if text in SFIELD:
                lo, hi = SFIELD[text]; return ("int", lo, hi)
            if text in SGLOBAL:
                lo, hi = SGLOBAL[text]; return ("int", lo, hi)
            if text == "en":
                return ("int", 0, 2)                  # enum value
            if text.startswith("pread(&"):
                return ("int", -CAP, CAP)
        if nt == "ui":
            if text in UGLOBAL:
                lo, hi = UGLOBAL[text]; return ("unsigned", lo, hi)
            if text == "un.u":
                return ("unsigned", 0, UINT_HI)       # union member read (defined)
        if nt == "stmt":
            return ("stmt",)                          # any pure-literal statement form (while/do/opt-loops/builtins)
        return None

    def synth(self, nt, alt, kids):
        if nt == "start":
            return ("prog", kids[0][1])
        if nt == "stmts":
            return ("stmts", 1 if len(kids) == 1 else 1 + kids[1][1])
        if nt == "stmt":
            return ("stmt",)
        if nt == "cmp":
            return ("bool",)

        if nt == "si":
            lits = [s["lit"] for s in alt if "lit" in s]
            if any(l.startswith("hfn(") for l in lits):
                return ("int", -CAP, CAP)
            if len(kids) == 3:
                return ("int", -CAP, CAP)              # ternary
            if len(kids) == 1:
                if any(l.startswith("(int)(") for l in lits):
                    return ("int", -CAP, CAP)          # cast from unsigned or long, both reduced into range
                if any(l.startswith("arr[") for l in lits):
                    return ("int", -CAP, CAP)
                return kids[0]                         # svar | slit pass-through
            op = _op_of(alt)                           # binary +/-/*
            pre = _combine(op, (kids[0][1], kids[0][2]), (kids[1][1], kids[1][2]))
            if pre is None or pre[0] < INT_LO or pre[1] > INT_HI:
                return None
            return ("int", -(REDMOD - 1), REDMOD - 1)

        if nt == "ui":
            lits = [s["lit"] for s in alt if "lit" in s]
            if len(kids) == 1:
                if any(l.startswith("(unsigned)(") for l in lits):
                    return ("unsigned", 0, UINT_HI)    # cast from signed
                return kids[0]                         # uvar pass-through
            return ("unsigned", 0, UINT_HI)            # any 2-operand unsigned op: defined

        if nt == "li":
            lits = [s["lit"] for s in alt if "lit" in s]
            if len(kids) == 1:
                if any(l.startswith("((long)") for l in lits):
                    return ("long", -CAP, CAP)         # (long) si
                return kids[0]                         # lvar pass-through
            return ("long", -(LRED - 1), LRED - 1)     # (li + li)%1e9+7 or (li * si)%1e9+7: no overflow

        if nt == "wi":
            return ("u128",)                           # defined modular wrap (and (u128)ui cast)

        if nt == "fp":
            return ("double",)                         # (dvar op dvar): in [-1e6,1e6]

        if nt == "vec":
            if len(kids) == 1:
                return kids[0]
            return ("vec",)
        return None

    def is_valid(self, attr):
        return attr[0] == "prog" and attr[1] >= 1

    def store_key(self, nt, attr):
        return nt

    def emit(self, comp, n, seed=0, target_len=480, **kw):
        rng = random.Random(seed)
        stmts = list(comp["stmt"].keys())
        # optimization-triggering stmts: anything touching the global arrays/vectors or a builtin
        # (loops over ga/gb/fa/fb drive the vectorizer, ivopts, data-ref, match.pd folding, and SSE).
        def is_opt(s):
            return ("ga[" in s or "gb[" in s or "fa[" in s or "fb[" in s
                    or "__builtin" in s or "vv0" in s or "vv1" in s or s.startswith("{int ov")
                    or "gadd(" in s or "gmix(" in s or "grec(" in s or "ld0" in s or "ld1" in s
                    or "gbf" in s or "gat" in s or "gfp[" in s or "gc[" in s or "vadd(" in s
                    or "cgoto(" in s or "convertvector" in s or "__atomic" in s or "vla[" in s
                    or "gnodes" in s or "alloca" in s or "sjlj(" in s or "gq" in s or "vsum_i(" in s
                    or "prefetch" in s or "memmove" in s or "memcmp" in s or "fma(" in s
                    or "_Complex" in s or "__real__" in s or "volatile" in s or "nf(" in s
                    or "unreachable" in s or "__builtin_pow" in s or "... " in s
                    or "__builtin_ffs" in s or "__builtin_strlen" in s or "__builtin_sqrt" in s
                    or "h_o2(" in s or "h_sra(" in s or "h_sse(" in s or "h_many(" in s or "h_ni(" in s
                    or "h_unroll(" in s or "h_vect(" in s or "h_x87(" in s
                    or "snprintf" in s or "qsort(" in s or "malloc(" in s or "strlen(" in s
                    or "gmat" in s or "gsimd(" in s or "sin(" in s or "pow(" in s
                    or "vf4_t" in s or "vd2_t" in s or "vc16_t" in s or "vs8_t" in s or "vi8_t" in s or "vl2_t" in s)
        opt = [s for s in stmts if is_opt(s)]
        ctrl = [s for s in stmts if s.startswith(("if(", "for(", "while(", "switch(", "{int k")) and s not in set(opt)]
        plain = [s for s in stmts if s not in set(ctrl) | set(opt)]
        if not stmts:
            return []
        def make_body():
            # guarantee each program exercises the optimization triggers (vectorizer/SLP, reductions,
            # builtins) -- these drive middle/back-end coverage, which uniform sampling dilutes.
            parts = [rng.choice(opt) for _ in range(min(6, len(opt)))] if opt else []
            L = sum(len(p) for p in parts)
            while L < target_len:
                pool = ctrl if (ctrl and rng.random() < 0.5) else (plain or stmts)
                s = rng.choice(pool); parts.append(s); L += len(s)
            rng.shuffle(parts)
            return "".join(parts)
        def make_funcs(rng):
            ops = ["+","-","*","^","&","|"]
            bodies = []
            for _ in range(rng.randint(4,8)):
                o1=rng.choice(ops); o2=rng.choice(ops); c1=rng.randint(1,97); c2=rng.randint(1,251)
                sh=rng.randint(0,3)
                if sh==0: b="return (unsigned)((a %s b) %s %du) + ga[a&63];" % (o1,o2,c1)
                elif sh==1: b="unsigned t=a; for(int i=0;i<%d;i++) t=(t %s b) %s %du; return t+gb[b&63];" % (rng.randint(2,8),o1,o2,c2)
                elif sh==2: b="return a>b?(a %s %du):(b %s %du);" % (o1,c1,o2,c2)
                else: b="unsigned t=0; for(int i=0;i<16;i++) t += (a %s (unsigned)i) %s (b|1u); return t;" % (o1,o2)
                bodies.append(b)
            if len(bodies)>=2: bodies.append(bodies[0])
            funcs=""; calls=[]
            for k,b in enumerate(bodies):
                funcs += "static unsigned genf%d(unsigned a,unsigned b){ %s }\n" % (k,b)
                if rng.random()<0.3: calls.append("s+=genf%d(12345u,678u);" % k)
                else: calls.append("s+=genf%d(s,ga[%d&63]);" % (k,k))
            return funcs, "".join(calls)
        out = []
        for _ in range(n):
            body = make_body()
            gfuncs, gcalls = make_funcs(rng)
            body = body + gcalls
            arr = ", ".join(str(rng.randint(-CAP, CAP)) for _ in range(ARR_N))
            vv = lambda: "{%s}" % ", ".join("%du" % rng.randint(0, CAP) for _ in range(4))
            env = (
                "  int arr[%d] = {%s}; int arr2[%d] = {0};\n"
                "  struct S st = {%d, %d, %d};\n"
                "  union U un; un.u = %du;\n"
                "  enum E en = EB;\n"
                "  int si0=%d, si1=%d; short sh0=%d; char ch0=%d;\n"
                "  unsigned ui0=%du, ui1=%du;\n"
                "  long ln0=%d, ln1=%d;\n"
                "  unsigned __int128 w0 = (unsigned __int128)%duLL;\n"
                "  double dd0=%d.5, dd1=%d.25;\n"
                "  long double ld0=%d.5L, ld1=%d.25L;\n"
                "  vec_t vv0 = %s, vv1 = %s;\n" % (
                    ARR_N, arr, ARR_N,
                    rng.randint(-CAP, CAP), rng.randint(-CAP, CAP), rng.randint(-128, 127),
                    rng.randint(0, CAP),
                    rng.randint(-CAP, CAP), rng.randint(-CAP, CAP),
                    rng.randint(-CAP, CAP), rng.randint(-128, 127),
                    rng.randint(0, CAP), rng.randint(0, CAP),
                    rng.randint(-CAP, CAP), rng.randint(-CAP, CAP),
                    rng.randint(0, CAP),
                    rng.randint(-1000, 1000), rng.randint(-1000, 1000),
                    rng.randint(-1000, 1000), rng.randint(-1000, 1000),
                    vv(), vv()))
            out.append(
                "#include <stdio.h>\n"
                "#include <stdlib.h>\n"
                "#include <string.h>\n"
                "#include <math.h>\n"
                "typedef unsigned vec_t __attribute__((vector_size(16)));\n"
                "typedef unsigned v8u_t __attribute__((vector_size(32)));\n"
                "typedef int vi4_t __attribute__((vector_size(16)));\n"
                "struct BF { unsigned a:5; unsigned b:11; unsigned c:16; };\n"
                "struct Node { int v; int nxt; };\n"
                "struct S { int a; short b; char c; };\n"
                "union U { unsigned u; int i; float f; };\n"
                "enum E { EA, EB, EC };\n"
                "typedef unsigned U32; typedef long long I64;\n"
                "typedef struct Pt { int x, y; } Pt;\n"
                "typedef int (*binop)(int,int);\n"
                "typedef float vf4_t __attribute__((vector_size(16)));\n"
                "typedef double vd2_t __attribute__((vector_size(16)));\n"
                "typedef signed char vc16_t __attribute__((vector_size(16)));\n"
                "typedef short vs8_t __attribute__((vector_size(16)));\n"
                "typedef long vl2_t __attribute__((vector_size(16)));\n"
                "typedef int vi8_t __attribute__((vector_size(32)));\n"
                "static const int gconst[8]={2,3,5,7,11,13,17,19};\n"
                "int gmat[8][8];\n"
                "float fva[64], fvb[64];\n"
                "static unsigned vsum(vec_t v){ return v[0]+v[1]+v[2]+v[3]; }\n"
                "static int hfn(int a,int b){ return (int)(((long)a*(long)b)%%30001); }\n"
                "static int pread(const int*p){ return *p; }\n"
                "static int gadd(int a,int b){ return (int)(((long)a+(long)b)%%30001); }\n"
                "static unsigned gmix(unsigned x){ return x*2654435761u ^ (x>>15); }\n"
                "static int grec(int n){ return n<=0?0:grec(n-1)+n; }\n"
                "static int fsub(int a,int b){ return (int)(((long)a-(long)b)%%30001); }\n"
                "static int fmul2(int a,int b){ return (int)(((long)a*(long)b)%%30001); }\n"
                "static int (*const gfp[3])(int,int) = { gadd, fsub, fmul2 };\n"
                "static void vadd(unsigned *restrict d,const unsigned *restrict a,const unsigned *restrict b){ for(int i=0;i<64;i++) d[i]=a[i]+b[i]; }\n"
                "static unsigned cgoto(unsigned x){ static void *lbl[3]={&&A,&&B,&&C}; goto *lbl[x%%3u]; A: return x+1u; B: return x+2u; C: return x+3u; }\n"
                "static void *gjb[5];\n"
                "static unsigned sjlj(unsigned x){ if(__builtin_setjmp(gjb)==0){ if(x&1u) __builtin_longjmp(gjb,1); return x+3u; } return x+7u; }\n"
                "static int vsum_i(int c,...){ __builtin_va_list ap; __builtin_va_start(ap,c); int t=0; for(int i=0;i<c;i++) t+=__builtin_va_arg(ap,int); __builtin_va_end(ap); return t; }\n"
                "static int __attribute__((optimize(\"O2\"))) h_o2(int a,int b){ return (int)(((long)a*b+a-b)%%30001); }\n"
                "static int __attribute__((optimize(\"O1\"))) h_o1(int a,int b){ int t=a; for(int i=0;i<4;i++) t=(t*3+b)%%30001; return t; }\n"
                "static int __attribute__((optimize(\"O3\"))) h_o3(int a,int b){ int t=0; for(int i=0;i<8;i++) t+=((a+i)*(b-i))%%251; return t; }\n"
                "static int __attribute__((optimize(\"O0\"))) h_o0(int a,int b){ return a>b?(a%%97):(b%%89); }\n"
                "static int __attribute__((target(\"sse4.2\"))) h_sse(int a,int b){ return (int)(((long)a^b)%%30011); }\n"
                "static int __attribute__((const)) h_const(int a){ return (a*a - a + 7)%%251; }\n"
                "static int __attribute__((pure)) h_pure(int a){ return (a%%13)+(a>>2); }\n"
                "static int h_sra(struct S v){ return v.a + v.b - v.c; }\n"
                "static int h_many(int a,int b,int c,int d,int e,int f){ return (a-b+c-d+e-f)%%30001; }\n"
                "static int __attribute__((noinline)) h_ni(int a){ return (a*7+3)%%251; }\n"
                "static inline int __attribute__((always_inline)) h_ai(int a){ return (a*5+1)%%241; }\n"
                "unsigned ga[64], gb[64];\n"
                "double fa[64], fb[64];\n"
                "int gi0=%d; unsigned gu0=%du;\n"
                "static unsigned __attribute__((optimize(\"unroll-loops\"))) h_unroll(const unsigned*p){ unsigned a=0; for(int i=0;i<32;i++) a+=p[i]*(unsigned)(i+1); return a; }\n"
                "static unsigned __attribute__((optimize(\"tree-vectorize,unroll-loops\"))) h_vect(const unsigned*p,const unsigned*q){ unsigned a=0; for(int i=0;i<64;i++) a+=p[i]*q[i]; return a; }\n"
                "static long double h_x87(long double a,long double b){ for(int i=0;i<6;i++){a=a*b+1.5L;b=b-a*0.5L;} return a+b; }\n"
                "static int cmpi(const void*a,const void*b){ int x=*(const int*)a,y=*(const int*)b; return (x>y)-(x<y); }\n"
                "__attribute__((simd)) static int gsimd(int x){ return (x*x+x)%%30001; }\n"
                "_Atomic unsigned gat; unsigned gc[64]; struct BF gbf; struct BF gbfa[16];\n"
                "struct Node gnodes[16]; __int128 gq; _Complex double gz;\n"
                "%s"
                "int main(void){\n"
                "%s"
                "  unsigned s = 2166136261u;\n"
                "  %s\n"
                "  printf(\"%%u\\n\", s);\n"
                "  return 0;\n"
                "}\n" % (rng.randint(-CAP, CAP), rng.randint(0, CAP), gfuncs, env, body))
        return out


if __name__ == "__main__":
    import os, sys
    from grammar_bottomup import load_grammar, saturate
    gpath = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "grammars", "realc_rich.grammar.json")
    spec = RealCRichSpec()
    g = load_grammar(gpath)
    comp = saturate(g, spec, maxlen=200, per_alt=500, seed=1)
    print("components per nonterminal:")
    for nt in g["order"]:
        print("  %-8s %d" % (nt, len(comp[nt])))
    for p in spec.emit(comp, int(sys.argv[2]) if len(sys.argv) > 2 else 1, seed=7):
        print("\n" + "=" * 60 + "\n" + p)
