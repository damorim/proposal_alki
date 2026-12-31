# Handoff: highest-value work on novelty and rigor

## Goal and constraint

Strengthen the paper around one construction discipline: the shared grammar-parametric engine with synthesized attributes and reusable fragments. Improvements and headline results should exercise that engine. Attribute a result to a mechanism only when the comparison supports that attribution. Preserve the distinction between a construction argument for modeled constraints and empirical compiler or sanitizer checks.

## Priority 1: a reproducible, matched evaluation of testing value

**Question:** Does the shared engine expose compiler faults as well as or better than strong valid-input generators under a realistic budget?

- Design an evaluation against YARPGen and, if feasible, CSmith or another appropriate established valid C generator. Pin versions, target builds, architectures, options, seeds, resource limits, and oracle. Run independent campaigns at equal wall-clock and compute budgets; also report fixed attempted-input and valid-input counts as distinct measurements.
- Prefer independently selected held-out known compiler bugs with affected and fixed versions, or a prospective campaign with independently triaged defects. Do not build the generator or select configurations using the test bugs. Keep a record of discovery dates, selection criteria, exclusions, and target versions.
- Use a suitable oracle for each bug class. For wrong-code testing, establish that compared programs have defined behavior to the extent supported by the method and validate the oracle with positive and negative controls. Compiler acceptance and sanitizer success are corroboration, not a proof of defined execution. Confirm reproducibility and deduplicate at the root-cause level where possible; distinguish signatures from distinct bugs.
- Report all arms, unsuccessful campaigns, uncertainty across independent runs, and generated/accepted/executed counts. Coverage remains useful supplementary evidence, not a substitute for faults found. If a credible bug study is not feasible, report that limit instead of constructing a favorable benchmark.

**Why it matters:** A competitive fault-detection result establishes testing value beyond line coverage and addresses the most consequential evaluation gap.

## Priority 2: isolate the contributions of attributes and fragment reuse

**Question:** Which benefits arise from synthesized summaries and reusable fragments, as opposed to the grammar, completion template, or a baseline's sampling behavior?

- Build within-engine ablations for representative constraints that actually bind, including C where feasible. Hold the grammar, completion policy, seed/budget protocol, and other behavior fixed; vary only the intended check or representation. Verify with instrumentation that each arm exercises the changed mechanism and disclose when disabling a check also changes the output distribution.
- Measure validity, valid-output throughput, output size and diversity, memory, and downstream coverage. Compare attempted and accepted inputs explicitly. Avoid treating an invalid-heavy checks-off arm as a stand-in for a strong valid generator.
- For reuse, compare against regeneration using the same construction and a compatible target size; characterize the finite pool's effect on repetition and output distribution. Distinguish the measured representation from the separate DAG experiment.
- Compare against a competent constructive top-down policy on the same constraints and budgets, including the cost of authoring any additional range-restricted rules. The current ablation already shows top-down can be valid; assess when reusable synthesized summaries provide a measurable advantage rather than claiming bottom-up is necessary.

**Why it matters:** A controlled mechanism study strengthens both the novelty argument and causal interpretation.

## Priority 3: strengthen the C construction argument and validation

- Enumerate the C subset, target/compiler assumptions, grammar invariants, synthesis rules, and completion-template obligations. Trace each modeled undefined-behavior risk to the rule or construction that addresses it. Identify constraints handled structurally or procedurally rather than by attribute checks.
- Inspect the refined grammar's literal statement families and helper templates. Check that interval summaries remain sound through expressions, state updates, conversions, indexing, and control flow within the stated subset. Record uncovered or implementation-dependent cases and narrow claims accordingly. Do not infer universal correctness from GCC acceptance.
- Analyze the GCC/Clang acceptance gap with per-program diagnostics for the actual measured configuration; retain counts and representative examples. Report GCC and Clang acceptance separately. Account for sanitizer build failures, timeouts, runnable programs, and the selection of the checked subset.
- Add targeted, independent checks for important invariants and regression cases discovered during the audit; use meaningful oracles rather than tests that merely duplicate the implementation. Separate evidence for modeled properties from claims about all C semantics.

**Why it matters:** The paper's core promise depends on the correctness of its language-specific theory and completion policy.

## Priority 4: package the artifact and audit every headline claim

- Prepare an anonymous, runnable artifact with pinned engine/theory/grammar revisions, generator and baseline versions, build instructions, seeds, configuration, target binaries or build recipes, and resource requirements. Provide a small smoke test and a documented path to reproduce full experiments.
- Produce a claim-to-data manifest mapping every table, figure, and headline number to scripts, exact inputs, raw per-run outcomes, and results. Retain covered-location sets and source paths when claiming line coverage. Record compiler exit status for every attempt and determine whether failed compilations contribute partial coverage.
- For the current GCC comparison, verify the v0 and v9 grammar **and theory/template** revisions, matched saturation settings, corpus construction, and YARPGen slice provenance. Explain the held-out acceptance imbalance and avoid treating corpus slices as independent campaigns without evidence.
- Clearly label development feedback versus held-out evaluation and report the limitations of a single held-out compiler version and architecture. Remove stale or excluded old-generator material from active claims, while preserving historical records as appropriate.

**Why it matters:** Readers need to verify that the reported results come from the stated shared engine and protocol.

## Priority 5: sharpen the novelty case against closest work

- Build a compact, evidence-backed comparison of Alki and the closest grammar/typed-generation approaches, including Llull, Breccia, earlier attribute-grammar generators, ISLa, Fandango, and relevant component-pool work. Check the actual papers and artifacts before asserting that another system lacks a feature.
- Compare supported input classes and constraints, how validity is expressed, whether fragments and summaries are reused, whether the engine is reused across languages, authoring burden, and measured scaling. Mark unknown or untested cells explicitly; avoid implying comparable performance without a matched experiment.
- State the contribution as a specific combination and demonstrate what that combination enables through the ablations above. Acknowledge constructive top-down alternatives and avoid claiming direction is necessary in general.
- If feasible, evaluate authoring effort with a logged, repeatable protocol: tasks, attempts, revisions, validation time, and failures. Lines of code alone are not development effort, and the existing LLM-assisted process was not logged sufficiently to support a success-rate claim.

## Decision rule

Prioritize new evidence over prose. If time permits only two efforts, do **Priority 1** and **Priority 2**, with enough of Priority 4 to make their results reproducible. If the experiments do not support a claimed advantage, report the result and narrow the paper's claims rather than reframing an unrelated generator's result as evidence for the shared engine.

## Concrete execution plan: C correctness

The following are proof and audit obligations, not established results. Start with `../code/src/realc_rich.py`, its C grammar in `../code/src/grammars/`, and `../code/src/grammar_bottomup.py`. Pin their exact revisions and the GCC dialect, target architecture, integer widths, ABI, and library assumptions. State explicitly which C constructs and properties are in scope.

1. **Create an obligation matrix.** For each production, literal statement family, helper, and completion-template block, list the emitted construct, required preconditions, asserted type/range/state invariant, implementation location, and supporting argument or check. A bare `("stmt",)` attribute in `RealCRichSpec` does not verify the contents of a literal statement; audit each family separately. Include generated helper functions and initialization in `emit`, not just `synth`.
2. **Prove expression summaries sound.** For each expression nonterminal and synthesis branch, show that every accepted child combination yields the claimed type and that the interval contains every value the generated expression can produce. Check literals, variable ranges after updates, ternary branches, casts and integer promotions, signed arithmetic, and any conservative approximations. For range reduction, show operands are bounded *before* evaluating an operation: a remainder applied after an overflowing multiplication cannot prevent that overflow. Document target-width assumptions and any implementation-defined conversions.
3. **Audit operations beyond signed arithmetic.** Check nonzero divisors, signed division edge cases, shift widths and signed-shift rules, array bounds and pointer provenance/lifetimes, initialization, object representation and union reads, aliasing, floating-point conversions and exceptional values, vector extensions, and library/builtin preconditions. Determine which issues are structurally excluded and which remain unproved; do not infer defined execution merely because a sanitizer did not report a failure.
4. **Prove composition and completion obligations.** Show declarations dominate uses; identifiers and types agree; state changes preserve any assumed ranges; control flow and loops do not violate the invariants; helpers have compatible interfaces; and the completion policy initializes the environment and preserves all obligations. Separately assess termination and output/checksum reachability if those properties are claimed. Treat unsupported or implementation-specific constructs as explicit assumptions or remove them from the claimed subset.
5. **Write a conditional theorem and validate its premises.** State a theorem of the form: for a fixed grammar, theory, completion policy, and target satisfying the listed assumptions, if every production and template preserves the listed invariants, every emitted program satisfies the stated modeled properties. Supply an inductive argument for expression composition and a separate argument for procedural/literal statements and completion. Add focused independent regression checks for discovered edge cases. Compiler acceptance, multiple front ends, and UBSan/ASan are empirical corroboration with stated denominators and exclusions, not proofs.

**Deliverables:** a machine-readable or tabular claim-to-code/invariant matrix; the proof sketch and explicit gaps; targeted test inputs and commands; retained logs; and paper wording limited to properties actually justified. If an obligation cannot be established, document a concrete counterexample or the unresolved assumption and narrow the claim.

## Concrete execution plan: comparative fault detection

1. **Freeze the protocol before measuring.** Select the unchanged shared engine with the chosen C grammar/theory and pin a version. Pin YARPGen and a suitable CSmith configuration, GCC and Clang versions/build flags, target architecture, worker count, memory limits, compile and execution timeouts, and campaign seeds. Record the versioned protocol and all exceptions. Do not substitute the historical procedural C generator for the shared engine.
2. **Separate development and test bugs.** Establish provenance for every construct family and bug used during development. Select a held-out set independently, with affected and fixed compiler revisions and a documented selection date and criteria. Check that it has not informed grammar refinement, seed selection, configuration, or analysis. If that independence cannot be established, label the experiment as reach on known bugs rather than held-out evaluation. Alternatively, run a prospective campaign and report independently triaged findings.
3. **Define an oracle and controls for each fault class.** Treat compiler crashes/assertions as one class and wrong-code as another. For wrong-code, specify the compared implementations/optimization levels and establish the input's defined-execution assumptions; record unsupported extensions and nondeterminism. Demonstrate that the harness detects known positive controls and does not flag negative controls. Compiler acceptance and sanitizers alone do not establish a valid differential test.
4. **Run matched independent campaigns.** Allocate the same wall-clock time, cores, and memory to each generator, with multiple independent seeds and equivalent execution infrastructure. Predefine handling of generation failures, invalid inputs, timeouts, and resource exhaustion. Report fixed-time results as the principal comparison; also report attempted, accepted, executed, and oracle-eligible inputs, and a separate fixed-count view where useful. A rejected compiler input may still execute instrumented compiler code and contribute coverage.
5. **Triage without inflating counts.** Reproduce every candidate, retain seeds and source, minimize where feasible, compare affected and fixed versions, and group reports by confirmed root cause. Keep crash signatures distinct from confirmed defects and from held-out bugs detected. Report all arms, zero-result campaigns, distributions and uncertainty across independent campaigns; state when root-cause confirmation is incomplete.
6. **Publish a claim-to-data package.** For every table and claim retain versions, commands, seeds, generated inputs or hashes plus reproducible inputs, per-attempt status, oracle output, triage decisions, and aggregated results. Include a smoke test and reproducibility instructions for the existing Zenodo deposit. Report line coverage separately from fault detection and identify any data or scripts that cannot be released.

**Deliverables:** preregistered protocol, held-out selection manifest, validated oracle and controls, raw campaign logs, triage records, reproducible summary tables, and a paper section that reports the measured outcome—including a null or negative result. Do not imply this evaluation has already been performed.
