# Handoff: audit of the revised shared-engine paper

## Goal

The paper should depend on one construction discipline: the grammar-parametric shared engine with synthesized attributes and fragment reuse. The separately tuned procedural C generator and the earlier procedural/hybrid C generator must not be presented as implementations of that engine or as evidence for its mechanism. The author asks that the final paper not depend on the fine-tuned alternative anywhere.

The new coverage-refinement experiment is a promising change: `../code/experiments/refine_engine_c/refine_engine_cov.py` calls `grammar_bottomup.saturate` with a C theory, and `results_logs/confirm_v9_3seed.jsonl` records four runs of 300 programs. This handoff flags claims and provenance that still need work; do not discard the new result without checking it.

## 1. Rich-C checks-on/off result still relies on a different generator

Visible `evaluation.tex`, RQ3, reports 5,040 samples with checks on/off using `\genValidVbcOn`, `\genValidVbcOff`, and `\genCampaignN`, and says the same mechanism carries to the richer C generator of RQ2. Trace these macros and the original `richc_camp.log` to the generator and experiment that produced them. The local record `../code/experiments/refine_engine_c/FINDINGS_AND_PENDING_FIXES.md` identifies the rich-C validity/coverage ablation as `alki_seedless.gen_program_plus8` with its `vbc` toggle, a procedural/hybrid generator rather than the shared engine. `../code/experiments/keystone/keystone_c_ab.py` likewise imports that server-side generator; its source is not present at that path in this workspace, so verify the exact provenance of the 5,040-program numbers before drawing a final conclusion.

Remove this result from the visible paper if it depends on that generator, or rerun a meaningful checks-on/off experiment using the actual refined shared-engine grammar and theory. Do not imply that the checks-off result establishes anything about the refined engine until the shared-engine comparison has been run and audited. Check the abstract, introduction, discussion, figure, conclusions, and all numerical macros for dependent claims. The SQLite shared-engine ablation is a separate result; do not remove it merely because the C result is suspect.

## 2. Coverage keys: full path claim conflicts with the driver

RQ2 says the new experiment counts `(full source path, line)` pairs. In `../code/experiments/refine_engine_c/refine_engine_cov.py`, `gcov_one` instead adds `(os.path.basename(src), lineno)`. Files sharing a basename can be merged. The driver also filters with a basename regex. Determine which actual driver and version produced each reported result; do not assume a later correction was used. If the logged runs used the checked-in basename driver, either disclose that limitation and remove the full-path assertion, or rerun all compared arms with normalized full paths and retained raw location sets. Preserve the same treatment for engine versions and YARPGen, and verify the held-out measurements separately.

## 3. GCC acceptance is not a construction proof

The paper repeatedly equates all sampled programs compiling under GCC with every program being valid by construction. GCC acceptance does not establish C semantics or absence of undefined behavior. The current characterization reports 2,000 generated programs, GCC acceptance 100%, GCC-and-Clang acceptance 97.9%, and 392 runnable Clang sanitizer checks. State the exact samples and denominators; retain the qualifier that correctness depends on the rules, templates, and modeled assumptions. Verify the reason for each Clang rejection from compiler diagnostics before asserting that all are harmless GNU extensions. Sanitizer build failures and timeouts are excluded from the sanitizer denominator and should remain disclosed.

## 4. The same-grammar Fandango comparison is overstated

RQ2 says that the shared engine and syntax-only Fandango arms differ *only* in whether checks run. They use different generators and may sample different output distributions even with the same grammar and template. The reported comparison also uses an earlier grammar, different budget and coverage basis from the refined-engine headline. Describe what is controlled and what is not, and scope its findings to the tested grammar and runs. A stronger claim requires a true matched self-ablation or additional distribution analysis.

## 5. Coverage-refinement evidence and comparison fairness

Audit the new result end to end: theory/grammar and engine revisions, generated corpora, saturation settings, compiler and gcov versions, build, seeds, size matching, acceptance rates, filtering, and all raw data. The paper quotes a four-seed refined-engine mean against a YARPGen value; establish the number of independent YARPGen runs and uncertainty. On the held-out compiler the checked-in summary reports 300/300 engine programs accepted versus 285/300 YARPGen, so explain how rejected inputs are counted and avoid a claim of matched valid-program budgets unless the protocol supports it. Coverage feedback was applied to the development compiler; a held-out version helps but does not prove absence of overfitting. Coverage is not a comparative bug-finding result.

The refined grammar uses numerous pure-literal statement families and a language-specific emitter. Inspect what the attribute rules actually check and where correctness is encoded in grammar productions or procedural templates. Do not credit every result to attribute checks or imply that coverage gains isolate the grammar from saturation settings and completion policy. The experiment log explicitly records changes in those settings.

## 6. Remove or clearly quarantine historical dependencies

Search the compiled PDF, active LaTeX, excluded `bugfinding` blocks, macros/comments, scripts, README files, and figure for the old tuned C generator and the procedural/hybrid rich-C generator. The user wants the paper not to depend on the alternative; preserve historical artifacts if useful, but clearly mark them as historical and ensure no active claim or result silently draws on them. The root README currently describes `alki_generator.py` as the coverage-study generator and may be stale. Do not delete untracked or historical files without checking their role.

## Completion criteria

- Each visible experimental claim has a traceable generator, grammar/theory revision, driver, data, and measurement protocol.
- The shared-engine claims are supported by shared-engine runs; excluded/historical results are not silently reused.
- Figures and prose describe one central discipline and make any baseline explicit.
- The PDF rebuilds, tables and references resolve, and the report states what could not be independently reproduced or verified.
