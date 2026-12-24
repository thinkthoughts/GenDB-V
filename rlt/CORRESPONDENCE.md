# Semantic correspondence (A2)

Baseline `ef60392f24a3cca2edad7b03b6617152b66b0dfe`. Source paths are relative to `src/gendb/sqlspec/`. Expected answers were derived from the SQL text and registered in [`controls.json`](controls.json) before any evaluation.

## `readings-count`

```sql
CREATE TABLE readings (value bigint NOT NULL);
ALTER TABLE readings ADD CONSTRAINT value_nonnegative CHECK (value >= 0);
SELECT COUNT(*) AS n FROM readings WHERE value > $1;   -- $1 bigint
```

**Intended result.** One row on every input: the number of rows, counted with multiplicity, whose value is strictly greater than `$1`. `value` is NOT NULL, so the predicate is two-valued. With no qualifying row the answer is 0. The result type is `bigint`.

| SQL element | Generated specification | Reading |
|---|---|---|
| `FROM readings` | `Query::Table(0)`, `schema.rs`: one `Int8` column, not nullable | Agrees |
| `WHERE value > $1` | `Pred::Cmp { op: CmpOp::Gt, a: Expr::Col(0), b: Expr::Lit(ps[0]) }`; `Gt` means `c > 0` (`semantics/scalar.rs:164`) | Agrees |
| `COUNT(*)` | `Agg::CountStar`: the sequence length, range-checked as int8 (`semantics/relation.rs:146`) | Agrees; duplicates count |
| No `GROUP BY` | `Query::Aggregate`: exactly one row (`semantics/eval.rs:330`) | Agrees |
| `$1 bigint` | `param_domain`: [-2^63, 2^63 - 1] | The full type |
| `CHECK (value >= 0)` | `gendb_constraints.rs`: `Pred::Cmp { op: CmpOp::Ge, Col(0), 0 }` | Agrees |

**The implementation** (`agent/mod.rs`) makes one serial pass and increments when `values[i] > p`. Its invariant ties `count` to `gcount` over the first `i` stored rows. Above `i64::MAX` it returns SQL error 22003, as SQLSpec requires. The proof holds without using the CHECK.

**Checked by execution**

- `gendb` regenerated `query.rs` from the SQL text, byte for byte equal to the published file (K02).
- All 97 fixed files equal the baseline framework sources (K01).
- The admitted library returned every registered answer (A00):

| `$1` | -2^63 | -1 | 0 | 4 | 5 | 9 | 2^63 - 1 | 2^63 |
|---|---|---|---|---|---|---|---|---|
| Expected | 4 | 4 | 3 | 3 | 1 | 0 | 0 | refused |
| Served | 4 | 4 | 3 | 3 | 1 | 0 | 0 | refused by name |

One documentation point: the published crate carries entry v5, and an import with this baseline assembles entry v7 with the worker pool. The guide says so. The trusted base of the published crate and of the imported package therefore differ by `gendb_rt`.

Eight regenerated files differ in text from the published crate. Four follow from entry v7 and equal its framework sources: `gendb_entry.rs`, `gendb_entry/parallel.rs`, `gendb_entry/runtime.rs` and `gendb_shim.rs`. Three differ in comments alone: `gendb_params.rs`, `gendb_entry/stores.rs` and `lib.rs`. `stores/flat_readings/declaration.rs` gains two `hide(...)` proof hints inside a generated lemma.

## Representative semantics

Each probe ran through `gendb sql eval`, the evaluator that Verus verifies against SQLSpec, and through PostgreSQL 16.16. GenDB targets PostgreSQL 18.

| Id | Topic | Query | Intended | SQLSpec | PostgreSQL |
|---|---|---|---|---|---|
| S01 | NULL, 3VL | `WHERE NOT (v > 5)` with a NULL `v` | NULL row dropped | Agrees | Agrees |
| S02 | NULL, 3VL | `COUNT(*)`, `COUNT(v)`, `SUM(v)` | 5, 4, 25 | Agrees | Agrees |
| S03 | NULL, 3VL | `NOT IN` over a set with NULL | Empty | Agrees | Agrees |
| S04 | Duplicates | Filter over a repeated row | Both copies kept | Agrees | Agrees |
| S05 | Empty aggregates | `COUNT`, `SUM`, `MIN`, `MAX`, `AVG` over no rows | 0 and four NULLs | Agrees | Agrees |
| S06 | Empty aggregates | `GROUP BY` over no rows | No rows | Agrees | Agrees |
| S07 | JOIN | Inner join, NULL keys, 2 × 2 matches | 4 rows | Agrees | Agrees |
| S08 | JOIN | `LEFT JOIN` with an extra `ON` condition | NULL padding | Agrees | Agrees |
| S09 | Overflow | `i + 1` at the `integer` maximum | 22003 | Agrees | Agrees |
| S10 | Overflow | `j + 1` at the `bigint` maximum | 22003 | Agrees | Agrees |
| S11 | Overflow | `SUM(bigint)`, `SUM(integer)` past their input types | 2^63 and 2^31 | Agrees | Agrees |
| S12 | LIMIT, ties | `ORDER BY p DESC LIMIT 2` through a tie | Either tied row | Agrees | Agrees |
| **S13** | Evaluation order | `WHERE b <> 0 AND a / b > 1` | One row, 6 | **22012** | Agrees |
| S14 | Evaluation order | The same guard as `CASE` | One row, 6 | Agrees | Agrees |
| **S15** | Evaluation order | Join, then a division in `WHERE` | Empty | Agrees | **22012** |
| S16 | Text order | `tag > 'B'` | C collation | Agrees | Agrees (C locale) |

### Discrepancy D-1: guarded division (S13)

`semantics/eval.rs:255` evaluates both operands of `AND`, and line 262 does the same for `OR`. An error in either operand is the outcome. For the row `(5, 0)` the statement's *verified* meaning is division by zero, while PostgreSQL returns the row `6`.

- PostgreSQL documents no evaluation order for `AND`. In this case it evaluates the cheaper condition first: `WHERE a / b > 1 AND b <> 0` also returned 6. The rationale registered in `controls.json` says "left-to-right", which is inaccurate. Users rely on this guard widely.
- `ordered_ok` (`semantics/order.rs:66`) admits only the error. A verified engine is therefore **obliged** to return 22012, and an engine that behaves like PostgreSQL is unprovable.
- Upstream discloses the rule in the doc comment of `eval_pred` and in `semantics/constraints.rs:24`. `GUIDE.md` and `README.md` call SQLSpec "modeled on PostgreSQL" and leave this deviation out.
- The `CASE` form gives the intended result in both systems (S14).

### Discrepancy D-2: predicate pushdown (S15)

SQLSpec applies `ON`, then `WHERE`. PostgreSQL pushed the division to the scan of `d` (seen in `EXPLAIN`) and raised 22012 on a row that the join would remove. Here SQLSpec gives the more intuitive answer. PostgreSQL's result depends on its plan.

### Recorded deviation D-3: SUM(integer) beyond 2^32 rows

`semantics/relation.rs:155` states that PostgreSQL's transition wraps after at least 2^32 rows, while SQLSpec stays exact. Upstream marks it "recorded, not tested". RLT status: UNSUPPORTED at this scale, reviewed from source only.

### Text order

SQLSpec fixes C collation (`semantics/text.rs`). A database with a linguistic collation orders text differently. The guide leaves this out.

## ORDER BY, LIMIT and ties

`ordered_ok` accepts any permutation that is sorted by the keys, sliced by OFFSET and LIMIT. This is exact for ties: any choice among key-equal rows at the boundary is allowed. Two verified engines can therefore return different rows for S12. Acceptance tests must compare with a set of allowed answers.

## Schema constraints and parameter boundaries

- Constraints are **hypotheses** (`bound_db`, `query_entry_v5.rs:77`). When the data violates one, the claim says nothing about that data.
- `gendb import` tests them with DuckDB. A row of -3 stopped the import and named `value_nonnegative` (A07).
- `benchmarks/readings-count/README.md:36` says "GenDB never checks it on the data". `GUIDE.md:94` says run and import do test it, and A07 confirms the guide. The benchmark README is out of date.
- Parameter bounds are decided by the verified `bind_params`. A value outside the type is refused earlier, by the host.

## Unsupported by name

| Id | Construct | Refusal |
|---|---|---|
| U01 | `RIGHT JOIN` | `full_or_right_join` |
| U02 | `UNION` | `set_operation` |
| U03 | Window functions | `unsupported_syntax` |
| U04 | `ORDER BY` a column outside the select list | `hidden_order_key` |
| U05 | `FETCH FIRST ... WITH TIES` | `unsupported_syntax` |
| U06 | `DISTINCT ON` | `distinct_on` |

The complete catalog is `frontend/parser/gendb_sql_frontend/refusal.py`. Every unsupported probe was refused before a specification existed.
