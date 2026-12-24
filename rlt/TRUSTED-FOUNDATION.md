# Trusted foundation of GenDB-V (A1)

Baseline `ef60392f24a3cca2edad7b03b6617152b66b0dfe`. Paths are relative to `src/gendb/` unless they start with `results/` or `scripts/`.

## The chain

| Step | Artifact | Produced by | Status |
|---|---|---|---|
| 1 | SQL text and `schema.sql` | User | Input |
| 2 | Typed SQL AST (`gendb-sql-ast-v1`) | `frontend/parser/gendb_sql_frontend/` on sqlglot 27.0.0 | **Trusted** |
| 3 | `query.rs`, `schema.rs`, `gendb_constraints.rs`, `gendb_params.rs` | `frontend/src/translator.rs`, `verification/src/obligations/` | **Trusted** translation. Verus checks typing and well-formedness, and leaves agreement with the SQL text unchecked |
| 4 | SQLSpec meaning, `spec/**` | `sqlspec/syntax/`, `sqlspec/semantics/` | **Trusted** as the definition of SQL |
| 5 | Fixed entry and `theorem_end_to_end` | `verification/obligations/query_entry_v5.rs:219` (v7 for new crates) | Verified against 3 and 4. The statement itself is a trusted definition |
| 6 | `agent/**`: algorithm, invariants, lemmas | AI agent | **Untrusted**, verified |
| 7 | Verus, vstd, Z3, rustc | Pinned release | **Trusted** |
| 8 | `gendb_shim.rs`: C ABI, result encoder | `runtime/verus/shim_v4/` | **Trusted** plain Rust, invisible to Verus |
| 9 | `gendb_rt` worker pool | `runtime/verus/rt/` | **Trusted** (entries v6 and v7) |
| 10 | Host: import, asset store, serving, admission scan | `storage/`, `artifacts/`, `runtime/src/`, `verification/src/verus/refusal.rs` | **Trusted** |

The proof covers steps 5 and 6, relative to the text of 3 and 4. Steps 1 to 4 fix what is claimed. Steps 7 to 10 fix whether the running program is the one that was proved.

## What an agent must prove

The obligation is `answer_meets` (`query_entry_v5.rs`). For **every** database that is bound to the stored parts and satisfies the declared constraints, the returned value must be one of:

- rows allowed by `ordered_ok`;
- exactly the SQL error that the statement means;
- `Capacity`, only outside `capacity_domain`.

`WorkerFailed` is permitted without a condition on the input (`outcome_ok`, line 85), and the named assumption `worker_failure` excludes it.

Agent code runs through two filters: `--no-cheating`, and a lexical scan (`verification/src/verus/refusal.rs`). The scan is unverified host code. It carries soundness weight, because the pinned Verus accepts proofs of `false` in forms that only the scan refuses.

## Named assumptions of query entry v5

GenDB names its own assumptions in `verification/src/obligations/claim.rs`. This is unusually complete disclosure. The published `readings-count` crate uses entry v5.

| Assumption | Class | Meaning |
|---|---|---|
| `sql_semantics` | Framework | SQLSpec is the meaning of SQL; the parser and translator are faithful |
| `capacity_definition` | Framework | `fits_query` defines when a `Capacity` answer is allowed |
| `stored_parts_round_trip` | Host | The query reads exactly the parts that the admitted build wrote. It is not checked again on the query path |
| `storage_spec_identity` | Host | Equal shared text means equal propositions in the storage and query crates |
| `same_capture` | Host | Every storage of one table comes from one import |
| `canonical_text` | Host | Imported text bytes are the SQL values |
| `host_arguments` | Host | Argument text is converted exactly |
| `result_wire` | Host | The result encoding is faithful |
| `threads` | Library | The vstd `spawn` and `join` contracts hold |
| `verus_termination_checks` | Toolchain | The termination checks are sound on code that the scan admits |
| `trusted_specs_terminate`, `trusted_shim_returns` | Library, host | Trusted functions return |
| `fair_scheduling`, `os_completes_or_kills`, `child_lifetime` | OS | Threads are scheduled, I/O completes, inputs stay mapped until the worker process ends |
| `worker_failure`, `calling_thread_progress` | Runtime | A failed join means a panic; memory, stack and threads suffice |
| `declared_integrity_constraints` | **User** | Keys and CHECKs hold on the actual data |

Entries v6 and v7 replace `threads`, `trusted_specs_terminate`, `fair_scheduling` and `worker_failure` with versions for the worker pool, and use `call_progress` in place of `calling_thread_progress`.

## Verification exclusions

A search for `external_body`, `assume_specification`, `assume(`, `admit(`, `uninterp` and `verifier::external` gives these results.

| Location | Trusted items |
|---|---|
| SQLSpec library, fixed entries, generated files | None |
| Published `readings-count` crate | None in Verus code. `gendb_shim.rs` (556 lines) sits outside `verus!` |
| `runtime/verus/rt/lib.rs` | Four: `Handle` (line 34), `handle_predicate` (41), `spawn_trusted` (45), `join_trusted` (60) |
| `runtime/verus/rt/pool.rs`, `placement.rs`, `profile.rs` | All 1,408 lines are plain Rust that Verus never sees |

### `gendb_rt`

- It is built **without** `--no-cheating`, since it contains `external_body` items.
- Its contracts copy vstd's text for `spawn` and `join`, without the `Err` case.
- A query crate that imports it still passes `--no-cheating`, because exported VIR drops private items and function bodies. The flag therefore certifies the query crate alone. Upstream says so in the TCB record (`verification/src/admission/qualification_v4.rs`, `parallel_runtime_item`).
- `join` never returns `Err`. The correctness of that rests on `pool.rs` catching each unwind and aborting.

## Imported libraries

| Component | Pin | Digest published upstream |
|---|---|---|
| Verus | 0.2026.09.13.671956e, commit `671956ec` | None |
| Rust | 1.98.1 | None |
| Z3 | 4.16.0, manylinux wheel | None |
| sqlglot | 27.0.0, version checked by the parser | None |
| Rust dependencies of `gendb` | `Cargo.lock` | Checksums in the lock file |

`verification/verus/toolchain.json` names versions and URLs and carries no digest. GenDB compares the version that `rust_verify` reports about itself (`verification/src/verus/toolchain.rs:153`). `scripts/verus-check.sh` makes no version comparison. RLT digests are in [`lib/toolchain-digests.json`](lib/toolchain-digests.json), on a trust-on-first-use basis.

## Framework trust and agent obligations

| Question | Settled by |
|---|---|
| Does the code compute the generated statement's meaning? | Agent proof, checked by Verus |
| Does the generated statement mean the SQL? | Framework trust; correspondence audit |
| Is SQLSpec the SQL that users expect? | Framework trust; semantic audit |
| Does the data satisfy the declared constraints? | User declaration. `gendb run` and `gendb import` test it with DuckDB |
| Is the running library the verified one? | Host trust; evidence integrity |
| Does the client receive the verified rows? | Shim and host trust |
