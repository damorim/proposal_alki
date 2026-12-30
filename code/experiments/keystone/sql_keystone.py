#!/usr/bin/env python3
"""
Keystone: SQL generation on Alki's shared engine (fast-consumer coverage case).

Engine is UNCHANGED (grammar_bottomup.py). This module supplies only:
  * a context-free SQL grammar (grammar.json form), and
  * one attribute theory (SQLSpec, a LangSpec),
exactly the "engine + one theory = a generator" contract.

Attribute theory
----------------
attr = (free, provided, arity)
  free     : frozenset of column names referenced but not yet bound to a table in scope
  provided : frozenset of column names a FROM scope brings in
  arity    : number of result columns (for set-operation arity matching)

Generic synthesis rule (one rule, all productions):
  provided' = union of children.provided
  free'     = (union of children.free) minus provided'   # a FROM discharges column refs
  arity'    = sum of children.arity                       # selitem counts as 1
This is the SQL analogue of scriptsize-C's (free,decls): a FROM clause is a "declaration"
of its columns, and subtracting it discharges the references, correctly across nested
subquery scopes (residual free = outer-correlated columns, bound by the enclosing FROM).

The only rejecting rule is SYNTHESIZED and bottom-up-necessary: a UNION/INTERSECT/EXCEPT
is rejected (None) unless the two SELECTs have equal arity -- arity is a property of the
composed whole, computed upward, with no top-down target. SQLite enforces it
("SELECTs ... do not have the same number of result columns").

is_valid(attr) = (free is empty) and (arity >= 1)  ==  valid-by-construction (every
column reference resolves). The baseline turns this check off (picks FROM independently
of the referenced columns), isolating the attribute checks exactly as paper RQ2 does.
"""
import json, os, random, sys

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "src")
sys.path.insert(0, SRC)
from grammar_bottomup import LangSpec, saturate, load_grammar  # the fixed engine

# ---------------------------------------------------------------------------
# Fixed schema. Distinct column names => column -> table is unambiguous.
# ---------------------------------------------------------------------------
TABLES = {
    "t1": [("t1a", "INT"), ("t1b", "TEXT"), ("t1c", "REAL")],
    "t2": [("t2a", "INT"), ("t2b", "TEXT"), ("t2c", "REAL")],
    "t3": [("t3a", "INT"), ("t3b", "TEXT")],
}
COL_TABLE = {c: t for t, cols in TABLES.items() for c, _ in cols}
COL_TYPE = {c: ty for t, cols in TABLES.items() for c, ty in cols}
ALL_COLS = list(COL_TABLE)
TABLE_COLS = {t: frozenset(c for c, _ in cols) for t, cols in TABLES.items()}

SCHEMA_SQL = " ".join(
    "CREATE TABLE %s(%s);" % (t, ", ".join("%s %s" % (c, ty) for c, ty in cols))
    for t, cols in TABLES.items()
)

SETOPS = (" UNION ", " UNION ALL ", " INTERSECT ", " EXCEPT ")
EMPTY = frozenset()
SUBQ_NTS = frozenset({"subq_scalar", "subq_in", "subq_exists"})


# ---------------------------------------------------------------------------
# Grammar (context-free; the semantic constraints are the theory's job).
# ---------------------------------------------------------------------------
def build_grammar():
    def lit(s):
        return {"lit": s}

    def nt(s):
        return {"nt": s}

    rules = {
        "start": [[nt("query")]],
        "query": [
            [nt("select")],
            [nt("select"), lit(" UNION "), nt("select")],
            [nt("select"), lit(" UNION ALL "), nt("select")],
            [nt("select"), lit(" INTERSECT "), nt("select")],
            [nt("select"), lit(" EXCEPT "), nt("select")],
        ],
        "select": [
            [lit("SELECT "), nt("sellist"), lit(" FROM "), nt("from"),
             nt("wopt"), nt("gopt"), nt("oopt"), nt("lopt")],
        ],
        "sellist": [
            [nt("selitem")],
            [nt("selitem"), lit(", "), nt("sellist")],
        ],
        "selitem": [
            [nt("expr")],
            [lit("count(*)")],
            [nt("aggexpr")],
        ],
        "aggexpr": [
            [lit("sum("), nt("col"), lit(")")],
            [lit("max("), nt("col"), lit(")")],
            [lit("min("), nt("col"), lit(")")],
            [lit("avg("), nt("col"), lit(")")],
            [lit("count("), nt("col"), lit(")")],
        ],
        "expr": [
            [nt("col")],
            [nt("lit")],
            [lit("("), nt("expr"), lit(" + "), nt("expr"), lit(")")],
            [lit("("), nt("expr"), lit(" - "), nt("expr"), lit(")")],
            [lit("("), nt("expr"), lit(" || "), nt("expr"), lit(")")],
            [lit("abs("), nt("expr"), lit(")")],
            [lit("(CASE WHEN "), nt("pred"), lit(" THEN "), nt("expr"),
             lit(" ELSE "), nt("expr"), lit(" END)")],
            [nt("subq_scalar")],
        ],
        # subquery scopes: their inner FROM is consumed internally; `provided` does NOT
        # leak outward, so an inner FROM cannot discharge an OUTER column reference.
        "subq_scalar": [
            [lit("(SELECT "), nt("aggexpr"), lit(" FROM "), nt("from"), nt("wopt"), lit(")")],
        ],
        "subq_in": [
            [lit("(SELECT "), nt("col"), lit(" FROM "), nt("from"), nt("wopt"), lit(")")],
        ],
        "subq_exists": [
            [lit("(SELECT 1 FROM "), nt("from"), nt("wopt"), lit(")")],
        ],
        "pred": [
            [nt("expr"), nt("cmp"), nt("expr")],
            [lit("("), nt("pred"), lit(" AND "), nt("pred"), lit(")")],
            [lit("("), nt("pred"), lit(" OR "), nt("pred"), lit(")")],
            [lit("("), nt("expr"), lit(" IN "), nt("subq_in"), lit(")")],
            [lit("EXISTS "), nt("subq_exists")],
        ],
        "cmp": [[lit(" = ")], [lit(" > ")], [lit(" < ")], [lit(" >= ")],
                [lit(" <> ")], [lit(" LIKE ")]],
        "col": [[lit(c)] for c in ALL_COLS],
        "lit": [[lit("0")], [lit("1")], [lit("42")], [lit("'x'")],
                [lit("'abc'")], [lit("3.14")], [lit("NULL")]],
        "from": [
            [nt("tbl")],
            [nt("tbl"), lit(", "), nt("tbl")],
            [nt("tbl"), lit(" JOIN "), nt("tbl"), lit(" ON "), nt("joinpred")],
        ],
        "joinpred": [[nt("pred")]],
        "tbl": [[lit(t)] for t in TABLES],
        "collist": [[nt("col")], [nt("col"), lit(", "), nt("collist")]],
        "wopt": [[lit("")], [lit(" WHERE "), nt("pred")]],
        "gopt": [[lit("")], [lit(" GROUP BY "), nt("collist")]],
        "oopt": [[lit("")], [lit(" ORDER BY "), nt("collist")]],
        "lopt": [[lit("")], [lit(" LIMIT 10")]],
    }
    order = ["col", "lit", "cmp", "tbl", "aggexpr", "wopt",
             "subq_scalar", "subq_in", "subq_exists", "expr", "pred", "joinpred",
             "selitem", "sellist", "collist", "gopt", "oopt", "lopt",
             "from", "select", "query", "start"]
    return {"order": order, "rules": rules}


# ---------------------------------------------------------------------------
# Attribute theory
# ---------------------------------------------------------------------------
class SQLSpec(LangSpec):
    name = "sql"

    def seed_attr(self, nt, text):
        if nt == "col":
            return (frozenset([text]), EMPTY, 0)        # a column reference
        if nt == "tbl":
            return (EMPTY, TABLE_COLS[text], 0)         # a table "declares" its columns
        if nt == "selitem" and text == "count(*)":
            return (EMPTY, EMPTY, 1)
        return (EMPTY, EMPTY, 0)                         # literals, cmp, "" opts, ...

    def synth(self, nt, alt, kids):
        if nt == "from":
            # reject duplicate tables in one FROM (they make column refs ambiguous).
            names = [s["nt"] for s in alt if "nt" in s]
            provs = [kids[i][1] for i, nm in enumerate(names) if nm == "tbl"]
            if len(set(provs)) < len(provs):
                return None
        provided = EMPTY.union(*[k[1] for k in kids]) if kids else EMPTY
        free = (EMPTY.union(*[k[0] for k in kids]) if kids else EMPTY) - provided
        if nt in SUBQ_NTS:
            provided = EMPTY          # scope boundary: inner tables not visible outside
        arity = sum(k[2] for k in kids)
        if nt == "selitem":
            arity = 1
        if nt == "query" and _is_setop(alt):
            if kids[0][2] != kids[1][2]:
                return None                             # UNION arity mismatch (synthesized)
            arity = kids[0][2]
        return (free, provided, arity)

    def is_valid(self, attr):
        return len(attr[0]) == 0 and attr[2] >= 1

    # completion policy lives in emit_queries below (built by construction).
    def emit(self, comp, n, **kw):
        return emit_queries(comp, n, resolve=True, **kw)


def _is_setop(alt):
    return any("lit" in s and s["lit"].strip() in
               ("UNION", "UNION ALL", "INTERSECT", "EXCEPT") for s in alt)


# ---------------------------------------------------------------------------
# Completion policies (assemble full queries from the saturated fragment store).
#   resolve=True  : valid-by-construction (FROM chosen to cover referenced columns).
#   resolve=False : baseline -- FROM chosen independently, attribute check OFF.
# This is the only difference between the two arms (isolates the attribute checks).
# ---------------------------------------------------------------------------
def _frag_list(comp, nt):
    return [(s, a) for s, a in comp.get(nt, {}).items()]


def _cover_tables(cols):
    """Minimal-ish set of tables providing every column in `cols`."""
    return sorted({COL_TABLE[c] for c in cols if c in COL_TABLE})


def _from_for(cols, rng, resolve):
    """Build a FROM clause. resolve => guaranteed to provide `cols`."""
    if resolve:
        tabs = _cover_tables(cols)
        if not tabs:
            tabs = [rng.choice(list(TABLES))]
        # optionally turn a 2-table cross join into a JOIN ... ON <valid pred>
        if len(tabs) == 2 and rng.random() < 0.5:
            ca = rng.choice(list(TABLE_COLS[tabs[0]]))
            cb = rng.choice(list(TABLE_COLS[tabs[1]]))
            return "%s JOIN %s ON %s = %s" % (tabs[0], tabs[1], ca, cb), frozenset().union(
                *[TABLE_COLS[t] for t in tabs])
        return ", ".join(tabs), frozenset().union(*[TABLE_COLS[t] for t in tabs])
    # baseline: pick 1-2 tables at random, regardless of referenced columns
    k = rng.randint(1, 2)
    tabs = rng.sample(list(TABLES), k)
    return ", ".join(tabs), frozenset().union(*[TABLE_COLS[t] for t in tabs])


def _core_select(comp, rng, resolve):
    """A SELECT core WITHOUT ORDER BY/LIMIT. Returns (sql, arity, provided)."""
    selitems = _frag_list(comp, "selitem")
    preds = _frag_list(comp, "pred")
    n_items = rng.randint(1, 3)
    items = [rng.choice(selitems) for _ in range(n_items)]
    refs = frozenset().union(*[a[0] for _, a in items]) if items else EMPTY
    arity = n_items
    where = ""
    if preds and rng.random() < 0.7:
        ps, pa = rng.choice(preds)
        refs = refs | pa[0]
        where = " WHERE " + ps
    from_sql, provided = _from_for(refs, rng, resolve)
    grp = ""
    if resolve and provided and rng.random() < 0.4:
        grp = " GROUP BY " + rng.choice(sorted(provided))
    sql = "SELECT %s FROM %s%s%s" % (", ".join(s for s, _ in items), from_sql, where, grp)
    return sql, arity, provided


def emit_queries(comp, n, resolve=True, seed=0, **kw):
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        sql, arity, provided = _core_select(comp, rng, resolve)
        compound = False
        # sometimes compose a set operation with MATCHING arity (valid-by-construction);
        # ORDER BY/LIMIT must then come AFTER the whole compound query.
        if rng.random() < 0.15:
            rhs, ar2, _ = _core_select(comp, rng, resolve)
            if ar2 == arity:
                op = rng.choice(["UNION", "UNION ALL", "INTERSECT", "EXCEPT"])
                sql = "%s %s %s" % (sql, op, rhs)
                compound = True
        if rng.random() < 0.4:
            if compound:
                sql += " ORDER BY 1"               # compound: order by output position
            elif provided:
                pool = sorted(provided) if resolve else ALL_COLS
                sql += " ORDER BY " + rng.choice(pool)
        if rng.random() < 0.3:
            sql += " LIMIT 10"
        out.append(sql + ";")
    return out


# ---------------------------------------------------------------------------
if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    g = build_grammar()
    json.dump(g, open(os.path.join(here, "sql.grammar.json"), "w"), indent=1)
    spec = SQLSpec()
    comp = saturate(g, spec, rounds=8, maxlen=140, per_alt=200, seed=0)
    print("components per nonterminal:")
    for nt in g["order"]:
        print("  %-10s %d" % (nt, len(comp.get(nt, {}))))
    print("\nSCHEMA:", SCHEMA_SQL)
    print("\nvalid-by-construction sample:")
    for q in emit_queries(comp, 8, resolve=True, seed=1):
        print("  ", q)
    print("\nbaseline (attribute check off) sample:")
    for q in emit_queries(comp, 8, resolve=False, seed=1):
        print("  ", q)
