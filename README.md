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
code/    Alki's code, its experiments, and the experimental data, kept separate:
  src/          the generator system (engine, attribute theories, generators, grammars)
  experiments/  scripts that run the experiments (harnesses, baselines, validation, plots)
  results/      experimental data the scripts produce and the paper reports
```

### paper/

The paper source. Build with `make` (requires a TeX distribution providing the `acmart` class):

```
cd paper && make
```

`main.pdf` is the built paper; `main.tex` is the root and pulls in the per-section `.tex` files,
`macros.tex`, and `refs.bib`.

### code/

**`code/src/`** (Alki's code):
- `grammar_bottomup.py` — the fixed, language-agnostic engine (bottom-up saturation, typed component
  store, emission), parameterized by a `LangSpec`; `stores.py` — the store backends.
- `realc_rich.py` — the C attribute theory on the shared engine (the refined grammar, synthesis
  rules, and completion policy behind the compiler-coverage results: integer core through arrays,
  structs, unsigned, vectors, control flow, and optimization-triggering patterns), UB-free by
  construction; `realc_spec.py`, `realc_int_spec.py` — smaller C theories.
- `scriptsizec.py` — the scriptsize-C generator and its validity oracles.
- `alki_generator.py` — a historical standalone procedural C generator, retained for reference only;
  it is **not** used by the paper's coverage results, which come from the shared engine via
  `realc_rich.py`.
- `fan2grammar.py`, `tar_emit.py`, `grammars/` — the grammar toolchain and definitions.

**`code/experiments/`** (scripts that run the experiments): the per-RQ harnesses, baselines,
`realc_validate.py` (two-compiler + sanitizer validity), measurement, plotting, and exploratory
drivers. Each script locates `src/` automatically, so run it directly:
`python experiments/<script>.py`.

**`code/results/`** — the experimental data backing the paper's numbers (RQ1 head-to-head, RQ2
coverage and held-out, RQ3 ablation).

Each `code/` subdirectory has its own `README.md`.
