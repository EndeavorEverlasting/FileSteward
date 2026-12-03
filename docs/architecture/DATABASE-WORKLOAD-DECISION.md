# ADR candidate — FileSteward persistence and database workload selection

Status: **PROPOSED**; no storage-engine change authorized or implemented.
Date: 2026-12-03. Owner: FileSteward. Repository evidence: README's JSON Lines action log, ignored `var/` runtime output, local read-only inventory and explicitly approved exact-manifest deletion workflow; AGENTS.md's storage ownership, evidence and judgment boundaries.

## Current decision

**Keep the existing local persistence design by default.** For larger local inventories or search/history bottlenecks, benchmark SQLite (with appropriate journal, transactions and backup strategy) before introducing a server. PostgreSQL and MySQL/InnoDB are *candidates only* if a proven, explicitly scoped multi-host/shared-service use case needs relational concurrency and a managed database. No read-heavy label alone justifies a server.

A database must retain source-vantage, version, evidence digest, timestamp, multiple-owner/dependency edges, `UNKNOWN` and `HUMAN_REVIEW`; indexing never makes a file disposable. The mutation approval artifact stays independent of inventory/query convenience, and exact-manifest revalidation remains mandatory. Reclaim and deletion are **not** permitted by this ADR.

## Decision method (all candidate engines)

**Do not select PostgreSQL versus MySQL from the read/write ratio alone.** Both InnoDB and PostgreSQL support MVCC, strong transactions, indexes, replication, simple reads and substantial write loads. Compare query shapes, write patterns (append, update, delete, hot-row contention), concurrent transactions, integrity requirements, operational maturity and measured p95/p99 latency. Record the hardware, engine versions, schema, indexes, dataset, isolation level, concurrency, ingest rates, maintenance, replication lag and failure/recovery behavior for each reproducible benchmark.

Distinguish **database selection** (data model, consistency, SQL features, extension support) from **topology** (cache, read replicas, queues, partitioning, sharding, retention). Prefer one correctly indexed and instrumented data store before distributing it. Do not silently replace an accepted store or confuse an architecture candidate with a tested migration.

| Candidate | Fit to test, not assume |
| --- | --- |
| SQLite | Embedded, single-host transactional state and bounded local queries; assess multi-process write contention and backup/recovery |
| PostgreSQL | Complex joins, constraints, transactional coordination, advanced indexing/JSONB; assess MVCC vacuum/storage and actual workload |
| MySQL/InnoDB | Conventional relational CRUD, indexed lookups, transaction and read-replica workloads; assess undo/purge, query plans and actual workload |
| Time-series/analytics specialized store | Only when measured retention, ingestion or analytical workload warrants operational complexity |

The rough workload budget `D = reads_per_sec * mean_read_cost + writes_per_sec * mean_write_cost + maintenance_cost` is a **heuristic for measuring pressure**, not a portable performance formula or permission to assign a winner without benchmarks. Include tail latency, correctness and resource usage as separate outcomes.

## Evidence and promotion gate

1. Identify the **actual current persistence owner**, transaction/lock mechanism, retention, sensitivity and backup/recovery controls from the tested checkout.
2. Write an ADR comparing: **keep current**, **improve queries/indexes/batching**, **SQLite**, **PostgreSQL**, **MySQL/InnoDB**, and a specialized store only when warranted. Falsify alternatives with representative synthetic workloads before choosing.
3. Benchmark at least a simple indexed lookup, representative join/aggregation if used, append insert, competing-row update, cleanup/retention, restart/recovery and simultaneous readers/writers. Measure p50/p95/p99, throughput, CPU, memory, disk and contention/errors; report unsupported cases as NOT_RUN.
4. Any accepted migration must be reversible: versioned schema, isolated shadow import, full field/row/receipt parity, preserved originals, atomic cutover, rollback, retention/privacy review and rerun of repository-native protected tests.
5. Separate proof states: `PROPOSED`, `BENCHMARKED`, `IMPLEMENTED`, `HOST_TESTED`, `PR_COMMITTED`, `MERGED`, `MIGRATED`, `LIVE_OBSERVED`. Neither a committed ADR nor a green GitHub badge proves host installation, data migration or live operation.

**Release boundary:** This ADR is decision support only. It does not start a database, schedule a collector, relocate private data, change a production schema, or authorize data export.

## FileSteward-specific acceptance

- Compare realistic synthetic file-inventory/filter/history workloads, including repeated scans and concurrent UI reads, against the present JSONL/local approach.
- Simulate power interruption, duplicate ingestion, stale index rows and corrupted artifacts; preserve source-of-truth receipts and reversible recovery.
- Prove a proposed index does **not** turn protected/unknown/multiple-owner paths into eligible deletion.
- Keep real personal file paths, hashes, manifests and review queues in ignored private runtime storage only.
- Run repository-owned storage-ownership, judgment and protected regression checks on the exact candidate before merging. No untested storage replacement, live scan or deletion as part of architecture selection.
