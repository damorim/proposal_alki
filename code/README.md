# Alki pilot — how to run

Bottom-up, store-backed grammar fuzzing (the "Alki" / S-attributed-grammar work,
targeting ISSTA). This directory holds the research pilot: generators, harnesses,
experiment drivers, and the companion reports.

The pilot has **two tracks**:

- **Track A — valid-by-construction generation** (intrinsic quality + coverage):
  bottom-up saturation/composition over a normalized grammar, compared against
  top-down (Fandango) and ISLa. Produces the validity / throughput / k-path
  coverage numbers. See `REPORT.md`.
- **Track B — compiler bug-finding**: two lanes driven by the same generator
  family —
  - **crash / ICE** (assertion-enabled trunk gcc/clang), see `CAMPAIGN.md`;
  - **differential wrong-code** (miscompilation), the current active work:
    UB-free-by-construction programs compiled under many (compiler, optimization)
    configs, outputs compared by checksum. See `README_FOR_ANALYSIS.md`.

Authoritative companions, read these for *results and provenance* (this file is
only *how to run*):

| Doc | What it holds |
|---|---|
| `REPORT.md` | Track-A findings, numbers, honest caveats |
| `GENERATORS.md` | Map of every generator/harness → paper section, **ACTIVE vs. SUPERSEDED** status (read this before analyzing any script) |
| `CAMPAIGN.md` | Crash-fuzzing campaign report (unique crashes, reproducers) |
| `README_FOR_ANALYSIS.md` | What to analyze in the differential lane + corpus **provenance** |

---

## 0. Requirements

- **Python 3.8+**. The core generators (`alki_diff.py`, `grammar_bottomup.py`
  core) are **standard-library only**.
- Optional Python packages, per experiment: `psutil` (RSS sampling in
  `fuzzer.py`), `lmdb` (memory-mapped store backend), `fandango` and its deps
  (only for the head-to-head comparisons in Track A).
- **C compilers** for Track B. The differential harness expects several
  (compiler, version) pairs. On the campaign host (`fas10`) these are
  `~/freshgen/gcc17`, `~/freshgen/clang20` (assertion/checking-enabled trunk),
  plus release `gcc-12` / `clang-19`. To run locally, point them at whatever you
  have (e.g. Homebrew `clang` / `gcc-16`) — see §2.3.

> **/tmp discipline.** Nothing in this pilot should write bulk data to `/tmp`.
> The differential harness takes an explicit `WORKROOT` (put it under `$HOME`)
> and sets `TMPDIR` under it so compiler temporaries never touch `/tmp`.

---

## 1. Track B — differential wrong-code (the active pipeline)

Three files do everything: the generator `alki_diff.py`, the harness
`diff_harness.py`, and the inspectable corpus sample under `diff_corpus_sample/`.

### 1.1 Generate one program (inspect the generator)

```bash
# baked (= the published default generator, byte-identical to the campaign baseline)
python3 alki_diff.py 42 > prog.c

# enriched: runtime-seed + interprocedural call graph + signed + pointers
python3 alki_diff.py 42 rt enrich > prog.c
```

`alki_diff.py SEED [rt] [enrich]` prints a complete, self-contained C program to
stdout. It is **deterministic by seed**: the same seed + same generator always
produces the identical program. The three modes map to
`gen_program(rng, seed, runtime=, enrich=)`:

| CLI | `runtime` | `enrich` | what it is |
|---|---|---|---|
| `alki_diff.py N` | False | False | published **baked** baseline (frozen, byte-identical) |
| `alki_diff.py N rt` | True | False | adds a wide `argv[1]` seed (defeats compile-time constant-folding) |
| `alki_diff.py N rt enrich` | True | True | + call graph, masked signed arithmetic, in-bounds pointers, reductions |

Programs are **UB-free by construction** (unsigned-wrap arithmetic, masked
shifts, nonzero divisors, masked indices, negative-centered signed masking) and
take a numeric seed as `argv[1]` that drives data values and loop trip counts:

```bash
python3 alki_diff.py 42 rt enrich > prog.c
cc -w -O2 prog.c -o prog && ./prog 255   # prints a 64-bit checksum
```

### 1.2 Run a differential campaign

```bash
# env selects the generator mode (default = baked); WORKROOT must be under $HOME
ALKI_DIFF_RUNTIME=1 ALKI_DIFF_ENRICH=1 \
  python3 diff_harness.py NWORKERS NPROG_PER_WORKER SEEDBASE WORKROOT
```

- `NWORKERS` — parallel worker processes.
- `NPROG_PER_WORKER` — programs each worker generates (total = product).
- `SEEDBASE` — first seed; worker `w`, program `k` uses `SEEDBASE + w*NPROG + k`
  (so disjoint seed bases give disjoint corpora — use different bases per arm).
- `WORKROOT` — a scratch dir **under `$HOME`** (e.g. `~/diffrun`); each worker
  gets a subdir, binaries are overwritten in place (no accumulation), and
  `TMPDIR` is set under it.

Environment flags (unset = baked default):
`ALKI_DIFF_RUNTIME=1` → runtime-seed mode, `ALKI_DIFF_ENRICH=1` → enriched mode.

**What it does per program:** compile under every `(compiler, opt)` in `CONFIGS`,
run at six `argv[1]` seeds `{1,7,64,200,255,1000}`, compare the printed checksum.
All configs must agree (the program is well-defined). A disagreement that
survives a lazy UBSan+ASan filter is saved as a **candidate** in
`WORKROOT/finds/`. The run prints matrix completeness and lane counts:

```
inconclusive: divergences_sanitizer_indeterminate=…  compile_phase(CE/CTO)=…
TOTAL generated=… compared(>=2 cfg)=… full_matrix(N cfg)=… candidates=… ub_discarded=…  [runtime=… enrich=…]
```

Lanes are kept separate on purpose: `candidates` = real divergences on
UB-free programs; `ub_discarded` = a sanitizer actually caught UB; `inconclusive`
= a sanitizer build/compile hung or failed (neither clean nor UB); compile
errors / ICEs are a separate lane (handled by the crash hunt, not here).

**Quick local smoke** (edit `CONFIGS` first, §2.3):

```bash
ALKI_DIFF_RUNTIME=1 ALKI_DIFF_ENRICH=1 python3 diff_harness.py 4 25 1 ~/diffsmoke
```

### 1.3 The equal-budget A/B campaign (fas10)

The full campaign driver lives on the host at `~/freshgen/diffv2/run_campaign.sh`
(**not** the `run_campaign.sh` in this directory, which belongs to the unrelated
ingest pipeline). It runs two equal-budget arms — ARM A baked (seedbase 1),
ARM B runtime+enrich (seedbase 5000000) — over the 14-config assertion-enabled
matrix:

```bash
# on fas10, in ~/freshgen/diffv2
./run_campaign.sh NWORKERS NPROG_PER_WORKER      # e.g. 180 2800 = 504000/arm
```

### 1.4 The inspectable corpus sample

`diff_corpus_sample/` holds a deterministic seed sample of the campaign inputs so
the generated programs can be read without regenerating 500k of them:

- `baked/`    — 300 programs `b000001.c … b000300.c` (seeds 1..300).
- `enriched/` — 300 programs `e5000000.c … e5000299.c` (seeds 5000000..5000299).
- `MANIFEST.sha256` — pins **every** file to the generator's md5 plus its exact
  `gen_program(...)` call.

> **Provenance matters.** A sample is reproducible only against the exact
> generator that produced it — **seed alone is not enough once the code
> changes.** `MANIFEST.sha256` records the generator md5; verify before trusting
> the sample:
> ```bash
> md5 alki_diff.py          # must match the md5 in MANIFEST.sha256
> # regenerate one file and diff it:
> python3 -c "import alki_diff,random; print(alki_diff.gen_program(random.Random(5000000),5000000,runtime=True,enrich=True))" \
>   | diff - diff_corpus_sample/enriched/e5000000.c && echo MATCH
> ```

---

## 2. Setup notes for Track B

### 2.1 Determinism

Every program is a pure function of `(generator source, seed, mode)`. To
reproduce any campaign input, you need all three — keep the generator's md5, not
just the seed.

### 2.2 Soundness of the oracle

Unsigned overflow is **defined** (wraparound), so the UB filter enables only
`-fsanitize=undefined,address`, never the `integer` sanitizer. A sanitizer-clean
run is a filter, not a proof of defined behavior; the checksum is a single 64-bit
polynomial (position-sensitive, collisions possible in principle). These are
documented limitations, not bugs — see `README_FOR_ANALYSIS.md`.

### 2.3 Running locally (no fas10)

`diff_harness.py`'s `CONFIGS` list names the fas10 compiler paths. To run on a
laptop, edit `CONFIGS` (and `CLANG20`, used by the UB filter) to point at local
compilers, e.g.:

```python
CLANG20 = "/opt/homebrew/opt/llvm/bin/clang"
CONFIGS = [(CLANG20,"-O0"),(CLANG20,"-O2"),(CLANG20,"-O3"),
           ("/opt/homebrew/bin/gcc-16","-O0"),("/opt/homebrew/bin/gcc-16","-O2"),("/opt/homebrew/bin/gcc-16","-O3")]
```

### 2.4 Predicate profiling (diagnostic)

`profile_campaign_predicates.py` (in `../paper/`) instruments the predicated
reductions in a corpus sample and reports how often each branch sees both
outcomes. Note it runs programs with **no argument** (seed = 1): to profile the
runtime-seeded generator honestly, run each program across the harness's six
`argv[1]` seeds instead of a single invocation.

---

## 3. Track A — valid-by-construction generation

(Established work; full narrative and numbers in `REPORT.md`.)

```bash
# Phase 0 — store-determinism smoke (STLC), pick a backend:
python3 fuzzer.py --backend {mem,sqlite,lmdb} --n 500000 [--samples 3]

# Phase 1 — scriptsize-C bottom-up vs top-down (validity/throughput/diversity):
python3 scriptsizec_experiment.py --mode {td,bu,bu_sized,bench} [--target-len L]
python3 run_phase1.py            # -> results.json
python3 plots.py                 # -> phase1.png

# Head-to-head vs Fandango, and size scaling:
python3 compare_fandango_bu.py   # -> compare.png   (needs fandango)
python3 scaling_by_size.py       # -> scaling.png

# Phase 2 — consolidated table incl. ISLa + k-path coverage:
python3 compare_all.py           # -> compare_all.json, compare_all.png
python3 coverage_curve.py        # -> coverage_curve.png

# RQ1 (5-format intrinsic quality) drivers:
python3 rq1_run.py               # CSV / XML / tar / reST
```

Preparation step (fairness: same grammar as Fandango/ISLa):

```bash
python3 fan2grammar.py SOME.fan  # -> *.grammar.json + *.bnf
```

### Track-A file index

| file | purpose |
|------|---------|
| `grammar_bottomup.py` | bottom-up saturation + compositional C1/C2 attribute rules (the reusable core) |
| `fan2grammar.py` | `.fan` → normalized grammar (1:1 productions) |
| `stores.py` | pluggable component store: `mem` / `sqlite` / `lmdb` |
| `fuzzer.py` | Phase-0 STLC store-determinism harness |
| `scriptsizec.py` | scriptsize-C oracle (`well_scoped`) + naive top-down generator |
| `scriptsizec_experiment.py` | generators: `--mode td\|bu\|bu_sized\|bench` |
| `metrics.py` / `isla_coverage.py` | k-path coverage (k=4) via Fandango's / ISLa's own tools |
| `interleaved_gen.py` | high-coverage valid generator (94.1% k-path in ISLa's metric) |
| `rq1_run.py` | RQ1 driver for CSV/XML/tar/reST |
| `tar_emit.py` | tar USTAR procedural emitter (checksum at emit time — see `GENERATORS.md` §3.4) |

---

## 4. Provenance

The superseded pre-consolidation prototypes have been **removed** from this
directory (the old `richc*` real-C tower, and the `cgen.py` / `difftest.py`
differential prototypes that predated the sanitizer-filtered `alki_diff.py` +
`diff_harness.py`). Everything left here is active. `GENERATORS.md` maps each
remaining generator/harness to the paper section it supports and records which
prototypes were retired, so a reviewer never mistakes dead code for the campaign
code.
