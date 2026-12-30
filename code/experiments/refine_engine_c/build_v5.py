#!/usr/bin/env python3
"""realc_rich_v5 from v4 -- DATA-DRIVEN from the per-file COVERAGE diff (covdiff.log):
the residual gap to #2 is specific passes, not surface density. Targets:
  gimple-match.c (+3672)   -> match.pd algebraic-identity expressions
  options-save.c (+2382)   -> per-function optimize()/target() attributes
  ipa-* (inline/icf/sra/cp/param, ~+1500) -> richer call graph (varied helpers, const args, struct/many params)
  loop-unroll (0->400), interchange/unswitch/ivopts/niter (~+980) -> specific loop shapes
  tree-complex (+346), reg-stack/x87 (+225) -> more _Complex and long double arithmetic
GCC 11.4, UB-free, through the theory's completion template + grammar.
"""
import json, os
D = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(D, "versions", "realc_rich_v4.py")).read()

# --- new fixed helper functions (attributed + varied signatures) inserted after vsum_i ---
HELPERS = [
    'static int __attribute__((optimize("O2"))) h_o2(int a,int b){ return (int)(((long)a*b+a-b)%%30001); }',
    'static int __attribute__((optimize("O1"))) h_o1(int a,int b){ int t=a; for(int i=0;i<4;i++) t=(t*3+b)%%30001; return t; }',
    'static int __attribute__((optimize("O3"))) h_o3(int a,int b){ int t=0; for(int i=0;i<8;i++) t+=((a+i)*(b-i))%%251; return t; }',
    'static int __attribute__((optimize("O0"))) h_o0(int a,int b){ return a>b?(a%%97):(b%%89); }',
    'static int __attribute__((target("sse4.2"))) h_sse(int a,int b){ return (int)(((long)a^b)%%30011); }',
    'static int __attribute__((const)) h_const(int a){ return (a*a - a + 7)%%251; }',
    'static int __attribute__((pure)) h_pure(int a){ return (a%%13)+(a>>2); }',
    'static int h_sra(struct S v){ return v.a + v.b - v.c; }',
    'static int h_many(int a,int b,int c,int d,int e,int f){ return (a-b+c-d+e-f)%%30001; }',
    'static int __attribute__((noinline)) h_ni(int a){ return (a*7+3)%%251; }',
    'static inline int __attribute__((always_inline)) h_ai(int a){ return (a*5+1)%%241; }',
]
anchor = ('                "static int vsum_i(int c,...){ __builtin_va_list ap; __builtin_va_start(ap,c); '
          'int t=0; for(int i=0;i<c;i++) t+=__builtin_va_arg(ap,int); __builtin_va_end(ap); return t; }\\n"\n')
assert anchor in src, "vsum_i anchor not found"
ins = "".join("                " + json.dumps(h + "\n") + "\n" for h in HELPERS)
src = src.replace(anchor, anchor + ins)

# is_opt markers for the IPA-call families
src = src.replace(
    '                    or "__builtin_ffs" in s or "__builtin_strlen" in s or "__builtin_sqrt" in s)',
    '                    or "__builtin_ffs" in s or "__builtin_strlen" in s or "__builtin_sqrt" in s\n'
    '                    or "h_o2(" in s or "h_sra(" in s or "h_sse(" in s or "h_many(" in s or "h_ni(" in s)')

open(os.path.join(D, "versions", "realc_rich_v5.py"), "w").write(src)

g = json.load(open(os.path.join(D, "versions", "realc_rich_v4.grammar.json")))
NEW = [
    # richer call graph -> IPA (inline/icf/sra/cp/param-manip)
    "s+=(unsigned)h_o2((int)(s&255u),si0)+(unsigned)h_o1(si1,gi0)+(unsigned)h_o3((int)ui0,(int)ui1);",
    "s+=(unsigned)h_o0(5,7)+(unsigned)h_sse((int)(s&63u),100)+(unsigned)h_const(42)+(unsigned)h_pure((int)(ga[0]&255u));",
    "s+=(unsigned)h_sra(st)+(unsigned)h_many(si0,si1,gi0,(int)ui0,(int)ch0,(int)sh0);",
    "s+=(unsigned)h_ni((int)(s&255u))+(unsigned)h_ai((int)(gb[0]&255u));",
    # match.pd algebraic identities -> gimple-match.c
    "{int a=(int)(s&255u);s+=(unsigned)((a+a)-(2*a)+(a*2)-(a<<1)+(a&a)+(a|a)-(a^a)+(~~a)-(-(-a)));}",
    "{unsigned a=ga[0],b=gb[0];s+=((a&b)|(a&~b))+((a|b)&(a|~b))+((a^b)^b)+((a+b)-b);}",
    "{int a=(int)si0,b=(int)si1;s+=(unsigned)((a<b?a:b)+(a>b?a:b)+(a<0?-a:a)+((a^(a>>31))-(a>>31)));}",
    "{unsigned a=ga[0];s+=((a<<4)|(a>>28))+((a>>4)|(a<<28))+(a+a+a)+(a*4u-a*2u);}",
    # loop shapes -> unroll / interchange / unswitch / niter
    "{unsigned acc=0;for(int i=0;i<4;i++)acc+=ga[i]*7u;for(int i=0;i<8;i++)acc^=gb[i];s+=acc;}",
    "{unsigned acc=0;for(int j=0;j<8;j++)for(int i=0;i<8;i++)acc+=ga[i*8+j];s+=acc;}",
    "{unsigned acc=0;unsigned k=(s&1u);for(int i=0;i<64;i++){if(k)acc+=ga[i];else acc^=gb[i];}s+=acc;}",
    "{unsigned n=(s&31u)+8u;unsigned acc=0;for(unsigned i=0;i<n;i++)acc+=ga[i&63];s+=acc;}",
    # more x87 / long double -> reg-stack
    "{long double a=ld0,b=ld1;for(int i=0;i<8;i++){a=a*1.5L+b;b=b-a*0.25L;}long double c=a+b;unsigned long bb;__builtin_memcpy(&bb,&c,8);s+=(unsigned)bb;}",
    # more complex -> tree-complex
    "{_Complex double z=gz;for(int i=0;i<4;i++)z=z*z+(dd0+dd1*1.0i);double re=__real__ z;unsigned long bb;__builtin_memcpy(&bb,&re,8);s+=(unsigned)bb;}",
]
before = len(g["rules"]["stmt"])
for lit in NEW:
    g["rules"]["stmt"].append([{"lit": lit}])
json.dump(g, open(os.path.join(D, "versions", "realc_rich_v5.grammar.json"), "w"), indent=0)
print("stmt alts: %d -> %d (+%d); helpers +%d" % (before, len(g["rules"]["stmt"]), len(NEW), len(HELPERS)))
