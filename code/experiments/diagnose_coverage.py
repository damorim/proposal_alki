#!/usr/bin/env python3
"""
Is the bottom-up coverage plateau a BLOCKER or just under-sampling?

Method: compute the full k-path set and the set bottom-up covers over 24,700
inputs; take the UNCOVERED paths; then hand-craft a few *carefully grammar-chosen*
VALID programs and check how many uncovered paths each one covers.  If a single
valid program covers many bottom-up-missed paths, the plateau is sampling (fixable
by coverage-direction), not a blocker.  We also check each hand program is
clang-valid and parses under Fandango.
"""
import os as _os, sys as _sys  # bootstrap: make Alki's src/ importable when run from anywhere
_d = _os.path.dirname(_os.path.abspath(__file__))
while _d != _os.path.dirname(_d) and not _os.path.isfile(_os.path.join(_d, 'src', 'grammar_bottomup.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'src'))
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import metrics, grammar_bottomup as gb
from scriptsizec import clang_ok, well_scoped

GJSON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scriptsizec.grammar.json")

# Hand-crafted programs, each deliberately exercising productions bottom-up's
# random emission tends to miss.  NOTE the grammar quirk: valid <int> is 1 digit
# or >=4 digits (2-3 digit numbers are NOT derivable), so we use "1234".
HAND = [
    # multi-digit int (>=4), assignment chain, +/- sum tower
    "{int a=1234;int b=5;a=b=a+6-7-8-9;}",
    # deep nested parens / sum
    "{int a=1;a=((a+2)-(3+4))+(((5)));}",
    # nested control flow: while containing if-else containing do-while
    "{int a=1;while (a<9)if (a<8)a=a+1; else do a=a-1; while (a<0);}",
    # declarations interleaved with uses across nested blocks
    "{int a=1;{int b=a;{int c=b;c=c+a-b;}}a=a+1;}",
    # comparison of sums, assignment inside condition region
    "{int a=1;int b=2;if ((a+b)<(b-a))a=b=a+b; else b=a;}",
]

def main():
    total = len(metrics.all_kpaths(k=4))
    print(f"total 4-paths in grammar: {total}")

    # bottom-up coverage over 24,700 inputs (covered-path SET, traverse repr)
    comp = gb.saturate(gb.load_grammar(GJSON), rounds=30, maxlen=90, per_alt=1200)
    bu = gb.emit_programs(comp, 24700, target_len=45, seed=1)
    bu_cov, parsed, failed = metrics.covered_kpaths(bu, k=4)
    print(f"bottom-up (24,700 inputs): covers {len(bu_cov)} "
          f"({len(bu_cov)/total:.0%}); parsed {parsed}, failed {failed}\n")

    # Compare in the SAME representation: paths a hand program covers MINUS the
    # paths bottom-up's 24,700 inputs cover.  Anything here is coverable by a
    # valid program yet missed by bottom-up => under-sampling, not a blocker.
    union_new = set()
    for p in HAND:
        ok_clang = clang_ok(p); ok_scope = well_scoped(p)
        cov, par, fail = metrics.covered_kpaths([p], k=4)
        parses = (fail == 0 and par == 1)
        new = cov - bu_cov
        union_new |= new
        print(f"- clang={ok_clang} scoped={ok_scope} parses={parses} "
              f"| covers {len(cov)} paths, {len(new)} NOT covered by 24,700 bottom-up inputs")
        print(f"    {p}")
        for pp in list(new)[:4]:
            print("      missed-by-BU:", metrics.show_path(pp))

    print(f"\n{len(HAND)} hand-crafted valid programs cover {len(union_new)} paths "
          f"that 24,700 bottom-up inputs MISSED (bottom-up total: {len(bu_cov)}).")
    print(f"=> bottom-up+these would reach {len(bu_cov | union_new)} "
          f"({len(bu_cov | union_new)/total:.0%}).")
    print("If large and the programs are valid+parse: the plateau is UNDER-SAMPLING "
          "(fixable by coverage-direction), NOT a blocker.")

if __name__ == "__main__":
    main()
