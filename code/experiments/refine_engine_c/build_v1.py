#!/usr/bin/env python3
"""Build realc_rich_v1 (theory + grammar) from the measured v0 baseline by ADDING
construct families the engine's grammar lacks (bitfield store-merging, atomics,
function-pointer indirect calls, convertvector/wider SIMD, restrict vectorizable
add, computed goto, VLA). Everything is expressed through the grammar + emit
template (no procedural escape); all new code is defined-behavior on GCC 11.4 and
UB-free. Writes versions/realc_rich_v1.py and versions/realc_rich_v1.grammar.json.
"""
import json, os
D = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(D, "versions", "realc_rich.py")).read()

# R1: new types right after vec_t typedef (file-scope, declared once)
src = src.replace(
    '                "typedef unsigned vec_t __attribute__((vector_size(16)));\\n"\n',
    '                "typedef unsigned vec_t __attribute__((vector_size(16)));\\n"\n'
    '                "typedef unsigned v8u_t __attribute__((vector_size(32)));\\n"\n'
    '                "typedef int vi4_t __attribute__((vector_size(16)));\\n"\n'
    '                "struct BF { unsigned a:5; unsigned b:11; unsigned c:16; };\\n"\n')

# R2: new helpers right after grec (fsub/fmul2 before gfp; mod uses %% inside the %-format string)
src = src.replace(
    '                "static int grec(int n){ return n<=0?0:grec(n-1)+n; }\\n"\n',
    '                "static int grec(int n){ return n<=0?0:grec(n-1)+n; }\\n"\n'
    '                "static int fsub(int a,int b){ return (int)(((long)a-(long)b)%%30001); }\\n"\n'
    '                "static int fmul2(int a,int b){ return (int)(((long)a*(long)b)%%30001); }\\n"\n'
    '                "static int (*const gfp[3])(int,int) = { gadd, fsub, fmul2 };\\n"\n'
    '                "static void vadd(unsigned *restrict d,const unsigned *restrict a,const unsigned *restrict b){ for(int i=0;i<64;i++) d[i]=a[i]+b[i]; }\\n"\n'
    '                "static unsigned cgoto(unsigned x){ static void *lbl[3]={&&A,&&B,&&C}; goto *lbl[x%%3u]; A: return x+1u; B: return x+2u; C: return x+3u; }\\n"\n')

# R3: new globals right after gi0/gu0 (no % chars -> safe literal line)
src = src.replace(
    '                "int gi0=%d; unsigned gu0=%du;\\n"\n',
    '                "int gi0=%d; unsigned gu0=%du;\\n"\n'
    '                "_Atomic unsigned gat; unsigned gc[64]; struct BF gbf; struct BF gbfa[16];\\n"\n')

# R4: teach is_opt about the new opt-triggering families so make_body prioritizes them
src = src.replace(
    '                    or "gadd(" in s or "gmix(" in s or "grec(" in s or "ld0" in s or "ld1" in s)',
    '                    or "gadd(" in s or "gmix(" in s or "grec(" in s or "ld0" in s or "ld1" in s\n'
    '                    or "gbf" in s or "gat" in s or "gfp[" in s or "gc[" in s or "vadd(" in s\n'
    '                    or "cgoto(" in s or "convertvector" in s or "__atomic" in s or "vla[" in s)')

open(os.path.join(D, "versions", "realc_rich_v1.py"), "w").write(src)

# ---- grammar: append new pure-literal stmt alternatives (raw C; grammar is not %-formatted) ----
g = json.load(open(os.path.join(D, "versions", "realc_rich.grammar.json")))
NEW = [
    # bitfield store-merging
    "{gbf.a=(s&31u);gbf.b=((s>>5)&2047u);gbf.c=((s>>16)&65535u);s+=gbf.a+gbf.b+gbf.c;}",
    "for(int t=0;t<16;t++){gbfa[t].a=(unsigned)t&31u;gbfa[t].b=((unsigned)(t*3))&2047u;gbfa[t].c=((unsigned)(t*7))&65535u;}s+=gbfa[2].a+gbfa[9].c;",
    "switch(gbf.a&3u){case 0:s+=gbf.b;break;case 1:s+=gbf.c;break;case 2:s^=gbf.a;break;default:s+=1u;}",
    # atomics
    "__atomic_store_n(&gat,(s&255u),__ATOMIC_RELAXED);s+=__atomic_fetch_add(&gat,3u,__ATOMIC_RELAXED);",
    "for(int t=0;t<32;t++){__atomic_fetch_xor(&gat,ga[t],__ATOMIC_RELAXED);}s+=__atomic_load_n(&gat,__ATOMIC_RELAXED);",
    "{unsigned e=(s&255u);if(__atomic_compare_exchange_n(&gat,&e,e+1u,0,__ATOMIC_RELAXED,__ATOMIC_RELAXED))s+=1u;else s+=e;}",
    # function-pointer indirect calls (IPA / indirect-call / devirt)
    "s+=(unsigned)gfp[s%3u](si0,si1);",
    "for(int t=0;t<16;t++){s+=(unsigned)gfp[t%3](ga[t]&1u?1:2,(int)(gb[t]&255u));}",
    # convertvector + wider SIMD (SLP / vectorizer)
    "{v8u_t x={ga[0],ga[1],ga[2],ga[3],ga[4],ga[5],ga[6],ga[7]};x=x*3u+7u;s+=x[0]+x[3]+x[7];}",
    "{vi4_t a={(int)(ga[0]&32767u),(int)(ga[1]&32767u),(int)(ga[2]&32767u),(int)(ga[3]&32767u)};vec_t b=__builtin_convertvector(a,vec_t);s+=b[0]+b[1]+b[2]+b[3];}",
    # restrict vectorizable add (alias / vectorizer)
    "vadd(gc,ga,gb);s+=gc[0]+gc[31]+gc[63];",
    # computed goto (cfg / jump-threading) via a reusable helper
    "s=cgoto(s);",
    # VLA (stack / vla lowering)
    "{int m=(int)(s&15u)+1;int vla[m];for(int i=0;i<m;i++)vla[i]=(int)(ga[i&63]&32767u);int acc=0;for(int i=0;i<m;i++)acc+=vla[i];s+=(unsigned)acc;}",
]
before = len(g["rules"]["stmt"])
for lit in NEW:
    g["rules"]["stmt"].append([{"lit": lit}])
json.dump(g, open(os.path.join(D, "versions", "realc_rich_v1.grammar.json"), "w"), indent=0)
print("stmt alts: %d -> %d (+%d)" % (before, len(g["rules"]["stmt"]), len(NEW)))
print("wrote realc_rich_v1.py and realc_rich_v1.grammar.json")
