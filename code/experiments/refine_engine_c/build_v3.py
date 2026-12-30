#!/usr/bin/env python3
"""Build realc_rich_v3 from v2: _Complex lowering, GNU nested functions (trampolines),
volatile codegen, long long, GNU case-ranges, compound literals/designated inits,
triangular & multi-exit loops, math-builtin folding, __builtin_unreachable, rotate,
_Bool. Defined-behavior on GCC 11.4, UB-free, through the grammar + emit template.
"""
import json, os
D = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(D, "versions", "realc_rich_v2.py")).read()

# one new global ( _Complex ) alongside the others
src = src.replace(
    '                "struct Node gnodes[16]; __int128 gq;\\n"\n',
    '                "struct Node gnodes[16]; __int128 gq; _Complex double gz;\\n"\n')

# is_opt markers for the v3 families
src = src.replace(
    '                    or "prefetch" in s or "memmove" in s or "memcmp" in s or "fma(" in s)',
    '                    or "prefetch" in s or "memmove" in s or "memcmp" in s or "fma(" in s\n'
    '                    or "_Complex" in s or "__real__" in s or "volatile" in s or "nf(" in s\n'
    '                    or "unreachable" in s or "__builtin_pow" in s or "... " in s)')

open(os.path.join(D, "versions", "realc_rich_v3.py"), "w").write(src)

g = json.load(open(os.path.join(D, "versions", "realc_rich_v2.grammar.json")))
NEW = [
    # _Complex lowering
    "{_Complex double z=(dd0+dd1*1.0i)*(2.0+1.0i);gz=z;double re=__real__ z,im=__imag__ z;unsigned long bb;__builtin_memcpy(&bb,&re,8);s+=(unsigned)bb;__builtin_memcpy(&bb,&im,8);s+=(unsigned)bb;}",
    # GNU nested function (trampoline / nested-fn handling); captures an enclosing local
    "{int base=(int)(s&255u);int nf(int z){return (int)(((long)z*z)%30001)+base;}s+=(unsigned)nf((int)(s&15u))+(unsigned)nf((int)(gb[0]&15u));}",
    # volatile codegen
    "{volatile unsigned vq=ga[0];vq+=gb[0];volatile int*vp=&gi0;s+=vq+(unsigned)*vp;}",
    # long long
    "{long long ll=(long long)si0*(long long)si1+(long long)gi0;s+=(unsigned)((ll<0?-ll:ll)%2000000011);}",
    # GNU case ranges
    "switch(s&31u){case 0 ... 7:s+=1u;break;case 8 ... 15:s+=2u;break;case 16 ... 23:s+=3u;break;default:s+=4u;}",
    # compound literal + designated initializers
    "{struct S t=(struct S){.a=(int)(s&255u),.b=(short)(ga[0]&255u),.c=(char)(gb[0]&63u)};s+=(unsigned)(t.a+t.b+t.c);}",
    # triangular nested loop (loop interchange / scev)
    "{unsigned acc=0;for(int i=0;i<16;i++)for(int j=0;j<=i;j++)acc+=ga[(i*4+j)&63];s+=acc;}",
    # multi-exit loop (break+continue, jump-threading)
    "{unsigned acc=0;for(int i=0;i<64;i++){acc+=ga[i];if(acc>100000u)break;if(ga[i]==0u)continue;}s+=acc;}",
    # math-builtin folding
    "{double r=__builtin_pow(1.0001,(double)(s&31u))+__builtin_log(2.0)+__builtin_exp(0.01*(double)(s&7u));unsigned long bb;__builtin_memcpy(&bb,&r,8);s+=(unsigned)bb;}",
    # __builtin_unreachable in default (vrp / jump-table)
    "switch(s&3u){case 0:s+=1u;break;case 1:s+=2u;break;case 2:s+=3u;break;case 3:s+=4u;break;default:__builtin_unreachable();}",
    # rotate idiom (match.pd rotate recognition)
    "{unsigned a=ga[5];unsigned k=(s&31u);unsigned r=(a<<k)|(a>>((32u-k)&31u));s+=r;}",
    # _Bool
    "{_Bool b=(ga[0]>gb[0]);s+=(unsigned)b+(b?7u:3u);}",
]
before = len(g["rules"]["stmt"])
for lit in NEW:
    g["rules"]["stmt"].append([{"lit": lit}])
json.dump(g, open(os.path.join(D, "versions", "realc_rich_v3.grammar.json"), "w"), indent=0)
print("stmt alts: %d -> %d (+%d)" % (before, len(g["rules"]["stmt"]), len(NEW)))
