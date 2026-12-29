# `code/`

Alki's code and its experiments, kept separate:

- **[`src/`](src/)** — Alki's code: the fixed engine, the per-language attribute theories, the
  generators, the component store, the grammar toolchain, and the grammar definitions.
- **[`experiments/`](experiments/)** — the scripts that run the experiments: harnesses, baselines,
  measurement, validation, plotting, and exploratory drivers.
- **[`results/`](results/)** — the experimental data those scripts produce and the paper reports.

Experiment scripts import the system by module name, so run them with `src/` on the path, e.g.
`PYTHONPATH=src python experiments/<script>.py`. Each directory has its own `README.md`.
