"""The C interval theory must not lose large values across conditionals."""
import json
from pathlib import Path
import sys
import unittest

src = Path(__file__).resolve().parents[1] / 'src'
sys.path.insert(0, str(src))
from realc_rich import RealCRichSpec, INT_HI

class ConditionalRangeTest(unittest.TestCase):
    def test_conditional_range_preserves_both_branches(self):
        spec = RealCRichSpec()
        grammar = json.loads((src / 'grammars' / 'realc_rich.grammar.json').read_text())
        conditional = next(a for a in grammar['rules']['si'] if sum('nt' in x for x in a) == 3)
        interval = spec.synth('si', conditional, [('bool',), ('int', 0, 0), ('int', INT_HI, INT_HI)])
        self.assertEqual(interval, ('int', 0, INT_HI))
        addition = next(a for a in grammar['rules']['si'] if any(x.get('lit') == ' + ' for x in a))
        self.assertIsNone(spec.synth('si', addition, [interval, ('int', 1, 1)]))

if __name__ == '__main__':
    unittest.main()
