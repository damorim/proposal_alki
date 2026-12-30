# Handoff: C generation and coverage feedback

## Author's direction

The final paper must follow **one construction discipline**, not present two distinct disciplines as coequal contributions. Choose between the shared S-attributed grammar and fragment-store approach and the tuned procedural C approach on the basis of verified evidence and the paper's objective. A comparison against the other approach may remain as a clearly labeled baseline if useful, but do not present its results as evidence for the chosen mechanism. Figure 1 currently shows a shared-engine authoring and generation path alongside a separate procedural C development loop. It makes the problem visible: the final figure and narrative should depict the single chosen construction discipline, with any alternative clearly identified only as a baseline. Revise the claims, figure, evaluation, and title as needed to match the choice.

## Issue

The paper's central contribution is a grammar-parametric engine that composes fragments using synthesized attributes. Its strongest cross-generator GCC coverage result, however, comes from a separate tuned C generator. Earlier draft text incorrectly described that generator as an implementation of the same S-attributed grammar and fragment-store mechanism. The draft has been corrected to distinguish them, but the relationship deserves a deeper investigation rather than treating the methods as unrelated.

## What the code shows

- `../code/src/grammar_bottomup.py` implements the shared grammar-driven engine. Its language interface includes production-specific synthesis, validity, and completion; fragments and their attributes are stored for reuse.
- `../code/src/realc_rich.py` provides a C theory for that engine, including type and value-range summaries and a language-specific emitter.
- `../code/src/alki_generator.py` is a separate procedural C generator. `Sc` tracks variable types and ranges; `gexpr` recursively constructs expressions and returns code with bounds; `_bin` combines bounds and emits safeguards such as range reduction and nonzero divisors. The generator also assembles statements and specialized program templates. These bounds are attribute-like synthesized information, and context is passed downward. The generator does not use the shared engine's grammar interface or fragment store. Do not claim that it uses no attributes, or that it implements an explicit S-attributed grammar without further evidence.
- The tuned C generator was developed using GCC coverage feedback. The shared engine can in principle be refined the same way: revise its C grammar, synthesis rules, and completion policy in response to measured coverage, then validate and measure again. The review log mentions a C grammar refinement trail, but its protocol and provenance have not been independently verified in this handoff.

## Scientific concern

The tuned generator's coverage lead over YARPGen does not establish that the shared attribute-grammar mechanism caused the lead. Its grammar/features, construction policy, output distribution, implementation, and coverage-guided development differ from the other arms. Similarly, the current same-grammar shared-engine versus syntax-only Fandango comparison cannot isolate every effect of attributes because the generators may sample different distributions. Compiler acceptance and clean sanitizer samples are useful checks, not proofs of complete C semantics or freedom from undefined behavior.

## Suggested next work

1. Trace the existing C grammar-refinement runs and coverage-feedback scripts; establish revisions, generated corpora, seeds, budgets, target versions, and whether the recorded results are reproducible.
2. Identify useful tuned-C constructs and safeguards that can be expressed in the shared engine's grammar, synthesis rules, and completion policy. Implement a documented subset, preserving the engine interface and checking modeled validity assumptions.
3. Run a coverage-guided refinement loop on the shared-engine C theory. Preserve each revision, inputs, oracle results, and coverage measurements; use a held-out compiler version for an additional check.
4. Compare shared-engine and tuned-C generators at fixed program counts and fixed time budgets, with consistent compiler and sanitizer protocols and multiple seeds. Report coverage scope, output distributions, and limitations. Use controlled ablations where feasible to distinguish grammar changes, construction policy, attribute checks, and feedback.
5. Update the paper and Figure 1 to match the verified implementation and evidence. Avoid attributing a cross-generator result to any one mechanism unless the experiment isolates it.

The main open question is whether a coverage-refined attributed C grammar on the unchanged shared engine can approach or exceed the tuned generator's compiler coverage while preserving its validity properties. This has not been established.
