# Keystone experiment: fast-consumer coverage (SQLite / SQL)

Goal (from user, 2026-12-29): the paper's bottom-up-superiority claim is thin and the
C speed advantage does not convert because **compilation is the bottleneck**. The keystone
must demonstrate the *positive* corner of the decision rule: a domain with a **cheap, strict
consumer** where (a) semantic validity is required to reach deep code and (b) Alki's
valid-by-construction throughput therefore converts to more coverage per unit time than a
syntax-only baseline. Uses an EXISTING grammar + Alki's attribute protocol (engine unchanged).

Target: **SQLite** (sqlite3 3.50.4 amalgamation, clang --coverage gcov build). SQL is the
same coverage experiment as the C/compiler one but with a consumer ~1e6x faster than gcc.
Second, lighter target (user named it): **protobuf / protoc 34.1** (validity+throughput).

## Status / provenance
- [DONE] sqlite amalgamation 3.50.4 downloaded, built instrumented:
  `keystone/sqlite-amalgamation-3500400/sqlite3_cov` (separate compile so gcov name = sqlite3.gcno).
- [DONE] PREMISE VERIFIED (real gcov numbers, schema = t1/t2/t3):
    valid complex query      -> 10,902 covered lines of sqlite3.c
    invalid (unknown column) ->  9,117
    syntax error             ->  9,047
  => validity buys ~1.8k lines of planner/optimizer depth; consumer is microsecond-fast.
- [DONE] SQL grammar.json + SQLSpec on the real engine (grammar_bottomup.py, UNCHANGED).
  Saturates: expr=1215, pred=1000 fragments; generation ~34k queries/s.
- [DONE] Theory debugged to TRUE valid-by-construction:
    * reject duplicate tables in one FROM (ambiguous columns);
    * subquery scopes (subq_scalar/subq_in/subq_exists) are their own nonterminals whose
      inner FROM is consumed internally and whose `provided` does NOT leak outward, so an
      inner FROM cannot wrongly discharge an OUTER column ref. => Alki 100% accepted.
- [DONE smoke, N=300] acceptance: Alki 100.0% vs Baseline 16.3% (same grammar/fragments,
  only difference = FROM chosen to cover refs or not). coverage +830..+1626 lines (seed-dependent;
  running N=5000 x5 seeds + wall-clock budget for stable numbers in run_sql_full.py).
- [DONE] run_sql_full.py 5000 -> sql_full_result.json. FINAL NUMBERS (all real):
    generation            ~33,000 queries/s (1 thread)
    validity (N=2000 x5)  Alki 100.0%   baseline 13.8%   (same grammar/fragments; only diff
                          = FROM chosen to cover referenced columns -> isolates attr checks)
    per-query depth       valid deep query 11,918 lines of sqlite3.c vs invalid 9,648 (+2,270);
                          invalid queries die in the name resolver, never reach planner/codegen.
    coverage above floor  (floor = schema+rows only = 9,385 lines; plateau ~5,676 above floor)
       N=25  Alki 4253 / Base 2550  (1.67x)
       N=100 Alki 5178 / Base 3151  (1.64x)
       N=200 Alki 5424 / Base 3699  (1.47x)
       N=3200Alki 5661 / Base 5347  (1.06x)   <- SATURATES (grammar's reachable surface bounded)
    queries to 95% of plateau: Alki 200 ; baseline still short at 3200 (>16x fewer queries).
    theory size: 243 non-comment lines (schema+grammar+SQLSpec+completion policy) ~ RealC theory.
  HONEST READING: when the consumer is cheap (sqlite ~us/query vs gcc ~s/program), Alki's
  generation throughput converts; valid-by-construction buys large VALIDITY and query-EFFICIENCY
  gains (not a higher ceiling -- coverage saturates for both at scale). This is the positive
  corner of the decision rule; the C/compiler case is the negative corner (consumer-bound).
  CAVEAT (state in paper): SQL column scope is INHERITED, so a top-down schema-tracking
  generator could also be valid; this supports "valid-by-construction pays off + engine
  generalizes", NOT "bottom-up strictly necessary" (same honest scope as the value-range ablation).

## TODO next
- [ ] integrate into paper: reframe thesis to the decision rule (demote bottom-up supremacy),
      add fast-consumer keystone subsection + macros, update abstract/intro/conclusion/RQ3 box.
- [ ] (optional 2nd point) protobuf/protoc validity-by-construction (user named it).
- [ ] re-score.

## KEY NARRATIVE FOR THE PAPER (decision rule, positive corner)
- gcc: consumer = SECONDS/program => Alki's gen speed does NOT convert (saturates below MetaMut).
- sqlite: consumer = MICROSECONDS/query (300 queries in ~10ms) => Alki's 34k q/s gen speed
  DOES convert. Valid-by-construction (columns resolve) is REQUIRED to reach planner/optimizer/
  codegen (invalid query dies in the resolver: ~9.0k lines vs ~10.9k for a valid one, measured).
  => at a fixed wall-clock budget Alki reaches more coverage; at fixed count Alki > baseline.
- Plus a genuinely SYNTHESIZED (bottom-up-necessary) constraint: UNION/INTERSECT/EXCEPT arity
  matching (property of the composed whole, enforced by sqlite).

## Design
- Engine UNCHANGED. New LangSpec: attr = (free:frozenset cols, provided:frozenset cols, arity:int).
  Generic synth: provided=U child.provided; free=(U child.free) - provided; arity=sum (selitem=1);
  UNION/INTERSECT/EXCEPT production returns None unless the two SELECT arities match
  (a genuinely SYNTHESIZED, bottom-up-necessary constraint; sqlite enforces arity).
  is_valid = (free empty) and arity>=1  -> all column refs resolve = valid-by-construction.
- Baseline = SAME grammar/fragments, attribute check OFF (FROM chosen independent of columns)
  -> isolates the attribute checks exactly like paper RQ2.
- Fixed schema (distinct column names so col->table is unambiguous):
    t1(t1a INT,t1b TEXT,t1c REAL) t2(t2a INT,t2b TEXT,t2c REAL) t3(t3a INT,t3b TEXT)

## Metrics to collect (real runs only; NEVER fabricate)
1. validity rate: Alki vs baseline (fraction accepted by sqlite3).
2. cumulative sqlite3.c coverage vs #queries (fixed count).
3. cumulative coverage vs wall-clock (the consumer-cost point: cheap consumer => throughput converts).
4. generation throughput (queries/s).

## Files
- sql_keystone.py  : schema, grammar builder, SQLSpec, valid-by-construction + baseline emit.
- run_sql_cov.py   : coverage driver over sqlite3_cov (gcov), count- and time-based.
- (sqlite build dir is gitignored; do not commit the 3MB source or .gcno/.gcda)

## Measured consumer cost (replaces the earlier asserted 10^6x -- that was wrong)
- sqlite: ~7.9 us/query (prepare+run), measured over 20,000 valid queries (one process, schema
  startup subtracted).
- C compiler: ~20 ms for a representative ~130-225 line program at -O3 (clang on this host; no real
  gcc available locally). gcc -O3 + coverage instrumentation + larger programs would be slower.
- => measured ratio ~2,500x (clang); honest claim in paper = "three to four orders of magnitude
  cheaper per input" (10^3-10^4), NOT 10^6. Basis stated in RQ4 intro (~8 us/query vs tens of ms).

## 2x2 COMPLETED: rich-C checks on/off, COVERAGE on instrumented gcc (fas09)
Driver keystone_c_ab.py on fas09 (~/gccbuild_cov instrumented gcc; rich-C generator
~/mbwork/fcgen/alki_seedless.gen_program_plus8, vbc toggles the checks). N=2000, -O2 -fopenmp,
non-tool lines, denom 259,471. Result (richc_coverage_ab_result.txt):
  checks ON  (valid): 99.6% valid; coverage 113,159 (N=100) -> 122,527 (N=2000)
  checks OFF (invalid): 0% valid; coverage 18,718 (N=100) -> 18,774 (N=2000)  [FLAT]
=> validity-by-construction converts to coverage even for an EXPENSIVE consumer (6.5x gap,
   checks-off flat because invalid programs die in the parser and cannot be amortized by volume).

## CORRECTED decision rule (this result inverts my earlier framing)
- Validity-by-construction converts to coverage WHEREVER the constraints BIND (gap exists):
  shown for SQL (cheap, RQ4) and rich C (expensive, RQ3 extended); the no-gap C grammar ties (RQ2).
- Magnitude FLIPS with consumer cost: cheap consumer (SQLite) -> baseline recovers by volume ->
  win is EFFICIENCY (16x fewer queries); expensive consumer (gcc) -> cannot amortize invalid ->
  win is a large COVERAGE GAP (122,527 vs 18,774). So validity matters MOST when inputs are expensive
  -- the OPPOSITE of my first (wrong) "pays off when consumer is cheap".
- Throughput is the SEPARATE axis: converts only when the consumer is cheap enough to be
  generation-bound (SQLite yes; C compiler no -> reach capped by grammar).
Paper updated: abstract, intro, RQ3 (coverage ablation), RQ4 box, Discussion 5.2, conclusion.
fas09 temp programs (42MB) cleaned; kept driver + .out.
