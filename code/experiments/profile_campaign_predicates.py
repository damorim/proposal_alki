import pathlib,re,subprocess,tempfile,collections,json
root=pathlib.Path('/Users/damorim/removeme/grammar-based-randoop/pilot/diff_corpus_sample')
pat=re.compile(r'if \((a\d+\[c\d+\]\s*(?:<|>)\s*\d+(?:u|ull))\)')
cc='/opt/homebrew/opt/llvm/bin/clang'
for mode in ('baked','enriched'):
 st=collections.Counter()
 with tempfile.TemporaryDirectory() as d:
  p=pathlib.Path(d); src=p/'p.c'; exe=p/'p'
  for f in sorted((root/mode).glob('*.c'))[:100]:
   t=f.read_text(); matches=list(pat.finditer(t)); st['files']+=1; st['static_sites']+=len(matches)
   if not matches:continue
   i=[0]
   def repl(m):
    n=i[0];i[0]+=1
    return 'if (probe(%d, (%s)))' % (n,m.group(1))
   t=pat.sub(repl,t)
   t=t.replace('#include <stdio.h>','#include <stdio.h>\nstatic unsigned long long pn[256],pt[256];\nstatic int probe(unsigned id,int x){pn[id]++;pt[id]+=!!x;return x;}')
   k=t.rfind('return 0;'); t=t[:k]+'for (unsigned z=0;z<%d;z++) fprintf(stderr,"%%u:%%llu:%%llu\\n",z,pn[z],pt[z]);\n  '%len(matches)+t[k:]
   src.write_text(t)
   q=subprocess.run([cc,'-w','-O0',str(src),'-o',str(exe)],capture_output=True,timeout=20)
   if q.returncode: st['compile_fail']+=1; continue
   q=subprocess.run([str(exe)],capture_output=True,text=True,timeout=5)
   if q.returncode:st['run_fail']+=1;continue
   for line in q.stderr.splitlines():
    a=line.split(':')
    if len(a)!=3:continue
    _,n,yes=map(int,a);st['never_executed' if n==0 else 'all_false' if yes==0 else 'all_true' if yes==n else 'mixed']+=1;st['evaluations']+=n;st['true_evaluations']+=yes
 print(mode,json.dumps(dict(st)))
