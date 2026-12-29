# `experiments/` — scripts that run the experiments

These scripts drive Alki (from [`../src/`](../src/)) and the baselines, measure them, and write
the data in [`../results/`](../results/). Alki's system code is *not* here; only the harnesses,
measurement, comparison, plotting, and exploratory drivers are.

## Running them

Each script locates Alki's `src/` automatically (a short bootstrap walks up to the directory
containing `src/grammar_bottomup.py` and adds it to the path), so you can run one directly from
anywhere, with no `PYTHONPATH` to set:

```
python experiments/rq1_run.py
```

Many scripts were run on lab servers and still contain environment-specific paths (instrumented
GCC builds, corpora, worker counts); they are provided for reference and reproducibility of
method, and generally need those paths adapted to re-run.

## What's here, by purpose

**RQ1 — head-to-head with grammar-based generators (speed/validity/diversity).**
`rq1_run.py`, `rq1_aggregate.py`, `rq1_sc.py`, `compare_fandango_bu.py`, `scriptsizec_experiment.py`.

**RQ2 — compiler-coverage reach.**
`rq3_baseline.py`, `coverage_curve.py`, `coverage_directed.py`, `isla_coverage.py`,
`diagnose_coverage.py`, `scaling_by_size.py`, `compare_all.py`.
(The source-aware coverage and selection/equal-time harnesses ship with their data under
`../results/rq3_srcaware/` and `../results/realc_generality/`.)

**RQ3 — ablation.**
`td_vs_bu_range.py` (bottom-up vs top-down value-range validity), `measure_dag.py`,
`measure_extension.py` (store/sharing memory), `interleaved_gen.py` (emission interleaving),
`metrics.py` (k-path).

**Validity / UB-freedom.**
`validate_shared_c.py` exercises the checked-in C theory with GCC and Clang and runs a prefix through Clang UBSan/ASan. Example: `SAN_N=100 python3 experiments/validate_shared_c.py 300 gcc-11 clang`. See `../results/realc_generality/original_logs/README.md` for the recorded run and limitations.

`realc_validate.py` — two-compiler (gcc + clang) acceptance plus UBSan/ASan runtime checks.

**Bug-finding (deferred arm, excluded from the paper).**
`crash_fresh.py`, `crashfuzz.py`, `ingest.py`, `ingest_campaign.py`, `perturb_test.py`,
`alki_diff.py`, `diff_harness.py`.

**Proof-of-concept and exploratory drivers.**
`poc_unify.py`, `stateful_poc.py`, `stateful_spec.py`, `dag_fuzzer.py`, `cgen_bu.py`,
`fuzzer.py`, `feedback_gen.py`, `expr_experiment.py`, `run_phase1.py`, `protocol_example.py`,
`analyze_blockers.py`, `corpus_compare.py`, `profile_campaign_predicates.py`, `plots.py`.

**Shell runners.**
`campaign.sh`, `run_campaign.sh`, `run_rq1_trials.sh`, `run_sc_trials.sh`, `run_sc2_trials.sh`.

**`REPORT.md`** — the pilot experiment report.
