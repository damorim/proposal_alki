#!/usr/bin/env python3
"""Export the shared-engine C fragment grammar as syntax-only Fandango rules.

This does not translate synthesized attributes, range checks, or the completion
policy. Generated fragments need the C theory's surrounding program template.
"""
import argparse
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1] / 'src'
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--grammar', type=Path, default=root / 'grammars' / 'realc_rich.grammar.json')
args = parser.parse_args()
grammar = json.loads(args.grammar.read_text())
for nt in grammar['order']:
    alternatives = []
    for alt in grammar['rules'][nt]:
        alternatives.append(' '.join('<' + x['nt'] + '>' if 'nt' in x else json.dumps(x['lit']) for x in alt))
    print('<' + nt + '> ::= ' + ' | '.join(alternatives))
