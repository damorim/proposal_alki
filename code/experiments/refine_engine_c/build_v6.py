#!/usr/bin/env python3
"""realc_rich_v6 from v5 -- targets the v5-vs-#2 per-file gaps (covdiff5.log):
  gimple-match.c (+4130)  -> big batch of match.pd-foldable algebraic/bit idioms
  loop-iv (+674) / loop-unroll (+400, eng~0) -> optimize("unroll-loops") loop helpers
  reg-stack (+639) -> more x87 long double arithmetic
  tree-vect-* cluster (~+1600) -> more varied vectorizable loops (strided/grouped/mixed-type)
GCC 11.4, UB-free, through the theory template + grammar.
"""
import json, os
D = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(D, "versions", "realc_rich_v5.py")).read()

HELPERS = [
    'static unsigned __attribute__((optimize("unroll-loops"))) h_unroll(const unsigned*p){ unsigned a=0; for(int i=0;i<32;i++) a+=p[i]*(unsigned)(i+1); return a; }',
    'static unsigned __attribute__((optimize("tree-vectorize,unroll-loops"))) h_vect(const unsigned*p,const unsigned*q){ unsigned a=0; for(int i=0;i<64;i++) a+=p[i]*q[i]; return a; }',
    'static long double h_x87(long double a,long double b){ for(int i=0;i<6;i++){a=a*b+1.5L;b=b-a*0.5L;} return a+b; }',
]
anchor = '                "_Atomic unsigned gat; unsigned gc[64]; struct BF gbf; struct BF gbfa[16];\\n"\n'
assert anchor in src, "globals anchor not found"
ins = "".join("                " + json.dumps(h + "\n") + "\n" for h in HELPERS)
src = src.replace(anchor, ins + anchor)

src = src.replace(
    '                    or "h_o2(" in s or "h_sra(" in s or "h_sse(" in s or "h_many(" in s or "h_ni(" in s)',
    '                    or "h_o2(" in s or "h_sra(" in s or "h_sse(" in s or "h_many(" in s or "h_ni(" in s\n'
    '                    or "h_unroll(" in s or "h_vect(" in s or "h_x87(" in s)')
open(os.path.join(D, "versions", "realc_rich_v6.py"), "w").write(src)

g = json.load(open(os.path.join(D, "versions", "realc_rich_v5.grammar.json")))
NEW = [
    # unroll/vectorize-attributed loop helpers -> loop-iv, loop-unroll, vectorizer
    "s+=h_unroll(ga)+h_vect(ga,gb)+h_unroll(gb);",
    "{long double r=h_x87(ld0,ld1);unsigned long bb;__builtin_memcpy(&bb,&r,8);s+=(unsigned)bb;}",
    # big match.pd idiom batch -> gimple-match.c
    "{unsigned a=ga[0],b=gb[0];s+=(a^(a^b))+((a&b)+(a|b)-(a+b)+b)+((a|b)-(a&b))+(a-(a&b));}",
    "{int a=(int)(s&1023u);s+=(unsigned)((a/2*2)+(a%2)+((a*8)/4)+((a+5)-5)+((a|0)&(0|a)));}",
    "{int a=(int)si0;int lo=-100,hi=100;int c=a<lo?lo:(a>hi?hi:a);s+=(unsigned)(c+(a<0?0:a)+(a>0?a:0));}",
    "{int a=(int)si0,b=(int)si1;s+=(unsigned)((a==b)+(a!=b)+(a<b)+(a<=b)+(a>b)+(a>=b)+((a<b)|(a>=b)));}",
    "{unsigned a=ga[1];s+=(a*2u)+(a*4u)+(a*8u)+(a*16u)+(a/2u)+(a/4u)+(a*3u)+(a*5u)+(a*9u);}",
    "{unsigned a=ga[2];s+=((a+1u)*(a+1u)-a*a-2u*a-1u)+((a-1u)*(a+1u)-a*a+1u);}",
    "{unsigned a=ga[3],b=gb[3];s+=((~a)&(~b))+(~(a|b))+((~a)|(~b))+(~(a&b));}",
    # more varied vectorizable loops -> tree-vect-* / data-ref
    "{for(int i=0;i<32;i++){gc[2*i]=ga[2*i]+1u;gc[2*i+1]=ga[2*i+1]*2u;}s+=gc[0]+gc[63];}",
    "{unsigned a=0;for(int i=0;i<64;i+=4)a+=ga[i];s+=a;}",
    "{unsigned long a=0;for(int i=0;i<64;i++)a+=(unsigned long)ga[i]*gb[i];s+=(unsigned)(a&0xffffffffu);}",
    "{for(int i=0;i<64;i++)fa[i]=fa[i]*2.0+fb[i]*0.5;double a=0;for(int i=0;i<64;i++)a+=fa[i];unsigned long bb;__builtin_memcpy(&bb,&a,8);s+=(unsigned)bb;}",
    # more x87 inline
    "{long double a=ld0*1.5L,b=ld1-0.25L;for(int i=0;i<10;i++){a=a+b*1.125L;b=b*1.0625L-a*0.03125L;}long double c=a-b;unsigned long bb;__builtin_memcpy(&bb,&c,8);s+=(unsigned)bb;}",
]
before = len(g["rules"]["stmt"])
for lit in NEW:
    g["rules"]["stmt"].append([{"lit": lit}])
json.dump(g, open(os.path.join(D, "versions", "realc_rich_v6.grammar.json"), "w"), indent=0)
print("stmt alts: %d -> %d (+%d); helpers +%d" % (before, len(g["rules"]["stmt"]), len(NEW), len(HELPERS)))
