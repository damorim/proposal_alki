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

## HANDOFF_COVERAGE_AUDIT.md (Codex) — all 6 points addressed (2026-12-30, NOT committed)

User bar: remove every fine-tune reference AND lose nothing of substance ("small losses are fine");
rename RealC/rich-C -> just "C" (a supported language like scriptsize-C). All coverage keys now FULL PATHS.

1. **Rich-C checks-on/off (#3 `alki_seedless` `vbc`) removed from VISIBLE paper.** The only visible uses
   were eval:abl "Validity on complex C", discussion, and an intro clause. Rewrote all three to rest on the
   SHARED-ENGINE ablations already present (scriptsize-C 2x2 \abBuOn/\abBuOffReal; range ablation \abRangeBU)
   + the real C \rcValidGcc/\rcSan. `\genValidVbcOn/Off/\genCampaignN` now appear ONLY inside the excluded
   `bugfinding` block (verified absent from the PDF via pdftotext). Not a shared-engine checks-off coverage
   number -- justified: in realc_rich, scope/type-correctness is structural (grammar+template), only the
   overflow guard is a toggleable check (gates UB-freedom, not compile-acceptance).
2. **Coverage keys full path.** Driver gcov_one now keys `(normalized full path, line)` (TOOL filter on
   basename); re-ran all arms. Full-path vs basename differs by ~2 lines (233269 vs 233267) -- negligible,
   and the paper's "full source path" claim is now literally true.
3. **gcc acceptance != proof + clang reasons verified.** charc_v9.py (coverage config): gcc 100%, clang
   86.05% (CI [84.5,87.5]). clang_reasons.py captured WHY clang rejects ~14%: clang's stricter atomic-op
   argument typing (dominant) + GNU-only constructs (nested fns, GCC builtins, GCC-vector init) -- all
   gcc-accepted, dialect not invalidity. eval:char now states this + "gcc acceptance is not a proof" +
   sanitizer-denominator exclusion. Sanitizer-clean 100% / 354 runnable (CI [98.93,100]).
4. **Fandango same-grammar softened:** "differ only in whether checks run" -> acknowledges different
   generators/distributions, earlier grammar, different budget/basis; finding scoped.
5. **Fairness:** YARPGen now 3 disjoint samples (gcc-11.4 mean 210,502 +/- 1740; held-out 219,923 +/- 3678);
   held-out valid-budget clarified (engine 300/300 by construction vs YARPGen 285-299/300, not credited a
   larger budget); saturation explicitly not isolated from grammar ("both pure-engine levers").
6. **README fixed:** alki_generator.py relabeled historical/"not used by coverage results"; realc_rich.py is
   the coverage theory.

### CORRECTED FINAL NUMBERS (full-path, config-consistent; results_logs/)
- gcc-11.4: engine **233,409 +/- 143** (4-seed), YARPGen **210,502 +/- 1740** (3-sample), **1.11x**, 100% gcc-valid.
- held-out gcc-13.3.0: engine **234,517 +/- 269**, YARPGen **219,923 +/- 3678**, **1.07x**, standing preserved.
- characterization (coverage config 360/3000): gcc **100%**, clang **86.1%** [84.5,87.5], sanitizer-clean **100%**/354 [98.93,100].
- Macros: \covEngineRefined 233409, \covYarp 210502 (+\covYarpSd), \covEngineVsYarp 1.11x, \covHeldout* updated,
  \rcValid 86.1 / \rcValidGcc 100 / \rcValidClang 86.1 / \rcValidCI [84.5,87.5] / \rcSanN 354.
- Terminology: RealC/rich-C -> "C" everywhere visible (labels/refs left internal). Paper compiles clean, 19 pages.

## HANDOFF_COVERAGE_AUDIT.md REVISED (Codex, round 2) — addressed (2026-12-30, NOT committed)

Accepts the new measurements as genuine; flags provenance/claim-strength/attribution. All 5 points:
1. **v0 baseline rerun full-path + MATCHED saturation.** run_v0_fullpath.py (v0 grammar+theory, maxlen=360
   per_alt=3000, full-path, 4-seed) = **201,329 +/-246** (all 300/300 gcc-valid). So the before/after now
   isolates GRAMMAR refinement at fixed saturation: 201,329 -> 233,409 = **+16%** (was the conflated +21%).
   Saturation is a separate lever kept visible: v0 default-sat 193,413 -> v0 matched-sat 201,329 (+4%).
   \covEngineBase=201329, \covEngineBaseDefault=193413, \covRefineGain=16%, Table row 0.86x.
2. **Validity claims softened.** "every one is valid by construction" -> "satisfy the modeled constraints by
   construction"; the RQ3 conflation (all-accepted + 354-sanitizer) split into: all 2000 gcc-accepted +
   354-sample sanitizer-clean "does not establish every program UB-free"; construction guarantee scoped to
   modeled constraints + dependence on rules/grammar/template/assumptions. clang-reasons scoped to the
   500-program diagnostic sample (63 rejected); "did not hand-audit all clang rejections in the full 2000."
3. **Same-grammar "isolates/proves" downgraded** to "probes / consistent with" across intro, RQ2, discussion,
   conclusion; stated it compares two different generators on an earlier grammar (not a within-generator
   ablation); "checks govern validity, not coverage." (SQL self-ablation keeps "isolates" — same generator.)
4. **Data/fairness:** YARPGen = "three disjoint slices of YARPGen's corpus, not independent campaigns";
   population s.d. stated; held-out "a program that fails to compile contributes no coverage", equal ATTEMPTED
   (not valid) budget, "one held-out version does not rule out family-specific overfitting"; covered-location
   sets claim corrected (driver computes in memory -> regenerated deterministically, not stored verbatim).
5. **Mechanism/history:** gain attributed to grammar+saturation (pure-engine), checks=validity-not-coverage;
   added a WARNING at \excludecomment{bugfinding} that restoring a block needs provenance re-check.

Paper compiles clean (now 20 pages incl. refs; was 19 -- added caveats; trimmable). v0 result in
results_logs/v0_fullpath.jsonl; script run_v0_fullpath.py. \covEngineBase and gain updated.

## HANDOFF_NOVELTY_RIGOR.md -- Priority 2+3 work (2026-12-30, autonomous)

Decision rule: new evidence over prose; narrow claims if an experiment doesn't support an advantage.
Priority 1 (competitive fault study) judged NOT feasible to do rigorously/autonomously now (bug-finding
arm already deferred/inconclusive); left the honest "no competitive fault result" stance, did not
manufacture a benchmark.

**Priority 3 audit + Priority 2 ablation (NEW EVIDENCE, ablation_cchecks.py / results_logs/ablation_cchecks.json):**
Audited the refined C grammar: every modeled UB source is handled STRUCTURALLY in the grammar literals ---
signed overflow via `((e op e) % 30001)` on ±30000-bounded operands (product < 2^31), div `/((d)|1u)`,
shift `<<(e&31u)`, index `arr[(unsigned)e % 8]`, long `% 1000000007L`. Instrumented within-engine ablation
(monkeypatch the C theory's synth to count + optionally disable the signed-overflow reject branch), N=400 at
the coverage config (360/3000), gcc-11 + clang-15 + Clang UBSan/ASan:
  - **overflow_rejections = 0** (the synthesized interval check NEVER fires in the shipped grammar);
  - check-ON vs check-OFF: **byte-identical** -- gcc 100%, clang 88.5%, sanitizer 354/354 both arms.
  => **C UB-freedom is structural, not the attribute interval check.** The check is redundant in the shipped
  grammar; it binds only on grammars that admit out-of-range values (the ±(2^31-1) probe; the signed-range
  ablation). This CONFIRMS + extends the existing "no rejection among 47,434-47,657 synth calls" evidence
  (adds the check-REMOVED arm). Matches the same-grammar Fandango result (checks don't add coverage) and
  explains why: the grammar structurally enforces safety.

**Paper narrowed (rigor; per decision rule):**
- §approach:realc: signed overflow reframed as prevented STRUCTURALLY (reduction); the interval rule is a
  modeled guard that does NOT bind in the shipped grammar (0 rejections, ablation), binding only on grammars
  with out-of-range values. "Guarded by a synthesized interval rule" overclaim removed.
- §eval:abl: added the ablation (0 fires, byte-identical check-off); the attribute MECHANISM's measured value
  is on NON-LOCAL binding constraints (declare-before-use, arity); C's local UB-freedom is largely structural.
- §eval:char setup: "synthesis rule rejects..." softened to "does not bind in this grammar."
- This sharpens the novelty case (precisely locates the mechanism's contribution) and the attribution rigor
  (addresses the rescore's #2). Paper compiles clean, 20 pages.

### Honesty fix surfaced by the re-measurement
v9 two-compiler validity is **97.9%** (gcc 100%, clang 97.9%), NOT 100% -- the ~2% clang rejects are GNU-C
extensions (GCC vectors, __int128, nested fns). The old "100% both compilers" claim was corrected in
abstract/intro/eval:char. Sanitizer-clean 100% / 392 runnable (realc_validate.py N=2000). \rcValid 97.9,
\rcValidGcc 100, \rcValidClang 97.9, \rcN 2000, \rcSanN 392, \rcSanCI [99.03,100]. NOT committed yet.
