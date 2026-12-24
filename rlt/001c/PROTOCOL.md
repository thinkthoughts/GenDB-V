# RLT-GDB-001C: Protocol

Semantic correspondence of SQLSpec with PostgreSQL 18.

| | |
|---|---|
| Branch | `rlt-gdb-001c`, based on `431ee46c8b4ea4d1c1f80e16767ff6453405ba53` |
| GenDB-V baseline | `ef60392f24a3cca2edad7b03b6617152b66b0dfe` |
| PostgreSQL | `REL_18_7`, commit `f5c41f6681c910b3f69951bf6fb97c6d74605d25`, built from official source |
| Registered | 2026-12-24, before any probe ran against SQLSpec or PostgreSQL 18 |
| Registry | [`controls.json`](controls.json): 81 probes, 7 classifier controls |

## Question

Where does the meaning that GenDB-V proves against differ from PostgreSQL 18, and what kind of difference is each one?

## Two independent axes

**Basis** says what PostgreSQL's documentation fixes. It was registered from the documentation source at the pinned commit, with file and line.

- `DEFINED`: the documentation fixes the outcome.
- `UNSPECIFIED`: the documentation leaves the outcome or the evaluation order open.
- `ENVIRONMENT`: the outcome depends on a database setting.

**Observation** compares the SQLSpec outcome with the set of outcomes PostgreSQL gives over six plan settings and two physical row orders.

The documentation states that the evaluation order of subexpressions is undefined, and that conditions in WHERE and HAVING may be reorganized. This protocol therefore treats left-to-right evaluation as an accident of implementation. A difference that depends on order is never counted as a specification defect.

## Classification

The rule is mechanical and registered in `controls.json`.

| Class | Meaning |
|---|---|
| CORRESPONDS | Every PostgreSQL run gives the SQLSpec outcome |
| RESTRICTION | GenDB refuses the statement by name |
| CAPACITY | The evaluator reports its documented capacity outcome |
| PLAN_DEPENDENT | PostgreSQL runs disagree, and SQLSpec gives one of their outcomes |
| UNSPECIFIED_DIVERGENCE | No run gives the SQLSpec outcome, and the documentation leaves the matter open |
| SHARED_DEVIATION | Both agree, and both miss the documented outcome |
| POSTGRES_DEVIATION | SQLSpec gives the documented outcome, and PostgreSQL misses it |
| SPEC_DEFECT_CANDIDATE | The documentation fixes the outcome, and SQLSpec alone misses it |

A candidate becomes a finding after a review of the source on both sides. Each probe also gets PASS or FAIL for its registered prediction, or BLOCKED or TIMEOUT.

## Method

1. Build the SQLSpec evaluator for each statement with `gendb sql eval`. Verus checks each one.
2. Run it on the registered database in forward and reversed row order.
3. Run the same text in PostgreSQL 18.7 under every variant, and store the plans.
4. Classify. Then compare with the prediction.
5. Seven synthetic controls test the classifier itself, including a lost duplicate, a NULL replaced by 0, and a wrong SQLSTATE.

Six bulk probes compare up to 300 seeded rows each, with values and display scales.

## Separation of findings

- This branch carries semantic correspondence only.
- The repository is public. Reproduction details for artifact-integrity and verification-bypass findings stay out of this branch and go to the user as a private file.
- Files of 001A keep their sealed bytes. The harness checks them against the sealed commit.
- Nothing is sent to the GenDB-V authors.

## Limits set in advance

- No VPS, AI model, credential, paid synthesis or full-scale benchmark.
- 900 s for one evaluator build, 300 s for one run.
- The auditor had seen four related results from 001A (S13 to S16, on PostgreSQL 16) and had read the planner source.
- `controls.json` stays frozen. Corrections are published as amendments.

## Authorship

Drafted by an AI assistant (Claude Opus 5.6) for thinkthoughts. The runner uses no AI model.
