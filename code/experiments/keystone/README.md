# Keystone: fast-consumer coverage case (SQL / SQLite)

Reproduces the paper's RQ4. One new attribute theory (`SQLSpec`) plus a SQL grammar on the
**unchanged** bottom-up engine (`../../src/grammar_bottomup.py`), measured against a
gcov-instrumented SQLite. See `KEYSTONE_LOG.md` for the full design and recorded numbers.

## Files
- `sql_keystone.py` — schema, SQL grammar builder, `SQLSpec` attribute theory, and the
  valid-by-construction + syntax-only-baseline completion policies.
- `run_sql_full.py` — validity, per-query depth, coverage-efficiency curve, queries-to-plateau.
- `run_sql_cov.py` — simpler single-seed count/coverage driver.
- `sql.grammar.json` — the generated grammar (context-free form).
- `sql_full_result.json` — recorded results.

## Build the instrumented consumer (gitignored; ~5 MB source, built binary)
```
curl -L -o sqlite-amalgamation.zip https://www.sqlite.org/2025/sqlite-amalgamation-3500400.zip
unzip -o sqlite-amalgamation.zip
cd sqlite-amalgamation-3500400
clang --coverage -O0 -g -DSQLITE_ENABLE_JSON1 -c sqlite3.c -o sqlite3.o   # => sqlite3.gcno
clang --coverage -O0 -g -c shell.c -o shell.o
clang --coverage -o sqlite3_cov sqlite3.o shell.o -lpthread
```
(Separate compilation so the gcov data is named `sqlite3.gcno`/`sqlite3.gcda`.)
Needs a gcov-compatible `llvm-cov` (Homebrew LLVM) and a system `sqlite3` for the validity oracle.

## Run
```
python3 run_sql_full.py 5000
```
Prints validity (Alki vs baseline), per-query depth, the coverage-vs-count efficiency curve
(above the schema-only floor), and queries-to-95%-of-plateau; writes `sql_full_result.json`.

## What it shows
- Alki is 100% valid-by-construction vs ~13.8% for the same grammar with the attribute check off.
- A valid query reaches the planner/optimizer/codegen; an unresolved-column query dies in name
  resolution (~2,270 fewer lines of `sqlite3.c`).
- Because the consumer is ~microseconds/query (vs a C compiler's seconds/program), generation
  throughput converts: Alki reaches 95% of the attainable coverage plateau in ~200 queries,
  >16x fewer than the baseline. Coverage saturates for both at scale (the advantage is validity
  and query-efficiency, not a higher ceiling).
