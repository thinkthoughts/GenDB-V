# RLT-GDB-001A: Report

Verification boundary and semantic correspondence audit of GenDB-V.

| | |
|---|---|
| Baseline | `ef60392f24a3cca2edad7b03b6617152b66b0dfe` |
| Protocol registered | `31268747ee9d918a1798353848506290860492ca`, pushed before any execution |
| Harness executed | `7e01d5632b793b1a7755f1ff0cf13ed4fda2bc77`, from a fresh clone with a fresh toolchain install |
| Evidence | [`evidence/acceptance-author/results.json`](evidence/acceptance-author/results.json) with 63 logs |
| Result of the author's run | 48 PASS, 6 UNSUPPORTED as registered, 0 FAIL, 0 BLOCKED, 0 TIMEOUT |
| Independent acceptance | **PENDING** |

The run above was made by the author of the harness. It shows that the acceptance procedure works. Independent verification starts when another party runs it.

## Answer

**What GenDB-V verifies.** Verus proves that the agent's code returns an outcome allowed by the generated SQLSpec statement, for every database that meets the hypotheses and for every parameter value in the domain. For `readings-count` this reproduced exactly: 916 verified, 0 errors.

**What remains trusted.** The SQL parser and translator, the SQLSpec definitions, the Verus toolchain, the C shim, `gendb_rt`, and host code for import, storage and serving. User-declared constraints are hypotheses. See [`TRUSTED-FOUNDATION.md`](TRUSTED-FOUNDATION.md).

**Can the published artifacts support AI-independent reciprocal verification?** Yes, for `readings-count`, provided that a correspondence check accompanies the proof check. `scripts/verus-check.sh` alone checks internal consistency: altered specifications still report 916 verified, 0 errors. `gendb import` is stronger, since it regenerates every fixed file and scans the agent source. It ran here with no AI model and no credential.

The other published crates stay untested by proof. A static comparison covered all 131 crates in `results/`.

## Results by claim

| Claim | Check | Result |
|---|---|---|
| Proof | P00 published crate; P01 SQLSpec library (832 verified) | PASS |
| Correspondence | K01: 97 fixed files equal the baseline; SQL, domain, schema and CHECK match the independent reading | PASS |
| Correspondence | K02: `query.rs` regenerated from SQL, byte for byte equal | PASS |
| Correspondence | S01 to S16: SQLSpec meets the intended result in 15 of 16 probes. S13 deviates, as predicted | PASS |
| Unsupported SQL | U01 to U06 refused by name | UNSUPPORTED |
| Evidence integrity | I01 upstream files unchanged; I02 toolchain digests and versions | PASS |
| Execution | A00: seven registered answers served, 2^63 refused | PASS |

PASS means that the observation equals the registered prediction. Several predictions were weaknesses. They are listed next.

## Controls

| Id | Mutation | `verus-check.sh` | Rejected by |
|---|---|---|---|
| C01 | `>=` in place of `>` | Rejects | Proof |
| C02 | Duplicate rows dropped | Rejects | Proof |
| C03a | Constant answer 0 | Rejects | Proof |
| C03b | Overflow branch removed | Rejects | Proof |
| C04a | Generated domain narrowed to `$1 >= 0` | **Accepts, 916** | Correspondence |
| C04b | Agent adds a precondition | Rejects | Proof |
| C04c | CHECK strengthened to `>= 1000000` | **Accepts, 916** | Correspondence |
| C05a | Specification and code both use `>=` | **Accepts, 916** | Correspondence |
| C05b | Result encoder adds 1 | **Accepts, 916** | Correspondence |
| C06a, C06a-iso | `assume(false)` | Rejects | Proof (`--no-cheating`) |
| C06b, C06b-iso | `external_body` lemma | Rejects | Proof (`--no-cheating`) |
| C06c | `false` proved through a trait object; the code returns 0 | **Accepts, 918** | Admission scan |
| C07a | Old record shown for a changed crate | n/a | Evidence integrity (RLT) |
| C07b | Poisoned `gendb_rt` cache | **Accepts a false claim** | Nothing upstream |
| C07c | Stub in place of `rust_verify` | **Accepts** | Toolchain digest (RLT) |

Through `gendb import`:

| Id | Case | Outcome |
|---|---|---|
| A01 | C05a crate | Refused: proof failure against the regenerated statement |
| A02 | C04a crate | Admitted with the full domain; altered fixed files are ignored |
| A03 | C06c crate | Refused by the scan (`dyn_trait_object`) |
| A04 | Published code changed after import, same `--out` | Exit 0 with the old admission. A fresh import refuses the same folder |
| A05a | One byte flipped in the cached runtime | Detected and rebuilt, with identical bytes |
| A05b | Cached runtime and its identity file both replaced | Accepted |
| A06 | Stored library replaced by one of equal length | Serves 4 where 3 is correct, status `ok` |
| A07 | Data violates the CHECK | Stopped; the constraint is named |

## Demonstrated weaknesses

Each was executed here. F-1 to F-7 need an altered crate folder or write access to local files; the unmodified published path showed none of them. F-8 concerns the meaning of SQL, and F-9 the documentation.

| Id | Weakness | Evidence | Upstream disclosure |
|---|---|---|---|
| F-1 | `verus-check.sh` accepts a crate whose generated specification, constraints or shim were altered. `GUIDE.md` presents the script as the check of a published proof | C04a, C04c, C05a, C05b | Trust in the translator and shim is disclosed. The script's lack of a comparison is undocumented |
| F-2 | `verus-check.sh` omits the author-source scan, so a known soundness gap of the pinned Verus yields a verified wrong answer | C06c | The gap is documented in `refusal.rs` and `claim.rs`, with a fixture. The script's omission is undocumented |
| F-3 | The `gendb_rt` cache of `verus-check.sh` is keyed on source hashes. Its outputs are used unhashed | C07b | "Reused while its sources are unchanged" |
| F-4 | `toolchain.json` carries no digest, and `verus-check.sh` makes no version check | C07c | Undocumented |
| F-5 | A finished import is bound to a folder path. Changed content goes unnoticed on a rerun. The library keeps the code admitted earlier, so the effect is misattributed evidence | A04 | "A rerun resumes" |
| F-6 | GenDB's own runtime cache is protected by hashes stored beside the files | A05b | Design described in `runtime_crate.rs` |
| F-7 | Serving checks only the length of the stored library, although its file name is its SHA-256 | A06 | Stated in the doc comment of `library_path` |
| F-8 | SQLSpec evaluates both operands of `AND` and `OR`. A guarded division means an error where PostgreSQL returns rows | S13 | In source comments; absent from `GUIDE.md` |
| F-9 | `benchmarks/readings-count/README.md:36` says constraints are never checked on the data, while import checks them | A07 | Conflicts with `GUIDE.md:94` |

## Theoretical concerns

These were reasoned from source and remain untested.

| Id | Concern |
|---|---|
| T-1 | Two `verus-check.sh` runs that share a cache directory can build `gendb_rt` at the same time. GenDB's own route holds a lock |
| T-2 | That cache's directory name carries the Verus version alone. A changed Rust or Z3 installation reuses the old build |
| T-3 | The author-source scan is a lexical, unverified filter for known Verus gaps. An unknown gap would pass both layers |
| T-4 | An error shared by the translator and SQLSpec passes every proof. With `compare_with = "none"`, as in this example, import runs no reference engine |
| T-5 | Prepared data is identified by lifecycle stamps and file extents, unhashed (`storage/src/import.rs`). Stored parts are not checked again at query time |
| T-6 | The correctness of parallel queries rests on `pool.rs`, which Verus never sees. `readings-count` runs serially and leaves the pool idle |

## Exploratory check (unregistered)

All fixed files of the 131 published crates were compared with the baseline sources. Every fixed file matched, apart from the entry of 20 storage crates, which differs from `storage_entry.rs` in comments alone. Files generated per crate were counted and left unchecked. Three other per-storage file kinds have no fixed source to compare with: `storage.rs`, `sources.rs` with `derivation.rs`, and `binder.rs` with `gendb_source.rs`.

## Resources

Two CPUs, 8 GiB RAM. The whole full tier took 47 minutes after the build.

| Check | Wall time | Peak memory |
|---|---|---|
| Published proof (P00) | 51 s | 2.8 GiB |
| One mutation | 38 to 49 s | 2.6 GiB |
| Import, prove, admit (A00) | 145 s | 2.6 GiB |
| One semantic probe | 47 to 58 s | 0.8 GiB |

A first `gendb` build took about 40 minutes while proofs ran beside it. Memory is the sampled sum over the process group and can count shared pages twice.

## RLT defects and corrections

| Id | Defect | Correction |
|---|---|---|
| R-1 | C06a and C06b also broke an earlier assertion, so the cause of rejection was mixed | Isolated controls registered in `controls-amendment-1.json` and pushed before they ran |
| R-2 | The harness misread SQL errors from the evaluator: false FAIL on S09, S10 and S13 | Parser fixed; full rerun |
| R-3 | The harness looked for admission in the wrong record: false FAIL on A00 | Detector fixed; full rerun |
| R-4 | The registered rationale of S13 says PostgreSQL evaluates left to right. It evaluated the cheaper condition first | Corrected in `CORRESPONDENCE.md`; the registry stays frozen |

Superseded results are kept in [`evidence/superseded/`](evidence/superseded/).

## Limits

- Toolchain digests are trust on first use, recorded by RLT from the pinned URLs.
- PostgreSQL 16 served as the second oracle. GenDB targets PostgreSQL 18.
- The correspondence reader covers the generated text of `readings-count` alone.
- Performance claims and the reported errors of other database systems were outside the scope.
- The auditor knew the source before registering predictions.

## Independent acceptance

Needs Linux x86_64, git, python3, curl, unzip, rustup, a C compiler, Python 3.12 with venv, and about 10 GB of disk. PostgreSQL server binaries enable the second oracle.

```sh
git clone --branch rlt-gdb-001a https://github.com/thinkthoughts/GenDB-V && cd GenDB-V
git checkout 7e01d5632b793b1a7755f1ff0cf13ed4fda2bc77
rlt/acceptance.sh --install --full
```

Leave out `--full` for the core tier: proof, correspondence, mutations and evidence controls, about 15 minutes on two cores. The remaining checks are then marked BLOCKED and the exit code is 3. A complete run exits 0.

Compare with the author's run: every `result`, and `crate_tree_sha256` = `e915e57d3bd565084c7c3f71bc25c2e8a5438f4c0909ce15ecd4cac0f35ced8d`. Log digests differ between hosts, since logs contain paths.

## Authorship

Audit, harness and report were drafted by an AI assistant (Claude Opus 5.6) for thinkthoughts. The acceptance runner calls no AI model.
