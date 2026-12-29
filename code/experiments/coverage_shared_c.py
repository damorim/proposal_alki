#!/usr/bin/env python3
"""Exploratory isolated GCC coverage comparison for the shared C engine.

Requires an instrumented GCC build and YARPGen. GCOV_PREFIX puts counters in a
fresh temporary directory; the existing build's counters are never removed.
Each arm compiles the same number of attempted translation units at -O3.
Coverage keys are normalized source paths and line numbers, including headers.
This is an exploratory fixed-count study, not a bug-finding benchmark.
"""
import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time

SRC = Path(__file__).resolve().parents[1] / 'src'
sys.path.insert(0, str(SRC))
from grammar_bottomup import load_grammar, saturate
from realc_rich import RealCRichSpec
import alki_generator


def generate(arm, count, seed, work, yarp):
    if arm == 'engine':
        spec = RealCRichSpec()
        grammar = load_grammar(str(args_global.grammar or (SRC / 'grammars' / 'realc_rich.grammar.json')))
        fragments = saturate(grammar, spec, maxlen=180, per_alt=500, seed=seed)
        return spec.emit(fragments, count, seed=seed + 1000, target_len=360)
    if arm == 'reference':
        return [alki_generator.generate(random.Random(seed * 100000 + i)) for i in range(count)]
    if arm == 'fandango':
        if args_global.fragment_dir is None:
            raise ValueError('fandango requires --fragment-dir')
        files = sorted(args_global.fragment_dir.glob('*.c'))[:count]
        spec = RealCRichSpec()
        grammar = load_grammar(str(args_global.grammar or (SRC / 'grammars' / 'realc_rich.grammar.json')))
        fragments = saturate(grammar, spec, maxlen=180, per_alt=500, seed=seed)
        templates = spec.emit(fragments, len(files), seed=seed + 1000, target_len=360)
        marker = '  unsigned s = 2166136261u;\n  '
        suffix = '\n  printf("%u\\n", s);'
        wrapped = []
        for template, file in zip(templates, files):
            before, body = template.split(marker, 1)
            _, after = body.split(suffix, 1)
            wrapped.append(before + marker + file.read_text() + suffix + after)
        return wrapped
    outputs = []
    for i in range(count):
        directory = work / ('yarp_%d' % i)
        directory.mkdir()
        proc = subprocess.run([str(yarp), '--std=c', '-s', str(seed * 100000 + i), '-o', str(directory)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
        if proc.returncode or not (directory / 'func.c').exists():
            raise RuntimeError('YARPGen failed for seed %d' % (seed * 100000 + i))
        program = (directory / 'func.c').read_text()
        header = directory / 'init.h'
        if header.exists():
            program = program.replace('#include "init.h"', header.read_text())
        outputs.append(program)
    return outputs


def compile_one(item):
    i, text, gcc, gccdir, env, work = item
    source, obj = work / ('input_%d.c' % i), work / ('input_%d.o' % i)
    source.write_text(text)
    try:
        p = subprocess.run([str(gcc), '-B', str(gccdir), '-O3', '-w', '-c', str(source), '-o', str(obj)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60, env=env)
        return {'ok': p.returncode == 0, 'returncode': p.returncode,
                'stderr': p.stderr.decode(errors='replace')[:500] if p.returncode else ''}
    except subprocess.TimeoutExpired:
        return {'ok': False, 'returncode': None, 'stderr': 'timeout'}
    finally:
        obj.unlink(missing_ok=True)


def read_gcov(item):
    data, original_dir, gcov = item
    proc = subprocess.run([gcov, '-t', '-o', str(data.parent), data.with_suffix('.gcno').name],
                          cwd=original_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, errors='replace', timeout=120)
    if proc.returncode:
        return set(), proc.stderr[:500]
    lines, source = set(), None
    for record in proc.stdout.splitlines():
        fields = record.split(':', 2)
        if len(fields) != 3:
            continue
        count, line, content = (x.strip() for x in fields)
        if line == '0' and content.startswith('Source:'):
            path = Path(content[len('Source:'):])
            source = str((path if path.is_absolute() else original_dir / path).resolve())
        elif source and line.isdigit() and count.rstrip('*').isdigit() and int(count.rstrip('*')) > 0:
            lines.add((source, int(line)))
    return lines, None


def run_arm(arm, args, root):
    work = root / arm
    work.mkdir()
    start = time.monotonic()
    programs = generate(arm, args.count, args.seed, work, args.yarp)
    generate_seconds = time.monotonic() - start
    profile = work / 'profile'
    profile.mkdir()
    env = dict(os.environ, GCOV_PREFIX=str(profile), GCOV_PREFIX_STRIP='0')
    gccdir = args.gcc_build.resolve() / 'gcc'
    jobs = [(i, text, gccdir / 'xgcc', gccdir, env, work) for i, text in enumerate(programs)]
    start = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        outcomes = list(pool.map(compile_one, jobs))
    compile_seconds = time.monotonic() - start
    data_files = sorted(profile.rglob('*.gcda'))
    gcov_jobs = []
    missing = []
    for data in data_files:
        # GCOV_PREFIX_STRIP=0 retains the original absolute build path below profile.
        original = Path('/') / data.relative_to(profile)
        note = original.with_suffix('.gcno')
        if not note.is_file():
            missing.append(str(note))
            continue
        data.with_suffix('.gcno').symlink_to(note)
        gcov_jobs.append((data, original.parent, args.gcov))
    covered, errors = set(), []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        for lines, error in pool.map(read_gcov, gcov_jobs):
            covered.update(lines)
            if error:
                errors.append(error)
    return {'arm': arm, 'seed': args.seed, 'requested': args.count, 'generated': len(programs),
            'accepted': sum(x['ok'] for x in outcomes), 'failures': [x for x in outcomes if not x['ok']],
            'source_sha256': [hashlib.sha256(p.encode()).hexdigest() for p in programs],
            'generation_seconds': round(generate_seconds, 3), 'compile_seconds': round(compile_seconds, 3),
            'covered_locations': len(covered), 'covered_set': sorted(covered),
            'gcda_files': len(data_files), 'gcno_missing': missing, 'gcov_errors': errors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--gcc-build', required=True, type=Path)
    parser.add_argument('--yarp', required=True, type=Path)
    parser.add_argument('--gcov', default='gcov-11')
    parser.add_argument('--count', type=int, default=100)
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--arms', default='engine,reference,yarpgen')
    parser.add_argument('--fragment-dir', type=Path)
    parser.add_argument('--grammar', type=Path)
    global args_global
    args = args_global = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='alki-cov-') as temp:
        results = []
        for arm in args.arms.split(','):
            if arm not in ('engine', 'reference', 'yarpgen', 'fandango'):
                raise ValueError('unknown arm ' + arm)
            print('running', arm, flush=True)
            result = run_arm(arm, args, Path(temp))
            print(arm, 'accepted', result['accepted'], 'covered', result['covered_locations'], flush=True)
            results.append(result)
    args.output.write_text(json.dumps({'count': args.count, 'seed': args.seed,
        'workers': args.workers, 'gcc_build': str(args.gcc_build), 'gcov': args.gcov,
        'yarp': str(args.yarp), 'results': results}, indent=2))

if __name__ == '__main__':
    main()
