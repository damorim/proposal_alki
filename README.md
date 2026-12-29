# Alki: Bottom-Up, Valid-by-Construction Input Generation with S-Attributed Grammars

Alki builds structured inputs bottom-up from an S-attributed grammar. Each fragment carries
synthesized attributes recording what it provides and what it still needs; composition propagates or
discharges those obligations by a constant-time attribute check rather than by solving, so the inputs
satisfy the grammar's semantic constraints by construction, with no SMT solver, no evolutionary or
backtracking search, and no seed corpus. A new language is supplied as a single *attribute theory*
(the attribute domain, the per-production synthesis rules, and the validity predicate); the engine
itself is fixed and language-agnostic.

## Repository layout

```
paper/   LaTeX source of the paper and the built PDF
code/    the generator: engine, attribute theories, grammars, harnesses, and result data
```

### paper/

The paper source. Build with `make` (requires a TeX distribution providing the `acmart` class):

```
cd paper && make
```

`main.pdf` is the built paper; `main.tex` is the root and pulls in the per-section `.tex` files,
`macros.tex`, and `refs.bib`.

### code/

- `grammar_bottomup.py` — the fixed, language-agnostic engine (bottom-up saturation, typed component
  store, emission), parameterized by a `LangSpec`.
- `realc_rich.py`, `realc_spec.py`, `realc_int_spec.py` — real-C attribute theories instantiated on
  the shared engine (integer core through arrays, structs, unsigned, vectors, control flow, and
  optimization-triggering patterns), UB-free by construction.
- `alki_generator.py` — the performance-tuned real-C generator used for the compiler-coverage study.
- `realc_validate.py` — the two-compiler (gcc + clang) acceptance and UBSan/ASan validity harness.
- `scriptsizec.py`, `rq1_run.py`, `rq3_baseline.py`, `td_vs_bu_range.py`, and the other scripts —
  the per-experiment generators and harnesses.
- `grammars/` — grammar definitions: `.bnf` inputs and their converted `.grammar.json` forms.
- `results/` — small result data backing the paper's numbers (RQ2 head-to-head, RQ3 coverage and
  held-out, RQ4 ablation).
- `README.md`, `GENERATORS.md`, `REPORT.md` — notes on the code and experiments.
