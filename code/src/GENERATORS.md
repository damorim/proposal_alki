# Generators & grammars: what produced each paper result

Map from every generator/harness to its role and the paper section it supports, and
an explicit **active vs. superseded** status. Purpose: so an artifact reviewer (or a
future us) never again mistakes a dead prototype for the campaign code. This exact
confusion already happened once — see "Provenance lesson" below.

Status legend: **ACTIVE** = produced a number in the paper, or is a current tool.
**SUPERSEDED** = a pre-consolidation prototype, kept only for history; produces no
paper number. **PROPOSED** = new, not yet run as a campaign.

## Active — shared 5-format engine (RQ1: intrinsic quality)

| File (in `pilot/`) | Role | Paper |
|---|---|---|
| `grammar_bottomup.py` | The bottom-up saturation + composition engine over the normalized grammar (1:1 with Fandango/ISLa productions). The reusable core. | §3, §4.2 (RQ1) |
| `fan2grammar.py` | Preparation step: Fandango `.fan` → our normalized grammar, 1:1 productions. | §3.4, §4.1 |
| `stores.py` | Pluggable component store (the typed fragment pool). | §3.2 |
| `tar_emit.py` | tar USTAR procedural emitter (checksum/size at emit time — **not** an attribute; see §3.4). | §4.2 (tar) |
| `rq1_run.py` | RQ1 driver for CSV/XML/tar/reST. | §4.2 |
| `scriptsizec_experiment.py` | Phase-1 scriptsize-C driver: bottom-up vs top-down, validity/throughput/diversity. | §2, §4.2, §4.4 |
| `scriptsizec.py` | scriptsize-C oracle (`well_scoped`) + naive top-down generator. | §2, §4.4 |

## Active — real-C generators (RQ2 coverage/crash, RQ4 trunk)

These are the **load-bearing** generators for the compiler results. They are the
consolidation of the old `richc*` tower (see Superseded). **Their canonical home is
`~/freshgen` on fas10 / the session scratchpad — they are NOT yet in `pilot/` and must
be imported here for the artifact.**

| File | Role | Paper |
|---|---|---|
| `alki_seedless.py` | **Canonical seedless real-C generator** (docstring: "flattened richc..richc9"). Produces the seedless coverage (52.4%) and the crash/ICE results. | §4.3.1, §4.3.2, §4.5 (RQ2/RQ4) |
| `skeleton_fill.py` (+ `patch_skeleton.py`) | Structure-seeded mode: real program's shape, all expressions generated. Produces 58.6% coverage. | §4.3.1 |
| `alki_clang.py` | Clang dialect adapter over the same grammar (99% clang compile). | §4.5 (clang arm) |
| `crash_trunk.py`, `verify_trunk.py` | Assertion/checking-enabled trunk crash hunt + triage (IssueMut recipe). | §4.5 |
| `alki_diff.py` + `diff_harness.py` | Differential wrong-code: UB-free programs, polynomial-checksum comparison across gcc-17/12, clang-20/19; UBSan+ASan filter with the `ub_discarded` counter. Produces the 1.5M / 0-divergence result. **One generator, three modes** (`gen_program(..., runtime=, enrich=)`): default = published baked (byte-identical), `runtime` adds an argc seed (defeats constant-folding), `enrich` adds an interprocedural call graph + signed + pointers. Harness reads `ALKI_DIFF_RUNTIME`/`ALKI_DIFF_ENRICH` and now reports matrix completeness (compared / full-matrix), fixing #4. | §4.5 (differential arm) |

## Proposed modes — validated, not yet run as a campaign

The `runtime` and `enrich` flags on `alki_diff.gen_program` (not separate files — the
`alki_diff_rt*.py` forks were consolidated and deleted). Validated locally: UB-free 40/40,
cross-compiler agreement 40/40, runtime-dependent 25/25, retains ~3-4× more `-O3` work, adds
a real call graph (0→~490 helper→helper calls), signed vars, and pointers. Oracle sensitivity
confirmed (20/20 planted divergences flagged). **Not yet run at 1.5M scale on fas10, and these
proxy/exposure gains do NOT yet demonstrate a higher bug-finding rate** — that needs an
equal-time bug-yield campaign (BUG_FINDING_ANALYSIS.md, highest-value experiment #5).

## Superseded — prototypes (REMOVED 2026-12-19; produced NO paper number)

These pre-consolidation prototypes have been **deleted** from `pilot/` (a full
tarball backup was taken at removal time). Listed here only so the lineage is on
record:

- Real-C lineage, folded into `alki_seedless.py`:
  `richc.py`, `richc2.py`–`richc10.py`, `cgen_rich.py`, `cengine.py`, `richgen.py`.
  (`cgen_bu.py` is **retained** — retired as a standalone generator but still imported
  as a library by the active `crash_fresh.py`.)
- Differential lineage, superseded by `alki_diff.py` + `diff_harness.py`:
  `cgen.py` (XOR-checksum prototype), `difftest.py` (no UBSan/ASan filter, no completeness counter).

## Provenance lesson (why this file exists)

`BUG_FINDING_ANALYSIS.md` once critiqued `cgen.py` (helpers never called, XOR-checksum
collisions, uninitialized arrays/OOB) and `difftest.py` (accepts incomplete matrices)
as if they were the campaign code. They were **not**. Verified Dec 2026, before those
prototypes were removed:

- `cgen.py` used a literal `^`-join checksum; `alki_diff.py` uses a position-sensitive
  polynomial hash, initializes all arrays, bounds every loop by the array's real size,
  and calls its helpers (387 defs → 635 call sites over 200 samples).
- `difftest.py` had **no** UBSan/ASan filter and no `ub_discarded` counter; the paper
  records "8 UB-slip discarded by a lazy UBSan+ASan filter", a number **only**
  `diff_harness.py` can produce.

The findings that **do** apply to the live campaign code: (#5) the differential
sublanguage is deliberately narrow (unsigned-only by construction — the UB-free ceiling);
and the manuscript's sanitizer-completeness / "0 false positives" wording — both now
scoped in the paper. The matrix-completeness gap (`diff_harness.py` now reports
`compared(>=2 cfg)` / `full_matrix`) and the compile/run timeout-phase separation are
fixed in the current harness.

## Status of the active real-C generators

`alki_seedless.py`, `skeleton_fill.py` (+`patch_skeleton.py`), `alki_clang.py`,
`crash_trunk.py`, `verify_trunk.py` remain on `~/freshgen` (fas10), not in `pilot/`.
The differential pair `alki_diff.py` + `diff_harness.py` **is** here and current
(`runtime`/`enrich` consolidated as flags; the old `alki_diff_rt*.py` forks deleted).
Importing the real-C generators into `pilot/` for a self-contained artifact is the one
remaining consolidation step.
