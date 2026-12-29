# RQ2 scriptsize-C validity measurement — soundness & documentation

## What "valid" means for scriptsize-C
scriptsize-C (the Fandango/ISLa benchmark subset) is a subset of C over type `int` only:
declarations `int id;` / `int id = expr;`, `if`/`while`/`do`, arithmetic `+ -`, comparison `<`,
assignment `=`, parentheses, integer literals. Its two semantic constraints are:
- **C1**: every used identifier is declared before use in the same or an enclosing scope;
- **C2**: no identifier is declared twice in the same scope.
A program is a statement block `{ ... }`. Both Alki (bottom-up engine on `scriptsizec.grammar.json`)
and Fandango (on `ssc.fan`) emit exactly this block form (verified: Fandango emits e.g. `{}`).

## The oracle (sound, and identical for every tool)
1. **Wrap** each emitted block IDENTICALLY as `int main(void){ <block> return 0; }`. This wrap is
   **scope-preserving**: the block retains its own (inner) scope, and `main` adds an enclosing scope that
   declares no names, so C1/C2 inside the block are unchanged. Both tools emit blocks, so both are wrapped
   once; neither is double-wrapped.
2. **Accept iff BOTH `gcc-11` and `clang` accept** the wrapped unit under `-fsyntax-only -w`.

### Why this is sound and complete for scriptsize-C validity
- Because scriptsize-C ⊂ C, a conforming C front-end decides its well-formedness exactly. C1 violations
  surface as a hard ERROR ("use of undeclared identifier"); C2 violations as a hard ERROR ("redefinition
  of 'x'"). With only `int` and no function calls, no other error class is reachable, and there is no
  syntactic construct a C front-end would accept that the grammar forbids.
- `-w` suppresses **warnings only, never errors**. This is required: valid scriptsize-C contains
  result-unused comparison statements such as `a<b;`, which a compiler *warns* about; `-Werror` would
  wrongly reject valid programs. Validity is therefore "compiles without ERROR," which `-w` preserves.
- Requiring **two independent conforming front-ends** (gcc-11 AND clang) to agree makes the oracle at
  least as strict as either alone; we also report each compiler's individual acceptance rate and their
  agreement rate, so any divergence is visible (expected ~100% agreement on this int-only subset).

## Statistics & fairness
- Validity% is measured over a **uniform random sample** of each tool's output (reservoir sampling for
  Alki's millions of programs), reported with a **Wilson 95% CI** and the sample size.
- The generation window is **matched wall-clock** T per tool; Alki's one-time store build (saturation) is
  **inside the clock**. Fandango's own harness is given the same T (enforced with a hard `timeout`, because
  `fandango_gen.py` stops by count, not time).
- Metrics are Fandango's own: inputs/sec and validity%. We report at a **long budget (T=300 s)** rather
  than a short one, since a short budget would understate Fandango's evolutionary search.

## Reproduce
`python3 rq2_matched.py 300 3 1500` on fas10 (clang-15, gcc-11). Raw: `rq2_matched.json`.

## Note on the throughput basis (production rate) and a finding
- Both tools are measured at PRODUCTION rate. Alki's sampled programs are kept in memory (reservoir);
  Fandango's harness writes each program to **tmpfs (/dev/shm, RAM)**. At ~49 programs/s Fandango is
  evolutionary-search-bound (~20 ms/program), so the tmpfs write (microseconds for a tiny file) is
  negligible and does not materially affect its rate.
- FINDING from the two-compiler oracle: on Fandango's scriptsize-C output, gcc-11 and clang agree on only
  ~92% of programs (gcc accepts more than clang). So a clang-only oracle OVER-counts validity; requiring
  both compilers is the stricter, sounder choice. We report all three (both / clang / gcc) so the effect
  is visible. (Alki is 100% under each compiler, agreement 100%, consistent with valid-by-construction.)
