# RLT-GDB-001C: Report

Semantic correspondence of SQLSpec with PostgreSQL 18.7.

| | |
|---|---|
| Protocol registered | `8b70aaf62036d9f784ebc9d29d5c93270c64cf53`, pushed before any probe ran |
| Runner executed | `0f86764047ff307792bba7d7119b73e7a02a3b49` |
| PostgreSQL | 18.7, built from `f5c41f6681c910b3f69951bf6fb97c6d74605d25` |
| Evidence | [`evidence/run-author/`](evidence/run-author/): results, logs, and query plans for every variant |
| Predictions | 90 PASS, 1 FAIL (T08, an error in the registration), 0 BLOCKED, 0 TIMEOUT |
| Independent acceptance | **PENDING** |

## Answer

**Where both systems return rows, they return the same rows.** This held in every probe that both answered with rows, apart from the choice among tied rows that LIMIT permits (T08). It covers three-valued logic, aggregates, subqueries, joins, and six bulk probes with up to 300 seeded rows each, where display scales agreed too.

**Every difference concerns whether a run-time error is raised.** SQLSpec fixes one evaluation order and makes the first error the only allowed outcome. PostgreSQL leaves the order open and often skips the failing expression.

**One specification defect was found, relative to the stated target.** SQLSpec evaluates output expressions before LIMIT. PostgreSQL 18 documents the opposite.

| Class | Probes | Reading |
|---|---|---|
| CORRESPONDS | 51 | Same outcome in every PostgreSQL run |
| UNSPECIFIED_DIVERGENCE | 16 | PostgreSQL's documentation leaves the order open |
| RESTRICTION | 9 | Refused by name |
| PLAN_DEPENDENT | 2 | PostgreSQL itself gave two outcomes; SQLSpec gives one of them |
| SPEC_DEFECT_CANDIDATE | 2 | Confirmed on review as one defect (D-1) |
| SHARED_DEVIATION | 1 | Both miss the documented outcome |

## Specification defect

### D-1: output expressions are evaluated before LIMIT

PostgreSQL's documentation says output expressions are effectively evaluated after sorting and limiting, unless DISTINCT, ORDER BY or GROUP BY refers to them (`doc/src/sgml/ref/select.sgml:1169-1173`). SQLSpec places the projection inside the body, and `ordered_ok` returns the body's error before it slices the rows (`sqlspec/semantics/order.rs:66-69`; `_ordered_query` in `frontend/parser/gendb_sql_frontend/lower.py`).

| Probe | Query, over rows `(6,2), (5,0), (1,1)` | Documented | PostgreSQL 18.7 | SQLSpec |
|---|---|---|---|---|
| T03 | `SELECT a / b AS q FROM d LIMIT 0` | No rows | No rows | 22012 |
| T02 | `a / b + 1 + ... + 1`, `ORDER BY a DESC LIMIT 1` | `(6, 15)` | `(6, 15)` | 22012 |
| T01 | `a / b`, `ORDER BY a DESC LIMIT 1` | `(6, 3)` | **22012** | 22012 |

- Both results held under all twelve PostgreSQL variants.
- T01 shows PostgreSQL departing from its own documentation. The planner postpones an output expression only when it is volatile or costs more than ten operators (`planner.c`, `make_sort_input_target`).
- The same documentation passage says the SQL standard computes outputs *before* LIMIT. SQLSpec matches the standard's nominal order. The defect is relative to PostgreSQL 18, the target named in `frontend/parser/toolchain.json`.
- **Consequence:** a verified engine is obliged to return an error where PostgreSQL returns rows. The queries of the TPC-H and SEC-EDGAR workloads stay clear of it: none combines LIMIT with a division.

## Unspecified behaviour

PostgreSQL's documentation calls the evaluation order of subexpressions undefined. It gives `WHERE x > 0 AND y/x > 1.5` as an untrustworthy guard, and recommends `CASE` (`syntax.sgml:2513-2561`).

| Id | Shape | SQLSpec | PostgreSQL 18.7 |
|---|---|---|---|
| E01 | `b <> 0 AND a / b > 1` | 22012 | Rows |
| E02 | The same, operands swapped | 22012 | Rows |
| **E03** | `b + 0 + 0 + 0 <> 0 AND a / b > 1` | 22012 | **22012** |
| E04, E05 | `b = 0 OR a / b > 1`, and swapped | 22012, 22012 | Rows, **22012** |
| E06, E07 | `AND` inside `CASE WHEN`, and swapped | 22012, 22012 | Rows, **22012** |
| E08, E10 | NULL guard; negated OR | 22012 | Rows |
| E09 | `i < 100 AND i + 1 > 0` at the integer maximum | 22003 | Rows |
| E11, E12 | `false AND ...`, `true OR ...` | 22012 | Rows |
| G04 | `SUM(a / b) ... GROUP BY b HAVING b <> 0` | 22012 | Rows |
| Q05 | Guard before a subquery with two rows | 21000 | Rows |
| Q07 | `EXISTS` over a set with a failing row | 22012 | Rows or 22012, by physical row order |
| Q10 | Failing column that the outer query ignores | 22012 | Rows |
| T04 | `a / b ... LIMIT 1` without ORDER BY | 22012 | A row that depends on physical order |
| J03 | Failing term in a join condition | 22012 | Rows |
| **Q11** | Guard inside a subquery, division outside | **Rows** | **22012** |
| **J02** | Division in WHERE after a join | **Rows** | **22012** |

The table shows the 16 divergences, plus E03, E05, E07 and Q07 for comparison.

E03 decides the question of left-to-right evaluation. PostgreSQL ran the guard, although written first, *after* the division, since the division is cheaper. The plan shows it, and `order_qual_clauses` in `createplan.c` states the rule. E02 shows the converse.

SQLSpec's choice is therefore one legitimate order. The open question is its *exclusivity*: `ordered_ok` admits only the error, so a verified engine is barred from the answer PostgreSQL usually gives. In Q11 and J02 the roles reverse, and SQLSpec requires rows where PostgreSQL raises.

## Documented restrictions

| Id | Statement | Refusal |
|---|---|---|
| C01 | `WHERE CASE WHEN b <> 0 THEN a / b > 1 ELSE false END` | `boolean_value` |
| U01 | `COUNT(*) FILTER (WHERE ...)` | `unsupported_syntax` |
| C08 | `ELSE 1 / 0` in a branch no row takes | `constant_expression_error` |
| U02 | `IS NOT TRUE` | `unsupported_operator` |
| U03, U04 | Condition under IS NULL, or as an output | `boolean_value` |
| U05 | ORDER BY and LIMIT in a subquery | `subquery_order_or_limit` |
| U06 | Row-valued `IN` | `row_subquery` |
| U07 | `IS DISTINCT FROM` | `unsupported_syntax` |

C01 and U01 deserve attention: they are the two remedies PostgreSQL's documentation recommends for guarded arithmetic. Working alternatives inside the fragment:

- `CASE WHEN b <> 0 THEN a / b ELSE 0 END > 1` (C02)
- `a / NULLIF(b, 0) > 1` (C03)
- a `WHERE` guard before the output or aggregate (C05, G03)

**Collation.** SQLSpec fixes C order (`sqlspec/semantics/text.rs`). `tag > 'B'` returned `a, a, c` in SQLSpec and in a C database, and only `c` in a PostgreSQL database with ICU `en-US` order (T09).

**Disclosure.** Strict AND and OR are stated in the doc comment of `eval_pred`, which the project website also shows. `GUIDE.md`, `README.md` and the refusal texts omit them. The guide also omits C collation.

## Correction to 001A

001A listed the guarded division as weakness F-8 and as "Discrepancy D-1", and said that users rely on the guard. PostgreSQL's documentation calls that guard untrustworthy. **The finding is reclassified as unspecified behaviour with incomplete user documentation.** The 001A files stay sealed, so this report carries the correction.

## Corrections within 001C

| Id | Matter | Handling |
|---|---|---|
| R-1 | T08 registered one tie row for SQLSpec. Its evaluator returned `(4,30), (3,20)` on reversed input, which `ordered_ok` also admits | Recorded as FAIL; the class was predicted correctly |
| R-2 | Two smoke runs of L05 and U01 preceded the full run, to repair the parsing of evaluator records | Expectations unchanged |
| R-3 | `scale_equal` reads false for Q11 and J02 only because PostgreSQL returned errors there | Ignore the flag for error outcomes |

## Limits

- Twelve PostgreSQL variants sample the planner. Other plans can give further outcomes, so an UNSPECIFIED_DIVERGENCE means "unseen here".
- Data are small, apart from the bulk probes. Parallel plans and JIT stayed outside.
- The bulk probes exercised numeric values up to 10^19 and saw no capacity outcome.
- SQLSpec outcomes come from its verified evaluator. Parser and translator are trusted, as 001A describes.
- LIKE, dates, `char(n)` and constraints were outside this stage. Upstream carries its own PostgreSQL fixtures for them.

## Independent acceptance

```sh
rlt/acceptance.sh --install --full --home DIR     # from 001A: toolchain and gendb
rlt/001c/acceptance.sh --home DIR                 # builds PostgreSQL 18.7, then runs the probes
```

Expected: 90 PASS, one FAIL (T08), exit 1, and the class counts above. The probes took 32 minutes on two cores.

## Authorship

Drafted by an AI assistant (Claude Opus 5.6) for thinkthoughts. The runner calls no AI model.
