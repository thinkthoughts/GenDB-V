# RLT-GDB roadmap

Each stage needs approval before it starts. Upstream files stay unchanged throughout. Contact with the GenDB-V authors is a separate decision.

## Gate: independent acceptance of 001A

Status: **PENDING**. A party other than this author runs the command in the report and compares `results.json`.

## Proposed stages

| Stage | Question | Work | Cost |
|---|---|---|---|
| 001B | Does every published crate reproduce? | Run the proof and correspondence checks over all 131 published crates. Compare each regenerated `query.rs` with the SQL. Start with the 22 `tpch-robust` crates, which use `gendb_rt` | CPU only. Measure one crate before planning the rest |
| 001C | Where does SQLSpec differ from PostgreSQL? | Extend S13 and S15 to `OR`, `CASE`, subqueries and CHECK. Use PostgreSQL 18, the stated target | Low |
| 001D | Is the worker pool faithful to its contract? | Review `pool.rs` (947 lines) for exactly-once execution, joins and unwinds. Run it under a concurrency checker. `readings-count` runs serially and leaves the pool idle | Medium |
| 001E | Can a second tool confirm the claim? | State the `readings-count` theorem in Lean or RLT over a transcription of the SQLSpec fragment, and keep that transcription as its own audited step | Medium |

## Candidate upstream proposals

These are drafts for discussion. Nothing has been sent.

1. **`verus-check.sh`: check correspondence before the proof.** Comparing fixed files with the framework sources closes C05b. Regenerating `query.rs`, `gendb_params.rs` and `gendb_constraints.rs` from the SQL closes C04a, C04c and C05a.
2. **`verus-check.sh`: run the author-source scan.** Closes C06c. The scan exists in `gendb`; a small command that exposes it would suffice.
3. **`verus-check.sh`: key the `gendb_rt` cache on its outputs**, and hold a lock during the build. Closes C07b.
4. **`toolchain.json`: add SHA-256 digests.** Closes C07c for downloads.
5. **`gendb import`: bind resume to a digest of the published folder.** Closes A04.
6. **Serving: verify the library digest once per worker start**, or offer it as an option. Closes A06.
7. **`GUIDE.md`: state strict `AND`/`OR` and C collation** beside "modeled on PostgreSQL". Correct `benchmarks/readings-count/README.md:36`.
8. **Published crates: include the Verus output, toolchain digests and a crate tree digest.**

## For the RLT toolchain

- The four-claim split (proof, correspondence, evidence integrity, execution) fits `rlt-audit/1` as separate dimensions.
- Correspondence rejection deserves its own verdict: four of the registered mutations keep the full count of 916 verified obligations.
- Evidence records should bind the digest of the artifact, the toolchain and every imported cache.
