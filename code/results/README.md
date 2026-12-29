# `results/` — experimental data backing the paper

Measured data (and the small harnesses co-located with it) behind the paper's numbers. Produced by
the scripts in [`../experiments/`](../experiments/); consumed by the tables and boxed results in the
paper. Large generated corpora are not kept here, only the measurements.

- **`rq2_matched/`** — RQ1 constrained-C head-to-head under the hardened, size-matched two-compiler
  protocol (`rq2_sized.json`), with its validity methodology note.
- **`rq3_srcaware/`** — RQ2 source-aware coverage: per-tool covered-line counts, the selection
  (random vs diversity-ordered) experiment, and the held-out-compiler runs (`*.select.json`,
  `*.heldout*.json`).
- **`realc_generality/`** — the shared-engine real-C coverage study: the engine-native generator vs
  the procedural one, equal-time and fixed-count harnesses, and the validation log.
- **`rq3_heldout/`** — held-out gcc coverage standings for Alki and the baselines, with the build
  script and summary.
- **`rq4_range_ctor/`** — RQ3 ablation: value-range UB-freedom by expression depth
  (`d1`–`d6.json`) for bottom-up, top-down, and the constructive range-aware top-down policy.
