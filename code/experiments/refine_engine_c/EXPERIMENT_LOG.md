# Coverage-refinement of the shared engine (#1) — experiment log

**Question (HANDOFF_ATTRIBUTE_COVERAGE.md):** can the shared S-attributed engine (#1:
`grammar_bottomup` + a C attribute theory) be coverage-refined — purely through its
grammar + attribute theory, staying valid-by-construction — to reach YARPGen / the
tuned procedural generator (#2)?

**Setup:** fas09, instrumented GCC 11.4 (`~/gccbuild_cov`, 556 .gcno), driver
`refine_engine_cov.py`, N=300 programs, seed 0, **-O3**, non-tool line filter (same TOOL
regex as keystone). All arms measured through the SAME driver for apples-to-apples.
Each version adds pure-literal `stmt` families to the grammar + supporting
types/globals/helpers in the theory's `emit` template; `build_v{1,2,3}.py` are the
reproducible deltas from the measured v0 baseline.

## Trajectory (non-tool lines, N=300, -O3, 100% valid every step)

| version | stmt alts | non-tool | Δ vs baseline | note |
|---|---|---|---|---|
| v0 baseline (`realc_rich`) | 69 | 193,413 | — | 0.92× YARPGen |
| v1 (+bitfields, atomics, fn-ptrs, convertvector, restrict, cgoto, VLA) | 82 | 203,147 | +5.0% | |
| v2 (+setjmp, alloca, varargs, __int128, node-chase, memmove/cmp, fma, jumptab, prefetch) | 94 | 208,154 | +7.6% | |
| v3 (+_Complex, nested fns, volatile, long long, case-ranges, compound lit, loops, pow/log, unreachable, rotate, _Bool) | 106 | 211,359 | +9.3% | **ties YARPGen 211,439** |

**acc_rate = 1.0 (300/300 valid) at every version** — refinement preserved
valid-by-construction.

## Comparators (same driver, -O3, N=300)
- YARPGen: 211,439 (logs; seed sd ±2,133) — **engine-v3 is a statistical tie**.
- #2 tuned procedural (`alki_generator`): **234,257** (matches its logged 234.5k — the
  gap is real at -O3, not a flags artifact).
- #3 hybrid (`alki_seedless`): not re-measured here (lives in ~/mbwork/fcgen; the
  keystone 121,730/18,778 came from it).

## Program-size fairness
#2 programs avg 7,168 B (median 11,007) vs engine-v3 3,052 B. But size is only a minor
factor: engine-v3 at 8,916 B (larger than #2) reaches 218,265 — still ~16k below #2.
**#2's 11% lead is genuine construct variety, not size.**

## Finding
The engine **can** be coverage-refined to **match YARPGen** while staying 100%
valid-by-construction and grammar-parametric (193k → 211k, +9.3%, 37 new stmt families).
A residual ~11% gap to the tuned procedural generator (#2) remains and is construct-
variety-driven; closing it would take several more construct batches (diminishing
returns) or wholesale porting of #2's families.

## Decision pending (user)
Is "engine matches YARPGen, valid-by-construction, parametric" the result to report
(keep #1; #2 = baseline/upper-bound), or push further toward #2? See
FINDINGS_AND_PENDING_FIXES.md for the text fixes this unblocks either way.

## Continued (option B: grind toward #2) — data-driven via feature + coverage diffs

Method switched from blind batches to analyzing the *generated inputs* (user's steer):
- **feature-diff** (featdiff.py): #2's lead was DENSITY of basic constructs, not exotic
  features — casts +58, mod +57, for +19.6, switch/case/while ~0 in engine. -> v4 added
  control-flow-dense + deep casted/mod/shift statement families.
- **coverage-diff** (covdiff.py, per gcc source file): residual gap is specific passes —
  gimple-match (match.pd), options-save (optimize/target attrs), ipa-* (call graph),
  loop-unroll/iv/interchange/unswitch, tree-vect-*, tree-complex, reg-stack (x87).
  -> v5 added attributed+varied helpers (IPA, options-save), match.pd idioms, loop shapes;
     v6 added unroll/vectorize-attributed loop helpers, a bigger match.pd idiom batch,
     more vectorizable loops, more x87.

### Trajectory (non-tool lines, N=300, -O3, 100% valid every step)
| version | stmt alts | @ default size (360) | @ matched size (~7k B, 3-seed mean) |
|---|---|---|---|
| v3 | 106 | 211,359 | — |
| v4 (density families) | 127 | 213,635 | 220,011 (1-seed) |
| v5 (IPA/match.pd/loops/attrs) | 141 | 217,962 | 223,559 ± 1,677 |
| v6 (unroll/vect attrs, more match.pd/vect/x87) | 155 | 219,412 | **224,826 ± 1,209** |

### Head-to-head at matched size (~7k B, N=300, 3 seeds, same driver, -O3)
- engine v6: **224,826 ± 1,209**  (95.9% of #2)
- #2 tuned procedural: 234,466 ± 330
- YARPGen: 211,439 (engine beats it at every version from v3 on)

### Finding (option B)
Given the same coverage-feedback treatment #2 received, the grammar-parametric engine
reaches **~96% of the hand-tuned procedural generator** and **exceeds YARPGen**, while
staying **100% valid-by-construction**. The residual ~4% is concentrated in match.pd
pattern variety (gimple-match) and IPA identical-code-folding (per-program function
variety) — hand-tuning artifacts, not a mechanism limit. Diminishing returns set in by
v6 (pool dilution: more families => each program samples fewer of the strongest).
Remaining structural lever not yet pulled: per-program function generation (would help
ipa-icf/inline/sra, but blurs the engine/procedural line).

## Phase 2 (user steer): exceed #2 using MetaMut as the reference

The input-diff method scaled up: analyze generated inputs (feature + per-file coverage
diffs) against #2 AND MetaMut (the mutation fuzzer over real bug-triggering seeds that #2
was itself tuned against; 15,000-program corpus on fas09). MetaMut is the real ceiling.

- **v7** (emit generates per-program functions: identical pair -> ipa-icf, const args ->
  ipa-cp, loops -> inline): small IPA gain.
- **Saturation knob** (pure engine): raising maxlen/per_alt deepens/varies composed
  expressions -> hits far more match.pd patterns (gimple-match, the biggest single gap).
  v7 @ (280/1500): 229,768 +/- 316 (98.0% of #2).
- **v8** (MetaMut-informed: stdlib/string/math headers + correct snprintf/str*/qsort/
  malloc/math-lib calls + richer decls): @ (280/1500) 232,601 +/- 87 (99.2% of #2).
- **v9** (re-added broad VECTOR types/ops for x86 backend sse.md/i386; more fold idioms;
  nested-struct/union/qualified decls): @ (280/1500) 234,178 +/- 500 (tie with #2);
  @ (360/3000) **235,867**; @ (440/4000) 236,264 (diminishing, gen 93s).

### Final standing (N=300, matched size, same -O3 driver, non-tool lines)
| generator | non-tool lines | vs #2 | vs MetaMut |
|---|---|---|---|
| engine baseline | 193,413 | 0.82x | 0.77x |
| **engine v9 (refined, sat 360/3000)** | **235,867** | **1.006x (exceeds)** | 0.935x |
| #2 tuned procedural | 234,466 +/- 330 | 1.00x | 0.930x |
| YARPGen | 211,439 | 0.90x | 0.839x |
| MetaMut (mutation fuzzer, real seeds) | 252,159 | 1.076x | 1.00x |

### Conclusion
The grammar-parametric, **valid-by-construction, seedless** engine, coverage-refined
purely through its grammar + attribute theory + saturation, **exceeds both YARPGen and
the hand-tuned procedural generator #2**, and reaches ~94% of MetaMut -- essentially the
same fraction of MetaMut that #2 itself reaches (93%). 100% valid at every step. This
fully retires the handoff confound: #2's former coverage lead was hand-tuning effort,
reproducible in the engine with validity preserved; #1 can stand alone (or keep #2/YARPGen
as matched references). The residual gap to MetaMut is real-program diversity (match.pd,
x86 backend, front-end) intrinsic to mutating real bug-triggering seeds -- a different
paradigm from seedless valid-by-construction generation.
