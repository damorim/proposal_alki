# `src/` — Alki's code

The generator system itself: a fixed, language-agnostic engine plus the per-language
*attribute theories* and generators that instantiate it. Nothing here runs an experiment or
measures a baseline; that lives in [`../experiments/`](../experiments/), and the data those
produce is in [`../results/`](../results/).

## The engine

- **`grammar_bottomup.py`** — the fixed bottom-up engine. Defines the `LangSpec` interface
  (`seed_attr`, `synth`, `is_valid`, `store_key`, `emit`), the saturation loop that composes
  grammar fragments into a typed component store, and `load_grammar`. A language is supplied as
  one `LangSpec`; the engine is never edited per language.
- **`stores.py`** — component-store backends (`BACKENDS`), including the flat node store and the
  functional DAG with structural sharing evaluated in the ablation.

## Attribute theories (LangSpecs on the engine)

- **`realc_rich.py`** — `RealCRichSpec`, the real-C attribute theory behind the paper's
  generality result: signed/unsigned/`long`/`__int128`/`double`/`long double`, arrays, struct,
  union, enum, GCC vectors, control flow, multi-function calls, and optimization-triggering
  patterns, all UB-free by construction (value-range intervals with `⊥` on possible overflow;
  div/shift/index made safe in construction).
- **`realc_spec.py`** — `RealCSpec`, a smaller real-C theory (signed/unsigned integers, arrays,
  struct, GCC vectors).
- **`realc_int_spec.py`** — `RealCInt`, the integer core (C type plus a value-range interval per
  expression); the minimal demonstration that real-C validity rides on the shared engine.

## Generators

- **`alki_generator.py`** — the performance-tuned procedural real-C generator that produces the
  compiler-coverage results (range + liveness disciplined, UB-free by construction). Self-contained.
- **`scriptsizec.py`** — the scriptsize-C generator and its validity helpers (`clang_ok`,
  `well_scoped`, `TopDown`, `skeleton`) used as oracles in the head-to-head comparison.

## Grammar toolchain

- **`fan2grammar.py`** — converts a baseline BNF / Fandango `.fan` grammar to Alki's
  `grammar.json` one-to-one.
- **`tar_emit.py`** — the tar procedural emitter (512-byte header, size field, checksum), the one
  format whose byte-level invariant the attribute rules do not express.
- **`grammars/`** — grammar definitions: `.bnf` inputs and their converted `.grammar.json` forms
  (scriptsize-C, CSV, XML, reStructuredText, tar, and the real-C variants).

See **`GENERATORS.md`** for more detail on the generator family.
