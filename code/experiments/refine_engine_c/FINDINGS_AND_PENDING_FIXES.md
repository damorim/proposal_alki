# Engine-vs-procedural provenance findings + pending text fixes

**Date:** 2026-12-30. Context: the HANDOFF_ATTRIBUTE_COVERAGE.md concern — the paper's
strongest GCC-coverage result does not come from the shared S-attributed engine.

## What the provenance trace found (verified in code)

There are **three** C generators entangled across the paper's results, not two:

1. **#1 pure engine** — `code/src/grammar_bottomup.py` + `code/src/realc_rich.py`
   (`RealCRichSpec`). This is the Approach section: S-attributed grammar, bottom-up
   fragment composition, fragment store, per-production `synth`, `is_valid`, completion.
2. **#2 tuned procedural** — `code/src/alki_generator.py`. Imports only `random, sys`.
   Top-down recursive descent (`gexpr`/`_bin`), typed-store dict (`Sc`), UB-freedom via
   procedural `% 30001` reduction + hard-coded guards. **No grammar, no fragment store,
   no composition.** Different (near-opposite) mechanism from #1; shares only the goal.
3. **#3 hybrid** — fas09 `~/mbwork/fcgen/alki_seedless.py` (richc9, 162 KB). Imports
   `cengine` (which DOES run constructs through the real `grammar_bottomup` engine) to
   reuse engine-built crash-construct fragments, but **assembles programs procedurally**
   and was reverse-engineered against specific GCC/LLVM bug PRs + coverage feedback.

### Measured, clean, matched-budget coverage (300 programs, instr. GCC 11.4, 3 seeds)
Source: `code/results/realc_generality/original_logs/coverage_fas09_300_seed{1,2,3}.json.gz`
(arms literally named `engine` / `reference` / `yarpgen`), non-tool filter = keystone TOOL regex.

| arm | non-tool lines (mean) | vs YARPGen |
|---|---|---|
| #1 pure engine (`engine`) | 195,540 (sd 507) | **0.92×** |
| #2 tuned procedural (`reference`) | 234,526 (sd 142) | 1.11× |
| YARPGen | 211,439 (sd 2133) | 1.00× |

**The pure engine (#1) is slightly BELOW YARPGen and 1.20× below #2.** The paper's
"beats YARPGen on coverage" is #2's result, not #1's.

## PENDING TEXT FIXES (do NOT edit prose yet — fix after the experiment resolves direction)

- The **keystone rich-C "121,730 vs 18,778"** number (macros `\cAbCovOn`/`\cAbCovOff`,
  used in abstract, intro, discussion §5.2 / Table 6) comes from **#3 (`alki_seedless`
  gen_program_plus8` `vbc` toggle)**, a procedural/hybrid generator — NOT the shared
  engine. It is currently framed as within-mechanism evidence for the attribute engine.
  Must be relabeled (or replaced by an engine-native result from this experiment).
- Any remaining "beats YARPGen on coverage" framing must be attributed to #2/#3, not #1,
  unless this experiment lifts #1 above YARPGen.
- Re-audit the keystone SQLite framing for the same entanglement (it uses the real engine
  via a LangSpec, so likely clean — but verify).

## Experiment in progress (this directory)

Goal: coverage-refine `realc_rich` (the #1 C attribute theory) on the unchanged engine to
lift non-tool GCC coverage from ~195.5k past YARPGen (211.4k) toward #2 (234.5k), while
preserving `is_valid` + modeled-UB-freedom. See `EXPERIMENT_LOG.md` in this dir.
