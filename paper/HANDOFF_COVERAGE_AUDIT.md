# Handoff: remaining coverage and validity audit

## Current status

Commit `48bc61c` addressed several issues in the previous handoff. The visible paper no longer reports the earlier 5,040-program procedural/hybrid C ablation; the shared-engine C checks-off experiment is explicitly described as absent. The root README marks `alki_generator.py` as historical. The refined-engine and YARPGen coverage arms were rerun using a driver that now stores normalized source-path/line keys, and the paper reports multiple YARPGen samples and the held-out acceptance imbalance. The same-grammar comparison now acknowledges different generator distributions. C characterization was rerun at the coverage configuration, with 86.1% GCC-and-Clang acceptance and 354 runnable sanitizer checks.

The concerns below remain. Do not interpret this report as a claim that the new shared-engine measurements are fabricated or that the previous generator still produces the new headline result. The new driver calls the shared engine. The issues concern provenance, the strength of claims, and attribution.

## 1. The before-refinement baseline is not shown to have been rerun with full-path keys

`paper/macros.tex` still uses `\covEngineBase = 193,413`, the original v0 value in `../code/experiments/refine_engine_c/EXPERIMENT_LOG.md`, recorded before the basename-key driver was corrected. The new `results_logs/fullpath_gcc11.jsonl` contains four v9 engine runs and three YARPGen samples, but no v0 run. RQ2 and Table 4 present the before/after comparison together as full-path measurements and claim a 21% gain.

Verify the exact driver, configuration, and raw data for the v0 number. If it was measured using basename keys, rerun the v0 arm with the corrected path-key driver, or label the old value and its limitations explicitly and avoid a precise before/after gain. Keep saturation and output-size differences visible: the log records that v0 used default saturation while v9 uses maxlen 360 and per-alt 3000. A combined change in grammar, templates, and saturation cannot be attributed to grammar refinement alone.

## 2. Validity claims still exceed the evidence

The visible paper retains formulations such as “every one is valid by construction,” “the validity guarantee [is] unchanged,” and Table 4's “accepted ... (valid by construction).” GCC acceptance does not prove type correctness across dialects or defined execution. The 354 sanitizer checks apply only to a runnable subset of 2,000 generated programs; the runtime result cannot establish that every generated program is sanitizer-clean. In RQ3, the phrase “every generated program is accepted ... and sanitizer-clean ... over 354 runtime checks” obscures this distinction.

Retain the proposed construction guarantee only for modeled constraints and make its dependence on the correctness of rules, grammar, template, and assumptions clear; distinguish the argument from sampled acceptance and sanitizer corroboration. Confirm counts, denominators, excluded compile failures/timeouts, and that the sanitizer population matches the stated configuration.

The updated `results_logs/clang_reasons.out` reports diagnostics for **63 rejected programs out of a 500-program diagnostic sample**, whereas the paper describes the entire approximately 14% rejected portion of the 2,000-program characterization as dialect differences and says none violates modeled constraints. The reported diagnostic categories can overlap. Verify per-program diagnostics and the full denominator before making that categorical claim; otherwise report the diagnostic sample and its limits.

## 3. Same-grammar Fandango comparison is still called isolating

RQ2 now explains that the engine and Fandango may sample different distributions and that the comparison uses an earlier grammar. However, the abstract/introduction, RQ2 results, discussion, and conclusion still say the comparison “isolates the checks” or proves that the coverage gain comes from grammar refinement rather than the checks. That conclusion does not follow from different generators on an earlier grammar. The zero-rejection observation is useful evidence about the tested saturation runs, not a universal result about the refined grammar. State the scope consistently, or use a genuine shared-engine checks-on/off experiment if it can be implemented without changing other behavior.

## 4. Audit data and baseline fairness

`results_logs/fullpath_gcc11.jsonl` reports four shared-engine seeds and three 300-program YARPGen samples. `run_fullpath_gcc11.py` obtains the latter as three slices of a pre-existing corpus, not as independently generated runs in that script. Trace corpus generation and seed independence; disclose that these are disjoint corpus samples rather than independent campaigns unless supported. Verify whether reported standard deviations use population or sample conventions, and report a consistent convention.

`results_logs/heldout_fullpath.jsonl` reports YARPGen acceptance of 285, 292, and 299 out of 300, versus 300/300 for each engine seed. The paper now reports this imbalance. It should also explicitly state whether failed compilations contribute partial coverage and distinguish equal attempted-input budgets from equal valid-program budgets. A lead on one held-out compiler version does not rule out development-target or family-specific overfitting.

The paper says all coverage data, including covered-location sets, accompany the artifact. The checked-in rerun scripts write aggregate JSON lines; `refine_engine_cov.measure` computes sets in memory and returns counts. Locate and retain the actual sets and per-input outcomes for each reported arm, or correct the availability claim. Verify full source-path normalization across GCOV working directories and distinguish source-tree paths from generated build paths. Note that the tool filter still intentionally operates on basenames.

## 5. Claim-to-mechanism and historical-material audit

The v9 experiment log says many statement families are pure literals and that language-specific emitter templates add helpers and declarations. Attribute rules, grammar structure, completion code, and saturation settings play different roles. Describe what each contributes; do not suggest that observed coverage gains establish the attribute checks as their cause.

The visible procedural/hybrid ablation was removed, but old material remains in excluded `bugfinding` blocks, macro comments, scripts, logs, and historical repositories. Preserve research history as appropriate, but make sure restoring a block cannot silently reinstate unsupported claims. Audit other active numerical results and figure descriptions for generator and version provenance.

## Completion criteria

- Resolve or explicitly qualify the v0 full-path/configuration mismatch.
- Match every validity and attribution claim to the actual proof argument or bounded experiment.
- Make the same-grammar comparison's limits consistent across the entire paper.
- Retain or accurately describe the raw data and establish the sampling/budget protocols.
- Rebuild the PDF and verify tables, captions, figures, references, and page count.
