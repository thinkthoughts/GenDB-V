# RLT-GDB-001A: Protocol

Verification boundary and semantic correspondence audit of GenDB-V.

| | |
|---|---|
| Repository | `thinkthoughts/GenDB-V` |
| Baseline | `ef60392f24a3cca2edad7b03b6617152b66b0dfe` |
| Branch | `rlt-gdb-001a` |
| Registered | 2026-12-23 (America/Denver), before any proof check or control was executed |
| Registry of expectations | [`controls.json`](controls.json) |

## Question

What does GenDB-V verify, what remains trusted, and can its published artifacts support reciprocal verification that needs no AI model?

## Four separate claims

Each result names the claim it bears on. Evidence for one is never counted as evidence for another.

1. **Proof.** The pinned Verus accepts the crate text.
2. **Correspondence.** The crate's fixed and generated text states the meaning of the original SQL and schema.
3. **Evidence integrity.** The artifact, toolchain and record presented are the ones that were checked.
4. **Execution.** The compiled library returns the intended answers on the tested inputs.

## Scope and limits

- All additions live under `rlt/`. Upstream files keep their baseline bytes; the harness checks this.
- Mutations are applied to temporary copies.
- No VPS, AI model, API credential, paid synthesis or full-scale benchmark is used.
- Toolchains are the versions pinned in `src/gendb/verification/verus/toolchain.json`: Verus 0.2026.09.13.671956e, Rust 1.98.1, Z3 4.16.0. They are installed outside the repository.
- Wall limits: 900 s for one Verus run, 2400 s for one `gendb` command.

## Method

| Stage | Method |
|---|---|
| A1 | Read the source. Classify every trusted item as framework trust, user declaration, toolchain trust or agent obligation. |
| A2 | Derive the intended answer from the SQL text before comparing the generated specification with it. Run the SQLSpec evaluator on registered probes. Use PostgreSQL 16 as a second oracle. |
| A3 | Read `verus-check.sh`, import, regeneration and the toolchain manifest. Execute each suspected weakness where feasible. |
| A4 | Execute the registered controls. |
| A5 | Provide `acceptance.sh`, which an independent party can run. |

The auditor who wrote this protocol had read the source beforehand, including the upstream comments that disclose some of the behaviour under test. The expectations are predictions informed by that reading.

## Registered expectations

`controls.json` holds every expectation. Mutations are literal text replacements with occurrence counts.

| Group | Content |
|---|---|
| `baseline_proof` | P00: 916 verified, 0 errors, as published |
| `independent_reading` | The intended meaning, AST, domain, schema and answers of `readings-count` |
| `mutations` | C01 to C06c |
| `evidence_controls` | C07a to C07c |
| `admission_controls` | A00 to A07, through `gendb import` |
| `semantics` | S01 to S16 evaluated, U01 to U06 refused |

Rejection is attributed to exactly one of these layers:

- **PROOF**: `rust_verify` exits nonzero.
- **CORRESPONDENCE**: the proof is accepted, and the crate text differs from the baseline framework source or from the independent reading.
- **ADMISSION_SCAN**: the proof is accepted, and GenDB's author-source scan refuses the source.
- **EVIDENCE_INTEGRITY**: digests differ.
- **NONE**: no layer under test rejects it.

## Classifications

| Result | Meaning |
|---|---|
| PASS | The observation equals the registered expectation |
| FAIL | The observation differs from it |
| BLOCKED | The environment could not execute the check |
| UNSUPPORTED | GenDB refuses the input by name |
| TIMEOUT | The registered wall limit elapsed |

A control PASS can record a weakness that was predicted correctly. The report lists weaknesses separately, each marked **demonstrated** (executed here) or **theoretical** (reasoned from source).

## Rules for changes

- `controls.json` stays frozen after the registration commit. Corrections are published as amendments in the report, with the original expectation kept visible.
- Harness defects found during execution are recorded as RLT defects.
- Results are committed separately from this registration.
- Independent acceptance stays PENDING until a party other than this author has run `acceptance.sh`.

## Authorship

Protocol, harness and report were drafted by an AI assistant (Claude Opus 5.6) for thinkthoughts. The acceptance runner itself uses no AI model.
