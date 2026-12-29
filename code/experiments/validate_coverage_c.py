#!/usr/bin/env python3
"""Check shared-engine programs or Fandango fragments in the same C template.

These fragments have no Alki attribute checks; sanitizer results are scoped to
executions that build and finish. Fandango's generation is performed separately.
"""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import coverage_shared_c as coverage

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--fragment-dir', type=Path)
p.add_argument('--arm', choices=('engine', 'fandango'), default='fandango')
p.add_argument('--grammar', type=Path)
p.add_argument('--count', type=int, default=300)
p.add_argument('--sanitize', type=int, default=100)
p.add_argument('--seed', type=int, default=1)
p.add_argument('--gcc', default='gcc-11')
p.add_argument('--clang', default='clang')
p.add_argument('--output', type=Path, required=True)
a = p.parse_args()
coverage.args_global = SimpleNamespace(fragment_dir=a.fragment_dir, grammar=a.grammar)
with tempfile.TemporaryDirectory(prefix='alki-fandango-val-') as tmp:
    work = Path(tmp)
    programs = coverage.generate(a.arm, a.count, a.seed, work, None)
    both = gcc_ok = clang_ok = 0
    counts = {'clean': 0, 'runtime_failure': 0, 'build_failure': 0, 'timeout': 0}
    examples = []
    for i, program in enumerate(programs):
        accepted = []
        for cc in (a.gcc, a.clang):
            try:
                result = subprocess.run([cc, '-x', 'c', '-', '-fsyntax-only', '-w'], input=program,
                                        text=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=30)
                accepted.append(result.returncode == 0)
            except subprocess.TimeoutExpired:
                accepted.append(False)
        gcc_ok += accepted[0]
        clang_ok += accepted[1]
        both += all(accepted)
        if i >= a.sanitize:
            continue
        executable = work / ('p%d' % i)
        try:
            result = subprocess.run([a.clang, '-x', 'c', '-', '-O1', '-w', '-fsanitize=undefined,address',
                                     '-fno-sanitize-recover=all', '-o', str(executable)], input=program,
                                    text=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60)
            if result.returncode:
                counts['build_failure'] += 1
                if len(examples) < 10:
                    examples.append({'index': i, 'phase': 'build', 'message': result.stderr[:500]})
                continue
            result = subprocess.run([str(executable)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                    text=True, timeout=20)
            clean = result.returncode == 0 and not any(x in result.stderr for x in
                        ('runtime error', 'AddressSanitizer', 'UndefinedBehaviorSanitizer'))
            counts['clean' if clean else 'runtime_failure'] += 1
            if not clean and len(examples) < 10:
                examples.append({'index': i, 'phase': 'run', 'message': result.stderr[:500]})
        except subprocess.TimeoutExpired:
            counts['timeout'] += 1
        finally:
            executable.unlink(missing_ok=True)
    a.output.write_text(json.dumps({'arm': a.arm, 'seed': a.seed, 'programs': len(programs), 'gcc_accepted': gcc_ok,
        'clang_accepted': clang_ok, 'both_accepted': both, 'sanitizer_prefix': min(a.sanitize, len(programs)),
        'sanitizer': counts, 'examples': examples}, indent=2))
