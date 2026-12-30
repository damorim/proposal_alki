#!/usr/bin/env python3
"""realc_rich_v7 from v6 -- the IPA lever: per-program GENERATED functions.
covdiff showed ipa-icf/inline/sra/cp still ~+900 because the engine's programs are
single-function (all in main) while #2 emits many varied functions. v7 makes the
completion policy emit G varied, self-contained helper functions per program (an
identical pair -> ipa-icf; constant-arg calls -> ipa-cp; loops -> inline/unroll),
then calls them from main. Bodies use only params + globals, so they always compile
and stay UB-free (unsigned arithmetic, no division). The function BODIES are still
simple scaffolding; the main program body remains engine-composed fragments.
"""
import os
D = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(D, "versions", "realc_rich_v6.py")).read()

# 1) insert make_funcs nested def right before `out = []`
MF = '''        def make_funcs(rng):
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
                funcs += "static unsigned genf%d(unsigned a,unsigned b){ %s }\\n" % (k,b)
                if rng.random()<0.3: calls.append("s+=genf%d(12345u,678u);" % k)
                else: calls.append("s+=genf%d(s,ga[%d&63]);" % (k,k))
            return funcs, "".join(calls)
        out = []
'''
assert "\n        out = []\n" in src
src = src.replace("\n        out = []\n", "\n" + MF, 1)

# 2) in the per-program loop, build gfuncs/gcalls and append calls to body
src = src.replace("            body = make_body()\n",
                  "            body = make_body()\n"
                  "            gfuncs, gcalls = make_funcs(rng)\n"
                  "            body = body + gcalls\n", 1)

# 3) template: emit the generated functions just before main
src = src.replace('                "int main(void){\\n"\n',
                  '                "%s"\n                "int main(void){\\n"\n', 1)

# 4) format tuple: insert gfuncs before env
src = src.replace("% (rng.randint(-CAP, CAP), rng.randint(0, CAP), env, body))",
                  "% (rng.randint(-CAP, CAP), rng.randint(0, CAP), gfuncs, env, body))", 1)

open(os.path.join(D, "versions", "realc_rich_v7.py"), "w").write(src)
# grammar unchanged from v6
import shutil
shutil.copy(os.path.join(D, "versions", "realc_rich_v6.grammar.json"),
            os.path.join(D, "versions", "realc_rich_v7.grammar.json"))
print("wrote realc_rich_v7.py (emit now generates per-program functions); grammar copied from v6")
