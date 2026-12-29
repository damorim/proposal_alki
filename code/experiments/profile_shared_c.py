#!/usr/bin/env python3
"""Count shared-engine C synthesis attempts and rejected combinations by nonterminal."""
from collections import Counter
import json
from pathlib import Path
import sys

src = Path(__file__).resolve().parents[1] / 'src'
sys.path.insert(0, str(src))
from grammar_bottomup import load_grammar, saturate
from realc_rich import RealCRichSpec

class Counted(RealCRichSpec):
    def __init__(self):
        self.attempts = Counter()
        self.rejected = Counter()
    def synth(self, nt, alt, kids):
        self.attempts[nt] += 1
        result = super().synth(nt, alt, kids)
        if result is None:
            self.rejected[nt] += 1
        return result

grammar = load_grammar(sys.argv[1] if len(sys.argv) > 1 else str(src / 'grammars' / 'realc_rich.grammar.json'))
results = []
for seed in (1, 2, 3):
    spec = Counted()
    pool = saturate(grammar, spec, maxlen=180, per_alt=500, seed=seed)
    results.append({'seed': seed, 'attempts': dict(spec.attempts), 'rejected': dict(spec.rejected),
                    'stored': {nt: len(pool[nt]) for nt in grammar['order']}})
print(json.dumps(results, indent=2))
