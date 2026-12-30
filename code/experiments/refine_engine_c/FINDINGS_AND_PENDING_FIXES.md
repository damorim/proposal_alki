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

## RESOLVED in the paper (2026-12-30) -- fine-tune retired

The experiment succeeded (engine v9 = 235,867 non-tool lines > #2 234,466 > YARPGen 211,439;
~94% of MetaMut 252,159; 100% valid). On the user's instruction ("retire this custom fine-tune,
remove any trace; revise figure 1 -> feedback loop to refine the grammar") the paper was rewritten:

- **#2/#3 fully removed** from abstract, intro, example, approach, evaluation, discussion, conclusion.
  The coverage story is now the SHARED ENGINE refined via a coverage-feedback loop on its grammar.
- **New macros** in `paper/macros.tex` (`\covEngineBase` 193,413, `\covEngineRefined` 235,867,
  `\covYarp` 211,439, `\covMetaMut` 252,159, etc.), sourced from this dir's EXPERIMENT_LOG (eddf813).
- **Table 7** (`tab:c-coverage`) rebuilt: non-tool lines, arms = engine-before / YARPGen / engine-refined
  / MetaMut. The old middle/back "Procedural C generator" row is gone.
- **Figure 1** (`fig:workflow`) redesigned: Authoring / Generation / Coverage-feedback refinement rows.
- **Keystone `\cAbCov` 121,730/18,778 DROPPED** (it was #3). The validity->coverage point now rests on
  the real shared-engine `\genValidVbcOn/Off` (100%/0%).
- Paper compiles clean, 19 pages. **NOT committed yet.**

### Re-measurements -- ALL DONE (2026-12-30; MetaMut removed from paper per user)
1. **Held-out gcc DONE.** fas10 ~/heldout/build (gcc-13.3.0, 588 .gcno), same driver: refined engine
   234,061 (300/300 valid) vs YARPGen 224,880 (285/300) = 1.04x; standing preserved. heldout_v9_vs_yarpgen.json.
   Both `\pending{}` markers removed; result now stated in gen:cov + threats.
2. **3-seed confirm DONE -- and it corrected the headline.** Single-seed 235,867 did NOT reproduce with the
   committed files. 4-seed (0-3) at MAXLEN=360 PER_ALT=3000 (driver now env-parametrized: MAXLEN/PER_ALT/
   TARGETLEN) = **233,407 +/- 165**, all 100% gcc-valid. confirm_v9_3seed.jsonl. Paper updated to 233,407.
   YARPGen also re-measured same-pipeline gcc-11.4 = 208,426 (was 211,439); engine 1.12x. yarp_gcc11_samepipe.json.
3. **Feature-incidence measured** (feature_incidence_v9.json + realc_validate feature output) but NOT added
   as a precise table: regex over-matches (`*` -> "pointer"), and v9 packs nearly all constructs into every
   program (incidence ~uniform ~100%). Clean stats: mean ~84 lines / ~6KB; array/unsigned/vector 100%, struct 97.9%.
4. **Sync DONE.** code/src/realc_rich.py is now byte-identical to measured v9 (325 lines); src grammar = v9
   grammar (MD5 d04688b9...). `\rcSpecLines` 249 -> 325.

### Honesty fix surfaced by the re-measurement
v9 two-compiler validity is **97.9%** (gcc 100%, clang 97.9%), NOT 100% -- the ~2% clang rejects are GNU-C
extensions (GCC vectors, __int128, nested fns). The old "100% both compilers" claim was corrected in
abstract/intro/eval:char. Sanitizer-clean 100% / 392 runnable (realc_validate.py N=2000). \rcValid 97.9,
\rcValidGcc 100, \rcValidClang 97.9, \rcN 2000, \rcSanN 392, \rcSanCI [99.03,100]. NOT committed yet.
