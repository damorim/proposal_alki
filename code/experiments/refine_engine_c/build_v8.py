#!/usr/bin/env python3
"""realc_rich_v8 from v7 -- push PAST #2 toward MetaMut (252k), the real ceiling
(diff3.log). MetaMut's exclusive coverage is library/string calls (builtins/calls/
sprintf/strlen), richer declarations + #included headers (c-typeck/decl/parser), and
more fold variety (gimple-match). v8 adds, all UB-free: stdlib/string/math headers,
correct snprintf/sprintf/str*/qsort/malloc/free/math-lib calls, and richer decls
(typedefs, const & 2D arrays, function-pointer typedef, simd-attributed helper).
"""
import json, os
D = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(D, "versions", "realc_rich_v7.py")).read()

# R1: more standard headers (parsing them boosts c-parser/c-decl/c-typeck; enables libcalls)
src = src.replace(
    '                "#include <stdio.h>\\n"\n',
    '                "#include <stdio.h>\\n"\n'
    '                "#include <stdlib.h>\\n"\n'
    '                "#include <string.h>\\n"\n'
    '                "#include <math.h>\\n"\n', 1)

# R2: richer declarations/typedefs after the enum definition
src = src.replace(
    '                "enum E { EA, EB, EC };\\n"\n',
    '                "enum E { EA, EB, EC };\\n"\n'
    '                "typedef unsigned U32; typedef long long I64;\\n"\n'
    '                "typedef struct Pt { int x, y; } Pt;\\n"\n'
    '                "typedef int (*binop)(int,int);\\n"\n'
    '                "static const int gconst[8]={2,3,5,7,11,13,17,19};\\n"\n'
    '                "int gmat[8][8];\\n"\n', 1)

# R3: comparator + simd-attributed helper, before the globals line
src = src.replace(
    '                "_Atomic unsigned gat; unsigned gc[64]; struct BF gbf; struct BF gbfa[16];\\n"\n',
    '                "static int cmpi(const void*a,const void*b){ int x=*(const int*)a,y=*(const int*)b; return (x>y)-(x<y); }\\n"\n'
    '                "__attribute__((simd)) static int gsimd(int x){ return (x*x+x)%%30001; }\\n"\n'
    '                "_Atomic unsigned gat; unsigned gc[64]; struct BF gbf; struct BF gbfa[16];\\n"\n', 1)

# is_opt markers
src = src.replace(
    '                    or "h_unroll(" in s or "h_vect(" in s or "h_x87(" in s)',
    '                    or "h_unroll(" in s or "h_vect(" in s or "h_x87(" in s\n'
    '                    or "snprintf" in s or "qsort(" in s or "malloc(" in s or "strlen(" in s\n'
    '                    or "gmat" in s or "gsimd(" in s or "sin(" in s or "pow(" in s)')
open(os.path.join(D, "versions", "realc_rich_v8.py"), "w").write(src)

g = json.load(open(os.path.join(D, "versions", "realc_rich_v7.grammar.json")))
NEW = [
    # formatted output -> gimple-ssa-sprintf / builtins / calls
    '{char b[32];int k=__builtin_snprintf(b,sizeof b,"%d-%u-%x",si0,ui0,(unsigned)gi0);s+=(unsigned)k+(unsigned)(unsigned char)b[0];}',
    '{char b[64];__builtin_snprintf(b,sizeof b,"%d %u %ld %x %o %c",si0,ui0,(long)ln0,(unsigned)gi0,ui1,(int)(65+(si0&15)));s+=(unsigned)__builtin_strlen(b);}',
    # string library -> tree-ssa-strlen / builtins
    '{char a[16],b[16];memset(a,120,15);a[15]=0;strcpy(b,a);s+=(unsigned)strlen(b)+(unsigned)(strcmp(a,b)==0);}',
    '{char b[32]="abc";strcat(b,"def");s+=(unsigned)strlen(b)+(unsigned)(strncmp(b,"abcd",3)==0);}',
    # qsort (fn ptr + indirect calls) -> calls / ipa
    "{int a[16];for(int i=0;i<16;i++)a[i]=(int)(ga[i]&32767u);qsort(a,16,sizeof(int),cmpi);s+=(unsigned)a[0]+(unsigned)a[15];}",
    # malloc/free -> calls / escape / points-to
    "{int*p=(int*)malloc(16*sizeof(int));if(p){for(int i=0;i<16;i++)p[i]=(int)(ga[i]&32767u);int acc=0;for(int i=0;i<16;i++)acc+=p[i];s+=(unsigned)acc;free(p);}}",
    # math library -> calls / math-opts
    "{double r=sin(dd0)+cos(dd1)+pow(1.01,(double)(s&15u))+sqrt((double)(s&255u)+1.0)+log(2.0+(double)(s&7u));unsigned long bb;__builtin_memcpy(&bb,&r,8);s+=(unsigned)bb;}",
    # abs/labs -> builtins
    "s+=(unsigned)abs((int)si0)+(unsigned)labs((long)ln0);",
    # 2D array + const array -> data-ref / front-end
    "{for(int i=0;i<8;i++)for(int j=0;j<8;j++)gmat[i][j]=(int)(ga[(i*8+j)&63]&255u)*gconst[j];int acc=0;for(int i=0;i<8;i++)acc+=gmat[i][i];s+=(unsigned)acc;}",
    # typedef + fn-ptr typedef + struct -> front-end / indirect call
    "{Pt p={(int)si0,(int)si1};binop f=gfp[s%3u];s+=(unsigned)f(p.x,p.y)+(unsigned)(p.x+p.y);}",
    # simd-attributed call
    "{int acc=0;for(int i=0;i<16;i++)acc+=gsimd((int)(ga[i]&255u));s+=(unsigned)acc;}",
]
before = len(g["rules"]["stmt"])
for lit in NEW:
    g["rules"]["stmt"].append([{"lit": lit}])
json.dump(g, open(os.path.join(D, "versions", "realc_rich_v8.grammar.json"), "w"), indent=0)
print("stmt alts: %d -> %d (+%d)" % (before, len(g["rules"]["stmt"]), len(NEW)))
