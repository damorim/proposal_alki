#!/usr/bin/env python3
"""Search for a sanitizer counterexample by varying the C template environment.

Only previously generated Fandango fragments containing a boundary literal are
used. Stops at the first runtime diagnostic; this targeted search is not a rate.
"""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import coverage_shared_c as coverage

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--fragment-dir', type=Path, required=True)
parser.add_argument('--grammar', type=Path, required=True)
parser.add_argument('--template-seeds', type=int, default=20)
parser.add_argument('--clang', default='clang')
parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args()
coverage.args_global = SimpleNamespace(fragment_dir=args.fragment_dir, grammar=args.grammar)
files = sorted(args.fragment_dir.glob('*.c'))
selected = [i for i, p in enumerate(files) if '2147483647' in p.read_text()]
tries, builds_failed, timeouts = 0, 0, 0
with tempfile.TemporaryDirectory(prefix='alki-stress-') as tmp:
    root = Path(tmp)
    for seed in range(1, args.template_seeds + 1):
        programs = coverage.generate('fandango', len(files), seed, root, None)
        for i in selected:
            source = programs[i]
            executable = root / 'input'
            try:
                p = subprocess.run([args.clang, '-x', 'c', '-', '-O1', '-w', '-fsanitize=undefined,address',
                    '-fno-sanitize-recover=all', '-o', str(executable)], input=source, text=True,
                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60)
                if p.returncode:
                    builds_failed += 1
                    continue
                p = subprocess.run([str(executable)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                   text=True, timeout=20)
                tries += 1
                if 'runtime error:' in p.stderr or 'AddressSanitizer' in p.stderr:
                    args.output.with_suffix('.c').write_text(source)
                    args.output.write_text(json.dumps({'template_seed': seed, 'fragment': files[i].name,
                        'attempted_executions': tries, 'build_failures': builds_failed, 'timeouts': timeouts,
                        'returncode': p.returncode, 'diagnostic': p.stderr[:2000]}, indent=2))
                    raise SystemExit(0)
            except subprocess.TimeoutExpired:
                timeouts += 1
    args.output.write_text(json.dumps({'diagnostic': None, 'attempted_executions': tries,
                                      'build_failures': builds_failed, 'timeouts': timeouts}, indent=2))
