#!/usr/bin/env python3
"""realc_rich_v4 from v3 -- DATA-DRIVEN from the input feature-diff (featdiff.log):
#2's lead is DENSITY of basic constructs the engine underuses, not exotic features.
Top gaps (per program): casts +58, mod +57, for +19.6, case +7.1, switch +2.4,
while +2.3, shifts +8, deref +7.8. So v4 adds control-flow-dense and
deep-casted/mod/shifted-expression statement families (plus the few builtins #2 had
that the engine lacked: ffs/clrsb/strlen/pow/log/exp/sqrt). GCC 11.4, UB-free.
"""
import json, os
D = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(D, "versions", "realc_rich_v3.py")).read()

# is_opt: include the new builtins so they surface
src = src.replace(
    '                    or "unreachable" in s or "__builtin_pow" in s or "... " in s)',
    '                    or "unreachable" in s or "__builtin_pow" in s or "... " in s\n'
    '                    or "__builtin_ffs" in s or "__builtin_strlen" in s or "__builtin_sqrt" in s)')
open(os.path.join(D, "versions", "realc_rich_v4.py"), "w").write(src)

g = json.load(open(os.path.join(D, "versions", "realc_rich_v3.grammar.json")))
NEW = [
    # ---- switch / case density (engine ~0; #2 ~7 case/prog) ----
    "{unsigned v=s&7u;switch(v){case 0:for(int t=0;t<8;t++)s+=ga[t];break;case 1:s=s*3u+1u;break;case 2:switch(gb[0]&3u){case 0:s^=1u;break;default:s+=2u;}break;case 3:while(v){s+=v;v>>=1;}break;default:s+=gb[v&63];}}",
    "switch((int)(si0)&15){case 0:s+=(unsigned)si0;break;case 1:s+=(unsigned)((long)si0*si1%30001);break;case 2:s+=(unsigned)gi0;break;case 3:s+=ui0;break;case 4:s+=(unsigned)(int)ch0;break;case 5:s+=(unsigned)sh0;break;default:s+=(unsigned)(si0+si1);}",
    "for(int t=0;t<16;t++){switch(t&3){case 0:s+=ga[t];break;case 1:s-=gb[t];break;case 2:s^=ga[t]*3u;break;default:s+=(unsigned)(t*t);}}",
    # ---- while / do-while density (engine ~0.05) ----
    "{unsigned v=(s&255u)+1u;while(v>1u){if(v&1u)v=v*3u+1u;else v>>=1;s+=v;if(s>1000000u)break;}}",
    "{int i=0;while(i<32){s+=ga[i]*(unsigned)i;i++;}do{s^=gb[i&63];i--;}while(i>0);}",
    # ---- deep casted / mod-heavy expressions (cast +58, mod +57) ----
    "s+=(unsigned)((long)(si0)*(long)(si1)%30001)+(unsigned)((int)(ui0)%7)+(unsigned)((char)(gi0)&15);",
    "s+=(unsigned)(((int)ga[0]%97)+((int)gb[0]%89)+((int)(long)ln0%83)+((int)(short)sh0%79));",
    "{int a=(int)(s&255u);s+=(unsigned)((a*a%251)^(a*3%241)^((a<<2)%233)^((a>>1)%229));}",
    "s+=(unsigned)((int)(unsigned char)(ga[0])%31)+(unsigned)((int)(unsigned short)(gb[0])%131)+(unsigned)((long)gi0*7%30011);",
    # ---- shift-heavy (shl/shr +8) ----
    "{unsigned a=ga[0];s+=(a<<3)^(a>>5)^(a<<7)^(a>>11)^((a<<13)|(a>>19));}",
    "s+=((unsigned)si0<<2)|((unsigned)si1>>3)|(ui0<<5)|(ui1>>7);",
    # ---- pointer deref density (+7.8) ----
    "{int*p=&si0;int*q=&si1;*p=(int)(s&255u);*q=*p+1;s+=(unsigned)((long)*p**q%30001);int*r=(s&1u)?p:q;s+=(unsigned)*r;}",
    "{int arr3[8];int*p=arr3;for(int i=0;i<8;i++)*(p+i)=(int)(ga[i]&32767u);int acc=0;for(int i=0;i<8;i++)acc+=*(p+i);s+=(unsigned)acc;}",
    # ---- nested for density (for +19.6) ----
    "for(int i=0;i<8;i++){for(int j=0;j<8;j++){for(int k=0;k<4;k++){s+=ga[(i+j+k)&63]*(unsigned)(i^j^k);}}}",
    "for(int i=0;i<16;i++){s+=(unsigned)(i*i);for(int j=i;j<16;j++){s^=gb[j]*(unsigned)j;}}",
    # ---- ternary chains (?: +2.25) ----
    "s+=(si0>0?(si1>0?ui0:ui1):(gi0>0?ga[0]:gb[0]))+((s&1u)?(s&2u?1u:2u):(s&4u?3u:4u));",
    # ---- mixed density: loop + switch + casts + mod ----
    "{for(unsigned t=0;t<32u;t++){unsigned x=ga[t&63];x=(x%13u)+(x>>3)+(unsigned)((long)(int)x*(int)x%30001);switch(x&3u){case 0:s+=x;break;case 1:s^=x;break;default:s+=x>>1;}}}",
    "{int acc=0;for(int i=0;i<24;i++){int v=(int)(ga[i&63]&32767u);acc+=(v%7)-(v%5)+(v%3);acc=(acc%30001);}s+=(unsigned)(acc<0?-acc:acc);}",
    # ---- the few builtins #2 had that the engine lacked ----
    "s+=(unsigned)__builtin_ffs((int)(s|1))+(unsigned)__builtin_clrsb((int)s)+(unsigned)__builtin_parity(s);",
    "{char buf[16];for(int i=0;i<15;i++)buf[i]=(char)('a'+(ga[i&63]%26u));buf[15]=0;s+=(unsigned)__builtin_strlen(buf);}",
    "{double r=__builtin_sqrt((double)(s&4095u)+1.0)+__builtin_pow(1.001,(double)(s&15u))+__builtin_log((double)(s&255u)+1.0)+__builtin_exp(0.001*(double)(s&31u));unsigned long bb;__builtin_memcpy(&bb,&r,8);s+=(unsigned)bb;}",
]
before = len(g["rules"]["stmt"])
for lit in NEW:
    g["rules"]["stmt"].append([{"lit": lit}])
json.dump(g, open(os.path.join(D, "versions", "realc_rich_v4.grammar.json"), "w"), indent=0)
print("stmt alts: %d -> %d (+%d)" % (before, len(g["rules"]["stmt"]), len(NEW)))
