#!/usr/bin/env python3
"""Create a C grammar variant that adds two signed 32-bit boundary literals."""
import json
from pathlib import Path
import sys

src = Path(__file__).resolve().parents[1] / 'src' / 'grammars' / 'realc_rich.grammar.json'
grammar = json.loads(src.read_text())
for literal in ('2147483647', '-2147483647'):
    alternative = [{'lit': literal}]
    if alternative not in grammar['rules']['slit']:
        grammar['rules']['slit'].append(alternative)
json.dump(grammar, sys.stdout, indent=2)
print()
