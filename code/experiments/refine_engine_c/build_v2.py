#!/usr/bin/env python3
"""Build realc_rich_v2 from v1 by adding another batch of distinct-pass construct
families: setjmp/longjmp, alloca, varargs, signed __int128, pointer-chasing nodes,
memmove/memcmp, fma, larger jump tables, prefetch, statement expressions. All
defined-behavior on GCC 11.4, UB-free, expressed through the grammar + emit template.
"""
import json, os
D = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(D, "versions", "realc_rich_v1.py")).read()

# new file-scope type (struct Node) right after struct BF
src = src.replace(
    '                "struct BF { unsigned a:5; unsigned b:11; unsigned c:16; };\\n"\n',
    '                "struct BF { unsigned a:5; unsigned b:11; unsigned c:16; };\\n"\n'
    '                "struct Node { int v; int nxt; };\\n"\n')

# new helpers right after cgoto (setjmp/longjmp + varargs)
src = src.replace(
    '                "static unsigned cgoto(unsigned x){ static void *lbl[3]={&&A,&&B,&&C}; goto *lbl[x%%3u]; A: return x+1u; B: return x+2u; C: return x+3u; }\\n"\n',
    '                "static unsigned cgoto(unsigned x){ static void *lbl[3]={&&A,&&B,&&C}; goto *lbl[x%%3u]; A: return x+1u; B: return x+2u; C: return x+3u; }\\n"\n'
    '                "static void *gjb[5];\\n"\n'
    '                "static unsigned sjlj(unsigned x){ if(__builtin_setjmp(gjb)==0){ if(x&1u) __builtin_longjmp(gjb,1); return x+3u; } return x+7u; }\\n"\n'
    '                "static int vsum_i(int c,...){ __builtin_va_list ap; __builtin_va_start(ap,c); int t=0; for(int i=0;i<c;i++) t+=__builtin_va_arg(ap,int); __builtin_va_end(ap); return t; }\\n"\n')

# new globals right after the v1 globals line
src = src.replace(
    '                "_Atomic unsigned gat; unsigned gc[64]; struct BF gbf; struct BF gbfa[16];\\n"\n',
    '                "_Atomic unsigned gat; unsigned gc[64]; struct BF gbf; struct BF gbfa[16];\\n"\n'
    '                "struct Node gnodes[16]; __int128 gq;\\n"\n')

# teach is_opt about the v2 families
src = src.replace(
    '                    or "cgoto(" in s or "convertvector" in s or "__atomic" in s or "vla[" in s)',
    '                    or "cgoto(" in s or "convertvector" in s or "__atomic" in s or "vla[" in s\n'
    '                    or "gnodes" in s or "alloca" in s or "sjlj(" in s or "gq" in s or "vsum_i(" in s\n'
    '                    or "prefetch" in s or "memmove" in s or "memcmp" in s or "fma(" in s)')

open(os.path.join(D, "versions", "realc_rich_v2.py"), "w").write(src)

g = json.load(open(os.path.join(D, "versions", "realc_rich_v1.grammar.json")))
NEW = [
    # setjmp/longjmp
    "s=sjlj(s);",
    # alloca
    "{unsigned m=(s&7u)+1u;int*p=(int*)__builtin_alloca(m*sizeof(int));for(unsigned i=0;i<m;i++)p[i]=(int)(ga[i&63]&32767u);int acc=0;for(unsigned i=0;i<m;i++)acc+=p[i];s+=(unsigned)acc;}",
    # varargs
    "s+=(unsigned)vsum_i(3,si0,si1,gi0);",
    # signed __int128
    "{__int128 q=(__int128)si0*(__int128)si1+(__int128)ln0;gq=q%1000000007;s+=(unsigned)((unsigned long long)(gq<0?-gq:gq)&0xffffffffu);}",
    # pointer-chasing nodes (points-to / alias)
    "{for(int i=0;i<16;i++){gnodes[i].v=(int)(ga[i&63]&32767u);gnodes[i].nxt=(i+1)&15;}int idx=0,acc=0;for(int k=0;k<16;k++){acc+=gnodes[idx].v;idx=gnodes[idx].nxt;}s+=(unsigned)acc;}",
    # memmove / memcmp
    "__builtin_memmove(arr2,arr,sizeof arr2);s+=(unsigned)__builtin_memcmp(arr,arr2,sizeof arr);",
    # fma
    "{double r=__builtin_fma(dd0,dd1,1.5);unsigned long bb;__builtin_memcpy(&bb,&r,8);s+=(unsigned)bb;}",
    # larger jump table
    "switch(s&15u){case 0:s+=1u;break;case 1:s+=2u;break;case 2:s+=3u;break;case 3:s+=4u;break;case 4:s+=5u;break;case 5:s+=6u;break;case 6:s+=7u;break;case 7:s+=8u;break;case 8:s+=9u;break;case 9:s+=10u;break;case 10:s+=11u;break;case 11:s+=12u;break;case 12:s+=13u;break;case 13:s+=14u;break;case 14:s+=15u;break;default:s+=16u;}",
    # prefetch
    "for(int t=0;t<64;t+=8){__builtin_prefetch(&ga[t],0,1);s+=ga[t];}",
    # statement expression
    "s+=({int t=(int)(s&255u);(unsigned)(t*t%30001);});",
    # nested loops with continue/break
    "for(int a=0;a<8;a++){for(int b=0;b<8;b++){if((a^b)&1)continue;s+=ga[a*8+b];if(b>a+3)break;}}",
    # expect-annotated branch
    "if(__builtin_expect((s&7u)==0u,0)){s+=99u;}else{s+=1u;}",
]
before = len(g["rules"]["stmt"])
for lit in NEW:
    g["rules"]["stmt"].append([{"lit": lit}])
json.dump(g, open(os.path.join(D, "versions", "realc_rich_v2.grammar.json"), "w"), indent=0)
print("stmt alts: %d -> %d (+%d)" % (before, len(g["rules"]["stmt"]), len(NEW)))
