# `src/` — Alki's code

The generator system. Nothing here runs an experiment or measures a baseline; that lives in
[`../experiments/`](../experiments/), and the data those produce is in [`../results/`](../results/).

The files fall into four roles:

1. **Engine** — the fixed, language-agnostic machinery.
2. **Attribute theories** — the per-language `LangSpec`s that instantiate the engine. Engine +
   one attribute theory *is* a generator; a new language is a new theory, nothing else.
3. **Standalone generator** — a hand-written generator that does *not* use the engine.
4. **Grammar toolchain** — preparing and emitting grammars.

## 1. Engine

- **`grammar_bottomup.py`** — the fixed bottom-up engine: the `LangSpec` interface (`seed_attr`,
  `synth`, `is_valid`, `store_key`, `emit`), the saturation loop that composes grammar fragments
  into a typed component store, and `load_grammar`. Never edited per language.
- **`stores.py`** — component-store backends (`BACKENDS`): the flat node store and the functional
  DAG with structural sharing evaluated in the ablation.

## 2. Attribute theories (`LangSpec`s on the engine)

A real-C theory in three increasing-richness steps, each a `LangSpec` for `grammar_bottomup.py`
that carries a C type plus a value-range interval per expression and returns `⊥` on any
composition that could trigger undefined behavior (so UB-freedom is in the theory, not trusted to
the grammar):

- **`realc_int_spec.py`** — `RealCInt`, the integer core. The minimal demonstration that real-C
  validity rides on the shared engine.
- **`realc_spec.py`** — `RealCSpec`, extends it to signed int/short/char, unsigned, fixed-size
  arrays, a by-value struct, and GCC vectors.
- **`realc_rich.py`** — `RealCRichSpec`, the richest: adds `long`/`__int128`/`double`/`long double`,
  union, enum, control flow, and the optimization-triggering construct families. **This is the
  theory behind the paper's generality result** (the engine reaching 82% of the tuned generator's
  coverage).

(`scriptsizec.py` below carries scriptsize-C's own scope logic; `stateful_spec.py`, a
proof-of-concept theory, lives in `../experiments/`.)

## 3. Standalone generator

- **`alki_generator.py`** — the performance-tuned procedural real-C generator that produces the
  compiler-coverage headline. Unlike the theories above it does **not** use the engine: it is a
  separate, hand-written realization of the same discipline (range + liveness, UB-free by
  construction), kept because it is what the coverage study measured.
- **`scriptsizec.py`** — the scriptsize-C generator and its validity oracles (`clang_ok`,
  `well_scoped`, `TopDown`, `skeleton`), used in the head-to-head comparison.

## 4. Grammar toolchain

- **`fan2grammar.py`** — converts a baseline Fandango `.fan` grammar to Alki's `grammar.json`
  one-to-one (context-free productions only; the semantic constraints are the attribute theory's
  job). A fairness device so every tool consumes an identical grammar.
- **`tar_emit.py`** — the tar procedural emitter (512-byte header, size field, checksum), the one
  format whose byte-level invariant the attribute rules do not express.
- **`grammars/`** — grammar definitions: `.bnf` inputs and their converted `.grammar.json` forms
  (scriptsize-C, CSV, XML, reStructuredText, tar, and the real-C variants).

See **`GENERATORS.md`** for more detail on the generator family.
