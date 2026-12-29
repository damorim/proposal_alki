import re,subprocess,tempfile,statistics,pathlib,collections,json
root=pathlib.Path('/private/tmp/claude-502/-Users-damorim-removeme-grammar-based-randoop/8fd96367-fc24-4346-af40-370a0ab0db1f/scratchpad')
clang='/opt/homebrew/opt/llvm/bin/clang'; gcc='/opt/homebrew/bin/gcc-16'
for corpus in ['corpus_paper_baked','corpus_rt2_refined']:
 files=sorted((root/corpus).glob('*.c')); st=collections.Counter(); sizes=[]; irlen=[]; branches=[]; calls=[]; vec=0; samples=[]
 for f in files:
  t=f.read_text(); sizes.append(len(t)); st['for']+=len(re.findall(r'\bfor\s*\(',t)); st['ptr_programs']+=bool(re.search(r'\*pp\d+\s*=\s*&',t)); st['signed_programs']+=bool(re.search(r'\b(?:int|long long) s\d+',t)); st['helper_calls']+=len(re.findall(r'\bh\d+\s*\(',t))-len(re.findall(r'static\s+(?:unsigned long long|unsigned)\s+h\d+\s*\(',t))
 with tempfile.TemporaryDirectory() as d:
  exe=pathlib.Path(d)/'p'
  for f in files[:25]:
   z=subprocess.run([clang,'-O3','-S','-emit-llvm','-Rpass=loop-vectorize',str(f),'-o','-'],capture_output=True,text=True,timeout=20)
   if z.returncode: st['irfail']+=1; continue
   ir=z.stdout; irlen.append(sum(1 for x in ir.splitlines() if re.match(r'^\s+(?:%[\w.]+\s*=\s*)?(?:call|br|ret|store|load|add|mul|xor|icmp|phi|select|getelementptr|and|or|lshr|shl|udiv|urem|trunc|zext|sext|sub)\b',x))); branches.append(len(re.findall(r'\bbr i1\b',ir))); calls.append(len(re.findall(r'\bcall\b[^\n]*@h\d+',ir))); vec+=len(re.findall(r'vectorized loop',z.stderr))
   outs=[]
   for cc in [clang,gcc]:
    for opt in ['-O0','-O2']:
     q=subprocess.run([cc,opt,str(f),'-o',str(exe)],capture_output=True,timeout=20)
     if q.returncode: st['compile_fail']+=1; continue
     os=[]
     for args in [[],['x','y']]:
      try:
       x=subprocess.run([str(exe),*args],capture_output=True,timeout=5)
       if x.returncode: st['run_fail']+=1
       os.append(x.stdout)
      except subprocess.TimeoutExpired: st['timeout']+=1
     outs.append(os)
   if len(outs)==4 and all(len(x)==2 for x in outs):
    st['complete']+=1
    if len({x[0] for x in outs})>1 or len({x[1] for x in outs})>1: st['disagree']+=1
    if outs[0][0]!=outs[0][1]: st['argc_changed']+=1
   q=subprocess.run([clang,'-O1','-fsanitize=address,undefined','-fno-sanitize-recover=all',str(f),'-o',str(exe)],capture_output=True,timeout=20)
   if q.returncode: st['san_compile_fail']+=1
   else:
    try:
     q=subprocess.run([str(exe),'x','y'],capture_output=True,timeout=5)
     st['san_clean' if q.returncode==0 else 'san_fail']+=1
    except subprocess.TimeoutExpired: st['san_timeout']+=1
 print(corpus,json.dumps({'files':len(files),'median_bytes':statistics.median(sizes),'source':dict(st),'ir_median_instructions':statistics.median(irlen),'ir_median_cond_branches':statistics.median(branches),'ir_median_helper_calls':statistics.median(calls),'vectorization_remarks':vec},sort_keys=True),flush=True)
