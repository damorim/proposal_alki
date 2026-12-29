import json,subprocess,re,sys
pool=json.load(open(sys.argv[1])); LIMIT=int(sys.argv[2]) if len(sys.argv)>2 else 500
ADV=["2147483648","9223372036854775807","18446744073709551615","-1"]
CCS=[("gcc","-O2"),("gcc","-O0"),("clang","-O0")]
def crash(src):
    for cc,opt in CCS:
        try: r=subprocess.run([cc,opt,"-c","-w","-x","c","-","-o","/dev/null"],input=src.encode(),capture_output=True,timeout=5)
        except Exception: continue
        e=r.stderr.decode("utf-8","replace")
        if ((r.returncode<0 and r.returncode!=-9) or "internal compiler error" in e or "PLEASE submit" in e) and not re.search(r"recursion|nesting|stack (overflow|exhaust)",e,re.I): return (cc,e)
    return None
NUM=re.compile(r'\b(\d{1,})\b')
routines={}; nc=0; tested=0
for e in pool[:LIMIT]:
    frag=e["frag"]; nums=[(m.start(),m.end()) for m in NUM.finditer(frag)]
    if not nums: continue
    tested+=1; found=False
    for (s,t) in nums[:2]:
        for v in ADV[:2]:
            adv=frag[:s]+v+frag[t:]
            c=crash(adv)
            if c and not crash(frag):
                m=re.search(r"in (\w+), at",c[1]); rt=c[0]+":"+(m.group(1) if m else ("front" if c[0]=="clang" else "sig"))
                routines[rt]=routines.get(rt,0)+1; nc+=1; found=True; break
        if found: break
print("crashing perturbed frags: %d/%d; DISTINCT ROUTINES: %d"%(nc,tested,len(routines)))
for r,c in sorted(routines.items(),key=lambda x:-x[1]): print("  %3dx %s"%(c,r))
