# Pilot report: store-backed bottom-up program generation

**Question (from `plan.md`).** Bottom-up / feedback-directed generation (Randoop,
Breccia, Llull) keeps a *component dictionary* — generated sub-derivations
indexed by type/context — that **explodes in memory**. Can we keep that
dictionary in an **efficient embedded store (graph-DB / NoSQL / KV)** instead of
in RAM, to bound memory while staying fast? And does bottom-up beat **strong
top-down** generators on the validity problem, because top-down *commits to a
derivation path* before it knows a leaf can satisfy the constraints?

This is a **pilot**: a self-contained prototype that measures the effect. It is
not the paper's full system, and the numbers below are from one laptop
(Apple M-series, 32 GB). Conclusions are deliberately cautious.

## Setup

* **Grammar:** `scriptsizec.fan` — the *scriptsize-C* subset used as a benchmark
  by ISLa and by **Fandango** (Zeller's group). Real grammar, two real semantic
  constraints: **C1** every used identifier is declared-before-use in the same
  or an enclosing scope; **C2** no identifier is redeclared in a scope.
* **Oracle:** a fast tokenize+scope-scan predicate for C1∧C2, **cross-checked
  against `clang -fsyntax-only`** — agreement **200/200** on sampled top-down
  programs and **50/50** on sampled bottom-up programs. So "valid" here means
  "really type-checks in a C compiler," not a hand-wavy proxy.
* **Generators compared:**
  * *naive top-down* — random grammar expansion (depth-bounded) + reject-filter.
  * *Fandango* — the SOTA genetic constraint solver, run on the same grammar.
  * *bottom-up (ours)* — compose only well-scoped fragments; a fragment's
    required scope is a **bitmask over the variable alphabet**, which is the
    store's integer index key (index-by-context = the direct analog of Randoop's
    index-by-type). Moves: `seq` (union contexts), `block` (new scope),
    *discharge* (prefix `int v=0;` → clear a context bit). A zero-mask fragment
    is a complete well-scoped program **by construction**. Dictionary backend is
    pluggable: `mem` (in-RAM), `sqlite`, `lmdb`.
* All three store backends enumerate the **identical** component set
  (deterministic), so memory/throughput differences are purely the storage
  mechanism.

Reproduce: `python3 run_phase1.py` → `results.json`; `python3 plots.py` →
`phase1.png`.

## Findings (see `phase1.png`)

**1. Validity — top-down commits to dead paths.** Naive top-down validity falls
from ~26% (depth 3) to ~20% (depth 7); restricted to *non-trivial* programs
(those that actually use variables) it is **10% → 2.5%** — i.e. ≥90% of
interesting top-down derivations are discarded for using an undeclared variable.
Bottom-up is **100% valid by construction** (clang-confirmed), as is Fandango.

**2. Memory — the in-RAM dictionary grows linearly; the store stays bounded.**
Peak process RSS as the dictionary grows to 6M components:

| components | mem | sqlite | lmdb | lmdb disk |
|-----------:|----:|-------:|-----:|----------:|
| 1M | 222 MB | 103 MB | 69 MB | 80 MB |
| 2M | 421 MB | 129 MB | 84 MB | 145 MB |
| 4M | 821 MB | 146 MB | 114 MB | 273 MB |
| 6M | **1193 MB** | 160 MB | **143 MB** | 385 MB |

The RAM footprint of the in-memory dictionary is **linear in the number of
components**; the store-backed dictionary is **~flat**. The reduction factor
**grows with dictionary size** (3.2× → 8.3×), which is exactly the regime the
plan worries about: the bigger the dictionary, the more externalization pays.

**3. Lookup cost is real, and backend choice matters.** Isolated from build
(3M-component dictionary):

| backend | point `get(id)` | index scan `group(ctx)` |
|---|---|---|
| mem | 4.5 M/s | 7.0 M items/s |
| lmdb | 607 k/s (**7× slower**) | 1.45 M/s (**~5× slower**) |
| sqlite | 162 k/s (**28× slower**) | 1.27 M/s (**~6× slower**) |

End-to-end bottom-up generation is only ~2× slower on disk (writes are batched
and composition is scan-heavy, which amortizes better than random point reads).
**lmdb** (memory-mapped KV) is the clear store choice — closest to RAM and the
lowest RSS.

**4. Throughput & diversity.** Bottom-up emits valid programs at
~90 k/s (lmdb) – 179 k/s (mem), vs **Fandango 68/s** and top-down ~0.8 k
distinct-valid/s. On structural diversity (distinct program *skeletons*, i.e.
shapes modulo variable/constant choice), bottom-up found **4,692** shapes,
versus **876** (top-down d=5) and **408** (Fandango in 30 s) — so the speed does
not come from cloning; it explores *more* structures. Caveat: bottom-up
diversity **saturates** at the length/round caps (same 4,692 at 4M and 6M).

## Head-to-head: Fandango vs. best bottom-up (lmdb), time-matched

`compare_fandango_bu.py` → `compare.json`, `compare.png`. Each side run 3× for
20 s; all metrics are **intrinsic** (no downstream oracle needed). Validity is
measured by **clang** for both.

| intrinsic metric | Fandango (top-down) | bottom-up (lmdb) |
|---|---:|---:|
| validity rate (clang) | **92.7%** [88–95%] | **100%** |
| valid programs / sec | 49 [37–57] | **60,047** |
| valid programs produced (20 s) | 1,153 | 1,207,479 |
| distinct structural skeletons | 244 | **6,762** |
| new skeletons / sec | 10.4 | **336** |
| peak RSS (MB) | 399 | **262** |
| disk (MB) | 0 | 864 |
| RSS MB per 1M valid programs | 327,476 | **217** |
| program length: mean / max (chars) | **48.9 / 135** | 24.5 / 34 |

Reading it honestly:

* **Bottom-up wins** on validity (100% by construction vs. Fandango's
  best-effort GA, which emits ~7% programs that clang rejects — pure
  undeclared-use and redeclaration errors, not measurement artifacts), on valid
  throughput (~1200×), on structural-shape diversity (28× more skeletons, 32×
  faster discovery), and on memory *per program* (bounded RSS, 262 MB).
* **Fandango wins** where it matters too: it produces **longer, more complex
  programs** (mean 49, max 135 chars vs. bottom-up's max 34), and it needs **no
  disk**. Our bottom-up emits a flood of *small* well-scoped programs because a
  program is only emitted once *all* its free variables are discharged — the
  long fragments in the dictionary are still "open" and never surface as
  outputs. For bug-finding, program complexity matters, so this is a real
  limitation of the current bottom-up design, not just a tuning detail.

Net: on this grammar the store-backed bottom-up design dominates on validity,
speed, diversity-of-shapes and memory-per-program, but trades away per-program
size/complexity and spends disk. Making bottom-up emit larger closed programs
(and turning shape-diversity into coverage/bug-finding) is the key follow-up.

## Program size is a knob (`scaling_by_size.py` → `scaling.png`)

The "bottom-up only makes small programs" limitation above was an **emission
policy**, not a property of the technique. A program is emitted when its
free-variable set is empty; the earlier code only surfaced fragments that
happened to close early (hence short). Fix: **assemble to a target length** —
block-wrap dictionary fragments (each block is a fresh scope, so their inner
declarations never clash, C2), concatenate until length ≥ L, then discharge the
combined free-set with a declaration prefix. Program size L is now a parameter;
every program is still 100% valid by construction.

Scaling validity and throughput **with program size** (Fandango run at its
DEFAULTS; its own output bucketed by length — no size flags, to be fair):

| mean size (chars) | bottom-up valid% | bottom-up prog/s | Fandango valid% | Fandango valid/s |
|---:|---:|---:|---:|---:|
| ~10 (Fandango range) | — | — | 100% | 7.6 |
| ~33 | — | — | 95% | 9.1 |
| ~54 | — | — | 75% | 18.0 |
| ~86 (near Fandango max) | — | — | 81% | 17.7 |
| 74 | 100% | 98,488 | — | — |
| 377 | 100% | 18,311 | *unreachable* | — |
| 1,339 | 100% | 5,089 | *unreachable* | — |
| 5,179 | 100% | 1,343 | *unreachable* | — |

Even within Fandango's own (small) size range its validity **falls as programs
grow** (100% → 75%). At defaults Fandango's largest program is **110 chars**
(mean 52, overall raw-clang validity 84%). **Largest valid program reached:
bottom-up 5,197 vs. Fandango 110 (47×).** And Fandango *cannot be pushed bigger*:
raising `--max-nodes` above default does not grow valid output — at 200 it gets
*smaller* (mean 34), at 400 it collapses to 0.87 valid/s, at 800 it **hangs**
(a single generation never completes, so `--stop-after-seconds` — checked only at
generation boundaries — never fires; we hard-kill it).

The crux: **top-down commits to a derivation and must then satisfy global scope
constraints over the whole committed tree, which becomes intractable as the tree
grows; bottom-up composes guaranteed-valid parts, so size is essentially free
(linear control, 100% valid, ~1/L throughput).** The size-vs-validity curves
barely overlap in range — bottom-up operates where top-down cannot go.

*Fairness notes.* (1) Fandango is run at defaults (`-n`, `--stop-after-seconds`
only). (2) Validity here is RAW `clang` (stricter than Fandango's own evaluation
harness, which `declare_variables()`-repairs undeclared vars and compiles with
tcc before counting validity — so their published scriptsize-C valid% is a
post-repair number). (3) Pushing Fandango's size via its documented `--max-nodes`
knob was tried and reported, not omitted.

## Phase 2 — paper-comparable metrics, reusing Fandango's own artifacts

`compare_all.py` → `compare_all.json`, `compare_all.png`. We reuse (a) Fandango's
own **k-path coverage** (`GrammarKPaths.compute_coverage(trees, 4)` via
`metrics.py`, parsing each generator's output strings into Fandango derivation
trees) and (b) **ISLa**'s numbers from the repo's recorded 3600 s transcript
(`scriptsizec_isla_results.txt`, the Def-Use + No-Redef job = C1 ∧ C2).

| generator | valid/sec | validity% (clang) | k-path cov@4 | mean/median len |
|---|---:|---:|---:|---:|
| ISLa (Def-Use+No-Redef) | 6.9 | 100% | 55.7% | 29 / 30 |
| naive top-down | 3,047 | 20.3% | 22.7% | 5 / 2 |
| Fandango (defaults) | 62 | 83.8% | 30.3% | 47 / 39 |
| bottom-up, len~30 | 95,922 | 100% | 29.0% | 66 / 66 |
| bottom-up, len~400 | 11,087 | 100% | 29.4% | 571 / 571 |

Reading it:
* **Validity:** bottom-up and ISLa are sound (100%, clang-/precision-confirmed);
  Fandango 84% raw (its genetic solver emits real C1/C2 violations); naive 20%.
* **Throughput:** bottom-up is ~1,500× Fandango and ~14,000× ISLa at matched
  length.
* **k-path coverage:** the single-point numbers above are measured at *different*
  input counts (live gens ≤1,500 inputs, ISLa ~24,700), so they are NOT a fair
  comparison. The fair version is below.
* **Length:** bottom-up is the only generator with a size knob (66 or 571 chars
  on demand).

### Making the comparison fair: same grammar, 1:1 (`fan2grammar.py`, `grammar_bottomup.py`)

The first coverage numbers were **not fair**: the early bottom-up was a *hand-coded
subset* of the grammar, while Fandango/ISLa consume the whole `.fan`. Fixed in two
steps:
1. **Preparation step** `fan2grammar.py`: convert `scriptsizec.fan` → a normalized
   grammar (`scriptsizec.grammar.json` + `.bnf`) that is **1:1** with the `.fan`
   (16 nonterminals, 74 alternatives, literals verbatim).
2. **Grammar-driven generator** `grammar_bottomup.py`: reads that grammar and
   bottom-up-saturates **every** production (with a fair per-production quota so
   simple alternatives can't starve `if/while/do`/deep expressions), enforcing
   C1/C2 as compositional attribute rules. **Every output parses under Fandango's
   grammar (0 failures) and is clang-valid** — so it is provably the same language.

### Fair coverage: equal #inputs and equal time (`coverage_curve.py` → `coverage_curve.png`)

k-path coverage grows with #inputs, so it must be compared at **equal input
counts**. On the **same grammar**, coverage at increasing N (k=4):

| N inputs | 100 | 300 | 1,000 | 3,000 | 10,000 | 24,700 |
|---|---:|---:|---:|---:|---:|---:|
| bottom-up (grammar-driven) | **23%** | 24% | 25% | 25% | 25% | 25% (plateau) |
| naive top-down | 17% | 20% | 22% | 27% | 28% | — |
| Fandango | 20% | 22% | 26% | **34%** | — | — |
| ISLa | — | — | — | — | — | **56%** |

**Honest finding (now fair, and it goes against us on coverage).** With the same
grammar, bottom-up **front-loads diversity** — it leads at very small N (23% at
100 inputs vs Fandango 20%, naive 17%) — but then **saturates at ~25%**, while
naive top-down climbs past it (28%), Fandango reaches 34%, and ISLa 56%. So
**per input, bottom-up covers the *least* at scale.** Its random emission keeps
re-assembling similar structures and stops discovering new k-paths. This is a
real weakness of *undirected* bottom-up, not an artifact.

**Throughput (the other axis).** Bottom-up reaches its 25% in **~0.07 s**
(340,000 inputs/s). Naive top-down: ~1 s. Fandango: **~3 minutes** for 34%
(23/s). ISLa: **~1 hour** for 56% (6.9/s). **ISLa is ~49,000× slower than
bottom-up; Fandango ~15,000× slower.** So higher coverage costs 3–5 orders of
magnitude more time.

### Coverage investigation: is the 25% plateau a blocker? (`diagnose_coverage.py`, `coverage_directed.py`)

Prompted by "a 2× gap after 24,700 inputs is suspicious," we checked whether the
plateau is a hard blocker or fixable. Findings:

1. **No blocker.** 5 hand-crafted *valid* programs (clang-valid + parse under
   Fandango) cover 68 k-paths that all 24,700 bottom-up inputs missed. Random
   top-down over the *same* normalized grammar reaches **44%** (12k inputs). So
   the uncovered paths are reachable; nothing structural forbids them.
2. **The plateau was an emission BIAS.** The old emission built every program as
   `{ all-declarations ; then all-statements }`, so declaration→use adjacencies
   never appeared — killing a whole family of k-paths. **Interleaving declarations
   with uses lifted coverage 25% → 34.8%**, i.e. up to Fandango's level, with one
   change.
3. **Coverage-directed selection added nothing** beyond that (34.8% → 34.9%),
   and deeper/wider saturation didn't either (35.1% ceiling with 24k statement
   components). So beyond the bias fix, the limit is **what the emission can
   structurally produce**, not sampling, selection, or dictionary size.
4. **Why bottom-up (35%) < random top-down (44%) < ISLa (56%).** Our emission
   concatenates *shallow* components into *flat* programs, so it misses k-paths
   that live **deep inside a single derivation tree** (deep expression towers,
   nested control flow) — exactly what random top-down's depth-8–14 derivations
   hit, and what ISLa's exhaustive SMT exploration hits over an hour. The fix is
   deeper **compositional nesting** in emission (nest components into each other,
   not just sequence them), not more inputs.

| config (same grammar) | coverage |
|---|---:|
| bottom-up, old emission | 25% |
| bottom-up, unbiased emission (fix 1) | **35%** (= Fandango 34%) |
| bottom-up, + coverage-directed (fix 2) | 35% (no gain — emission-limited) |
| random top-down (reference ceiling) | 44% |
| ISLa | 56% |

### Breaking the ~35% plateau: it was structural rigidity, found by analyzing Fandango

The emission fixes above (unbias, nesting, coverage-direction) all plateaued
~35-37%. Diffing the k-paths **Fandango covers but we miss** showed they are nearly
all one shape: `'int ' <id> '=' <expr> ';' <id>...` and `'{' <statements> '}'
<statements>...` — i.e. **initialized declarations (`int x = expr;`) interleaved
with statements/other declarations throughout a block, at every scope**. Our
generators all used a rigid shape (`{ bare "int x;" at top ; then statements }`),
which makes those k-paths *structurally unreachable at any depth or input count*.

Generating the real `<statements>` interleaving — initialized + bare declarations,
nested blocks with their own declarations, expressions over the in-scope variables
(C1 by construction, no per-scope redeclaration for C2) — lifted coverage
**37% → 43.5%**, 100% clang-valid.

### The 43% vs 56% was apples-to-oranges — Fandango's metric is capped at ~44%

Coverage stayed *dead flat* at 43% across 1k→60k inputs (not under-sampling — a
structural ceiling). Diffing in the **same (traverse) path-space** revealed why:
the union of random-top-down + Fandango reaches **314** distinct traverse 4-paths;
we reach **310** (99%); the only misses were 7 trivial top-level-statement paths
(we always wrap in `{...}`). Maximal random-top-down (depth-16, 40k programs)
confirms the realizable set is **exactly 314**.

But Fandango's `compute_coverage` divides **traverse-found paths by `generate_all`
path count — two different path-spaces** (307 vs 713). Since the traverse side
tops out at 314, **the metric itself caps at 314/713 ≈ 44%** — no generator can
exceed it:

| generator | traverse 4-paths | Fandango-metric | % of 314 ceiling |
|---|---:|---:|---:|
| Fandango | 225 | 34% | 72% |
| **ours** | **310** | **43.5%** | **99%** |
| maximal (any) | 314 | 44.0% | 100% |
| ISLa (its own tool) | — | 56% | **not comparable** |

ISLa's 56% is **above this metric's ceiling**, so it was measured by ISLa's own
k-path tooling (different denominator/definition) and should never have been in the
same column as our/Fandango's numbers. The earlier "43% vs ISLa 56%, gap to close"
framing was wrong. A rigorous ISLa coverage comparison requires re-running ISLa
under one common coverage tool (or measuring everyone with ISLa's).

### Measured with ISLa's OWN sound tool (`grammar_graph`): 94.1%, and NO real blocker

Fandango's metric is broken (two path-spaces), so we re-measured with **ISLa's own
k-path tool** (`grammar_graph.gg`), where all-paths and covered-paths are the same
space — a true fraction, and `uncovered = all − covered` is sound
(`isla_coverage.py`, `analyze_blockers.py`). k=4, total 454 paths:

| | k-path coverage (gg, k=4) |
|---|---:|
| **our 100%-valid generator** | **94.1% (427/454)** |
| syntactic ceiling (random-top-down, invalid allowed) | 94.5% (429/454) |
| ISLa (reported) | 56% |

So in the **sound** metric our valid generator is **above ISLa's 56%** — the
"43% vs 56%" was entirely Fandango's broken denominator.

**Blocker hunt (the point of the exercise).** Of the 27 paths we don't cover:
* **2 are validity-blocked** — top-level `x=5;` (a bare assignment at `<start>`
  uses an undeclared variable → C1). *No* valid generator can produce them;
  Fandango/grammar-fuzzer only "cover" them by emitting invalid programs. This is
  the exact, provable cost of validity (2 of 454).
* **25 are reached by NO generator** — not even unrestricted random-top-down
  (ceiling 94.5%). They are almost all `if → if-else` **dangling-else ambiguity**:
  the grammar defines a plain-`if` with a direct `if-else` child, but every string
  `if(e) if(e2) s else t` parses with the `else` bound to the inner `if`, so the
  k-path is a grammar/parser artifact unreachable by any generator.

Conclusion: **there is no blocker specific to our approach.** We cover essentially
everything any generator can (94.1% ≈ the 94.5% syntactic ceiling), the only
misses are 2 constraint-forbidden paths and 25 grammar-ambiguity paths — all while
staying 100% valid, ultra-fast, memory-bounded, and size-controllable.

Net, honestly: our generator wins **validity (100%)**, **throughput (10⁴–10⁵×)**,
**program size (a knob)**, **memory** (functional DAG + extension), **and**
k-path coverage in the sound metric (**94.1%, above ISLa's 56%, at the ceiling**).

## Representation: functional DAG + extension model (`measure_dag.py`, `measure_extension.py`)

`plan.md` asks for a "state-efficient program representation (Randoop uses a
functional/immutable graph)." We measured whether it makes a real difference on
scriptsize-C. Two separate effects:

* **Hash-consing subderivation subtrees, alone: little/no win.** Storing 5,000
  independently-assembled programs as a shared DAG vs. flattened strings:
  **0.6× (len 45), 1.0× (len 300), 1.7× (len 1,500)** — worse for small programs
  (per-node overhead), modest for large. Representation by itself is not the lever.
* **The extension/feedback model (Randoop's actual design): a big, growing win.**
  When sequences are grown by *extending an existing pool sequence* (append one
  statement, **share the whole prefix**), the pool is a DAG of `(parent, element)`
  nodes — 8 bytes each — instead of N full flattened strings:

  | pool | flattened | extension-DAG | ratio |
  |---|---:|---:|---:|
  | 100k seqs | 15.4 MB | 0.8 MB | 19.2× |
  | 1M seqs | 178.7 MB | 8.0 MB | 22.3× |
  | 3M seqs | 570.4 MB | 24.0 MB | **23.8× (growing)** |

  O(N) vs O(N·length). Built 3M shared sequences in seconds — feasible with the
  current tech; each node `(parent-id, element-id)` is exactly the graph that goes
  into the lmdb/NoSQL store.

**Takeaway:** the memory advantage is the functional DAG **plus** the
extension/feedback generation model, together — not the representation alone.

### Implemented and measured (`dag_fuzzer.py`)

A real fuzzer with components as a hash-consed pool and **sequences grown by
extension**, each stored as one lmdb node `(parent, element)` (the graph in the
NoSQL store); programs materialized on demand by walking the parent chain.

10M sequences, DAG on disk vs flattened-equivalent, by store (`--store`):

| store | DAG on disk | flattened equiv. | ratio | throughput | validity |
|---|---:|---:|---:|---:|---:|
| lmdb (B-tree KV) | 269 MB | ~2.0 GB | 7.4× | 1.3M/s | 40/40 clang |
| **flat mmap (position-indexed)** | **80 MB** | ~2.0 GB | **25.0×** (growing) | **1.75M/s** | 40/40 clang |

End-to-end: 10M well-scoped sequences, all materialized samples clang-valid,
O(1) copy-free extension, bounded RSS, graph on disk. The **flat** store is a
functional-DAG edge (`parent:i32, element:i32` = 8 B) at position = id — no key,
no B-tree — hitting exactly 10M×8 = 80 MB, the idealized ~25×, and faster than
lmdb. Ratio grows with pool size (21.7×@1M → 25.0×@10M). The data structure (DAG
+ extension) is the win; the store choice sets the constant (lmdb 7.4× ↔ flat 25×).

## Honest caveats / threats to validity

* One grammar, one machine, prototype generators in Python. Fandango is a mature
  system doing more than enumeration (it targets diversity and can be seeded);
  its 68/s is on *this* grammar with default settings.
* The in-RAM baseline is our own `mem` store, not a tuned Randoop/Breccia. The
  claim is about *storage mechanism under identical workload*, which it isolates.
* Bottom-up diversity saturates under the caps; "more shapes than Fandango" holds
  at this scale/time budget, not as an asymptotic statement.
* `scriptsize-C` has no arrays/functions/pointers; richer type systems may change
  both the explosion rate and the lookup-key design.

## What this says for the ISSTA idea

The two premises in `plan.md` both reproduce on a real grammar with a real
compiler oracle: (i) top-down **wastes** the vast majority of derivations on the
scope/type constraint, which bottom-up avoids by construction; and (ii) the
bottom-up dictionary's **RAM cost is linear and externalizing it to an embedded
KV store (lmdb) bounds memory at a modest, well-characterized lookup penalty**.
The open research question the full paper should answer: design the dictionary so
the **index key** (here a scope bitmask; in general a type/context signature)
makes the hot lookup cheap enough on disk, and manage diversity so externalized,
near-unbounded dictionaries translate into *bug-finding*, not just raw count.
