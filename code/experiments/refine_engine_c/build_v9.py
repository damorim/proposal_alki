#!/usr/bin/env python3
"""realc_rich_v9 from v8 -- push PAST #2 toward MetaMut. Targets the v8-vs-MetaMut
exclusive gaps (diff8.log): x86 backend i386*/sse.md (~+2500) via a broad set of
VECTOR types/ops (float/double/char/short/long + 256-bit, compares, shuffle,
convertvector); gimple-match/fold-const via more fold idioms; front-end via richer
declarations. GCC 11.4, UB-free (defined vector ops; bit-reinterpret folds).
"""
import json, os
D = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(D, "versions", "realc_rich_v8.py")).read()

# vector typedefs after the packed-struct/enum decl area (anchor: the v8 typedef block)
src = src.replace(
    '                "typedef int (*binop)(int,int);\\n"\n',
    '                "typedef int (*binop)(int,int);\\n"\n'
    '                "typedef float vf4_t __attribute__((vector_size(16)));\\n"\n'
    '                "typedef double vd2_t __attribute__((vector_size(16)));\\n"\n'
    '                "typedef signed char vc16_t __attribute__((vector_size(16)));\\n"\n'
    '                "typedef short vs8_t __attribute__((vector_size(16)));\\n"\n'
    '                "typedef long vl2_t __attribute__((vector_size(16)));\\n"\n'
    '                "typedef int vi8_t __attribute__((vector_size(32)));\\n"\n', 1)

# float globals for float-vector loops (anchor on v8's gmat global line, which exists)
assert '                "int gmat[8][8];\\n"\n' in src, "gmat anchor missing"
src = src.replace(
    '                "int gmat[8][8];\\n"\n',
    '                "int gmat[8][8];\\n"\n'
    '                "float fva[64], fvb[64];\\n"\n', 1)

src = src.replace(
    '                    or "gmat" in s or "gsimd(" in s or "sin(" in s or "pow(" in s)',
    '                    or "gmat" in s or "gsimd(" in s or "sin(" in s or "pow(" in s\n'
    '                    or "vf4_t" in s or "vd2_t" in s or "vc16_t" in s or "vs8_t" in s or "vi8_t" in s or "vl2_t" in s)')
open(os.path.join(D, "versions", "realc_rich_v9.py"), "w").write(src)

g = json.load(open(os.path.join(D, "versions", "realc_rich_v8.grammar.json")))
NEW = [
    # vector backend (sse.md / i386-expand / vectorizer)
    "{vf4_t a={fva[0],fva[1],fva[2],fva[3]},b={fvb[0],fvb[1],fvb[2],fvb[3]};vf4_t c=a*b+a-b;float e=c[0]+c[1]+c[2]+c[3];unsigned bb;__builtin_memcpy(&bb,&e,4);s+=bb;}",
    "{vd2_t a={dd0,dd1};vd2_t b=a*a+a;double e=b[0]+b[1];unsigned long bb;__builtin_memcpy(&bb,&e,8);s+=(unsigned)bb;}",
    "{vc16_t a={0};for(int i=0;i<16;i++)a[i]=(signed char)(ga[i&63]&127u);vc16_t b=a+a-(vc16_t){1};s+=(unsigned)(unsigned char)b[0]+(unsigned)(unsigned char)b[15];}",
    "{vs8_t a={0};for(int i=0;i<8;i++)a[i]=(short)(ga[i&63]&255u);vs8_t b=a*(vs8_t){3,3,3,3,3,3,3,3};s+=(unsigned)(unsigned short)b[0]+(unsigned)(unsigned short)b[7];}",
    "{vl2_t a={(long)ga[0],(long)ga[1]};vl2_t b=a+a*(vl2_t){2,2};s+=(unsigned)(b[0]+b[1]);}",
    "{vi8_t a={0};for(int i=0;i<8;i++)a[i]=(int)(ga[i&63]&32767u);vi8_t b=a*3+7;s+=(unsigned)(b[0]+b[4]+b[7]);}",
    "{vec_t a={ga[0],ga[1],ga[2],ga[3]},b={gb[0],gb[1],gb[2],gb[3]};vec_t m=(a>b);vec_t c=(m&a)|(~m&b);vec_t sh=__builtin_shuffle(c,(vec_t){3,1,2,0});s+=sh[0]+sh[3];}",
    "{vi8_t a={0};for(int i=0;i<8;i++)a[i]=(int)(ga[i&63]&32767u);vf4_t lo=__builtin_convertvector((vi4_t){a[0],a[1],a[2],a[3]},vf4_t);float e=lo[0]+lo[3];unsigned bb;__builtin_memcpy(&bb,&e,4);s+=bb;}",
    "{for(int i=0;i<64;i++)fva[i]=fva[i]*2.0f+fvb[i]*0.5f;float a=0;for(int i=0;i<64;i++)a+=fva[i];unsigned bb;__builtin_memcpy(&bb,&a,4);s+=bb;}",
    # more fold-const / gimple-match idioms
    "{int a=(int)si0,b=(int)si1;s+=(unsigned)((a&b)+(a^b)-(a|b)+((a>>1)+(b>>1)+(a&b&1))-((a+b)>>1));}",
    "{unsigned a=ga[0],b=gb[0];s+=(a==0u?b:a)+(a?a:b)+(!a?1u:0u)+((a<b)==(b>a)?5u:6u)+(a&&b)+(a||b);}",
    "{int a=(int)(s&1023u);s+=(unsigned)((a>0)-(a<0)+(a?1:0)+((a|-a)>>31)+((-a)>>31));}",
    # richer declarations / front-end (nested struct, union punning, qualified)
    "{struct N2{struct{int u;short v;}in;long w;}n={{(int)si0,(short)sh0},(long)ln0};s+=(unsigned)(n.in.u+n.in.v)+(unsigned)(n.w&255);}",
    "{union{float f;unsigned u;int i;}p; p.f=(float)(si0)+0.5f; s+=p.u^(unsigned)p.i;}",
    "{const volatile int cv=(int)(s&255u); int const*restrict rp=&cv; s+=(unsigned)*rp;}",
]
before = len(g["rules"]["stmt"])
for lit in NEW:
    g["rules"]["stmt"].append([{"lit": lit}])
json.dump(g, open(os.path.join(D, "versions", "realc_rich_v9.grammar.json"), "w"), indent=0)
print("stmt alts: %d -> %d (+%d)" % (before, len(g["rules"]["stmt"]), len(NEW)))
